"""Сервер тгx: чаты, история, голосовые сообщения и голосовые звонки (ретрансляция аудио)."""
import collections
import hashlib
import io
import os
import re
import socket
import sys
import threading
import time
import zlib

try:
    from PIL import Image, ImageOps
except Exception:          # без Pillow принимаем только готовые маленькие JPEG/PNG
    Image = ImageOps = None

import tgbot
from database import Database
from protocol import send_frame, recv_frame, DEFAULT_HOST, DEFAULT_PORT


# ---- автообновление клиентов: файлы лежат в папке client_update рядом с сервером ----
_BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
UPDATE_DIR = os.path.join(_BASE, "client_update")
_UPDATE_NAME = re.compile(r"^[A-Za-z0-9_]+\.py$")          # только простые имена .py, без путей
_UPDATE_SKIP = {"run.py", "server.py", "demo.py", "tgbot.py"}   # эти клиенту не отдаём


def update_files() -> dict:
    """{имя файла: sha256} для всего, что лежит в client_update."""
    out = {}
    try:
        for name in sorted(os.listdir(UPDATE_DIR)):
            if _UPDATE_NAME.match(name) and name not in _UPDATE_SKIP:
                with open(os.path.join(UPDATE_DIR, name), "rb") as f:
                    out[name] = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        pass
    return out


class Conn:
    """Сокет клиента + замок: в один сокет пишут сразу несколько потоков (чат, звонок)."""

    def __init__(self, sock):
        self.sock = sock
        self.lock = threading.Lock()
        self._audio = collections.deque()
        self._frame = None
        self._q_lock = threading.Lock()
        self._q_evt = threading.Event()
        self._writer = None

    def close(self):
        """Разрывает соединение. Одного close() мало: на Linux он не прерывает recv(), ждущий в другом потоке,
        и клиент остаётся подключённым. shutdown() будит этот поток и сразу сообщает клиенту о разрыве."""
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass                      # соединение уже разорвано
        try:
            self.sock.close()
        except OSError:
            pass

    def send(self, obj, blob=b""):
        with self.lock:
            send_frame(self.sock, obj, blob)

    def send_media(self, kind, obj, blob=b""):
        """Звук и кадры экрана идут через отдельную очередь и поток записи, чтобы медленный получатель не
        блокировал поток, который читает сокет отправителя. Звук уходит раньше кадров; кадр хранится один
        (новый заменяет неотправленный старый); звука копится не больше ~0.6 с."""
        with self._q_lock:
            if kind == "frame":
                self._frame = (obj, blob)
            else:
                self._audio.append((obj, blob))
                while len(self._audio) > 15:
                    self._audio.popleft()
            if self._writer is None:
                self._writer = threading.Thread(target=self._write_loop, daemon=True)
                self._writer.start()
        self._q_evt.set()

    def _write_loop(self):
        while True:
            self._q_evt.wait()
            while True:
                with self._q_lock:
                    if self._audio:
                        item = self._audio.popleft()
                    elif self._frame:
                        item, self._frame = self._frame, None
                    else:
                        self._q_evt.clear()
                        break
                try:
                    self.send(*item)
                except Exception:
                    return


AVATAR_MAX_IN = 2 * 1024 * 1024     # максимум, который принимаем от клиента
AVATAR_MAX_OUT = 300 * 1024         # максимум, который храним


def prepare_avatar(blob: bytes):
    """Проверяет картинку и приводит к квадрату 256x256 JPEG. Возвращает bytes или None, если это не картинка."""
    if not blob or len(blob) > AVATAR_MAX_IN:
        return None
    if Image is not None:
        try:
            img = Image.open(io.BytesIO(blob))
            img.verify()
            img = Image.open(io.BytesIO(blob)).convert("RGB")
            img = ImageOps.fit(img, (256, 256), Image.LANCZOS)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=88)
            return out.getvalue()
        except Exception:
            return None
    ok = blob[:3] == b"\xff\xd8\xff" or blob[:8] == b"\x89PNG\r\n\x1a\n"
    return blob if ok and len(blob) <= AVATAR_MAX_OUT else None


PHOTO_MAX_IN = 15 * 1024 * 1024     # максимум фото от клиента
PHOTO_SIDE = 1600                   # длинная сторона после сжатия


def prepare_photo(blob: bytes):
    """Проверяет, что это картинка, и приводит к JPEG не больше 1600 px. Возвращает bytes или None."""
    if not blob or len(blob) > PHOTO_MAX_IN or Image is None:
        return None
    try:
        img = Image.open(io.BytesIO(blob))
        img.verify()
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(blob)))
        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, "white")
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
        img.thumbnail((PHOTO_SIDE, PHOTO_SIDE), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, "JPEG", quality=85)
        return out.getvalue()
    except Exception:
        return None


def reply_id(obj):
    """id сообщения, на которое отвечают, из запроса клиента (или None, если прислали мусор)."""
    v = obj.get("reply_to")
    return v if type(v) is int and 0 < v < 2 ** 63 else None


