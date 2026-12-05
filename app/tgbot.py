"""Подтверждение владельца через Telegram.

Как это работает:
  1. В мессенджере вы нажимаете «Подтвердить через Telegram» — сервер выдаёт одноразовую ссылку
     https://t.me/<бот>?start=<код> (живёт 10 минут, одно использование).
  2. Вы открываете её в Telegram и жмёте «Start». Бот видит ваш Telegram ID, который подделать нельзя.
  3. Если ID совпадает с owner_tg_id из tg_config.json — бот спрашивает «Подтвердить аккаунт @ник?» и после «Да»
     аккаунт получает значок «В» (владелец). Вопрос нужен, чтобы никто не мог подсунуть вам СВОЮ ссылку.
     Если ID не совпадает — бот отказывает, и у любого другого человека значок не появится.

Настройка: файл tg_config.json рядом с server.py (или переменные окружения TGX_BOT_TOKEN / TGX_OWNER_ID):
  {"bot_token": "123456:AA...", "owner_tg_id": 123456789, "proxy": ""}
Токен бота выдаёт @BotFather (/newbot). Свой Telegram ID узнайте у вашего бота командой /id.
proxy — необязательно, например "http://127.0.0.1:8118" или "socks5h://..." не поддерживается, нужен http(s)-прокси
(нужен, если Telegram у вас заблокирован). Серверу нужен выход в интернет к api.telegram.org.
Только стандартная библиотека Python.
"""
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
CONFIG_NAME = "tg_config.json"
CODE_TTL = 600           # сколько живёт ссылка, секунд
MAX_PENDING = 200        # защита от засорения памяти


def load_config() -> dict:
    """Читает tg_config.json и переменные окружения. owner_id = None, если не задан."""
    cfg = {}
    path = os.path.join(HERE, CONFIG_NAME)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            print(f"Не удалось прочитать {CONFIG_NAME}:", e)
    token = str(os.environ.get("TGX_BOT_TOKEN") or cfg.get("bot_token") or "").strip()
    raw_owner = str(os.environ.get("TGX_OWNER_ID") or cfg.get("owner_tg_id") or "").strip()
    owner = int(raw_owner) if raw_owner.isdigit() else None
    proxy = str(os.environ.get("TGX_PROXY") or cfg.get("proxy") or "").strip()
    return {"token": token, "owner_id": owner, "proxy": proxy}


