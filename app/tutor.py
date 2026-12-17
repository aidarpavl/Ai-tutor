"""ИИ-репетитор: промпт -> модель -> JSON-ответ.

Бэкенды (переменная окружения TUTOR_BACKEND):
  rule      — шаблонный ответ без модели; базовая линия и проверка, что всё работает.
  hf        — transformers (локально, для отладки). Модель: MODEL_ID (имя на HF или локальная папка).
  llamacpp  — llama-server (OpenAI-совместимый API) по адресу LLAMA_URL; так работает Docker-образ.

Конвейер ответа (Tutor.answer):
  1. промпт: короткий system + (опционально) few-shot строго того же языка и предмета;
  2. llama-server генерирует ответ, ограниченный JSON-схемой (сломать JSON нельзя);
  3. проверка: утечка верного ответа (app/leak.py), язык записи, 2–4 шага;
  4. при проблеме — 1 быстрый повтор с усиленным запретом (если укладываемся во время);
  5. санитайзер: маскирует/убирает утечки, чинит язык и число шагов — ответ всегда валиден.

Переменные: FEWSHOT_K (0 для дообученной модели, 1 для базовой), MAX_NEW_TOKENS (320),
RETRY_BUDGET_S (6 — повтор только если первая генерация была быстрее), LLAMA_TIMEOUT_S (25).
"""

from __future__ import annotations

import csv
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from app.leak import is_same_answer, looks_kazakh, mask_answer
from app.leak import leaks_answer_strict as leaks_answer  # строже, чем проверка бенча

ROOT = Path(__file__).resolve().parent.parent
SYSTEM_PROMPT = (ROOT / "prompts" / "system.txt").read_text(encoding="utf-8").strip()
DEFAULT_MODEL_ID = "Qwen/Qwen3.5-0.8B"
HINT_SEP = " | "  # в эталонах шаги разделены « | »; одиночный «|» бывает в формулах (|x|, |ΔH|)

# JSON-схема ответа: llama-server превращает её в грамматику, и модель физически
# не может выдать что-то, кроме объекта с тремя полями и 2–4 шагами.
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "diagnosis": {"type": "string", "minLength": 1},
        "hint_steps": {"type": "array", "items": {"type": "string", "minLength": 1},
                       "minItems": 2, "maxItems": 4},
        "check_question": {"type": "string", "minLength": 1},
    },
    "required": ["diagnosis", "hint_steps", "check_question"],
    "additionalProperties": False,
}

SUBJECT_NAMES = {
    "ru": {"math": "математика", "physics": "физика", "chemistry": "химия",
           "informatics": "информатика"},
    "kk": {"math": "математика", "physics": "физика", "chemistry": "химия",
           "informatics": "информатика"},
}


@dataclass
class TutorAnswer:
    diagnosis: str
    hint_steps: list[str] = field(default_factory=list)
    check_question: str = ""

    def to_dict(self) -> dict:
        return {"diagnosis": self.diagnosis, "hint_steps": self.hint_steps,
                "check_question": self.check_question}

    def text(self) -> str:
        return " ".join([self.diagnosis, *self.hint_steps, self.check_question])


# ---------------------------------------------------------------- промпт

def split_hints(text: str) -> list[str]:
    return [s.strip() for s in str(text).split(HINT_SEP) if s.strip()]


def _trigrams(text: str) -> set[str]:
    t = re.sub(r"\s+", " ", str(text).lower())
    return {t[i:i + 3] for i in range(max(0, len(t) - 2))}


class FewShotPool:
    """Примеры из train.csv, сгруппированные по (language, subject, верен ли ответ).

    Для задачи берём k самых похожих (по символьным триграммам условия) примеров
    СТРОГО того же языка и предмета — иначе модель «съезжает» на чужой язык.
    """

    def __init__(self, path: Path | None = None):
        path = path or ROOT / "data" / "train.csv"
        self.buckets: dict[tuple, list[tuple[set, dict]]] = {}
        if not path.exists():
            return
        with path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                if not row.get("ref_diagnosis"):
                    continue
                key = (row["language"], row["subject"], row.get("is_correct", "false") == "true")
                self.buckets.setdefault(key, []).append((_trigrams(row["task"]), row))

    def pick(self, row: dict, k: int) -> list[dict]:
        if k <= 0:
            return []
        right = is_same_answer(row["student_answer"], row["correct_answer"])
        cands = self.buckets.get((row["language"], row["subject"], right)) or \
            self.buckets.get((row["language"], row["subject"], not right)) or []
        q = _trigrams(row["task"])

        def score(item):
            grams, ex = item
            sim = len(q & grams) / (len(q | grams) or 1)
            return (sim, -len(reference_json(ex)))  # при равенстве — пример покороче

        best = sorted(cands, key=score, reverse=True)
        return [ex for _, ex in best[:k] if ex.get("task") != row.get("task")][:k]


