"""Тема оформления: плоский тёмный минимализм (Telegram / Discord), пресеты, настройки. Хранится в config.json."""
import json
import os
import re
import sys

# в собранном .exe конфиг лежит рядом с exe, а не во временной папке
BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE, "config.json")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# ключ -> подпись в редакторе (порядок = порядок в окне)
COLOR_KEYS = {
    "bg": "Фон чата",
    "sidebar": "Боковая панель",
    "panel": "Шапка и панель ввода",
    "input": "Поле ввода",
    "accent": "Акцентный цвет",
    "bubble_out": "Мои сообщения",
    "text_out": "Текст моих сообщений",
    "bubble_in": "Чужие сообщения",
    "text": "Основной текст",
    "subtext": "Второстепенный текст",
    "selected": "Выбранный чат",
    "hover": "Чат при наведении",
    "divider": "Разделители",
    "danger": "Красный (сброс, отбой)",
    "success": "Зелёный (в сети, принять)",
}
FLAT_KEYS = list(COLOR_KEYS)
# Inter и Roboto стоят не у всех: клиент сам подставит первый установленный шрифт из этого списка
FONTS = ["Inter", "Roboto", "Segoe UI", "Arial", "Verdana", "Trebuchet MS", "Consolas", "Courier New"]

_COMMON = dict(danger="#f23f43", success="#23a55a", radius=16, font="Inter", font_size=14)

PRESETS = {
    "Telegram": dict(bg="#1b2a37", sidebar="#223241", panel="#223241", input="#1f2c3a", accent="#109797",
                     bubble_out="#0d978d", text_out="#ffffff", bubble_in="#223241", text="#ffffff",
                     subtext="#7e92a6", selected="#109797", hover="#2a3d4f", divider="#273446", radius=12),
    "Минимал": dict(bg="#181818", sidebar="#202020", panel="#202020", input="#2a2a2a", accent="#3b82f6",
                    bubble_out="#3b82f6", text_out="#ffffff", bubble_in="#2a2a2a", text="#f1f1f1",
                    subtext="#8b8b8b", selected="#2a3a56", hover="#272727", divider="#2a2a2a"),
    "Фиолет": dict(bg="#171719", sidebar="#1f1f23", panel="#1f1f23", input="#2a2a30", accent="#8b5cf6",
                   bubble_out="#7c3aed", text_out="#ffffff", bubble_in="#2a2a30", text="#f1f1f4",
                   subtext="#8d8d99", selected="#32295a", hover="#26262c", divider="#2a2a30"),
    "Discord": dict(bg="#323339", sidebar="#2c2d32", panel="#323339", input="#383a41", accent="#5865f2",
                    bubble_out="#5865f2", text_out="#ffffff", bubble_in="#3e3f45", text="#f5f5f6",
                    subtext="#a0a1a8", selected="#414248", hover="#36373e", divider="#3e3f45", radius=8),
    "Мята": dict(bg="#0f1715", sidebar="#141d1a", panel="#141d1a", input="#1d2926", accent="#10b981",
                 bubble_out="#0f9f6e", text_out="#ffffff", bubble_in="#1d2926", text="#ecfdf5",
                 subtext="#7fa396", selected="#1f3a32", hover="#19251f", divider="#1d2926", radius=20),
    "Мокка": dict(bg="#1c1917", sidebar="#231f1c", panel="#231f1c", input="#2e2824", accent="#f59e0b",
                  bubble_out="#b45309", text_out="#ffffff", bubble_in="#2e2824", text="#fafaf9",
                  subtext="#a8a29e", selected="#3b2e1c", hover="#292420", divider="#2e2824", radius=22),
    "Ночь": dict(bg="#0e1621", sidebar="#17212b", panel="#17212b", input="#242f3d", accent="#3a9be8",
                 bubble_out="#2b5278", text_out="#ffffff", bubble_in="#182533", text="#f5f5f5",
                 subtext="#7f91a4", selected="#2b5278", hover="#202b36", divider="#0b121a"),
    "OLED": dict(bg="#000000", sidebar="#0a0a0a", panel="#0a0a0a", input="#161616", accent="#3b82f6",
                 bubble_out="#2563eb", text_out="#ffffff", bubble_in="#1a1a1a", text="#eaeaea",
                 subtext="#7a7a7a", selected="#13213d", hover="#141414", divider="#1a1a1a"),
    "День": dict(bg="#eef1f4", sidebar="#ffffff", panel="#ffffff", input="#f1f3f5", accent="#3b82f6",
                 bubble_out="#3b82f6", text_out="#ffffff", bubble_in="#ffffff", text="#111827",
                 subtext="#8a949c", selected="#e3eefd", hover="#f3f4f6", divider="#e5e7eb"),
    "Сакура": dict(bg="#fdf0f4", sidebar="#fff7fa", panel="#fff7fa", input="#fbe3ea", accent="#e0527f",
                   bubble_out="#e0527f", text_out="#ffffff", bubble_in="#ffffff", text="#3a2630",
                   subtext="#a88592", selected="#fbd5e1", hover="#fdebf1", divider="#f3d3dd"),
}
DEFAULT = "Telegram"
AVATAR_COLORS = ["#e17076", "#7bc862", "#e5ca77", "#65aadd", "#a695e7", "#ee7aae", "#6ec9cb", "#faa774"]


