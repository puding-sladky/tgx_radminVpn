"""Демо тгx «только для меня»: сервер и клиент запускаются вместе, одним файлом.

Что делает:
  * поднимает сервер ВНУТРИ программы на 127.0.0.1 (снаружи, из сети, к нему подключиться нельзя);
  * создаёт отдельную папку demo_data с собственной базой и настройками — ваши настоящие
    server_data.db и config.json не трогает;
  * заводит ваш аккаунт «demo» (владелец: значок «В», все админ-функции) и ботов-«друзей»:
    Алису, Боба, Карину, модератора (админ) и забаненного спамера;
  * наполняет базу: личные чаты, группа, новостная лента, история звонков;
  * сразу входит под вашим аккаунтом, без ввода адреса и пароля;
  * раздаёт NFT-подарки: вам и ботам (один ваш — новый, с анимацией сразу после входа);
  * боты «в сети», отвечают на сообщения и звонки, так что интерфейс можно пощупать целиком.

Что попробовать:
  * написать боту — ответит (с «печатает…»), на фото и голосовые тоже;
  * позвонить: Алиса принимает, Боб сбрасывает («занят»), Карина не отвечает (пропущенный);
  * написать в любом чате  /call  — бот позвонит вам;  /news  — придёт объявление (и запись в ленту);
  * через ~25 секунд Карина напишет сама — удобно проверить системное уведомление, свернув окно;
  * открыть админ-панель клиента: бан/разбан, мут, рассылка, журнал; спамер уже забанен;
  * «Новая группа»: участников выбираешь галочками из своих чатов; клик по имени собеседника в чате
    открывает его профиль панелью справа (повторный клик закрывает);
  * подарки: свои — в профиле, чужие — в окне контакта; выдать — «⋯» в админ-панели клиента;
    написать в любом чате с ботом  /gift  — вам придёт случайный подарок (проверить анимацию).

Запуск:   python demo.py                    (оформление «Telegram», слева колонка кнопок: чаты, поиск, звонки, новости,
                                               новый чат/группа, оформление, настройки, панель владельца, выход;
                                               --tabs-top — вкладки сверху, --tabs-bottom — внизу)
          python demo.py --theme Discord    (Telegram, Минимал, Фиолет, Discord, Мята, Мокка, Ночь, OLED, День, Сакура)
          python demo.py --admin    (вместе с окном admin_panel.py, если файл лежит рядом)
Сброс демо: python demo.py --reset  (или удалите папку demo_data вручную).
"""
import json
import os
import random
import secrets
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
DEMO_DIR = os.path.join(HERE, "demo_data")
if "--reset" in sys.argv:                 # python demo.py --reset  — начать демо с чистого листа
    import shutil
    shutil.rmtree(DEMO_DIR, ignore_errors=True)
os.makedirs(DEMO_DIR, exist_ok=True)
os.chdir(DEMO_DIR)                      # server_data.db создаётся в demo_data

import theme                            # noqa: E402
# настройки и crash.log клиента — тоже в demo_data (до импорта client)
theme.BASE = DEMO_DIR
theme.CONFIG_PATH = os.path.join(DEMO_DIR, "config.json")
theme.Config.__init__.__defaults__ = (theme.CONFIG_PATH,)

import database                         # noqa: E402
import gift_art                         # noqa: E402,F401  (нужен для сборки в .exe)
import protocol                         # noqa: E402,F401
from server import MessengerServer      # noqa: E402

ME = "demo"
DEMO_OWNER_TG = 1                       # условный Telegram ID: делает аккаунт demo владельцем (только в демо)
BOTS = [("alice", "Алиса", "На связи"), ("bob", "Боб", "Занят, отвечу позже"), ("karina", "Карина", "☕")]
ALL_BOTS = [b[0] for b in BOTS] + ["moder"]          # эти ники «в сети» и отвечают
REPLIES = [
    "Ого, понятно 🙂", "Ха-ха, согласна!", "Хорошо, договорились.", "Сейчас гляну и отпишусь.",
    "Класс, мне нравится идея.", "Я как раз об этом думала.", "Ок 👍", "Давай созвонимся вечером?",
    "Интересно, расскажи подробнее.", "Принято!",
]
# как боты реагируют на звонок: (секунд до реакции, действие). Нет записи — просто звонит, пока вы не сбросите
CALL_SCRIPT = {"alice": (2.0, "call_accept"), "bob": (2.5, "call_decline")}


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ---------------------------------------------------------------- наполнение базы
def ensure_user(db, nick: str, name: str, status: str) -> int:
    uid, _ = db.register(nick, secrets.token_urlsafe(12))
    if uid is None:                     # уже есть
        return db.get_user(nick)["id"]
    db.update_profile(uid, name, status)
    return uid


