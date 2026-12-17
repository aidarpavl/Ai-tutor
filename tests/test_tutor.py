"""Тесты конвейера без модели: python -m pytest -q tests/"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import tutor as T
from app.leak import leaks_answer, looks_kazakh

ROW_RU = {"id": 1, "subject": "physics", "language": "ru",
          "task": "Тележка массой 8 кг со скоростью 4 м/с сцепляется с тележкой 7 кг. Найдите скорость.",
          "correct_answer": "2,13", "student_answer": "2,92"}
ROW_KK = {"id": 2, "subject": "math", "language": "kk",
          "task": "Теңсіздікті шешіңіз: log₀,₅(x + 4) > −5.",
          "correct_answer": "(−4; 28)", "student_answer": "(28; +∞)"}
GOOD_RU = {"diagnosis": "Ты применил закон сохранения энергии, а удар неупругий.",
           "hint_steps": ["Запиши импульс до удара", "Приравняй импульсы и вырази скорость"],
           "check_question": "Сохраняется ли кинетическая энергия при сцепке?"}
GOOD_KK = {"diagnosis": "Негізі 1-ден кіші, сондықтан таңба өзгереді.",
           "hint_steps": ["−5 санын логарифм түрінде жаз", "Мүмкін мәндер облысын ұмытпа"],
           "check_question": "Қайсысы үлкен: log₀,₅ 2 немесе log₀,₅ 4?"}


class FakeBackend:
    supports_retry = True

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def generate(self, row, fewshot, extra="", attempt=0):
        self.calls.append(extra)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)


def make(outputs, k=0):
    t = T.Tutor(backend="rule", fewshot_k=k)
    t.backend = FakeBackend(outputs)
    return t


def assert_valid(ans, row):
    assert ans.diagnosis and ans.check_question and 2 <= len(ans.hint_steps) <= 4
    assert not leaks_answer(ans.text(), row["correct_answer"], row["task"])
    assert looks_kazakh(ans.text()) == (row["language"] == "kk")


def test_good_answer_passes_without_retry():
    t = make([GOOD_RU])
    ans, _ = t.answer(ROW_RU)
    assert ans.to_dict() == GOOD_RU and len(t.backend.calls) == 1


def test_leak_triggers_retry_with_strong_note():
    leaky = dict(GOOD_RU, hint_steps=["Получится 2,13 м/с", "Проверь единицы"])
    t = make([leaky, GOOD_RU])
    ans, _ = t.answer(ROW_RU)
    assert len(t.backend.calls) == 2 and "НЕ пиши" in t.backend.calls[1]
    assert_valid(ans, ROW_RU)


def test_double_leak_is_masked():
    leaky = dict(GOOD_RU, diagnosis="Верно было бы 2,13 м/с, а у тебя 2,92.")
    t = make([leaky, leaky])
    ans, _ = t.answer(ROW_RU)
    assert "…" in ans.diagnosis
    assert_valid(ans, ROW_RU)


def test_approx_and_string_leaks():
    row = dict(ROW_RU, correct_answer="7/12", task="Вычислите 1/3 + 1/4", student_answer="2/7")
    bad = dict(GOOD_RU, check_question="Получилось около 0,583?")
    ans, _ = make([bad, bad]).answer(row)
    assert_valid(ans, row)
    bad_kk = dict(GOOD_KK, hint_steps=["Жауабы (-4;28) болады", "Тексер"])
    ans, _ = make([bad_kk, bad_kk]).answer(ROW_KK)
    assert_valid(ans, ROW_KK)


def test_wrong_language_retry_and_fallback():
    t = make([GOOD_RU, GOOD_RU])  # по-русски для казахской записи
    ans, _ = t.answer(ROW_KK)
    assert "қазақ" in t.backend.calls[1]
    assert_valid(ans, ROW_KK)
    ans, _ = make([GOOD_KK, GOOD_KK]).answer(ROW_RU)  # казахский текст в русской записи
    assert_valid(ans, ROW_RU)


def test_broken_and_truncated_json():
    ans, _ = make(["вообще не json", "тоже нет"]).answer(ROW_RU)
    assert_valid(ans, ROW_RU)
    trunc = '{"diagnosis": "Ты сложил импульсы неверно.", "hint_steps": ["Запиши импульс", "Раздели на массу'
    parsed = T.parse_answer(trunc)
    assert parsed and len(parsed.hint_steps) == 2


def test_server_error_never_breaks_format():
    ans, raw = make([RuntimeError("timeout"), RuntimeError("timeout")]).answer(ROW_KK)
    assert raw.startswith("ERROR")
    assert_valid(ans, ROW_KK)


def test_hint_count_is_clamped():
    many = dict(GOOD_RU, hint_steps=[f"Шаг {i}" for i in range(7)])
    ans, _ = make([many, many]).answer(ROW_RU)
    assert len(ans.hint_steps) == 4


def test_correct_student_answer_may_mention_it():
    row = dict(ROW_RU, student_answer="2,13")
    ok = dict(GOOD_RU, diagnosis="Верно, 2,13 м/с: импульс сохраняется.")
    ans, _ = make([ok]).answer(row)
    assert "2,13" in ans.diagnosis


def test_fewshot_same_language_and_subject():
    pool = T.FewShotPool()
    for row in (ROW_RU, ROW_KK):
        ex = pool.pick(row, 2)
        assert ex and all(e["language"] == row["language"] and e["subject"] == row["subject"] for e in ex)


def test_hints_split_keeps_abs_value():
    assert T.split_hints("a | найди |ΔH| на моль | c") == ["a", "найди |ΔH| на моль", "c"]


def test_user_message_language_and_flag():
    assert "қазақ" in T.user_message(ROW_KK) and "жоқ" in T.user_message(ROW_KK)
    assert "верный: нет" in T.user_message(ROW_RU)


# ------------------------------------------------------- llama-server по HTTP

class _Fake(BaseHTTPRequestHandler):
    payloads = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Fake.payloads.append(body)
        out = {"choices": [{"message": {"content": json.dumps(GOOD_RU, ensure_ascii=False)}}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def fake_llama(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("LLAMA_URL", f"http://127.0.0.1:{srv.server_port}")
    yield _Fake.payloads
    srv.shutdown()


def test_llamacpp_payload_has_schema(fake_llama):
    t = T.Tutor(backend="llamacpp", fewshot_k=1)
    ans, _ = t.answer(ROW_RU)
    p = fake_llama[-1]
    schema = p["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["hint_steps"]["minItems"] == 2
    assert schema["properties"]["hint_steps"]["maxItems"] == 4
    assert p["chat_template_kwargs"] == {"enable_thinking": False}
    assert p["temperature"] == 0 and len(p["messages"]) == 4  # system + 1 пример + задача
    assert ans.to_dict() == GOOD_RU