def preset(name: str) -> dict:
    return {**_COMMON, **PRESETS.get(name, PRESETS[DEFAULT])}


def _full(c: str) -> str:
    return "#" + "".join(ch * 2 for ch in c[1:]) if len(c) == 4 else c


def blend(c1: str, c2: str, t: float) -> str:
    """Смешивает два hex-цвета: t=0 -> c1, t=1 -> c2."""
    c1, c2 = _full(c1), _full(c2)
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def luminance(c: str) -> float:
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def avatar_color(name: str) -> str:
    return AVATAR_COLORS[sum(map(ord, name or "?")) % len(AVATAR_COLORS)]


def initials(name: str) -> str:
    parts = (name or "?").replace("_", " ").split()
    return "".join(p[0] for p in parts[:2]).upper() or "?"


class Theme:
    """Данные темы. Стекла больше нет: все цвета берутся как есть."""

    glass = False          # осталось для совместимости: везде в клиенте это условие теперь ложно

    def __init__(self, data: dict | None = None):
        self.data = preset(DEFAULT)
        if data and not data.get("glass"):        # старые «стеклянные» темы из прошлой версии не переносим
            self.load_dict(data)

    def raw(self, key):
        return self.data[key]

    def __getitem__(self, key):
        return self.data[key]

    @property
    def dark(self) -> bool:
        return luminance(self.data["sidebar"]) < 0.5

    def edge(self, color=None):
        return color or self.data["divider"]

    def set(self, key, value):
        self.data[key] = value

    def apply_preset(self, name):
        self.data = preset(name)

    def load_dict(self, d: dict) -> int:
        """Принимает только известные ключи с корректными значениями. Возвращает число применённых."""
        n = 0
        for k, v in d.items():
            if k in COLOR_KEYS and isinstance(v, str) and HEX_RE.match(v):
                self.data[k] = v.lower()
            elif k == "radius" and isinstance(v, (int, float)) and not isinstance(v, bool):
                self.data[k] = max(0, min(30, int(v)))
            elif k == "font_size" and isinstance(v, (int, float)) and not isinstance(v, bool):
                self.data[k] = max(10, min(22, int(v)))
            elif k == "font" and isinstance(v, str) and v:
                self.data[k] = v
            else:
                continue
            n += 1
        return n


# ---------------- настройки приложения ----------------
DEFAULT_SETTINGS = {
    "notify_sound": True,      # звук нового сообщения
    "notify_popup": True,      # всплывающая плашка о новом сообщении
    "notify_preview": True,    # показывать текст в плашке
    "ring_sound": True,        # гудки и мелодия звонка
    "mic_gain": 100,           # усиление микрофона, %
    "out_gain": 100,           # громкость собеседника, %
    "in_device": "",           # имя микрофона ("" = по умолчанию)
    "out_device": "",          # имя динамиков ("" = по умолчанию)
    "show_time": True,         # время под сообщениями
    "compact": False,          # плотная вёрстка
    "bubble_width": 440,       # макс. ширина текста в сообщении, px
    "reconnect": True,         # переподключаться при обрыве
    "topmost": False,          # окно поверх остальных
}


class Config:
    def __init__(self, path=CONFIG_PATH):
        self.path = path
        self.data = {}
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            pass

    def get(self, key, default=None):
        return self.data.get(key, default)

    def s(self, key):
        """Значение настройки приложения (с запасным значением по умолчанию и проверкой типа)."""
        default = DEFAULT_SETTINGS[key]
        v = (self.data.get("settings") or {}).get(key, default)
        if isinstance(default, bool):
            return v if isinstance(v, bool) else default
        if isinstance(default, int):
            return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default
        return v if isinstance(v, str) else default

    def set_s(self, key, value, save=True):
        self.data.setdefault("settings", {})[key] = value
        if save:
            self.save()

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
