"""База данных сервера (SQLite): пользователи, чаты, участники, сообщения, новости, история звонков."""
import hashlib
import hmac
import os
import shutil
import re
import secrets
import sqlite3
import threading
import time

# ник: целиком латиницей ИЛИ целиком кириллицей (цифры и «_» — к любому); смесь запрещена, чтобы нельзя было
# подделать чужой ник похожими буквами (латинская a и русская а)
USERNAME_RE = re.compile(r"^(?:[A-Za-z0-9_]{3,20}|[А-Яа-яЁё0-9_]{3,20})$")
PBKDF2_ROUNDS = 200_000
SESSION_DAYS = 90            # сколько живёт «запомненный» вход
SESSIONS_PER_USER = 10       # сколько устройств можно держать входом одновременно

MESSAGES_TABLE = """CREATE TABLE messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id   INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    sender_id INTEGER REFERENCES users(id),
    kind      TEXT NOT NULL CHECK (kind IN ('text', 'voice', 'system', 'image')),
    text      TEXT NOT NULL DEFAULT '',
    duration  REAL NOT NULL DEFAULT 0,
    voice     BLOB,
    ts        REAL NOT NULL
)"""

# какие подарки умеет выдавать владелец: ключ -> (название, редкость)
GIFT_CATALOG = {
    "heart": ("Сердце", "common"),
    "star": ("Звезда", "rare"),
    "diamond": ("Алмаз", "epic"),
    "crown": ("Корона", "legendary"),
    "clover": ("Клевер удачи", "common"),
    "cake": ("Праздничный торт", "common"),
    "potion": ("Звёздное зелье", "rare"),
    "rocket": ("Ракета", "rare"),
    "octopus": ("Плюшевый осьминог", "epic"),
    "bear": ("Плюшевый мишка", "epic"),
    "axolotl": ("Плюшевый аксолотль", "legendary"),
}

# оформление профиля для Premium: только значения из этих списков
PROFILE_COLORS = {"violet": "#7c4dff", "ocean": "#1c8adb", "emerald": "#12a574", "sunset": "#f0653a",
                  "rose": "#e0458b", "gold": "#c99700"}
PROFILE_EMOJI = ("⭐", "🔥", "💎", "👑", "🚀", "🌙", "🍀", "⚡")

SCHEMA = """
CREATE TABLE IF NOT EXISTS gifts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    image_path TEXT NOT NULL,                  -- ключ картинки (heart, star...), рисует её клиент
    rarity     TEXT NOT NULL CHECK (rarity IN ('common', 'rare', 'epic', 'legendary')),
    serial     INTEGER NOT NULL,               -- номер экземпляра: «Корона #3»
    owner_id   INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS user_inventory (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    gift_id     INTEGER NOT NULL UNIQUE REFERENCES gifts(id) ON DELETE CASCADE,
    received_at REAL NOT NULL,
    is_new      INTEGER NOT NULL DEFAULT 1,    -- получатель ещё не видел поздравление
    PRIMARY KEY (user_id, gift_id)
);
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    username     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    pass_hash    BLOB NOT NULL,
    salt         BLOB NOT NULL,
    display_name TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT '',
    avatar       BLOB,
    created      REAL NOT NULL,
    uname_key    TEXT,
    tg_id        INTEGER,
    is_admin     INTEGER NOT NULL DEFAULT 0,
    is_banned    INTEGER NOT NULL DEFAULT 0,
    is_premium   INTEGER NOT NULL DEFAULT 0,
    prem_color   TEXT NOT NULL DEFAULT 'violet',
    prem_emoji   TEXT NOT NULL DEFAULT '⭐',
    muted_until  REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chats (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    kind     TEXT NOT NULL CHECK (kind IN ('private', 'group')),
    title    TEXT NOT NULL DEFAULT '',
    owner_id INTEGER REFERENCES users(id),
    created  REAL NOT NULL,
    private_key TEXT                 -- «мин_id:макс_id» для личного чата; уникален, защита от дублей
);
CREATE TABLE IF NOT EXISTS chat_members (
    chat_id INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    joined  REAL NOT NULL,
    PRIMARY KEY (chat_id, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id   INTEGER NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    sender_id INTEGER REFERENCES users(id),
    kind      TEXT NOT NULL CHECK (kind IN ('text', 'voice', 'system', 'image')),
    text      TEXT NOT NULL DEFAULT '',
    duration  REAL NOT NULL DEFAULT 0,
    voice     BLOB,
    ts        REAL NOT NULL,
    reply_to  INTEGER                 -- id сообщения, на которое отвечают (NULL — не ответ)
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
CREATE INDEX IF NOT EXISTS idx_members_user ON chat_members(user_id);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_log (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      REAL NOT NULL,
    actor   TEXT NOT NULL,
    action  TEXT NOT NULL,
    target  TEXT NOT NULL DEFAULT '',
    details TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS news (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    text  TEXT NOT NULL DEFAULT '',
    ts    REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS calls (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    caller   TEXT NOT NULL,                       -- ник звонившего (ник, а не id: история переживает удаление аккаунта)
    receiver TEXT NOT NULL,
    type     TEXT NOT NULL DEFAULT 'voice',
    status   TEXT NOT NULL DEFAULT 'ringing',     -- ringing | accepted | ended | declined | missed | failed
    ts       REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_calls_caller ON calls(caller, id);
CREATE INDEX IF NOT EXISTS idx_calls_receiver ON calls(receiver, id);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash BLOB PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created    REAL NOT NULL
);
"""

