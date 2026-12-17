"""Тесты школьной платформы: python -m pytest -q tests/test_school.py"""
import importlib
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TUTOR_URL", "http://localhost:8000")
    import school.server as s
    s = importlib.reload(s)
    # репетитор подменяем: без сети и модели
    monkeypatch.setattr(s, "ask_local", lambda task, sa, subj, lang, ca="": {
        "diagnosis": f"Ошибка, верно {ca}", "hint_steps": ["Шаг 1", f"Получишь {ca}"], "check_question": "Почему?"})
    return TestClient(s.app), s


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_full_flow(client):
    c, s = client
    # админ: отдельный вход; обычный вход для админа запрещён
    assert c.post("/api/login", json={"login": "admin", "password": "admin-pass"}).status_code == 403
    adm = c.post("/api/login", json={"login": "admin", "password": "admin-pass", "admin": True}).json()["token"]
    code = c.get("/api/admin/settings", headers=auth(adm)).json()["teacher_code"]

    # учитель регистрируется по коду учителя
    assert c.post("/api/register", json={"login": "teach1", "password": "secret1", "full_name": "Учитель",
                                         "role": "teacher", "teacher_code": "WRONG"}).status_code == 403
    t = c.post("/api/register", json={"login": "teach1", "password": "secret1", "full_name": "Учитель",
                                      "role": "teacher", "teacher_code": code}).json()["token"]
    cls = c.post("/api/classes", json={"name": "11А"}, headers=auth(t)).json()
    aid = c.post(f"/api/classes/{cls['id']}/assignments", headers=auth(t), json={
        "title": "Импульс", "task": "8 кг, 4 м/с и 7 кг. Скорость?", "correct_answer": "2,13",
        "subject": "physics", "language": "ru"}).json()["id"]
    aid2 = c.post(f"/api/classes/{cls['id']}/assignments", headers=auth(t), json={
        "title": "Дроби", "task": "1/3 + 1/4", "correct_answer": "7/12"}).json()["id"]

    # ученики: регистрация, вход по коду класса
    toks = {}
    for login in ("aaa1", "bbb2", "ccc3"):
        r = c.post("/api/register", json={"login": login, "password": "pass123", "full_name": login.upper()}).json()
        toks[login] = r["token"]
        assert r["recovery_code"]
        assert c.post("/api/classes/join", json={"code": cls["code"].lower()}, headers=auth(r["token"])).status_code == 200

    # ученик не видит верный ответ
    lst = c.get(f"/api/classes/{cls['id']}/assignments", headers=auth(toks["aaa1"])).json()["assignments"]
    assert all("correct_answer" not in a for a in lst)

    # a1: с первой попытки → 3
    r = c.post(f"/api/assignments/{aid}/answer", json={"answer": "2.13"}, headers=auth(toks["aaa1"])).json()
    assert r["correct"] and r["points"] == 3
    # b2: ошибка, ошибка, верно → 1; подсказка без утечки
    r = c.post(f"/api/assignments/{aid}/answer", json={"answer": "2,92"}, headers=auth(toks["bbb2"])).json()
    assert not r["correct"] and "2,13" not in str(r["tutor"]) and r["tutor"]["masked"]
    c.post(f"/api/assignments/{aid}/answer", json={"answer": "3"}, headers=auth(toks["bbb2"]))
    r = c.post(f"/api/assignments/{aid}/answer", json={"answer": "2,13"}, headers=auth(toks["bbb2"])).json()
    assert r["points"] == 1
    # c3: 4 неверных → 0, на 5-й верно → всё равно 0
    for _ in range(4):
        c.post(f"/api/assignments/{aid}/answer", json={"answer": "1"}, headers=auth(toks["ccc3"]))
    assert c.post(f"/api/assignments/{aid}/answer", json={"answer": "2,13"}, headers=auth(toks["ccc3"])).json()["points"] == 0
    # a1: вторая задача со 2-й попытки → 2
    c.post(f"/api/assignments/{aid2}/answer", json={"answer": "2/7"}, headers=auth(toks["aaa1"]))
    assert c.post(f"/api/assignments/{aid2}/answer", json={"answer": "7/12"}, headers=auth(toks["aaa1"])).json()["points"] == 2

    # журнал учителя
    j = c.get(f"/api/classes/{cls['id']}/journal", headers=auth(t)).json()
    tot = {s_["login"]: s_["total"] for s_ in j["students"]}
    assert tot == {"aaa1": 5, "bbb2": 1, "ccc3": 0}
    # ученик видит только себя
    assert len(c.get(f"/api/classes/{cls['id']}/journal", headers=auth(toks["bbb2"])).json()["students"]) == 1

    # рейтинг
    rt = c.get(f"/api/classes/{cls['id']}/rating?n=2&lang=kk", headers=auth(t)).json()
    assert [x["login"] for x in rt["top"]] == ["aaa1", "bbb2"]
    assert rt["bottom"][0]["login"] == "ccc3" and rt["bottom"][0]["recommendations"]
    assert c.get(f"/api/classes/{cls['id']}/rating", headers=auth(toks["aaa1"])).status_code == 403


