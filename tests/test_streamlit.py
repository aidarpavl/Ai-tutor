"""Streamlit-версия: python -m pytest -q tests/test_streamlit.py"""
import importlib
from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
APP = str(Path(__file__).resolve().parents[1] / "streamlit_app" / "streamlit_app.py")


@pytest.fixture()
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("SCHOOL_DB", str(tmp_path / "st.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TUTOR_URL", "http://localhost:8000")
    import school.server as s
    s = importlib.reload(s)
    monkeypatch.setattr(s, "ask_local", lambda task, sa, subj, lang, ca="": {
        "diagnosis": "Қате бар" if lang == "kk" else "Есть ошибка", "hint_steps": ["Шаг 1", f"Получишь {ca}"],
        "check_question": "Почему?"})
    return s


def run(x):
    at = x.run(timeout=30)          # x — AppTest или виджет после click()/set_value()
    assert not at.exception, [e.value for e in at.exception]
    return at


def btn(at, label):
    return next(b for b in at.button if label in b.label)


def test_guest_hint(srv):
    at = run(st_testing.AppTest.from_file(APP))
    assert "Робот-ұстаз" in at.markdown[1].value          # казахский по умолчанию
    run(btn(at, "Қонақ").click())
    at.text_area[0].set_value("2 + 3 = ?")
    at.text_input[0].set_value("6")
    run(btn(at, "Кеңес").click())
    assert at.session_state.answer["hint_steps"] and at.session_state.speak["items"]


def test_teacher_student_flow(srv):
    adm = srv.login(srv.LoginIn(login="admin", password="admin-pass", admin=True))
    admin = srv.current_user("Bearer " + adm["token"])
    code = srv.admin_get_settings(user=admin)["teacher_code"]

    # учитель регистрируется через интерфейс
    at = run(st_testing.AppTest.from_file(APP))
    at.sidebar.radio[0].set_value("Русский"); run(at)
    f = at.text_input
    f[2].set_value("Айгерим"); f[3].set_value("teach1"); f[4].set_value("teach123"); f[5].set_value(code)
    at.radio[0].set_value("Учитель")
    run(btn(at, "Зарегистрироваться").click())
    assert at.session_state.recovery_code
    run(btn(at, "Сохранил").click())
    teacher = srv.current_user("Bearer " + at.session_state.token)
    assert teacher["role"] == "teacher"
    cls = srv.create_class(srv.ClassIn(name="11А"), user=teacher)
    srv.create_assignment(cls["id"], srv.AssignmentIn(title="Импульс", task="8 кг · 4 м/с", correct_answer="2,13"), user=teacher)

    # ученик: регистрация → класс по коду → решение (2-я попытка = 2 балла)
    st_ = run(st_testing.AppTest.from_file(APP))
    st_.sidebar.radio[0].set_value("Русский"); run(st_)
    f = st_.text_input
    f[2].set_value("Дана"); f[3].set_value("dana1"); f[4].set_value("pass123")
    run(btn(st_, "Зарегистрироваться").click())
    run(btn(st_, "Сохранил").click())
    st_.sidebar.radio[1].set_value("🏫 Классы"); run(st_)
    st_.text_input[0].set_value(cls["code"]); run(btn(st_, "Подключиться").click())
    run(btn(st_, "Решать").click())
    assert st_.session_state.nav == "robot" and st_.session_state.assign
    st_.text_input[0].set_value("2,92"); run(btn(st_, "Проверить").click())
    assert st_.session_state.banner[0] is False and "2,13" not in str(st_.session_state.answer)
    st_.text_input[0].set_value("2.13"); run(btn(st_, "Проверить").click())
    assert st_.session_state.banner[0] is True and st_.session_state.celebrate

    j = srv.journal(cls["id"], user=teacher)
    assert j["students"][0]["total"] == 2

    # журнал и рейтинг у учителя
    at.sidebar.radio[1].set_value("🏫 Классы"); run(at)
    assert len(at.dataframe) == 1
    run(btn(at, "Топ лучших").click())
    assert any("Дана" in m.value for m in at.markdown)


def test_admin_login_tab(srv):
    at = run(st_testing.AppTest.from_file(APP))
    at.sidebar.radio[0].set_value("Русский"); run(at)
    pw = [t for t in at.text_input if t.label == "Пароль"]
    at.text_input[-2].set_value("admin"); at.text_input[-1].set_value("admin-pass")
    run(btn(at, "Войти как администратор").click())
    assert srv.current_user("Bearer " + at.session_state.token)["role"] == "admin"
    assert "👥 Пользователи" in at.sidebar.radio[1].options
    assert pw


def test_guest_hint_renders_while_voice_is_pending(srv, monkeypatch):
    from concurrent.futures import Future

    job = Future()
    monkeypatch.setenv("AZURE_SPEECH_KEY", "test-key")
    monkeypatch.setenv("AZURE_SPEECH_REGION", "eastus")
    monkeypatch.setattr("school.voice.submit_voice", lambda text, language="kk": job)
    at = run(st_testing.AppTest.from_file(APP))
    run(btn(at, "Қонақ").click())
    at.text_area[0].set_value("2 + 3 = ?")
    run(btn(at, "Кеңес").click())
    assert at.session_state.speak["pending"]
    assert at.session_state.answer["hint_steps"]
    assert any("Қате бар" in item.value for item in at.markdown)
    job.set_exception(RuntimeError("voice unavailable"))
    run(at)
    assert not at.session_state.speak["pending"]
    assert at.session_state.answer["hint_steps"]