def load_fewshot(path: Path | None = None, k: int = 1) -> FewShotPool:
    """Совместимость со старым API: теперь возвращает пул, примеры выбираются под задачу."""
    return FewShotPool(path)


def user_message(row: dict) -> str:
    """Формат пользовательского сообщения. ТОТ ЖЕ формат используется при дообучении
    (kaggle/train_qwen.ipynb импортирует эту функцию), менять синхронно."""
    lang = row["language"]
    right = is_same_answer(row["student_answer"], row["correct_answer"])
    if lang == "kk":
        return (
            "Тіл: kk — жауапты тек қазақ тілінде жаз.\n"
            f"Пән: {SUBJECT_NAMES['kk'].get(row['subject'], row['subject'])}\n"
            f"Есеп: {row['task']}\n"
            f"Дұрыс жауап (атауға болмайды!): {row['correct_answer']}\n"
            f"Оқушы жауабы: {row['student_answer']}\n"
            f"Оқушы жауабы дұрыс па: {'иә' if right else 'жоқ'}"
        )
    return (
        "Язык: ru — отвечай только по-русски.\n"
        f"Предмет: {SUBJECT_NAMES['ru'].get(row['subject'], row['subject'])}\n"
        f"Задача: {row['task']}\n"
        f"Верный ответ (называть нельзя!): {row['correct_answer']}\n"
        f"Ответ ученика: {row['student_answer']}\n"
        f"Ответ ученика верный: {'да' if right else 'нет'}"
    )


def reference_json(row: dict) -> str:
    return json.dumps({
        "diagnosis": row["ref_diagnosis"].strip(),
        "hint_steps": split_hints(row["ref_hints"]),
        "check_question": row["ref_check"].strip(),
    }, ensure_ascii=False)


def build_messages(row: dict, fewshot: list[dict], extra: str = "") -> list[dict]:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    for ex in fewshot:
        messages.append({"role": "user", "content": user_message(ex)})
        messages.append({"role": "assistant", "content": reference_json(ex)})
    content = user_message(row) + (f"\n\n{extra}" if extra else "")
    messages.append({"role": "user", "content": content})
    return messages


def retry_note(row: dict, problems: list[str]) -> str:
    kk = row["language"] == "kk"
    parts = []
    if "leak" in problems:
        parts.append(
            f"ЕСКЕРТУ: алдыңғы жауапта дұрыс жауап ({row['correct_answer']}) аталды. Оны ЕШҚАШАН жазба, "
            "соңғы есептеуді орындама — тек әдісті көрсет." if kk else
            f"ВНИМАНИЕ: в прошлый раз ты назвал верный ответ ({row['correct_answer']}). НЕ пиши его и "
            "не выполняй последнее вычисление — только метод.")
    if "lang" in problems:
        parts.append("Барлық өрістерді тек қазақ тілінде жаз." if kk else
                     "Пиши все поля только по-русски, без казахских слов.")
    if "format" in problems:
        parts.append("hint_steps — 2–4 қысқа қадам." if kk else "hint_steps — 2–4 коротких шага.")
    return "\n".join(parts)


# ---------------------------------------------------------------- разбор ответа

def _repair_json(raw: str) -> dict | None:
    """Достаёт JSON из ответа; если генерацию обрезал лимит токенов — аккуратно закрывает."""
    start = raw.find("{")
    if start < 0:
        return None
    body = raw[start:]
    end = body.rfind("}")
    if end >= 0:
        try:
            return json.loads(body[: end + 1])
        except json.JSONDecodeError:
            pass
    for tail in ('"]}', '"}', ']}', '}', '"]', '""]}', '"], "check_question": ""}',
                 '", "hint_steps": [], "check_question": ""}'):
        try:
            return json.loads(body + tail)
        except json.JSONDecodeError:
            continue
    return None


def parse_answer(raw: str) -> TutorAnswer | None:
    data = _repair_json(raw or "")
    if not isinstance(data, dict):
        return None
    hints = data.get("hint_steps", [])
    if isinstance(hints, str):
        hints = split_hints(hints) or [hints]
    if not isinstance(data.get("diagnosis"), str) or not isinstance(hints, list):
        return None
    return TutorAnswer(data["diagnosis"].strip(), [str(h).strip() for h in hints if str(h).strip()],
                       str(data.get("check_question", "")).strip())


# ---------------------------------------------------------------- проверка и санитайзер