def test_recovery_and_guest(client):
    c, s = client
    r = c.post("/api/register", json={"login": "kid", "password": "pass123", "full_name": "Kid"}).json()
    assert c.post("/api/recover", json={"login": "kid", "recovery_code": "AAAA-BBBB-CCCC",
                                        "new_password": "newpass1"}).status_code == 401
    r2 = c.post("/api/recover", json={"login": "kid", "recovery_code": r["recovery_code"].lower(),
                                      "new_password": "newpass1"}).json()
    assert r2["recovery_code"] != r["recovery_code"]
    assert c.post("/api/login", json={"login": "kid", "password": "pass123"}).status_code == 401
    assert c.post("/api/login", json={"login": "KID", "password": "newpass1"}).status_code == 200
    # гость: подсказка без входа, в журнал ничего
    g = c.post("/api/tutor", json={"task": "2+3", "student_answer": "6"})
    assert g.status_code == 200 and g.json()["hint_steps"]
    assert c.post("/api/register", json={"login": "kid", "password": "pass123", "full_name": "Xx"}).status_code == 409


def test_tutor_down_keeps_attempt(client, monkeypatch):
    c, s = client
    def boom(*a, **k):
        raise ConnectionError("down")
    monkeypatch.setattr(s, "ask_local", boom)
    adm = c.post("/api/login", json={"login": "admin", "password": "admin-pass", "admin": True}).json()["token"]
    code = c.get("/api/admin/settings", headers=auth(adm)).json()["teacher_code"]
    t = c.post("/api/register", json={"login": "teach2", "password": "secret1", "full_name": "Учитель",
                                      "role": "teacher", "teacher_code": code}).json()["token"]
    cls = c.post("/api/classes", json={"name": "10Б"}, headers=auth(t)).json()
    aid = c.post(f"/api/classes/{cls['id']}/assignments", headers=auth(t),
                 json={"title": "x", "task": "2+2", "correct_answer": "4"}).json()["id"]
    st = c.post("/api/register", json={"login": "stud9", "password": "pass123", "full_name": "Ученик"}).json()["token"]
    c.post("/api/classes/join", json={"code": cls["code"]}, headers=auth(st))
    r = c.post(f"/api/assignments/{aid}/answer", json={"answer": "5"}, headers=auth(st))
    assert r.status_code == 200
    body = r.json()
    assert body["attempt"] == 1 and not body["correct"]
    assert body["tutor"]["mode"] == "offline" and body["tutor"]["hint_steps"]
    hint = c.post("/api/tutor", json={"task": "2+2", "language": "kk"})
    assert hint.status_code == 200 and hint.json()["mode"] == "offline"
    assert hint.json()["hint_steps"][0].startswith("Не берілгенін")
    correct = c.post(f"/api/assignments/{aid}/answer", json={"answer": "4"}, headers=auth(st))
    assert correct.json()["points"] == 2


