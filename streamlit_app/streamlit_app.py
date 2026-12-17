"""🤖 Робот-ұстаз — Streamlit-версия школьной платформы.

Запуск локально:   streamlit run streamlit_app/streamlit_app.py   (в репозитории ai-tutor: streamlit run app.py)
Streamlit Cloud:   Main file path = streamlit_app/streamlit_app.py  (в репозитории ai-tutor: app.py)
                   Secrets: ANTHROPIC_API_KEY, ADMIN_PASSWORD (см. .streamlit/secrets.toml.example)

Логика (аккаунты, классы, баллы 3/2/1/0, журнал, рейтинг, подсказки без ответа) — та же, что в
school/server.py: функции вызываются напрямую, база — та же SQLite. Робот — компонент
streamlit_app/robot_component (озвучивает подсказки, меняет позы и слушает микрофон).
"""
from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

HERE = Path(__file__).resolve().parent
ROOT = next(p for p in (HERE, HERE.parent) if (p / "school" / "server.py").exists())   # корень проекта
sys.path.insert(0, str(ROOT))

st.set_page_config(page_title="Робот-ұстаз", page_icon="🤖", layout="wide", initial_sidebar_state="auto")

# секреты Streamlit → переменные окружения (до импорта сервера)
for _k in ("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION", "ANTHROPIC_API_KEY", "ADMIN_PASSWORD", "ADMIN_LOGIN", "ADMIN_USERNAME", "TUTOR_URL", "SCHOOL_DB"):
    try:
        if _k in st.secrets and not os.environ.get(_k):
            os.environ[_k] = str(st.secrets[_k])
    except Exception:  # noqa: BLE001 — файла секретов может не быть
        pass
# ключ Anthropic мог быть сохранён в Secrets под другим именем или в разделе
if not os.environ.get("ANTHROPIC_API_KEY"):
    try:
        for _name in ("ANTHROPIC_API_KEY", "ANTHROPIC_KEY", "CLAUDE_API_KEY", "anthropic_api_key", "api_key"):
            if _name in st.secrets and str(st.secrets[_name]).strip():
                os.environ["ANTHROPIC_API_KEY"] = str(st.secrets[_name]); break
        for _sec in ("anthropic", "claude", "ANTHROPIC"):
            if not os.environ.get("ANTHROPIC_API_KEY") and _sec in st.secrets:
                _v = st.secrets[_sec]
                _k = (_v.get("api_key") or _v.get("ANTHROPIC_API_KEY") or _v.get("key")) if hasattr(_v, "get") else None
                if _k:
                    os.environ["ANTHROPIC_API_KEY"] = str(_k)
    except Exception:  # noqa: BLE001
        pass
os.environ.setdefault("SCHOOL_DB", str(ROOT / "school" / "school.db"))

from fastapi import HTTPException  # noqa: E402
from pydantic import ValidationError  # noqa: E402

import school.server as S  # noqa: E402
from school.voice import submit_voice  # noqa: E402

robot_component = components.declare_component("robot_ustaz", path=str(HERE / "robot_component"))