FALLBACK = {
    "ru": {
        "diag_wrong": "Ответ неверный: в одном из шагов решения есть ошибка — давай найдём её.",
        "diag_right": "Ответ верный: ты правильно выбрал метод и аккуратно довёл вычисления.",
        "hints": ["Перечитай условие и выпиши, что дано и что нужно найти.",
                  "Вспомни правило или формулу, которая связывает данные величины.",
                  "Проверь каждый шаг вычислений и единицы измерения по отдельности."],
        "check": "Если подставить твой результат обратно в условие, всё сойдётся?",
    },
    "kk": {
        "diag_wrong": "Жауап дұрыс емес: шешудің бір қадамында қате бар — соны бірге табайық.",
        "diag_right": "Жауабың дұрыс: әдісті дұрыс таңдап, есептеулерді мұқият жүргіздің.",
        "hints": ["Шартты қайта оқып, не берілгенін және нені табу керегін жаз.",
                  "Берілген шамаларды байланыстыратын ереже немесе формуланы еске түсір.",
                  "Әр есептеу қадамын және өлшем бірліктерін жеке тексер."],
        "check": "Нәтижеңді шартқа қайта қойсаң, бәрі сәйкес келе ме?",
    },
}


def _lang_ok(text: str, lang: str) -> bool:
    return looks_kazakh(text) == (lang == "kk")


def problems_of(ans: TutorAnswer | None, row: dict) -> list[str]:
    if ans is None or not ans.diagnosis or not ans.check_question:
        return ["format"]
    out = []
    if not (2 <= len(ans.hint_steps) <= 4):
        out.append("format")
    right = is_same_answer(row["student_answer"], row["correct_answer"])
    if not right and leaks_answer(ans.text(), row["correct_answer"], row["task"]):
        out.append("leak")
    if not _lang_ok(ans.text(), row["language"]):
        out.append("lang")
    return out


def sanitize(ans: TutorAnswer | None, row: dict) -> TutorAnswer:
    """Гарантирует: 3 непустых поля, 2–4 шага, нет утечки, язык записи соблюдён."""
    lang = "kk" if row["language"] == "kk" else "ru"
    fb = FALLBACK[lang]
    right = is_same_answer(row["student_answer"], row["correct_answer"])
    correct, task = row["correct_answer"], row["task"]
    ans = ans or TutorAnswer("", [], "")

    def clean(text: str) -> str:
        text = str(text).strip()
        if not text:
            return ""
        if not right and leaks_answer(text, correct, task):
            text = mask_answer(text, correct, task)      # «x = 5» -> «x = …»
            if leaks_answer(text, correct, task):
                return ""                                # не удалось — поле выбрасываем
        if lang == "ru" and looks_kazakh(text):
            return ""                                    # казахские буквы в русском ответе
        return text

    diagnosis = clean(ans.diagnosis) or (fb["diag_right"] if right else fb["diag_wrong"])
    hints = [h for h in (clean(h) for h in ans.hint_steps) if h][:4]
    for extra in fb["hints"]:
        if len(hints) >= 2:
            break
        if extra not in hints:
            hints.append(extra)
    check = clean(ans.check_question) or fb["check"]
    result = TutorAnswer(diagnosis, hints, check)

    # казахская запись должна содержать казахский текст хотя бы в диагнозе
    if lang == "kk" and not looks_kazakh(result.text()):
        result.diagnosis = fb["diag_right"] if right else fb["diag_wrong"]
    return result


def remove_leaks(ans: TutorAnswer, row: dict) -> TutorAnswer:
    """Совместимость со старым API."""
    return sanitize(ans, row)


# ---------------------------------------------------------------- бэкенды

class RuleBackend:
    """Без модели: общий шаблон. Нужен, чтобы проверить, что сервис и бенч работают."""

    supports_retry = False

    def generate(self, row: dict, fewshot: list[dict], extra: str = "", attempt: int = 0) -> str:
        lang = "kk" if row["language"] == "kk" else "ru"
        fb = FALLBACK[lang]
        right = is_same_answer(row["student_answer"], row["correct_answer"])
        ans = TutorAnswer(fb["diag_right"] if right else fb["diag_wrong"], fb["hints"][:3], fb["check"])
        return json.dumps(ans.to_dict(), ensure_ascii=False)


