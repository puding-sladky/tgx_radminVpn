"""Картинки подарков: рисуются кодом через PIL, скачивать ничего не нужно."""
import functools
import math

from PIL import Image, ImageDraw

# редкость -> (подпись, цвет)
RARITIES = {
    "common": ("Обычный", "#8a94a6"),
    "rare": ("Редкий", "#3b82f6"),
    "epic": ("Эпический", "#a855f7"),
    "legendary": ("Легендарный", "#f5b301"),
}


# фон каждого подарка: (цвет в центре, цвет по краям)
BACKGROUNDS = {
    "heart": ("#7a5cc4", "#2c1b52"), "star": ("#3f6fd8", "#111f52"), "diamond": ("#8a3fb0", "#2a0f45"),
    "crown": ("#b3364a", "#3d0b1c"), "clover": ("#d9b35a", "#6b4a12"), "cake": ("#4fb6c9", "#12495c"),
    "potion": ("#2f9e8f", "#0b3a3a"), "rocket": ("#34417a", "#0a0e24"), "octopus": ("#f08a5d", "#7a2f3a"),
    "bear": ("#5fa86a", "#173f2b"), "axolotl": ("#4aa3df", "#14306b"),
}


def _background(key, s):
    """Радиальный градиент с узором из блёсток, обрезанный по скруглённому квадрату."""
    inner, outer = BACKGROUNDS.get(key, ("#4a5070", "#171a2b"))
    mask = Image.radial_gradient("L").resize((s, s))              # 0 в центре, 255 по краям
    bg = Image.composite(Image.new("RGBA", (s, s), outer), Image.new("RGBA", (s, s), inner),
                         mask.point(lambda v: min(255, int(v * 1.35))))
    pattern = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    p = ImageDraw.Draw(pattern)
    for radius, count, size in ((196, 10, 18), (272, 14, 13), (340, 16, 10)):     # кольца вокруг центра
        for i in range(count):
            a = 2 * math.pi * i / count + radius
            x, y = s / 2 + radius * math.cos(a), s / 2 + radius * math.sin(a)
            p.polygon(_star(x, y, size, size // 3, 4), fill=(255, 255, 255, 55))
    bg.alpha_composite(pattern)
    shape = Image.new("L", (s, s), 0)
    ImageDraw.Draw(shape).rounded_rectangle((8, 8, s - 8, s - 8), radius=96, fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(bg, mask=shape)
    return out


def _star(cx, cy, r_out, r_in, n=5):
    pts = []
    for i in range(n * 2):
        a = math.pi * i / n - math.pi / 2
        r = r_out if i % 2 == 0 else r_in
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def _heart(cx, cy, k):
    pts = []
    for i in range(100):
        a = 2 * math.pi * i / 100
        x = 16 * math.sin(a) ** 3
        y = 13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)
        pts.append((cx + x * k, cy - y * k))
    return pts


def _oval(d, x, y, rx, ry, fill):
    d.ellipse((x - rx, y - ry, x + rx, y + ry), fill=fill)


def _face(d, y, gap=48):
    """Глазки-бусинки, румянец и улыбка плюшевой игрушки."""
    for x in (256 - gap, 256 + gap):
        _oval(d, x, y, 17, 20, "#241a2e")
        _oval(d, x - 5, y - 7, 6, 6, "#ffffff")
        _oval(d, x + (-30 if x < 256 else 30), y + 34, 20, 11, "#ff8fa3")
    d.arc((232, y + 12, 280, y + 52), 20, 160, fill="#241a2e", width=8)


def _extra(d, key):
    """Вторая часть коллекции. Возвращает False, если такого ключа нет."""
    if key == "clover":
        d.line((256, 270, 300, 430), fill="#2b8a3e", width=22)
        for x, y in ((190, 190), (322, 190), (190, 312), (322, 312)):
            _oval(d, x, y, 76, 76, "#51cf66")
            _oval(d, x, y, 38, 38, "#69db7c")
        _oval(d, 256, 251, 30, 30, "#2f9e44")
    elif key == "cake":
        d.rounded_rectangle((110, 260, 402, 400), radius=30, fill="#e8a87c")
        d.rounded_rectangle((110, 240, 402, 300), radius=28, fill="#ff8fab")
        for x in range(140, 400, 58):
            _oval(d, x, 298, 24, 26, "#ff8fab")
        d.rectangle((244, 160, 268, 240), fill="#74c0fc")
        _oval(d, 256, 134, 18, 28, "#ffd43b")
    elif key == "potion":
        d.rectangle((222, 120, 290, 220), fill="#c5d8ff")
        d.rounded_rectangle((208, 94, 304, 134), radius=12, fill="#a9754f")
        _oval(d, 256, 300, 130, 124, "#c5d8ff")
        d.chord((142, 192, 370, 408), 345, 195, fill="#7950f2")
        d.polygon(_star(256, 324, 52, 22), fill="#ffe066")
        _oval(d, 200, 250, 16, 26, "#ffffff")
    elif key == "rocket":
        d.polygon([(220, 370), (256, 450), (292, 370)], fill="#ff922b")
        d.polygon([(180, 270), (110, 390), (200, 360)], fill="#fa5252")
        d.polygon([(332, 270), (402, 390), (312, 360)], fill="#fa5252")
        d.ellipse((176, 76, 336, 390), fill="#e9ecef")
        _oval(d, 256, 200, 48, 48, "#495057")
        _oval(d, 256, 200, 34, 34, "#4dd4ff")
    elif key == "octopus":
        for x in (140, 198, 256, 314, 372):
            d.rounded_rectangle((x - 28, 280, x + 28, 420), radius=28, fill="#9775fa")
        _oval(d, 256, 238, 144, 138, "#b197fc")
        _face(d, 250)
    elif key == "bear":
        for x in (150, 362):
            _oval(d, x, 150, 58, 58, "#b9805a")
            _oval(d, x, 150, 30, 30, "#f1c7a0")
        _oval(d, 256, 270, 156, 144, "#c68e65")
        _oval(d, 256, 322, 74, 54, "#f1c7a0")
        _oval(d, 256, 296, 22, 15, "#241a2e")
        _face(d, 242, 70)
    elif key == "axolotl":
        for y, dy in ((180, -56), (256, 0), (330, 46)):
            for x, tip in ((150, 82), (362, 430)):
                d.line((x, y, tip, y + dy), fill="#f06595", width=30)
                _oval(d, tip, y + dy, 24, 24, "#f06595")
        _oval(d, 256, 262, 142, 120, "#ffb3cd")
        _face(d, 252, 66)
    else:
        return False
    return True


@functools.lru_cache(maxsize=64)              # одна и та же картинка рисуется только один раз
def gift_image(key: str, rarity: str, size: int = 256) -> Image.Image:
    """Квадратная RGBA-картинка подарка. key — ключ из GIFT_CATALOG (database.py)."""
    s = 512                                      # рисуем крупно и уменьшаем — края получаются гладкими
    color = RARITIES.get(rarity, RARITIES["common"])[1]
    img = _background(key, s)
    ImageDraw.Draw(img).rounded_rectangle((8, 8, s - 8, s - 8), radius=96, outline=color, width=14)  # рамка редкости
    d = f = ImageDraw.Draw(img)
    if key == "heart":
        f.polygon(_heart(256, 244, 10.5), fill="#ff4d6d")
        f.ellipse((160, 170, 210, 210), fill="#ffb3c1")
    elif key == "star":
        f.polygon(_star(256, 268, 180, 76), fill="#ffd43b")
        f.polygon(_star(256, 268, 100, 42), fill="#ffec99")
    elif key == "diamond":
        f.polygon([(160, 130), (352, 130), (420, 212), (256, 420), (92, 212)], fill="#4dd4ff")
        f.polygon([(160, 130), (206, 212), (92, 212)], fill="#a5ecff")
        f.polygon([(206, 212), (306, 212), (256, 420)], fill="#8be3ff")
        f.polygon([(256, 130), (306, 212), (206, 212)], fill="#d6f7ff")
    elif key == "crown":
        f.polygon([(108, 360), (90, 160), (184, 250), (256, 120), (328, 250), (422, 160), (404, 360)],
                  fill="#f5b301")
        f.rounded_rectangle((108, 350, 404, 400), radius=14, fill="#d99100")
        for x, y in ((90, 160), (256, 120), (422, 160)):
            f.ellipse((x - 24, y - 24, x + 24, y + 24), fill="#ffe066")
        f.ellipse((230, 280, 282, 332), fill="#e5484d")
    elif not _extra(d, key):                     # неизвестный ключ — простой ромб
        f.polygon([(256, 100), (400, 256), (256, 412), (112, 256)], fill=color)
    for x, y, r in ((120, 118, 22), (400, 110, 14), (410, 400, 20)):     # блёстки
        d.polygon(_star(x, y, r, r // 3, 4), fill="#ffffff")
    return img.resize((size, size), Image.LANCZOS)