class TgBot:
    def __init__(self, token: str, owner_id, proxy: str = "", on_verified=None, lookup_name=None):
        self.owner_id = owner_id
        self.lookup_name = lookup_name          # функция user_id -> ник (показываем в вопросе о подтверждении)
        self.on_verified = on_verified          # функция (user_id, tg_id) — вызывается при успешном подтверждении
        self.username = None                    # станет известен после getMe
        self._base = f"https://api.telegram.org/bot{token}/"
        handlers = [urllib.request.ProxyHandler({"https": proxy, "http": proxy})] if proxy else []
        self._opener = urllib.request.build_opener(*handlers)
        self._pending = {}                      # код -> (user_id, срок)
        self._lock = threading.Lock()

    # ---------- Telegram API ----------
    def _call(self, method: str, params: dict | None = None, timeout: int = 40):
        data = urllib.parse.urlencode(params or {}).encode()
        with self._opener.open(urllib.request.Request(self._base + method, data=data), timeout=timeout) as r:
            res = json.loads(r.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(res.get("description", "ошибка Telegram"))
        return res["result"]

    def _say(self, chat_id, text):
        try:
            self._call("sendMessage", {"chat_id": chat_id, "text": text}, timeout=15)
        except Exception as e:
            print("Telegram: не удалось отправить сообщение:", e)

    # ---------- одноразовые коды ----------
    def new_code(self, uid: int) -> str:
        now = time.time()
        with self._lock:
            for c in [c for c, (u, exp) in self._pending.items() if exp < now or u == uid]:
                del self._pending[c]            # просроченные и прежние коды этого же пользователя
            if len(self._pending) >= MAX_PENDING:
                self._pending.pop(next(iter(self._pending)))
            code = secrets.token_urlsafe(9)     # A-Z a-z 0-9 _ - : подходит для параметра /start
            self._pending[code] = (uid, now + CODE_TTL)
            return code

    def _take(self, code: str):
        with self._lock:
            item = self._pending.pop(code, None)
        return item[0] if item and item[1] >= time.time() else None

    def link(self, code: str) -> str:
        return f"https://t.me/{self.username}?start={code}"

    # ---------- сообщения боту ----------
    def _handle(self, msg: dict):
        if (msg.get("chat") or {}).get("type") != "private":
            return
        tg_id = (msg.get("from") or {}).get("id")
        chat_id = msg["chat"]["id"]
        parts = (msg.get("text") or "").strip().split(maxsplit=1)
        cmd = parts[0].split("@")[0].lower() if parts else ""
        if cmd == "/id":
            self._say(chat_id, f"Ваш Telegram ID: {tg_id}")
        elif cmd == "/start" and len(parts) == 2:
            code = parts[1].strip()
            if self.owner_id is None:
                self._say(chat_id, "Владелец не настроен: впишите свой ID в owner_tg_id (tg_config.json). Узнать ID: /id")
            elif tg_id != self.owner_id:
                self._take(code)                # код сгорает, а человек ничего не узнаёт о владельце
                self._say(chat_id, "Подтвердить аккаунт через этого бота может только владелец мессенджера.")
            else:
                with self._lock:
                    item = self._pending.get(code)
                if not item or item[1] < time.time():
                    self._say(chat_id, "Ссылка устарела или уже использована. Нажмите «Подтвердить через Telegram» ещё раз.")
                    return
                name = (self.lookup_name(item[0]) if self.lookup_name else None) or "?"
                keyboard = {"inline_keyboard": [[{"text": "✅ Да, это мой аккаунт", "callback_data": "y:" + code},
                                                 {"text": "❌ Нет", "callback_data": "n:" + code}]]}
                try:
                    self._call("sendMessage", {
                        "chat_id": chat_id, "reply_markup": json.dumps(keyboard),
                        "text": f"Подтвердить аккаунт @{name} как владельца мессенджера?\n"
                                "Если вы сами не нажимали «Подтвердить через Telegram» — выберите «Нет»."}, timeout=15)
                except Exception as e:
                    print("Telegram: не удалось отправить вопрос:", e)
        elif cmd == "/start":
            self._say(chat_id, "Это бот подтверждения владельца тгx. Откройте ссылку из настроек мессенджера "
                               "(Настройки → Профиль → «Подтвердить через Telegram»). Узнать свой ID: /id")

    def _handle_callback(self, cb: dict):
        """Нажатие «Да» / «Нет» под вопросом о подтверждении."""
        try:
            self._call("answerCallbackQuery", {"callback_query_id": cb["id"]}, timeout=10)
        except Exception:
            pass
        tg_id = (cb.get("from") or {}).get("id")
        chat_id = ((cb.get("message") or {}).get("chat") or {}).get("id")
        data = str(cb.get("data") or "")
        if tg_id != self.owner_id or self.owner_id is None or chat_id is None or data[:2] not in ("y:", "n:"):
            return
        uid = self._take(data[2:])
        if uid is None:
            return self._say(chat_id, "Ссылка устарела или уже использована. Нажмите «Подтвердить через Telegram» ещё раз.")
        if data[0] == "n":
            return self._say(chat_id, "Отменено. Плашка не выдана.")
        if self.on_verified:
            self.on_verified(uid, tg_id)
        self._say(chat_id, "✅ Готово! Аккаунт подтверждён — рядом с ником теперь значок «В» и открыты функции владельца.")

    # ---------- цикл опроса (запускать в потоке) ----------
    def run(self):
        while self.username is None:                       # Telegram мог быть недоступен — пробуем снова
            try:
                self.username = self._call("getMe", timeout=15)["username"]
                try:
                    self._call("deleteWebhook", timeout=15)  # иначе getUpdates не работает
                except Exception:
                    pass
            except Exception as e:
                print("Telegram-бот пока недоступен:", e)
                time.sleep(15)
        print(f"Telegram-бот @{self.username} запущен"
              + ("" if self.owner_id else "  (!) не задан owner_tg_id — отправьте боту /id и впишите число в tg_config.json"))
        offset = 0
        while True:
            try:
                updates = self._call("getUpdates", {"offset": offset, "timeout": 25,
                                                    "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=40)
                for u in updates:
                    offset = u["update_id"] + 1
                    try:
                        if u.get("message"):
                            self._handle(u["message"])
                        elif u.get("callback_query"):
                            self._handle_callback(u["callback_query"])
                    except Exception as e:
                        print("Telegram: ошибка обработки сообщения:", e)
            except Exception as e:
                print("Telegram:", e)
                time.sleep(5)