# ===================================================================== тексты ҚАЗ / РУС
TX = {
 "kk": dict(app="Робот-ұстаз", tagline="Жауапты айтпаймын — өзің шешуге көмектесемін", lang="🌐 Тіл", logout="Шығу",
  login_tab="Кіру", reg_tab="Тіркелу", forgot_tab="Құпиясөзді ұмыттым", admin_tab="Әкімші",
  login="Логин", password="Құпиясөз", sign_in="Кіру", full_name="Аты-жөні", login_rule="3–32 латын әрпі, сан, _ . -",
  role="Кім ретінде тіркелесіз", student="Оқушы", teacher="Мұғалім", teacher_code="Мұғалім коды (әкімшіден)",
  create_acc="Тіркелу", forgot_note="Тіркелгенде берілген қалпына келтіру кодын енгізіңіз. Код жоқ болса — мұғалім құпиясөзді жаңарта алады.",
  rec_code="Қалпына келтіру коды", new_pass="Жаңа құпиясөз", old_pass="Ескі құпиясөз", restore="Қалпына келтіру",
  admin_note="Тек әкімшіге арналған кіру.", admin_sign_in="Әкімші ретінде кіру",
  save_code="🔑 Қалпына келтіру кодын сақтаңыз — ол қайта көрсетілмейді:", saved_it="Сақтадым, жалғастыру",
  guest="👤 Қонақ ретінде кіру", guest_note="Қонақтың ұпайлары журналда сақталмайды.",
  guest_banner="Сіз қонақсыз: кеңестер жұмыс істейді, бірақ ұпайлар журналға жазылмайды.",
  nav_robot="🤖 Робот", nav_classes="🏫 Сыныптар", nav_users="👥 Пайдаланушылар", nav_settings="⚙️ Баптаулар",
  r_student="оқушы", r_teacher="мұғалім", r_admin="әкімші", r_guest="қонақ",
  subject="Пән", math="Математика", physics="Физика", chemistry="Химия", informatics="Информатика",
  task="Есеп немесе сұрақ", task_ph="Есепті жаз немесе роботтағы 🎤 басып айт…", my_answer="Сенің жауабың",
  my_answer_ph="Міндетті емес", hint="💡 Кеңес алу", check="✅ Жауапты тексеру", free_mode="← Еркін жаттығу",
  diag="Талдау", steps="Шешуге қадамдар", check_q="Өзіңді тексер", say_diag="Талдау.", say_step="{n}-қадам.", say_check="Өзіңді тексер.",
  need_task="Алдымен есепті жаз немесе айт.", need_answer="Жауабыңды жаз.", masked="Жауап жасырылды 🙈",
  attempt_now="Әрекет №{n}. Қазір дұрыс жауап берсең: {p} ұпай.", rule="Ұпай: 1-әрекет — 3, 2-әрекет — 2, 3-әрекет — 1, одан кейін — 0.",
  correct="Жарайсың! Дұрыс жауап. +{p} ұпай 🎉", correct_say="Жарайсың! Жауабың дұрыс. Саған {p} ұпай.",
  already="Шешілді ✅ {p} ұпай", wrong="Әзірге дұрыс емес. Кеңесті тыңда да, қайта байқап көр.",
  join="Сыныпқа қосылу", join_ph="Мұғалім берген код", join_btn="Қосылу", create_class="Сынып құру", class_name="Сынып атауы",
  create="Құру", my_classes="Менің сыныптарым", code="Код", students="оқушы", open="Ашу", empty="Әзірге бос.",
  new_assign="Жаңа тапсырма", a_title="Атауы", a_lang="Тапсырма тілі", correct_ans="Дұрыс жауап (оқушыға көрсетілмейді)",
  add_assign="Тапсырма қосу", assignments="Тапсырмалар", solve="Шешу", delete="Жою", not_started="басталмаған",
  attempts="әрекет", points="ұпай", journal="Сынып журналы", total="Барлығы", place="Орын", rating="Рейтинг",
  top="🏆 Үздіктер", bottom="📉 Төмен ұпайлар", recs="Ұсыныстар", ai_advice="🤖 ЖИ-кеңес", reset_pass="Құпиясөзді жаңарту",
  remove="Сыныптан шығару", student_col="Оқушы", my_place="Сыныптағы орның: {r} / {n}", download_csv="📥 Журналды жүктеу (CSV)",
  users="Пайдаланушылар", make_teacher="Мұғалім ету", make_student="Оқушы ету", settings="Баптаулар", source="Кеңес көзі",
  mode_offline="Жалпы кеңес (офлайн)", mode_local="Qwen3.5-0.8B бөлек сервисте (/tutor, Docker)", mode_claude="Claude API", mode_qwen="Qwen3.5-0.8B осы қолданбаның ішінде", api_key="Anthropic API кілті",
  key_set="Кілт сақталған ({h}). Ауыстыру үшін жаңасын енгізіңіз.", key_none="Кілт енгізілмеген.", model="Claude моделі",
  tutor_url="Репетитор сервисінің мекенжайы", save="Сақтау", saved="Сақталды ✅", change_pass="Құпиясөзді ауыстыру",
  backup="💾 Базаның көшірмесі", backup_dl="📥 school.db жүктеу", restore_db="📤 Көшірмені қалпына келтіру",
  cloud_note="Streamlit Cloud қайта іске қосылғанда база өшуі мүмкін — журналды/базаны жүйелі түрде жүктеп алыңыз.",
  select_student="Оқушыны таңдаңыз", select_class="Сыныпты таңдаңыз", class_code_is="Сынып коды: **{c}** — оны оқушыларға беріңіз.",
  st_ready="Дайынмын! Сұрағыңды бер.", st_listen="Тыңдап тұрмын…", st_think="Ойланып жатырмын…", st_speak="Айтып жатырмын…",
  no_voice_kk="Айгүл дауысы қолжетімсіз. Дыбысты қайта қосып көріңіз.", no_mic="Бұл браузер дауысты танымайды — Chrome немесе Edge ашыңыз.",
  heard="🎤 Естідім: «{t}»", thinking="Ойланып жатырмын…", user_role="Рөлі",
  voice_prep="Айгүл дауысы дайындалуда…", tap_listen="▶ Тыңдау", check_ai="🔌 ИИ байланысын тексеру",
  ai_ok="✅ Кеңес көзі жұмыс істейді: {m} ({s} с)", ai_failed="⚠️ ИИ жауап бермеді ({m}): {e}",
  key_src_panel="Әкімші панеліндегі кілт", key_src_secrets="Streamlit Secrets кілті",
  key_bad_format="Anthropic кілтіне ұқсамайды (sk-ant-… деп басталуы керек)", key_clear="🗑 Панельдегі кілтті өшіру (Secrets кілтін қолдану)",
  ai_none="Бірде-бір ИИ көзі жұмыс істемейді. Ең оңайы: console.anthropic.com сайтында жаңа кілт жасап, Streamlit → Settings → Secrets ішіне ANTHROPIC_API_KEY = \"sk-ant-...\" деп қойыңыз.",
  use_working="✅ «{m}» көзін қолдану",
  voice_ok="🔊 Айгүл дауысы қосулы", voice_off="🔇 Дауыс қосылмаған: requirements.txt ішінде edge-tts болуы керек"),
 "ru": dict(app="Робот-репетитор", tagline="Не говорю ответ — помогаю решить самому", lang="🌐 Язык", logout="Выйти",
  login_tab="Вход", reg_tab="Регистрация", forgot_tab="Забыли пароль", admin_tab="Админ",
  login="Логин", password="Пароль", sign_in="Войти", full_name="Имя и фамилия", login_rule="3–32 символа: латиница, цифры, _ . -",
  role="Кем вы регистрируетесь", student="Ученик", teacher="Учитель", teacher_code="Код учителя (от администратора)",
  create_acc="Зарегистрироваться", forgot_note="Введите код восстановления, показанный при регистрации. Если кода нет — учитель может сбросить пароль.",
  rec_code="Код восстановления", new_pass="Новый пароль", old_pass="Старый пароль", restore="Восстановить",
  admin_note="Вход только для администратора.", admin_sign_in="Войти как администратор",
  save_code="🔑 Сохраните код восстановления — больше он не покажется:", saved_it="Сохранил, продолжить",
  guest="👤 Войти как гость", guest_note="У гостя баллы не сохраняются в журнале.",
  guest_banner="Вы гость: подсказки работают, но баллы в журнал не записываются.",
  nav_robot="🤖 Робот", nav_classes="🏫 Классы", nav_users="👥 Пользователи", nav_settings="⚙️ Настройки",
  r_student="ученик", r_teacher="учитель", r_admin="админ", r_guest="гость",
  subject="Предмет", math="Математика", physics="Физика", chemistry="Химия", informatics="Информатика",
  task="Задача или вопрос", task_ph="Напиши задачу или нажми 🎤 у робота и скажи…", my_answer="Твой ответ",
  my_answer_ph="Необязательно", hint="💡 Получить подсказку", check="✅ Проверить ответ", free_mode="← Свободная практика",
  diag="Разбор", steps="Шаги к решению", check_q="Проверь себя", say_diag="Разбор.", say_step="Шаг {n}.", say_check="Проверь себя.",
  need_task="Сначала напиши или скажи задачу.", need_answer="Напиши свой ответ.", masked="Ответ скрыт 🙈",
  attempt_now="Попытка №{n}. Если ответишь верно сейчас: {p} балл.", rule="Баллы: 1-я попытка — 3, 2-я — 2, 3-я — 1, дальше — 0.",
  correct="Молодец! Ответ верный. +{p} балл. 🎉", correct_say="Молодец! Ответ верный. Тебе {p} балла.",
  already="Решено ✅ {p} балл.", wrong="Пока неверно. Послушай подсказку и попробуй ещё раз.",
  join="Подключиться к классу", join_ph="Код от учителя", join_btn="Подключиться", create_class="Создать класс", class_name="Название класса",
  create="Создать", my_classes="Мои классы", code="Код", students="учеников", open="Открыть", empty="Пока пусто.",
  new_assign="Новое задание", a_title="Название", a_lang="Язык задания", correct_ans="Верный ответ (ученику не показывается)",
  add_assign="Добавить задание", assignments="Задания", solve="Решать", delete="Удалить", not_started="не начато",
  attempts="попыт.", points="балл.", journal="Журнал класса", total="Итого", place="Место", rating="Рейтинг",
  top="🏆 Топ лучших", bottom="📉 Низкие баллы", recs="Рекомендации", ai_advice="🤖 ИИ-совет", reset_pass="Сбросить пароль",
  remove="Исключить из класса", student_col="Ученик", my_place="Твоё место в классе: {r} из {n}", download_csv="📥 Скачать журнал (CSV)",
  users="Пользователи", make_teacher="Сделать учителем", make_student="Сделать учеником", settings="Настройки", source="Источник подсказок",
  mode_offline="Общая подсказка (офлайн)", mode_local="Qwen3.5-0.8B на отдельном сервисе (/tutor, Docker)", mode_claude="Claude API", mode_qwen="Qwen3.5-0.8B внутри приложения", api_key="Ключ Anthropic API",
  key_set="Ключ сохранён ({h}). Чтобы заменить — введите новый.", key_none="Ключ не задан.", model="Модель Claude",
  tutor_url="Адрес сервиса репетитора", save="Сохранить", saved="Сохранено ✅", change_pass="Сменить пароль",
  backup="💾 Резервная копия базы", backup_dl="📥 Скачать school.db", restore_db="📤 Восстановить из копии",
  cloud_note="На Streamlit Cloud база может стереться при перезапуске — регулярно скачивайте журнал/копию базы.",
  select_student="Выберите ученика", select_class="Выберите класс", class_code_is="Код класса: **{c}** — раздайте его ученикам.",
  st_ready="Готов! Задай вопрос.", st_listen="Слушаю…", st_think="Думаю…", st_speak="Говорю…",
  no_voice_kk="Голос Айгуль недоступен. Попробуйте воспроизвести ещё раз.", no_mic="Этот браузер не распознаёт речь — откройте Chrome или Edge.",
  heard="🎤 Услышал: «{t}»", thinking="Думаю…", user_role="Роль",
  voice_prep="Готовлю голос Айгуль…", tap_listen="▶ Слушать", check_ai="🔌 Проверить подключение ИИ",
  ai_ok="✅ Источник подсказок работает: {m} ({s} с)", ai_failed="⚠️ ИИ не ответил ({m}): {e}",
  key_src_panel="Ключ из админ-панели", key_src_secrets="Ключ из Streamlit Secrets",
  key_bad_format="не похож на ключ Anthropic (должен начинаться с sk-ant-)", key_clear="🗑 Удалить ключ из панели (брать из Secrets)",
  ai_none="Ни один источник ИИ не работает. Проще всего: создайте новый ключ на console.anthropic.com и вставьте его в Streamlit → Settings → Secrets строкой ANTHROPIC_API_KEY = \"sk-ant-...\".",
  use_working="✅ Использовать «{m}»",
  voice_ok="🔊 Голос Айгуль включён", voice_off="🔇 Голос не подключён: в requirements.txt должен быть edge-tts"),
}
ERR = {
 "kk": dict(auth_required="Қайта кіріңіз.", forbidden="Рұқсат жоқ.", bad_credentials="Логин немесе құпиясөз қате.",
  not_admin="Бұл әкімші аккаунты емес.", use_admin_login="Әкімші «Әкімші» қойындысы арқылы кіреді.",
  bad_login="Логин: 3–32 латын әрпі, сан, _ . -", login_taken="Бұл логин бос емес.", bad_teacher_code="Мұғалім коды қате.",
  bad_recovery="Логин немесе қалпына келтіру коды қате.", too_many_attempts="Тым көп әрекет. 5 минуттан кейін қайталаңыз.",
  bad_class_code="Мұндай кодпен сынып табылмады.", no_api_key="Әкімші Anthropic кілтін енгізбеген.", not_found="Табылмады.",
  tutor_unavailable="Кеңес беру сервисі қолжетімсіз — әкімшіге хабарлаңыз.",
  qwen_not_installed="Qwen3.5-0.8B үшін torch орнатылмаған (Streamlit Cloud-та солай). Әкімші: ⚙️ Баптаулар → Claude API.", validation="Деректерді тексеріңіз: құпиясөз кемінде 6 таңба, аты кемінде 2 таңба."),
 "ru": dict(auth_required="Войдите снова.", forbidden="Нет доступа.", bad_credentials="Неверный логин или пароль.",
  not_admin="Это не аккаунт администратора.", use_admin_login="Администратор входит через вкладку «Админ».",
  bad_login="Логин: 3–32 символа, латиница, цифры, _ . -", login_taken="Этот логин уже занят.", bad_teacher_code="Неверный код учителя.",
  bad_recovery="Неверный логин или код восстановления.", too_many_attempts="Слишком много попыток. Повторите через 5 минут.",
  bad_class_code="Класс с таким кодом не найден.", no_api_key="Администратор не ввёл ключ Anthropic.", not_found="Не найдено.",
  tutor_unavailable="Сервис подсказок недоступен — сообщите администратору.",
  qwen_not_installed="Для Qwen3.5-0.8B не установлен torch (на Streamlit Cloud так и есть). Администратор: ⚙️ Настройки → Claude API.", validation="Проверьте данные: пароль от 6 символов, имя от 2 символов."),
}