def test_offline_hints_and_provider_recovery(client, monkeypatch):
    c, s = client
    monkeypatch.delenv("TUTOR_URL")
    monkeypatch.setattr(s, "DB_PATH", s.DB_PATH + ".fresh")
    s.init_db()
    assert s.setting("mode") == "offline"

    task = {"task": "2+2", "language": "kk"}
    r = c.post("/api/tutor", json=task)
    assert r.status_code == 200 and r.json()["mode"] == "offline"

    adm = c.post("/api/login", json={"login": "admin", "password": "admin-pass", "admin": True}).json()["token"]
    settings = "/api/admin/settings"
    assert c.post(settings, headers=auth(adm), json={"mode": "claude"}).status_code == 200
    assert c.post("/api/tutor", json=task).json()["mode"] == "offline"

    assert c.post(settings, headers=auth(adm), json={"mode": "local"}).status_code == 200
    healthy_provider = s.ask_local
    monkeypatch.setattr(s, "ask_local", lambda *args: {"hint_steps": "invalid response"})
    assert c.post("/api/tutor", json=task).json()["mode"] == "offline"
    assert c.get(settings, headers=auth(adm)).json()["mode"] == "local"

    monkeypatch.setattr(s, "ask_local", healthy_provider)
    r = c.post("/api/tutor", json=task)
    assert r.status_code == 200 and r.json()["mode"] == "local"


def test_admin_secret_updates_existing_database(client, monkeypatch):
    c, s = client
    endpoint = "/api/login"
    credentials = {"login": "admin", "password": "admin-pass", "admin": True}
    first = c.post(endpoint, json=credentials)
    assert first.status_code == 200
    original_token = first.json()["token"]
    original_user = first.json()["user"]

    monkeypatch.setenv("ADMIN_PASSWORD", "new-secret-42")
    s.init_db()
    assert c.post(endpoint, json=credentials).status_code == 401
    assert c.get("/api/me", headers=auth(original_token)).status_code == 401
    credentials["password"] = "new-secret-42"
    updated = c.post(endpoint, json=credentials)
    assert updated.status_code == 200
    assert updated.json()["user"] == original_user

    assert c.post("/api/password", headers=auth(updated.json()["token"]), json={
        "old_password": "new-secret-42", "new_password": "chosen-in-app",
    }).status_code == 200
    s.init_db()
    credentials["password"] = "chosen-in-app"
    assert c.post(endpoint, json=credentials).status_code == 200


def test_hint_is_returned_before_cloud_speech(client, monkeypatch):
    c, s = client
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "eastus")

    def unavailable(text, language="kk"):
        return None

    monkeypatch.setattr(s, "submit_voice", unavailable)
    answer = c.post("/api/tutor", json={"task": "2+3", "language": "kk"})
    assert answer.status_code == 200
    data = answer.json()
    assert data["hint_steps"] and "voice_audio" not in data
    ticket = data["voice_ticket"]
    assert c.post("/api/voice", json={**ticket, "text": "other text"}).status_code == 403
    assert c.post("/api/voice", json=ticket).status_code == 503