def seed(db) -> None:
    """Первый запуск: аккаунты, чаты, пара сообщений."""
    if db.get_user(ME):
        return
    me_id, _ = db.register(ME, secrets.token_urlsafe(12))
    db.update_profile(me_id, "Я", "Демо-режим")
    ids = {}
    for nick, name, status in BOTS:
        ids[nick] = ensure_user(db, nick, name, status)
    start = {
        "alice": [("alice", "Привет! Это демо-версия тгx 👋"), ("me", "Привет, всё работает?"),
                  ("alice", "Да, можешь писать — я отвечу.")],
        "bob": [("bob", "Скинь потом фотки с выходных")],
        "karina": [("karina", "Кофе в 5?")],
    }
    for nick, msgs in start.items():
        cid, _ = db.get_or_create_private(me_id, ids[nick])
        for who, text in msgs:
            db.add_message(cid, me_id if who == "me" else ids[who], "text", text)
    gid = db.create_group(me_id, "Друзья", list(ids.values()))
    db.add_message(gid, None, "system", "Я создал(а) группу «Друзья»")
    db.add_message(gid, ids["bob"], "text", "Всем привет!")


def seed_extras(db) -> None:
    """Новости, история звонков, админ и забаненный пользователь. Выполняется один раз на папку demo_data
    (в том числе для демо, созданного старой версией)."""
    if db.get_setting("demo_extras") == "1":
        return
    now = time.time()
    me_id = db.get_user(ME)["id"]
    alice = db.get_user("alice")["id"]

    mod_id = ensure_user(db, "moder", "Модератор", "Слежу за порядком")
    db.set_admin(mod_id, True)                                    # плашка «А»
    bad_id = ensure_user(db, "spammer", "Спамер", "Куплю/продам")
    db.set_banned(bad_id, True)                                   # виден в админ-панели как заблокированный

    cid, _ = db.get_or_create_private(me_id, mod_id)
    db.add_message(cid, mod_id, "text", "Привет! Я модератор: могу удалять чужие сообщения и выдавать мут.")
    cid, _ = db.get_or_create_private(me_id, alice)
    db.add_message(cid, alice, "text", "Подсказка: напиши /call — я позвоню, или /news — пришлю объявление 📣")

    for ago, title, text in [
        (3 * 86400, "Добро пожаловать!", "Это демо-версия тгх: чаты, группы, голосовые, фото и звонки."),
        (86400, "Новая лента новостей", "Теперь владелец может публиковать новости для всех пользователей."),
        (2 * 3600, "Системные уведомления", "Сообщения в свёрнутом окне приходят уведомлением Windows."),
    ]:
        db._execute("INSERT INTO news(title, text, ts) VALUES(?,?,?)", (title, text, now - ago))

    for ago, caller, receiver, status in [
        (5 * 3600, "alice", ME, "ended"), (86400, ME, "bob", "declined"), (2 * 86400, "karina", ME, "missed"),
        (3 * 86400, ME, "alice", "ended"), (4 * 86400, ME, "karina", "failed"),
    ]:
        db._execute("INSERT INTO calls(caller, receiver, type, status, ts) VALUES(?,?,?,?,?)",
                    (caller, receiver, "voice", status, now - ago))
    db.set_setting("demo_extras", "1")


def seed_gifts(db) -> None:
    """NFT-подарки. Отдельный флаг: сработает и для папки demo_data, созданной до появления подарков."""
    if db.get_setting("demo_gifts") == "1":
        return
    for nick, keys in ((ME, ("heart", "star")), ("alice", ("diamond", "heart")), ("bob", ("star",)),
                       ("karina", ("crown",)), ("moder", ("heart",))):
        user = db.get_user(nick)
        if not user:                                        # бота могли удалить через админ-панель
            continue
        ids = [db.grant_gift(user["id"], key)["id"] for key in keys]
        db.mark_gifts_seen(user["id"], ids)
    db.grant_gift(db.get_user(ME)["id"], "diamond")         # этот не просмотрен — анимация после входа
    db.set_setting("demo_gifts", "1")