ss = st.session_state
ss.setdefault("lang", "kk")
ss.setdefault("token", "")
ss.setdefault("guest", False)
ss.setdefault("assign", None)       # текущее задание ученика
ss.setdefault("answer", None)       # последний ответ робота
ss.setdefault("banner", None)       # (ok, текст)
ss.setdefault("speak", None)        # {"nonce", "items"}
ss.setdefault("celebrate", "")
ss.setdefault("heard_id", 0)
ss.setdefault("open_class", None)
ss.setdefault("recovery_code", None)


def T(k: str, **kw) -> str:
    return TX[ss.lang].get(k, k).format(**kw) if kw else TX[ss.lang].get(k, k)


def call(fn, *a, **kw):
    """Вызов функции сервера; ошибки показываются на языке интерфейса."""
    try:
        return fn(*a, **kw)
    except HTTPException as e:
        code = str(e.detail)
        st.error(ERR[ss.lang].get(code, code))
    except ValidationError:
        st.error(ERR[ss.lang]["validation"])
    except Exception as e:  # noqa: BLE001
        st.error(f"⚠️ {e}")
    return None


def choose(widget, label, ids, labels, current=None, **kw):
    """Виджет выбора с подписями на языке интерфейса; возвращает id выбранного варианта."""
    idx = ids.index(current) if current in ids else 0
    picked = widget(label, labels, index=idx, **kw)
    return ids[labels.index(picked)] if picked in labels else ids[idx]


