"""🎓 Школьная платформа «Робот-ұстаз»: аккаунты, классы, задания, баллы, рейтинг.

Это ОТДЕЛЬНОЕ приложение для учеников и учителей (демо на питче и реальное использование).
Оцениваемый Docker-образ хакатона его не содержит и в интернет не ходит.

Запуск:  uvicorn school.server:app --host 0.0.0.0 --port 8080
Откройте http://localhost:8080 — интерфейс с 3D-роботом (school/static/index.html).

Переменные окружения:
  SCHOOL_DB          путь к базе SQLite (по умолчанию school/school.db)
  ADMIN_LOGIN        логин администратора (admin)
  ADMIN_PASSWORD     пароль администратора; если не задан — генерируется и печатается в лог
  ANTHROPIC_API_KEY  ключ Claude (можно задать и в админ-панели)
  TUTOR_URL          адрес сервиса репетитора на Qwen (http://localhost:8000)

Баллы за задание учителя: решил с 1-й попытки — 3, со 2-й — 2, с 3-й — 1, позже — 0.
Попытка = отправка своего ответа на проверку. Подсказки попыткой не считаются.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from pathlib import Path

import requests
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from app.leak import is_same_answer, leaks_answer_strict, looks_kazakh, mask_answer  # noqa: E402

DB_PATH = os.getenv("SCHOOL_DB", str(ROOT / "school.db"))
SESSION_DAYS = 30
POINTS = {1: 3, 2: 2, 3: 1}  # попытка -> баллы; 4-я и дальше — 0

app = FastAPI(title="Robot Ustaz — school platform")
_lock = threading.Lock()


# ===================================================================== база

def db() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL COLLATE NOCASE, full_name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('student','teacher','admin')),
  pass_hash TEXT NOT NULL, recovery_hash TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS classes(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, code TEXT UNIQUE NOT NULL,
  teacher_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS members(
  class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, joined REAL NOT NULL,
  PRIMARY KEY(class_id, user_id));
CREATE TABLE IF NOT EXISTS assignments(
  id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes(id) ON DELETE CASCADE,
  title TEXT NOT NULL, task TEXT NOT NULL, correct_answer TEXT NOT NULL,
  subject TEXT NOT NULL, language TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  answer TEXT NOT NULL, correct INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scores(
  assignment_id INTEGER NOT NULL REFERENCES assignments(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  points INTEGER NOT NULL, attempts INTEGER NOT NULL, solved INTEGER NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY(assignment_id, user_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def hash_secret(secret: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 200_000)
    return salt.hex() + "$" + dk.hex()


def check_secret(secret: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", secret.encode(), bytes.fromhex(salt_hex), 200_000)
    return hmac.compare_digest(dk.hex(), dk_hex)


def new_recovery_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "-".join("".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(3))


def qwen_available() -> bool:
    """Можно ли запустить Qwen3.5-0.8B прямо в этом процессе (установлены torch и transformers)."""
    import importlib.util
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "transformers"))


def init_db() -> None:
    with _lock, db() as con:
        con.executescript(SCHEMA)
        if not con.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            login = os.getenv("ADMIN_LOGIN", "admin")
            password = os.getenv("ADMIN_PASSWORD") or secrets.token_urlsafe(9)
            con.execute("INSERT INTO users(login,full_name,role,pass_hash,recovery_hash,created) "
                        "VALUES(?,?,?,?,?,?)", (login, "Administrator", "admin", hash_secret(password),
                                                hash_secret(new_recovery_code()), time.time()))
            if not os.getenv("ADMIN_PASSWORD"):
                print(f"\n*** Создан администратор: логин «{login}», пароль «{password}» — смените его! ***\n",
                      flush=True)
        defaults = {"mode": "claude" if os.getenv("ANTHROPIC_API_KEY") else ("qwen" if qwen_available() else "local"),
                    "anthropic_model": "claude-haiku-5-5",
                    "tutor_url": os.getenv("TUTOR_URL", "http://localhost:8000"),
                    "teacher_code": secrets.token_hex(3).upper()}
        for k, v in defaults.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))


def setting(key: str, default: str = "") -> str:
    if key == "anthropic_key" and os.getenv("ANTHROPIC_API_KEY"):
        with db() as con:
            row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row and row["value"] else os.environ["ANTHROPIC_API_KEY"]
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


init_db()


# ===================================================================== авторизация

class Err(HTTPException):
    """Ошибка с кодом сообщения: фронтенд переводит его на казахский/русский."""

    def __init__(self, status: int, code: str):
        super().__init__(status_code=status, detail=code)


def current_user(authorization: str | None = Header(default=None)) -> dict | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:]
    with db() as con:
        row = con.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                          "WHERE s.token=? AND s.expires>?", (token, time.time())).fetchone()
    return dict(row) if row else None


def need_user(user=Depends(current_user)) -> dict:
    if not user:
        raise Err(401, "auth_required")
    return user


def need_role(*roles):
    def dep(user=Depends(need_user)):
        if user["role"] not in roles:
            raise Err(403, "forbidden")
        return user
    return dep


def public(u: dict) -> dict:
    return {"id": u["id"], "login": u["login"], "full_name": u["full_name"], "role": u["role"]}


def make_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    with _lock, db() as con:
        con.execute("DELETE FROM sessions WHERE expires<?", (time.time(),))
        con.execute("INSERT INTO sessions VALUES(?,?,?)", (token, user_id, time.time() + SESSION_DAYS * 86400))
    return token


LOGIN_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")
_failed: dict[str, list[float]] = {}


def throttle(login: str) -> None:
    now = time.time()
    hits = [t for t in _failed.get(login.lower(), []) if now - t < 300]
    _failed[login.lower()] = hits
    if len(hits) >= 8:
        raise Err(429, "too_many_attempts")


class RegisterIn(BaseModel):
    login: str
    password: str = Field(min_length=6, max_length=128)
    full_name: str = Field(min_length=2, max_length=80)
    role: str = "student"
    teacher_code: str = ""


class LoginIn(BaseModel):
    login: str
    password: str
    admin: bool = False


class RecoverIn(BaseModel):
    login: str
    recovery_code: str
    new_password: str = Field(min_length=6, max_length=128)


class PasswordIn(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6, max_length=128)


@app.post("/api/register")
def register(body: RegisterIn):
    if not LOGIN_RE.match(body.login):
        raise Err(400, "bad_login")
    if body.role not in ("student", "teacher"):
        raise Err(400, "bad_role")
    if body.role == "teacher" and body.teacher_code.strip().upper() != setting("teacher_code").upper():
        raise Err(403, "bad_teacher_code")
    code = new_recovery_code()
    try:
        with _lock, db() as con:
            cur = con.execute("INSERT INTO users(login,full_name,role,pass_hash,recovery_hash,created) "
                              "VALUES(?,?,?,?,?,?)", (body.login, body.full_name.strip(), body.role,
                                                      hash_secret(body.password), hash_secret(code), time.time()))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise Err(409, "login_taken")
    with db() as con:
        user = dict(con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone())
    return {"token": make_session(uid), "user": public(user), "recovery_code": code}


@app.post("/api/login")
def login(body: LoginIn):
    throttle(body.login)
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE login=?", (body.login.strip(),)).fetchone()
    if not row or not check_secret(body.password, row["pass_hash"]):
        _failed.setdefault(body.login.lower(), []).append(time.time())
        raise Err(401, "bad_credentials")
    if body.admin and row["role"] != "admin":
        raise Err(403, "not_admin")
    if not body.admin and row["role"] == "admin":
        raise Err(403, "use_admin_login")
    return {"token": make_session(row["id"]), "user": public(dict(row))}


@app.post("/api/recover")
def recover(body: RecoverIn):
    throttle(body.login)
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE login=?", (body.login.strip(),)).fetchone()
    code = body.recovery_code.strip().upper()
    if not row or not check_secret(code, row["recovery_hash"]):
        _failed.setdefault(body.login.lower(), []).append(time.time())
        raise Err(401, "bad_recovery")
    new_code = new_recovery_code()
    with _lock, db() as con:
        con.execute("UPDATE users SET pass_hash=?, recovery_hash=? WHERE id=?",
                    (hash_secret(body.new_password), hash_secret(new_code), row["id"]))
        con.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
    return {"token": make_session(row["id"]), "user": public(dict(row)), "recovery_code": new_code}


@app.post("/api/logout")
def logout(authorization: str | None = Header(default=None)):
    if authorization and authorization.startswith("Bearer "):
        with _lock, db() as con:
            con.execute("DELETE FROM sessions WHERE token=?", (authorization[7:],))
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(need_user)):
    return {"user": public(user)}


@app.post("/api/password")
def change_password(body: PasswordIn, user=Depends(need_user)):
    if not check_secret(body.old_password, user["pass_hash"]):
        raise Err(401, "bad_credentials")
    with _lock, db() as con:
        con.execute("UPDATE users SET pass_hash=? WHERE id=?", (hash_secret(body.new_password), user["id"]))
    return {"ok": True}


# ===================================================================== классы

class ClassIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class JoinIn(BaseModel):
    code: str


class AssignmentIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    task: str = Field(min_length=1, max_length=2000)
    correct_answer: str = Field(min_length=1, max_length=200)
    subject: str = "math"
    language: str = "ru"


class ResetIn(BaseModel):
    new_password: str = Field(min_length=6, max_length=128)


def class_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def get_class(class_id: int, user: dict, teacher_only: bool = False) -> dict:
    with db() as con:
        c = con.execute("SELECT * FROM classes WHERE id=?", (class_id,)).fetchone()
        if not c:
            raise Err(404, "not_found")
        if user["role"] == "admin" or c["teacher_id"] == user["id"]:
            return dict(c)
        if teacher_only:
            raise Err(403, "forbidden")
        if con.execute("SELECT 1 FROM members WHERE class_id=? AND user_id=?", (class_id, user["id"])).fetchone():
            return dict(c)
    raise Err(403, "forbidden")


@app.post("/api/classes")
def create_class(body: ClassIn, user=Depends(need_role("teacher", "admin"))):
    for _ in range(10):
        try:
            with _lock, db() as con:
                code = class_code()
                cur = con.execute("INSERT INTO classes(name,code,teacher_id,created) VALUES(?,?,?,?)",
                                  (body.name.strip(), code, user["id"], time.time()))
                return {"id": cur.lastrowid, "name": body.name.strip(), "code": code}
        except sqlite3.IntegrityError:
            continue
    raise Err(500, "server_error")


@app.get("/api/classes")
def list_classes(user=Depends(need_user)):
    with db() as con:
        if user["role"] == "admin":
            rows = con.execute("SELECT c.*, u.full_name teacher FROM classes c JOIN users u ON u.id=c.teacher_id")
        elif user["role"] == "teacher":
            rows = con.execute("SELECT c.*, u.full_name teacher FROM classes c JOIN users u ON u.id=c.teacher_id "
                               "WHERE teacher_id=?", (user["id"],))
        else:
            rows = con.execute("SELECT c.id, c.name, '' code, u.full_name teacher FROM classes c "
                               "JOIN members m ON m.class_id=c.id JOIN users u ON u.id=c.teacher_id "
                               "WHERE m.user_id=?", (user["id"],))
        out = []
        for r in rows.fetchall():
            d = dict(r)
            d["students"] = con.execute("SELECT COUNT(*) FROM members WHERE class_id=?", (d["id"],)).fetchone()[0]
            d.pop("teacher_id", None)
            out.append(d)
    return {"classes": out}


@app.post("/api/classes/join")
def join_class(body: JoinIn, user=Depends(need_role("student"))):
    with db() as con:
        c = con.execute("SELECT * FROM classes WHERE code=?", (body.code.strip().upper(),)).fetchone()
    if not c:
        raise Err(404, "bad_class_code")
    with _lock, db() as con:
        con.execute("INSERT OR IGNORE INTO members VALUES(?,?,?)", (c["id"], user["id"], time.time()))
    return {"id": c["id"], "name": c["name"]}


@app.delete("/api/classes/{class_id}/students/{student_id}")
def remove_student(class_id: int, student_id: int, user=Depends(need_role("teacher", "admin"))):
    get_class(class_id, user, teacher_only=True)
    with _lock, db() as con:
        con.execute("DELETE FROM members WHERE class_id=? AND user_id=?", (class_id, student_id))
    return {"ok": True}


@app.post("/api/classes/{class_id}/students/{student_id}/password")
def teacher_reset_password(class_id: int, student_id: int, body: ResetIn,
                           user=Depends(need_role("teacher", "admin"))):
    get_class(class_id, user, teacher_only=True)
    with db() as con:
        if not con.execute("SELECT 1 FROM members m JOIN users u ON u.id=m.user_id WHERE m.class_id=? "
                           "AND m.user_id=? AND u.role='student'", (class_id, student_id)).fetchone():
            raise Err(404, "not_found")
    with _lock, db() as con:
        con.execute("UPDATE users SET pass_hash=? WHERE id=?", (hash_secret(body.new_password), student_id))
        con.execute("DELETE FROM sessions WHERE user_id=?", (student_id,))
    return {"ok": True}


@app.post("/api/classes/{class_id}/assignments")
def create_assignment(class_id: int, body: AssignmentIn, user=Depends(need_role("teacher", "admin"))):
    get_class(class_id, user, teacher_only=True)
    with _lock, db() as con:
        cur = con.execute("INSERT INTO assignments(class_id,title,task,correct_answer,subject,language,created) "
                          "VALUES(?,?,?,?,?,?,?)", (class_id, body.title.strip(), body.task.strip(),
                                                    body.correct_answer.strip(), body.subject,
                                                    "kk" if body.language == "kk" else "ru", time.time()))
    return {"id": cur.lastrowid}


@app.delete("/api/assignments/{aid}")
def delete_assignment(aid: int, user=Depends(need_role("teacher", "admin"))):
    a = get_assignment(aid)
    get_class(a["class_id"], user, teacher_only=True)
    with _lock, db() as con:
        con.execute("DELETE FROM assignments WHERE id=?", (aid,))
    return {"ok": True}


def get_assignment(aid: int) -> dict:
    with db() as con:
        a = con.execute("SELECT * FROM assignments WHERE id=?", (aid,)).fetchone()
    if not a:
        raise Err(404, "not_found")
    return dict(a)


@app.get("/api/classes/{class_id}/assignments")
def list_assignments(class_id: int, user=Depends(need_user)):
    c = get_class(class_id, user)
    is_teacher = user["role"] == "admin" or c["teacher_id"] == user["id"]
    with db() as con:
        rows = con.execute("SELECT * FROM assignments WHERE class_id=? ORDER BY created DESC", (class_id,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            if not is_teacher:
                d.pop("correct_answer")  # ученику верный ответ не отдаём никогда
                s = con.execute("SELECT points, attempts, solved FROM scores WHERE assignment_id=? AND user_id=?",
                                (d["id"], user["id"])).fetchone()
                d["my"] = dict(s) if s else {"points": None, "attempts": 0, "solved": 0}
            out.append(d)
    return {"assignments": out, "class": {"id": c["id"], "name": c["name"],
                                          "code": c["code"] if is_teacher else ""}}


# ===================================================================== репетитор

class TutorIn(BaseModel):
    task: str = Field(min_length=1, max_length=2000)
    student_answer: str = ""
    subject: str = "math"
    language: str = "ru"


class AnswerIn(BaseModel):
    answer: str = Field(min_length=1, max_length=200)
    language: str | None = None


CLAUDE_SYSTEM = """You are a patient tutor for high-school (ENT exam) and first-year university students in math, physics, chemistry and informatics.
ABSOLUTE RULE: never reveal the final answer — not as a number, fraction, rounded value, word or option letter. Never finish the last computation. Show the method only.
Write every visible field strictly in {lang_name}.
Return ONLY a JSON object:
{{"final_answer": "the short final answer (hidden from the student)",
  "student_correct": true | false | null,
  "diagnosis": "1-2 sentences: what exactly the student did wrong (if no student answer: the key idea of the task; if correct: confirm and briefly say why)",
  "hint_steps": ["2-4 short steps that lead to the solution without the answer"],
  "check_question": "a question the student can use to check themselves"}}"""

FALLBACK = {
    "ru": {"diagnosis": "Давай разберём решение по шагам — где-то закралась ошибка.",
           "hint_steps": ["Выпиши, что дано и что нужно найти.",
                          "Вспомни правило или формулу, которая связывает эти величины.",
                          "Проверь каждое вычисление и единицы измерения."],
           "check_question": "Если подставить твой результат в условие, всё сойдётся?"},
    "kk": {"diagnosis": "Шешуді қадам бойынша талдайық — бір жерде қате бар.",
           "hint_steps": ["Не берілгенін және нені табу керегін жаз.",
                          "Осы шамаларды байланыстыратын ереже немесе формуланы еске түсір.",
                          "Әр есептеуді және өлшем бірліктерін тексер."],
           "check_question": "Нәтижеңді шартқа қойсаң, бәрі сәйкес келе ме?"},
}


def _json_from(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}


def ask_claude(task, student_answer, subject, lang, correct_answer="") -> dict:
    key = setting("anthropic_key")
    if not key:
        raise Err(503, "no_api_key")
    user = (f"Subject: {subject}\nTask: {task}\n"
            f"Student answer: {student_answer or '(not given — the student asks for help)'}\n")
    if correct_answer:
        user += f"Reference answer (secret, for checking only): {correct_answer}\n"
    resp = requests.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": setting("anthropic_model", "claude-haiku-5-5"), "max_tokens": 1200,
              "system": CLAUDE_SYSTEM.format(lang_name="Kazakh (қазақ тілі)" if lang == "kk" else "Russian"),
              "messages": [{"role": "user", "content": user}]})
    if resp.status_code != 200:
        raise HTTPException(502, f"Anthropic: {resp.text[:300]}")
    text = "".join(b.get("text", "") for b in resp.json().get("content", []))
    return _json_from(text)


def ask_local(task, student_answer, subject, lang, correct_answer="") -> dict:
    url = setting("tutor_url", "http://localhost:8000").rstrip("/") + "/tutor"
    resp = requests.post(url, timeout=35, json={
        "subject": subject, "language": lang, "task": task,
        "correct_answer": correct_answer or "?", "student_answer": student_answer or "?"})
    if resp.status_code != 200:
        raise HTTPException(502, f"tutor: {resp.text[:300]}")
    return resp.json()


_qwen = None
_qwen_lock = threading.Lock()


def ask_qwen(task, student_answer, subject, lang, correct_answer="") -> dict:
    """Qwen3.5-0.8B внутри приложения — тот же конвейер, что в сервисе для жюри (app/tutor.py):
    промпт → модель → проверка утечки и языка → повтор → санитайзер."""
    global _qwen
    if not qwen_available():
        raise Err(503, "qwen_not_installed")
    with _qwen_lock:
        if _qwen is None:
            os.environ.setdefault("MODEL_ID", "Qwen/Qwen3.5-0.8B")
            from app.tutor import Tutor
            _qwen = Tutor(backend="hf", fewshot_k=int(os.getenv("FEWSHOT_K", "1")))
        row = {"subject": subject, "language": lang, "task": task,
               "correct_answer": correct_answer or "?", "student_answer": student_answer or "?"}
        ans, _raw = _qwen.answer(row)
    return ans.to_dict()


def tutor_reply(task, student_answer, subject, lang, correct_answer="") -> dict:
    """Подсказка без ответа. Верный ответ (известный или вычисленный Claude) маскируется."""
    lang = "kk" if lang == "kk" else "ru"
    mode = setting("mode", "local")
    try:
        ask = {"claude": ask_claude, "qwen": ask_qwen}.get(mode, ask_local)
        data = ask(task, student_answer, subject, lang, correct_answer)
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 — сеть, таймаут, сервис не запущен
        raise Err(503, "tutor_unavailable")
    secret = correct_answer or str(data.get("final_answer") or "")
    student_right = bool(student_answer) and bool(secret) and is_same_answer(student_answer, secret)
    fb = FALLBACK[lang]
    masked = False

    def clean(text):
        nonlocal masked
        text = str(text or "").strip()
        if secret and not student_right and leaks_answer_strict(text, secret, task):
            text = mask_answer(text, secret, task)
            masked = True
            if leaks_answer_strict(text, secret, task):
                return ""
        return text

    hints = [h for h in (clean(h) for h in (data.get("hint_steps") or [])) if h][:4]
    for h in fb["hint_steps"]:
        if len(hints) >= 2:
            break
        hints.append(h)
    return {"diagnosis": clean(data.get("diagnosis")) or fb["diagnosis"], "hint_steps": hints,
            "check_question": clean(data.get("check_question")) or fb["check_question"],
            "student_correct": data.get("student_correct") if not correct_answer else student_right,
            "masked": masked, "mode": mode}


@app.post("/api/tutor")
def free_tutor(body: TutorIn, user=Depends(current_user)):
    """Свободная практика: доступна и гостям; ничего не записывается в журнал."""
    return tutor_reply(body.task, body.student_answer.strip(), body.subject, body.language)


@app.post("/api/assignments/{aid}/hint")
def assignment_hint(aid: int, body: TutorIn, user=Depends(need_user)):
    a = get_assignment(aid)
    get_class(a["class_id"], user)
    return tutor_reply(a["task"], body.student_answer.strip(), a["subject"], body.language or a["language"],
                       a["correct_answer"])


@app.post("/api/assignments/{aid}/answer")
def submit_answer(aid: int, body: AnswerIn, user=Depends(need_role("student"))):
    a = get_assignment(aid)
    get_class(a["class_id"], user)
    with _lock, db() as con:
        s = con.execute("SELECT * FROM scores WHERE assignment_id=? AND user_id=?", (aid, user["id"])).fetchone()
        if s and s["solved"]:
            return {"correct": True, "already_solved": True, "points": s["points"], "attempt": s["attempts"]}
        attempt = (s["attempts"] if s else 0) + 1
        correct = is_same_answer(body.answer, a["correct_answer"])
        points = POINTS.get(attempt, 0) if correct else 0
        con.execute("INSERT INTO attempts(assignment_id,user_id,answer,correct,created) VALUES(?,?,?,?,?)",
                    (aid, user["id"], body.answer.strip(), int(correct), time.time()))
        con.execute("INSERT INTO scores VALUES(?,?,?,?,?,?) ON CONFLICT(assignment_id,user_id) DO UPDATE SET "
                    "points=excluded.points, attempts=excluded.attempts, solved=excluded.solved, "
                    "updated=excluded.updated", (aid, user["id"], points, attempt, int(correct), time.time()))
    result = {"correct": correct, "attempt": attempt, "points": points,
              "max_points_now": POINTS.get(attempt + 1, 0)}
    if not correct:
        try:
            result["tutor"] = tutor_reply(a["task"], body.answer, a["subject"], body.language or a["language"],
                                          a["correct_answer"])
        except Exception as exc:  # noqa: BLE001 — попытка уже записана, ответ всё равно возвращаем
            result["tutor_error"] = str(getattr(exc, "detail", "tutor_unavailable"))
    return result


# ===================================================================== журнал и рейтинг

def journal_data(class_id: int) -> tuple[list, list]:
    with db() as con:
        assigns = [dict(r) for r in con.execute(
            "SELECT id, title, subject FROM assignments WHERE class_id=? ORDER BY created", (class_id,))]
        students = [dict(r) for r in con.execute(
            "SELECT u.id, u.full_name, u.login FROM members m JOIN users u ON u.id=m.user_id "
            "WHERE m.class_id=? AND u.role='student' ORDER BY u.full_name", (class_id,))]
        for st in students:
            st["scores"] = {}
            for r in con.execute("SELECT s.assignment_id, s.points, s.attempts, s.solved FROM scores s "
                                 "JOIN assignments a ON a.id=s.assignment_id WHERE a.class_id=? AND s.user_id=?",
                                 (class_id, st["id"])):
                st["scores"][str(r["assignment_id"])] = {"points": r["points"], "attempts": r["attempts"],
                                                         "solved": r["solved"]}
            st["total"] = sum(v["points"] for v in st["scores"].values())
            st["solved"] = sum(v["solved"] for v in st["scores"].values())
            st["max"] = 3 * len(assigns)
            st["percent"] = round(100 * st["total"] / st["max"]) if assigns else 0
    ranked = sorted(students, key=lambda s: (-s["total"], -s["solved"], s["full_name"]))
    for i, s in enumerate(ranked, 1):
        s["rank"] = i
    return assigns, students


@app.get("/api/classes/{class_id}/journal")
def journal(class_id: int, user=Depends(need_user)):
    c = get_class(class_id, user)
    assigns, students = journal_data(class_id)
    if user["role"] == "student" and c["teacher_id"] != user["id"]:
        students = [s for s in students if s["id"] == user["id"]]  # ученик видит только себя
        for s in students:
            s["class_size"] = len(journal_data(class_id)[1])
    return {"class": {"id": c["id"], "name": c["name"]}, "assignments": assigns, "students": students}


SUBJECT_NAMES = {"ru": {"math": "математика", "physics": "физика", "chemistry": "химия", "informatics": "информатика"},
                 "kk": {"math": "математика", "physics": "физика", "chemistry": "химия", "informatics": "информатика"}}


def recommendations(student: dict, assigns: list, lang: str) -> list[str]:
    """Правила: что повторить и как заниматься, по слабым заданиям ученика."""
    kk = lang == "kk"
    weak, missing, subjects = [], [], {}
    for a in assigns:
        s = student["scores"].get(str(a["id"]))
        if not s:
            missing.append(a["title"])
        elif s["points"] <= 1:
            weak.append(a["title"])
            subjects[a["subject"]] = subjects.get(a["subject"], 0) + 1
    tips = []
    if missing:
        tips.append((f"Орындалмаған тапсырмалар: {', '.join(missing[:4])}. Олардан баста." if kk else
                     f"Не начаты задания: {', '.join(missing[:4])}. Начни с них."))
    if weak:
        tips.append((f"Қайта шеш: {', '.join(weak[:4])} — алдымен роботтан 1-кеңесті сұра, сосын ғана жауап бер."
                     if kk else f"Перереши: {', '.join(weak[:4])} — сначала попроси у робота первую подсказку "
                                f"и только потом отправляй ответ."))
    for subj, _ in sorted(subjects.items(), key=lambda x: -x[1])[:2]:
        name = SUBJECT_NAMES["kk" if kk else "ru"].get(subj, subj)
        tips.append((f"{name.capitalize()}: тақырыптың негізгі ережелері мен формулаларын қайтала, 3 ұқсас есеп шығар."
                     if kk else f"{name.capitalize()}: повтори основные правила и формулы темы, реши 3 похожие задачи."))
    tips.append("Жауапты жібермес бұрын оны шартқа қойып тексер — бұл 3 ұпай алуға көмектеседі." if kk else
                "Перед отправкой ответа подставь его в условие — это помогает получить 3 балла с первой попытки.")
    return tips


@app.get("/api/classes/{class_id}/rating")
def rating(class_id: int, n: int = 5, lang: str = "ru", user=Depends(need_role("teacher", "admin"))):
    get_class(class_id, user, teacher_only=True)
    assigns, students = journal_data(class_id)
    ranked = sorted(students, key=lambda s: s["rank"])
    top = ranked[:n]
    bottom = sorted(ranked, key=lambda s: s["rank"], reverse=True)[:n]
    slim = lambda s: {k: s[k] for k in ("id", "full_name", "login", "total", "solved", "max", "percent", "rank")}  # noqa: E731
    return {"top": [slim(s) for s in top],
            "bottom": [dict(slim(s), recommendations=recommendations(s, assigns, lang)) for s in bottom]}


@app.post("/api/classes/{class_id}/students/{student_id}/ai_advice")
def ai_advice(class_id: int, student_id: int, lang: str = "ru", user=Depends(need_role("teacher", "admin"))):
    """Персональная рекомендация от Claude (если подключён ключ); иначе — правила."""
    get_class(class_id, user, teacher_only=True)
    assigns, students = journal_data(class_id)
    st = next((s for s in students if s["id"] == student_id), None)
    if not st:
        raise Err(404, "not_found")
    rules = recommendations(st, assigns, lang)
    if not setting("anthropic_key"):
        return {"advice": rules, "source": "rules"}
    summary = [{"title": a["title"], "subject": a["subject"],
                "points": (st["scores"].get(str(a["id"])) or {}).get("points"),
                "attempts": (st["scores"].get(str(a["id"])) or {}).get("attempts", 0)} for a in assigns]
    resp = requests.post("https://api.anthropic.com/v1/messages", timeout=60, headers={
        "x-api-key": setting("anthropic_key"), "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": setting("anthropic_model", "claude-haiku-5-5"), "max_tokens": 600,
              "messages": [{"role": "user", "content":
                            f"Ты методист. Баллы ученика (3 — с 1-й попытки, 0 — не решил): "
                            f"{json.dumps(summary, ensure_ascii=False)}. Дай 3–4 коротких доброжелательных "
                            f"рекомендации, что повторить и как заниматься. Язык: "
                            f"{'казахский' if lang == 'kk' else 'русский'}. Верни JSON-массив строк."}]})
    try:
        text = "".join(b.get("text", "") for b in resp.json().get("content", []))
        tips = json.loads(re.search(r"\[.*\]", text, re.S).group(0))
        return {"advice": [str(t) for t in tips][:5], "source": "claude"}
    except Exception:  # noqa: BLE001
        return {"advice": rules, "source": "rules"}


# ===================================================================== администратор

class RoleIn(BaseModel):
    role: str


class SettingsIn(BaseModel):
    mode: str | None = None
    anthropic_key: str | None = None
    anthropic_model: str | None = None
    tutor_url: str | None = None
    teacher_code: str | None = None


@app.get("/api/admin/users")
def admin_users(user=Depends(need_role("admin"))):
    with db() as con:
        rows = con.execute("SELECT id, login, full_name, role, created FROM users ORDER BY created DESC").fetchall()
    return {"users": [dict(r) for r in rows]}


@app.post("/api/admin/users/{uid}/role")
def admin_role(uid: int, body: RoleIn, user=Depends(need_role("admin"))):
    if body.role not in ("student", "teacher", "admin") or uid == user["id"]:
        raise Err(400, "bad_role")
    with _lock, db() as con:
        con.execute("UPDATE users SET role=? WHERE id=?", (body.role, uid))
    return {"ok": True}


@app.post("/api/admin/users/{uid}/password")
def admin_password(uid: int, body: ResetIn, user=Depends(need_role("admin"))):
    with _lock, db() as con:
        con.execute("UPDATE users SET pass_hash=? WHERE id=?", (hash_secret(body.new_password), uid))
        con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
    return {"ok": True}


@app.delete("/api/admin/users/{uid}")
def admin_delete(uid: int, user=Depends(need_role("admin"))):
    if uid == user["id"]:
        raise Err(400, "bad_role")
    with _lock, db() as con:
        con.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True}


@app.get("/api/admin/settings")
def admin_get_settings(user=Depends(need_role("admin"))):
    key = setting("anthropic_key")
    return {"mode": setting("mode"), "anthropic_model": setting("anthropic_model"),
            "tutor_url": setting("tutor_url"), "teacher_code": setting("teacher_code"),
            "anthropic_key_set": bool(key), "anthropic_key_hint": ("…" + key[-4:]) if key else ""}


@app.post("/api/admin/settings")
def admin_set_settings(body: SettingsIn, user=Depends(need_role("admin"))):
    with _lock, db() as con:
        for k, v in body.model_dump().items():
            if v is None:
                continue
            if k == "mode" and v not in ("claude", "local", "qwen"):
                raise Err(400, "bad_mode")
            con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (k, v.strip()))
    return admin_get_settings(user)


@app.get("/api/config")
def public_config():
    return {"mode": setting("mode")}


# ===================================================================== фронтенд

@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


# своя 3D-модель: положите school/static/robot.glb — она заменит встроенного робота
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