MSG_SELECT = (
    "SELECT m.id, m.chat_id, m.kind, m.text, m.duration, m.ts, u.username, u.display_name, u.tg_id, u.is_admin, "
    "m.reply_to, r.id AS r_id, r.kind AS r_kind, substr(r.text, 1, 120) AS r_text, ru.display_name AS r_name "
    "FROM messages m LEFT JOIN users u ON u.id = m.sender_id "
    "LEFT JOIN messages r ON r.id = m.reply_to AND r.chat_id = m.chat_id "
    "LEFT JOIN users ru ON ru.id = r.sender_id"
)


def hash_password(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)


class Database:
    """Потокобезопасная обёртка: одно соединение + RLock."""

    def __init__(self, path: str = "messenger.db", owner_tg_id: int | None = None):
        self.owner_tg_id = owner_tg_id          # Telegram ID владельца (из tg_config.json); плашка — только у него
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        # SQLite сам сравнивает без учёта регистра только латиницу — для русских ников и имён свёртка регистра своя
        self._conn.create_function("CF", 1, lambda v: (v or "").casefold())
        self._lock = threading.RLock()
        with self._lock:
            self._migrate_messages(path)
            self._conn.execute("PRAGMA foreign_keys = ON")
            self._conn.executescript(SCHEMA)
            self._migrate_users()
            self._migrate_chats()
            self._migrate_replies()
            self._conn.commit()

    def _migrate_replies(self):
        """Старые базы: в messages нет колонки reply_to. Добавляем — старые сообщения остаются как есть."""
        if "reply_to" not in [r["name"] for r in self._conn.execute("PRAGMA table_info(messages)")]:
            self._conn.execute("ALTER TABLE messages ADD COLUMN reply_to INTEGER")

    def _migrate_users(self):
        """Старые базы: в users нет колонки tg_id (привязка к Telegram). Добавляем, данные не трогаем."""
        cols = [r["name"] for r in self._conn.execute("PRAGMA table_info(users)")]
        if "tg_id" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN tg_id INTEGER")
        if "uname_key" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN uname_key TEXT")
        for r in self._conn.execute("SELECT id, username FROM users WHERE uname_key IS NULL").fetchall():
            self._conn.execute("UPDATE users SET uname_key=? WHERE id=?", (r["username"].casefold(), r["id"]))
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_key ON users(uname_key)")
        if "is_admin" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
        if "is_premium" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN is_premium INTEGER NOT NULL DEFAULT 0")
        for column, default in (("prem_color", "violet"), ("prem_emoji", "⭐")):
            if column not in cols:
                self._conn.execute(f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT '{default}'")
        if "muted_until" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN muted_until REAL NOT NULL DEFAULT 0")
        if "is_banned" not in cols:
            # Старые базы: колонка называлась banned. Переименовываем — флаги блокировки сохраняются.
            if "banned" in cols:
                try:
                    self._conn.execute("ALTER TABLE users RENAME COLUMN banned TO is_banned")   # SQLite 3.25+
                except sqlite3.OperationalError:       # совсем старый SQLite: добавляем колонку и копируем значения
                    self._conn.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0")
                    self._conn.execute("UPDATE users SET is_banned = banned")
            else:
                self._conn.execute("ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0")
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_tg ON users(tg_id) WHERE tg_id IS NOT NULL")

    @staticmethod
    def _private_key(uid_a: int, uid_b: int) -> str:
        """Ключ личного чата не зависит от порядка пары: (3, 7) и (7, 3) дают одно и то же."""
        return f"{min(uid_a, uid_b)}:{max(uid_a, uid_b)}"

    def _migrate_chats(self):
        """Старые базы: у личных чатов нет private_key, а дубли уже могли появиться.
        1) добавляем колонку и заполняем ключи; 2) дубли сливаем в самый старый чат (сообщения переносятся);
        3) ставим UNIQUE-индекс — теперь второй такой чат база создать не даст."""
        c = self._conn
        cols = [r["name"] for r in c.execute("PRAGMA table_info(chats)")]
        if "private_key" not in cols:
            c.execute("ALTER TABLE chats ADD COLUMN private_key TEXT")
        for ch in c.execute("SELECT id FROM chats WHERE kind='private' AND private_key IS NULL").fetchall():
            ids = [r["user_id"] for r in c.execute("SELECT user_id FROM chat_members WHERE chat_id=?", (ch["id"],))]
            if len(ids) == 2:
                c.execute("UPDATE chats SET private_key=? WHERE id=?", (self._private_key(*ids), ch["id"]))
        dup_keys = c.execute("SELECT private_key FROM chats WHERE private_key IS NOT NULL "
                             "GROUP BY private_key HAVING COUNT(*) > 1").fetchall()
        for row in dup_keys:
            ids = [r["id"] for r in c.execute("SELECT id FROM chats WHERE private_key=? ORDER BY id",
                                              (row["private_key"],))]
            keep, extra = ids[0], ids[1:]
            for dup in extra:
                c.execute("UPDATE messages SET chat_id=? WHERE chat_id=?", (keep, dup))
                c.execute("DELETE FROM chat_members WHERE chat_id=?", (dup,))
                c.execute("DELETE FROM chats WHERE id=?", (dup,))
            print(f"[БД] Слито дублей личного чата {row['private_key']}: {len(extra)}")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_chats_private ON chats(private_key) "
                  "WHERE private_key IS NOT NULL")

    # ---------- плашки и привязка Telegram ----------
    def badge(self, tg_id, is_admin=0) -> str | None:
        """Роль для значка: 'owner' (буква «В») — Telegram ID совпал с owner_tg_id; 'admin' (буква «А») — назначен
        владельцем. Роль всегда считается на сервере, подделать её с клиента нельзя."""
        if tg_id is not None and self.owner_tg_id is not None and tg_id == self.owner_tg_id:
            return "owner"
        return "admin" if is_admin else None

    def user_badge(self, uid: int) -> str | None:
        rows = self._query("SELECT tg_id, is_admin FROM users WHERE id=?", (uid,))
        return self.badge(rows[0]["tg_id"], rows[0]["is_admin"]) if rows else None

    # ---------- функции владельца и админов ----------
    def set_admin(self, uid: int, value: bool):
        self._execute("UPDATE users SET is_admin=? WHERE id=?", (1 if value else 0, uid))

    def set_banned(self, uid: int, value: bool):
        self._execute("UPDATE users SET is_banned=? WHERE id=?", (1 if value else 0, uid))
        if value:
            self.drop_user_sessions(uid)        # забаненный теряет все «запомненные» входы

    def list_users(self) -> list[dict]:
        rows = self._query("SELECT username, display_name, tg_id, is_admin, is_banned, muted_until, created FROM users "
                           "ORDER BY created")
        now = time.time()
        return [{"username": r["username"], "display_name": r["display_name"],
                 "badge": self.badge(r["tg_id"], r["is_admin"]), "banned": bool(r["is_banned"]),
                 "muted_left": int((r["muted_until"] - now) // 60) + 1 if r["muted_until"] > now else 0,
                 "created": r["created"]} for r in rows]

    # ---------- мут, сброс пароля, настройки, журнал ----------
    def set_muted(self, uid: int, until: float):
        """until — момент, до которого нельзя писать (0 — снять мут)."""
        self._execute("UPDATE users SET muted_until=? WHERE id=?", (until, uid))

    def mute_left(self, uid: int) -> float:
        rows = self._query("SELECT muted_until FROM users WHERE id=?", (uid,))
        return max(0.0, rows[0]["muted_until"] - time.time()) if rows else 0.0

    def reset_password(self, uid: int) -> str:
        """Ставит случайный временный пароль и сбрасывает все входы. Возвращает пароль (нигде не сохраняется)."""
        pw = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))
        salt = os.urandom(16)
        self._execute("UPDATE users SET pass_hash=?, salt=? WHERE id=?", (hash_password(pw, salt), salt, uid))
        self.drop_user_sessions(uid)
        return pw

    def get_setting(self, key: str, default: str = "") -> str:
        rows = self._query("SELECT value FROM settings WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_setting(self, key: str, value: str):
        self._execute("INSERT INTO settings(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (key, value))

    def log_action(self, actor: str, action: str, target: str = "", details: str = ""):
        """Журнал действий владельца и админов (хранятся последние 1000 записей)."""
        self._execute("INSERT INTO admin_log(ts, actor, action, target, details) VALUES(?,?,?,?,?)",
                      (time.time(), actor, action, target, details))
        self._execute("DELETE FROM admin_log WHERE id <= (SELECT MAX(id) FROM admin_log) - 1000")

    def recent_log(self, limit: int = 100) -> list[dict]:
        rows = self._query("SELECT ts, actor, action, target, details FROM admin_log ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        one = lambda sql: self._query(sql)[0][0]
        return {"users": one("SELECT COUNT(*) FROM users"), "groups": one("SELECT COUNT(*) FROM chats WHERE kind='group'"),
                "chats": one("SELECT COUNT(*) FROM chats WHERE kind='private'"),
                "messages": one("SELECT COUNT(*) FROM messages WHERE kind != 'system'"),
                "banned": one("SELECT COUNT(*) FROM users WHERE is_banned=1"),
                "admins": one("SELECT COUNT(*) FROM users WHERE is_admin=1")}

    def message_sender(self, msg_id: int):
        """Строка отправителя сообщения (users) или None — нужно, чтобы админ не удалял сообщения старших."""
        rows = self._query("SELECT u.* FROM messages m JOIN users u ON u.id=m.sender_id WHERE m.id=?", (msg_id,))
        return rows[0] if rows else None

    def delete_user(self, uid: int) -> dict:
        """Полностью удаляет аккаунт: его сообщения, личные чаты, членство в группах и входы.
        Группы, которые он создал, переходят к самому старому участнику (если участников нет — группа удаляется)."""
        with self._lock:
            c = self._conn
            moved = deleted_groups = 0
            gone = c.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
            if gone:                                  # звонки удалённого аккаунта не должны достаться новому с тем же ником
                self._purge_calls(c, gone["username"])
            for ch in c.execute("SELECT id FROM chats WHERE kind='group' AND owner_id=?", (uid,)).fetchall():
                nxt = c.execute("SELECT user_id FROM chat_members WHERE chat_id=? AND user_id!=? ORDER BY joined LIMIT 1",
                                (ch["id"], uid)).fetchone()
                if nxt:
                    c.execute("UPDATE chats SET owner_id=? WHERE id=?", (nxt["user_id"], ch["id"]))
                    moved += 1
                else:
                    c.execute("DELETE FROM chats WHERE id=?", (ch["id"],))
                    deleted_groups += 1
            c.execute("DELETE FROM chats WHERE kind='private' AND id IN (SELECT chat_id FROM chat_members WHERE user_id=?)", (uid,))
            msgs = c.execute("DELETE FROM messages WHERE sender_id=?", (uid,)).rowcount
            c.execute("DELETE FROM chat_members WHERE user_id=?", (uid,))
            c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            c.execute("DELETE FROM user_inventory WHERE user_id=?", (uid,))
            c.execute("DELETE FROM gifts WHERE owner_id=?", (uid,))
            c.execute("DELETE FROM users WHERE id=?", (uid,))
            c.commit()
        return {"messages": msgs, "groups_moved": moved, "groups_deleted": deleted_groups}

    @staticmethod
    def _purge_calls(conn, username: str):
        """Стирает из истории все звонки, где участвовал этот ник (в любой записи регистра)."""
        conn.execute("DELETE FROM calls WHERE lower(caller)=lower(?) OR lower(receiver)=lower(?)", (username, username))

    def all_usernames(self) -> list[str]:
        return [r["username"] for r in self._query("SELECT username FROM users WHERE is_banned=0")]

    def set_tg(self, uid: int, tg_id: int):
        """Привязывает Telegram ID к аккаунту (у другого аккаунта с этим ID привязка снимается)."""
        with self._lock:
            self._conn.execute("UPDATE users SET tg_id=NULL WHERE tg_id=?", (tg_id,))
            self._conn.execute("UPDATE users SET tg_id=? WHERE id=?", (tg_id, uid))
            self._conn.commit()

    def clear_tg(self, uid: int):
        self._execute("UPDATE users SET tg_id=NULL WHERE id=?", (uid,))

    def user_by_id(self, uid: int):
        rows = self._query("SELECT * FROM users WHERE id = ?", (uid,))
        return rows[0] if rows else None

    def _msg(self, row) -> dict:
        reply = None
        if row["reply_to"] is not None:
            if row["r_id"] is None:                      # исходное сообщение уже удалено
                reply = {"id": row["reply_to"], "deleted": True}
            else:
                reply = {"id": row["r_id"], "kind": row["r_kind"], "text": row["r_text"],
                         "sender_name": row["r_name"] or ""}
        return {
            "reply": reply,
            "id": row["id"], "chat_id": row["chat_id"], "sender": row["username"],
            "sender_name": row["display_name"], "sender_badge": self.badge(row["tg_id"], row["is_admin"]),
            "kind": row["kind"], "text": row["text"], "duration": row["duration"], "ts": row["ts"],
        }

    def _migrate_messages(self, path: str):
        """Старые базы: в таблице messages нет вида «image». Пересоздаём её (данные сохраняются),
        перед этим кладём копию базы рядом (.bak)."""
        row = self._conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='messages'").fetchone()
        if row is None or "'image'" in (row["sql"] or ""):
            return
        if path != ":memory:" and os.path.exists(path):
            try:
                shutil.copyfile(path, path + ".bak")
            except OSError:
                pass
        c = self._conn
        c.execute("PRAGMA foreign_keys = OFF")
        c.executescript("BEGIN; ALTER TABLE messages RENAME TO messages_old; " + MESSAGES_TABLE + "; "
                        "INSERT INTO messages(id, chat_id, sender_id, kind, text, duration, voice, ts) "
                        "SELECT id, chat_id, sender_id, kind, text, duration, voice, ts FROM messages_old; "
                        "DROP TABLE messages_old; "
                        "CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id); COMMIT;")

    # ---------- низкоуровневые помощники ----------
    def _query(self, sql: str, params=()):
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def _execute(self, sql: str, params=()) -> int:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur.lastrowid

    # ---------- пользователи ----------
    def register(self, username: str, password: str):
        """Возвращает (user_id, None) или (None, текст ошибки)."""
        username = username.strip()
        if not USERNAME_RE.match(username):
            return None, "Ник: 3–20 символов, цифры и «_», буквы — либо только латиница, либо только русские (не вперемешку)"
        if len(password) < 4:
            return None, "Пароль должен быть не короче 4 символов"
        salt = os.urandom(16)
        try:
            uid = self._execute(
                "INSERT INTO users(username, uname_key, pass_hash, salt, display_name, created) VALUES(?,?,?,?,?,?)",
                (username, username.casefold(), hash_password(password, salt), salt, username, time.time()),
            )
        except sqlite3.IntegrityError:
            return None, "Такой ник уже занят"
        with self._lock:                              # новый аккаунт начинает с пустой историей звонков
            self._purge_calls(self._conn, username)
            self._conn.commit()
        return uid, None

    def authenticate(self, username: str, password: str):
        row = self.get_user(username)
        if row is None:
            return None
        expected = hash_password(password, row["salt"])
        return row if hmac.compare_digest(expected, row["pass_hash"]) else None

    # ---------- «запомнить вход» ----------
    # В базе хранится только хэш токена: утечка базы не даёт войти в чужой аккаунт.
    @staticmethod
    def _token_hash(token: str) -> bytes:
        return hashlib.sha256(token.encode("utf-8")).digest()

    def create_session(self, uid: int) -> str:
        token = secrets.token_urlsafe(32)
        self._execute("INSERT INTO sessions(token_hash, user_id, created) VALUES(?,?,?)",
                      (self._token_hash(token), uid, time.time()))
        self._execute("DELETE FROM sessions WHERE user_id=? AND token_hash NOT IN "
                      "(SELECT token_hash FROM sessions WHERE user_id=? ORDER BY created DESC LIMIT ?)",
                      (uid, uid, SESSIONS_PER_USER))
        return token

    def user_by_token(self, username: str, token: str):
        """Строка пользователя, если токен верный и не просрочен, иначе None."""
        row = self.get_user(username)
        if row is None or not token:
            return None
        rows = self._query("SELECT created FROM sessions WHERE user_id=? AND token_hash=?",
                           (row["id"], self._token_hash(token)))
        if not rows or time.time() - rows[0]["created"] > SESSION_DAYS * 86400:
            return None
        return row

    def drop_session(self, uid: int, token: str):
        self._execute("DELETE FROM sessions WHERE user_id=? AND token_hash=?", (uid, self._token_hash(token)))

    def drop_user_sessions(self, uid: int):
        self._execute("DELETE FROM sessions WHERE user_id=?", (uid,))

    def get_user(self, username: str):
        rows = self._query("SELECT * FROM users WHERE uname_key = ?", (username.strip().casefold(),))
        return rows[0] if rows else None

    def search_users(self, query: str, exclude_id: int, limit: int = 8) -> list[dict]:
        """Подсказки по нику/имени: сначала совпадения с начала ника, потом остальные."""
        q = query.strip().lstrip("@").casefold()
        if not q:
            return []
        esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self._query(
            "SELECT id, username, display_name, status, tg_id, is_admin FROM users WHERE id != ? AND is_banned=0 AND "
            "(CF(username) LIKE ? ESCAPE '\\' OR CF(display_name) LIKE ? ESCAPE '\\') "
            "ORDER BY (CF(username) LIKE ? ESCAPE '\\') DESC, username LIMIT ?",
            (exclude_id, f"%{esc}%", f"%{esc}%", f"{esc}%", limit))
        return [{"username": r["username"], "display_name": r["display_name"], "status": r["status"],
                 "badge": self.badge(r["tg_id"], r["is_admin"])} for r in rows]

    def update_profile(self, uid: int, display_name: str, status: str, avatar: bytes | None = None):
        if avatar is None:
            self._execute("UPDATE users SET display_name=?, status=? WHERE id=?", (display_name, status, uid))
        else:
            self._execute("UPDATE users SET display_name=?, status=?, avatar=? WHERE id=?",
                          (display_name, status, avatar, uid))

    def change_password(self, uid: int, old: str, new: str):
        """Возвращает None при успехе или текст ошибки."""
        rows = self._query("SELECT username, pass_hash, salt FROM users WHERE id=?", (uid,))
        if not rows or not hmac.compare_digest(hash_password(old, rows[0]["salt"]), rows[0]["pass_hash"]):
            return "Текущий пароль указан неверно"
        if len(new) < 4:
            return "Новый пароль должен быть не короче 4 символов"
        salt = os.urandom(16)
        self._execute("UPDATE users SET pass_hash=?, salt=? WHERE id=?", (hash_password(new, salt), salt, uid))
        return None

    def set_avatar(self, uid: int, data: bytes | None):
        """Сохраняет аватарку (None — удалить)."""
        self._execute("UPDATE users SET avatar=? WHERE id=?", (data, uid))

    def get_avatar(self, username: str):
        rows = self._query("SELECT avatar FROM users WHERE uname_key = ?", (str(username).strip().casefold(),))
        return rows[0]["avatar"] if rows else None

    # ---------- чаты ----------
    def is_member(self, chat_id: int, uid: int) -> bool:
        return bool(self._query("SELECT 1 FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid)))

    def chat_info(self, chat_id: int):
        rows = self._query("SELECT * FROM chats WHERE id=?", (chat_id,))
        return rows[0] if rows else None

    def member_usernames(self, chat_id: int) -> list[str]:
        rows = self._query(
            "SELECT u.username FROM chat_members m JOIN users u ON u.id=m.user_id WHERE m.chat_id=?", (chat_id,))
        return [r["username"] for r in rows]

    def members(self, chat_id: int) -> list[dict]:
        rows = self._query(
            "SELECT u.username, u.display_name, u.status, u.tg_id, u.is_admin, (c.owner_id = u.id) AS is_owner "
            "FROM chat_members m JOIN users u ON u.id=m.user_id JOIN chats c ON c.id=m.chat_id "
            "WHERE m.chat_id=? ORDER BY m.joined", (chat_id,))
        return [{"username": r["username"], "display_name": r["display_name"],
                 "status": r["status"], "is_owner": bool(r["is_owner"]), "badge": self.badge(r["tg_id"], r["is_admin"])} for r in rows]

    def get_or_create_private(self, uid_a: int, uid_b: int):
        """Возвращает (chat_id, создан_ли_новый). Личный чат пары всегда один: ищем по уникальному ключу,
        а если два потока создают чат одновременно — UNIQUE-индекс не пустит второй, и берём уже созданный."""
        if uid_a == uid_b:
            raise ValueError("Личный чат с самим собой не создаётся")
        key = self._private_key(uid_a, uid_b)
        with self._lock:
            rows = self._query("SELECT id FROM chats WHERE kind='private' AND private_key=?", (key,))
            if rows:
                return rows[0]["id"], False
            now = time.time()
            try:
                cur = self._conn.execute(
                    "INSERT INTO chats(kind, created, private_key) VALUES('private', ?, ?)", (now, key))
                cid = cur.lastrowid
                for uid in (uid_a, uid_b):
                    self._conn.execute("INSERT INTO chat_members VALUES(?,?,?)", (cid, uid, now))
                self._conn.commit()
            except sqlite3.IntegrityError:
                self._conn.rollback()
                rows = self._query("SELECT id FROM chats WHERE kind='private' AND private_key=?", (key,))
                if rows:
                    return rows[0]["id"], False
                raise
            return cid, True

    def create_group(self, owner_id: int, title: str, member_ids: list[int]) -> int:
        with self._lock:
            now = time.time()
            cur = self._conn.execute(
                "INSERT INTO chats(kind, title, owner_id, created) VALUES('group', ?, ?, ?)", (title, owner_id, now))
            cid = cur.lastrowid
            for uid in dict.fromkeys([owner_id, *member_ids]):
                self._conn.execute("INSERT INTO chat_members VALUES(?,?,?)", (cid, uid, now))
            self._conn.commit()
            return cid

    def add_member(self, chat_id: int, uid: int) -> bool:
        try:
            self._execute("INSERT INTO chat_members VALUES(?,?,?)", (chat_id, uid, time.time()))
            return True
        except sqlite3.IntegrityError:
            return False

    def remove_member(self, chat_id: int, uid: int):
        self._execute("DELETE FROM chat_members WHERE chat_id=? AND user_id=?", (chat_id, uid))

    def set_owner(self, chat_id: int, uid: int):
        self._execute("UPDATE chats SET owner_id=? WHERE id=?", (uid, chat_id))

    def delete_chat(self, chat_id: int):
        """Удаляет чат; участники и сообщения удаляются каскадом."""
        self._execute("DELETE FROM chats WHERE id=?", (chat_id,))

    def user_chats(self, uid: int) -> list[dict]:
        result = []
        chats = self._query(
            "SELECT c.* FROM chats c JOIN chat_members m ON m.chat_id=c.id WHERE m.user_id=?", (uid,))
        for c in chats:
            members = self._query(
                "SELECT u.id, u.username, u.display_name, u.status, u.tg_id, u.is_admin FROM chat_members m "
                "JOIN users u ON u.id=m.user_id WHERE m.chat_id=?", (c["id"],))
            item = {"id": c["id"], "kind": c["kind"], "title": c["title"], "peer": None,
                    "peer_status": "", "peer_badge": None, "members_count": len(members), "created": c["created"],
                    "owner_id": c["owner_id"]}
            if c["kind"] == "private":
                for m in members:
                    if m["id"] != uid:
                        item.update(title=m["display_name"], peer=m["username"], peer_status=m["status"],
                                peer_badge=self.badge(m["tg_id"], m["is_admin"]))
            last = self._query("SELECT kind, text, ts FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 1",
                               (c["id"],))
            if last:
                k = last[0]["kind"]
                item["last_text"] = "🎤 Голосовое сообщение" if k == "voice" else (
                    "🖼 Фото" if k == "image" else last[0]["text"].replace("\n", " "))
                item["last_ts"] = last[0]["ts"]
            else:
                item["last_text"], item["last_ts"] = "", c["created"]
            result.append(item)
        result.sort(key=lambda x: x["last_ts"], reverse=True)
        return result

    # ---------- новостная лента ----------
    def add_news(self, title: str, text: str) -> dict:
        """Публикует новость, возвращает её запись."""
        now = time.time()
        nid = self._execute("INSERT INTO news(title, text, ts) VALUES(?,?,?)", (title, text, now))
        return {"id": nid, "title": title, "text": text, "ts": now}

    def list_news(self, limit: int = 50) -> list[dict]:
        """Последние новости, сначала самые свежие."""
        rows = self._query("SELECT id, title, text, ts FROM news ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    # ---------- тгх Premium ----------
    def set_premium(self, uid: int, value: bool):
        self._execute("UPDATE users SET is_premium=? WHERE id=?", (1 if value else 0, uid))

    def is_premium(self, uid: int) -> bool:
        return bool(self._query("SELECT 1 FROM users WHERE id=? AND is_premium=1", (uid,)))

    def premium_usernames(self) -> list[str]:
        return [r["username"] for r in self._query("SELECT username FROM users WHERE is_premium=1")]

    def set_profile_style(self, uid: int, color: str, emoji: str) -> bool:
        """Оформление профиля. Только для Premium и только из разрешённых вариантов."""
        if color not in PROFILE_COLORS or emoji not in PROFILE_EMOJI or not self.is_premium(uid):
            return False
        self._execute("UPDATE users SET prem_color=?, prem_emoji=? WHERE id=?", (color, emoji, uid))
        return True

    def premium_styles(self) -> dict:
        rows = self._query("SELECT username, prem_color, prem_emoji FROM users WHERE is_premium=1")
        return {r["username"]: {"color": r["prem_color"], "emoji": r["prem_emoji"]} for r in rows}

    # ---------- NFT-подарки ----------
    def grant_gift(self, uid: int, key: str):
        """Создаёт новый экземпляр подарка и кладёт в инвентарь. Возвращает его данные или None."""
        if key not in GIFT_CATALOG:
            return None
        name, rarity = GIFT_CATALOG[key]
        with self._lock, self._conn:            # всё одной транзакцией
            c = self._conn
            counter = f"gift_serial:{key}"       # счётчик не откатывается при удалении аккаунтов
            row = c.execute("SELECT value FROM settings WHERE key=?", (counter,)).fetchone()
            serial = int(row["value"]) + 1 if row else 1
            c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES(?,?)", (counter, str(serial)))
            gid = c.execute("INSERT INTO gifts(name, image_path, rarity, serial, owner_id) VALUES(?,?,?,?,?)",
                            (name, key, rarity, serial, uid)).lastrowid
            c.execute("INSERT INTO user_inventory(user_id, gift_id, received_at) VALUES(?,?,?)",
                      (uid, gid, time.time()))
        return {"id": gid, "name": name, "image_path": key, "rarity": rarity, "serial": serial}

    def inventory(self, uid: int) -> list[dict]:
        rows = self._query(
            "SELECT g.id, g.name, g.image_path, g.rarity, g.serial, i.received_at, i.is_new "
            "FROM user_inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.user_id=? ORDER BY g.id DESC", (uid,))
        return [dict(r) for r in rows]

    def transfer_gift(self, gift_id: int, from_uid: int, to_uid: int):
        """Передаёт свой подарок другому. Возвращает данные подарка или None, если он не ваш."""
        if from_uid == to_uid:
            return None
        with self._lock, self._conn:
            moved = self._conn.execute(
                "UPDATE user_inventory SET user_id=?, received_at=?, is_new=1 WHERE gift_id=? AND user_id=?",
                (to_uid, time.time(), gift_id, from_uid)).rowcount
            if not moved:
                return None
            self._conn.execute("UPDATE gifts SET owner_id=? WHERE id=?", (to_uid, gift_id))
            return dict(self._conn.execute("SELECT name, serial FROM gifts WHERE id=?", (gift_id,)).fetchone())

    def mark_gifts_seen(self, uid: int, gift_ids: list[int]):
        with self._lock, self._conn:            # одна транзакция вместо записи на диск за каждый подарок
            self._conn.executemany("UPDATE user_inventory SET is_new=0 WHERE user_id=? AND gift_id=?",
                                   [(uid, gid) for gid in gift_ids])

    # ---------- история звонков ----------
    def add_call(self, caller: str, receiver: str, call_type: str = "voice", status: str = "ringing") -> int:
        """Записывает звонок в историю, возвращает его id."""
        return self._execute("INSERT INTO calls(caller, receiver, type, status, ts) VALUES(?,?,?,?,?)",
                             (caller, receiver, call_type, status, time.time()))

    def set_call_status(self, call_id: int | None, status: str):
        """Меняет статус звонка: accepted / ended / declined / missed / failed."""
        if call_id:
            self._execute("UPDATE calls SET status=? WHERE id=?", (status, call_id))

    def call_history(self, username: str, limit: int = 50) -> list[dict]:
        """Звонки, где пользователь был звонящим или получателем (свежие сверху)."""
        rows = self._query("SELECT id, caller, receiver, type, status, ts FROM calls "
                           "WHERE caller=? OR receiver=? ORDER BY id DESC LIMIT ?", (username, username, limit))
        return [dict(r) for r in rows]

    # ---------- сообщения ----------
    def add_message(self, chat_id: int, sender_id: int | None, kind: str, text: str = "",
                    duration: float = 0.0, voice: bytes | None = None, reply_to: int | None = None) -> dict:
        if reply_to is not None and not self._query(          # отвечать можно только на сообщение из этого же чата
                "SELECT 1 FROM messages WHERE id=? AND chat_id=? AND kind != 'system'", (reply_to, chat_id)):
            reply_to = None
        mid = self._execute(
            "INSERT INTO messages(chat_id, sender_id, kind, text, duration, voice, ts, reply_to) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (chat_id, sender_id, kind, text, duration, voice, time.time(), reply_to))
        return self.get_message(mid)

    def get_message(self, mid: int):
        rows = self._query(MSG_SELECT + " WHERE m.id=?", (mid,))
        return self._msg(rows[0]) if rows else None

    def history(self, chat_id: int, limit: int = 200) -> list[dict]:
        rows = self._query(MSG_SELECT + " WHERE m.chat_id=? ORDER BY m.id DESC LIMIT ?", (chat_id, limit))
        return [self._msg(r) for r in reversed(rows)]

    def delete_message(self, msg_id: int, uid: int, force: bool = False):
        """Удаляет своё сообщение (не системное); force=True — модерация: сообщение любого автора.
        Возвращает chat_id или None, если нельзя/нет такого."""
        rows = self._query("SELECT chat_id, sender_id, kind FROM messages WHERE id=?", (msg_id,))
        if not rows or rows[0]["kind"] == "system" or (rows[0]["sender_id"] != uid and not force):
            return None
        self._execute("DELETE FROM messages WHERE id=?", (msg_id,))
        return rows[0]["chat_id"]

    def get_image(self, msg_id: int):
        """Возвращает (chat_id, jpeg-байты) или None."""
        rows = self._query("SELECT chat_id, voice FROM messages WHERE id=? AND kind='image'", (msg_id,))
        return (rows[0]["chat_id"], rows[0]["voice"]) if rows else None

    def get_voice(self, msg_id: int):
        """Возвращает (chat_id, wav-байты) или None."""
        rows = self._query("SELECT chat_id, voice FROM messages WHERE id=? AND kind='voice'", (msg_id,))
        return (rows[0]["chat_id"], rows[0]["voice"]) if rows else None