SUBJECTS = ["math", "physics", "chemistry", "informatics"]


def me() -> dict | None:
    return S.current_user("Bearer " + ss.token) if ss.token else None


def logout():
    if ss.token:
        S.logout("Bearer " + ss.token)
    for k in ("token", "assign", "answer", "banner", "speak", "voice_job", "open_class", "recovery_code"):
        ss[k] = "" if k == "token" else None
    ss.guest = False


# ===================================================================== стиль (мобильный)
st.markdown("""<style>
.block-container{padding-top:1.2rem;padding-bottom:3rem;max-width:1200px}
.stButton>button,.stDownloadButton>button{width:100%;min-height:44px;border-radius:12px;font-weight:600}
.hero h1{margin:0;font-size:1.6rem}.hero p{margin:.1rem 0 .6rem;color:#64748b}
.sec{border:1px solid #dbe3f0;border-radius:14px;padding:10px 14px;margin:8px 0;background:#f8fafc}
.sec h4{margin:0 0 4px;font-size:.8rem;text-transform:uppercase;letter-spacing:.06em;color:#0284c7}
@media (max-width:640px){.hero h1{font-size:1.3rem}}
</style>""", unsafe_allow_html=True)

user = me()
if ss.token and not user:          # сессия истекла или пользователь удалён
    ss.token = ""

