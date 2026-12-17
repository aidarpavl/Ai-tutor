#!/usr/bin/env bash
# Запускает llama-server с моделью и HTTP-сервис репетитора на порту 8000.
# Лимиты ТЗ: 4 CPU, 8 ГБ RAM, без сети, --read-only (+ tmpfs /tmp).
set -euo pipefail

USING_BASE=0
if [ ! -f "${MODEL_PATH}" ]; then
  if [ -n "${BASE_MODEL_PATH:-}" ] && [ -f "${BASE_MODEL_PATH}" ]; then
    echo "Нет ${MODEL_PATH} — запускаю базовую модель без дообучения (${BASE_MODEL_PATH})" >&2
    MODEL_PATH="${BASE_MODEL_PATH}"
    USING_BASE=1
  else
    echo "Нет модели ${MODEL_PATH}: положите GGUF-файл в models/model.gguf (см. README)" >&2
    exit 1
  fi
fi

# Дообученная модель уже знает формат — few-shot не нужен (короче промпт = быстрее на CPU).
# Базовой модели один пример того же языка и предмета заметно помогает.
if [ -z "${FEWSHOT_K:-}" ]; then
  if [ "${USING_BASE}" = "1" ]; then export FEWSHOT_K=1; else export FEWSHOT_K=0; fi
fi
echo "FEWSHOT_K=${FEWSHOT_K}, модель: ${MODEL_PATH}" >&2

LLAMA_BIN="${LLAMA_BIN:-/app/llama-server}"
command -v "${LLAMA_BIN}" >/dev/null 2>&1 || LLAMA_BIN="$(command -v llama-server)"

# -t / -tb 4   — все 4 ядра и на генерацию, и на разбор промпта
# -c 2048      — промпт (~300–900 токенов) + ответ (≤320) с запасом; меньше памяти, чем 4096
# -np 1        — один слот: бенч и жюри шлют запросы по одному, весь контекст — одному запросу
# -b/-ub 512   — разбор промпта крупными пачками
# --jinja      — шаблон чата модели (нужен для chat_template_kwargs: enable_thinking=false)
"${LLAMA_BIN}" -m "${MODEL_PATH}" --host 127.0.0.1 --port 8081 \
  -t "${LLAMA_THREADS:-4}" -tb "${LLAMA_THREADS:-4}" \
  -c "${LLAMA_CTX:-2048}" -np 1 -b 512 -ub 512 \
  --jinja --log-disable &

# ждём, пока модель загрузится (лимит по ТЗ — 60 секунд)
for _ in $(seq 1 120); do
  curl -sf http://127.0.0.1:8081/health >/dev/null && break
  sleep 0.5
done

# прогрев: кэшируем настоящий system-промпт, чтобы первая запись жюри не тормозила
python3 - <<'PY' || true
import requests
from app.tutor import build_messages
row = {"language": "ru", "subject": "math", "task": "2 + 2", "correct_answer": "4", "student_answer": "5"}
requests.post("http://127.0.0.1:8081/v1/chat/completions", timeout=30, json={
    "messages": build_messages(row, []), "max_tokens": 1,
    "chat_template_kwargs": {"enable_thinking": False}})
PY

exec python3 -m uvicorn app.server:app --host 0.0.0.0 --port 8000
