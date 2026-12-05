"""Эффект «жидкого стекла» для tkinter.

tkinter не умеет размывать то, что лежит под виджетом, поэтому стекло собирается из картинок:
  * фон-«аврора» — мягкие цветные пятна на градиенте (make_backdrop);
  * карточка — кусок этого же фона с тенью, матовой каймой, бликом по краю и ровной серединой
    (bake_card). Середина ровная намеренно: обычные виджеты внутри (текст, поля) не умеют быть
    прозрачными, и им нужен одноцветный фон. Весь «объём» живёт на краях карточки.
Нужны только Pillow и numpy.
"""
import tkinter as tk

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

try:
    from PIL import ImageTk
except Exception:          # в окружении без tkinter (тесты) картинки всё равно можно строить
    ImageTk = None

SS = 3  # во сколько раз увеличиваем маски для гладких краёв


def _rgb(c):
    c = c.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return np.array([int(c[i:i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def hex_of(arr):
    a = np.clip(np.round(arr), 0, 255).astype(int)
    return "#%02x%02x%02x" % tuple(a)


def mix(c1, c2, t):
    return hex_of(_rgb(c1) + (_rgb(c2) - _rgb(c1)) * t)


# ---------------------------------------------------------------- фон
def make_backdrop(w, h, base, blobs, dark=True, seed=7):
    """Фон окна w*h px. base — основной цвет, blobs — список цветов пятен."""
    w, h = max(64, int(w)), max(64, int(h))
    lw, lh = max(48, w // 8), max(32, h // 8)            # считаем в малом размере и растягиваем: быстро и гладко
    yy, xx = np.mgrid[0:lh, 0:lw].astype(np.float32)
    xx /= lw
    yy /= lh
    b = _rgb(base)
    k = (xx * 0.6 + yy * 0.4)[..., None]                 # лёгкий диагональный градиент основы
    end = b * 0.55 if dark else b * 0.94 + 255 * 0.06
    img = b + (end - b) * k
    rng = np.random.RandomState(seed)
    spots = [(0.16, 0.22, 0.42), (0.86, 0.14, 0.36), (0.72, 0.88, 0.46), (0.08, 0.92, 0.34), (0.5, 0.5, 0.30)]
    ar = w / h
    for i, (cx, cy, r) in enumerate(spots):
        col = _rgb(blobs[i % len(blobs)])
        d2 = ((xx - cx) * ar) ** 2 + (yy - cy) ** 2
        wgt = np.exp(-d2 / (2 * (r * 0.8) ** 2))[..., None]
        strength = (0.85 if dark else 0.75) * (1.0 if i < 4 else 0.55)
        img = img + (col - img) * wgt * strength
    img = img + rng.normal(0, 0.6, img.shape)            # чуть шума, чтобы не было полос
    im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")
    return im.resize((w, h), Image.BICUBIC)


def glass_fill(base, blobs, dark=True, level=60):
    """Цвет стеклянной середины: средний цвет фона, приглушённый к основе и чуть подсвеченный."""
    small = make_backdrop(96, 64, base, blobs, dark)
    avg = np.asarray(small, dtype=np.float32).reshape(-1, 3).mean(0)
    lv = max(0, min(100, level)) / 100.0
    c = avg + (_rgb(base) - avg) * (0.55 - 0.25 * lv)          # сильнее стекло — больше цвета фона
    c = c + ((_rgb("#ffffff") if not dark else _rgb("#9fb4ff")) - c) * (0.05 if dark else 0.55)
    return hex_of(c)


# ---------------------------------------------------------------- карточка
def _round_mask(size, box, radius):
    """Гладкая маска скруглённого прямоугольника (L, 0..255)."""
    w, h = size
    m = Image.new("L", (w * SS, h * SS), 0)
    x0, y0, x1, y1 = (v * SS for v in box)
    ImageDraw.Draw(m).rounded_rectangle((x0, y0, x1 - 1, y1 - 1), radius=max(0, radius * SS), fill=255)
    return m.resize((w, h), Image.LANCZOS)


def bake_card(backdrop, x, y, w, h, radius, pad, fill, dark=True, level=60, hi="#ffffff"):
    """Картинка карточки (w+2pad)x(h+2pad). Координаты — в пикселях окна, backdrop — фон целиком.
    level 0..100 — «сила стекла»: яркость каймы и насколько края подхватывают цвет фона."""
    W, H = w + 2 * pad, h + 2 * pad
    radius = max(2, min(radius, w // 2, h // 2))
    lv = max(0, min(100, level)) / 100.0
    crop = backdrop.crop((x - pad, y - pad, x - pad + W, y - pad + H)).convert("RGB")
    bg = np.asarray(crop, dtype=np.float32)

    # --- тень под карточкой
    sh = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + 7, pad + w, pad + h + 7), radius=radius, fill=255)
    sh = np.asarray(sh.filter(ImageFilter.GaussianBlur(11)), dtype=np.float32)[..., None] / 255.0
    out = bg * (1 - sh * (0.40 if dark else 0.20))

    mask = _round_mask((W, H), (pad, pad, pad + w, pad + h), radius)
    m = np.asarray(mask, dtype=np.float32)[..., None] / 255.0

    # --- матовое стекло: у края — размытый и подсвеченный фон, в глубине — ровная заливка
    blur = np.asarray(crop.filter(ImageFilter.GaussianBlur(16)), dtype=np.float32)
    hi_c = _rgb(hi)
    edge = blur + (hi_c - blur) * (0.16 + 0.14 * lv)
    band = min(11, max(2, min(w, h) // 4))               # ширина «живой» полосы у края
    inner = Image.new("L", (W, H), 0)
    ImageDraw.Draw(inner).rounded_rectangle((pad + band, pad + band, pad + w - band, pad + h - band),
                                            radius=max(2, radius - band), fill=255)
    inner = np.asarray(inner.filter(ImageFilter.GaussianBlur(band * 0.55)), dtype=np.float32)[..., None] / 255.0
    flat = np.broadcast_to(_rgb(fill), out.shape)
    glass = edge + (flat - edge) * inner
    out = out * (1 - m) + glass * m

    # --- блик по кромке: ярче сверху-слева, слабее снизу-справа
    ring = np.asarray(mask, dtype=np.float32) / 255.0
    inner_edge = Image.new("L", (W, H), 0)
    ImageDraw.Draw(inner_edge).rounded_rectangle((pad + 2, pad + 2, pad + w - 3, pad + h - 3),
                                                 radius=max(1, radius - 2), fill=255)
    ring = np.clip(ring - np.asarray(inner_edge, dtype=np.float32) / 255.0, 0, 1)[..., None]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    diag = np.clip(1 - ((xx - pad) / max(1, w) * 0.55 + (yy - pad) / max(1, h) * 0.45), 0, 1)
    diag = (0.25 + 0.75 * diag ** 1.6)[..., None]
    out = out + (hi_c - out) * ring * diag * (0.45 + 0.5 * lv)
    # тонкая тёмная линия снаружи кромки — отделяет стекло от фона
    outer = np.asarray(mask.filter(ImageFilter.MaxFilter(3)), dtype=np.float32)[..., None] / 255.0
    line = np.clip(outer - m, 0, 1)
    out = out * (1 - line * 0.18)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


# ---------------------------------------------------------------- менеджер стеклянной поверхности
class GlassSurface:
    """Хост-виджет (tk.Label) с фоном и набором карточек.

    Размеры карточек — в «логических» пикселях customtkinter; scale_fn() переводит их в настоящие.
    Внутренние фреймы создаёт make_inner(parent, fill) (обычно ctk.CTkFrame)."""
    PAD = 14     # запас вокруг карточки под тень
    INSET = 10   # отступ содержимого от края, чтобы углы не торчали за скругление

    def __init__(self, host, colors, scale_fn, make_inner, on_rebake=None):
        self.host, self.colors, self.scale_fn, self.make_inner = host, colors, scale_fn, make_inner
        self.cards = []
        self._bd = None
        self._photo = None
        self._job = None
        self._baking = False
        self._sig = None
        self.on_rebake = on_rebake
        host.bind("<Configure>", self._configure, add="+")

    def _wh(self, sync=False):
        if sync:       # update_idletasks внутри обработчика <Configure> опасен (вложенные события) — только из таймера
            self.host.update_idletasks()
        return max(1, self.host.winfo_width()), max(1, self.host.winfo_height())

    def _logical(self, sync=False):
        s = self.scale_fn() or 1.0
        W, H = self._wh(sync)
        return s, W, H

    def add_card(self, rect_fn, radius=28, fill=None):
        """rect_fn(W, H) -> (x, y, w, h) в логических px. Возвращает фрейм для содержимого."""
        fill = fill or self.colors["fill"]
        card = self.host.__class__(self.host, bd=0, highlightthickness=0, anchor="nw", bg=fill)
        inner = self.make_inner(card, fill)
        self.cards.append(dict(card=card, inner=inner, rect=rect_fn, r=radius, fill=fill, photo=None, geom=None))
        self.layout()
        return inner

    def layout(self):
        if getattr(self, "_in_layout", False):          # защита от рекурсии: place() может сам вызвать <Configure>
            return
        self._in_layout = True
        try:
            s, W, H = self._logical()
            Wl, Hl = W / s, H / s
            p = self.PAD
            for d in self.cards:
                x, y, w, h = d["rect"](Wl, Hl)
                w, h = max(40, w), max(40, h)
                d["geom"] = (x, y, w, h)
                key = (round(x * s), round(y * s), round(w * s), round(h * s), round(s * 100))
                if d.get("placed") == key:
                    continue
                d["placed"] = key
                d["card"].place(x=round((x - p) * s), y=round((y - p) * s),
                                width=round((w + 2 * p) * s), height=round((h + 2 * p) * s))
                # внутренний фрейм — виджет customtkinter: его place() запрещает width/height, поэтому зовём
                # базовый place tkinter напрямую и сами переводим логические px в физические
                inset = self.INSET
                tk.Place.place_configure(d["inner"], x=round((p + inset) * s), y=round((p + inset) * s),
                                         width=round((w - 2 * inset) * s), height=round((h - 2 * inset) * s))
        finally:
            self._in_layout = False

    def schedule(self):
        """Расставить карточки и (чуть позже) перерисовать стекло."""
        self.layout()
        if self._job:
            self.host.after_cancel(self._job)
        self._job = self.host.after(30, self.rebake)

    def _configure(self, e):
        self.layout()
        if self._job:
            self.host.after_cancel(self._job)
        self._job = self.host.after(140, self.rebake)

    def rebake(self):
        self._job = None
        if self._baking:
            return
        self._baking = True
        try:
            s, W, H = self._logical(sync=True)
            if W < 80 or H < 80 or ImageTk is None:
                return
            c = self.colors
            # размер и цвета те же, что при прошлой отрисовке — не трогаем картинки: смена картинки меняет
            # запрашиваемый размер виджета, а это снова вызывает <Configure> (замкнутый круг)
            sig = (W, H, round(s * 100), repr(sorted((k, str(v)) for k, v in c.items())),
                   tuple((d["geom"], d["r"], d["fill"]) for d in self.cards))
            if sig == self._sig and self._photo is not None:
                return
            self._sig = sig
            self._bd = make_backdrop(W, H, c["base"], c["blobs"], c["dark"])
            self._photo = ImageTk.PhotoImage(self._bd)
            self.host.configure(image=self._photo, anchor="nw")
            P = round(self.PAD * s)
            for d in self.cards:
                if not d["geom"]:
                    continue
                x, y, w, h = d["geom"]
                img = bake_card(self._bd, round(x * s), round(y * s), round(w * s), round(h * s),
                                round(d["r"] * s), P, d["fill"], c["dark"], c["level"], c["hi"])
                d["photo"] = ImageTk.PhotoImage(img)
                d["card"].configure(image=d["photo"])
            if self.on_rebake:
                self.on_rebake(self)
        except Exception as ex:                      # стекло — украшение: не роняем приложение
            print("Ошибка отрисовки стекла:", repr(ex))
        finally:
            self._baking = False

    @property
    def backdrop_photo(self):
        return self._photo