# ===================================================================== боковая панель
with st.sidebar:
    lang_label = st.radio(T("lang"), ["Қазақша", "Русский"], index=0 if ss.lang == "kk" else 1, horizontal=True)
    new_lang = "kk" if lang_label == "Қазақша" else "ru"
    if new_lang != ss.lang:
        ss.lang = new_lang
        st.rerun()
    page = None
    if user or ss.guest:
        role = "guest" if ss.guest else user["role"]
        st.markdown(f"**{'👤' if ss.guest else '🎓'} {T('r_guest') if ss.guest else user['full_name']}**  \n"
                    f"{T('user_role')}: {T('r_' + role)}")
        pages = ["robot"] + ([] if ss.guest else ["classes"] + (["users"] if role == "admin" else []) + ["settings"])
        if ss.pop("_goto_robot", False) or ss.get("nav") not in pages:
            ss["nav"] = "robot"
        page = choose(st.radio, "menu", pages, [T("nav_" + p) for p in pages], ss["nav"], label_visibility="collapsed")
        ss["nav"] = page
        if st.button(T("logout")):
            logout()
            st.rerun()

st.markdown(f"<div class='hero'><h1>🤖 {T('app')}</h1><p>{T('tagline')}</p></div>", unsafe_allow_html=True)


# ===================================================================== ВХОД
def recovery_screen():
    st.success(T("save_code"))
    st.code(ss.recovery_code, language=None)
    if st.button(T("saved_it"), type="primary"):
        ss.recovery_code = None
        st.rerun()


def auth_screen():
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        t1, t2, t3, t4 = st.tabs([T("login_tab"), T("reg_tab"), T("forgot_tab"), T("admin_tab")])
        with t1, st.form("login"):
            lg = st.text_input(T("login"))
            pw = st.text_input(T("password"), type="password")
            if st.form_submit_button(T("sign_in"), type="primary"):
                r = call(S.login, S.LoginIn(login=lg, password=pw, admin=False))
                if r:
                    ss.token = r["token"]
                    st.rerun()
        with t2, st.form("register"):
            fn = st.text_input(T("full_name"))
            lg = st.text_input(T("login"), help=T("login_rule"))
            pw = st.text_input(T("password"), type="password")
            role = choose(st.radio, T("role"), ["student", "teacher"], [T("student"), T("teacher")], horizontal=True)
            tc = st.text_input(T("teacher_code"))
            if st.form_submit_button(T("create_acc"), type="primary"):
                r = call(S.register, S.RegisterIn(login=lg, password=pw, full_name=fn, role=role, teacher_code=tc))
                if r:
                    ss.token, ss.recovery_code = r["token"], r["recovery_code"]
                    st.rerun()
        with t3, st.form("forgot"):
            st.caption(T("forgot_note"))
            lg = st.text_input(T("login"))
            code = st.text_input(T("rec_code"), placeholder="XXXX-XXXX-XXXX")
            pw = st.text_input(T("new_pass"), type="password")
            if st.form_submit_button(T("restore"), type="primary"):
                r = call(S.recover, S.RecoverIn(login=lg, recovery_code=code, new_password=pw))
                if r:
                    ss.token, ss.recovery_code = r["token"], r["recovery_code"]
                    st.rerun()
        with t4, st.form("admin"):
            st.caption(T("admin_note"))
            lg = st.text_input(T("login"))
            pw = st.text_input(T("password"), type="password")
            if st.form_submit_button(T("admin_sign_in"), type="primary"):
                r = call(S.login, S.LoginIn(login=lg, password=pw, admin=True))
                if r:
                    ss.token = r["token"]
                    st.rerun()
        st.divider()
        if st.button(T("guest")):
            ss.guest = True
            st.rerun()
        st.caption(T("guest_note"))


# ===================================================================== РОБОТ
def speak_items(res: dict) -> list[str]:
    items = [f"{T('say_diag')} {res['diagnosis']}"]
    items += [f"{T('say_step', n=i + 1)} {h}" for i, h in enumerate(res["hint_steps"])]
    items.append(f"{T('say_check')} {res['check_question']}")
    return items


def show_answer(res: dict, banner=None, celebrate=False, voice_ticket=None):
    ss.answer, ss.banner = res, banner
    items = speak_items(res) if res else ([banner[1]] if banner else [])
    if celebrate:
        items = [T("correct_say", p=banner[2])]
        ss.celebrate = str(time.time())
    ticket = res.get("voice_ticket") if res else voice_ticket
    ss.voice_job = submit_voice(ticket["text"], ticket.get("language", ss.lang)) if ticket else None
    ss.speak = {"nonce": str(time.time()), "items": items, "pending": ss.voice_job is not None}
    st.rerun()


def robot_panel():
    job = ss.get("voice_job")
    if job is not None and job.done():
        try:
            audio = job.result()
        except Exception:
            audio = None
        ss.speak = {**ss.speak, "pending": False, "voice_audio": audio}
        ss.voice_job = None
        st.rerun()
    labels = {"ready": T("st_ready"), "listen": T("st_listen"), "think": T("st_think"), "speak": T("st_speak"),
              "front": "Алды" if ss.lang == "kk" else "Спереди", "q34": "¾", "back": "Арты" if ss.lang == "kk" else "Сзади",
              "side": "Бүйірі" if ss.lang == "kk" else "Сбоку", "noVoiceKk": T("no_voice_kk"), "noMic": T("no_mic"),
              "mic": "🎤", "replay": "🔊", "voicePrep": T("voice_prep"), "tapToListen": T("tap_listen")}
    heard = robot_component(lang=ss.lang, labels=labels, speak=ss.speak, celebrate=ss.celebrate, key="robot", default=None)
    # текст с микрофона → в поле ввода
    if isinstance(heard, dict) and heard.get("type") == "transcript" and heard.get("id") != ss.heard_id:
        ss.heard_id = heard["id"]
        target = "my_answer" if ss.assign else "task"
        ss[target] = ((ss.get(target) or "") + " " + heard["text"]).strip()
        st.toast(T("heard", t=heard["text"]))
        st.rerun()


