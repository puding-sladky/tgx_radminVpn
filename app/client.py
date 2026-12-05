"""Клиент тгx: плоский тёмный минимализм (Telegram / Discord), настройки, темы, голосовые сообщения и звонки."""
import faulthandler
import io
import json
import math
import os
import queue
import random
import socket
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import colorchooser, filedialog

import customtkinter as ctk

import screenshare
import voice
from database import GIFT_CATALOG, PROFILE_COLORS, PROFILE_EMOJI
from gift_art import RARITIES, gift_image
from PIL import Image, ImageFont, ImageOps, ImageDraw, ImageTk
try:
    from plyer import notification
except ImportError:
    notification = None
from protocol import send_frame, recv_frame, DEFAULT_PORT
from theme import (COLOR_KEYS, DEFAULT_SETTINGS, FLAT_KEYS, FONTS, PRESETS, Config, Theme,
                   avatar_color, blend, initials, preset as make_preset)

VERSION = "3.0 · minimal"

# Если программа зависнет или упадёт, в crash.log (рядом с программой) останется, где именно это случилось.
try:
    from theme import BASE as _APP_DIR
    _CRASH = open(os.path.join(_APP_DIR, "crash.log"), "w", buffering=1)
    faulthandler.enable(_CRASH)
except Exception:
    _CRASH = None


# ---------------------------------------------------------------- векторные иконки (рисуем сами, без emoji)
_ICON_CACHE = {}


def icon_mask(name, px):
    """Маска иконки (L, 0..255) размером px*px: белое — сама иконка. Рисуется в 4× и уменьшается: края гладкие."""
    key = (name, px)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    S = px * 4
    im = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(im)
    u = lambda v: v * S                                  # доля стороны -> пиксели
    w = max(2, int(S * 0.085))                           # толщина линии

    def line(x0, y0, x1, y1, width=w):
        d.line([(u(x0), u(y0)), (u(x1), u(y1))], fill=255, width=width)
        r = width / 2
        for x, y in ((x0, y0), (x1, y1)):
            d.ellipse((u(x) - r, u(y) - r, u(x) + r, u(y) + r), fill=255)

    def arc(box, a0, a1, width=w):
        d.arc([u(v) for v in box], a0, a1, fill=255, width=width)

    if name == "plus":
        line(0.5, 0.2, 0.5, 0.8, int(w * 1.1))
        line(0.2, 0.5, 0.8, 0.5, int(w * 1.1))
    elif name == "search":                               # лупа
        d.ellipse((u(0.14), u(0.14), u(0.64), u(0.64)), outline=255, width=w)
        line(0.58, 0.58, 0.86, 0.86)
    elif name == "send":                                 # бумажный самолётик
        d.polygon([(u(0.12), u(0.14)), (u(0.92), u(0.5)), (u(0.12), u(0.86)), (u(0.27), u(0.5))], fill=255)
    elif name == "mic":
        d.rounded_rectangle((u(0.37), u(0.10), u(0.63), u(0.58)), radius=u(0.13), fill=255)
        arc((0.25, 0.30, 0.75, 0.74), 0, 180)
        line(0.5, 0.74, 0.5, 0.88)
        line(0.36, 0.89, 0.64, 0.89)
    elif name == "clip":                                 # скрепка: рисуем вертикально и поворачиваем
        arc((0.34, 0.10, 0.66, 0.42), 180, 360)          # верхняя дуга
        line(0.34, 0.26, 0.34, 0.70)
        line(0.66, 0.26, 0.66, 0.72)
        arc((0.34, 0.54, 0.66, 0.90), 0, 180)            # нижняя дуга
        arc((0.44, 0.30, 0.56, 0.54), 180, 360)          # внутренняя петля
        line(0.44, 0.42, 0.44, 0.76)
        line(0.56, 0.42, 0.56, 0.76)
        arc((0.44, 0.64, 0.56, 0.86), 0, 180)
        im = im.rotate(-40, resample=Image.BICUBIC)
    elif name == "phone":                                # трубка: толстая дуга + две «подушечки» на концах
        d.arc([u(0.14), u(-0.46), u(1.38), u(0.78)], 90, 180, fill=255, width=int(S * 0.17))
        d.rounded_rectangle((u(0.07), u(0.06), u(0.38), u(0.30)), radius=u(0.06), fill=255)
        d.rounded_rectangle((u(0.70), u(0.62), u(0.94), u(0.93)), radius=u(0.06), fill=255)
    elif name == "video":
        d.rounded_rectangle((u(0.08), u(0.26), u(0.62), u(0.74)), radius=u(0.10), fill=255)
        d.polygon([(u(0.68), u(0.5)), (u(0.93), u(0.32)), (u(0.93), u(0.68))], fill=255)
    elif name == "chat":                                 # облачко сообщения
        d.rounded_rectangle((u(0.10), u(0.14), u(0.90), u(0.70)), radius=u(0.2), fill=255)
        d.polygon([(u(0.26), u(0.62)), (u(0.24), u(0.88)), (u(0.50), u(0.66))], fill=255)
    elif name == "news":                                 # газета: прямоугольник со строками-«вырезами»
        d.rounded_rectangle((u(0.16), u(0.12), u(0.84), u(0.88)), radius=u(0.10), fill=255)
        for y in (0.32, 0.50, 0.68):
            d.line([(u(0.30), u(y)), (u(0.70), u(y))], fill=0, width=max(2, int(S * 0.06)))
    elif name == "gear":                                 # шестерёнка
        import math
        for i in range(8):
            a = math.pi * i / 4
            d.line([(u(0.5 + 0.26 * math.cos(a)), u(0.5 + 0.26 * math.sin(a))),
                    (u(0.5 + 0.43 * math.cos(a)), u(0.5 + 0.43 * math.sin(a)))], fill=255, width=int(S * 0.14))
        d.ellipse((u(0.20), u(0.20), u(0.80), u(0.80)), fill=255)
        d.ellipse((u(0.38), u(0.38), u(0.62), u(0.62)), fill=0)
    elif name == "stop":
        d.rounded_rectangle((u(0.26), u(0.26), u(0.74), u(0.74)), radius=u(0.08), fill=255)
    out = im.resize((px, px), Image.LANCZOS)
    _ICON_CACHE[key] = out
    return out


def icon_image(name, px, color):
    """RGBA-картинка иконки заданного цвета."""
    c = color.lstrip("#")
    rgb = tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    img = Image.new("RGBA", (px, px), rgb + (0,))
    img.putalpha(icon_mask(name, px))
    return img


def preview(msg):
    """Короткий текст сообщения для списка чатов и плашек."""
    if msg["kind"] == "voice":
        return "🎤 Голосовое сообщение"
    if msg["kind"] == "image":
        return "🖼 Фото" + (": " + msg["text"].replace("\n", " ") if msg.get("text") else "")
    return msg["text"].replace("\n", " ")


def hhmm(ts):
    return time.strftime("%H:%M", time.localtime(ts))


def day_label(ts):
    d = time.strftime("%Y-%m-%d", time.localtime(ts))
    if d == time.strftime("%Y-%m-%d"):
        return "Сегодня"
    return time.strftime("%d.%m.%Y", time.localtime(ts))


def list_time(ts):
    if time.strftime("%Y-%m-%d", time.localtime(ts)) == time.strftime("%Y-%m-%d"):
        return hhmm(ts)
    return time.strftime("%d.%m", time.localtime(ts))


def scale_of(widget):
    """Во сколько раз customtkinter увеличивает размеры на этом мониторе (масштаб Windows 125–150%)."""
    for getter in (lambda: widget.winfo_toplevel()._get_window_scaling(),
                   lambda: ctk.ScalingTracker.get_widget_scaling(widget),
                   lambda: widget.winfo_fpixels("1i") / 96.0):
        try:
            v = float(getter())
            if v > 0:
                return v
        except Exception:
            continue
    return 1.0


def bind_tree(w, seq, fn):
    w.bind(seq, fn, add="+")
    for c in w.winfo_children():
        bind_tree(c, seq, fn)


def inside(widget, ancestor):
    while widget is not None:
        if widget is ancestor:
            return True
        widget = getattr(widget, "master", None)
    return False


