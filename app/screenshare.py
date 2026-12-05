"""Демонстрация экрана: снимок -> уменьшение -> JPEG -> собеседнику.

Чтобы не лагало:
  * следующий кадр отправляется только после подтверждения (ack) предыдущего — очередь не копится, задержка не растёт;
  * снимок берётся ПОСЛЕ получения ack, поэтому собеседник всегда видит самый свежий кадр;
  * если экран не менялся, кадр не отправляется вообще;
  * качество и размер подстраиваются под скорость канала (по времени от отправки до подтверждения);
  * для снимков используется mss (в разы быстрее ImageGrab), если установлен: pip install mss
Нужен Pillow.
"""
import io
import sys
import threading
import time

try:
    from PIL import Image, ImageChops, ImageDraw, ImageGrab
    AVAILABLE = True
except Exception:
    AVAILABLE = False

try:
    import mss
except Exception:
    mss = None

if sys.platform == "win32":
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()   # иначе на экранах с масштабом 125–150% снимок обрезается
    except Exception:
        pass

HINT = "Для демонстрации экрана нужен Pillow: pip install pillow"
MIN_INTERVAL = 1 / 15          # не чаще 15 кадров/с
KEEPALIVE = 2.0               # экран не менялся — всё равно повторяем кадр раз в 2 с (вдруг первый потерялся)
ACK_TIMEOUT = 2.0              # нет подтверждения дольше — считаем, что оно потерялось, и продолжаем легче
# ступени качества: (макс. ширина кадра, JPEG-качество). Чем выше индекс, тем легче кадр.
LEVELS = [(1280, 62), (1280, 50), (1024, 50), (1024, 42), (800, 42), (640, 38)]
_DIFF_LUT = [255 if i > 10 else 0 for i in range(256)]


def _cursor_pos():
    """Положение курсора (только Windows), иначе None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    except Exception:
        return None


class _Grabber:
    """Снимок главного монитора. mss создаётся в том потоке, где им пользуются."""

    def __init__(self):
        self.sct = None
        self.use_mss = mss is not None
        self.left = self.top = 0

    def grab(self):
        if self.use_mss:
            try:
                if self.sct is None:
                    self.sct = mss.mss()
                mon = self.sct.monitors[1]
                self.left, self.top = mon["left"], mon["top"]
                shot = self.sct.grab(mon)
                return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            except Exception:
                self.use_mss, self.sct = False, None      # не вышло — дальше обычный ImageGrab
        self.left = self.top = 0
        return ImageGrab.grab().convert("RGB")

    def close(self):
        if self.sct is not None:
            try:
                self.sct.close()
            except Exception:
                pass
            self.sct = None


def _shrink(img, max_w, left=0, top=0):
    """Уменьшает кадр до max_w по ширине и рисует курсор (на снимке его нет)."""
    full_w = img.width
    scale = min(1.0, max_w / full_w)
    if scale < 1.0:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))),
                         Image.BILINEAR, reducing_gap=2.0)
    cur = _cursor_pos()
    if cur:
        x, y = (cur[0] - left) * scale, (cur[1] - top) * scale
        if 0 <= x < img.width and 0 <= y < img.height:
            pts = [(0, 0), (0, 17), (4, 13), (8, 21), (11, 20), (7, 12), (13, 12)]
            ImageDraw.Draw(img).polygon([(x + px, y + py) for px, py in pts], fill="white", outline="black")
    return img


def _jpeg(img, quality):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


def make_frame(quality=55, max_w=1280):
    """Один кадр целиком (для пробного снимка)."""
    g = _Grabber()
    try:
        return _jpeg(_shrink(g.grab(), max_w, g.left, g.top), quality)
    finally:
        g.close()


class ScreenSharer:
    def __init__(self, send):
        """send(jpeg_bytes) -> bool: отправляет кадр, возвращает False при обрыве."""
        self.send = send
        self.running = False
        self.error = ""
        self.level = 0
        self.rtt = 0.0
        self._ack = threading.Event()
        self._ack.set()
        self._sent_t = 0.0
        self._acked = False

    def start(self) -> bool:
        if not AVAILABLE:
            self.error = HINT
            return False
        try:
            make_frame()                       # пробный снимок: сразу видно, если экран недоступен
        except Exception as e:
            self.error = f"Не удалось снять экран: {e}"
            return False
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()
        return True

    def ack(self, dropped=False):
        """Собеседник показал кадр (или сервер его выбросил: dropped=True — канал перегружен)."""
        self.rtt = 0.8 if dropped else max(0.0, time.time() - self._sent_t)
        self._acked = True
        self._ack.set()

    def _adapt(self, fast):
        if self.rtt > 0.45 and self.level < len(LEVELS) - 1:
            self.level += 1
            return 0
        if self.rtt < 0.15:
            fast += 1
            if fast >= 10 and self.level > 0:
                self.level -= 1
                return 0
            return fast
        return 0

    def _loop(self):
        g = _Grabber()
        prev, last_sent, fast, errors = None, 0.0, 0, 0
        try:
            while self.running:
                if not self._ack.wait(0.25):               # ждём подтверждение предыдущего кадра
                    if time.time() - self._sent_t > ACK_TIMEOUT:
                        self.level = min(len(LEVELS) - 1, self.level + 1)
                        self._ack.set()
                    continue
                if self._acked:
                    self._acked = False
                    fast = self._adapt(fast)
                pause = last_sent + MIN_INTERVAL - time.time()
                if pause > 0:
                    time.sleep(pause)
                try:
                    max_w, quality = LEVELS[self.level]
                    img = _shrink(g.grab(), max_w, g.left, g.top)
                    errors = 0
                except Exception:
                    errors += 1
                    if errors > 20:
                        break
                    time.sleep(0.2)
                    continue
                thumb = img.resize((160, 90), Image.BILINEAR)
                if prev is not None and prev.size == thumb.size and time.time() - last_sent < KEEPALIVE and \
                        ImageChops.difference(thumb, prev).convert("L").point(_DIFF_LUT).getbbox() is None:
                    time.sleep(0.05)                       # экран не менялся — ничего не шлём
                    continue
                prev = thumb
                jpg = _jpeg(img, quality)
                self._ack.clear()
                self._sent_t = last_sent = time.time()
                try:
                    ok = self.send(jpg)
                except Exception:
                    ok = False
                if not ok:
                    break
        finally:
            self.running = False
            g.close()

    def stop(self):
        self.running = False
        self._ack.set()
