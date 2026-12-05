"""Админ-панель тгx: работает напрямую с базой сервера (SQLite).
Запуск на компьютере с сервером:  python admin_panel.py [путь_к_server_data.db]
Файл database.py должен лежать рядом."""
import os
import sys
import time
from tkinter import messagebox

import customtkinter as ctk

from database import Database

BASE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "server_data.db")
REFRESH_MS = 3000          # как часто перечитывать базу
MAX_ROWS = 100             # больше строк customtkinter рисует заметно медленно — дальше помогает поиск


def owner_id():
    """Telegram ID владельца (из tg_config.json), чтобы его нельзя было забанить."""
    try:
        import tgbot
        return tgbot.load_config()["owner_id"]
    except Exception:
        return None


class AdminPanel(ctk.CTk):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.users = []
        self._shown = None           # что сейчас нарисовано в списке (чтобы не мигал при обновлении)
        self.title("тгx · Админ-панель")
        self.geometry("900x600")
        self.minsize(780, 520)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_users()
        self._build_controls()
        self._tick()

    # ---------- слева: пользователи ----------
    def _build_users(self):
        left = ctk.CTkFrame(self, width=380)
        left.grid(row=0, column=0, sticky="nsew", padx=(10, 5), pady=10)
        ctk.CTkLabel(left, text="Пользователи", font=("Segoe UI", 18, "bold")).pack(pady=(12, 6))
        self.search = ctk.CTkEntry(left, placeholder_text="Поиск по нику или имени", width=340)
        self.search.pack(padx=12, pady=(0, 6))
        self.search.bind("<KeyRelease>", lambda e: self.fill_users())
        self.user_list = ctk.CTkScrollableFrame(left, width=360)
        self.user_list.pack(expand=True, fill="both", padx=6, pady=(0, 8))

    def fill_users(self):
        q = self.search.get().strip().lstrip("@").casefold()
        found = [u for u in self.users
                 if not q or q in u["username"].casefold() or q in (u["display_name"] or "").casefold()]
        key = [(u["username"], u["display_name"], u["banned"], u["badge"]) for u in found]
        if key == self._shown:
            return
        self._shown = key
        for w in self.user_list.winfo_children():
            w.destroy()
        if not found:
            ctk.CTkLabel(self.user_list, text="Никого не найдено").pack(pady=30)
        for u in found[:MAX_ROWS]:
            row = ctk.CTkFrame(self.user_list)
            row.pack(fill="x", pady=2)
            if u["badge"] == "owner":
                ctk.CTkLabel(row, text="владелец", width=90, text_color="#f5b301").pack(side="right", padx=8, pady=6)
            else:
                banned = u["banned"]
                ctk.CTkButton(row, text="Разбан" if banned else "Бан", width=90,
                              fg_color="#2e9e57" if banned else "#d64545",
                              hover_color="#247d45" if banned else "#a93636",
                              command=lambda n=u["username"], b=not banned: self.set_ban(n, b)
                              ).pack(side="right", padx=8, pady=6)
            mark = "  ·  админ" if u["badge"] == "admin" else ""
            mark += "  ·  забанен" if u["banned"] else ""
            ctk.CTkLabel(row, text=f"{(u['display_name'] or u['username'])[:24]}\n@{u['username']}{mark}",
                         justify="left", anchor="w").pack(side="left", padx=10, pady=4)
        if len(found) > MAX_ROWS:
            ctk.CTkLabel(self.user_list, text=f"Показаны первые {MAX_ROWS} из {len(found)} — уточните поиск").pack(pady=8)

    def set_ban(self, username, ban):
        if ban and not messagebox.askyesno("Подтверждение", f"Заблокировать @{username}?", parent=self):
            return

        def action():
            row = self.db.get_user(username)
            if not row:
                return self.status("Пользователь не найден", error=True)
            self.db.set_banned(row["id"], ban)           # заодно удаляет «запомненные» входы
            if ban and row["is_admin"]:
                self.db.set_admin(row["id"], False)      # забаненный админ лишается прав (как на сервере)
            self.db.log_action("админ-панель", "заблокировал" if ban else "разблокировал", row["username"])
            self.status(f"@{row['username']}: " + ("заблокирован" if ban else "разблокирован"))

        self.safe(action)
        self.refresh()

    # ---------- справа: управление ----------
    def _build_controls(self):
        right = ctk.CTkFrame(self)
        right.grid(row=0, column=1, sticky="nsew", padx=(5, 10), pady=10)

        ctk.CTkLabel(right, text="Статистика", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=16, pady=(12, 6))
        cards = ctk.CTkFrame(right, fg_color="transparent")
        cards.pack(fill="x", padx=12)
        self.stat_labels = {}
        for i, (key, title) in enumerate((("users", "Пользователи"), ("messages", "Сообщения"), ("banned", "Забанены"))):
            cards.grid_columnconfigure(i, weight=1, uniform="stat")
            card = ctk.CTkFrame(cards)
            card.grid(row=0, column=i, sticky="ew", padx=4)
            self.stat_labels[key] = ctk.CTkLabel(card, text="—", font=("Segoe UI", 26, "bold"))
            self.stat_labels[key].pack(pady=(8, 0))
            ctk.CTkLabel(card, text=title).pack(pady=(0, 8))

        ctk.CTkLabel(right, text="Новая новость", font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=16, pady=(18, 6))
        self.news_title = ctk.CTkEntry(right, placeholder_text="Заголовок")
        self.news_title.pack(fill="x", padx=16, pady=(0, 6))
        self.news_text = ctk.CTkTextbox(right, height=120, wrap="word")
        self.news_text.pack(fill="x", padx=16)
        ctk.CTkButton(right, text="Опубликовать", command=self.publish).pack(anchor="e", padx=16, pady=8)

        ctk.CTkLabel(right, text="Последние новости", font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=16)
        self.news_box = ctk.CTkTextbox(right, wrap="word", state="disabled")
        self.news_box.pack(expand=True, fill="both", padx=16, pady=(4, 6))
        self.status_label = ctk.CTkLabel(right, text="", anchor="w")
        self.status_label.pack(fill="x", padx=16, pady=(0, 8))

    def publish(self):
        title = self.news_title.get().strip()[:100] or "Объявление"
        text = self.news_text.get("1.0", "end").strip()[:500]     # те же пределы, что в server.py
        if not text:
            return self.status("Введите текст новости", error=True)

        def action():
            self.db.add_news(title, text)
            self.db.log_action("админ-панель", "объявление", "", text[:80])
            self.news_title.delete(0, "end")
            self.news_text.delete("1.0", "end")
            self.status("Новость добавлена в ленту")

        self.safe(action)
        self.refresh()

    # ---------- данные ----------
    def refresh(self):
        def action():
            self.users = self.db.list_users()
            stats = self.db.stats()
            for key, label in self.stat_labels.items():
                label.configure(text=str(stats[key]))
            self.fill_users()
            lines = [f"{time.strftime('%d.%m %H:%M', time.localtime(n['ts']))} · {n['title']}\n{n['text']}"
                     for n in self.db.list_news(20)]
            body = "\n\n".join(lines) or "Новостей пока нет"
            if body != self.news_box.get("1.0", "end").rstrip("\n"):
                self.news_box.configure(state="normal")
                self.news_box.delete("1.0", "end")
                self.news_box.insert("1.0", body)
                self.news_box.configure(state="disabled")

        self.safe(action)

    def safe(self, action):
        """База может быть занята сервером — показываем ошибку, а не падаем."""
        try:
            action()
        except Exception as e:
            self.status(f"Ошибка базы: {e}", error=True)

    def status(self, text, error=False):
        self.status_label.configure(text=text, text_color="#e5484d" if error else "#30c060")

    def _tick(self):
        self.refresh()
        self.after(REFRESH_MS, self._tick)


if __name__ == "__main__":
    ctk.set_appearance_mode("Dark")
    if not os.path.isfile(DB_PATH):               # иначе SQLite молча создаст пустую базу
        root = ctk.CTk()
        root.withdraw()
        messagebox.showerror("Админ-панель", f"База не найдена:\n{DB_PATH}")
        sys.exit(1)
    AdminPanel(Database(DB_PATH, owner_tg_id=owner_id())).mainloop()