class MessengerServer:
    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT):
        self.host, self.port = host, port
        tgcfg = tgbot.load_config()
        self.db = Database("server_data.db", owner_tg_id=tgcfg["owner_id"])
        self.tg = (tgbot.TgBot(tgcfg["token"], tgcfg["owner_id"], tgcfg["proxy"], on_verified=self.on_tg_verified,
                           lookup_name=lambda uid: (self.db.user_by_id(uid) or {"username": None})["username"])
                   if tgcfg["token"] else None)
        self.clients = {}   # username -> Conn
        self.calls = {}     # username -> {"peer": str, "active": bool}
        self.lock = threading.RLock()
        self.server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_socket.bind((host, port))
        self.server_socket.listen(50)

    def start_tg(self):
        """Запускает Telegram-бота (подтверждение владельца). Без tg_config.json мессенджер работает как раньше."""
        if self.tg:
            threading.Thread(target=self.tg.run, daemon=True).start()
        else:
            print("Telegram-бот не настроен (нет tg_config.json) — значок «В» и функции владельца недоступны")

    def on_tg_verified(self, uid, tg_id):
        """Вызывается ботом, когда владелец нажал Start по своей одноразовой ссылке."""
        self.db.set_tg(uid, tg_id)
        row = self.db.user_by_id(uid)
        if row:
            self.send_to(row["username"], {"event": "tg_status", "badge": self.db.user_badge(uid),
                                           "text": "Telegram подтверждён — теперь рядом с ником у вас значок «В» (владелец)"})
        self.refresh_badges()

    def refresh_badges(self):
        """Плашка поменялась — всем, кто в сети, перерисовываем списки чатов."""
        with self.lock:
            users = list(self.clients)
        self.push_chats_to_users(users)

    def start(self):
        print(f"Сервер запущен на {self.host}:{self.port}")
        while True:
            try:
                conn, addr = self.server_socket.accept()
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except (ConnectionResetError, ConnectionAbortedError):
                continue                        # клиент оборвал соединение ещё до приёма — просто ждём следующего
            except OSError as e:
                if self.server_socket.fileno() == -1:      # сокет сервера закрыт — выходим
                    break
                print(f"Ошибка accept: {e}")
                time.sleep(0.1)
                continue
            threading.Thread(target=self.handle_client, args=(conn, addr), daemon=True).start()

    # ---------- отправка ----------
    def send_to(self, username, obj, blob=b"") -> bool:
        with self.lock:
            c = self.clients.get(username)
        if not c:
            return False
        try:
            c.send(obj, blob)
            return True
        except Exception:
            return False

    def send_media_to(self, username, kind, obj, blob=b"") -> bool:
        """Не блокирующая отправка звука/кадров экрана (см. Conn.send_media)."""
        with self.lock:
            c = self.clients.get(username)
        if not c:
            return False
        c.send_media(kind, obj, blob)
        return True

    def broadcast(self, chat_id, obj, blob=b""):
        for user in self.db.member_usernames(chat_id):
            self.send_to(user, obj, blob)

    def push_chats(self, username):
        row = self.db.get_user(username)
        if not row:
            return
        chats = self.db.user_chats(row["id"])
        with self.lock:
            online = set(self.clients)
        for c in chats:
            c["online"] = c["peer"] in online if c["peer"] else False
        self.send_to(username, {"event": "chat_list", "chats": chats})

    def push_chats_to_users(self, usernames):
        for u in dict.fromkeys(usernames):
            self.push_chats(u)

    def announce_presence(self, username, online):
        with self.lock:
            others = [u for u in self.clients if u != username]
        for u in others:
            self.send_to(u, {"event": "presence", "user": username, "online": online})

    # ---------- звонки ----------
    def end_call(self, user, event):
        """Завершает звонок пользователя и уведомляет собеседника событием event."""
        with self.lock:
            st = self.calls.pop(user, None)
            peer = st["peer"] if st else None
            if peer:
                self.calls.pop(peer, None)
        if st and st.get("db_id"):                      # итог звонка — в историю
            if event == "call_declined":
                status = "declined"
            else:
                status = "ended" if st["active"] else "missed"      # не успели ответить — «пропущен»
            try:
                self.db.set_call_status(st["db_id"], status)
            except Exception as e:
                print(f"Не удалось записать статус звонка: {e!r}")
        if peer and event:
            self.send_to(peer, {"event": event, "from": user})

    def handle_call(self, user, cmd, obj, blob):
        if cmd == "call_invite":
            row = self.db.get_user(str(obj.get("target", "")))
            if not row or row["username"] == user:
                return self.send_to(user, {"event": "call_failed", "text": "Пользователь не найден"})
            target = row["username"]
            with self.lock:
                if user in self.calls:
                    return
                if target not in self.clients:
                    self.db.add_call(user, target, "voice", "failed")
                    return self.send_to(user, {"event": "call_failed", "text": "Абонент не в сети"})
                if target in self.calls:
                    self.db.add_call(user, target, "voice", "failed")
                    return self.send_to(user, {"event": "call_failed", "text": "Абонент занят"})
                call_id = self.db.add_call(user, target, "voice", "ringing")
                self.calls[user] = {"peer": target, "active": False, "db_id": call_id}
                self.calls[target] = {"peer": user, "active": False, "db_id": call_id}
            me = self.db.get_user(user)
            self.send_to(target, {"event": "incoming_call", "from": user, "from_name": me["display_name"]})
            self.send_to(user, {"event": "call_ringing"})

        elif cmd == "call_accept":
            with self.lock:
                st = self.calls.get(user)
                if not st or st["active"]:
                    return
                st["active"] = True
                self.calls[st["peer"]]["active"] = True
                peer = st["peer"]
                db_id = st.get("db_id")
            self.db.set_call_status(db_id, "accepted")
            self.send_to(peer, {"event": "call_accepted", "from": user})

        elif cmd == "call_decline":
            self.end_call(user, "call_declined")

        elif cmd == "call_end":
            self.end_call(user, "call_ended")

        elif cmd == "call_history":
            self.send_to(user, {"event": "call_history", "calls": self.db.call_history(user)})

        elif cmd in ("call_screen_start", "call_screen_stop", "call_screen_frame", "call_screen_ack"):
            with self.lock:
                st = self.calls.get(user)
                peer = st["peer"] if st and st["active"] else None
            if not peer:
                return
            if cmd == "call_screen_frame":
                # собеседника нет на связи — сообщаем отправителю, иначе он будет ждать подтверждение вечно
                if not self.send_media_to(peer, "frame", {"event": "screen_frame"}, blob):
                    self.send_to(user, {"event": "screen_ack", "dropped": True})
            else:
                self.send_to(peer, {"event": cmd[5:]}, blob)      # screen_start / screen_stop / screen_ack

        elif cmd == "call_state":
            # «микрофон выключен» / «звук заглушен» — как значки в Discord: просто пересылаем собеседнику
            with self.lock:
                st = self.calls.get(user)
                peer = st["peer"] if st and st["active"] else None
            if peer:
                self.send_to(peer, {"event": "peer_state", "muted": bool(obj.get("muted")),
                                    "deafened": bool(obj.get("deafened"))})

        elif cmd == "call_audio":
            with self.lock:
                st = self.calls.get(user)
                peer = st["peer"] if st and st["active"] else None
            if peer:
                self.send_media_to(peer, "audio", {"event": "call_audio"}, blob)

    # ---------- клиент ----------
    def handle_client(self, sock, addr):
        conn = Conn(sock)
        username, uid = None, None
        try:
            while True:
                obj, blob = recv_frame(sock)
                cmd = obj.get("cmd")
                try:
                    if cmd == "update_manifest":                    # до входа: лаунчер спрашивает, что обновилось
                        conn.send({"event": "update_manifest", "files": update_files()})
                    elif cmd == "update_file":
                        name = str(obj.get("name", ""))
                        if name in update_files():
                            with open(os.path.join(UPDATE_DIR, name), "rb") as f:
                                conn.send({"event": "update_file", "name": name}, zlib.compress(f.read(), 9))
                        else:
                            conn.send({"event": "update_file", "name": name, "error": "нет такого файла"})
                    elif cmd == "login":
                        token = str(obj.get("token", ""))
                        if token:                                   # вход по «запомненному» токену, без пароля
                            row = self.db.user_by_token(str(obj.get("user", "")), token)
                            bad = "Сессия устарела — войдите заново"
                        else:
                            row = self.db.authenticate(str(obj.get("user", "")), str(obj.get("pass", "")))
                            bad = "Неверный логин или пароль"
                        if row is None:
                            conn.send({"status": "error", "text": bad})
                            continue
                        if row["is_banned"]:
                            conn.send({"status": "error", "text": "Аккаунт заблокирован администрацией"})
                            continue
                        username, uid = row["username"], row["id"]
                        with self.lock:
                            old = self.clients.get(username)
                            self.clients[username] = conn
                        if old and old is not conn:
                            old.close()                              # вход с другого устройства — старое отключаем
                        reply = {"status": "ok", "action": "login", "username": username, "user_id": uid,
                                 "display_name": row["display_name"], "profile_status": row["status"],
                                 "badge": self.db.badge(row["tg_id"], row["is_admin"])}
                        if not token and obj.get("remember"):
                            reply["token"] = self.db.create_session(uid)
                        conn.send(reply)
                        self.push_premium(username)
                        self.push_chats(username)
                        self.announce_presence(username, True)
                    elif cmd == "register":
                        if self.db.get_setting("reg_closed") == "1":
                            conn.send({"status": "error", "text": "Регистрация закрыта владельцем"})
                            continue
                        new_id, err = self.db.register(str(obj.get("user", "")), str(obj.get("pass", "")))
                        if err:
                            conn.send({"status": "error", "text": err})
                        else:
                            conn.send({"status": "ok", "action": "register"})
                    elif username:
                        self.handle_command(conn, username, uid, cmd, obj, blob)
                except (ConnectionError, OSError):
                    raise
                except Exception as e:  # ошибка одной команды не должна ронять соединение
                    print(f"Ошибка команды {cmd} от {username}: {e!r}")
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError):
            # клиент закрыл программу / пропала сеть — штатная ситуация, сервер продолжает работать
            print(f"Клиент {username or addr} разорвал соединение")
        except Exception as e:
            print(f"Клиент {username or addr} отключился: {e}")
        finally:
            try:
                if username:
                    with self.lock:
                        mine = self.clients.get(username) is conn
                        if mine:
                            del self.clients[username]
                    if mine:
                        self.end_call(username, "call_ended")
                        self.announce_presence(username, False)
            except Exception as e:                      # уборка за клиентом никогда не должна ронять поток
                print(f"Ошибка при очистке клиента {username}: {e!r}")
            try:
                sock.close()
            except OSError:
                pass

    # ---------- роли и модерация ----------
    def role_of(self, uid):
        """'owner' | 'admin' | None — по данным базы, не по словам клиента."""
        return self.db.user_badge(uid)

    @staticmethod
    def fmt_left(sec):
        m = int(sec // 60) + 1
        if m >= 1440:
            return f"{m // 1440} дн. {m % 1440 // 60} ч."
        return f"{m // 60} ч. {m % 60} мин." if m >= 60 else f"{m} мин."

    def muted_notice(self, conn, uid):
        """True (и объяснение пользователю), если ему сейчас нельзя писать."""
        left = self.db.mute_left(uid)
        if left > 0:
            conn.send({"event": "notice", "text": f"Вам запрещено писать ещё {self.fmt_left(left)}"})
            return True
        return False

    def uname(self, uid):
        row = self.db.user_by_id(uid)
        return row["username"] if row else "?"

    def moderate_delete(self, uid, mid):
        """Владелец удаляет любые сообщения, админ — сообщения обычных пользователей. Возвращает chat_id или None."""
        role = self.role_of(uid)
        if role is None:
            return None
        sender = self.db.message_sender(mid)
        if sender is None:
            return None
        if role == "admin" and self.db.badge(sender["tg_id"], sender["is_admin"]) is not None:
            return None                                           # админ не трогает сообщения владельца и других админов
        cid = self.db.delete_message(mid, uid, force=True)
        if cid is not None:
            self.db.log_action(self.uname(uid), "удалил сообщение", sender["username"])
        return cid

    def kick(self, username):
        """Разрывает соединение пользователя (после бана)."""
        with self.lock:
            c = self.clients.get(username)
        if c:
            try:
                c.send({"event": "kicked", "text": "Ваш аккаунт заблокирован"})
            except Exception:
                pass                  # уведомить не вышло — соединение всё равно рвём
            c.close()

    def watch_bans(self):
        """Отключает тех, кого забанили через админ-панель (она меняет только базу)."""
        while True:
            time.sleep(2)
            try:
                with self.lock:
                    online = list(self.clients)
                for name in online:
                    row = self.db.get_user(name)
                    if row and row["is_banned"]:
                        self.kick(name)
            except Exception as e:
                print(f"Проверка банов: {e!r}")

    def handle_admin(self, conn, username, uid, cmd, obj):
        role = self.role_of(uid)
        if role is None:
            return conn.send({"event": "notice", "text": "Недостаточно прав"})
        owner = role == "owner"

        if cmd == "admin_users":
            with self.lock:
                online = set(self.clients)
            users = self.db.list_users()
            for u in users:
                u["online"] = u["username"] in online
            conn.send({"event": "admin_users", "users": users, "stats": self.db.stats(), "role": role,
                       "reg_closed": self.db.get_setting("reg_closed") == "1"})
            return

        if cmd == "admin_broadcast":
            if not owner:
                return conn.send({"event": "notice", "text": "Рассылка доступна только владельцу"})
            text = str(obj.get("text", "")).strip()[:500]
            title = str(obj.get("title", "")).strip()[:100] or "Объявление"
            if not text:
                return conn.send({"event": "notice", "text": "Введите текст объявления"})
            me = self.db.get_user(username)
            news = self.db.add_news(title, text)             # сохраняем в ленту — увидят и те, кто сейчас не в сети
            with self.lock:
                targets = list(self.clients)
            for u in targets:                                # старые клиенты читают text/from, новые — ещё и title/news_id
                self.send_to(u, {"event": "announcement", "text": text, "from": me["display_name"],
                                 "title": title, "news_id": news["id"], "ts": news["ts"]})
            self.db.log_action(username, "объявление", "", text[:80])
            return conn.send({"event": "notice", "text": f"Объявление отправлено: {len(targets)} в сети"})

        if cmd == "admin_log":
            if not owner:
                return conn.send({"event": "notice", "text": "Журнал доступен только владельцу"})
            return conn.send({"event": "admin_log", "entries": self.db.recent_log(100)})

        if cmd == "admin_set_reg":
            if not owner:
                return conn.send({"event": "notice", "text": "Только владелец может закрывать регистрацию"})
            closed = bool(obj.get("closed"))
            self.db.set_setting("reg_closed", "1" if closed else "0")
            self.db.log_action(username, "закрыл регистрацию" if closed else "открыл регистрацию")
            return self.handle_admin(conn, username, uid, "admin_users", {})

        if cmd == "admin_gift":                      # выдача подарка: только владелец, можно и самому себе
            if not owner:
                return conn.send({"event": "notice", "text": "Выдавать подарки может только владелец"})
            row = self.db.get_user(str(obj.get("user", "")))
            if not row or row["is_banned"]:
                return conn.send({"event": "notice", "text": "Пользователь не найден или заблокирован"})
            gift = self.db.grant_gift(row["id"], str(obj.get("gift", "")))
            if gift is None:
                return conn.send({"event": "notice", "text": "Такого подарка нет"})
            title = f"{gift['name']} #{gift['serial']}"
            self.send_gifts(row["username"], row["username"])      # получатель в сети — сразу увидит анимацию
            self.db.log_action(username, "выдал подарок", row["username"], title)
            return conn.send({"event": "notice", "text": f"@{row['username']} получил: {title}"})

        if cmd == "admin_premium":                   # Premium выдаёт и снимает только владелец (можно и себе)
            if not owner:
                return conn.send({"event": "notice", "text": "Выдавать Premium может только владелец"})
            row = self.db.get_user(str(obj.get("user", "")))
            if not row:
                return conn.send({"event": "notice", "text": "Пользователь не найден"})
            on = bool(obj.get("on"))
            self.db.set_premium(row["id"], on)
            self.push_premium()
            self.send_to(row["username"], {"event": "notice", "text": "⭐ Вам выдан тгх Premium!" if on
                                           else "тгх Premium отключён"})
            self.db.log_action(username, "выдал Premium" if on else "снял Premium", row["username"])
            if row["id"] != uid:
                conn.send({"event": "notice", "text": f"@{row['username']}: Premium " + ("выдан" if on else "снят")})
            return

        # дальше — команды над конкретным пользователем
        target = self.db.get_user(str(obj.get("user", "")))
        if not target:
            return conn.send({"event": "notice", "text": "Пользователь не найден"})
        if target["id"] == uid:
            return conn.send({"event": "notice", "text": "Над собой это сделать нельзя"})
        t_role = self.db.badge(target["tg_id"], target["is_admin"])
        if t_role == "owner":
            return conn.send({"event": "notice", "text": "Владельца трогать нельзя"})

        if cmd == "admin_set_admin":
            if not owner:
                return conn.send({"event": "notice", "text": "Назначать админов может только владелец"})
            make = bool(obj.get("admin"))
            self.db.set_admin(target["id"], make)
            self.send_to(target["username"], {"event": "role_changed", "badge": self.db.user_badge(target["id"]),
                                              "text": "Вас назначили админом — рядом с ником теперь «А»" if make
                                              else "Вы больше не админ"})
            self.refresh_badges()
            self.db.log_action(username, "назначил админом" if make else "снял админа", target["username"])
            conn.send({"event": "notice", "text": f"@{target['username']}: " + ("теперь админ" if make else "админ снят")})

        elif cmd == "admin_ban":
            if t_role == "admin" and not owner:
                return conn.send({"event": "notice", "text": "Админа может заблокировать только владелец"})
            ban = bool(obj.get("ban"))
            self.db.set_banned(target["id"], ban)
            if ban:
                if t_role == "admin":
                    self.db.set_admin(target["id"], False)        # забаненный админ лишается прав
                self.kick(target["username"])
                self.refresh_badges()
            self.db.log_action(username, "заблокировал" if ban else "разблокировал", target["username"])
            conn.send({"event": "notice", "text": f"@{target['username']}: " + ("заблокирован" if ban else "разблокирован")})

        elif cmd == "admin_mute":
            if t_role == "admin" and not owner:
                return conn.send({"event": "notice", "text": "Админа может заглушить только владелец"})
            try:
                minutes = max(0, min(int(obj.get("minutes", 0)), 43200))      # до 30 дней; 0 — снять мут
            except (TypeError, ValueError):
                minutes = 0
            self.db.set_muted(target["id"], time.time() + minutes * 60 if minutes else 0)
            tell = (f"Вам запретили писать на {self.fmt_left(minutes * 60 - 1)}" if minutes else "Мут снят — писать можно")
            self.send_to(target["username"], {"event": "notice", "text": tell})
            self.db.log_action(username, f"мут на {self.fmt_left(minutes * 60 - 1)}" if minutes else "снял мут", target["username"])
            conn.send({"event": "notice", "text": f"@{target['username']}: " + ("мут выдан" if minutes else "мут снят")})

        elif cmd == "admin_reset_pass":
            if not owner:
                return conn.send({"event": "notice", "text": "Сбрасывать пароли может только владелец"})
            pw = self.db.reset_password(target["id"])
            self.kick(target["username"])                         # старый вход закрыт, зайти можно только с новым паролем
            self.db.log_action(username, "сбросил пароль", target["username"])
            return conn.send({"event": "admin_pass", "user": target["username"], "password": pw})

        elif cmd == "admin_delete_user":
            if not owner:
                return conn.send({"event": "notice", "text": "Удалять аккаунты может только владелец"})
            name = target["username"]
            private_ids, group_ids, people = [], [], set()
            for c in self.db.user_chats(target["id"]):          # запоминаем, кого это заденет, пока чаты ещё есть
                people.update(self.db.member_usernames(c["id"]))
                (private_ids if c["kind"] == "private" else group_ids).append(c["id"])
            people.discard(name)
            self.db.delete_user(target["id"])
            self.push_premium()
            self.kick(name)
            for u in people:
                for cid in private_ids:
                    self.send_to(u, {"event": "chat_deleted", "chat_id": cid})
                for cid in group_ids:                             # из групп пропали его сообщения — перечитываем историю
                    if self.db.is_member(cid, self.db.get_user(u)["id"]):
                        self.send_to(u, {"event": "history", "chat_id": cid, "messages": self.db.history(cid)})
                        self.send_to(u, {"event": "members_changed", "chat_id": cid})
            self.push_chats_to_users(people)
            self.db.log_action(username, "удалил аккаунт", name)
            conn.send({"event": "notice", "text": f"Аккаунт @{name} удалён"})

        else:
            return
        # открытая панель обновится сама
        self.handle_admin(conn, username, uid, "admin_users", {})

    def push_premium(self, only=None):
        """Список Premium-пользователей: одному (only) или всем, кто в сети."""
        with self.lock:
            targets = [only] if only else list(self.clients)
        event = {"event": "premium", "users": self.db.premium_usernames(),
                 "styles": self.db.premium_styles()}
        for u in targets:
            self.send_to(u, event)

    def send_gifts(self, to, about):
        """Отправляет пользователю to список подарков пользователя about."""
        row = self.db.get_user(about)
        if row:
            self.send_to(to, {"event": "gifts", "user": row["username"], "gifts": self.db.inventory(row["id"])})

    def handle_command(self, conn, username, uid, cmd, obj, blob):
        if cmd and cmd.startswith("call_"):
            return self.handle_call(username, cmd, obj, blob)

        if cmd == "history":
            cid = obj["chat_id"]
            if self.db.is_member(cid, uid):
                conn.send({"event": "history", "chat_id": cid, "messages": self.db.history(cid)})

        elif cmd == "send_msg":
            text = str(obj.get("text", "")).strip()[:8000 if self.db.is_premium(uid) else 4000]      # у Premium лимит вдвое больше
            if text and self.db.is_member(obj["chat_id"], uid) and not self.muted_notice(conn, uid):
                msg = self.db.add_message(obj["chat_id"], uid, "text", text, reply_to=reply_id(obj))
                self.broadcast(obj["chat_id"], {"event": "new_msg", "msg": msg})

        elif cmd == "send_voice":
            if blob and self.db.is_member(obj["chat_id"], uid) and not self.muted_notice(conn, uid):
                msg = self.db.add_message(obj["chat_id"], uid, "voice",
                                          duration=float(obj.get("duration", 0)), voice=blob,
                                          reply_to=reply_id(obj))
                self.broadcast(obj["chat_id"], {"event": "new_msg", "msg": msg})

        elif cmd == "send_image":
            if not blob or not self.db.is_member(obj["chat_id"], uid) or self.muted_notice(conn, uid):
                return
            data = prepare_photo(blob)
            if data is None:
                return conn.send({"event": "notice", "text": "Не удалось обработать фото"
                                  + ("" if Image else " (на сервере нужен Pillow: pip install pillow)")})
            msg = self.db.add_message(obj["chat_id"], uid, "image", str(obj.get("text", "")).strip()[:1000], voice=data,
                                      reply_to=reply_id(obj))
            self.broadcast(obj["chat_id"], {"event": "new_msg", "msg": msg})

        elif cmd == "typing":
            cid = obj.get("chat_id")
            if isinstance(cid, int) and self.db.is_member(cid, uid):
                name = self.db.get_user(username)["display_name"]
                for u in self.db.member_usernames(cid):
                    if u != username:
                        self.send_to(u, {"event": "typing", "chat_id": cid, "user": username, "name": name})

        elif cmd == "delete_msg":
            mid = obj.get("msg_id")
            cid = None
            if isinstance(mid, int):
                cid = self.db.delete_message(mid, uid)
                if cid is None:                                   # не своё сообщение — пробуем как модератор
                    cid = self.moderate_delete(uid, mid)
            if cid is not None:
                self.broadcast(cid, {"event": "msg_deleted", "chat_id": cid, "msg_id": mid})
                self.push_chats_to_users(self.db.member_usernames(cid))     # обновится последнее сообщение в списке

        elif cmd == "get_gifts":
            self.send_gifts(username, str(obj.get("user", "")) or username)

        elif cmd == "transfer_gift":
            gid = obj.get("id")
            row = self.db.get_user(str(obj.get("user", "")))
            if not row or row["is_banned"] or row["id"] == uid:
                return conn.send({"event": "notice", "text": "Нет такого получателя (себе передать нельзя)"})
            gift = (self.db.transfer_gift(gid, uid, row["id"])
                    if type(gid) is int and 0 < gid < 2 ** 63 else None)
            if gift is None:
                return conn.send({"event": "notice", "text": "Этого подарка у вас нет"})
            self.send_gifts(username, username)
            self.send_gifts(row["username"], row["username"])
            conn.send({"event": "notice", "text": f"{gift['name']} #{gift['serial']} передан @{row['username']}"})

        elif cmd == "set_profile_style":
            if self.db.set_profile_style(uid, str(obj.get("color", "")), str(obj.get("emoji", ""))):
                self.push_premium()
            else:
                conn.send({"event": "notice", "text": "Оформление профиля доступно только с тгх Premium"})

        elif cmd == "gifts_seen":
            ids = obj.get("ids")
            if isinstance(ids, list):                      # отметить можно только свои подарки
                self.db.mark_gifts_seen(uid, [i for i in ids[:500] if type(i) is int and 0 < i < 2 ** 63])

        elif cmd == "get_news":
            conn.send({"event": "news_list", "news": self.db.list_news(50)})

        elif cmd == "get_image":
            res = self.db.get_image(obj["msg_id"])
            if res and self.db.is_member(res[0], uid):
                conn.send({"event": "image_data", "msg_id": obj["msg_id"]}, res[1])

        elif cmd == "get_voice":
            res = self.db.get_voice(obj["msg_id"])
            if res and self.db.is_member(res[0], uid):
                conn.send({"event": "voice_data", "msg_id": obj["msg_id"]}, res[1])

        elif cmd == "open_private":
            row = self.db.get_user(str(obj.get("user", "")))
            if not row:
                conn.send({"event": "notice", "text": "Пользователь не найден"})
            elif row["id"] == uid:
                conn.send({"event": "notice", "text": "Нельзя написать самому себе"})
            else:
                cid, _ = self.db.get_or_create_private(uid, row["id"])
                self.push_chats_to_users([username, row["username"]])
                conn.send({"event": "chat_opened", "chat_id": cid})

        elif cmd == "search_users":
            q = str(obj.get("q", ""))[:40]
            with self.lock:
                online = set(self.clients)
            found = self.db.search_users(q, uid)
            for u in found:
                u["online"] = u["username"] in online
            conn.send({"event": "users_found", "q": q, "users": found})

        elif cmd == "members":
            cid = obj["chat_id"]
            if self.db.is_member(cid, uid):
                conn.send({"event": "members", "chat_id": cid, "members": self.db.members(cid)})

        elif cmd == "add_members":
            cid = obj["chat_id"]
            chat = self.db.chat_info(cid)
            if not chat or chat["kind"] != "group" or not self.db.is_member(cid, uid):
                return
            me = self.db.get_user(username)["display_name"]
            added, missing = [], []
            for name in obj.get("members", []):
                row = self.db.get_user(str(name))
                if not row:
                    missing.append(str(name))
                elif self.db.add_member(cid, row["id"]):
                    added.append(row)
            if missing:
                conn.send({"event": "notice", "text": "Не найдены: " + ", ".join(missing)})
            if added:
                self.push_chats_to_users(self.db.member_usernames(cid))   # новые участники получают чат первыми
                names = ", ".join(r["display_name"] for r in added)
                msg = self.db.add_message(cid, None, "system", f"{me} добавил(а): {names}")
                self.broadcast(cid, {"event": "new_msg", "msg": msg})
                self.broadcast(cid, {"event": "members_changed", "chat_id": cid})
            elif not missing:
                conn.send({"event": "notice", "text": "Эти люди уже в группе"})

        elif cmd == "delete_group":
            cid = obj["chat_id"]
            chat = self.db.chat_info(cid)
            if not chat or chat["kind"] != "group" or chat["owner_id"] != uid:
                return conn.send({"event": "notice", "text": "Удалить группу может только её создатель"})
            members = self.db.member_usernames(cid)
            self.db.delete_chat(cid)
            for u in members:
                self.send_to(u, {"event": "chat_deleted", "chat_id": cid})
            self.push_chats_to_users(members)

        elif cmd == "leave_group":
            cid = obj["chat_id"]
            chat = self.db.chat_info(cid)
            if not chat or chat["kind"] != "group" or not self.db.is_member(cid, uid):
                return
            name = self.db.get_user(username)["display_name"]
            others = [m for m in self.db.members(cid) if m["username"] != username]
            if not others:                      # вышел последний — группы больше нет
                self.db.delete_chat(cid)
                conn.send({"event": "chat_deleted", "chat_id": cid})
                return self.push_chats(username)
            new_owner = None
            if chat["owner_id"] == uid:         # создатель вышел — передаём группу самому старому участнику
                new_owner = self.db.get_user(others[0]["username"])
                self.db.set_owner(cid, new_owner["id"])
            self.db.remove_member(cid, uid)
            conn.send({"event": "chat_deleted", "chat_id": cid})
            self.push_chats(username)
            text = f"{name} покинул(а) группу"
            if new_owner:
                text += f". Новый создатель: {new_owner['display_name']}"
            msg = self.db.add_message(cid, None, "system", text)
            self.broadcast(cid, {"event": "new_msg", "msg": msg})
            self.broadcast(cid, {"event": "members_changed", "chat_id": cid})
            self.push_chats_to_users(self.db.member_usernames(cid))

        elif cmd == "update_profile":
            name = str(obj.get("display_name", "")).strip()[:30]
            status = str(obj.get("status", "")).strip()[:140 if self.db.is_premium(uid) else 70]
            if not name:
                return conn.send({"event": "notice", "text": "Имя не может быть пустым"})
            self.db.update_profile(uid, name, status)
            conn.send({"event": "profile_updated", "display_name": name, "status": status})
            people = {username}
            for c in self.db.user_chats(uid):                  # собеседники сразу увидят новое имя
                people.update(self.db.member_usernames(c["id"]))
            self.push_chats_to_users(people)

        elif cmd == "set_avatar":
            data = None if obj.get("remove") else prepare_avatar(blob)
            if not obj.get("remove") and data is None:
                return conn.send({"event": "notice", "text": "Не удалось обработать картинку"})
            self.db.set_avatar(uid, data)
            conn.send({"event": "avatar_updated", "user": username})
            with self.lock:
                others = [u for u in self.clients if u != username]
            for u in others:                                   # у остальных сбросится кэш и фото подтянется заново
                self.send_to(u, {"event": "avatar_changed", "user": username})

        elif cmd == "get_avatar":
            row = self.db.get_user(str(obj.get("user", "")))
            if row:
                conn.send({"event": "avatar_data", "user": row["username"]}, row["avatar"] or b"")

        elif cmd == "change_password":
            err = self.db.change_password(uid, str(obj.get("old", "")), str(obj.get("new", "")))
            if err:
                conn.send({"event": "notice", "text": err})
            else:
                self.db.drop_user_sessions(uid)               # со сменой пароля все «запомненные» входы сбрасываются
                reply = {"event": "password_changed"}
                if obj.get("remember"):                       # а этому устройству сразу выдаём новый
                    reply["token"] = self.db.create_session(uid)
                conn.send(reply)

        elif cmd == "tg_link_start":
            if not self.tg:
                conn.send({"event": "notice", "text": "Telegram-бот не настроен на сервере (tg_config.json)"})
            elif self.tg.owner_id is None:
                conn.send({"event": "notice", "text": "На сервере не указан owner_tg_id (tg_config.json)"})
            elif not self.tg.username:
                conn.send({"event": "notice", "text": "Бот ещё не подключился к Telegram — попробуйте через минуту"})
            else:
                conn.send({"event": "tg_link", "url": self.tg.link(self.tg.new_code(uid))})

        elif cmd == "tg_unlink":
            self.db.clear_tg(uid)
            conn.send({"event": "tg_status", "badge": None, "text": "Telegram отвязан"})
            self.refresh_badges()

        elif cmd == "forget_session":
            self.db.drop_session(uid, str(obj.get("token", "")))

        # ---------- функции владельца и админов (права всегда проверяются здесь, на сервере) ----------
        elif cmd and cmd.startswith("admin_"):
            self.handle_admin(conn, username, uid, cmd, obj)

        elif cmd == "create_group":
            title = str(obj.get("title", "")).strip()[:60]
            if not title:
                return conn.send({"event": "notice", "text": "Введите название группы"})
            ids, names = [], [username]
            for name in obj.get("members", []):
                row = self.db.get_user(str(name))
                if row and row["id"] != uid:
                    ids.append(row["id"])
                    names.append(row["username"])
            cid = self.db.create_group(uid, title, ids)
            self.push_chats_to_users(names)
            conn.send({"event": "chat_opened", "chat_id": cid})


if __name__ == "__main__":
    srv = MessengerServer(host="0.0.0.0")      # слушаем все сетевые интерфейсы, чтобы заходили друзья
    srv.start_tg()
    try:
        import webgate                         # мобильная версия для iPhone/Android: http://<адрес сервера>:8080
        webgate.start(DEFAULT_PORT)
    except Exception as e:
        print("Веб-версия для телефона не запущена:", e)
    threading.Thread(target=srv.watch_bans, daemon=True).start()
    srv.start()