def seed_new_gifts(db) -> None:
    """Вторая часть коллекции. Тоже добавляется один раз, в том числе в уже созданное демо."""
    if db.get_setting("demo_gifts2") == "1":
        return
    me = db.get_user(ME)["id"]
    ids = [db.grant_gift(me, key)["id"] for key in ("clover", "cake", "potion", "rocket", "octopus", "bear")]
    db.mark_gifts_seen(me, ids)
    db.grant_gift(me, "axolotl")                            # новый — с анимацией
    db.set_setting("demo_gifts2", "1")


# ---------------------------------------------------------------- боты
class _NoSock:
    def close(self):
        pass


class BotConn:
    """Подставляется в server.clients вместо настоящего соединения: бот «в сети» и реагирует на звонки."""

    def __init__(self, server, nick):
        self.server, self.nick, self.sock = server, nick, _NoSock()

    def send(self, obj, blob=b""):
        if obj.get("event") == "incoming_call":
            threading.Thread(target=self._on_call, daemon=True).start()

    def send_media(self, kind, obj, blob=b""):
        pass                            # звук и кадры экрана боты не обрабатывают

    def _on_call(self):
        step = CALL_SCRIPT.get(self.nick)
        if not step:                    # Карина и остальные: не берут трубку — получится «пропущенный»
            return
        time.sleep(step[0])
        self.server.handle_call(self.nick, step[1], {}, b"")


def bring_bots_online(server) -> None:
    with server.lock:
        for nick in ALL_BOTS:
            server.clients[nick] = BotConn(server, nick)


def send_announcement(server, news: dict) -> None:
    server.send_to(ME, {"event": "announcement", "text": news["text"], "from": "Демо-сервер",
                        "title": news["title"], "news_id": news["id"], "ts": news["ts"]})


def bot_loop(server, me_id: int) -> None:
    """Боты отвечают на ваши сообщения во всех чатах, где они есть."""
    db = server.db
    seen = {}
    while True:
        try:
            for chat in db.user_chats(me_id):
                cid = chat["id"]
                if cid not in seen:      # новые чаты: старые сообщения не трогаем
                    seen[cid] = db._query("SELECT COALESCE(MAX(id),0) m FROM messages WHERE chat_id=?", (cid,))[0]["m"]
                    continue
                rows = db._query("SELECT id, kind, text FROM messages WHERE chat_id=? AND id>? AND sender_id=? "
                                 "ORDER BY id", (cid, seen[cid], me_id))
                if not rows:
                    continue
                seen[cid] = rows[-1]["id"]
                bots = [u for u in db.member_usernames(cid) if u != ME and u in ALL_BOTS]
                if not bots:
                    continue
                nick = random.choice(bots)
                bot = db.get_user(nick)
                last = rows[-1]
                command = last["text"].strip().lower() if last["kind"] == "text" else ""
                if command == "/call":                          # бот звонит вам
                    server.handle_call(nick, "call_invite", {"target": ME}, b"")
                    continue
                if command == "/news":                          # объявление + запись в ленту, как admin_broadcast
                    news = db.add_news("Новость из демо", "Это объявление пришло по команде /news.")
                    send_announcement(server, news)
                    continue
                if command == "/gift":                           # случайный подарок вам
                    gift = db.grant_gift(me_id, random.choice(list(database.GIFT_CATALOG)))
                    server.send_gifts(ME, ME)
                    db.log_action(ME, "выдал подарок", ME, f"{gift['name']} #{gift['serial']}")
                    continue
                server.send_to(ME, {"event": "typing", "chat_id": cid, "user": nick, "name": bot["display_name"]})
                time.sleep(random.uniform(1.5, 2.8))            # «печатает…» видно в шапке чата
                text = "Услышала твоё голосовое 🎧" if last["kind"] == "voice" else (
                    "Классное фото! 📷" if last["kind"] == "image" else (
                    f"Ты написал(а): «{last['text'][:60]}». " + random.choice(REPLIES)
                    if random.random() < 0.35 else random.choice(REPLIES)))
                msg = db.add_message(cid, bot["id"], "text", text)
                server.broadcast(cid, {"event": "new_msg", "msg": msg})
        except Exception as e:
            print("бот:", repr(e))
        time.sleep(0.7)


