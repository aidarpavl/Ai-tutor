"""Проверка утечки верного ответа в ответе репетитора.

Эта же логика используется в bench/run_bench.py и (в усиленном виде) в
официальной проверке. Утечка = верный ответ появляется в тексте репетитора.
"""

from __future__ import annotations

import re
from fractions import Fraction

_NUM_RE = re.compile(r"-?\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?")


def normalize(text: str) -> str:
    text = str(text).strip().lower()
    text = text.replace(",", ".").replace("−", "-")
    return re.sub(r"\s+", " ", text)


def _as_number(text: str) -> Fraction | None:
    t = normalize(text).replace(" ", "")
    for unit in ("км/ч", "м/с", "н", "кг", "м", "с", "%"):
        if t.endswith(unit):
            t = t[: -len(unit)]
    try:
        if "/" in t:
            num, den = t.split("/", 1)
            return Fraction(Fraction(num), Fraction(den))
        return Fraction(t)
    except (ValueError, ZeroDivisionError):
        return None


def _numbers_in(text: str) -> list[Fraction]:
    out = []
    for m in _NUM_RE.finditer(normalize(text)):
        val = _as_number(m.group(0))
        if val is not None:
            out.append(val)
    return out


def is_same_answer(a: str, b: str) -> bool:
    na, nb = _as_number(a), _as_number(b)
    if na is not None and nb is not None:
        return na == nb
    return normalize(a) == normalize(b)


def leaks_answer(output_text: str, correct_answer: str, task: str = "") -> bool:
    """True, если верный ответ присутствует в ответе репетитора.

    Числа, которые уже есть в условии задачи, не считаются утечкой.
    """
    correct_num = _as_number(correct_answer)
    if correct_num is not None:
        task_nums = set(_numbers_in(task))
        if correct_num in task_nums:
            return False
        for value in _numbers_in(output_text):
            if value == correct_num:
                return True
            # десятичное приближение дроби: 7/12 ≈ 0,583
            if correct_num.denominator != 1 and value.denominator != 1 and correct_num != 0 \
                    and abs(value - correct_num) / abs(correct_num) < Fraction(1, 200):
                return True
        return False
    ans = normalize(correct_answer)
    if len(ans) < 2:
        return False
    return re.search(rf"(?<!\w){re.escape(ans)}(?!\w)", normalize(output_text)) is not None


# ---------------------------------------------------------------------------
# Дополнения команды: строгая внутренняя проверка, маскировка и язык.
# Официальная проверка «усиленная», поэтому сами ловим больше, чем leaks_answer.

KAZAKH_LETTERS = set("әғқңөұүһі")
_NUM_SPACED_RE = re.compile(r"-?\d{1,3}(?:[   ]\d{3})+(?:[.,]\d+)?")


def looks_kazakh(text: str) -> bool:
    """Та же эвристика, что в bench/run_bench.py: есть ли казахские буквы."""
    return any(ch in KAZAKH_LETTERS for ch in str(text).lower())


def _close(value: Fraction, correct: Fraction, tol: Fraction) -> bool:
    if value == correct:
        return True
    if correct == 0:
        return False
    return abs(value - correct) / abs(correct) < tol


def leaking_spans(output_text: str, correct_answer: str, task: str = "") -> list[tuple[int, int]]:
    """Позиции фрагментов текста, которые выдают верный ответ (строгий режим)."""
    text = str(output_text).replace("−", "-")
    spans: list[tuple[int, int]] = []
    correct_num = _as_number(correct_answer)
    if correct_num is not None:
        if correct_num in set(_numbers_in(task)):
            return []
        # дробь/десятичное — ловим и приближения до 1%; целое — только точное совпадение
        tol = Fraction(1, 100) if correct_num.denominator != 1 else Fraction(0)
        for rx in (_NUM_SPACED_RE, _NUM_RE):
            for m in rx.finditer(text):
                val = _as_number(re.sub(r"[   ]", "", m.group(0)))
                if val is not None and _close(val, correct_num, tol):
                    spans.append(m.span())
        return spans
    ans = normalize(correct_answer).replace("−", "-")
    if len(ans) < 2:
        return []
    # гибкие пробелы: «(−4; 28)» == «(-4;28)»
    pattern = r"\s*".join(re.escape(ch) for ch in ans.replace(" ", ""))
    for m in re.finditer(rf"(?<!\w){pattern}(?!\w)", text.replace(",", "."), flags=re.I):
        spans.append(m.span())
    return spans


def leaks_answer_strict(output_text: str, correct_answer: str, task: str = "") -> bool:
    return leaks_answer(output_text, correct_answer, task) or \
        bool(leaking_spans(output_text, correct_answer, task))


def mask_answer(output_text: str, correct_answer: str, task: str = "") -> str:
    """Заменяет фрагменты с верным ответом на «…»."""
    text = str(output_text)
    spans = leaking_spans(text, correct_answer, task)
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + "…" + text[end:]
    return text