def test_rejected_panel_key_falls_back_to_secrets_key(client, monkeypatch):
    """Ключ из админ-панели отклонён (401) → берётся ключ из Secrets; ключ очищается от мусора."""
    c, s = client
    monkeypatch.setenv("ANTHROPIC_API_KEY", ' "sk-ant-good-1234"\n')
    with s.db() as con:
        con.execute("INSERT INTO settings(key,value) VALUES('anthropic_key','sk-ant-bad-0000') "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    used = []

    class R:
        def __init__(self, code, body): self.status_code, self._b = code, body
        def json(self): return self._b

    def fake_post(url, timeout=None, json=None, headers=None):
        used.append(headers["x-api-key"])
        if headers["x-api-key"] != "sk-ant-good-1234":
            return R(401, {"error": {"message": "invalid x-api-key"}})
        return R(200, {"content": [{"type": "text", "text":
                 '{"final_answer":"5","diagnosis":"Д","hint_steps":["a","b"],"check_question":"?"}'}]})

    monkeypatch.setattr(s.requests, "post", fake_post)
    assert s.ask_claude("2+3", "6", "math", "ru")["hint_steps"] == ["a", "b"]
    assert used == ["sk-ant-bad-0000", "sk-ant-good-1234"]

    monkeypatch.setenv("ANTHROPIC_API_KEY", "wrong-key")
    used.clear()
    import pytest
    with pytest.raises(RuntimeError) as e:
        s.ask_claude("2+3", "6", "math", "ru")
    assert "401" in str(e.value) and "sk-ant-" in str(e.value) and "console.anthropic.com" in str(e.value)
    assert s.clean_key(' Bearer sk-ant-x​\n') == "sk-ant-x"


def test_local_service_down_explains_and_lists_all_sources(tmp_path, monkeypatch):
    """Режим «Qwen на отдельном сервисе», localhost недоступен, ключа нет: подсказка всё равно есть,
    админ видит обе причины, проверка показывает каждый источник."""
    import importlib
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "l.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TUTOR_URL", raising=False)
    import school.server as s
    s = importlib.reload(s)

    def refused(*a, **k):
        raise s.requests.ConnectionError("Connection refused")

    monkeypatch.setattr(s.requests, "post", refused)
    with s.db() as con:
        con.execute("UPDATE settings SET value='local' WHERE key='mode'")
    reply = s.tutor_reply("2+3", "6", "math", "ru")
    assert reply["mode"] == "offline" and reply["hint_steps"]
    modes = [f["mode"] for f in s.LAST_ERROR["all"]]
    assert modes == ["local", "claude"]
    assert "localhost" in s.LAST_ERROR["all"][0]["error"] and "Claude API" in s.LAST_ERROR["all"][0]["error"]
    assert "ANTHROPIC_API_KEY" in s.LAST_ERROR["all"][1]["error"]

    admin = s.current_user("Bearer " + s.login(s.LoginIn(login="admin", password="admin-pass", admin=True))["token"])
    r = s.admin_test_tutor(user=admin)
    assert [c["mode"] for c in r["checks"]] == ["claude", "local", "qwen"] and r["working"] is None


def test_admin_secret_password_always_works(tmp_path, monkeypatch):
    """База создана раньше (пароль админа случайный), потом в Secrets задали ADMIN_PASSWORD:
    вход по паролю из Secrets работает; ADMIN_USERNAME понимается; чужой пароль — нет."""
    import importlib
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "a.db"))
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_LOGIN", raising=False)
    import school.server as s
    s = importlib.reload(s)                                   # админ создан со случайным паролем
    with s.db() as con:                                       # имитируем «пароль сменили в приложении»
        con.execute("UPDATE users SET pass_hash=? WHERE role='admin'", (s.hash_secret("old-in-app"),))
    monkeypatch.setenv("ADMIN_PASSWORD", " Secret-123 ")
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    r = s.login(s.LoginIn(login="admin", password="Secret-123", admin=True))
    assert r["user"]["role"] == "admin"
    assert s.login(s.LoginIn(login="ADMIN", password="old-in-app", admin=True))["user"]["role"] == "admin"
    import pytest
    with pytest.raises(s.HTTPException) as e:
        s.login(s.LoginIn(login="admin", password="wrong", admin=True))
    assert e.value.detail == "bad_credentials"
    with pytest.raises(s.HTTPException) as e:                 # обычный вход для админа — через вкладку «Админ»
        s.login(s.LoginIn(login="admin", password="Secret-123", admin=False))
    with pytest.raises(s.HTTPException) as e:
        s.register(s.RegisterIn(login="admin", password="xxxxxx", full_name="Хакер"))
    assert e.value.detail == "login_taken"


def test_admin_created_from_secret_if_missing(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "b.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "first-pass")
    import school.server as s
    s = importlib.reload(s)
    with s.db() as con:                                       # админа удалили / переименовали
        con.execute("UPDATE users SET login='other_admin' WHERE role='admin'")
    monkeypatch.setenv("ADMIN_LOGIN", "boss")
    monkeypatch.setenv("ADMIN_PASSWORD", "boss-pass")
    assert s.login(s.LoginIn(login="boss", password="boss-pass", admin=True))["user"]["role"] == "admin"