def robot_page():
    if ss.guest:
        st.info(T("guest_banner"))
    left, right = st.columns([1.05, 1], gap="medium")
    with left:
        st.fragment(run_every=0.5 if ss.get("voice_job") is not None else None)(robot_panel)()

    with right:
        a = ss.assign
        if a:
            st.subheader(a["title"])
            st.markdown(f"<div class='sec'>{a['task']}</div>", unsafe_allow_html=True)
            done = a["my"]["attempts"]
            if a["my"].get("solved"):
                st.success(T("already", p=a["my"]["points"]))
            else:
                st.caption(T("attempt_now", n=done + 1, p=S.POINTS.get(done + 1, 0)) + " " + T("rule"))
            st.text_input(T("my_answer"), key="my_answer")
            c1, c2 = st.columns(2)
            if c1.button(T("hint"), type="primary"):
                with st.spinner(T("thinking")):
                    res = call(S.assignment_hint, a["id"], S.TutorIn(task="-", student_answer=ss.get("my_answer", ""), language=ss.lang), user=user)
                if res:
                    show_answer(res)
            if c2.button(T("check"), disabled=bool(a["my"].get("solved"))):
                ans = (ss.get("my_answer") or "").strip()
                if not ans:
                    st.warning(T("need_answer"))
                else:
                    with st.spinner(T("thinking")):
                        r = call(S.submit_answer, a["id"], S.AnswerIn(answer=ans, language=ss.lang), user=user)
                    if r:
                        a["my"] = {"attempts": r["attempt"], "solved": int(r["correct"]), "points": r["points"]}
                        if r["correct"]:
                            show_answer(None, (True, T("correct", p=r["points"]), r["points"]), celebrate=True, voice_ticket=r.get("voice_ticket"))
                        else:
                            extra = f" — {ERR[ss.lang].get(r['tutor_error'], r['tutor_error'])}" if r.get("tutor_error") else ""
                            show_answer(r.get("tutor"), (False, T("wrong") + extra))
            if st.button(T("free_mode")):
                ss.assign, ss.answer, ss.banner, ss.voice_job, ss.speak = None, None, None, None, None
                st.rerun()
        else:
            subj = choose(st.selectbox, T("subject"), SUBJECTS, [T(x) for x in SUBJECTS])
            st.text_area(T("task"), key="task", placeholder=T("task_ph"), height=110)
            st.text_input(T("my_answer"), key="my_answer", placeholder=T("my_answer_ph"))
            if st.button(T("hint"), type="primary"):
                task = (ss.get("task") or "").strip()
                if not task:
                    st.warning(T("need_task"))
                else:
                    with st.spinner(T("thinking")):
                        res = call(S.free_tutor, S.TutorIn(task=task, student_answer=ss.get("my_answer", ""), subject=subj, language=ss.lang), user=None)
                    if res:
                        show_answer(res)

        if ss.banner:
            (st.success if ss.banner[0] else st.error)(ss.banner[1])
        res = ss.answer
        if res:
            if res.get("mode") == "offline":
                st.caption(T("mode_offline"))
                if user and user["role"] == "admin" and S.LAST_ERROR:
                    for f in S.LAST_ERROR.get("all", [S.LAST_ERROR]):
                        st.warning(T("ai_failed", m=f.get("mode", ""), e=f.get("error", "")))
            steps = "".join(f"<li>{h}</li>" for h in res["hint_steps"])
            st.markdown(f"<div class='sec'><h4>{T('diag')}</h4>{res['diagnosis']}{' · ' + T('masked') if res.get('masked') else ''}</div>"
                        f"<div class='sec'><h4>{T('steps')}</h4><ol style='margin:0;padding-left:20px'>{steps}</ol></div>"
                        f"<div class='sec'><h4>{T('check_q')}</h4>{res['check_question']}</div>", unsafe_allow_html=True)


# ===================================================================== КЛАССЫ
def journal_frame(j: dict):
    import pandas as pd
    rows = []
    for s in j["students"]:
        row = {T("student_col"): s["full_name"], T("login"): s["login"]}
        for a in j["assignments"]:
            sc = s["scores"].get(str(a["id"]))
            row[a["title"]] = (sc["points"] if sc["solved"] else 0) if sc else None
        row[T("total")] = f"{s['total']}/{s['max']}"
        row[T("place")] = s["rank"]
        rows.append(row)
    return pd.DataFrame(rows)