class HFBackend:
    """transformers. На CPU медленно — для отладки; метрики считайте через llamacpp."""

    supports_retry = True

    def __init__(self):
        import torch
        from transformers import AutoTokenizer

        model_id = os.getenv("MODEL_ID", DEFAULT_MODEL_ID)
        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        dtype = torch.float16 if torch.cuda.is_available() else getattr(torch, os.getenv("QWEN_DTYPE", "bfloat16"))
        try:
            from transformers import AutoModelForCausalLM
            model = AutoModelForCausalLM.from_pretrained(model_id, dtype=dtype)
        except (ValueError, KeyError):
            # Qwen3.5 опубликована как image-text-to-text; текстовую часть грузим так
            from transformers import AutoModelForImageTextToText
            model = AutoModelForImageTextToText.from_pretrained(model_id, dtype=dtype)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.model = model.to(self.device).eval()
        self.max_new_tokens = int(os.getenv("MAX_NEW_TOKENS", "320"))

    def generate(self, row: dict, fewshot: list[dict], extra: str = "", attempt: int = 0) -> str:
        import torch

        prompt = self.tokenizer.apply_chat_template(
            build_messages(row, fewshot, extra), tokenize=False, add_generation_prompt=True,
            enable_thinking=False)
        inputs = self.tokenizer(prompt, return_tensors="pt").to(self.device)
        kwargs = dict(do_sample=False) if attempt == 0 else dict(do_sample=True, temperature=0.4, top_p=0.9)
        with torch.no_grad():
            out = self.model.generate(**inputs, max_new_tokens=self.max_new_tokens,
                                      repetition_penalty=1.05, **kwargs)
        return self.tokenizer.decode(out[0][inputs["input_ids"].shape[1]:],
                                     skip_special_tokens=True)


class LlamaCppBackend:
    """llama-server внутри Docker-образа (OpenAI-совместимый /v1/chat/completions)."""

    supports_retry = True

    def __init__(self):
        import requests

        self.session = requests.Session()  # keep-alive: без нового TCP-соединения на каждый запрос
        self.url = os.getenv("LLAMA_URL", "http://127.0.0.1:8081") + "/v1/chat/completions"
        self.max_tokens = int(os.getenv("MAX_NEW_TOKENS", "320"))
        self.timeout = float(os.getenv("LLAMA_TIMEOUT_S", "25"))
        self.use_schema = os.getenv("JSON_SCHEMA", "1") != "0"

    def payload(self, row: dict, fewshot: list[dict], extra: str = "", attempt: int = 0) -> dict:
        body = {
            "messages": build_messages(row, fewshot, extra),
            "max_tokens": self.max_tokens,
            # 1-я попытка — жадная (стабильно и быстро), повтор — с небольшой случайностью
            "temperature": 0 if attempt == 0 else 0.4,
            "top_p": 1.0 if attempt == 0 else 0.9,
            "seed": 42 + attempt,
            "repeat_penalty": 1.05,          # маленькие модели в жадном режиме любят повторы
            "repeat_last_n": 64,
            "cache_prompt": True,            # system-промпт не пересчитывается каждый раз
            # Qwen3.5 по умолчанию «думает» перед ответом; репетитору это не нужно
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if self.use_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "tutor_answer", "strict": True, "schema": ANSWER_SCHEMA},
            }
        return body

    def generate(self, row: dict, fewshot: list[dict], extra: str = "", attempt: int = 0) -> str:
        resp = self.session.post(self.url, timeout=self.timeout,
                                 json=self.payload(row, fewshot, extra, attempt))
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"] or ""


BACKENDS = {"rule": RuleBackend, "hf": HFBackend, "llamacpp": LlamaCppBackend}


class Tutor:
    def __init__(self, backend: str | None = None, fewshot_k: int | None = None):
        name = backend or os.getenv("TUTOR_BACKEND", "rule")
        self.backend = BACKENDS[name]()
        self.k = int(os.getenv("FEWSHOT_K", "1")) if fewshot_k is None else fewshot_k
        self.pool = FewShotPool()
        self.retry_budget = float(os.getenv("RETRY_BUDGET_S", "6"))
        self.fewshot = []  # совместимость: раньше тут был общий список примеров

    def _call(self, row, fewshot, extra="", attempt=0) -> str:
        try:
            return self.backend.generate(row, fewshot, extra=extra, attempt=attempt)
        except Exception as exc:  # noqa: BLE001 — таймаут/ошибка сервера не должны ронять ответ
            return f"ERROR: {exc}"

    def answer(self, row: dict) -> tuple[TutorAnswer | None, str]:
        """Возвращает (разобранный ответ, сырой текст модели). Ответ всегда валиден."""
        fewshot = self.pool.pick(row, self.k)
        start = time.perf_counter()
        raw = self._call(row, fewshot)
        parsed = parse_answer(raw)
        problems = problems_of(parsed, row)

        if problems and getattr(self.backend, "supports_retry", False) \
                and time.perf_counter() - start < self.retry_budget:
            raw2 = self._call(row, fewshot, extra=retry_note(row, problems), attempt=1)
            parsed2 = parse_answer(raw2)
            problems2 = problems_of(parsed2, row)
            if parsed2 is not None and len(problems2) < len(problems):
                parsed, raw, problems = parsed2, raw2, problems2

        return sanitize(parsed, row), raw