class CircleButton(tk.Canvas):
    """Круглая кнопка. CTkButton с большим радиусом растягивается в овал из-за внутренних отступов,
    поэтому круги рисуем на Canvas. bg — цвет того, что за кнопкой."""

    def __init__(self, master, bg, text="", width=44, height=None, corner_radius=None, fg_color="transparent",
                 hover_color=None, text_color="#ffffff", font=None, command=None, outline=None, shine=None,
                 icon=None):
        size = width
        super().__init__(master, width=size, height=size, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._bgc, self._size = bg, size
        self._fg, self._hover, self._tc, self._cmd = fg_color, hover_color, text_color, command
        self._over = False
        self._oval = self.create_oval(1, 1, size - 1, size - 1, width=1 if outline else 0, outline=outline or "")
        if shine:                                   # блик в левом верхнем углу — «стеклянная» кнопка
            self.create_arc(6, 6, size - 6, size - 6, start=105, extent=65, style="arc", outline=shine, width=2)
        self._txt = self.create_text(size / 2, size / 2, text=text, font=font)
        self._icon, self._icon_cache = icon, {}
        self._img = self.create_image(size / 2, size / 2) if icon else None
        # косая черта поверх иконки (как у выключенного микрофона в Discord); по умолчанию скрыта
        self._slash = self.create_line(size * 0.27, size * 0.27, size * 0.73, size * 0.73, width=max(3, size // 18),
                                       capstyle="round", fill="#e5484d", state="hidden")
        self._paint()
        self.bind("<Enter>", lambda e: self._set_over(True))
        self.bind("<Leave>", lambda e: self._set_over(False))
        self.bind("<ButtonRelease-1>", self._click)

    def _fill(self):
        base = self._bgc if self._fg == "transparent" else self._fg
        return (self._hover or base) if self._over else base

    def _paint(self):
        self.itemconfigure(self._oval, fill=self._fill())
        self.itemconfigure(self._txt, fill=self._tc)
        if self._icon and ImageTk is not None:
            key = (self._icon, self._tc)
            ph = self._icon_cache.get(key)
            if ph is None:
                ph = self._icon_cache[key] = ImageTk.PhotoImage(icon_image(self._icon, int(self._size * 0.5), self._tc))
            self.itemconfigure(self._img, image=ph)

    def _set_over(self, v):
        self._over = v
        self._paint()

    def _click(self, e):
        if self._cmd and 0 <= e.x <= self._size and 0 <= e.y <= self._size:
            self._cmd()

    def configure(self, cnf=None, **kw):
        if "fg_color" in kw:
            self._fg = kw.pop("fg_color")
        if "hover_color" in kw:
            self._hover = kw.pop("hover_color")
        if "text_color" in kw:
            self._tc = kw.pop("text_color")
        if "command" in kw:
            self._cmd = kw.pop("command")
        if "slash" in kw:
            self.itemconfigure(self._slash, state="normal" if kw.pop("slash") else "hidden")
        if "slash_color" in kw:
            self.itemconfigure(self._slash, fill=kw.pop("slash_color"))
        if "text" in kw:
            self.itemconfigure(self._txt, text=kw.pop("text"))
        if "font" in kw:
            self.itemconfigure(self._txt, font=kw.pop("font"))
        self._paint()
        if kw or cnf:
            return super().configure(cnf, **kw)

    config = configure


class Net:
    """Соединение с сервером. Запись защищена замком (аудио и чат пишут из разных потоков)."""

    def __init__(self, on_event, on_close, on_audio, on_screen):
        self.on_event, self.on_close, self.on_audio, self.on_screen = on_event, on_close, on_audio, on_screen
        self.sock = None
        self.lock = threading.Lock()
        self.on_ack = lambda obj: None           # подтверждение кадра экрана (мимо очереди интерфейса)

    def connect(self, host, port):
        self.close()
        s = socket.create_connection((host, port), timeout=6)
        s.settimeout(None)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = s
        threading.Thread(target=self._listen, args=(s,), daemon=True).start()

    def send(self, obj, blob=b"") -> bool:
        s = self.sock
        if not s:
            return False
        try:
            with self.lock:
                send_frame(s, obj, blob)
            return True
        except Exception:
            return False

    def _listen(self, s):
        try:
            while True:
                obj, blob = recv_frame(s)
                ev = obj.get("event")
                if ev == "call_audio":
                    self.on_audio(blob)          # сразу в аудио-поток, мимо очереди интерфейса
                elif ev == "screen_frame":
                    self.on_screen(blob)         # кадры экрана тоже мимо очереди: храним только последний
                elif ev == "screen_ack":
                    self.on_ack(obj)
                else:
                    self.on_event(obj, blob)
        except Exception:
            pass
        if self.sock is s:
            self.sock = None
            self.on_close()

    def close(self):
        s, self.sock = self.sock, None
        if s:
            try:
                s.close()
            except OSError:
                pass


class MessengerClient(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = Config()
        if not self.cfg.get("ui_v3"):           # первый запуск после редизайна: старые обои и «стеклянная» тема не переносим
            self.cfg.data.pop("wallpapers", None)
            self.cfg.data.pop("theme", None)
            self.cfg.set("ui_v3", True)
            self.cfg.save()
        self.theme = Theme(self.cfg.get("theme"))
        self._fix_font()
        self.title("тгx")
        self.geometry("1100x720")
        self.minsize(860, 620)

        self.events = queue.Queue()
        self.net = Net(lambda o, b: self.events.put((o, b)),
                       lambda: self.events.put(({"event": "_closed"}, b"")),
                       self._on_call_audio, self._on_screen_frame)
        self.sharer = None
        self._screen_bytes = None
        self._screen_new = False
        self._screen_img = None
        self._screen_ready = None            # уже декодированный и уменьшенный кадр (готовит фоновый поток)
        self._screen_target = (960, 540)     # во сколько пикселей вписывать кадр (обновляет интерфейс)
        self._screen_evt = threading.Event()
        threading.Thread(target=self._screen_decoder, daemon=True).start()
        self.net.on_ack = self._on_screen_ack
        self.username = None
        self.display_name = None
        self.user_id = None
        self.group_win = None
        self.group_box = None
        self.group_chat_id = None
        self.screen = "login"
        self.chats = []                # список чатов с сервера
        self.messages = {}             # chat_id -> [msg]
        self.unread = {}
        self.online = set()
        self.current_chat_id = None
        self._last_day = None
        self._last_sender, self._last_ts = None, 0
        self._creds = None
        self._pending_action = None
        self._token = None                 # токен «запомненного» входа (в памяти и в config.json)
        self._login_remember = None        # True/False — для текущей попытки входа с паролем; None — не трогаем токен
        self._remember = tk.BooleanVar(value=bool(self.cfg.get("remember", True)))

        self.premium = set()           # ники с тгх Premium (в нижнем регистре)
        self.styles = {}               # ник -> {"color", "emoji"} оформления профиля
        self.gifts = {}                # ник (в нижнем регистре) -> список его подарков
        self._gift_img = {}            # (ключ, редкость, размер) -> CTkImage
        self._gift_boxes = {}          # ник -> контейнер, где нарисованы его подарки
        self._gift_queue = []          # подарки, поздравление с которыми ещё не закрыто
        self._gift_overlay = None
        self.avatars = {}              # ник -> круглая картинка (PIL, RGBA) или None, если фото нет
        self._av_req = set()           # аватарки, которые уже запросили у сервера
        self._av_img = {}              # (ник, размер) -> CTkImage
        self._av_job = None
        self._call_ph = None
        self._prof_av_slot = None
        self.voice_cache = {}
        self.pending_play = {}
        self.image_raw = {}            # id сообщения -> JPEG-байты фото (для просмотра и сохранения)
        self.image_thumbs = {}         # id сообщения -> CTkImage-превью
        self.image_pending = {}        # id сообщения -> подписи, куда подставить фото, когда оно придёт
        self.image_requested = set()
        self.typing = {}               # (id чата, ник) -> (имя, до какого момента показывать «печатает…»)
        self._typing_sent = 0.0
        self._play_token = 0
        self.recorder = voice.VoiceRecorder()
        self.recording = False
        self.ringer = voice.Ringer()
        self.call = None               # {"peer","name","state","started"}
        self.call_audio = None
        self._sugg = None
        self._sugg_ok = None
        self._wp_on = self._wp_broken = self._wp_bulk = False       # обои-картинка за сообщениями
        self._wp_tile = self._wp_key = self._wp_filler = self._wp_job = None
        self._wp_W = self._wp_y = 0
        self.call_ov = None
        self.settings_box = None
        self.settings_body = None
        self._settings_tab = "Профиль"
        self.section = "chats"             # раздел главного окна: chats / calls / news / settings / profile
        self.reply_to = None               # сообщение, на которое сейчас отвечаем
        self.reply_bar = None
        self._login_settings = False       # настройки, открытые с экрана входа
        self._settings_scroll = {}         # вкладка настроек -> позиция прокрутки (переживает смену темы)
        self._built_tab = None             # какая вкладка настроек сейчас нарисована
        self._chat_dirty = False           # переписку надо перерисовать, когда вернёмся в «Чаты»
        self.calls_data = None             # история звонков с сервера (None — ещё не пришла)
        self.calls_filter = "all"
        self.news = None                   # лента новостей (None — ещё не пришла)
        self.news_unread = False
        self._news_cards = {}              # id новости -> карточка в ленте
        self._news_draft = ("", "")        # недописанная новость владельца
        self.call_min = False              # звонок свёрнут, чтобы пользоваться вкладками
        self.call_banner = None
        self.mic_test = None
        self.surface = None
        self.call_box = None
        self.status_text = ""
        self.badge = None                    # "owner" (значок «В») или "admin" (значок «А») — роль присылает сервер
        self.admin_win = self.admin_box = self.admin_list = self.admin_stats = self.admin_filter = None
        self.admin_data = None
        self.admin_reg_btn = None
        self._pending_pass = None
        self._debounce = None
        self._debounce2 = None
        self._save_job = None
        self._login_vals = {"host": self.cfg.get("host", "127.0.0.1"), "user": self.cfg.get("user", ""), "pass": ""}

        self.view = None
        self._built = None
        self._anim_gen = 0
        self.apply_audio_settings()
        self.apply_window_settings()
        self.rebuild_ui()
        self.after(20, self._poll)
        self.after(500, self._auto_login)
        self.after(1000, self._watchdog)
        self.protocol("WM_DELETE_WINDOW", self.on_close_window)
        for seq in ("<Control-Shift-M>", "<Control-Shift-m>"):
            self.bind(seq, lambda e: self._call_hotkey("mute"))
        for seq in ("<Control-Shift-D>", "<Control-Shift-d>"):
            self.bind(seq, lambda e: self._call_hotkey("deafen"))

    def _watchdog(self):
        """Раз в секунду «взводит» таймер: если интерфейс зависнет на 8 секунд, трассировка уйдёт в crash.log."""
        if _CRASH:
            try:
                faulthandler.dump_traceback_later(8, repeat=True, file=_CRASH)
            except Exception:
                pass
        self.after(1000, self._watchdog)

    # ================= тема и шрифты =================
    def F(self, delta=0, bold=False):
        t = self.theme
        return (t["font"], max(8, t["font_size"] + delta), "bold" if bold else "normal")

    def _fix_font(self):
        """Inter / Roboto есть не у всех: берём первый установленный шрифт без засечек."""
        try:
            import tkinter.font as tkfont
            have = set(tkfont.families(self))
        except Exception:
            return
        cur = self.theme.data["font"]
        if cur in have:
            return
        for f in ("Inter", "Roboto", "Segoe UI", "Arial", "Helvetica", "DejaVu Sans"):
            if f in have:
                self.theme.data["font"] = f
                return

    def apply_theme(self):
        ctk.set_appearance_mode("Dark" if self.theme.dark else "Light")
        self.configure(fg_color=self.theme["bg"])

    def save_theme(self):
        self.cfg.set("theme", self.theme.data)
        self.cfg.save()

    def apply_audio_settings(self):
        voice.set_gains(self.cfg.s("mic_gain"), self.cfg.s("out_gain"))
        voice.apply_devices(self.cfg.s("in_device"), self.cfg.s("out_device"))

    def apply_window_settings(self):
        try:
            self.attributes("-topmost", self.cfg.s("topmost"))
        except tk.TclError:
            pass

    def _save_later(self):
        """Слайдеры меняют значение на каждый пиксель — файл пишем один раз, когда отпустили."""
        if self._save_job:
            self.after_cancel(self._save_job)
        self._save_job = self.after(500, self.cfg.save)

    # ---------- стекло и общие стили ----------
    def make_inner(self, parent, fill):
        return ctk.CTkFrame(parent, fg_color=fill, corner_radius=0)

    def fkw(self):
        """Стиль полей ввода: при стекле — тонкая светлая кромка."""
        t = self.theme
        return dict(fg_color=t["input"], border_width=1 if t.glass else 0, border_color=t.edge())

    def chip_bg(self):
        t = self.theme
        return t["input"] if t.glass else blend(t["bg"], t["sidebar"], 0.7)

    def make_window(self, title, w, h, pos=None):
        """Дочернее окно в стиле текущей темы. Возвращает (окно, контейнер, куда класть виджеты)."""
        t = self.theme
        win = ctk.CTkToplevel(self)
        win.title(title)
        win.geometry(f"{w}x{h}" + (f"+{pos[0]}+{pos[1]}" if pos else ""))
        win.after(120, win.lift)
        win.configure(fg_color=t["sidebar"])
        box = win
        return win, box

    def rebuild_ui(self):
        """Пересобирает весь интерфейс (после смены темы); данные и состояние сохраняются."""
        if self._built == "login":
            self._remember_login()
        if self.recording:
            self.recorder.cancel()
            self.recording = False
        draft = ""
        if self.view is not None:
            if self._built == "main":
                draft = self.msg_entry.get()
                self._remember_news_draft()
            self._remember_settings_scroll()
            self.stop_mic_test()
            self.view.destroy()
        self.settings_box = self.settings_body = self._prof_av_slot = None
        self.call_banner = None
        self.reply_bar = None
        self._news_cards = {}
        self.call_ov = None
        self.call_box = None
        self.surface = None
        self._gift_boxes = {}
        self._gift_overlay = None                 # уничтожен вместе с self.view; очередь сохраняется
        self.apply_theme()
        t = self.theme
        self.view = ctk.CTkFrame(self, fg_color=t["bg"], corner_radius=0)
        self.view.pack(expand=True, fill="both")
        if self.screen == "login":
            self.section = "chats"                  # после выхода всегда начинаем с «Чатов»
            self.calls_data = self.news = None
            self.news_unread, self.call_min = False, False
            self._news_draft = ("", "")
            self.reply_to = None
            if self._login_settings:
                self.build_login_settings()
            else:
                self.build_login()
        else:
            self._login_settings = False
            self.build_main()
            self.refresh_chat_list()
            if self.current_chat_id is not None:
                self._chat_dirty = True             # отрисуется в show_section, когда лента видима
                if draft:
                    self.msg_entry.insert(0, draft)
            self.show_section(self.section)
            self.show_reply_bar()
            if self.call:
                self.show_call_ui()
                if self.call_min:
                    self.minimize_call()
        self.after(300, self.show_next_gift)
        self._built = "login_settings" if self._login_settings else self.screen

    def _remember_login(self):
        try:
            self._login_vals = {"host": self.host_entry.get(), "user": self.user_entry.get(),
                                "pass": self.pass_entry.get()}
        except Exception:
            pass

    # ================= вход =================
    def build_login(self):
        t = self.theme
        glass = t.glass
        card = ctk.CTkFrame(self.view, fg_color=t["sidebar"], corner_radius=20, border_width=0)
        card.place(relx=0.5, rely=0.5, anchor="center")
        logo = tk.Canvas(card, width=92, height=92, bg=t["sidebar"], highlightthickness=0, bd=0)
        logo.create_oval(2, 2, 90, 90, fill=t["accent"], width=2 if glass else 0,
                         outline=t.edge(t["accent"]) if glass else "")
        logo.create_text(46, 47, text="✈", fill="#ffffff", font=(t["font"], 34))
        logo.pack(padx=0 if glass else 70, pady=(26, 10) if glass else (36, 14))
        ctk.CTkLabel(card, text="тгx", font=self.F(14, True), text_color=t["text"]).pack()
        ctk.CTkLabel(card, text="Быстрый мессенджер с голосом и звонками", font=self.F(-2),
                     text_color=t["subtext"], wraplength=290).pack(pady=(0, 18), padx=20)

        def entry(placeholder, value="", show=None):
            e = ctk.CTkEntry(card, placeholder_text=placeholder, width=290, height=44,
                             corner_radius=max(6, t["radius"] - 4), text_color=t["text"],
                             placeholder_text_color=t["subtext"], font=self.F(), show=show, **self.fkw())
            e.pack(pady=5)
            if value:
                e.insert(0, value)
            return e

        v = self._login_vals
        self.host_entry = entry("Адрес сервера", v["host"])
        self.user_entry = entry("Логин", v["user"])
        self.pass_entry = entry("Пароль", v["pass"], show="•")
        self.pass_entry.bind("<Return>", lambda e: self.connect("login"))
        self.user_entry.bind("<Return>", lambda e: self.pass_entry.focus())
        ctk.CTkCheckBox(card, text="Запомнить меня на этом компьютере", variable=self._remember, font=self.F(-1),
                        text_color=t["subtext"], checkbox_width=20, checkbox_height=20, border_width=2,
                        fg_color=t["accent"], hover_color=blend(t["accent"], "#000000", 0.2),
                        border_color=t["subtext"], command=self._save_remember).pack(anchor="w", padx=34, pady=(8, 0))

        ctk.CTkButton(card, text="Войти", width=290, height=44, corner_radius=max(6, t["radius"] - 4),
                      fg_color=t["accent"], hover_color=blend(t["accent"], "#000000", 0.2), text_color="#ffffff",
                      border_width=1 if glass else 0, border_color=t.edge(t["accent"]),
                      font=self.F(0, True), command=lambda: self.connect("login")).pack(pady=(14, 6))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack()
        for text, cmd in (("Регистрация", lambda: self.connect("register")),
                          ("⚙ Настройки", lambda: self.open_settings("Оформление"))):
            ctk.CTkButton(row, text=text, width=140, height=36, fg_color="transparent", text_color=t["accent"],
                          hover_color=t["hover"], font=self.F(-1), command=cmd).pack(side="left", padx=2)
        self.status_label = ctk.CTkLabel(card, text="", text_color=t["danger"], font=self.F(-1), wraplength=280)
        self.status_label.pack(pady=(6, 16 if glass else 26), padx=20)

    def set_status(self, text, ok=False):
        if self.screen == "login" and self._login_settings:       # пришёл ответ, пока открыты настройки
            self.close_settings()
        if self.screen == "login":
            self.status_label.configure(text=text, text_color=self.theme["success" if ok else "danger"])

    # ---------- «запомнить меня» ----------
    def _save_remember(self):
        self.cfg.set("remember", bool(self._remember.get()))
        self.cfg.save()

    def _login_msg(self):
        """Сообщение входа: по токену, если пароля в памяти нет, иначе по паролю."""
        user, password = self._creds
        if password is None:
            return {"cmd": "login", "user": user, "token": self._token}
        msg = {"cmd": "login", "user": user, "pass": password}
        if self._login_remember:
            msg["remember"] = True
        return msg

    def _drop_saved_token(self):
        self.cfg.data.pop("token", None)
        self.cfg.data.pop("token_user", None)
        self.cfg.save()

    def _auto_login(self):
        """При запуске: если раньше входили с галочкой «Запомнить меня» — входим сами, без пароля."""
        token, user = self.cfg.get("token"), self.cfg.get("token_user") or self.cfg.get("user")
        if self.screen != "login" or self._creds or not (token and user and self.cfg.get("remember", True)):
            return
        self._creds, self._token, self._login_remember = (user, None), token, None
        self._pending_action = "login"
        self.set_status(f"Входим как {user}…", ok=True)
        host, port = self._server_addr()

        def work():
            try:
                self.net.connect(host, port)
            except Exception as e:
                self._creds = None
                return self.events.put(({"event": "_conn_error", "text": f"Ошибка подключения: {e}"}, b""))
            self.net.send(self._login_msg())

        threading.Thread(target=work, daemon=True).start()

    def _server_addr(self):
        host, port = self._login_vals["host"].strip() or "127.0.0.1", DEFAULT_PORT
        if host.count(":") == 1:                      # допускаем запись «адрес:порт»
            host, p = host.split(":")
            port = int(p) if p.strip().isdigit() else DEFAULT_PORT
        host = host.strip()
        if host in ("0.0.0.0", "localhost"):           # 0.0.0.0 — не адрес для подключения
            host = "127.0.0.1"
        return host, port

    def connect(self, action):
        self._remember_login()
        host, port = self._server_addr()
        user, password = self._login_vals["user"].strip(), self._login_vals["pass"]
        if not user or not password:
            return self.set_status("Введите логин и пароль")
        self.set_status("Подключение…", ok=True)
        self._pending_action = action
        self._creds = (user, password)
        self._token = None
        self._login_remember = bool(self._remember.get())
        self._save_remember()

        def work():
            try:
                self.net.connect(host, port)
            except Exception as e:
                return self.events.put(({"event": "_conn_error", "text": f"Ошибка подключения: {e}"}, b""))
            msg = {"cmd": action, "user": user, "pass": password}
            if action == "login" and self._login_remember:
                msg["remember"] = True
            self.net.send(msg)

        threading.Thread(target=work, daemon=True).start()

    # ================= события сервера =================
    def _poll(self):
        try:
            for _ in range(60):
                obj, blob = self.events.get_nowait()
                try:
                    self.handle_event(obj, blob)
                except Exception as e:
                    print("Ошибка обработки события:", obj.get("event"), repr(e))
        except queue.Empty:
            pass
        self.after(25, self._poll)

    def handle_event(self, obj, blob):
        ev, st = obj.get("event"), obj.get("status")
        if st == "ok":
            if obj.get("action") == "register":
                self.net.send(self._login_msg())
            else:
                reconnected = self.screen == "main"
                self.username = obj.get("username", self._creds[0] if self._creds else "")
                self.display_name = obj.get("display_name", self.username)
                self.status_text = obj.get("profile_status", "")
                self.badge = obj.get("badge")
                self.user_id = obj.get("user_id")
                if obj.get("token"):                 # сервер выдал токен «запомненного» входа
                    self._token = obj["token"]
                    self.cfg.set("token", self._token)
                    self.cfg.set("token_user", self.username)
                elif self._login_remember is False and self.cfg.get("token"):
                    self.net.send({"cmd": "forget_session", "token": self.cfg.get("token")})
                    self._drop_saved_token()         # галочку сняли — старый сохранённый вход отзываем
                self._login_remember = None
                self.avatars.clear()
                self._av_req.clear()
                self._av_img.clear()
                self.cfg.set("host", self._login_vals["host"])
                self.cfg.set("user", self.username)
                self.cfg.save()
                if reconnected:                      # обрыв и автоматическое возвращение: интерфейс не пересобираем
                    self.toast("Соединение восстановлено")
                    self.update_card_state()
                    if self.current_chat_id is not None:
                        self.net.send({"cmd": "history", "chat_id": self.current_chat_id})
                    self.request_section_data()
                else:
                    self.screen = "main"
                    self.rebuild_ui()
                self.net.send({"cmd": "get_gifts"})
        elif st == "error":
            if self._creds and self._creds[1] is None:      # вход по токену не прошёл — токен недействителен
                self._drop_saved_token()
                self._creds, self._token = None, None
            self.net.close()
            if self.screen == "main":                # при переподключении пароль не подошёл
                self.screen = "login"
                self.current_chat_id = None
                self.rebuild_ui()
            self.set_status(obj.get("text", "Ошибка"))
        elif ev == "_conn_error":
            self.set_status(obj["text"])
        elif ev == "_reconnect_fail":
            self.after(3000, lambda n=obj["n"]: self._reconnect_attempt(n + 1))
        elif ev == "profile_updated":
            self.display_name = obj["display_name"]
            self.status_text = obj["status"]
            self.toast("Профиль сохранён")
            self.refresh_settings()
            if self.screen == "main":
                self.fill_me_avatar()
                if self.section == "profile":
                    self.build_profile_card()
        elif ev == "avatar_data":
            user = obj.get("user")
            self._av_req.discard(user)
            self.avatars[user] = self._decode_avatar(blob)
            self._av_img = {k: v for k, v in self._av_img.items() if k[0] != user}
            self.avatars_changed()
        elif ev == "premium":
            premium = {u.lower() for u in obj.get("users", [])}
            styles = {u.lower(): s for u, s in obj.get("styles", {}).items()}
            changed = (premium, styles) != (self.premium, self.styles)
            self.premium, self.styles = premium, styles
            if changed and self.screen == "main":     # без изменений интерфейс не перерисовываем
                self.refresh_chat_list()
                self.update_header()
                if self.current_chat_id in self.messages:
                    if self.section == "chats":
                        self.render_chat()
                    else:
                        self._chat_dirty = True
                if self.section == "profile":
                    self.build_profile_card()
        elif ev == "gifts":
            self.on_gifts(obj)
        elif ev == "users_found":
            self.show_found(obj)
        elif ev == "tg_link":                         # одноразовая ссылка на бота — открываем в Telegram
            self.toast("Открываю Telegram… нажмите Start и подтвердите в боте", 6000)
            try:
                webbrowser.open(obj["url"])
            except Exception:
                pass
        elif ev in ("tg_status", "role_changed"):     # значок выдан, снят или поменялся
            self.badge = obj.get("badge")
            self.toast(obj.get("text", ""), 5000)
            self.refresh_settings()
            try:
                self.paint_tabs()                         # колонка слева: показать/скрыть кнопку панели
            except Exception:
                pass
            if self.section == "profile":
                self.build_profile_card()
            if self.section == "news":                    # поле публикации есть только у владельца
                self._remember_news_draft()
                self.build_news_view()
            if not self.is_staff and self.admin_win is not None and self.admin_win.winfo_exists():
                self.admin_win.destroy()                  # прав больше нет — панель закрываем
        elif ev == "admin_users":
            self.on_admin_users(obj)
        elif ev == "admin_log":
            self.show_admin_log(obj)
        elif ev == "admin_pass":
            self.show_new_password(obj)
        elif ev == "announcement":
            self.on_news_published(obj)
            self.show_announcement(obj)
        elif ev == "news_list":
            self.on_news_list(obj)
        elif ev == "call_history":
            self.on_call_history(obj)
        elif ev == "kicked":
            self.toast(obj.get("text", "Аккаунт заблокирован"), 6000)
        elif ev == "avatar_changed":                 # у кого-то новое фото — просим заново
            self.net.send({"cmd": "get_avatar", "user": obj.get("user")})
        elif ev == "avatar_updated":
            self.toast("Фото профиля обновлено")
            self.net.send({"cmd": "get_avatar", "user": self.username})
        elif ev == "password_changed":
            if self._creds and self._pending_pass:
                self._creds = (self._creds[0], self._pending_pass)
            self._pending_pass = None
            if obj.get("token"):                    # старые «запомненные» входы сброшены, у этого — новый токен
                self._token = obj["token"]
                self.cfg.set("token", self._token)
                self.cfg.save()
            elif self.cfg.get("token"):
                self._drop_saved_token()
                self._token = None
            self.toast("Пароль изменён")
        elif ev == "_closed":
            self.on_disconnect()
        elif ev == "chat_list":
            self.chats = obj["chats"]
            self.online = {c["peer"] for c in self.chats if c.get("online") and c.get("peer")}
            self.refresh_chat_list()
            self.update_header()
        elif ev == "presence":
            (self.online.add if obj["online"] else self.online.discard)(obj["user"])
            for c in self.chats:
                if c.get("peer") == obj["user"]:
                    c["online"] = obj["online"]
            self.refresh_chat_list()
            self.update_header()
        elif ev == "chat_opened":
            self.open_chat(obj["chat_id"])
        elif ev == "chat_deleted":
            self.remove_chat(obj["chat_id"])
        elif ev == "members":
            if self.group_win is not None and self.group_chat_id == obj["chat_id"]:
                self.build_group_info(obj["members"])
        elif ev == "members_changed":
            if self.group_win is not None and self.group_chat_id == obj["chat_id"]:
                self.net.send({"cmd": "members", "chat_id": obj["chat_id"]})
        elif ev == "history":
            old = self.messages.get(obj["chat_id"])
            self.messages[obj["chat_id"]] = obj["messages"]
            if obj["chat_id"] == self.current_chat_id and old != obj["messages"]:
                self.render_chat()
        elif ev == "new_msg":
            self.receive_message(obj["msg"])
        elif ev == "voice_data":
            self.voice_cache[obj["msg_id"]] = blob
            job = self.pending_play.pop(obj["msg_id"], None)
            if job:
                job()
        elif ev == "image_data":
            self.on_image_data(obj["msg_id"], blob)
        elif ev == "typing":
            if obj["user"].lower() != (self.username or "").lower():
                self.typing[(obj["chat_id"], obj["user"])] = (obj.get("name") or obj["user"], time.time() + 3.5)
                self.refresh_status()
                self.after(3700, self.refresh_status)
        elif ev == "msg_deleted":
            self.on_msg_deleted(obj["chat_id"], obj["msg_id"])
        elif ev == "notice":
            self.toast(obj.get("text", ""))
        elif ev == "incoming_call":
            self.on_incoming_call(obj)
        elif ev == "call_ringing":
            pass
        elif ev == "call_accepted":
            self.begin_call_audio()
        elif ev == "call_declined":
            self.toast("Вызов отклонён")
            self.finish_call(notify=False)
        elif ev == "screen_start":
            if self.call:
                self.call["remote_screen"] = True
                self._screen_bytes, self._screen_new, self._screen_ready = None, False, None
                self.update_call_ui()
        elif ev == "screen_stop":
            if self.call:
                self.call["remote_screen"] = False
                self.update_call_ui()
        elif ev == "peer_state":
            if self.call:
                self.call["peer_muted"] = bool(obj.get("muted"))
                self.call["peer_deaf"] = bool(obj.get("deafened"))
        elif ev == "call_ended":
            self.toast("Звонок завершён")
            self.finish_call(notify=False)
        elif ev == "call_failed":
            self.toast(obj.get("text", "Не удалось позвонить"))
            self.finish_call(notify=False)

    def on_disconnect(self):
        if self.screen != "main":
            return
        self.finish_call(notify=False)
        self.update_card_state()
        if self.cfg.s("reconnect") and self._creds:
            self.toast("Соединение потеряно — переподключаемся…", 4000)
            self.after(1500, lambda: self._reconnect_attempt(1))
            return
        self.screen = "login"
        self.current_chat_id = None
        self.rebuild_ui()
        self.set_status("Соединение потеряно")

    def _reconnect_attempt(self, n):
        if self.screen != "main" or self.net.sock is not None or not self._creds:
            return
        if n > 10:
            self.screen = "login"
            self.current_chat_id = None
            self.rebuild_ui()
            return self.set_status("Соединение потеряно")
        host, port = self._server_addr()

        def work():
            try:
                self.net.connect(host, port)
                self.net.send(self._login_msg())
            except Exception:
                self.events.put(({"event": "_reconnect_fail", "n": n}, b""))

        threading.Thread(target=work, daemon=True).start()

    def logout(self):
        self.finish_call(notify=True)
        token = self._token or self.cfg.get("token")
        if token:                                    # выход = забыть вход: токен отзываем на сервере и стираем у себя
            self.net.send({"cmd": "forget_session", "token": token})
        self._drop_saved_token()
        self._token = None
        self.net.close()
        self._creds = None
        self.screen = "login"
        self.chats, self.messages, self.unread = [], {}, {}
        self.gifts.clear()
        self.premium.clear()
        self.styles.clear()
        self._gift_queue.clear()
        self.badge = None
        self.avatars.clear()
        self._av_req.clear()
        self._av_img.clear()
        self.current_chat_id = None
        self._login_vals["pass"] = ""
        self.rebuild_ui()

    # ================= главный экран =================
    def build_main(self):
        t = self.theme
        self.info_panel, self.info_for = None, None
        self.rail = None
        if self.cfg.get("layout", "side") == "side":       # узкая колонка кнопок слева от списка чатов
            self.rail = ctk.CTkFrame(self.view, width=90, fg_color=t["panel"], corner_radius=0)
            self.rail.pack(side="left", fill="y")
            self.rail.pack_propagate(False)
            ctk.CTkFrame(self.view, width=1, fg_color=t["divider"], corner_radius=0).pack(side="left", fill="y")
        self.sidebar = ctk.CTkFrame(self.view, width=320, fg_color=t["sidebar"], corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        ctk.CTkFrame(self.view, width=1, fg_color=t["divider"], corner_radius=0).pack(side="left", fill="y")
        right = ctk.CTkFrame(self.view, fg_color=t["bg"], corner_radius=0)
        right.pack(side="left", expand=True, fill="both")

        # --- верх сайдбара: аватар, ник + статус, кнопка «Новый чат» (плюс)
        top = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(14, 4))
        self.side_top = top
        self.me_slot = ctk.CTkFrame(top, fg_color="transparent")
        self.me_slot.pack(side="left")
        who = ctk.CTkFrame(top, fg_color="transparent")
        who.pack(side="left", padx=(10, 0))
        self.me_name = ctk.CTkLabel(who, text="", font=self.F(2, True), text_color=t["text"], anchor="w")
        self.me_name.pack(anchor="w")
        self.me_state = ctk.CTkLabel(who, text="в сети", font=self.F(-3), text_color=t["success"], anchor="w")
        self.me_state.pack(anchor="w")
        self.menu_btn = CircleButton(top, bg=t["sidebar"], icon="plus", width=38, height=38, corner_radius=19,
                                      fg_color=t["input"], hover_color=t["selected"], text_color=t["text"],
                                      command=self.open_menu)
        self.menu_btn.pack(side="right")
        for w in (who, self.me_name, self.me_state):
            w.bind("<Button-1>", lambda e: self.show_section("profile"))
            try:
                w.configure(cursor="hand2")
            except Exception:
                pass

        # --- поиск (в «Настройках» на его месте заголовок)
        self.search_row = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.search_row.pack(fill="x", padx=14, pady=(8, 10))
        self.search = ctk.CTkEntry(self.search_row, placeholder_text="Поиск", height=36, corner_radius=18,
                                   text_color=t["text"], placeholder_text_color=t["subtext"], font=self.F(),
                                   **self.fkw())
        self.search.pack(fill="x", expand=True)
        self.search.bind("<KeyRelease>", lambda e: self.debounce("search", 150, self.on_search))
        self.side_title = ctk.CTkLabel(self.search_row, text="Настройки", font=self.F(4, True), text_color=t["text"],
                                       anchor="w")
        self.fill_me_avatar()

        self.build_tab_bar(self.sidebar)

        # у каждого раздела своё содержимое левой панели; показывается только одно (см. show_section)
        scroll = dict(fg_color="transparent", corner_radius=0, scrollbar_button_color=t["divider"],
                      scrollbar_button_hover_color=t["subtext"])
        self.chat_list = ctk.CTkScrollableFrame(self.sidebar, **scroll)
        self.calls_side = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.news_side = ctk.CTkScrollableFrame(self.sidebar, **scroll)
        self.settings_nav = ctk.CTkFrame(self.sidebar, fg_color="transparent")

        # правая панель: по странице на раздел
        self.calls_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        self.news_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        self.settings_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        self.profile_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        self.card_avatar_slot = self.card_state = None
        self.calls_list = self.news_feed = None

        self.empty_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        ctk.CTkLabel(self.empty_view, text="Выберите чат, чтобы начать общение", font=self.F(0), text_color=t["subtext"],
                     fg_color=self.chip_bg(), corner_radius=16, height=34).place(
            relx=0.5, rely=0.5, anchor="center")

        self.chat_view = ctk.CTkFrame(right, fg_color=t["bg"], corner_radius=0)
        self.header = ctk.CTkFrame(self.chat_view, height=64, fg_color=t["panel"], corner_radius=0)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.hdr_avatar_slot = ctk.CTkFrame(self.header, fg_color="transparent")
        self.hdr_avatar_slot.pack(side="left", padx=(14, 10))
        info = ctk.CTkFrame(self.header, fg_color="transparent")
        info.pack(side="left", fill="y", pady=10)
        self.hdr_trow = ctk.CTkFrame(info, fg_color="transparent")
        self.hdr_trow.pack(anchor="w")
        self.hdr_title = ctk.CTkLabel(self.hdr_trow, text="", font=self.F(2, True), text_color=t["text"], anchor="w")
        self.hdr_title.pack(side="left")
        self.hdr_badge = self.owner_badge(self.hdr_trow)         # показывается только у подтверждённого владельца
        self.hdr_status = ctk.CTkLabel(info, text="", font=self.F(-2), text_color=t["subtext"], anchor="w")
        self.hdr_status.pack(anchor="w")
        for w in (info, self.hdr_trow, self.hdr_title, self.hdr_badge, self.hdr_status):      # клик по имени в шапке — карточка контакта
            w.bind("<Button-1>", self.open_contact)
            try:
                w.configure(cursor="hand2")
            except Exception:
                pass
        self.call_btn = CircleButton(self.header, bg=t["panel"], icon="phone", width=40, height=40, corner_radius=20,
                                      fg_color="transparent", hover_color=t["hover"], text_color=t["accent"],
                                      command=self.start_call)
        self.call_btn.pack(side="right", padx=(0, 14))
        self.video_btn = CircleButton(self.header, bg=t["panel"], icon="video", width=40, height=40, corner_radius=20,
                                       fg_color="transparent", hover_color=t["hover"], text_color=t["accent"],
                                       command=lambda: self.toast("Видеозвонки появятся позже"))
        self.group_btn = CircleButton(self.header, bg=t["panel"], text="👥", width=44, height=44, corner_radius=22,
                                       fg_color="transparent", hover_color=t["hover"], text_color=t["accent"],
                                       font=self.F(6), command=self.open_group_info)
        ctk.CTkFrame(self.chat_view, height=1, fg_color=t["divider"], corner_radius=0).pack(fill="x")

        # панель ввода — пакуем снизу, чтобы лента сообщений заняла остаток
        self.input_bar = ctk.CTkFrame(self.chat_view, fg_color=t["panel"], corner_radius=0)
        self.input_bar.pack(side="bottom", fill="x")
        inner = ctk.CTkFrame(self.input_bar, fg_color="transparent")
        inner.pack(fill="x", padx=14, pady=12)
        self.input_inner = inner
        circle = dict(width=42, height=42, corner_radius=21, font=self.F(4))
        glass = t.glass
        self.send_btn = CircleButton(inner, bg=t["panel"], icon="send", fg_color=t["accent"], hover_color=blend(t["accent"], "#000", 0.2),
                                      text_color="#ffffff", command=self.send_text,
                                      outline=t.edge(t["accent"]) if glass else None,
                                      shine=blend(t["accent"], "#ffffff", 0.6) if glass else None, **circle)
        self.send_btn.pack(side="right", padx=(8, 0))
        self.mic_btn = CircleButton(inner, bg=t["panel"], icon="mic", fg_color="transparent", hover_color=t["hover"],
                                     text_color=t["subtext"], command=self.toggle_record, **circle)
        self.mic_btn.pack(side="right")
        self.attach_btn = CircleButton(inner, bg=t["panel"], icon="clip", fg_color="transparent", hover_color=t["hover"],
                                        text_color=t["subtext"], command=self.pick_photos, **circle)
        self.attach_btn.pack(side="right")
        self.rec_cancel = CircleButton(inner, bg=t["panel"], text="✕", fg_color="transparent", hover_color=t["hover"],
                                        text_color=t["danger"], command=self.cancel_record, **circle)
        self.rec_label = ctk.CTkLabel(inner, text="", font=self.F(), text_color=t["danger"], anchor="w")
        self.msg_entry = ctk.CTkEntry(inner, placeholder_text="Напишите сообщение…", height=42,
                                      corner_radius=21,
                                      text_color=t["text"], placeholder_text_color=t["subtext"], font=self.F(),
                                      **self.fkw())
        self.msg_entry.pack(side="left", expand=True, fill="x")
        self.msg_entry.bind("<Return>", lambda e: self.send_text())
        self.msg_entry.bind("<Escape>", lambda e: self.cancel_reply())
        self.msg_entry.bind("<KeyRelease>", self.notify_typing)
        # Ctrl+V ловим на уровне окна и по коду клавиши (86): так работает в любой раскладке и когда фокус не в поле ввода
        self.bind("<Control-KeyPress>", self._on_ctrl_key)

        self.messages_box = ctk.CTkScrollableFrame(self.chat_view, fg_color=t["bg"], corner_radius=0,
                                                   scrollbar_button_color=t["divider"],
                                                   scrollbar_button_hover_color=t["subtext"])
        self.messages_box.pack(expand=True, fill="both")
        self.messages_box._parent_canvas.bind("<Configure>", self._on_msgs_resize, add="+")

    def show_chat_view(self):
        if self.section != "chats":
            return
        self.empty_view.pack_forget()
        self.chat_view.pack(expand=True, fill="both")
        self.update_header()

    # ================= разделы (вкладки) =================
    SECTIONS = (("chats", "💬", "Чаты"), ("calls", "📞", "Звонки"), ("news", "📰", "Новости"),
                ("settings", "⚙", "Настройки"))

    SECTION_ICONS = {"chats": "chat", "calls": "phone", "news": "news", "settings": "gear"}   # не TAB_ICONS: это имя занято ниже (вкладки настроек)

    def _tab_image(self, name, color):
        cache = self.__dict__.setdefault("_tabimg", {})
        key = (name, color)
        if key not in cache:
            pil = icon_image(name, 56, color)
            cache[key] = ctk.CTkImage(light_image=pil, dark_image=pil, size=(24, 24))
        return cache[key]

    def build_tab_bar(self, parent):
        """Переключатель разделов. layout=bottom (демо): иконки с подписями внизу сайдбара, как в мобильном
        Telegram; иначе — «таблетки» под поиском."""
        t = self.theme
        self.bottom_tabs = self.cfg.get("layout", "side") in ("bottom", "side")
        if getattr(self, "rail", None) is not None:
            try:
                return self.build_side_rail()
            except Exception:                  # колонка не должна ронять весь интерфейс
                import traceback
                traceback.print_exc()
                print("Колонка кнопок не построилась — смотри ошибку выше")
                return
        bar = ctk.CTkFrame(parent, fg_color="transparent")
        if self.bottom_tabs:
            bar.configure(fg_color=t["sidebar"])
            bar.pack(side="bottom", fill="x", padx=6, pady=(0, 6))        # первым: занимает самый низ
            ctk.CTkFrame(parent, height=1, fg_color=t["divider"], corner_radius=0).pack(side="bottom", fill="x")
        else:
            bar.pack(fill="x", padx=14, pady=(0, 8))
        self.tab_bar = bar
        self.tab_buttons = {}
        for i, (key, icon, label) in enumerate(self.SECTIONS):
            bar.grid_columnconfigure(i, weight=1, uniform="tabs")
            if self.bottom_tabs:
                b = ctk.CTkButton(bar, text=label, image=self._tab_image(self.SECTION_ICONS[key], t["subtext"]),
                                  compound="top", width=10, height=58, fg_color="transparent",
                                  hover_color=t["hover"], corner_radius=12, font=(t["font"], 11),
                                  text_color=t["subtext"], command=lambda k=key: self.show_section(k))
                b.grid(row=0, column=i, sticky="ew", padx=2, pady=(6, 0))
            else:
                b = ctk.CTkButton(bar, text=label, width=10, height=32, fg_color="transparent",
                                  hover_color=t["hover"], corner_radius=16, font=(t["font"], 12),
                                  text_color=t["subtext"], command=lambda k=key: self.show_section(k))
                b.grid(row=0, column=i, sticky="ew", padx=2)
            self.tab_buttons[key] = b

    def build_side_rail(self):
        """Колонка слева (как меню «+»): разделы, поиск, новый чат/группа, а внизу оформление, настройки,
        панель владельца (только для админов) и выход. Все кнопки работают сразу, без выпадающего меню."""
        t = self.theme
        self.tab_bar = self.rail
        self.tab_buttons = {}
        self.tab_buttons["chats"] = self._rail_button("chat", "Чаты", lambda: self.show_section("chats"))
        self._rail_button("search", "Поиск", self.focus_search)
        self.tab_buttons["calls"] = self._rail_button("phone", "Звонки", lambda: self.show_section("calls"))
        self.tab_buttons["news"] = self._rail_button("news", "Новости", lambda: self.show_section("news"))
        ctk.CTkFrame(self.rail, height=1, fg_color=t["divider"], corner_radius=0).pack(side="top", fill="x", padx=12, pady=(10, 2))
        self._rail_button(None, "Новый чат", lambda: self.open_new_chat(False), emoji="✎")
        self._rail_button(None, "Группа", lambda: self.open_new_chat(True), emoji="👥")
        # снизу вверх: Выйти, (Панель), Настройки, Оформление
        self._rail_button(None, "Выйти", self.logout, side="bottom", emoji="⎋")
        self.rail_logout = self.rail.winfo_children()[-1]
        self.rail_admin = None
        self._rail_button(None, "Настройки", lambda: self.open_settings("Профиль"), side="bottom", emoji="⚙")
        self._rail_button(None, "Оформление", lambda: self.open_settings("Оформление"), side="bottom", emoji="🎨")
        self.rail_admin_pending = True

    def _rail_safe(self, fn):
        """Ошибка в обработчике не пропадает молча: показываем её плашкой и печатаем в консоль."""
        def run():
            try:
                fn()
            except Exception as e:
                import traceback
                traceback.print_exc()
                try:
                    self.toast(f"Ошибка: {type(e).__name__}: {e}", 8000)
                except Exception:
                    pass
        return run

    def rail_sync_admin(self):
        """Кнопка панели владельца/админа появляется, только когда сервер подтвердил роль."""
        if getattr(self, "rail", None) is None or not getattr(self, "rail_admin_pending", False):
            return
        if self.is_staff and self.rail_admin is None:
            owner = self.badge == "owner"
            self.rail_admin = self._rail_button(None, "Владелец" if owner else "Админ", self.open_admin_panel,
                                                side="bottom", emoji="👑" if owner else "🛡", after=self.rail_logout)

    def _rail_button(self, icon, label, command, side="top", emoji=None, after=None):
        t = self.theme
        kw = dict(width=80, height=54, fg_color="transparent", hover_color=t["hover"], corner_radius=12,
                  text_color=t["subtext"], command=self._rail_safe(command))
        try:
            if emoji:
                b = ctk.CTkButton(self.rail, text=f"{emoji}\n{label}", font=(t["font"], 10), **kw)
            else:
                b = ctk.CTkButton(self.rail, text=label, font=(t["font"], 10),
                                  image=self._tab_image(icon, t["subtext"]), compound="top", **kw)
        except Exception:                      # без иконки, но кнопка всё равно будет
            import traceback
            traceback.print_exc()
            b = ctk.CTkButton(self.rail, text=label, font=(t["font"], 10), **kw)
        opts = dict(side=side, padx=4, pady=(4, 0) if side == "top" else (0, 4))
        if after is not None:
            opts["after"] = after
        b.pack(**opts)
        return b

    def focus_search(self):
        """Кнопка «Поиск» в колонке: открывает список чатов и ставит курсор в строку поиска."""
        if self.section in ("settings",):
            self.show_section("chats")
        self.after(30, lambda: self.search.focus_set())

    def paint_tabs(self):
        if self.screen != "main":
            return
        t = self.theme
        self.rail_sync_admin()
        for key, icon, label in self.SECTIONS:
            if key not in self.tab_buttons:
                continue
            sel = key == self.section
            fresh = (key == "news" and self.news_unread) or (
                key == "chats" and self.section != "chats" and any(self.unread.values()))
            if self.bottom_tabs:                # выбранная вкладка — акцентным цветом, без заливки
                color = t["accent"] if (sel or fresh) else t["subtext"]
                self.tab_buttons[key].configure(
                    text=label + (" •" if fresh else ""), image=self._tab_image(self.SECTION_ICONS[key], color),
                    text_color=color, font=(t["font"], 11, "bold" if sel else "normal"))
                continue
            self.tab_buttons[key].configure(
                text=label + (" •" if fresh else ""), fg_color=t["accent"] if sel else "transparent",
                hover_color=t["accent"] if sel else t["hover"],
                text_color="#ffffff" if sel else (t["accent"] if fresh else t["subtext"]),
                font=(t["font"], 12, "bold" if sel else "normal"))

    def show_section(self, key):
        """Переключает левую и правую панели между разделами — без новых окон."""
        if self.screen != "main":
            return
        old, self.section = self.section, key
        self.close_info_panel()
        if old == "settings" and key != "settings":
            self._remember_settings_scroll()
            self.stop_mic_test()
        if key != "chats":
            self.cancel_record()                     # запись голосового не должна идти «за кадром»
        if old == "news" and key != "news":
            self._remember_news_draft()
        if key == "news":
            self.news_unread = False
        self.paint_tabs()

        for w in (self.chat_list, self.calls_side, self.news_side, self.settings_nav,
                  self.empty_view, self.chat_view, self.calls_view, self.news_view, self.settings_view,
                  self.profile_view):
            w.pack_forget()

        # верхняя строка сайдбара: поиск или заголовок «Настройки»
        self.focus_set()        # снимаем фокус с поиска: иначе подсказка в поле смешается с набираемым текстом
        self.search.pack_forget()
        self.side_title.pack_forget()
        if key == "settings":
            self.side_title.pack(side="left", padx=(4, 0), pady=4)
        else:
            if old != key:
                self.search.delete(0, "end")
            self.search.configure(placeholder_text={"chats": "Поиск", "calls": "Поиск по звонкам",
                                                    "news": "Поиск по новостям", "profile": "Поиск"}[key])
            self.search.pack(fill="x", expand=True)

        side = {"chats": self.chat_list, "calls": self.calls_side, "news": self.news_side,
                "settings": self.settings_nav, "profile": self.chat_list}[key]
        side.pack(expand=True, fill="both", padx=(4, 0), pady=(0, 8))

        if key == "chats":
            if self.current_chat_id is None:
                self.empty_view.pack(expand=True, fill="both")
            else:
                self.unread[self.current_chat_id] = 0
                self.paint_tabs()
                self.show_chat_view()
                if self._chat_dirty:
                    self.update_idletasks()          # обоям-картинке нужен настоящий размер ленты
                    self.render_chat()
                else:
                    self.scroll_bottom()
            self.refresh_chat_list()
        elif key == "calls":
            self.calls_view.pack(expand=True, fill="both")
            self.build_calls_view()
        elif key == "news":
            self.news_view.pack(expand=True, fill="both")
            self.build_news_view()
        elif key == "profile":
            self.profile_view.pack(expand=True, fill="both")
            self.build_profile_card()
            self.refresh_chat_list()
        else:
            self.settings_view.pack(expand=True, fill="both")
            if old != "settings" or self.settings_box is None:
                self.settings_box = self.settings_view
                self.build_settings()
        self.request_section_data()

    def request_section_data(self):
        """Свежие данные открытого раздела."""
        if self.screen == "main" and self.section in ("calls", "news"):
            self.net.send({"cmd": "call_history" if self.section == "calls" else "get_news"})

    def debounce(self, name, ms, fn):
        """Откладывает fn: пока вызовы идут чаще, чем раз в ms, выполнится только последний."""
        jobs = self.__dict__.setdefault("_jobs", {})
        if name in jobs:
            self.after_cancel(jobs[name])
        jobs[name] = self.after(ms, lambda: (jobs.pop(name, None), fn()))

    def on_search(self):
        if self.section in ("chats", "profile"):
            self.refresh_chat_list()
        elif self.section == "calls":
            self.fill_calls()
        elif self.section == "news":
            self.fill_news()

    def chat_visible(self, cid):
        return self.section == "chats" and cid == self.current_chat_id

    def _side_button(self, parent, text, selected, command):
        """Пункт списка в левой панели (фильтры звонков, разделы настроек)."""
        t = self.theme
        b = ctk.CTkButton(parent, text=text, anchor="w", height=40, corner_radius=max(8, t["radius"] - 6),
                          font=self.F(0, selected), text_color=t["text"],
                          fg_color=t["selected"] if selected else "transparent", hover_color=t["hover"],
                          border_width=1 if (selected and t.glass) else 0, border_color=t.edge(), command=command)
        b.pack(fill="x", pady=2, padx=6)
        return b

    def _page_head(self, parent, title, hint):
        t = self.theme
        head = ctk.CTkFrame(parent, height=66, fg_color=t["panel"], corner_radius=0)
        head.pack(fill="x")
        head.pack_propagate(False)
        col = ctk.CTkFrame(head, fg_color="transparent")
        col.pack(side="left", fill="y", padx=18, pady=10)
        ctk.CTkLabel(col, text=title, font=self.F(2, True), text_color=t["text"], anchor="w").pack(anchor="w")
        ctk.CTkLabel(col, text=hint, font=self.F(-2), text_color=t["subtext"], anchor="w").pack(anchor="w")
        ctk.CTkFrame(parent, height=1, fg_color=t["divider"], corner_radius=0).pack(fill="x")
        return head

    def _page_list(self, parent):
        t = self.theme
        box = ctk.CTkScrollableFrame(parent, fg_color=t["bg"], corner_radius=0, scrollbar_button_color=t["divider"],
                                     scrollbar_button_hover_color=t["subtext"])
        box.pack(expand=True, fill="both", padx=4, pady=(4, 8))
        return box

    def _empty_note(self, parent, text):
        t = self.theme
        ctk.CTkLabel(parent, text=text, font=self.F(-1), text_color=t["subtext"], justify="center",
                     wraplength=280).pack(pady=50)

    # ================= карточка своего профиля =================
    def fill_me_avatar(self):
        """Своя аватарка и ник вверху сайдбара — по клику открывается карточка профиля."""
        for w in self.me_slot.winfo_children():
            w.destroy()
        name = self.display_name or self.username or ""
        av = self.avatar(self.me_slot, name, 44, online=True, user=self.username)
        av.pack()
        bind_tree(av, "<Button-1>", lambda e: self.show_section("profile"))
        bind_tree(av, "<Enter>", lambda e: av.configure(cursor="hand2"))
        try:
            self.me_name.configure(text=name[:22])
        except Exception:
            pass

    def build_profile_card(self):
        t = self.theme
        for w in self.profile_view.winfo_children():
            w.destroy()
        body = ctk.CTkScrollableFrame(self.profile_view, fg_color=t["bg"], corner_radius=0,
                                      scrollbar_button_color=t["divider"], scrollbar_button_hover_color=t["subtext"])
        body.pack(expand=True, fill="both", padx=4, pady=8)
        CircleButton(self.profile_view, bg=t["bg"], text="✕", width=36, height=36, fg_color="transparent",
                     hover_color=t["hover"], text_color=t["subtext"], font=self.F(2),
                     command=lambda: self.show_section("chats")).place(x=12, y=12)
        card = ctk.CTkFrame(body, fg_color=t["bubble_in"], corner_radius=t["radius"] + 8,
                            border_width=1 if t.glass else 0, border_color=t.edge(t["bubble_in"]))
        card.pack(pady=(36, 16), padx=24)

        self.card_avatar_slot = ctk.CTkFrame(card, fg_color="transparent")
        self.card_avatar_slot.pack(padx=60, pady=(26, 10))
        self.fill_card_avatar()
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack()
        ctk.CTkLabel(row, text=(self.display_name or self.username) + self.star(self.username), font=self.F(7, True),
                     text_color=t["text"]).pack(side="left")
        if self.badge:
            self.owner_badge(row, self.badge).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(card, text="@" + self.username, font=self.F(-1), text_color=t["subtext"]).pack()
        self.card_state = ctk.CTkLabel(card, text="", font=self.F(-1))
        self.card_state.pack(pady=(4, 12))
        self.update_card_state()
        if self.has_premium(self.username):
            self.premium_plate(card, self.username)
            color = self.profile_color(self.username)
            card.configure(fg_color=blend(t["bubble_in"], color, 0.22), border_width=3, border_color=color)
            ctk.CTkButton(card, text="🎨 Оформить профиль", width=300, height=36, fg_color=color,
                          hover_color=blend(color, "#000000", 0.2), text_color="#ffffff", font=self.F(-1, True),
                          command=self.open_profile_style).pack(padx=30, pady=(0, 10))

        ctk.CTkLabel(card, text="Статус", font=self.F(-2), text_color=t["subtext"], anchor="w").pack(fill="x", padx=30)
        entry = ctk.CTkEntry(card, placeholder_text="Например: на связи", width=300, height=42,
                             text_color=t["text"], placeholder_text_color=t["subtext"], font=self.F(), **self.fkw())
        entry.pack(padx=30, pady=(2, 8))
        if self.status_text:
            entry.insert(0, self.status_text)

        def save():
            status = entry.get().strip()[:140 if self.has_premium(self.username) else 70]   # как на сервере
            if not self.net.send({"cmd": "update_profile", "display_name": self.display_name or self.username,
                                  "status": status}):
                self.toast("Нет соединения с сервером")

        entry.bind("<Return>", lambda e: save())
        ctk.CTkButton(card, text="Сохранить", width=300, height=42, fg_color=t["accent"], text_color="#ffffff",
                      hover_color=blend(t["accent"], "#000000", 0.2), font=self.F(0, True), command=save,
                      border_width=1 if t.glass else 0, border_color=t.edge(t["accent"])).pack(padx=30)
        links = ctk.CTkFrame(card, fg_color="transparent")
        links.pack(pady=(8, 20))
        for text, cmd in (("📷 Сменить фото", self.pick_avatar),
                          ("⚙ Имя и пароль", lambda: self.open_settings("Профиль"))):
            ctk.CTkButton(links, text=text, width=146, height=34, fg_color="transparent", text_color=t["accent"],
                          hover_color=t["hover"], font=self.F(-1), command=cmd).pack(side="left", padx=4)

        ctk.CTkLabel(body, text="🎁 Мои NFT-подарки", font=self.F(3, True), text_color=t["text"]).pack(pady=(4, 6))
        self.build_gift_section(body, self.username, columns=3)

    # ================= тгх Premium =================
    def has_premium(self, user):
        return (user or "").lower() in self.premium

    def star(self, user):
        if not self.has_premium(user):
            return ""
        return "  " + self.styles.get(user.lower(), {}).get("emoji", "⭐")

    def profile_color(self, user):
        return PROFILE_COLORS.get(self.styles.get((user or "").lower(), {}).get("color"), PROFILE_COLORS["violet"])

    def open_profile_style(self):
        """Окно оформления: цвет профиля и значок рядом с именем."""
        t = self.theme
        win, box = self.make_window("Оформление профиля", 420, 300)
        win.after(150, lambda: win.focus_force())
        me = self.username.lower()
        choice = {"color": "violet", "emoji": "⭐", **self.styles.get(me, {})}
        colors, emojis = {}, {}

        def paint():
            for key, b in colors.items():
                b.configure(text="✓" if key == choice["color"] else "")
            for key, b in emojis.items():
                b.configure(fg_color=PROFILE_COLORS[choice["color"]] if key == choice["emoji"] else t["input"])

        def pick(field, value):
            choice[field] = value
            paint()

        def save():
            if not self.net.send({"cmd": "set_profile_style", **choice}):
                return self.toast("Нет соединения с сервером")
            win.destroy()

        ctk.CTkLabel(box, text="Цвет профиля", font=self.F(1, True), text_color=t["text"]).pack(pady=(24, 8))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack()
        for key, color in PROFILE_COLORS.items():
            colors[key] = ctk.CTkButton(row, text="", width=40, height=40, corner_radius=20, fg_color=color,
                                        hover_color=color, text_color="#ffffff",
                                        command=lambda k=key: pick("color", k))
            colors[key].pack(side="left", padx=4)
        ctk.CTkLabel(box, text="Значок у имени", font=self.F(1, True), text_color=t["text"]).pack(pady=(18, 8))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack()
        for key in PROFILE_EMOJI:
            emojis[key] = ctk.CTkButton(row, text=key, width=38, height=38, text_color=t["text"],
                                        hover_color=t["hover"], command=lambda k=key: pick("emoji", k))
            emojis[key].pack(side="left", padx=3)
        ctk.CTkButton(box, text="Сохранить", width=260, height=40, fg_color=t["accent"], text_color="#ffffff",
                      command=save).pack(pady=24)
        paint()

    def open_transfer(self, gift):
        """Окно передачи подарка другому пользователю."""
        t = self.theme
        title = f"{gift['name']} #{gift['serial']}"
        win, box = self.make_window("Передать подарок", 380, 240)
        win.after(150, lambda: win.focus_force())
        ctk.CTkLabel(box, text="🎁 " + title, font=self.F(3, True), text_color=t["text"]).pack(pady=(26, 10))
        entry = ctk.CTkEntry(box, placeholder_text="Ник получателя", width=280, height=40,
                             text_color=t["text"], placeholder_text_color=t["subtext"], **self.fkw())
        entry.pack()

        def send():
            from tkinter import messagebox
            nick = entry.get().strip().lstrip("@")
            if not nick or not messagebox.askyesno(
                    "Подтверждение", f"Передать {title} пользователю @{nick}? Вернуть сами не сможете.", parent=win):
                return
            if not self.net.send({"cmd": "transfer_gift", "id": gift["id"], "user": nick}):
                return self.toast("Нет соединения с сервером")
            win.destroy()

        entry.bind("<Return>", lambda e: send())
        ctk.CTkButton(box, text="Передать", width=280, height=40, fg_color=t["accent"], text_color="#ffffff",
                      command=send).pack(pady=16)

    def premium_plate(self, parent, user):
        color = self.profile_color(user)
        ctk.CTkLabel(parent, text="⭐ тгх Premium", font=self.F(-1, True), fg_color=color, text_color="#ffffff",
                     corner_radius=12, width=170, height=30).pack(pady=(0, 10))

    # ================= NFT-подарки =================
    def gift_picture(self, key, rarity, size):
        k = (key, rarity, size)
        if k not in self._gift_img:
            src = gift_image(key, rarity, size * 2)
            self._gift_img[k] = ctk.CTkImage(light_image=src, dark_image=src, size=(size, size))
        return self._gift_img[k]

    def build_gift_section(self, parent, user, columns):
        """Сетка подарков пользователя: сначала из кэша, потом обновляется ответом сервера."""
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(pady=(0, 16))
        box.columns = columns
        self._gift_boxes[user.lower()] = box
        self.fill_gifts(user.lower())
        self.net.send({"cmd": "get_gifts", "user": user})

    def fill_gifts(self, user):
        box = self._gift_boxes.get(user)
        if box is None or not box.winfo_exists():
            return
        t = self.theme
        for w in box.winfo_children():
            w.destroy()
        items = self.gifts.get(user)
        if not items:
            ctk.CTkLabel(box, text="Загрузка…" if items is None else "Подарков пока нет", font=self.F(-1),
                         text_color=t["subtext"]).pack(pady=10)
            return
        for i, g in enumerate(items):
            label, color = RARITIES.get(g["rarity"], RARITIES["common"])
            card = ctk.CTkFrame(box, fg_color=t["bubble_in"], corner_radius=14, border_width=2, border_color=color)
            card.grid(row=i // box.columns, column=i % box.columns, padx=5, pady=5, sticky="nsew")
            ctk.CTkLabel(card, text="", image=self.gift_picture(g["image_path"], g["rarity"], 96)).pack(
                padx=18, pady=(10, 4))
            ctk.CTkLabel(card, text=f"{g['name']} #{g['serial']}", font=self.F(-1, True), height=20,
                         text_color=t["text"]).pack(padx=8)
            ctk.CTkLabel(card, text=label, font=self.F(-3, True), height=18, text_color=color).pack()
            ctk.CTkLabel(card, text=time.strftime("%d.%m.%Y", time.localtime(g["received_at"])), font=self.F(-4),
                         height=16, text_color=t["subtext"]).pack(pady=(0, 8))
            if user == (self.username or "").lower():
                ctk.CTkButton(card, text="Передать", width=96, height=26, font=self.F(-3, True), fg_color=t["accent"],
                              text_color="#ffffff", command=lambda g=g: self.open_transfer(g)).pack(pady=(0, 10))

    def on_gifts(self, obj):
        user = obj.get("user", "").lower()
        old, self.gifts[user] = self.gifts.get(user), obj.get("gifts", [])
        shown = lambda items: None if items is None else [(g["id"], g["received_at"]) for g in items]
        if shown(old) != shown(self.gifts[user]):     # те же подарки уже на экране — не пересоздаём карточки
            self.fill_gifts(user)
        if user != (self.username or "").lower():
            return
        owned = {g["id"] for g in self.gifts[user]}
        if (self._gift_queue and self._gift_queue[0]["id"] not in owned
                and self._gift_overlay is not None and self._gift_overlay.winfo_exists()):
            self._gift_overlay.destroy()
            self._gift_overlay = None
        self._gift_queue = [g for g in self._gift_queue if g["id"] in owned]
        queued = {g["id"] for g in self._gift_queue}
        self._gift_queue += [g for g in reversed(self.gifts[user]) if g.get("is_new") and g["id"] not in queued]
        self.show_next_gift()

    def show_next_gift(self):
        """Вспышка, конфетти и плашка о новом подарке. Во время звонка ждём его окончания."""
        if (self.screen != "main" or self.call or not self._gift_queue
                or (self._gift_overlay is not None and self._gift_overlay.winfo_exists())):
            return
        g = self._gift_queue[0]
        label, color = RARITIES.get(g["rarity"], RARITIES["common"])
        s = scale_of(self)
        cv = tk.Canvas(self.view, bg="#ffffff", highlightthickness=0, bd=0, cursor="hand2")
        cv.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(cv)                       # у Canvas метод lift двигает фигуры, а не сам виджет
        self._gift_overlay = cv
        self.update_idletasks()
        W, H = max(cv.winfo_width(), 400), max(cv.winfo_height(), 400)
        cv._photo = ImageTk.PhotoImage(gift_image(g["image_path"], g["rarity"], int(220 * s)), master=cv)
        font = self.theme["font"]
        cv.create_text(W / 2, H / 2 - 175 * s, text="🎉 Вы получили NFT-подарок!", fill="#ffffff",
                       font=(font, 22, "bold"))
        cv.create_image(W / 2, H / 2 - 20 * s, image=cv._photo)
        cv.create_text(W / 2, H / 2 + 120 * s, text=f"{g['name']} #{g['serial']}", fill="#ffffff",
                       font=(font, 18, "bold"))
        cv.create_text(W / 2, H / 2 + 155 * s, text=label, fill=color, font=(font, 14, "bold"))
        cv.create_text(W / 2, H / 2 + 200 * s, text="Нажмите, чтобы забрать", fill="#9aa0b5", font=(font, 11))
        colors = ["#ff4d6d", "#ffd43b", "#4dd4ff", "#69db7c", "#a855f7", color]
        confetti = []
        for _ in range(130):
            x, y = random.uniform(0, W), random.uniform(-H, 0)
            piece = cv.create_rectangle(x, y, x + 7 * s, y + 12 * s, width=0, fill=random.choice(colors))
            confetti.append((piece, random.uniform(-1.5, 1.5) * s, random.uniform(5, 11) * s))

        def tick(frame=0):
            if not cv.winfo_exists():
                return
            cv.configure(bg=blend("#ffffff", "#0d0f1c", min(1.0, frame / 12)))      # вспышка гаснет
            for piece, dx, dy in confetti:
                cv.move(piece, dx, dy)
            if frame < 180:
                self.after(25, lambda: tick(frame + 1))
            else:
                for piece, _, _ in confetti:
                    cv.delete(piece)

        def claim(_e=None):
            if self._gift_queue and self._gift_queue[0] is g:
                self._gift_queue.pop(0)
                self.net.send({"cmd": "gifts_seen", "ids": [g["id"]]})
            self._gift_overlay = None
            cv.destroy()
            self.show_next_gift()

        cv.bind("<Button-1>", claim)
        tick()

    def fill_card_avatar(self):
        slot = self.card_avatar_slot
        if slot is None or not slot.winfo_exists():
            return
        for w in slot.winfo_children():
            w.destroy()
        self.avatar(slot, self.display_name or self.username, 128, user=self.username).pack()

    def update_card_state(self):
        lbl = self.card_state if self.screen == "main" else None
        if lbl is None or not lbl.winfo_exists():
            return
        online = self.net.sock is not None
        lbl.configure(text="● В сети" if online else "Нет соединения",
                      text_color=self.theme["success" if online else "danger"])

    # ================= раздел «Звонки» =================
    CALL_FILTERS = (("all", "Все звонки"), ("in", "↙  Входящие"), ("out", "↗  Исходящие"), ("missed", "✕  Пропущенные"))

    def call_view_data(self, call):
        """Разбирает запись истории с моей стороны: направление, собеседник, пропущен ли."""
        me = (self.username or "").lower()
        out = (call.get("caller") or "").lower() == me
        peer = call.get("receiver") if out else call.get("caller")
        status = call.get("status")
        missed = not out and status in ("missed", "failed")
        text = {"ringing": "идёт вызов", "accepted": "разговор", "ended": "состоялся",
                "declined": "отклонён", "missed": "без ответа" if out else "пропущенный",
                "failed": "не дозвонились" if out else "пропущенный"}.get(status, status or "")
        return out, peer or "?", missed, ("Исходящий" if out else "Входящий") + " · " + text

    def private_chat_with(self, peer):
        return next((c for c in self.chats if c["kind"] == "private" and (c.get("peer") or "").lower() == peer.lower()),
                    None)

    def on_call_history(self, obj):
        self.calls_data = obj.get("calls", [])
        if self.screen == "main" and self.section == "calls":
            self.fill_calls()

    def build_calls_view(self):
        for page in (self.calls_view, self.calls_side):
            for w in page.winfo_children():
                w.destroy()
        for key, label in self.CALL_FILTERS:
            self._side_button(self.calls_side, label, key == self.calls_filter, lambda k=key: self.set_calls_filter(k))
        head = self._page_head(self.calls_view, "Звонки", "История ваших вызовов")
        CircleButton(head, bg=self.theme["panel"], text="⟳", width=40, height=40, fg_color="transparent",
                     hover_color=self.theme["hover"], text_color=self.theme["accent"], font=self.F(6),
                     command=self.request_section_data).pack(side="right", padx=14)
        self.calls_list = self._page_list(self.calls_view)
        self.fill_calls()

    def set_calls_filter(self, key):
        self.calls_filter = key
        self.build_calls_view()

    def fill_calls(self):
        box = self.calls_list
        if box is None or not box.winfo_exists():
            return
        t = self.theme
        for w in box.winfo_children():
            w.destroy()
        if self.calls_data is None:
            return self._empty_note(box, "Загрузка…")
        q = self.search.get().strip().lstrip("@").lower()
        shown = 0
        for call in self.calls_data:
            out, peer, missed, label = self.call_view_data(call)
            chat = self.private_chat_with(peer)
            name = chat["title"] if chat else peer
            if (self.calls_filter == "in" and out) or (self.calls_filter == "out" and not out) \
                    or (self.calls_filter == "missed" and not missed):
                continue
            if q and q not in name.lower() and q not in peer.lower():
                continue
            shown += 1
            self.make_call_row(box, call, out, peer, name, missed, label, chat)
        if not shown:
            self._empty_note(box, "Звонков пока нет" if not self.calls_data else "Ничего не найдено")

    def make_call_row(self, box, call, out, peer, name, missed, label, chat):
        t = self.theme
        row = ctk.CTkFrame(box, fg_color=t["bubble_in"], corner_radius=max(8, t["radius"] - 4),
                           border_width=1 if t.glass else 0, border_color=t.edge(t["bubble_in"]))
        row.pack(fill="x", padx=8, pady=3)
        color = t["danger"] if missed else (t["accent"] if out else t["success"])
        ctk.CTkLabel(row, text="↗" if out else "↙", width=32, height=32, corner_radius=16, font=self.F(4, True),
                     fg_color=blend(t["bubble_in"], color, 0.25), text_color=color).pack(side="left", padx=(10, 8), pady=10)
        self.avatar(row, name, 40, bool(chat and chat.get("online")), user=peer).pack(side="left", padx=(0, 10))
        CircleButton(row, bg=t["bubble_in"], text="📞", width=40, height=40, fg_color="transparent",
                     hover_color=t["hover"], text_color=t["accent"], font=self.F(4),
                     command=lambda p=peer: self.call_back(p)).pack(side="right", padx=(4, 10))
        ts = call.get("ts", 0)
        ctk.CTkLabel(row, text=list_time(ts) if day_label(ts) != "Сегодня" else hhmm(ts), font=self.F(-3),
                     text_color=t["subtext"]).pack(side="right", padx=6)
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(col, text=name[:24], font=self.F(0, True), anchor="w",
                     text_color=t["danger"] if missed else t["text"]).pack(fill="x")
        ctk.CTkLabel(col, text=label, font=self.F(-2), text_color=t["subtext"], anchor="w").pack(fill="x")

    def call_back(self, peer):
        """Перезвонить из истории. Если личного чата уже нет — сначала открываем его."""
        chat = self.private_chat_with(peer)
        if not chat:
            self.net.send({"cmd": "open_private", "user": peer})
            return self.toast("Открываю чат — нажмите 📞 ещё раз в шапке")
        self.open_chat(chat["id"])
        self.start_call()

    # ================= раздел «Новости» =================
    def on_news_list(self, obj):
        self.news = obj.get("news", [])
        if self.screen == "main" and self.section == "news":
            self.fill_news()

    def on_news_published(self, obj):
        """Пришло объявление: добавляем его в ленту сразу, без повторного запроса."""
        nid = obj.get("news_id")
        if nid is None:
            return
        if self.news is not None and not any(n["id"] == nid for n in self.news):
            self.news.insert(0, {"id": nid, "title": obj.get("title", "Объявление"), "text": obj.get("text", ""),
                                 "ts": obj.get("ts", time.time())})
        if self.screen != "main":
            return
        if self.section == "news":
            self.fill_news()
        else:
            self.news_unread = True
            self.paint_tabs()

    def _remember_news_draft(self):
        try:
            self._news_draft = (self.news_title.get(), self.news_text.get())
        except Exception:
            pass

    def build_news_view(self):
        t = self.theme
        for w in self.news_view.winfo_children():
            w.destroy()
        self.news_title = self.news_text = None
        self._page_head(self.news_view, "Новости", "Объявления от администрации")
        if self.badge == "owner":                       # публиковать сервер разрешает только владельцу
            form = ctk.CTkFrame(self.news_view, fg_color=t["panel"], corner_radius=0)
            form.pack(side="bottom", fill="x")
            inner = ctk.CTkFrame(form, fg_color="transparent")
            inner.pack(fill="x", padx=12, pady=10)
            kw = dict(height=40, text_color=t["text"], placeholder_text_color=t["subtext"], font=self.F(), **self.fkw())
            title = ctk.CTkEntry(inner, placeholder_text="Заголовок (необязательно)", **kw)
            title.pack(fill="x", pady=(0, 6))
            row = ctk.CTkFrame(inner, fg_color="transparent")
            row.pack(fill="x")
            text = ctk.CTkEntry(row, placeholder_text="Текст новости (до 500 символов)", **kw)
            for entry, value in ((title, self._news_draft[0]), (text, self._news_draft[1])):
                if value:
                    entry.insert(0, value)
            self.news_title, self.news_text = title, text

            def publish():
                body = text.get().strip()
                if not body:
                    return self.toast("Введите текст новости")
                if not self.net.send({"cmd": "admin_broadcast", "title": title.get().strip(), "text": body}):
                    return self.toast("Нет соединения с сервером")
                title.delete(0, "end")
                text.delete(0, "end")
                self._news_draft = ("", "")

            ctk.CTkButton(row, text="Опубликовать", width=120, height=40, fg_color=t["accent"], text_color="#ffffff",
                          font=self.F(-1, True), command=publish, border_width=1 if t.glass else 0,
                          border_color=t.edge(t["accent"])).pack(side="right", padx=(8, 0))
            text.pack(side="left", fill="x", expand=True)
            text.bind("<Return>", lambda e: publish())
        self.news_feed = self._page_list(self.news_view)
        self.news_feed._parent_canvas.bind("<Configure>", self._on_news_resize, add="+")
        self.fill_news()

    def _news_wrap(self, width_px=None):
        """Ширина переноса текста новости в логических пикселях (по ширине ленты)."""
        canvas = self.news_feed._parent_canvas
        width = width_px or canvas.winfo_width()
        return max(220, int(width / scale_of(canvas)) - 56) if width > 1 else 400

    def _on_news_resize(self, e):
        wrap = self._news_wrap(e.width)
        for card in self._news_cards.values():
            try:
                card._body.configure(wraplength=wrap)
            except Exception:
                pass

    def fill_news(self):
        feed = self.news_feed
        if feed is None or not feed.winfo_exists():
            return
        t = self.theme
        for page in (feed, self.news_side):
            for w in page.winfo_children():
                w.destroy()
        self._news_cards = {}
        if self.news is None:
            return self._empty_note(feed, "Загрузка…")
        q = self.search.get().strip().lower()
        shown = [n for n in self.news if q in (n.get("title", "") + " " + n.get("text", "")).lower()]
        if not shown:
            return self._empty_note(feed, "Новостей пока нет" if not self.news else "Ничего не найдено")
        wrap = self._news_wrap()
        for n in shown:
            title = n.get("title") or "Объявление"
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(n.get("ts", 0)))
            card = ctk.CTkFrame(feed, fg_color=t["bubble_in"], corner_radius=t["radius"],
                                border_width=1 if t.glass else 0, border_color=t.edge(t["bubble_in"]))
            card.pack(fill="x", padx=10, pady=5)
            head = ctk.CTkFrame(card, fg_color="transparent")
            head.pack(fill="x", padx=14, pady=(10, 0))
            ctk.CTkLabel(head, text="📢 Администрация", font=self.F(-2, True), text_color=t["accent"]).pack(side="left")
            ctk.CTkLabel(head, text=when, font=self.F(-3), text_color=t["subtext"]).pack(side="right")
            ctk.CTkLabel(card, text=title, font=self.F(2, True), text_color=t["text"], anchor="w", justify="left",
                         wraplength=wrap).pack(fill="x", padx=14, pady=(4, 0))
            card._body = ctk.CTkLabel(card, text=n.get("text", ""), font=self.F(), text_color=t["text"], anchor="w",
                                      justify="left", wraplength=wrap)
            card._body.pack(fill="x", padx=14, pady=(2, 12))
            self._news_cards[n["id"]] = card
            self._side_button(self.news_side, (title[:26] + "…" if len(title) > 26 else title), False,
                              lambda i=n["id"]: self.scroll_to_news(i))

    def scroll_to_news(self, nid):
        card = self._news_cards.get(nid)
        if card is None:
            return
        self.news_feed.update_idletasks()
        total = max(1, self.news_feed.winfo_reqheight())
        self.news_feed._parent_canvas.yview_moveto(card.winfo_y() / total)

    def toast(self, text, ms=3000):
        if not text or self.view is None:
            return
        t = self.theme
        host = self.view
        lbl = ctk.CTkLabel(host, text=text[:110], font=self.F(-1), text_color=t["text"],
                           fg_color=blend(t["bg"], t["accent"], 0.35) if t.glass else t["input"],
                           corner_radius=14, height=34, padx=16)
        lbl.place(relx=0.5, y=14, anchor="n")
        lbl.lift()
        self.after(ms, lambda: lbl.destroy() if lbl.winfo_exists() else None)

    # ---------- меню ----------
    def open_menu(self):
        t = self.theme
        m = tk.Menu(self, tearoff=0, bg=t["sidebar"], fg=t["text"], activebackground=t["accent"],
                    activeforeground="#ffffff", bd=0, font=self.F(-1))
        m.add_command(label="✎  Новый чат", command=lambda: self.open_new_chat(False))
        m.add_command(label="👥  Новая группа", command=lambda: self.open_new_chat(True))
        m.add_separator()
        m.add_command(label="🎨  Оформление", command=lambda: self.open_settings("Оформление"))
        m.add_command(label="⚙  Настройки", command=lambda: self.open_settings("Профиль"))
        if self.is_staff:
            m.add_command(label="👑  Панель владельца" if self.badge == "owner" else "🛡  Панель админа",
                          command=self.open_admin_panel)
        m.add_separator()
        m.add_command(label=f"⎋  Выйти ({self.username})", command=self.logout)
        x, y = self.menu_btn.winfo_rootx(), self.menu_btn.winfo_rooty() + self.menu_btn.winfo_height()
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    # ---------- аватар ----------
    @staticmethod
    def _decode_avatar(blob):
        """Байты картинки -> круглая RGBA-картинка 256x256 (или None)."""
        if not blob:
            return None
        try:
            px = 256
            img = ImageOps.fit(Image.open(io.BytesIO(blob)).convert("RGB"), (px, px), Image.LANCZOS)
            mask = Image.new("L", (px * 4, px * 4), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, px * 4 - 1, px * 4 - 1), fill=255)
            img = img.convert("RGBA")
            img.putalpha(mask.resize((px, px), Image.LANCZOS))
            return img
        except Exception:
            return None

    def request_avatar(self, user):
        if user and user not in self._av_req:
            self._av_req.add(user)
            if not self.net.send({"cmd": "get_avatar", "user": user}):
                self._av_req.discard(user)

    def avatar_image(self, user, size):
        """CTkImage с фото пользователя или None (тогда рисуем кружок с инициалами)."""
        if not user:
            return None
        if user not in self.avatars:
            self.request_avatar(user)
            return None
        src = self.avatars[user]
        if src is None:
            return None
        img = self._av_img.get((user, size))
        if img is None:
            img = self._av_img[(user, size)] = ctk.CTkImage(light_image=src, dark_image=src, size=(size, size))
        return img

    def avatars_changed(self):
        """Фото пришло/изменилось — обновляем экран (не чаще раза в 80 мс, при входе их приходит много)."""
        if self._av_job is None:
            self._av_job = self.after(80, self._redraw_avatars)

    def _redraw_avatars(self):
        self._av_job = None
        if self.screen != "main":
            return
        self.refresh_chat_list()
        self.update_header()
        self.fill_me_avatar()
        if self.section == "profile":
            self.fill_card_avatar()
        if self.section == "calls":
            self.fill_calls()
        if self.group_win is not None and self.group_chat_id is not None:
            self.net.send({"cmd": "members", "chat_id": self.group_chat_id})
        self._fill_profile_avatar()

    _FONT_FILES = ("segoeuib.ttf", "arialbd.ttf", "Inter-Bold.ttf", "Roboto-Bold.ttf", "DejaVuSans-Bold.ttf")

    def _avatar_pil(self, name, size, online, src=None):
        """Круглая аватарка size×size (рисуется в 4× и сжимается — края гладкие). Вокруг точки «в сети»
        вырезается прозрачное кольцо, поэтому аватарка одинаково смотрится на любом фоне."""
        px = size * 3
        if src is not None:
            img = src.resize((px, px), Image.LANCZOS).convert("RGBA")
        else:
            big = px * 2
            m = Image.new("L", (big, big), 0)
            ImageDraw.Draw(m).ellipse((0, 0, big - 1, big - 1), fill=255)
            img = Image.new("RGBA", (big, big), avatar_color(name))
            img.putalpha(m)
            d = ImageDraw.Draw(img)
            font = None
            for f in self._FONT_FILES:
                try:
                    font = ImageFont.truetype(f, int(big * 0.40))
                    break
                except Exception:
                    continue
            if font is None:
                font = ImageFont.load_default()
            d.text((big / 2, big / 2), initials(name), fill="#ffffff", font=font, anchor="mm")
            img = img.resize((px, px), Image.LANCZOS)
        if online:
            r = max(size * 0.14, 5) * 3
            cx = cy = px * 0.80
            cut = Image.new("L", (px, px), 255)
            ImageDraw.Draw(cut).ellipse((cx - r - 7, cy - r - 7, cx + r + 7, cy + r + 7), fill=0)
            img.putalpha(Image.composite(img.getchannel("A"), Image.new("L", (px, px), 0), cut))
            ImageDraw.Draw(img).ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.theme["success"])
        return img

    def avatar(self, parent, name, size=50, online=False, user=None):
        """Круглая аватарка: фото пользователя или цветной круг с инициалами."""
        t = self.theme
        holder = ctk.CTkFrame(parent, fg_color="transparent", width=size, height=size)
        src = None
        if user:
            if user not in self.avatars:
                self.request_avatar(user)
            else:
                src = self.avatars[user]
        key = (id(src) if src is not None else name, size, bool(online), t["success"])
        cache = self.__dict__.setdefault("_av_flat", {})
        img = cache.get(key)
        if img is None:
            pil = self._avatar_pil(name, size, online, src)
            img = cache[key] = ctk.CTkImage(light_image=pil, dark_image=pil, size=(size, size))
        ctk.CTkLabel(holder, text="", image=img, width=size, height=size, fg_color="transparent").place(x=0, y=0)
        return holder

    # ---------- список чатов ----------
    def refresh_chat_list(self):
        if self.screen != "main":
            return
        t = self.theme
        q = self.search.get().strip().lower()
        chats = sorted(self.chats, key=lambda c: c.get("last_ts", 0), reverse=True)
        shown = [c for c in chats if q in c["title"].lower()]
        # «слепок» всего, что видно в списке: если он не изменился, виджеты не пересоздаём
        state = (q, self.current_chat_id, self.cfg.s("compact"), repr(self.F(0)), tuple(
            (c["id"], c["title"], c.get("last_text"), list_time(c.get("last_ts", 0)), self.unread.get(c["id"], 0),
             c.get("online", False), c.get("peer_badge"), self.star(c.get("peer")),
             id(self.avatars[c["peer"]]) if c.get("peer") in self.avatars else "нет")
            for c in shown))
        if getattr(self.chat_list, "drawn_state", None) == state:
            return
        self.chat_list.drawn_state = state
        for w in self.chat_list.winfo_children():
            w.destroy()
        if not shown:
            ctk.CTkLabel(self.chat_list, text="Чатов пока нет.\nНажмите ☰ → «Новый чат»" if not q else "Ничего не найдено",
                         font=self.F(-1), text_color=t["subtext"], justify="center").pack(pady=40)
        for chat in shown:
            self.make_chat_item(chat)

    BADGE_STYLE = {"owner": ("В", "#f5b301", "#1a1200"), "admin": ("А", "#3b82f6", "#ffffff")}

    def owner_badge(self, parent, role="owner", small=False):
        """Значок роли возле ника: одна буква — «В» (владелец, золотой) или «А» (админ, синий).
        Рисуется только там, где сервер прислал роль."""
        letter, bg, fg = self.BADGE_STYLE.get(role, self.BADGE_STYLE["owner"])
        d = 17 if small else 20
        return ctk.CTkLabel(parent, text=letter, font=self.F(-4 if small else -3, True), text_color=fg,
                            fg_color=bg, corner_radius=d // 2, width=d, height=d)

    def style_badge(self, lbl, role):
        letter, bg, fg = self.BADGE_STYLE.get(role, self.BADGE_STYLE["owner"])
        lbl.configure(text=letter, fg_color=bg, text_color=fg)

    @property
    def is_staff(self):
        return self.badge in ("owner", "admin")

    def make_chat_item(self, chat):
        t = self.theme
        selected = chat["id"] == self.current_chat_id
        base = t["selected"] if selected else "transparent"
        cp = self.cfg.s("compact")
        item = ctk.CTkFrame(self.chat_list, fg_color=base, corner_radius=10)
        item.pack(fill="x", pady=1, padx=6)
        self.avatar(item, chat["title"], 42 if cp else 50, chat.get("online", False), user=chat.get("peer")).pack(
            side="left", padx=(10, 10), pady=4 if cp else 8)

        right = ctk.CTkFrame(item, fg_color="transparent")
        right.pack(side="right", padx=(4, 12), pady=10, fill="y")
        ctk.CTkLabel(right, text=list_time(chat.get("last_ts", 0)), font=self.F(-3), text_color=t["subtext"]).pack(anchor="e")
        n = self.unread.get(chat["id"], 0)
        if n:
            ctk.CTkLabel(right, text=str(n), font=self.F(-3, True), text_color="#ffffff", fg_color=t["accent"],
                         corner_radius=10, width=22, height=20).pack(anchor="e", pady=(6, 0))

        mid = ctk.CTkFrame(item, fg_color="transparent")
        mid.pack(side="left", fill="both", expand=True, pady=10)
        trow = ctk.CTkFrame(mid, fg_color="transparent")
        trow.pack(fill="x")
        ctk.CTkLabel(trow, text=chat["title"][:28] + self.star(chat.get("peer")), font=self.F(0, True), text_color=t["text"], anchor="w").pack(side="left")
        if chat.get("peer_badge"):
            self.owner_badge(trow, chat["peer_badge"], small=True).pack(side="left", padx=(6, 0))
        last = chat.get("last_text") or "Нет сообщений"
        ctk.CTkLabel(mid, text=(last[:34] + "…") if len(last) > 34 else last, font=self.F(-2),
                     text_color=t["subtext"], anchor="w").pack(fill="x")

        def enter(_):
            if not selected:
                item.configure(fg_color=t["hover"])

        def leave(e):
            if not selected and not inside(item.winfo_containing(*item.winfo_pointerxy()), item):
                item.configure(fg_color="transparent")

        bind_tree(item, "<Enter>", enter)
        bind_tree(item, "<Leave>", leave)
        bind_tree(item, "<Button-1>", lambda e, cid=chat["id"]: self.open_chat(cid))

    def chat_by_id(self, cid):
        return next((c for c in self.chats if c["id"] == cid), None)

    def open_chat(self, cid):
        if self.screen != "main":
            return
        drawn = cid == self.current_chat_id and not self._chat_dirty     # эта переписка уже на экране
        if cid != self.current_chat_id:
            self.close_info_panel()
            self.cancel_reply()                  # цитата относится только к своему чату
            self._typing_sent = 0.0
        self.current_chat_id = cid
        self.unread[cid] = 0
        if cid not in self.messages:
            self.net.send({"cmd": "history", "chat_id": cid})
        if self.section != "chats":             # открыли чат из другого раздела — переходим в «Чаты»
            self._chat_dirty = True
            self.show_section("chats")
        else:
            self.show_chat_view()
            if not drawn:
                self.render_chat()
            self.refresh_chat_list()
        self.msg_entry.focus()

    def update_header(self):
        if self.screen != "main" or self.current_chat_id is None:
            return
        chat = self.chat_by_id(self.current_chat_id)
        if not chat:
            return
        for w in self.hdr_avatar_slot.winfo_children():
            w.destroy()
        av = self.avatar(self.hdr_avatar_slot, chat["title"], 44, chat.get("online", False), user=chat.get("peer"))
        av.pack()
        bind_tree(av, "<Button-1>", self.open_contact)
        try:
            av.configure(cursor="hand2")
        except Exception:
            pass
        self.hdr_title.configure(text=chat["title"] + self.star(chat.get("peer")))
        if chat["kind"] == "private" and chat.get("peer_badge"):
            self.style_badge(self.hdr_badge, chat["peer_badge"])
            self.hdr_badge.pack(side="left", padx=(8, 0))
        else:
            self.hdr_badge.pack_forget()
        if chat["kind"] == "private":
            self.call_btn.pack(side="right", padx=(0, 14))
            self.video_btn.pack(side="right", padx=(0, 2))
            self.group_btn.pack_forget()
        else:
            self.call_btn.pack_forget()
            self.video_btn.pack_forget()
            self.group_btn.pack(side="right", padx=14)
        self.paint_status(chat)

    def paint_status(self, chat):
        """Строка под именем в шапке: «печатает…», «● в сети» или число участников."""
        t = self.theme
        typing = self.typing_text(chat["id"])
        if typing:
            text, color = "● " + typing, t["success"]
        elif chat["kind"] == "group":
            text, color = f"{chat['members_count']} участников", t["subtext"]
        elif chat.get("online"):
            text, color = "● в сети", t["success"]
        else:
            text, color = "не в сети", t["subtext"]
        self.hdr_status.configure(text=text, text_color=color)

    def typing_text(self, cid):
        now = time.time()
        for k in [k for k, v in self.typing.items() if v[1] < now]:
            del self.typing[k]
        names = [v[0] for k, v in self.typing.items() if k[0] == cid]
        if not names:
            return ""
        chat = self.chat_by_id(cid)
        if chat and chat["kind"] == "private":
            return "печатает…"
        return (names[0] if len(names) == 1 else ", ".join(names[:2])) + (" печатает…" if len(names) == 1 else " печатают…")

    def refresh_status(self):
        """Обновляет только строку статуса в шапке (без перерисовки аватарки)."""
        if self.screen != "main" or self.current_chat_id is None:
            return
        chat = self.chat_by_id(self.current_chat_id)
        if chat:
            self.paint_status(chat)

    def notify_typing(self, event=None):
        """Пока вы печатаете, раз в 2 секунды сообщаем собеседникам."""
        if self.current_chat_id is None or self.recording or event is None:
            return
        key = event.keysym or ""
        if key in ("Return", "KP_Enter", "Escape", "Tab") or key.startswith(
                ("Shift", "Control", "Alt", "Meta", "Caps", "Win", "Super", "Left", "Right", "Up", "Down", "Home", "End")):
            return                                     # служебные клавиши — это не набор текста
        now = time.time()
        if now - self._typing_sent >= 2.0 and self.msg_entry.get().strip():
            self._typing_sent = now
            self.net.send({"cmd": "typing", "chat_id": self.current_chat_id})

    def on_msg_deleted(self, cid, mid):
        lst = self.messages.get(cid)
        if lst is not None:
            lst[:] = [m for m in lst if m["id"] != mid]
            for m in lst:                                    # цитаты удалённого сообщения
                if (m.get("reply") or {}).get("id") == mid:
                    m["reply"] = {"id": mid, "deleted": True}
        if self.reply_to and self.reply_to["id"] == mid:
            self.cancel_reply()
        for d in (self.image_raw, self.image_thumbs, self.image_pending):
            d.pop(mid, None)
        if cid == self.current_chat_id:
            self.render_chat()

    def msg_menu(self, event, msg):
        """Правый клик по сообщению: копировать, сохранить фото, удалить своё."""
        t = self.theme
        menu = tk.Menu(self, tearoff=0, bg=t["panel"], fg=t["text"], activebackground=t["selected"],
                       activeforeground=t["text"], bd=0, relief="flat", font=self.F(-1))
        text = msg.get("text") or ""
        if msg["kind"] != "system":
            menu.add_command(label="↩  Ответить", command=lambda: self.start_reply(msg))
        if msg["kind"] in ("text", "image") and text:
            menu.add_command(label="Копировать текст", command=lambda: (self.clipboard_clear(), self.clipboard_append(text)))
        if msg["kind"] == "image" and msg["id"] in self.image_raw:
            raw = self.image_raw[msg["id"]]
            menu.add_command(label="Сохранить фото…", command=lambda: self.save_photo(raw, self))
        if msg["kind"] != "system" and (msg["sender"] or "").lower() == (self.username or "").lower():
            menu.add_separator()
            menu.add_command(label="Удалить у всех", foreground=t["danger"],
                             command=lambda: self.net.send({"cmd": "delete_msg", "msg_id": msg["id"]}))
        elif self.is_staff and msg["kind"] != "system":
            menu.add_separator()
            menu.add_command(label="🛡 Удалить как модератор", foreground=t["danger"],
                             command=lambda: self.net.send({"cmd": "delete_msg", "msg_id": msg["id"]}))
        if menu.index("end") is None:
            return
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def remove_chat(self, cid):
        self.chats = [c for c in self.chats if c["id"] != cid]
        self.messages.pop(cid, None)
        self.unread.pop(cid, None)
        if self.group_chat_id == cid and self.group_win is not None and self.group_win.winfo_exists():
            self.group_win.destroy()
        if self.current_chat_id == cid:
            self.cancel_reply()
            self.current_chat_id = None
            self.chat_view.pack_forget()
            if self.section == "chats":
                self.empty_view.pack(expand=True, fill="both")
        self.refresh_chat_list()

    # ================= сообщения =================
    def render_chat(self):
        if self.section != "chats":             # лента скрыта: размеры неизвестны, отрисуем при возврате
            self._chat_dirty = True
            return
        self._chat_dirty = False
        self.apply_wallpaper()
        for w in self.messages_box.winfo_children():
            w.destroy()
        self._last_day = None
        self._last_sender, self._last_ts = None, 0
        self._wp_y, self._wp_filler = 0, None
        self._wp_on = self._wp_ready()
        self._wp_bulk = True
        try:
            for m in self.messages.get(self.current_chat_id, []):
                self.add_message_widget(m)
        finally:
            self._wp_bulk = False
        if self._wp_on:
            self._wp_fill_rest()
        self.scroll_bottom()

    def scroll_bottom(self):
        self.after(60, lambda: self.messages_box._parent_canvas.yview_moveto(1.0))

    def window_inactive(self):
        """True, если окно свёрнуто или фокус не в мессенджере."""
        try:
            return self.state() in ("iconic", "withdrawn") or self.focus_displayof() is None
        except (KeyError, tk.TclError):      # фокус в служебном выпадающем списке — значит, окно активно
            return False

    def show_notification(self, title, message):
        """Системное уведомление Windows. В отдельном потоке, чтобы интерфейс не ждал."""
        if notification is None:
            return

        def work():
            try:
                notification.notify(title=title[:63], message=message[:255] or " ", app_name="тгx", timeout=5)
            except Exception as e:
                print("Уведомление не показано:", repr(e))

        threading.Thread(target=work, daemon=True).start()

    def receive_message(self, msg):
        cid = msg["chat_id"]
        chat = self.chat_by_id(cid)
        if chat:
            chat["last_text"] = preview(msg)
            chat["last_ts"] = msg["ts"]
        self.typing.pop((cid, msg["sender"]), None)           # прислал сообщение — «печатает…» гаснет
        lst = self.messages.get(cid)
        if lst is not None and not any(m["id"] == msg["id"] for m in lst):
            lst.append(msg)
        if cid == self.current_chat_id and lst is not None:
            if self.section == "chats" and not self._chat_dirty:
                self.add_message_widget(msg)
                self.scroll_bottom()
            else:
                self._chat_dirty = True
        if not self.chat_visible(cid) and msg["sender"] and msg["sender"].lower() != (self.username or "").lower():
            self.unread[cid] = self.unread.get(cid, 0) + 1
            self.paint_tabs()
        self.refresh_chat_list()
        self.notify_message(msg, chat)
        sender = msg.get("sender")
        if (msg["kind"] != "system" and sender and sender.lower() != (self.username or "").lower()
                and self.cfg.s("notify_popup") and self.window_inactive()):
            who = msg.get("sender_name") or sender
            if chat and chat["kind"] == "group":
                who = f"{chat['title']} · {who}"
            self.show_notification(who, preview(msg) if self.cfg.s("notify_preview") else "Новое сообщение")

    def notify_message(self, msg, chat):
        """Звук и плашка о новом сообщении: когда оно не в открытом чате или окно не в фокусе."""
        if msg["kind"] == "system" or not msg["sender"] or msg["sender"].lower() == (self.username or "").lower():
            return
        if self.chat_visible(msg["chat_id"]) and self.focus_displayof() is not None:
            return
        if self.cfg.s("notify_sound"):
            voice.notify_sound(busy=bool(self.call))
        if self.cfg.s("notify_popup"):
            who = msg["sender_name"] or msg["sender"]
            if chat and chat["kind"] == "group":
                who = f"{chat['title']} · {who}"
            body = preview(msg)
            self.toast(f"{who}: {body}" if self.cfg.s("notify_preview") else f"Новое сообщение — {who}", 3500)

    def add_message_widget(self, msg):
        if self._wp_on:                     # обои-картинка: свой способ отрисовки (при ошибке вернёмся к обычному)
            try:
                return self._wp_add(msg)
            except Exception as e:
                print("Обои-картинка не отрисовались, включаю обычный режим:", e)
                self._wp_broken = True
                self._wp_on = False
                self.after(10, self.render_chat)
                return
        t = self.theme
        cp, show_time = self.cfg.s("compact"), self.cfg.s("show_time")
        day = day_label(msg["ts"])
        if day != self._last_day:
            self._last_day = day
            ctk.CTkLabel(self.messages_box, text=day, font=self.F(-2), text_color=t["subtext"],
                         fg_color=self.chip_bg(), corner_radius=12, height=24, padx=12).pack(pady=4 if cp else 8)
        if msg["kind"] == "system":
            ctk.CTkLabel(self.messages_box, text=msg["text"], font=self.F(-2), text_color=t["subtext"],
                         fg_color=self.chip_bg(), corner_radius=12, height=24, padx=12).pack(pady=2 if cp else 4)
            return
        mine = (msg["sender"] or "").lower() == (self.username or "").lower()
        chat = self.chat_by_id(msg["chat_id"])
        row = ctk.CTkFrame(self.messages_box, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=1 if cp else 2)
        bg = t["bubble_out"] if mine else t["bubble_in"]
        fg = t["text_out"] if mine else t["text"]
        sub = blend(fg, bg, 0.45)
        bubble = ctk.CTkFrame(row, fg_color=bg, corner_radius=t["radius"], border_width=1 if t.glass else 0,
                              border_color=t.edge(bg))
        bubble.pack(side="right" if mine else "left")
        self.fill_bubble(bubble, msg, mine, chat, bg, fg, sub)

    def fill_bubble(self, bubble, msg, mine, chat, bg, fg, sub, flat=False):
        """Наполняет пузырь сообщения (имя в группе, текст/голос/фото, время). Общий для обычного режима и режима обоев-картинок."""
        cp, show_time = self.cfg.s("compact"), self.cfg.s("show_time")
        top = 5 if cp else 8
        if flat:                      # ник и время уже в заголовке строки; текст без отступов пузыря
            show_time, top = False, 0
        if not flat and not mine and chat and chat["kind"] == "group":
            who = ctk.CTkFrame(bubble, fg_color="transparent")
            who.pack(anchor="w", padx=14, pady=(top, 0))
            ctk.CTkLabel(who, text=(msg["sender_name"] or msg["sender"]) + self.star(msg.get("sender")), font=self.F(-2, True),
                         text_color=avatar_color(msg["sender"] or ""), anchor="w").pack(side="left")
            if msg.get("sender_badge"):
                self.owner_badge(who, msg["sender_badge"], small=True).pack(side="left", padx=(6, 0))
        if msg.get("reply"):
            self.build_quote(bubble, msg["reply"], bg, fg, sub)
        if msg["kind"] == "voice":
            self.build_voice_row(bubble, msg, bg, fg, sub)
        elif msg["kind"] == "image":
            self.build_image_row(bubble, msg, fg, top, show_time)
        else:
            ctk.CTkLabel(bubble, text=msg["text"], wraplength=max(self.cfg.s("bubble_width"), 640) if flat else self.cfg.s("bubble_width"),
                         justify="left", anchor="w", font=self.F(), text_color=fg).pack(
                anchor="w", padx=0 if flat else 14, pady=(top, 0 if show_time else top))
        if show_time:
            ctk.CTkLabel(bubble, text=hhmm(msg["ts"]), font=self.F(-4), text_color=sub).pack(
                anchor="e", padx=12, pady=(0, 4 if cp else 6))
        elif msg["kind"] == "voice":
            ctk.CTkFrame(bubble, height=6, fg_color="transparent").pack()
        bind_tree(bubble, "<Button-3>", lambda e, m=msg: self.msg_menu(e, m))

    # ---------- ответ на сообщение ----------
    @staticmethod
    def _quote_line(msg, limit=60):
        line = preview(msg)
        return line[:limit] + "…" if len(line) > limit else line

    def start_reply(self, msg):
        if msg["chat_id"] != self.current_chat_id:
            return
        self.reply_to = msg
        self.show_reply_bar()
        if not self.recording:
            self.msg_entry.focus()

    def cancel_reply(self):
        self.reply_to = None
        bar, self.reply_bar = self.reply_bar, None
        if bar is not None and bar.winfo_exists():
            bar.destroy()

    def show_reply_bar(self):
        """Цитата над полем ввода."""
        msg = self.reply_to
        if not msg or self.screen != "main":
            return
        if self.reply_bar is not None and self.reply_bar.winfo_exists():
            self.reply_bar.destroy()
        t = self.theme
        bar = ctk.CTkFrame(self.input_bar, fg_color="transparent")
        bar.pack(fill="x", padx=16, pady=(8, 0), before=self.input_inner)
        self.reply_bar = bar
        ctk.CTkFrame(bar, width=3, height=36, fg_color=t["accent"], corner_radius=2).pack(side="left", padx=(0, 8))
        CircleButton(bar, bg=t["panel"], text="✕", width=30, height=30, fg_color="transparent", hover_color=t["hover"],
                     text_color=t["subtext"], font=self.F(), command=self.cancel_reply).pack(side="right")
        col = ctk.CTkFrame(bar, fg_color="transparent")
        col.pack(side="left", fill="x", expand=True)
        who = msg.get("sender_name") or msg.get("sender") or ""
        ctk.CTkLabel(col, text=f"↩ Ответ: {who}", font=self.F(-2, True), text_color=t["accent"], anchor="w",
                     height=18).pack(fill="x")
        ctk.CTkLabel(col, text=self._quote_line(msg), font=self.F(-2), text_color=t["subtext"], anchor="w",
                     height=18).pack(fill="x")

    def build_quote(self, bubble, reply, bg, fg, sub):
        """Цитата внутри пузыря."""
        quote_bg = blend(bg, fg, 0.10)
        box = ctk.CTkFrame(bubble, fg_color=quote_bg, corner_radius=8)
        box.pack(fill="x", padx=10, pady=(8, 0))
        ctk.CTkFrame(box, width=3, height=30, fg_color=fg, corner_radius=2).pack(side="left", padx=(6, 8), pady=6)
        col = ctk.CTkFrame(box, fg_color="transparent")
        col.pack(side="left", padx=(0, 10), pady=4)
        if reply.get("deleted"):
            ctk.CTkLabel(col, text="Сообщение удалено", font=self.F(-2), text_color=sub, height=18).pack(anchor="w")
            return
        ctk.CTkLabel(col, text=reply.get("sender_name") or "?", font=self.F(-2, True), text_color=fg,
                     height=18).pack(anchor="w")
        ctk.CTkLabel(col, text=self._quote_line(reply, 40), font=self.F(-2), text_color=sub,
                     height=18).pack(anchor="w")

    def _with_reply(self, cmd):
        """Добавляет в отправляемую команду ссылку на цитируемое сообщение."""
        if self.reply_to and self.reply_to["chat_id"] == cmd["chat_id"]:
            cmd["reply_to"] = self.reply_to["id"]
        return cmd

    # ---------- фото ----------
    def build_image_row(self, bubble, msg, fg, top, show_time):
        mid = msg["id"]
        th = self.image_thumbs.get(mid)
        lbl = ctk.CTkLabel(bubble, text="" if th else "🖼 Загрузка…", image=th, font=self.F(-1), text_color=fg,
                           fg_color="transparent", cursor="hand2")
        lbl.pack(padx=6, pady=(top, 4 if msg.get("text") or show_time else 6))
        lbl.bind("<Button-1>", lambda e, m=mid: self.open_photo(m))
        if th is None:
            self.image_pending.setdefault(mid, []).append(lbl)
            if mid not in self.image_requested:
                self.image_requested.add(mid)
                self.net.send({"cmd": "get_image", "msg_id": mid})
        if msg.get("text"):
            ctk.CTkLabel(bubble, text=msg["text"], wraplength=self.cfg.s("bubble_width"), justify="left", anchor="w",
                         font=self.F(), text_color=fg).pack(anchor="w", padx=12, pady=(0, 0 if show_time else 6))

    def on_image_data(self, mid, blob):
        self.image_requested.discard(mid)
        if not blob:
            return
        try:
            img = Image.open(io.BytesIO(blob)).convert("RGB")
        except Exception:
            return
        k = min(1.0, 320 / max(img.size))                         # превью — не больше 320 px по длинной стороне
        size = (max(1, int(img.width * k)), max(1, int(img.height * k)))
        big = img.resize((min(img.width, int(size[0] * 1.5)), min(img.height, int(size[1] * 1.5))), Image.LANCZOS)
        ci = ctk.CTkImage(light_image=big, dark_image=big, size=size)
        self.image_raw[mid] = blob
        self.image_thumbs[mid] = ci
        for lbl in self.image_pending.pop(mid, []):
            try:
                lbl.configure(image=ci, text="")
            except Exception:
                pass                                              # подпись уже уничтожена (чат перерисовали)
        self.scroll_bottom()

    def open_photo(self, mid):
        raw = self.image_raw.get(mid)
        if not raw:
            return
        try:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            return
        win = ctk.CTkToplevel(self)
        win.title("Фото")
        win.configure(fg_color="#000000")
        s = scale_of(self)
        k = min(1.0, self.winfo_screenwidth() * 0.85 / img.width, self.winfo_screenheight() * 0.78 / img.height)
        size = (max(1, int(img.width * k / s)), max(1, int(img.height * k / s)))
        ci = ctk.CTkImage(light_image=img, dark_image=img, size=size)
        lbl = ctk.CTkLabel(win, text="", image=ci)
        lbl.image = ci
        lbl.pack(padx=8, pady=(8, 4))
        bar = ctk.CTkFrame(win, fg_color="transparent")
        bar.pack(pady=(0, 8))
        ctk.CTkButton(bar, text="💾 Сохранить", width=130, command=lambda: self.save_photo(raw, win)).pack(
            side="left", padx=4)
        ctk.CTkButton(bar, text="Закрыть", width=100, fg_color="#444444", hover_color="#555555",
                      command=win.destroy).pack(side="left", padx=4)
        win.bind("<Escape>", lambda e: win.destroy())
        win.after(150, win.lift)
        win.after(200, win.focus_force)

    def save_photo(self, raw, parent):
        path = filedialog.asksaveasfilename(parent=parent, defaultextension=".jpg", initialfile="photo.jpg",
                                            filetypes=[("JPEG", "*.jpg"), ("Все файлы", "*.*")])
        if path:
            try:
                with open(path, "wb") as f:
                    f.write(raw)
            except OSError as e:
                self.toast(f"Не удалось сохранить: {e}", 4000)

    def send_photo(self, src, caption="", silent=False):
        """src — путь к файлу или картинка PIL. Сжимает до 1600 px и отправляет в открытый чат."""
        if self.current_chat_id is None:
            return False
        try:
            img = Image.open(src) if isinstance(src, str) else src
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, "white")
                bg.paste(rgba, mask=rgba.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            img.thumbnail((1600, 1600), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
        except Exception as e:
            if not silent:
                self.toast(f"Не удалось открыть картинку: {e}", 4000)
            return False
        cmd = self._with_reply({"cmd": "send_image", "chat_id": self.current_chat_id, "text": caption})
        if not self.net.send(cmd, buf.getvalue()):
            self.toast("Нет соединения с сервером")
            return False
        self.cancel_reply()                      # цитата уходит только с первым фото
        return True

    def pick_photos(self):
        if self.current_chat_id is None:
            return
        paths = filedialog.askopenfilenames(
            parent=self, title="Выберите фото",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("Все файлы", "*.*")])
        caption = self.msg_entry.get().strip()            # текст из поля ввода становится подписью к первому фото
        sent = False
        for p in paths:
            if self.send_photo(p, caption if not sent else ""):
                sent = True
        if sent and caption:
            self.msg_entry.delete(0, "end")

    def _on_ctrl_key(self, e):
        """Ctrl+V в любой раскладке: картинка из буфера уходит в чат, текст вставляется в поле, где курсор."""
        if getattr(e, "keycode", None) != 86 or self.screen != "main":
            return None
        if self.section == "chats" and self.current_chat_id is not None and not self.recording:
            if self.paste_image() == "break":
                return "break"
        if (e.keysym or "").lower() != "v":              # русская раскладка: Tk сам текст не вставит
            try:
                w = self.focus_get()
            except KeyError:
                return None
            if isinstance(w, tk.Entry):
                try:
                    text = self.clipboard_get()
                except tk.TclError:
                    return None
                try:
                    w.delete("sel.first", "sel.last")
                except tk.TclError:
                    pass
                w.insert("insert", text)
                return "break"
        return None

    def paste_image(self, event=None):
        """Ctrl+V: если в буфере обмена картинка (скриншот) или файлы-картинки — отправляем их."""
        if self.current_chat_id is None or self.recording:
            return None
        try:
            from PIL import ImageGrab
            clip = ImageGrab.grabclipboard()
        except Exception:
            return None
        items = clip if isinstance(clip, list) else ([clip] if clip is not None else [])
        caption, sent = self.msg_entry.get().strip(), False
        for it in items:
            if isinstance(it, (str, Image.Image)) and self.send_photo(
                    it, caption if not sent else "", silent=not isinstance(it, Image.Image)):
                sent = True
        if sent:
            if caption:
                self.msg_entry.delete(0, "end")
            return "break"
        return None

    def build_voice_row(self, bubble, msg, bg, fg, sub):
        t = self.theme
        row = ctk.CTkFrame(bubble, fg_color="transparent")
        row.pack(padx=12, pady=(10, 0))
        btn = CircleButton(row, bg=bg, text="▶", width=40, height=40, corner_radius=20, fg_color=t["accent"],
                            hover_color=blend(t["accent"], "#000", 0.2), text_color="#ffffff", font=self.F(2))
        btn.pack(side="left")
        col = ctk.CTkFrame(row, fg_color="transparent")
        col.pack(side="left", padx=(10, 0))
        n, rng = 32, random.Random(msg["id"])
        heights = [rng.randint(5, 26) for _ in range(n)]
        cv = tk.Canvas(col, width=n * 5, height=30, bg=bg, highlightthickness=0, bd=0)
        cv.pack()
        bars = [cv.create_rectangle(i * 5, 15 - h / 2, i * 5 + 3, 15 + h / 2, fill=sub, width=0)
                for i, h in enumerate(heights)]
        dur = msg["duration"] or 0
        ctk.CTkLabel(col, text=f"{int(dur // 60)}:{int(dur % 60):02d}", font=self.F(-4), text_color=sub,
                     anchor="w").pack(anchor="w")
        btn.configure(command=lambda: self.play_voice_msg(msg, btn, cv, bars, sub))

    def play_voice_msg(self, msg, btn, cv, bars, sub):
        mid = msg["id"]

        def go():
            self._play_token += 1
            token = self._play_token
            voice.stop_voice()
            if not voice.play_voice(self.voice_cache[mid]):
                return self.toast(voice.INSTALL_HINT)
            start, dur = time.time(), max(0.3, msg["duration"] or 0.3)
            btn.configure(text="⏸")

            def tick():
                if token != self._play_token:
                    return
                try:
                    frac = (time.time() - start) / dur
                    k = int(min(1, frac) * len(bars))
                    for i, b in enumerate(bars):
                        cv.itemconfigure(b, fill=self.theme["accent"] if i < k else sub)
                    if frac < 1:
                        self.after(60, tick)
                    else:
                        btn.configure(text="▶")
                        for b in bars:
                            cv.itemconfigure(b, fill=sub)
                except tk.TclError:
                    pass

            tick()

        if mid in self.voice_cache:
            go()
        else:
            self.pending_play[mid] = go
            self.net.send({"cmd": "get_voice", "msg_id": mid})

    def send_text(self):
        text = self.msg_entry.get().strip()
        if text and self.current_chat_id is not None:
            if self.net.send(self._with_reply({"cmd": "send_msg", "chat_id": self.current_chat_id, "text": text})):
                self.msg_entry.delete(0, "end")
                self.cancel_reply()
            else:
                self.toast("Нет соединения с сервером")

    # ---------- запись голосового ----------
    def toggle_record(self):
        if self.current_chat_id is None:
            return
        if not self.recording:
            if not self.recorder.start():
                return self.toast(self.recorder.error)
            self.recording = True
            self.msg_entry.pack_forget()
            self.attach_btn.pack_forget()
            self.rec_label.pack(side="left", expand=True, fill="x", padx=(8, 0))
            self.rec_cancel.pack(side="right")
            self.mic_btn.configure(fg_color=self.theme["danger"], text_color="#ffffff")
            self._rec_tick()
        else:
            wav, dur = self.recorder.stop()
            self._end_record_ui()
            if dur < 0.6:
                return self.toast("Слишком короткое сообщение")
            cmd = self._with_reply({"cmd": "send_voice", "chat_id": self.current_chat_id, "duration": dur})
            if self.net.send(cmd, wav):
                self.cancel_reply()
            else:
                self.toast("Не удалось отправить")

    def cancel_record(self):
        if self.recording:
            self.recorder.cancel()
            self._end_record_ui()

    def _end_record_ui(self):
        self.recording = False
        self.rec_label.pack_forget()
        self.rec_cancel.pack_forget()
        self.msg_entry.pack(side="left", expand=True, fill="x")
        self.attach_btn.pack(side="right", before=self.msg_entry)
        self.mic_btn.configure(fg_color="transparent", text_color=self.theme["subtext"])

    def _rec_tick(self):
        if not self.recording:
            return
        s = time.time() - self.recorder.start_t
        bars = "▁▂▃▄▅▆▇█"[min(7, int(self.recorder.level * 8))]
        self.rec_label.configure(text=f"●  {int(s // 60)}:{int(s % 60):02d}  {bars}   нажмите микрофон, чтобы отправить")
        self.after(120, self._rec_tick)

    # ================= диалоги: новый чат / группа =================
    def open_new_chat(self, group):
        t = self.theme
        win, box = self.make_window("Новая группа" if group else "Новый чат", 380, 600 if group else 450)
        win.after(150, lambda: win.focus_force())

        picked = {}                      # ник -> галочка (только для новой группы)

        def field(ph):
            e = ctk.CTkEntry(box, placeholder_text=ph, width=320, height=42, text_color=t["text"],
                             placeholder_text_color=t["subtext"], font=self.F(), **self.fkw())
            e.pack(pady=8)
            return e

        ctk.CTkLabel(box, text="Новая группа" if group else "Написать пользователю", font=self.F(2, True),
                     text_color=t["text"]).pack(pady=(18, 6))
        if group:
            title = field("Название группы")
            ctk.CTkLabel(box, text="Выберите участников из ваших чатов", font=self.F(-1), text_color=t["subtext"],
                         anchor="w").pack(anchor="w", padx=30, pady=(6, 0))
            lst = ctk.CTkScrollableFrame(box, width=300, height=210, fg_color=t["input"], corner_radius=10)
            lst.pack(pady=(4, 4))
            people = sorted((c for c in self.chats if c.get("kind") != "group" and c.get("peer")),
                            key=lambda c: c.get("last_ts", 0), reverse=True)
            for c in people:
                var = tk.BooleanVar(value=False)
                picked[c["peer"]] = var
                ctk.CTkCheckBox(lst, text=f"{c['title']}   @{c['peer']}", variable=var, font=self.F(),
                                text_color=t["text"], fg_color=t["accent"], hover_color=t["accent"],
                                border_color=t["subtext"], checkmark_color="#ffffff").pack(anchor="w", padx=8, pady=5)
            if not people:
                ctk.CTkLabel(lst, text="Пока нет личных чатов — впишите ники ниже", font=self.F(-1),
                             text_color=t["subtext"]).pack(pady=20)
            members = field("Другие ники через запятую (по желанию)")
        else:
            user = field("Ник или имя пользователя")
            # подсказки: пока вводите ник, ниже появляются подходящие люди
            sugg = ctk.CTkFrame(box, fg_color="transparent", width=320, height=196)
            sugg.pack(pady=(0, 2))
            sugg.pack_propagate(False)
            self._sugg = {"win": win, "frame": sugg, "entry": user, "q": "", "job": None, "users": []}
            ctk.CTkLabel(sugg, text="Начните вводить ник — подскажу, кто это", font=self.F(-1),
                         text_color=t["subtext"]).pack(pady=60)
            user.bind("<KeyRelease>", lambda e: self._sugg_typed())
            user.focus_set()

        def ok():
            if not group:                                # у группы поля «ник» нет — раньше тут падало с NameError
                typed = user.get().strip().lstrip("@").lower()
                if self._sugg and self._sugg["users"] and self._sugg.get("users_q", "").lower() == typed:
                    names = [u["username"] for u in self._sugg["users"]]
                    if typed not in [n.lower() for n in names]:
                        user.delete(0, "end")
                        user.insert(0, names[0])         # Enter выбирает первого из подсказок
            if group:
                names = [p for p, v in picked.items() if v.get()]
                for m in members.get().split(","):
                    m = m.strip().lstrip("@")
                    if m and m.lower() not in [n.lower() for n in names]:
                        names.append(m)
                self.net.send({"cmd": "create_group", "title": title.get().strip(), "members": names})
            else:
                self.net.send({"cmd": "open_private", "user": user.get().strip().lstrip("@")})
            win.destroy()

        self._sugg_ok = ok

        ctk.CTkButton(box, text="Создать" if group else "Открыть чат", width=320, height=42, fg_color=t["accent"],
                      text_color="#ffffff", font=self.F(0, True), command=ok,
                      border_width=1 if t.glass else 0, border_color=t.edge(t["accent"])).pack(pady=10)
        win.bind("<Return>", lambda e: ok())

    def _sugg_typed(self):
        sg = getattr(self, "_sugg", None)
        if not sg or not sg["win"].winfo_exists():
            return
        if sg["job"]:
            self.after_cancel(sg["job"])
        q = sg["entry"].get().strip().lstrip("@")
        sg["q"] = q
        if not q:
            sg["job"] = None
            return self.show_found({"q": "", "users": []})
        sg["job"] = self.after(180, lambda: self.net.send({"cmd": "search_users", "q": q}))

    def _hl_line(self, parent, text, q, font, color, prefix=""):
        """Строка, где найденная часть выделена цветом и жирным."""
        t = self.theme
        line = ctk.CTkFrame(parent, fg_color="transparent")
        k = text.lower().find(q.lower()) if q else -1
        parts = [(prefix + text, False)] if k < 0 else [(prefix + text[:k], False), (text[k:k + len(q)], True),
                                                         (text[k + len(q):], False)]
        for s_, hit in parts:
            if s_:
                ctk.CTkLabel(line, text=s_, font=(font[0], font[1], "bold") if hit else font,
                             text_color=t["accent"] if hit else color, corner_radius=0, height=18,
                             padx=0, anchor="w").pack(side="left")
        return line

    def show_found(self, obj):
        sg = getattr(self, "_sugg", None)
        if not sg or not sg["win"].winfo_exists():
            return
        q = sg["entry"].get().strip().lstrip("@")
        if obj.get("q", "") != q:
            return                                   # ответ на уже устаревший запрос
        t = self.theme
        fr = sg["frame"]
        for w in fr.winfo_children():
            w.destroy()
        users = obj.get("users", [])[:4]
        sg["users"] = users
        sg["users_q"] = q
        if not q:
            return ctk.CTkLabel(fr, text="Начните вводить ник — подскажу, кто это", font=self.F(-1),
                                text_color=t["subtext"]).pack(pady=60)
        if not users:
            return ctk.CTkLabel(fr, text="Такого пользователя нет", font=self.F(-1), text_color=t["subtext"]).pack(pady=60)

        def pick(u):
            sg["entry"].delete(0, "end")
            sg["entry"].insert(0, u["username"])
            self._sugg_ok()

        for u in users:
            row = ctk.CTkFrame(fr, fg_color="transparent", corner_radius=10, height=46, cursor="hand2")
            row.pack(fill="x", pady=1)
            row.pack_propagate(False)
            self.avatar(row, u["display_name"], 36, u.get("online", False), user=u["username"]).pack(side="left", padx=(6, 8))
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="y", pady=4)
            nrow = ctk.CTkFrame(col, fg_color="transparent")
            nrow.pack(anchor="w")
            self._hl_line(nrow, u["display_name"], q, self.F(0), t["text"]).pack(side="left")
            if u.get("badge"):
                self.owner_badge(nrow, u["badge"], small=True).pack(side="left", padx=(6, 0))
            sub = "@" + u["username"] + (" · " + u["status"] if u.get("status") else "")
            self._hl_line(col, sub, "@" + q, self.F(-2), t["subtext"]).pack(anchor="w")
            bind_tree(row, "<Button-1>", lambda e, u=u: pick(u))
            bind_tree(row, "<Enter>", lambda e, r=row: r.configure(fg_color=t["hover"]))
            bind_tree(row, "<Leave>", lambda e, r=row: r.configure(fg_color="transparent"))

    # ================= карточка контакта =================
    def close_info_panel(self):
        p = getattr(self, "info_panel", None)
        self.info_panel, self.info_for = None, None
        if p is not None:
            try:
                p.destroy()
            except Exception:
                pass

    def open_contact(self, _e=None):
        """Профиль собеседника — панель справа в окне чата (как в Telegram), а не отдельное окно."""
        chat = self.chat_by_id(self.current_chat_id)
        if not chat:
            return
        if chat["kind"] == "group":
            return self.open_group_info()
        if getattr(self, "info_panel", None) is not None and self.info_for == chat["id"]:
            return self.close_info_panel()                    # повторный клик закрывает панель
        self.close_info_panel()
        t = self.theme
        panel = ctk.CTkFrame(self.chat_view.master, width=340, fg_color=t["sidebar"], corner_radius=0)
        try:
            panel.pack(side="right", fill="y", before=self.chat_view)
        except tk.TclError:
            panel.pack(side="right", fill="y")
        panel.pack_propagate(False)
        self.info_panel, self.info_for = panel, chat["id"]
        ctk.CTkFrame(panel, width=1, fg_color=t["divider"], corner_radius=0).pack(side="left", fill="y")
        inner = ctk.CTkFrame(panel, fg_color="transparent")
        inner.pack(side="left", expand=True, fill="both")
        head = ctk.CTkFrame(inner, height=64, fg_color=t["panel"], corner_radius=0)
        head.pack(fill="x")
        head.pack_propagate(False)
        ctk.CTkLabel(head, text="Информация", font=self.F(2, True), text_color=t["text"]).pack(side="left", padx=16)
        CircleButton(head, bg=t["panel"], text="✕", width=34, height=34, corner_radius=17, fg_color="transparent",
                     hover_color=t["hover"], text_color=t["subtext"], font=self.F(),
                     command=self.close_info_panel).pack(side="right", padx=12)
        ctk.CTkFrame(inner, height=1, fg_color=t["divider"], corner_radius=0).pack(fill="x")
        box = ctk.CTkScrollableFrame(inner, fg_color="transparent")
        box.pack(expand=True, fill="both", padx=4, pady=4)
        self.avatar(box, chat["title"], 96, chat.get("online", False), user=chat.get("peer")).pack(pady=(20, 8))
        ctk.CTkLabel(box, text=chat["title"] + self.star(chat.get("peer")), font=self.F(5, True),
                     text_color=t["text"]).pack()
        if self.has_premium(chat.get("peer")):
            self.premium_plate(box, chat.get("peer"))
        if chat.get("peer_badge"):
            self.owner_badge(box, chat["peer_badge"]).pack(pady=(4, 0))
        ctk.CTkLabel(box, text="@" + (chat.get("peer") or "") + "  ·  " + ("в сети" if chat.get("online") else "не в сети"),
                     font=self.F(-1), text_color=t["accent"] if chat.get("online") else t["subtext"]).pack(pady=(2, 0))
        if chat.get("peer_status"):
            ctk.CTkLabel(box, text=chat["peer_status"], font=self.F(), text_color=t["text"], wraplength=270).pack(pady=(8, 0))
        ctk.CTkButton(box, text="📞  Позвонить", width=260, height=42, fg_color=t["accent"], text_color="#ffffff",
                      font=self.F(0, True), command=self.start_call).pack(pady=(22, 8))
        ctk.CTkButton(box, text="🖼  Обои этого чата", width=260, height=42, fg_color=t["input"], text_color=t["text"],
                      hover_color=t["hover"], font=self.F(0, True),
                      command=lambda: self.open_wallpaper(chat["id"])).pack(pady=4)
        ctk.CTkLabel(box, text="🎁 NFT-подарки", font=self.F(2, True), text_color=t["text"]).pack(pady=(14, 4))
        self.build_gift_section(box, chat["peer"], columns=2)

    # ================= обои =================
    WP_COLORS = [("Ночь", "#0b1020"), ("Графит", "#16181d"), ("Синий", "#13294b"), ("Океан", "#0e3a52"),
                 ("Лес", "#10291f"), ("Мята", "#0f3d36"), ("Бордо", "#3a1424"), ("Сирень", "#2b1d4a"),
                 ("Закат", "#5a2a3a"), ("Песок", "#d9cfb8"), ("Небо", "#cfe3f7"), ("Белый", "#f4f5f8")]

    def wp_color(self, cid):
        wp = self.cfg.get("wallpapers") or {}
        return (wp.get("chats") or {}).get(str(cid)) or wp.get("all") or None

    def wp_spec(self, cid):
        """('color', '#rrggbb') / ('img', путь) / None."""
        v = self.wp_color(cid)
        if not v:
            return None
        if v.startswith("img:"):
            return ("img", v[4:]) if os.path.isfile(v[4:]) else None
        return ("color", v)

    def apply_wallpaper(self):
        spec = self.wp_spec(self.current_chat_id)
        try:
            self.messages_box.configure(fg_color=spec[1] if spec and spec[0] == "color" else self.theme["bg"])
        except Exception:
            pass

    # ---- обои-картинка: каждая строка — отдельный Canvas с «куском» картинки, пузырь рисуется поверх ----
    def _wp_ready(self):
        spec = self.wp_spec(self.current_chat_id)
        if not spec or spec[0] != "img" or self._wp_broken:
            return False
        try:
            cv = self.messages_box._parent_canvas
            W, Vh = cv.winfo_width(), cv.winfo_height()
            if W < 120 or Vh < 120:
                return False                                    # окно ещё не показано; перерисуем по <Configure>
            key = (spec[1], W, Vh)
            if self._wp_key != key or self._wp_tile is None:
                img = Image.open(spec[1]).convert("RGB")
                k = max(W / img.width, Vh / img.height)
                img = img.resize((max(W, int(img.width * k)), max(Vh, int(img.height * k))), Image.LANCZOS)
                left = (img.width - W) // 2
                img = img.crop((left, 0, left + W, img.height))
                img = Image.blend(img, Image.new("RGB", img.size, (0, 0, 0)), 0.35)       # чуть темнее — текст читается
                flip = getattr(Image, "Transpose", Image).FLIP_TOP_BOTTOM
                tile = Image.new("RGB", (W, img.height * 2))
                tile.paste(img, (0, 0))
                tile.paste(img.transpose(flip), (0, img.height))                           # зеркальный стык — без шва
                self._wp_tile, self._wp_key = tile, key
            self._wp_W = W
            return True
        except Exception as e:
            print("Не удалось подготовить обои:", e)
            return False

    def _wp_slice(self, y, h):
        T = self._wp_tile
        out = Image.new("RGB", (T.width, h))
        y %= T.height
        done = 0
        while done < h:
            part = min(h - done, T.height - y)
            out.paste(T.crop((0, y, T.width, y + part)), (0, done))
            done += part
            y = 0
        return out

    @staticmethod
    def _rr_points(x0, y0, x1, y1, r):
        return [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
                x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]

    def _wp_canvas(self, h=10):
        cv = tk.Canvas(self.messages_box, width=self._wp_W, height=h, highlightthickness=0, bd=0,
                       bg=self.theme["bg"])
        cv.pack(fill="x")
        return cv

    def _wp_bg(self, cv, y0, h):
        photo = ImageTk.PhotoImage(self._wp_slice(y0, h))
        cv._wp_photo = photo                                     # держим ссылку, иначе картинка пропадёт
        cv.create_image(0, 0, anchor="nw", image=photo)

    def _wp_add(self, msg):
        t = self.theme
        if not self._wp_bulk and self._wp_filler is not None:
            self._wp_filler.destroy()
            self._wp_filler = None
        day = day_label(msg["ts"])
        if day != self._last_day:
            self._last_day = day
            self._wp_chip(day)
        if msg["kind"] == "system":
            self._wp_chip(msg["text"])
        else:
            self._wp_bubble(msg)
        if not self._wp_bulk:
            self._wp_fill_rest()

    def _wp_chip(self, text):
        t = self.theme
        W, vg = self._wp_W, 4 if self.cfg.s("compact") else 7
        cv = self._wp_canvas()
        tid = cv.create_text(0, 0, text=text, font=self.F(-2), fill=t["subtext"])
        bb = cv.bbox(tid)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        ch = th + 10
        rh = ch + 2 * vg
        cv.delete("all")
        cv.configure(height=rh)
        self._wp_bg(cv, self._wp_y, rh)
        cv.create_polygon(self._rr_points(W / 2 - tw / 2 - 12, vg, W / 2 + tw / 2 + 12, vg + ch, ch / 2), smooth=True,
                          fill=self.chip_bg(), outline="")
        cv.create_text(W / 2, vg + ch / 2, text=text, font=self.F(-2), fill=t["subtext"])
        self._wp_y += rh

    def _wp_bubble(self, msg):
        t = self.theme
        mine = (msg["sender"] or "").lower() == (self.username or "").lower()
        chat = self.chat_by_id(msg["chat_id"])
        bg = t["bubble_out"] if mine else t["bubble_in"]
        fg = t["text_out"] if mine else t["text"]
        sub = blend(fg, bg, 0.45)
        cv = self._wp_canvas()
        inner = ctk.CTkFrame(cv, fg_color=bg, corner_radius=0)
        self.fill_bubble(inner, msg, mine, chat, bg, fg, sub)
        cv._wp = {"inner": inner, "mine": mine, "bg": bg, "y0": self._wp_y, "iw": 0, "ih": 0, "rh": 0}
        self._wp_paint(cv)
        self._wp_y += cv._wp["rh"]
        inner.bind("<Configure>", lambda e, c=cv: self._wp_inner_cfg(c))
        cv.bind("<Button-3>", lambda e, m=msg: self.msg_menu(e, m))

    def _wp_paint(self, cv):
        d, t = cv._wp, self.theme
        inner, W = d["inner"], self._wp_W
        inner.update_idletasks()
        iw, ih = inner.winfo_reqwidth(), inner.winfo_reqheight()
        r = t["radius"]
        pad = max(3, int(r * 0.3))
        vg = 1 if self.cfg.s("compact") else 3
        bw, bh = iw + 2 * pad, ih + 2 * pad
        rh = bh + 2 * vg
        x0 = W - 14 - bw if d["mine"] else 14
        cv.delete("all")
        cv.configure(height=rh)
        self._wp_bg(cv, d["y0"], rh)
        cv.create_polygon(self._rr_points(x0, vg, x0 + bw, vg + bh, r), smooth=True, fill=d["bg"],
                          outline=t.edge(d["bg"]) if t.glass else d["bg"])
        cv.create_window(x0 + pad, vg + pad, anchor="nw", window=inner)
        d.update(iw=iw, ih=ih, ih0=d.get("ih0", ih), rh=rh)

    def _wp_inner_cfg(self, cv):
        """Пузырь поменял размер (пришло фото, обновилось время голосового)."""
        if self._wp_bulk or not self._wp_on:
            return
        d = cv._wp
        iw, ih = d["inner"].winfo_reqwidth(), d["inner"].winfo_reqheight()
        if abs(ih - d["ih"]) > 2:                      # изменилась высота — «куски» картинки у нижних строк съехали
            self._wp_schedule_render()
        elif abs(iw - d["iw"]) > 2:
            self._wp_paint(cv)

    def _wp_schedule_render(self):
        if self._wp_job:
            self.after_cancel(self._wp_job)
        self._wp_job = self.after(150, self._wp_do_render)

    def _wp_do_render(self):
        self._wp_job = None
        if self.screen == "main" and self.current_chat_id is not None:        # скрытую ленту render_chat отложит сам
            self.render_chat()

    def _wp_fill_rest(self):
        """Подложка под последним сообщением, если переписка короче окна — чтобы картинка шла до самого низа."""
        if self._wp_filler is not None:
            self._wp_filler.destroy()
            self._wp_filler = None
        need = self.messages_box._parent_canvas.winfo_height() - self._wp_y - 3
        if need > 2:
            cv = self._wp_canvas(need)
            self._wp_bg(cv, self._wp_y, need)
            self._wp_filler = cv

    def _on_msgs_resize(self, e):
        """Размер ленты изменился: при обоях-картинке перерисовываем переписку под новый размер."""
        if self.current_chat_id is None:
            return
        spec = self.wp_spec(self.current_chat_id)
        if spec and spec[0] == "img" and not self._wp_broken:
            if not self._wp_on or self._wp_key is None or self._wp_key[1:] != (e.width, e.height):
                self._wp_schedule_render()

    def open_wallpaper(self, cid):
        """Обои одного чата — небольшое окно из карточки контакта. Общие обои выбираются прямо в настройках."""
        win, box = self.make_window("Обои чата", 400, 540)
        win.after(150, lambda: win.focus_force())
        self.build_wallpaper_picker(box, cid, win)

    def build_wallpaper_picker(self, box, cid, parent):
        """Выбор фона переписки: для одного чата (cid) или для всех (cid=None)."""
        t = self.theme
        ctk.CTkLabel(box, text="Обои этого чата" if cid else "Обои для всех чатов", font=self.F(2, True),
                     text_color=t["text"]).pack(pady=(16, 6))

        def set_color(c):
            wp = dict(self.cfg.get("wallpapers") or {})
            chats = dict(wp.get("chats") or {})
            if cid is None:
                wp.pop("all", None)
                if c:
                    wp["all"] = c
            else:
                chats.pop(str(cid), None)
                if c:
                    chats[str(cid)] = c
            wp["chats"] = chats
            self.cfg.set("wallpapers", wp)
            self.cfg.save()
            self._wp_broken = False
            self._wp_key = None
            if self.current_chat_id is not None:
                self.render_chat()                  # если лента скрыта, перерисуется при возврате в «Чаты»
            if cid is None:
                self.toast("Обои применены")

        def pick_image():
            f = filedialog.askopenfilename(parent=parent, title="Картинка для обоев",
                                           filetypes=[("Картинки", "*.png *.jpg *.jpeg *.webp *.bmp *.gif")])
            if not f:
                return
            try:
                im = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
                im.thumbnail((1800, 1800), Image.LANCZOS)
                folder = os.path.join(os.path.dirname(os.path.abspath(self.cfg.path)), "wallpapers")
                os.makedirs(folder, exist_ok=True)
                path = os.path.join(folder, f"{'chat_' + str(cid) if cid else 'all'}_{int(time.time())}.jpg")
                im.save(path, "JPEG", quality=86)
            except Exception as e:
                return self.toast(f"Не удалось открыть картинку: {e}")
            set_color("img:" + path)

        def custom():
            res = colorchooser.askcolor(parent=parent, title="Цвет фона переписки")
            if res and res[1]:
                set_color(res[1])

        grid = ctk.CTkFrame(box, fg_color="transparent")
        grid.pack(pady=6)

        def dark_text(hexc):
            r, g, b = (int(hexc[i:i + 2], 16) for i in (1, 3, 5))
            return (0.299 * r + 0.587 * g + 0.114 * b) > 150

        for i, (name, hexc) in enumerate(self.WP_COLORS):
            ctk.CTkButton(grid, text=name, width=104, height=58, corner_radius=12, fg_color=hexc, hover_color=hexc,
                          text_color="#1b1b1b" if dark_text(hexc) else "#ffffff", border_width=1, border_color=t["divider"],
                          font=self.F(-1, True), command=lambda c=hexc: set_color(c)).grid(row=i // 3, column=i % 3, padx=4, pady=4)
        ctk.CTkButton(box, text="🖼  Своя картинка…", width=330, height=40, fg_color=t["accent"], text_color="#ffffff",
                      font=self.F(0, True), command=pick_image).pack(pady=(10, 4))
        ctk.CTkButton(box, text="🎨  Свой цвет…", width=330, height=40, fg_color=t["input"], text_color=t["text"],
                      hover_color=t["hover"], font=self.F(0, True), command=custom).pack(pady=4)
        ctk.CTkButton(box, text="Сбросить", width=330, height=40, fg_color=t["input"], text_color=t["text"],
                      hover_color=t["hover"], command=lambda: set_color(None)).pack(pady=4)
        ctk.CTkLabel(box, text="Картинка слегка затемняется, чтобы текст читался. Файл копируется\nв папку wallpapers рядом с config.json.",
                     font=self.F(-3), text_color=t["subtext"], justify="center").pack(pady=(6, 0))

    # ================= панель владельца / админа =================
    def open_admin_panel(self):
        if not self.is_staff:
            return
        if self.admin_win is not None and self.admin_win.winfo_exists():
            self.admin_win.destroy()
        owner = self.badge == "owner"
        t = self.theme
        win, box = self.make_window("Панель владельца" if owner else "Панель админа", 540, 700 if owner else 580)
        self.admin_win, self.admin_box = win, box
        win.after(150, lambda: win.focus_force())
        head = ctk.CTkFrame(box, fg_color="transparent")
        head.pack(pady=(16, 0))
        ctk.CTkLabel(head, text="Панель владельца" if owner else "Панель админа", font=self.F(4, True),
                     text_color=t["text"]).pack(side="left")
        self.owner_badge(head, self.badge).pack(side="left", padx=(8, 0))
        self.admin_stats = ctk.CTkLabel(box, text="Загрузка…", font=self.F(-2), text_color=t["subtext"],
                                        justify="center", wraplength=420)
        self.admin_stats.pack(pady=(4, 8))

        if owner:                                                 # рассылка — только владельцу
            ctk.CTkLabel(box, text="📢 Объявление всем, кто в сети", font=self.F(-1, True), text_color=t["text"],
                         anchor="w").pack(fill="x", padx=18)
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=16, pady=(4, 10))
            ann = ctk.CTkEntry(row, placeholder_text="Текст объявления", height=38, text_color=t["text"],
                               placeholder_text_color=t["subtext"], font=self.F(), **self.fkw())
            ann.pack(side="left", expand=True, fill="x")

            def send_ann():
                text = ann.get().strip()
                if text and self.net.send({"cmd": "admin_broadcast", "text": text}):
                    ann.delete(0, "end")

            ann.bind("<Return>", lambda e: send_ann())
            ctk.CTkButton(row, text="Отправить", width=100, height=38, fg_color=t["accent"], text_color="#ffffff",
                          font=self.F(-1, True), command=send_ann).pack(side="left", padx=(8, 0))

        if owner:
            tools = ctk.CTkFrame(box, fg_color="transparent")
            tools.pack(fill="x", padx=16, pady=(0, 10))
            self.admin_reg_btn = ctk.CTkButton(
                tools, text="🔓 Регистрация: открыта", height=34, fg_color=blend(t["accent"], t["bg"], 0.35),
                text_color=t["text"], font=self.F(-1, True),
                command=lambda: self.net.send({"cmd": "admin_set_reg",
                                               "closed": not (self.admin_data or {}).get("reg_closed")}))
            self.admin_reg_btn.pack(side="left", expand=True, fill="x")
            ctk.CTkButton(tools, text="📜 Журнал", width=110, height=34, fg_color=blend(t["accent"], t["bg"], 0.35),
                          text_color=t["text"], font=self.F(-1, True),
                          command=lambda: self.net.send({"cmd": "admin_log"})).pack(side="left", padx=(8, 0))
        self.admin_filter = ctk.CTkEntry(box, placeholder_text="Поиск по нику или имени", height=36,
                                         text_color=t["text"], placeholder_text_color=t["subtext"], font=self.F(),
                                         **self.fkw())
        self.admin_filter.pack(fill="x", padx=16, pady=(0, 6))
        self.admin_filter.bind("<KeyRelease>", lambda e: self.debounce("admin", 150, self.fill_admin_rows))
        self.admin_list = ctk.CTkScrollableFrame(box, fg_color="transparent")
        self.admin_list.pack(expand=True, fill="both", padx=8, pady=(0, 10))
        self.admin_data = None
        self.fill_admin_rows()
        self.net.send({"cmd": "admin_users"})

    def on_admin_users(self, obj):
        self.admin_data = obj
        if self.admin_win is not None and self.admin_win.winfo_exists():
            st = obj.get("stats", {})
            self.admin_stats.configure(
                text=f"Пользователей: {st.get('users', 0)} · админов: {st.get('admins', 0)} · заблокировано: "
                     f"{st.get('banned', 0)}\nЛичных чатов: {st.get('chats', 0)} · групп: {st.get('groups', 0)} · "
                     f"сообщений: {st.get('messages', 0)}")
            if self.admin_reg_btn is not None and self.admin_reg_btn.winfo_exists():
                closed = bool(obj.get("reg_closed"))
                self.admin_reg_btn.configure(text="🔒 Регистрация закрыта — открыть" if closed
                                             else "🔓 Регистрация открыта — закрыть")
            self.fill_admin_rows()

    def fill_admin_rows(self):
        if self.admin_list is None or not self.admin_list.winfo_exists():
            return
        t = self.theme
        for w in self.admin_list.winfo_children():
            w.destroy()
        if not self.admin_data:
            ctk.CTkLabel(self.admin_list, text="Загрузка…", text_color=t["subtext"], font=self.F(-1)).pack(pady=20)
            return
        q = (self.admin_filter.get() if self.admin_filter else "").strip().lstrip("@").lower()
        shown = [u for u in self.admin_data.get("users", [])
                 if not q or q in u["username"].lower() or q in (u["display_name"] or "").lower()]
        if not shown:
            ctk.CTkLabel(self.admin_list, text="Никого не найдено", text_color=t["subtext"], font=self.F(-1)).pack(pady=20)
        for u in shown:
            me = u["username"].lower() == (self.username or "").lower()
            r = ctk.CTkFrame(self.admin_list, fg_color="transparent")
            r.pack(fill="x", pady=2)
            self.avatar(r, u["display_name"], 34, u.get("online", False), user=u["username"]).pack(side="left", padx=(6, 8))
            col = ctk.CTkFrame(r, fg_color="transparent")
            col.pack(side="left")
            nrow = ctk.CTkFrame(col, fg_color="transparent")
            nrow.pack(anchor="w")
            ctk.CTkLabel(nrow, text=(u["display_name"] or u["username"])[:20] + ("  (вы)" if me else ""),
                         font=self.F(-1, True), text_color=t["danger"] if u["banned"] else t["text"]).pack(side="left")
            if u.get("badge"):
                self.owner_badge(nrow, u["badge"], small=True).pack(side="left", padx=(6, 0))
            extra = ("  ·  заблокирован" if u["banned"] else
                     (f"  ·  мут {u['muted_left']} мин" if u.get("muted_left") else ("  ·  в сети" if u.get("online") else "")))
            ctk.CTkLabel(col, text="@" + u["username"] + extra, font=self.F(-3), text_color=t["subtext"],
                         anchor="w").pack(anchor="w")
            if self.badge != "owner" and (me or u.get("badge") == "owner"):
                continue                          # у владельца кнопка есть везде: подарить можно и себе
            btn = ctk.CTkButton(r, text="⋯", width=40, height=28, font=self.F(2, True), text_color=t["text"],
                                fg_color=blend(t["accent"], t["bg"], 0.4), hover_color=t["accent"])
            btn.pack(side="right", padx=(4, 6))
            btn.configure(command=lambda u=u, b=btn: self.admin_user_menu(u, b))

    def admin_user_menu(self, u, anchor):
        """Меню действий над пользователем. Что показывать — решает роль; окончательно права проверяет сервер."""
        from tkinter import messagebox
        t = self.theme
        owner = self.badge == "owner"
        name = "@" + u["username"]
        send = lambda cmd, **kw: self.net.send({"cmd": cmd, "user": u["username"], **kw})

        def ask(text, cmd, **kw):
            if messagebox.askyesno("Подтверждение", text, parent=self.admin_win):
                send(cmd, **kw)

        m = tk.Menu(self, tearoff=0, bg=t["sidebar"], fg=t["text"], activebackground=t["accent"],
                    activeforeground="#ffffff", bd=0, font=self.F(-1))
        def popup():
            try:
                m.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())
            finally:
                m.grab_release()

        if owner:
            on = self.has_premium(u["username"])
            m.add_command(label="Снять Premium" if on else "⭐ Выдать Premium",
                          command=lambda: send("admin_premium", on=not on))
        if owner and not u["banned"]:                                # выдача подарков — только владелец
            gifts = tk.Menu(m, tearoff=0, bg=t["sidebar"], fg=t["text"], activebackground=t["accent"],
                            activeforeground="#ffffff", font=self.F(-1))
            for key, (title, rarity) in GIFT_CATALOG.items():
                gifts.add_command(label=f"{title} · {RARITIES[rarity][0]}",
                                  command=lambda key=key: send("admin_gift", gift=key))
            m.add_cascade(label="🎁 Выдать подарок", menu=gifts)
        if u["username"].lower() == (self.username or "").lower() or u.get("badge") == "owner":
            return popup()                                           # над собой и владельцем — только подарки
        if owner or not u.get("badge"):                              # админ — только над обычными пользователями
            for label, mins in (("🔇 Мут на 10 минут", 10), ("🔇 Мут на 1 час", 60), ("🔇 Мут на 1 день", 1440)):
                m.add_command(label=label, command=lambda mins=mins: send("admin_mute", minutes=mins))
            if u.get("muted_left"):
                m.add_command(label="🔈 Снять мут", command=lambda: send("admin_mute", minutes=0))
            m.add_separator()
            if u["banned"]:
                m.add_command(label="✅ Разблокировать", command=lambda: send("admin_ban", ban=False))
            else:
                m.add_command(label="⛔ Заблокировать", foreground=t["danger"],
                              command=lambda: ask(f"Заблокировать {name}? Он сразу отключится.", "admin_ban", ban=True))
        if owner:
            m.add_separator()
            if not u["banned"]:
                is_adm = u.get("badge") == "admin"
                m.add_command(label="Снять значок «А»" if is_adm else "Сделать админом («А»)",
                              command=lambda: send("admin_set_admin", admin=not is_adm))
            m.add_command(label="🔑 Сбросить пароль…",
                          command=lambda: ask(f"Сбросить пароль {name}? Он будет отключён, а новый пароль покажется вам.",
                                              "admin_reset_pass"))
            m.add_command(label="🗑 Удалить аккаунт…", foreground=t["danger"],
                          command=lambda: ask(f"Удалить {name} навсегда вместе с сообщениями и личными чатами?",
                                              "admin_delete_user"))
        popup()

    def show_new_password(self, obj):
        t = self.theme
        win, box = self.make_window("Новый пароль", 400, 290)
        win.after(150, lambda: win.focus_force())
        ctk.CTkLabel(box, text="🔑 Пароль сброшен", font=self.F(4, True), text_color=t["text"]).pack(pady=(22, 2))
        ctk.CTkLabel(box, text=f"Новый пароль для @{obj.get('user', '')}", font=self.F(-1),
                     text_color=t["subtext"]).pack()
        pw = ctk.CTkEntry(box, height=44, justify="center", font=self.F(4, True), text_color=t["text"], **self.fkw())
        pw.insert(0, obj.get("password", ""))
        pw.configure(state="readonly")
        pw.pack(fill="x", padx=30, pady=(14, 8))
        ctk.CTkButton(box, text="Скопировать", height=38, fg_color=t["accent"], text_color="#ffffff",
                      font=self.F(-1, True),
                      command=lambda: (self.clipboard_clear(), self.clipboard_append(obj.get("password", "")),
                                       self.toast("Скопировано"))).pack(fill="x", padx=30)
        ctk.CTkLabel(box, text="Пароль виден только сейчас и нигде не сохраняется. Передайте его человеку — пусть сразу "
                               "сменит в Настройки → Профиль.", font=self.F(-2), text_color=t["subtext"],
                     wraplength=330, justify="center").pack(pady=12)

    def show_admin_log(self, obj):
        t = self.theme
        win, box = self.make_window("Журнал действий", 600, 560)
        win.after(150, lambda: win.focus_force())
        ctk.CTkLabel(box, text="📜 Журнал действий", font=self.F(4, True), text_color=t["text"]).pack(pady=(16, 0))
        ctk.CTkLabel(box, text="Последние 100 действий владельца и админов", font=self.F(-2),
                     text_color=t["subtext"]).pack(pady=(0, 8))
        lst = ctk.CTkScrollableFrame(box, fg_color="transparent")
        lst.pack(expand=True, fill="both", padx=8, pady=(0, 10))
        entries = obj.get("entries", [])
        if not entries:
            ctk.CTkLabel(lst, text="Пока пусто", text_color=t["subtext"], font=self.F(-1)).pack(pady=20)
        for e in entries:
            when = time.strftime("%d.%m %H:%M", time.localtime(e["ts"]))
            line = f"@{e['actor']} {e['action']}" + (f" @{e['target']}" if e.get("target") else "") + \
                   (f" — {e['details']}" if e.get("details") else "")
            row = ctk.CTkFrame(lst, fg_color="transparent")
            row.pack(fill="x", pady=1)
            ctk.CTkLabel(row, text=when, font=self.F(-3), text_color=t["subtext"], width=78, anchor="w").pack(side="left", padx=(6, 4))
            ctk.CTkLabel(row, text=line, font=self.F(-2), text_color=t["text"], anchor="w", justify="left",
                         wraplength=450).pack(side="left", fill="x")

    def show_announcement(self, obj):
        t = self.theme
        win, box = self.make_window("Объявление", 400, 240)
        win.after(150, lambda: win.focus_force())
        ctk.CTkLabel(box, text="📢 Объявление", font=self.F(4, True), text_color=t["text"]).pack(pady=(22, 2))
        if obj.get("from"):
            ctk.CTkLabel(box, text=f"от {obj['from']}", font=self.F(-2), text_color=t["subtext"]).pack()
        ctk.CTkLabel(box, text=obj.get("text", ""), font=self.F(), text_color=t["text"], wraplength=340,
                     justify="center").pack(expand=True, padx=20, pady=10)
        ctk.CTkButton(box, text="Понятно", height=38, fg_color=t["accent"], text_color="#ffffff",
                      font=self.F(-1, True), command=win.destroy).pack(pady=(0, 18))

    # ================= управление группой =================
    def open_group_info(self):
        chat = self.chat_by_id(self.current_chat_id)
        if not chat or chat["kind"] != "group":
            return
        if self.group_win is not None and self.group_win.winfo_exists():
            self.group_win.destroy()
        win, box = self.make_window(chat["title"], 400, 580)
        self.group_win, self.group_box, self.group_chat_id = win, box, chat["id"]
        self.build_group_info(None)
        self.net.send({"cmd": "members", "chat_id": chat["id"]})

    def build_group_info(self, members):
        win, t = self.group_win, self.theme
        chat = self.chat_by_id(self.group_chat_id)
        if win is None or not win.winfo_exists() or not chat:
            return
        box = self.group_box
        for w in box.winfo_children():
            w.destroy()
        is_owner = chat.get("owner_id") == self.user_id
        ctk.CTkLabel(box, text=chat["title"], font=self.F(4, True), text_color=t["text"]).pack(pady=(18, 0))
        ctk.CTkLabel(box, text=f"{chat['members_count']} участников", font=self.F(-2),
                     text_color=t["subtext"]).pack(pady=(0, 10))

        add_row = ctk.CTkFrame(box, fg_color="transparent")
        add_row.pack(fill="x", padx=16)
        entry = ctk.CTkEntry(add_row, placeholder_text="Ники через запятую", height=40, text_color=t["text"],
                             placeholder_text_color=t["subtext"], font=self.F(), **self.fkw())
        entry.pack(side="left", expand=True, fill="x")

        def add():
            names = [n.strip() for n in entry.get().split(",") if n.strip()]
            if names:
                self.net.send({"cmd": "add_members", "chat_id": chat["id"], "members": names})
                entry.delete(0, "end")

        entry.bind("<Return>", lambda e: add())
        ctk.CTkButton(add_row, text="➕ Добавить", width=110, height=40, fg_color=t["accent"], text_color="#ffffff",
                      font=self.F(-1, True), command=add).pack(side="left", padx=(8, 0))

        lst = ctk.CTkScrollableFrame(box, fg_color="transparent")
        lst.pack(expand=True, fill="both", padx=8, pady=10)
        if members is None:
            ctk.CTkLabel(lst, text="Загрузка…", text_color=t["subtext"], font=self.F(-1)).pack(pady=20)
        for m in members or []:
            r = ctk.CTkFrame(lst, fg_color="transparent")
            r.pack(fill="x", pady=2)
            self.avatar(r, m["display_name"], 38, m["username"] in self.online or m["username"] == self.username,
                        user=m["username"]).pack(side="left", padx=(6, 10))
            ctk.CTkLabel(r, text=m["display_name"] + ("  (вы)" if m["username"] == self.username else ""),
                         font=self.F(), text_color=t["text"]).pack(side="left")
            if m.get("badge"):
                self.owner_badge(r, m["badge"], small=True).pack(side="left", padx=(8, 0))
            if m["is_owner"]:
                ctk.CTkLabel(r, text="создатель", font=self.F(-3), text_color=t["accent"]).pack(side="right", padx=8)

        def danger_button(text, cmd, pad):
            btn = ctk.CTkButton(box, height=42, fg_color=t["danger"], hover_color=blend(t["danger"], "#000", 0.2),
                                text_color="#ffffff", font=self.F(0, True), text=text)
            btn.pack(fill="x", padx=16, pady=pad)

            def confirm():
                if btn._armed:
                    self.net.send({"cmd": cmd, "chat_id": chat["id"]})
                    win.destroy()
                else:
                    btn._armed = True
                    btn.configure(text="Точно? Нажмите ещё раз")

                    def reset():
                        if win.winfo_exists():
                            btn._armed = False
                            btn.configure(text=text)
                    win.after(3500, reset)

            btn._armed = False
            btn.configure(command=confirm)

        danger_button("⎋ Покинуть группу", "leave_group", (0, 8 if is_owner else 16))
        if is_owner:
            danger_button("🗑 Удалить группу для всех", "delete_group", (0, 16))

    # ================= звонки =================
    def start_call(self):
        chat = self.chat_by_id(self.current_chat_id)
        if not chat or chat["kind"] != "private":
            return
        if self.call:
            return self.toast("Вы уже в звонке")
        if not voice.AUDIO_OK:
            return self.toast(voice.INSTALL_HINT)
        self.call = {"peer": chat["peer"], "name": chat["title"], "state": "outgoing", "started": 0}
        self.call_min = False
        self.net.send({"cmd": "call_invite", "target": chat["peer"]})
        if self.cfg.s("ring_sound"):
            self.ringer.start("outgoing")
        self.show_call_ui()
        self.after(45000, lambda c=self.call: self._ring_timeout(c))

    def _ring_timeout(self, call):
        if self.call is call and call["state"] in ("outgoing", "incoming"):
            self.toast("Нет ответа")
            self.hangup()

    def on_incoming_call(self, obj):
        if self.call:      # сервер и так не соединяет занятых; на всякий случай игнорируем
            return
        name = obj.get("from_name") or obj["from"]
        self.call = {"peer": obj["from"], "name": name, "state": "incoming", "started": 0}
        self.call_min = False
        if self.cfg.s("ring_sound"):
            self.ringer.start("incoming")
        self.show_call_ui()
        self.deiconify()
        self.lift()
        self.after(45000, lambda c=self.call: self._ring_timeout(c))

    def accept_call(self):
        if self.call and self.call["state"] == "incoming":
            self.net.send({"cmd": "call_accept"})
            self.begin_call_audio()

    def begin_call_audio(self):
        if not self.call:
            return
        self.ringer.stop()
        self.call_audio = voice.CallAudio(lambda pcm: self.net.send({"cmd": "call_audio"}, pcm))
        if not self.call_audio.start():
            self.toast(self.call_audio.error)
            return self.hangup()
        self.call["state"] = "active"
        self.call["started"] = time.time()
        self.update_call_ui()

    def _on_call_audio(self, blob):          # вызывается из сетевого потока
        ca = self.call_audio
        if ca and ca.running:
            ca.feed(blob)

    def hangup(self):
        """Кнопка «положить трубку / отклонить»."""
        if not self.call:
            return
        cmd = "call_decline" if self.call["state"] == "incoming" else "call_end"
        self.net.send({"cmd": cmd})
        self.finish_call(notify=False)

    def finish_call(self, notify=False):
        if notify and self.call:
            self.net.send({"cmd": "call_end"})
        self.ringer.stop()
        if self.sharer:
            self.sharer.stop()
            self.sharer = None
        if self.call_audio:
            self.call_audio.stop()
            self.call_audio = None
        self.call = None
        if self.call_ov is not None:
            try:
                self.call_ov.destroy()
            except Exception:
                pass
            self.call_ov = None
        self.call_box = None
        self.call_min = False
        self._drop_call_banner()
        self.after(300, self.show_next_gift)
        if self.screen == "main" and self.section == "calls":
            self.after(400, self.request_section_data)         # в истории появился итог звонка

    # ---------- свернуть / развернуть звонок ----------
    def minimize_call(self):
        """Прячет экран звонка (разговор продолжается), чтобы можно было пользоваться вкладками."""
        if not self.call or self.call_ov is None or self.screen != "main":
            return
        self.call_min = True
        self.call_ov.place_forget()
        self._drop_call_banner()
        t = self.theme
        self.call_banner = ctk.CTkButton(self.sidebar, text=f"📞  {self.call['name'][:20]} — вернуться к звонку",
                                         height=36, corner_radius=max(8, t["radius"] - 4), fg_color=t["success"],
                                         hover_color=blend(t["success"], "#000", 0.2), text_color="#ffffff",
                                         font=self.F(-1, True), command=self.restore_call)
        self.call_banner.pack(fill="x", padx=10, pady=(0, 8), after=self.side_top)

    def restore_call(self):
        if not self.call or self.call_ov is None:
            return
        self.call_min = False
        self._drop_call_banner()
        self.call_ov.place(x=0, y=0, relwidth=1, relheight=1)
        self.call_ov.lift()

    def _drop_call_banner(self):
        banner, self.call_banner = self.call_banner, None
        if banner is not None:
            try:
                banner.destroy()
            except Exception:
                pass

    def show_call_ui(self):
        if self._gift_overlay is not None and self._gift_overlay.winfo_exists():
            self._gift_overlay.destroy()           # подарок остаётся в очереди и покажется после звонка
        self._gift_overlay = None
        t = self.theme
        bg = blend(t["bg"], t["accent"], 0.22) if self.theme.dark else blend(t["bg"], t["accent"], 0.12)
        ov = ctk.CTkFrame(self.view, fg_color=bg, corner_radius=0)
        ov.place(x=0, y=0, relwidth=1, relheight=1)
        ov.lift()
        self.call_ov = ov
        self.call_box = ov
        self.call_bgc = bg
        if self.screen == "main":
            CircleButton(ov, bg=bg, text="—", width=40, height=40, fg_color=blend(bg, t["text"], 0.15),
                         hover_color=blend(bg, t["text"], 0.3), text_color=t["text"], font=self.F(4),
                         command=self.minimize_call).place(x=14, y=14)
        self.call_cv = tk.Canvas(ov, width=320, height=320, bg=bg, highlightthickness=0, bd=0)
        self.call_btns = ctk.CTkFrame(ov, fg_color="transparent")
        self.call_btns.pack(side="bottom", pady=28)            # кнопки прижаты к низу, остальное — сверху
        self.call_cv.pack(pady=(60, 0))
        self.call_name = ctk.CTkLabel(ov, text=self.call["name"], font=self.F(12, True), text_color=t["text"])
        self.call_name.pack(pady=(4, 2))
        self.call_status = ctk.CTkLabel(ov, text="", font=self.F(1), text_color=t["subtext"])
        self.call_status.pack()
        self.screen_label = ctk.CTkLabel(ov, text="Ожидаем картинку…", text_color=t["subtext"], fg_color="#000000",
                                         corner_radius=8)
        big = dict(width=72, height=72, corner_radius=36, font=self.F(10), outline=t.edge(bg) if t.glass else None)
        small = dict(width=26, height=26, corner_radius=13, font=self.F(-2), outline=t.edge(bg) if t.glass else None)
        soft, soft_h = blend(bg, t["text"], 0.15), blend(bg, t["text"], 0.3)
        # микрофон + стрелка выбора устройства, наушники + стрелка выбора устройства (как в Discord)
        self.mic_group = ctk.CTkFrame(self.call_btns, fg_color="transparent")
        self.btn_mute = CircleButton(self.mic_group, bg=bg, text="🎙", fg_color=soft, hover_color=soft_h,
                                      text_color=t["text"], command=self.toggle_mute, **big)
        self.btn_mute.pack(side="left")
        self.btn_mic_menu = CircleButton(self.mic_group, bg=bg, text="▾", fg_color=soft, hover_color=soft_h,
                                          text_color=t["text"], command=lambda: self.show_device_menu("in", self.btn_mic_menu),
                                          **small)
        self.btn_mic_menu.pack(side="left", anchor="s", padx=(4, 0))
        self.deaf_group = ctk.CTkFrame(self.call_btns, fg_color="transparent")
        self.btn_deaf = CircleButton(self.deaf_group, bg=bg, text="🎧", fg_color=soft, hover_color=soft_h,
                                      text_color=t["text"], command=self.toggle_deafen, **big)
        self.btn_deaf.pack(side="left")
        self.btn_out_menu = CircleButton(self.deaf_group, bg=bg, text="▾", fg_color=soft, hover_color=soft_h,
                                          text_color=t["text"], command=lambda: self.show_device_menu("out", self.btn_out_menu),
                                          **small)
        self.btn_out_menu.pack(side="left", anchor="s", padx=(4, 0))
        self.btn_accept = CircleButton(self.call_btns, bg=bg, text="📞", fg_color=t["success"],
                                        hover_color=blend(t["success"], "#000", 0.2), text_color="#ffffff",
                                        command=self.accept_call, **big)
        self.btn_share = CircleButton(self.call_btns, bg=bg, text="🖥", fg_color=blend(bg, t["text"], 0.15),
                                       hover_color=blend(bg, t["text"], 0.3), text_color=t["text"],
                                       command=self.toggle_share, **big)
        self.btn_end = CircleButton(self.call_btns, bg=bg, text="✆", fg_color=t["danger"],
                                     hover_color=blend(t["danger"], "#000", 0.2), text_color="#ffffff",
                                     command=self.hangup, **big)
        self.update_call_ui()
        self._anim_gen += 1
        self._call_anim(self._anim_gen)

    def update_call_ui(self):
        if not self.call or self.call_ov is None:
            return
        st = self.call["state"]
        for b in (self.mic_group, self.deaf_group, self.btn_share, self.btn_accept, self.btn_end):
            b.pack_forget()
        if st == "incoming":
            self.btn_end.pack(side="left", padx=26)
            self.btn_accept.pack(side="left", padx=26)
        elif st == "outgoing":
            self.btn_end.pack(side="left", padx=26)
        else:
            self.mic_group.pack(side="left", padx=10)
            self.deaf_group.pack(side="left", padx=10)
            self.btn_share.pack(side="left", padx=10)
            self.btn_end.pack(side="left", padx=10)
        # показываем чужой экран вместо большой аватарки
        remote = bool(self.call.get("remote_screen"))
        if remote:
            self.call_cv.pack_forget()
            self.screen_label.pack(expand=True, fill="both", padx=20, pady=(8, 0))
        else:
            self.screen_label.pack_forget()
            self.screen_label.configure(image=None, text="Ожидаем картинку…")
            self._screen_img = None
            if not self.call_cv.winfo_ismapped():
                self.call_cv.pack(before=self.call_name, pady=(60, 0))
        sharing = bool(self.sharer and self.sharer.running)
        t = self.theme
        self.btn_share.configure(fg_color=t["accent"] if sharing else blend(self.call_bgc, t["text"], 0.15),
                                 text_color="#ffffff" if sharing else t["text"])
        self.refresh_call_buttons()

    def toggle_share(self):
        if self.sharer and self.sharer.running:
            self.sharer.stop()
            self.sharer = None
            self.net.send({"cmd": "call_screen_stop"})
        else:
            sh = screenshare.ScreenSharer(lambda jpg: self.net.send({"cmd": "call_screen_frame"}, jpg))
            if not sh.start():
                return self.toast(sh.error)
            self.sharer = sh
            self.net.send({"cmd": "call_screen_start"})
        self.update_call_ui()

    def _on_screen_ack(self, obj):              # сетевой поток: собеседник показал наш кадр
        sh = self.sharer
        if sh:
            sh.ack(bool(obj.get("dropped")))

    def _on_screen_frame(self, blob):          # сетевой поток: запоминаем только последний кадр
        self._screen_bytes = blob
        self._screen_evt.set()

    def _screen_decoder(self):
        """Фоновый поток: JPEG -> картинка нужного размера. Интерфейс только показывает готовое."""
        while True:
            self._screen_evt.wait()
            self._screen_evt.clear()
            data, self._screen_bytes = self._screen_bytes, None
            if not data:
                continue
            try:
                tw, th = self._screen_target
                img = Image.open(io.BytesIO(data))
                img.draft("RGB", (tw, th))                 # JPEG сразу декодируется в уменьшенном виде — быстрее
                img.load()
                k = min(tw / img.width, th / img.height)
                size = (max(1, round(img.width * k)), max(1, round(img.height * k)))
                if size != img.size:
                    img = img.resize(size, Image.BILINEAR)
                self._screen_ready, self._screen_new = img, True
            except Exception as e:
                print("Ошибка кадра экрана:", e)
                self.net.send({"cmd": "call_screen_ack"})      # не держим отправителя в ожидании

    def show_screen_frame(self):
        """Вызывается интерфейсом ~40 раз/с: обновляет целевой размер и показывает готовый кадр."""
        if not self.call or not self.call.get("remote_screen"):
            self._screen_new = False
            return
        box = self.call_box or self.call_ov
        s = scale_of(box)
        self._screen_target = (max(200, box.winfo_width() - round(40 * s)),
                               max(150, box.winfo_height() - round(260 * s)))
        if not self._screen_new:
            return
        img, self._screen_new = self._screen_ready, False
        if img is None:
            return
        try:
            ci = ctk.CTkImage(light_image=img, dark_image=img, size=(round(img.width / s), round(img.height / s)))
            self.screen_label.configure(image=ci, text="")
            self._screen_img = ci               # держим ссылку, иначе картинка пропадёт
        except Exception as e:
            print("Ошибка показа кадра экрана:", e)
        self.net.send({"cmd": "call_screen_ack"})      # кадр показан — можно присылать следующий

    def refresh_call_buttons(self):
        """Красим кнопки микрофона и наушников по состоянию: выключено = красная иконка с чертой."""
        ca = self.call_audio
        if ca is None or self.call_ov is None or not hasattr(self, "btn_mute"):
            return
        t, bg = self.theme, self.call_bgc
        for btn, off in ((self.btn_mute, ca.muted), (self.btn_deaf, ca.deafened)):
            try:
                if off:
                    btn.configure(fg_color=blend(bg, t["danger"], 0.28), hover_color=blend(bg, t["danger"], 0.42),
                                  text_color=t["danger"], slash=True, slash_color=t["danger"])
                else:
                    btn.configure(fg_color=blend(bg, t["text"], 0.15), hover_color=blend(bg, t["text"], 0.3),
                                  text_color=t["text"], slash=False)
            except tk.TclError:
                pass

    def send_call_state(self):
        ca = self.call_audio
        if ca is not None:
            self.net.send({"cmd": "call_state", "muted": ca.muted, "deafened": ca.deafened})

    def toggle_mute(self):
        ca = self.call_audio
        if ca is None or not ca.running:
            return
        ca.toggle_mute()
        self.refresh_call_buttons()
        self.send_call_state()

    def toggle_deafen(self):
        ca = self.call_audio
        if ca is None or not ca.running:
            return
        ca.toggle_deafen()
        self.refresh_call_buttons()
        self.send_call_state()

    def _call_hotkey(self, what):
        """Ctrl+Shift+M — микрофон, Ctrl+Shift+D — звук (работает, пока окно мессенджера активно)."""
        if self.call and self.call_audio is not None:
            (self.toggle_mute if what == "mute" else self.toggle_deafen)()
        return "break"

    def show_device_menu(self, kind, widget):
        """Список микрофонов (kind='in') или динамиков ('out') — выбор применяется сразу, без перезвона."""
        ca = self.call_audio
        if ca is None or not ca.running:
            return
        ins, outs = voice.list_devices()
        names = ins if kind == "in" else outs
        key = "in_device" if kind == "in" else "out_device"
        var = tk.StringVar(value=self.cfg.s(key) or "")
        t = self.theme
        m = tk.Menu(self, tearoff=0, bg=t["sidebar"], fg=t["text"], activebackground=t["accent"],
                    activeforeground="#ffffff", disabledforeground=t["subtext"], relief="flat", bd=1,
                    font=self.F(-1))
        m.add_command(label="Микрофон" if kind == "in" else "Динамики / наушники", state="disabled")
        m.add_radiobutton(label="По умолчанию (системное)", variable=var, value="",
                          command=lambda: self.set_call_device(kind, ""))
        for n in names:
            m.add_radiobutton(label=n[:60], variable=var, value=n, command=lambda n=n: self.set_call_device(kind, n))
        m.add_separator()
        m.add_command(label="Настройки звука…", command=lambda: (self.minimize_call(), self.open_settings("Звук")))
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() - (len(names) + 4) * 26 - 8
        try:
            m.tk_popup(x, max(0, y))
        finally:
            m.grab_release()

    def set_call_device(self, kind, name):
        key = "in_device" if kind == "in" else "out_device"
        self.cfg.set_s(key, name)
        self.apply_audio_settings()
        ca = self.call_audio
        if ca is not None and ca.running:
            ok = ca.switch_input(name) if kind == "in" else ca.switch_output(name)
            if not ok:
                self.toast(ca.error)

    def _call_photo(self, user):
        """Фото собеседника для холста звонка (PhotoImage кэшируется, чтобы не пересоздавать каждый кадр)."""
        if not user:
            return None
        if user not in self.avatars:
            self.request_avatar(user)
            return None
        src = self.avatars[user]
        if src is None:
            return None
        if not self._call_ph or self._call_ph[0] is not src:
            self._call_ph = (src, ImageTk.PhotoImage(src.resize((160, 160), Image.LANCZOS)))
        return self._call_ph[1]

    def _call_anim(self, gen):
        if gen != self._anim_gen or not self.call or self.call_ov is None:
            return
        t, cv, c = self.theme, self.call_cv, self.call
        st, now = c["state"], time.time()
        ca = self.call_audio
        level = max(ca.level_in, ca.level_out) if (ca and st == "active") else 0.0
        pulse = (math.sin(now * 3) + 1) / 2
        if c.get("remote_screen"):               # аватарка скрыта — не рисуем
            self.show_screen_frame()
            if st == "active":
                s = int(now - c["started"])
                self.call_status.configure(text=f"{s // 60:02d}:{s % 60:02d}  ·  экран собеседника")
            return self.after(25, lambda: self._call_anim(gen))
        cv.delete("all")
        for i in range(3, 0, -1):
            r = 78 + i * 16 + (level * 34 if st == "active" else pulse * 14) * (1 - i * 0.15)
            cv.create_oval(160 - r, 160 - r, 160 + r, 160 + r, fill=blend(self.call_bgc, t["accent"], 0.10 + 0.05 * (4 - i)),
                           width=0)
        ph = self._call_photo(c.get("peer"))
        if ph is not None:
            cv.create_image(160, 160, image=ph)
        else:
            cv.create_oval(80, 80, 240, 240, fill=avatar_color(c["name"]), width=0)
            cv.create_text(160, 160, text=initials(c["name"]), fill="#ffffff", font=(t["font"], 54, "bold"))
        if st == "active" and (c.get("peer_muted") or c.get("peer_deaf")):
            bx = by = 232                     # красный значок в углу аватарки, как в Discord
            cv.create_oval(bx - 24, by - 24, bx + 24, by + 24, fill=t["danger"], outline=self.call_bgc, width=4)
            cv.create_text(bx, by, text="🎧" if c.get("peer_deaf") else "🎙", fill="#ffffff", font=(t["font"], 15))
            cv.create_line(bx - 12, by - 12, bx + 12, by + 12, fill="#ffffff", width=3, capstyle="round")
        if st == "incoming":
            self.call_status.configure(text="Входящий голосовой звонок…")
        elif st == "outgoing":
            self.call_status.configure(text="Вызываем" + "." * (int(now * 2) % 4))
        else:
            s = int(now - c["started"])
            extra = ""
            if ca and ca.deafened:
                extra = "  ·  🎧 звук выключен"
            elif ca and ca.muted:
                extra = "  ·  🎙 микрофон выключен"
            if c.get("peer_deaf"):
                extra += "  ·  собеседник вас не слышит"
            elif c.get("peer_muted"):
                extra += "  ·  у собеседника выключен микрофон"
            self.call_status.configure(text=f"{s // 60:02d}:{s % 60:02d}{extra}")
        self.after(50, lambda: self._call_anim(gen))

    # ================= настройки =================
    TABS = ["Профиль", "Оформление", "Звук", "Уведомления", "Чаты", "Общие", "О программе"]
    TAB_ICONS = {"Профиль": "👤", "Оформление": "🎨", "Звук": "🔊", "Уведомления": "🔔", "Чаты": "💬",
                 "Общие": "⚙", "О программе": "ℹ"}

    def open_settings(self, tab=None):
        """Открывает настройки прямо в главном окне (или на экране входа) — без CTkToplevel."""
        if tab:
            self._settings_tab = tab
        if self.screen == "login":
            self._login_settings = True
            return self.rebuild_ui()
        if self.section == "settings":
            self.build_settings()
        else:
            self.show_section("settings")

    def open_theme_editor(self):                 # старое имя: «Оформление» теперь вкладка настроек
        self.open_settings("Оформление")

    def close_settings(self):
        self.stop_mic_test()
        if self.screen == "login":
            if self._login_settings:
                self._login_settings = False
                self.rebuild_ui()
        elif self.section == "settings":
            self.show_section("chats")

    def settings_visible(self):
        return self.settings_box is not None and (self._login_settings or self.section == "settings")

    def refresh_settings(self):
        """Перерисовывает открытую страницу настроек (сменились роль, имя и т. п.)."""
        if self.settings_visible():
            self.build_settings()

    def build_login_settings(self):
        """Настройки до входа: одна большая карточка вместо формы входа, с кнопкой «Назад»."""
        t = self.theme
        card = ctk.CTkFrame(self.view, fg_color=t["sidebar"], corner_radius=20, border_width=0)
        card.place(relx=0.5, rely=0.5, relwidth=0.9, relheight=0.94, anchor="center")
        nav = ctk.CTkFrame(card, width=200, fg_color="transparent", corner_radius=0)
        nav.pack(side="left", fill="y", padx=(10, 0), pady=10)
        nav.pack_propagate(False)
        ctk.CTkFrame(card, width=1, fg_color=t["divider"], corner_radius=0).pack(side="left", fill="y", pady=14)
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(side="left", expand=True, fill="both", padx=(0, 8), pady=8)
        self.settings_nav, self.settings_box = nav, body
        self.build_settings()

    def settings_go(self, tab):
        self._remember_settings_scroll()
        self._settings_tab = tab
        self.stop_mic_test()
        self.build_settings(keep_scroll=False)

    def _remember_settings_scroll(self):
        try:
            if self.settings_body is not None and self.settings_body.winfo_exists():
                self._settings_scroll[self._built_tab] = self.settings_body._parent_canvas.yview()[0]
        except Exception:
            pass

    def build_settings(self, keep_scroll=True):
        t, box = self.theme, self.settings_box
        if box is None:
            return
        if keep_scroll:
            self._remember_settings_scroll()
        for page in (box, self.settings_nav):
            for w in page.winfo_children():
                w.destroy()
        nav = self.settings_nav
        if self._settings_tab == "Профиль" and self.screen != "main":
            self._settings_tab = "Оформление"
        if self._login_settings:
            self._side_button(nav, "←   Назад ко входу", False, self.close_settings)
        for name in self.TABS:
            if name == "Профиль" and self.screen != "main":
                continue
            self._side_button(nav, f"{self.TAB_ICONS[name]}   {name}", name == self._settings_tab,
                              lambda n=name: self.settings_go(n))
        if not self._login_settings:
            ctk.CTkButton(nav, text="⎋  Выйти из аккаунта", height=38, fg_color="transparent",
                          hover_color=t["hover"], text_color=t["danger"], font=self.F(-1, True),
                          command=self.logout).pack(side="bottom", fill="x", padx=6, pady=4)
        self.settings_body = ctk.CTkScrollableFrame(box, fg_color="transparent", corner_radius=0,
                                                    scrollbar_button_color=t["divider"],
                                                    scrollbar_button_hover_color=t["subtext"])
        self.settings_body.pack(expand=True, fill="both", padx=6, pady=8)
        fn = {"Профиль": self._tab_profile, "Оформление": self._tab_look, "Звук": self._tab_sound,
              "Уведомления": self._tab_notify, "Чаты": self._tab_chats, "Общие": self._tab_general,
              "О программе": self._tab_about}[self._settings_tab]
        self._built_tab = self._settings_tab
        fn(self.settings_body)
        pos = self._settings_scroll.get(self._settings_tab) if keep_scroll else None
        if pos:
            body = self.settings_body
            self.after(60, lambda: body.winfo_exists() and body._parent_canvas.yview_moveto(pos))

    # ---------- кирпичики ----------
    def _sec(self, p, text):
        ctk.CTkLabel(p, text=text, font=self.F(3, True), text_color=self.theme["text"], anchor="w").pack(
            fill="x", padx=10, pady=(18, 6))

    def _hint(self, p, text):
        ctk.CTkLabel(p, text=text, font=self.F(-2), text_color=self.theme["subtext"], anchor="w", justify="left",
                     wraplength=480).pack(fill="x", padx=12, pady=(0, 4))

    def _switch(self, p, label, key=None, hint=None, after=None, value=None, command=None):
        t = self.theme
        var = tk.BooleanVar(value=self.cfg.s(key) if key else bool(value))

        def toggled():
            v = bool(var.get())
            if key:
                self.cfg.set_s(key, v)
            if command:
                command(v)
            if after:
                after()

        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=6, pady=3)
        ctk.CTkSwitch(row, text=label, variable=var, command=toggled, font=self.F(), text_color=t["text"],
                      progress_color=t["accent"], fg_color=blend(t["input"], t["subtext"], 0.35),
                      button_color="#ffffff", button_hover_color="#e6e6e6").pack(side="left", padx=4)
        if hint:
            self._hint(p, hint)

    def _slider(self, p, label, cur, lo, hi, step, fmt, on_set, on_release=None):
        t = self.theme
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=4)
        top = ctk.CTkFrame(row, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text=label, font=self.F(), text_color=t["text"], anchor="w").pack(side="left")
        val = ctk.CTkLabel(top, text=fmt.format(cur), font=self.F(-1), text_color=t["subtext"])
        val.pack(side="right")

        def moved(v):
            v = int(round(v / step) * step)
            val.configure(text=fmt.format(v))
            on_set(v)

        sl = ctk.CTkSlider(row, from_=lo, to=hi, number_of_steps=max(1, (hi - lo) // step), command=moved,
                           progress_color=t["accent"], button_color=t["accent"],
                           button_hover_color=blend(t["accent"], "#ffffff", 0.3),
                           fg_color=blend(t["input"], t["subtext"], 0.3))
        sl.set(cur)
        sl.pack(fill="x", pady=(2, 0))
        if on_release:
            sl.bind("<ButtonRelease-1>", lambda e: on_release(), add="+")

    def _cfg_slider(self, p, label, key, lo, hi, step, fmt, after=None):
        def on_set(v):
            self.cfg.set_s(key, v, save=False)
            self._save_later()
            if after:
                after()
        self._slider(p, label, self.cfg.s(key), lo, hi, step, fmt, on_set)

    def _option(self, p, label, values, current, command):
        t = self.theme
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(row, text=label, font=self.F(), text_color=t["text"], anchor="w", width=170).pack(side="left")
        m = ctk.CTkOptionMenu(row, values=values, command=command, width=250, font=self.F(-1), dropdown_font=self.F(-1),
                              fg_color=t["input"], button_color=blend(t["input"], t["accent"], 0.35),
                              button_hover_color=t["accent"], text_color=t["text"], dropdown_fg_color=t["sidebar"],
                              dropdown_text_color=t["text"], dropdown_hover_color=t["hover"])
        m.set(current)
        m.pack(side="left")

    def _entry(self, p, placeholder, value="", show=None, width=340):
        t = self.theme
        e = ctk.CTkEntry(p, placeholder_text=placeholder, width=width, height=40, text_color=t["text"],
                         placeholder_text_color=t["subtext"], font=self.F(), show=show, **self.fkw())
        e.pack(anchor="w", padx=10, pady=4)
        if value:
            e.insert(0, value)
        return e

    def _button(self, p, text, cmd, kind="accent", width=220, parent_pack=None):
        t = self.theme
        color = {"accent": t["accent"], "danger": t["danger"], "soft": t["input"]}[kind]
        b = ctk.CTkButton(p, text=text, width=width, height=38, command=cmd, font=self.F(-1, True),
                          fg_color=color, hover_color=blend(color, "#000000", 0.2) if kind != "soft" else t["hover"],
                          text_color="#ffffff" if kind != "soft" else t["text"],
                          border_width=1 if t.glass else 0, border_color=t.edge(color))
        if parent_pack is None:
            b.pack(anchor="w", padx=10, pady=5)
        else:
            b.pack(side="left", padx=(10, 0), pady=5)
        return b

    # ---------- вкладка: профиль ----------
    def _fill_profile_avatar(self):
        slot = self._prof_av_slot
        try:
            if slot is None or not slot.winfo_exists():
                return
            for w in slot.winfo_children():
                w.destroy()
            self.avatar(slot, self.display_name or self.username, 88, user=self.username).pack()
        except tk.TclError:
            self._prof_av_slot = None

    def pick_avatar(self):
        path = filedialog.askopenfilename(
            parent=self, title="Выберите фото профиля",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("Все файлы", "*.*")])
        if not path:
            return
        try:
            img = ImageOps.fit(Image.open(path).convert("RGB"), (512, 512), Image.LANCZOS)   # квадрат по центру
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=88)
        except Exception as e:
            return self.toast(f"Не удалось открыть картинку: {e}", 4000)
        if not self.net.send({"cmd": "set_avatar"}, buf.getvalue()):
            self.toast("Нет соединения с сервером")

    def remove_avatar(self):
        if not self.net.send({"cmd": "set_avatar", "remove": True}):
            self.toast("Нет соединения с сервером")

    def _tab_profile(self, p):
        if not self.username:
            self._sec(p, "Профиль")
            return self._hint(p, "Войдите в аккаунт, чтобы изменить имя, статус и пароль.")
        self._sec(p, "Профиль")
        head = ctk.CTkFrame(p, fg_color="transparent")
        head.pack(fill="x", padx=10)
        self._prof_av_slot = ctk.CTkFrame(head, fg_color="transparent")
        self._prof_av_slot.pack(side="left")
        self._fill_profile_avatar()
        col = ctk.CTkFrame(head, fg_color="transparent")
        col.pack(side="left", padx=14)
        nrow = ctk.CTkFrame(col, fg_color="transparent")
        nrow.pack(anchor="w")
        ctk.CTkLabel(nrow, text=self.display_name or self.username, font=self.F(4, True),
                     text_color=self.theme["text"], anchor="w").pack(side="left")
        if self.badge:
            self.owner_badge(nrow, self.badge).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(col, text=f"@{self.username} · ник изменить нельзя", font=self.F(-2),
                     text_color=self.theme["subtext"], anchor="w").pack(anchor="w")
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x", pady=(8, 0))
        self._button(row, "📷 Выбрать фото", self.pick_avatar, width=170, parent_pack=True)
        self._button(row, "Убрать фото", self.remove_avatar, "soft", width=130, parent_pack=True)
        self._hint(p, "Подойдёт JPG или PNG: фото обрежется по центру в круг.")
        name_e = self._entry(p, "Отображаемое имя", self.display_name or "")
        status_e = self._entry(p, "Статус (например: на связи)", self.status_text or "")

        def save():
            name = name_e.get().strip()
            if not name:
                return self.toast("Имя не может быть пустым")
            if not self.net.send({"cmd": "update_profile", "display_name": name, "status": status_e.get().strip()}):
                self.toast("Нет соединения с сервером")

        self._button(p, "Сохранить профиль", save)

        self._sec(p, "Telegram")
        if self.badge == "owner":
            self._hint(p, "✅ Аккаунт подтверждён через Telegram — рядом с ником у всех видна буква «В» (владелец).")
            self._button(p, "Отвязать Telegram", lambda: self.net.send({"cmd": "tg_unlink"}), "soft")
        else:
            if self.badge == "admin":
                self._hint(p, "Вы админ — рядом с ником буква «А». Её выдал владелец.")
            self._hint(p, "Подтвердите через Telegram-бота, что вы владелец, — появится буква «В» и функции владельца. "
                          "Сработает только с Telegram-аккаунтом владельца, указанным на сервере.")
            self._button(p, "✈ Подтвердить через Telegram",
                         lambda: self.net.send({"cmd": "tg_link_start"}) or self.toast("Нет соединения с сервером"))

        self._sec(p, "Смена пароля")
        old = self._entry(p, "Текущий пароль", show="•")
        new1 = self._entry(p, "Новый пароль", show="•")
        new2 = self._entry(p, "Повторите новый пароль", show="•")

        def change():
            if new1.get() != new2.get():
                return self.toast("Новые пароли не совпадают")
            self._pending_pass = new1.get()
            if self.net.send({"cmd": "change_password", "old": old.get(), "new": new1.get(),
                                  "remember": bool(self.cfg.get("token"))}):
                for e in (old, new1, new2):
                    e.delete(0, "end")
            else:
                self.toast("Нет соединения с сервером")

        self._button(p, "Сменить пароль", change, "soft")
        self._sec(p, "Аккаунт")

        def out():
            self.close_settings()
            self.logout()

        self._button(p, "⎋ Выйти из аккаунта", out, "danger")

    # ---------- вкладка: оформление ----------
    def _tab_look(self, p):
        t = self.theme
        self._sec(p, "Готовые темы")
        grid = ctk.CTkFrame(p, fg_color="transparent")
        grid.pack(fill="x", padx=4)
        for i, name in enumerate(PRESETS):
            d = make_preset(name)
            ctk.CTkButton(grid, text=name, width=136, height=44, corner_radius=12,
                          fg_color=d["sidebar"], text_color=d["text"], border_width=3, border_color=d["accent"],
                          hover_color=d["selected"], font=self.F(-1),
                          command=lambda n=name: self.change_theme(preset=n)).grid(row=i // 3, column=i % 3, padx=4, pady=4)

        self._sec(p, "Цвета — нажмите на квадрат или впишите HEX")
        labels = {k: COLOR_KEYS[k] for k in FLAT_KEYS}
        for key, label in labels.items():
            row = ctk.CTkFrame(p, fg_color="transparent")
            row.pack(fill="x", padx=6, pady=2)
            ctk.CTkLabel(row, text=label, anchor="w", width=220, font=self.F(-1), text_color=t["text"]).pack(side="left")
            sw = ctk.CTkButton(row, text="", width=44, height=30, corner_radius=8, fg_color=t.raw(key),
                               hover_color=t.raw(key), border_width=2, border_color="#808080",
                               command=lambda k=key: self.pick_color(k))
            sw.pack(side="right")
            hx = ctk.CTkEntry(row, width=92, height=30, font=("Consolas", 12), **self.fkw())
            hx.insert(0, t.raw(key))
            hx.pack(side="right", padx=8)
            hx.bind("<Return>", lambda e, k=key, en=hx: self.change_theme(color=(k, en.get().strip())))
            hx.bind("<FocusOut>", lambda e, k=key, en=hx: self.change_theme(color=(k, en.get().strip()))
                    if en.get().strip().lower() != self.theme.raw(k) else None)

        self._sec(p, "Форма и шрифт")
        self._slider(p, "Скругление сообщений", t.raw("radius"), 0, 30, 1, "{} px",
                     lambda v: self.change_theme(radius=v, delay=True), on_release=self._apply_theme_soon)
        self._slider(p, "Размер текста", t.raw("font_size"), 10, 22, 1, "{} pt",
                     lambda v: self.change_theme(font_size=v, delay=True), on_release=self._apply_theme_soon)
        fonts = FONTS if t.raw("font") in FONTS else [t.raw("font"), *FONTS]
        self._option(p, "Шрифт", fonts, t.raw("font"), lambda f: self.change_theme(font=f))

        self._sec(p, "Поделиться темой")
        r = ctk.CTkFrame(p, fg_color="transparent")
        r.pack(fill="x")
        self._button(r, "💾 Сохранить в файл", self.export_theme, "soft", 190, parent_pack=True)
        self._button(r, "📂 Загрузить из файла", self.import_theme, "soft", 190, parent_pack=True)
        self._button(p, "↺ Вернуть стандартную тему", lambda: self.change_theme(preset="Минимал"), "soft", 250)

    def _apply_theme_soon(self):
        if self._debounce:
            self.after_cancel(self._debounce)
        self._debounce = self.after(80, self._apply_theme_now)

    def _apply_theme_now(self):
        self._debounce = None
        self.save_theme()
        self.rebuild_ui()

    # ---------- вкладка: звук ----------
    def _tab_sound(self, p):
        self._sec(p, "Звук и микрофон")
        if not voice.AUDIO_OK:
            self._hint(p, voice.INSTALL_HINT + "\nБез них голосовые сообщения и звонки недоступны, "
                          "а сигналы уведомлений используют системный звук Windows.")
            self._sec(p, "Звонки")
            return self._switch(p, "Гудки и мелодия звонка", "ring_sound")
        ins, outs = voice.list_devices()
        DEF = "По умолчанию (системное)"
        self._option(p, "Микрофон", [DEF] + ins, self.cfg.s("in_device") or DEF,
                     lambda v: self._set_device("in_device", "" if v == DEF else v))
        self._option(p, "Динамики / наушники", [DEF] + outs, self.cfg.s("out_device") or DEF,
                     lambda v: self._set_device("out_device", "" if v == DEF else v))
        self._hint(p, "Во время звонка устройство меняется сразу (или кнопкой ▾ рядом с 🎙 / 🎧 на экране звонка); "
                      "для голосовых сообщений — со следующей записи.")
        self._sec(p, "Громкость")
        self._cfg_slider(p, "Усиление микрофона", "mic_gain", 0, 300, 5, "{}%", after=self.apply_audio_settings)
        self._cfg_slider(p, "Громкость собеседника", "out_gain", 0, 200, 5, "{}%", after=self.apply_audio_settings)
        self._sec(p, "Проверка")
        row = ctk.CTkFrame(p, fg_color="transparent")
        row.pack(fill="x")
        bar = ctk.CTkProgressBar(p, height=10, progress_color=self.theme["success"],
                                 fg_color=blend(self.theme["input"], self.theme["subtext"], 0.3))
        bar.set(0)
        btn = self._button(row, "🎤 Проверить микрофон", None, "soft", 220, parent_pack=True)
        btn.configure(command=lambda: self.toggle_mic_test(btn, bar))
        self._button(row, "🔔 Звук сообщения", lambda: voice.notify_sound(), "soft", 190, parent_pack=True)
        bar.pack(fill="x", padx=14, pady=(8, 4))
        self._sec(p, "Звонки")
        self._switch(p, "Гудки и мелодия звонка", "ring_sound")
        self._hint(p, "Эхоподавления нет — для звонков лучше наушники.")

    def _set_device(self, key, name):
        self.cfg.set_s(key, name)
        self.apply_audio_settings()
        ca = self.call_audio
        if ca is not None and ca.running:          # идёт звонок — переключаем на лету
            ok = ca.switch_input(name) if key == "in_device" else ca.switch_output(name)
            if not ok:
                self.toast(ca.error)
        self.settings_go(self._settings_tab)

    def toggle_mic_test(self, btn, bar):
        if self.mic_test is not None and self.mic_test.running:
            self.stop_mic_test()
            btn.configure(text="🎤 Проверить микрофон")
            return bar.set(0)
        mt = voice.MicTest()
        if not mt.start():
            return self.toast(mt.error)
        self.mic_test = mt
        btn.configure(text="⏹ Остановить")

        def tick():
            if self.mic_test is not mt or not mt.running:
                return
            try:
                bar.set(min(1.0, mt.level))
                self.after(60, tick)
            except tk.TclError:
                self.stop_mic_test()

        tick()

    def stop_mic_test(self):
        mt, self.mic_test = self.mic_test, None
        if mt is not None:
            mt.stop()

    # ---------- вкладка: уведомления ----------
    def _tab_notify(self, p):
        self._sec(p, "Новые сообщения")
        self._switch(p, "Звук при новом сообщении", "notify_sound",
                     hint="Звучит, если сообщение пришло не в открытый чат или окно свёрнуто.")
        self._switch(p, "Всплывающая плашка", "notify_popup")
        self._switch(p, "Показывать текст сообщения в плашке", "notify_preview",
                     hint="Выключите, чтобы в плашке было только имя отправителя.")
        self._sec(p, "Проверить")
        r = ctk.CTkFrame(p, fg_color="transparent")
        r.pack(fill="x")
        self._button(r, "🔔 Сигнал", lambda: voice.notify_sound(), "soft", 150, parent_pack=True)
        self._button(r, "💬 Пример плашки", lambda: self.toast("Анна: привет! Как дела?", 3000), "soft", 190,
                     parent_pack=True)

    # ---------- вкладка: чаты ----------
    def _tab_chats(self, p):
        self._sec(p, "Сообщения")
        self._switch(p, "Показывать время под сообщением", "show_time", after=self.apply_chat_settings)
        self._switch(p, "Компактный режим", "compact", after=self.apply_chat_settings,
                     hint="Плотнее сообщения и меньше аватарки в списке чатов.")
        self._cfg_slider(p, "Максимальная ширина сообщения", "bubble_width", 280, 700, 20, "{} px",
                         after=self.apply_chat_settings)
        self._sec(p, "Обои")
        self.build_wallpaper_picker(p, None, self)
        self._sec(p, "Память")
        self._button(p, "🧹 Очистить кэш голосовых", self.clear_voice_cache, "soft", 250)
        self._hint(p, f"Сейчас в памяти: {len(self.voice_cache)} голосовых сообщений. "
                      "Они подгрузятся заново, когда вы их включите.")

    def clear_voice_cache(self):
        self.voice_cache.clear()
        self.toast("Кэш голосовых очищен")
        self.settings_go(self._settings_tab)

    def apply_chat_settings(self):
        if self._debounce2:
            self.after_cancel(self._debounce2)
        self._debounce2 = self.after(300, self._do_chat_apply)

    def _do_chat_apply(self):
        self._debounce2 = None
        self._chat_dirty = True                 # переписка перерисуется при возврате в «Чаты»
        self.refresh_chat_list()

    # ---------- вкладка: общие ----------
    def _tab_general(self, p):
        self._sec(p, "Подключение")
        host = self._entry(p, "Адрес сервера (например 192.168.0.5 или адрес:порт)", self._login_vals["host"])

        def save_host():
            self._login_vals["host"] = host.get().strip() or "127.0.0.1"
            self.cfg.set("host", self._login_vals["host"])
            self.cfg.save()
            self.toast("Адрес сохранён — он применится при следующем входе")

        self._button(p, "Сохранить адрес", save_host, "soft", 200)
        self._switch(p, "Автоматически переподключаться при обрыве", "reconnect",
                     hint="Пароль при этом хранится только в памяти запущенной программы, на диск не пишется.")
        self._sec(p, "Окно")
        self._switch(p, "Поверх всех окон", "topmost", after=self.apply_window_settings)
        self._sec(p, "Сброс")

        def reset():
            self.cfg.data["settings"] = {}
            self.cfg.save()
            self.apply_audio_settings()
            self.apply_window_settings()
            self.rebuild_ui()
            self.toast("Настройки сброшены (оформление не тронуто)")

        self._button(p, "↺ Сбросить все настройки", reset, "danger", 250)

    # ---------- вкладка: о программе ----------
    def _tab_about(self, p):
        t = self.theme
        self._sec(p, f"тгx · {VERSION}")
        self._hint(p, "Мессенджер с группами, голосовыми сообщениями, звонками и демонстрацией экрана.")
        self._hint(p, f"Файл настроек: {self.cfg.path}")
        self._hint(p, "Темы и настройки лежат в config.json рядом с программой. Свою тему можно сохранить в .json "
                      "(вкладка «Оформление») и отправить другу.")
        self._hint(p, f"Звук: {'работает' if voice.AUDIO_OK else 'не установлены sounddevice и numpy'} · "
                      f"экран: {'доступен' if screenshare.AVAILABLE else 'нужен Pillow'}")

    # ---------- применение темы ----------
    def change_theme(self, preset=None, color=None, delay=False, **kw):
        if preset:
            self.theme.apply_preset(preset)
        if color:
            key, val = color
            if not self.theme.load_dict({key: val}):
                return
        for k, v in kw.items():
            self.theme.load_dict({k: v})

        if not delay:                  # delay=True — слайдер ещё тянут: применит _apply_theme_soon при отпускании
            self._apply_theme_now()

    def pick_color(self, key):
        rgb, hexv = colorchooser.askcolor(color=self.theme.raw(key), parent=self, title=COLOR_KEYS[key])
        if hexv:
            self.change_theme(color=(key, hexv))

    def export_theme(self):
        path = filedialog.asksaveasfilename(parent=self, defaultextension=".json",
                                            initialfile="my_theme.json", filetypes=[("Тема тгx", "*.json")])
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.theme.data, f, ensure_ascii=False, indent=2)

    def import_theme(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Тема тгx", "*.json")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return self.toast("Не удалось прочитать файл темы")
        if self.theme.load_dict(data if isinstance(data, dict) else {}):
            self.save_theme()
            self.rebuild_ui()
        else:
            self.toast("В файле нет настроек темы")

    # ================= выход =================
    def on_close_window(self):
        self.stop_mic_test()
        self.finish_call(notify=True)
        if self.recording:
            self.recorder.cancel()
        self.net.close()
        self.destroy()


if __name__ == "__main__":
    MessengerClient().mainloop()