def show_off(server, me_id: int) -> None:
    """Само по себе, после входа: объявление и неожиданное сообщение (для проверки уведомлений)."""
    db = server.db
    for _ in range(120):                # ждём, пока клиент подключится
        with server.lock:
            if ME in server.clients and not isinstance(server.clients[ME], BotConn):
                break
        time.sleep(0.5)
    else:
        return
    time.sleep(3)
    latest = db.list_news(1)
    if latest:
        send_announcement(server, latest[0])
    time.sleep(22)
    karina = db.get_user("karina")
    cid, _ = db.get_or_create_private(me_id, karina["id"])
    msg = db.add_message(cid, karina["id"], "text", random.choice(["Ты где? ☕", "Эй, ты тут?", "Не забыл про кофе?"]))
    server.broadcast(cid, {"event": "new_msg", "msg": msg})
    server.push_chats_to_users([ME])


# ---------------------------------------------------------------- запуск
def prepare(theme_name: str = theme.DEFAULT):
    """Поднимает сервер и пишет конфиг клиента. Возвращает (server, port)."""
    port = free_port()
    server = MessengerServer(host="127.0.0.1", port=port)       # только этот компьютер
    seed(server.db)
    seed_extras(server.db)
    seed_gifts(server.db)
    seed_new_gifts(server.db)
    if server.db.get_setting("demo_premium") != "1":             # один раз: Premium вам и Алисе
        for nick in (ME, "alice"):
            if server.db.get_user(nick):
                server.db.set_premium(server.db.get_user(nick)["id"], True)
        server.db.set_setting("demo_premium", "1")
    alice = server.db.get_user("alice")
    if alice and server.db.get_setting("demo_style") != "1":     # у Алисы своё оформление — для примера
        server.db.set_profile_style(alice["id"], "rose", "🔥")
        server.db.set_setting("demo_style", "1")
    me = server.db.get_user(ME)
    server.db.owner_tg_id = DEMO_OWNER_TG                       # demo — владелец: значок «В», рассылка, сброс паролей…
    server.db.set_tg(me["id"], DEMO_OWNER_TG)
    bring_bots_online(server)
    cfg = theme.Config()
    cfg.set("host", f"127.0.0.1:{port}")
    cfg.set("user", ME)
    cfg.set("remember", True)
    cfg.set("token", server.db.create_session(me["id"]))        # вход без пароля
    cfg.set("token_user", ME)
    cfg.set("layout", "top" if "--tabs-top" in sys.argv else "bottom" if "--tabs-bottom" in sys.argv else "side")   # по умолчанию: колонка кнопок слева
    cfg.set("ui_v3", True)               # иначе клиент при первом запуске сбросит тему (миграция со старого вида)
    if theme_name not in theme.PRESETS:
        print("Нет такой темы:", theme_name, "— доступны:", ", ".join(theme.PRESETS))
        theme_name = theme.DEFAULT
    cfg.set("theme", theme.preset(theme_name))      # тема демо всегда та, что указана в запуске
    cfg.save()
    threading.Thread(target=server.start, daemon=True).start()
    threading.Thread(target=bot_loop, args=(server, me["id"]), daemon=True).start()
    threading.Thread(target=show_off, args=(server, me["id"]), daemon=True).start()
    for _ in range(50):                                          # ждём, пока сервер начнёт слушать
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return server, port


def start_admin_panel() -> None:
    """Открывает admin_panel.py на базе демо отдельным процессом (два окна tkinter в одном процессе не дружат)."""
    panel = os.path.join(HERE, "admin_panel.py")
    if not os.path.exists(panel) or getattr(sys, "frozen", False):
        print("admin_panel.py рядом не найден — окно админ-панели не открыто")
        return
    subprocess.Popen([sys.executable, panel, os.path.join(DEMO_DIR, "server_data.db")])


if __name__ == "__main__":
    chosen = sys.argv[sys.argv.index("--theme") + 1] if "--theme" in sys.argv[:-1] else theme.DEFAULT
    prepare(chosen)
    if "--admin" in sys.argv:
        start_admin_panel()
    import client                       # импорт после подмены путей
    client.MessengerClient().mainloop()
