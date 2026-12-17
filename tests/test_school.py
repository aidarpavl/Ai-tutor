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
    assert r.status_code == 200 and r.json()["tutor_error"] == "tutor_unavailable"
    assert c.post("/api/tutor", json={"task": "2+2"}).status_code == 503