def classes_page():
    role = user["role"]
    data = call(S.list_classes, user=user) or {"classes": []}
    if role == "student":
        with st.form("join"):
            st.subheader(T("join"))
            code = st.text_input(T("join_ph"))
            if st.form_submit_button(T("join_btn"), type="primary"):
                r = call(S.join_class, S.JoinIn(code=code), user=user)
                if r:
                    st.success("✅ " + r["name"])
                    st.rerun()
    else:
        with st.form("create_class"):
            st.subheader(T("create_class"))
            name = st.text_input(T("class_name"))
            if st.form_submit_button(T("create"), type="primary"):
                r = call(S.create_class, S.ClassIn(name=name), user=user)
                if r:
                    st.success(T("class_code_is", c=r["code"]))
                    st.rerun()

    classes = data["classes"]
    if not classes:
        st.info(T("empty"))
        return
    labels = {c["id"]: f"{c['name']} · {c['teacher']} · {c['students']} {T('students')}" + (f" · {T('code')}: {c['code']}" if c.get("code") else "")
              for c in classes}
    ids = list(labels)
    cid = choose(st.selectbox, T("select_class"), ids, [labels[i] for i in ids], ss.open_class)
    ss.open_class = cid
    is_teacher = role != "student"
    al = call(S.list_assignments, cid, user=user)
    if not al:
        return
    if al["class"].get("code"):
        st.info(T("class_code_is", c=al["class"]["code"]))

    if is_teacher:
        with st.expander(T("new_assign"), expanded=not al["assignments"]):
            with st.form("new_assign", clear_on_submit=True):
                c1, c2, c3 = st.columns([2, 1, 1])
                title = c1.text_input(T("a_title"))
                subj = choose(c2.selectbox, T("subject"), SUBJECTS, [T(x) for x in SUBJECTS])
                lang = choose(c3.selectbox, T("a_lang"), ["kk", "ru"], ["Қазақша", "Русский"], ss.lang)
                task = st.text_area(T("task"))
                ans = st.text_input(T("correct_ans"))
                if st.form_submit_button(T("add_assign"), type="primary"):
                    if call(S.create_assignment, cid, S.AssignmentIn(title=title, task=task, correct_answer=ans, subject=subj, language=lang), user=user):
                        st.success(T("saved"))
                        st.rerun()

    st.subheader(T("assignments"))
    if not al["assignments"]:
        st.caption(T("empty"))
    for a in al["assignments"]:
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{a['title']}**  \n{a['task'][:160]}")
            if is_teacher:
                c1.caption(f"{T('correct_ans').split('(')[0].strip()}: **{a['correct_answer']}**")
                if c2.button(T("delete"), key=f"del{a['id']}"):
                    call(S.delete_assignment, a["id"], user=user)
                    st.rerun()
            else:
                m = a["my"]
                if m["solved"]:
                    c2.markdown(f"### {'⭐' * max(m['points'], 0) or '0'}\n{m['points']} {T('points')}")
                else:
                    c2.caption(f"{m['attempts']} {T('attempts')}" if m["attempts"] else T("not_started"))
                    if c2.button(T("solve"), key=f"solve{a['id']}", type="primary"):
                        ss.assign, ss.answer, ss.banner, ss["my_answer"] = a, None, None, ""
                        ss["_goto_robot"] = True
                        st.rerun()

    st.subheader(T("journal"))
    j = call(S.journal, cid, user=user)
    if j:
        df = journal_frame(j)
        if len(df):
            st.dataframe(df, hide_index=True, width="stretch")
            if not is_teacher:
                s0 = j["students"][0]
                st.success(T("my_place", r=s0["rank"], n=s0.get("class_size", "?")))
            else:
                st.download_button(T("download_csv"), df.to_csv(index=False).encode("utf-8-sig"),
                                   file_name=f"journal_{al['class']['name']}.csv", mime="text/csv")
        else:
            st.caption(T("empty"))

    if is_teacher and j and j["students"]:
        st.subheader(T("rating"))
        c1, c2 = st.columns(2)
        if c1.button(T("top"), type="primary"):
            ss["_rating"] = "top"
        if c2.button(T("bottom")):
            ss["_rating"] = "bottom"
        kind = ss.get("_rating")
        if kind:
            r = call(S.rating, cid, n=5, lang=ss.lang, user=user)
            if r:
                for i, s in enumerate(r[kind]):
                    medal = (["🥇", "🥈", "🥉"][i] if i < 3 else "⭐") if kind == "top" else "📌"
                    with st.container(border=True):
                        st.markdown(f"{medal} **{s['full_name']}** — #{s['rank']} · {s['total']}/{s['max']} {T('points')} · {s['percent']}%")
                        if kind == "bottom":
                            tips = ss.get(f"_ai{s['id']}") or s["recommendations"]
                            st.markdown(f"**{T('recs')}:**\n" + "\n".join(f"- {t}" for t in tips))
                            if st.button(T("ai_advice"), key=f"ai{s['id']}"):
                                with st.spinner(T("thinking")):
                                    adv = call(S.ai_advice, cid, s["id"], lang=ss.lang, user=user)
                                if adv:
                                    ss[f"_ai{s['id']}"] = adv["advice"]
                                    st.rerun()

        with st.expander("🔐 " + T("reset_pass") + " / " + T("remove")):
            names = {s["id"]: f"{s['full_name']} ({s['login']})" for s in j["students"]}
            sid = choose(st.selectbox, T("select_student"), list(names), list(names.values()))
            np_ = st.text_input(T("new_pass"), type="password", key="tp_new")
            c1, c2 = st.columns(2)
            if c1.button(T("reset_pass")):
                if call(S.teacher_reset_password, cid, sid, S.ResetIn(new_password=np_), user=user):
                    st.success(T("saved"))
            if c2.button(T("remove")):
                call(S.remove_student, cid, sid, user=user)
                st.rerun()


# ===================================================================== АДМИН И НАСТРОЙКИ
def users_page():
    data = call(S.admin_users, user=user) or {"users": []}
    for u in data["users"]:
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3, 1.4, 1.4, 1])
            c1.markdown(f"**{u['full_name']}**  \n{u['login']} · {T('r_' + u['role'])}")
            if u["id"] == user["id"]:
                continue
            if u["role"] != "admin" and c2.button(T("make_teacher") if u["role"] == "student" else T("make_student"), key=f"role{u['id']}"):
                call(S.admin_role, u["id"], S.RoleIn(role="teacher" if u["role"] == "student" else "student"), user=user)
                st.rerun()
            with c3.popover(T("reset_pass")):
                np_ = st.text_input(T("new_pass"), type="password", key=f"np{u['id']}")
                if st.button(T("save"), key=f"sv{u['id']}"):
                    if call(S.admin_password, u["id"], S.ResetIn(new_password=np_), user=user):
                        st.success(T("saved"))
            if c4.button("🗑", key=f"rm{u['id']}", help=T("delete")):
                call(S.admin_delete, u["id"], user=user)
                st.rerun()


def settings_page():
    if user["role"] == "admin":
        s = call(S.admin_get_settings, user=user)
        if s:
            with st.form("settings"):
                st.subheader(T("settings"))
                mode = choose(st.radio, T("source"), ["claude", "qwen", "local", "offline"], [T("mode_claude"), T("mode_qwen"), T("mode_local"), T("mode_offline")], s["mode"])
                key = st.text_input(T("api_key"), type="password",
                                    help=T("key_set", h=s["anthropic_key_hint"]) if s["anthropic_key_set"] else T("key_none"))
                if s.get("anthropic_keys"):
                    for k in s["anthropic_keys"]:
                        st.caption(f"🔑 {T('key_src_' + k['source'])}: {k['hint']}"
                                   + ("" if k["format_ok"] else f" — ⚠️ {T('key_bad_format')}"))
                else:
                    st.caption(T("key_none"))
                models = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"]
                model = st.selectbox(T("model"), models, index=models.index(s["anthropic_model"]) if s["anthropic_model"] in models else 0)
                url = st.text_input(T("tutor_url"), s["tutor_url"])
                tcode = st.text_input(T("teacher_code"), s["teacher_code"])
                if st.form_submit_button(T("save"), type="primary"):
                    body = S.SettingsIn(mode=mode, anthropic_model=model, tutor_url=url, teacher_code=tcode,
                                        anthropic_key=key.strip() or None)
                    if call(S.admin_set_settings, body, user=user):
                        st.success(T("saved"))
        if any(k["source"] == "panel" for k in (s or {}).get("anthropic_keys", [])):
            if st.button(T("key_clear")):
                if call(S.admin_set_settings, S.SettingsIn(anthropic_key=""), user=user):
                    st.success(T("saved"))
                    st.rerun()
        st.subheader(T("check_ai"))
        if st.button(T("check_ai"), key="check_ai"):
            with st.spinner(T("thinking")):
                r = call(S.admin_test_tutor, user=user)
            if r:
                names = {"claude": T("mode_claude"), "local": T("mode_local"), "qwen": T("mode_qwen")}
                for c in r["checks"]:
                    if c["ok"]:
                        st.success(f"✅ {names[c['mode']]} — {c['seconds']} с")
                    else:
                        st.error(f"❌ {names[c['mode']]}: {c['error']}")
                ss["_working_mode"] = r["working"] if r["working"] and r["working"] != r["chosen"] else None
                if not r["working"]:
                    st.warning(T("ai_none"))
                st.caption(T("voice_ok") if r["voice"] else T("voice_off"))
        if ss.get("_working_mode"):
            wm = ss["_working_mode"]
            if st.button(T("use_working", m={"claude": T("mode_claude"), "local": T("mode_local"), "qwen": T("mode_qwen")}[wm]), type="primary"):
                if call(S.admin_set_settings, S.SettingsIn(mode=wm), user=user):
                    ss["_working_mode"] = None
                    st.success(T("saved"))
                    st.rerun()
        st.subheader(T("backup"))
        st.caption(T("cloud_note"))
        dbp = Path(S.DB_PATH)
        if dbp.exists():
            st.download_button(T("backup_dl"), dbp.read_bytes(), file_name="school.db")
        up = st.file_uploader(T("restore_db"), type=["db"])
        if up is not None and st.button(T("restore_db"), type="primary"):
            dbp.write_bytes(up.getvalue())
            st.success(T("saved"))
    with st.form("chpass"):
        st.subheader(T("change_pass"))
        old = st.text_input(T("old_pass"), type="password")
        new = st.text_input(T("new_pass"), type="password")
        if st.form_submit_button(T("save")):
            if call(S.change_password, S.PasswordIn(old_password=old, new_password=new), user=user):
                st.success(T("saved"))


# ===================================================================== маршрутизация
if ss.recovery_code:
    recovery_screen()
elif not user and not ss.guest:
    auth_screen()
else:
    if page == "classes":
        classes_page()
    elif page == "users":
        users_page()
    elif page == "settings":
        settings_page()
    else:
        robot_page()
