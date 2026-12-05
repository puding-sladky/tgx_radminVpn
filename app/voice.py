"""Звук: запись/воспроизведение голосовых сообщений и поток для голосовых звонков.

Нужны:  pip install sounddevice numpy
Без них мессенджер работает, но без записи голоса и звонков
(воспроизведение голосовых на Windows умеет и без них через winsound).
"""
import io
import math
import os
import queue
import sys
import tempfile
import threading
import time
import wave

try:
    import numpy as np
    import sounddevice as sd
    AUDIO_OK = True
except Exception:  # нет библиотек или нет PortAudio
    np = sd = None
    AUDIO_OK = False

try:
    import winsound
except ImportError:
    winsound = None

try:
    _DEFAULT_DEVICES = tuple(sd.default.device) if AUDIO_OK else (None, None)
except Exception:
    _DEFAULT_DEVICES = (None, None)

MIC_GAIN = 1.0               # множители из настроек (1.0 = без изменений)
OUT_GAIN = 1.0

RATE = 16000                 # 16 кГц, моно, 16 бит
CHUNK = 640                  # 40 мс звука на пакет
INSTALL_HINT = "Для звука установите: pip install sounddevice numpy"


def _level(pcm: bytes) -> float:
    """Громкость 0..1 для анимации."""
    if not pcm or not AUDIO_OK:
        return 0.0
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    return min(1.0, float(np.sqrt(np.mean(a * a))) / 6000.0)


def _gain(pcm: bytes, g: float) -> bytes:
    """Усиление/ослабление 16-битного звука с защитой от перегруза."""
    if abs(g - 1.0) < 0.02 or not pcm or not AUDIO_OK:
        return pcm
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) * g
    return np.clip(a, -32768, 32767).astype(np.int16).tobytes()


def set_gains(mic_percent: int, out_percent: int):
    global MIC_GAIN, OUT_GAIN
    MIC_GAIN = max(0.0, min(3.0, mic_percent / 100.0))
    OUT_GAIN = max(0.0, min(2.0, out_percent / 100.0))


def list_devices():
    """(микрофоны, динамики) — списки уникальных имён."""
    if not AUDIO_OK:
        return [], []
    ins, outs = [], []
    try:
        for d in sd.query_devices():
            if d["max_input_channels"] > 0 and d["name"] not in ins:
                ins.append(d["name"])
            if d["max_output_channels"] > 0 and d["name"] not in outs:
                outs.append(d["name"])
    except Exception:
        pass
    return ins, outs


def _find_device(name, kind):
    key = "max_input_channels" if kind == "in" else "max_output_channels"
    try:
        for i, d in enumerate(sd.query_devices()):
            if d["name"] == name and d[key] > 0:
                return i
    except Exception:
        pass
    return None


def apply_devices(in_name: str, out_name: str):
    """Выбор устройств по умолчанию для всех следующих потоков. Пустое имя = системное устройство."""
    if not AUDIO_OK:
        return
    i = _find_device(in_name, "in") if in_name else None
    o = _find_device(out_name, "out") if out_name else None
    try:
        sd.default.device = (i if i is not None else _DEFAULT_DEVICES[0],
                             o if o is not None else _DEFAULT_DEVICES[1])
    except Exception as e:
        print("Не удалось выбрать устройство:", e)


def _wav_bytes(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(pcm)
    return buf.getvalue()


# ---------------- голосовые сообщения ----------------
class VoiceRecorder:
    def __init__(self):
        self.recording = False
        self.start_t = 0.0
        self.level = 0.0
        self.error = ""
        self._chunks = []
        self._stream = None

    def start(self) -> bool:
        if not AUDIO_OK:
            self.error = INSTALL_HINT
            return False
        self._chunks = []
        try:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", callback=self._cb)
            self._stream.start()
        except Exception as e:
            self.error = f"Микрофон недоступен: {e}"
            return False
        self.recording = True
        self.start_t = time.time()
        return True

    def _cb(self, indata, frames, t, status):
        pcm = _gain(indata.tobytes(), MIC_GAIN)
        self._chunks.append(pcm)
        self.level = _level(pcm)

    def stop(self):
        """Возвращает (wav-байты, длительность в секундах)."""
        self.recording = False
        if self._stream:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        pcm = b"".join(self._chunks)
        self._chunks = []
        return _wav_bytes(pcm), len(pcm) / (2 * RATE)

    def cancel(self):
        self.stop()


_play_lock = threading.Lock()


def play_voice(wav_bytes: bytes) -> bool:
    """Проигрывает WAV. True, если удалось запустить воспроизведение."""
    try:
        if AUDIO_OK:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                rate = wf.getframerate()
                data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
            sd.play(data, rate)
            return True
        if winsound:
            path = os.path.join(tempfile.gettempdir(), "tgx_voice.wav")
            with open(path, "wb") as f:
                f.write(wav_bytes)
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
    except Exception as e:
        print("Ошибка воспроизведения:", e)
    return False


def stop_voice():
    try:
        if AUDIO_OK:
            sd.stop()
        elif winsound:
            winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass


# ---------------- звонки ----------------
class CallAudio:
    """Микрофон -> on_chunk(pcm) ; feed(pcm) -> динамики. Работает в реальном времени.

    Состояния как в Discord: muted — микрофон выключен, deafened — выключен ещё и звук собеседника
    (при этом микрофон тоже выключается, а при возврате звука возвращается прежнее состояние микрофона)."""

    MAX_BUF = RATE * 2 * 0.4        # не копим больше 400 мс (иначе растёт задержка)
    PRIME = CHUNK * 2 * 3           # начинаем играть, когда накопилось 120 мс

    def __init__(self, on_chunk):
        self.on_chunk = on_chunk
        self.muted = False
        self.deafened = False
        self._muted_before_deaf = False
        self.level_in = 0.0
        self.level_out = 0.0
        self.error = ""
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._dev_lock = threading.Lock()
        self._primed = False
        self._q = queue.Queue(maxsize=60)
        self._in = self._out = None
        self._sender = None
        self.running = False

    # ---------- мьют / заглушение ----------
    def toggle_mute(self):
        """Кнопка микрофона. Если звук заглушен — снимает заглушение и включает микрофон (как в Discord)."""
        if self.deafened:
            self.deafened = False
            self.muted = False
        else:
            self.muted = not self.muted
        self._after_state()

    def toggle_deafen(self):
        """Кнопка наушников: выключает звук собеседника и микрофон; повторное нажатие всё возвращает."""
        if self.deafened:
            self.deafened = False
            self.muted = self._muted_before_deaf
        else:
            self._muted_before_deaf = self.muted
            self.deafened = True
            self.muted = True
        self._after_state()

    def _after_state(self):
        if self.muted:
            self.level_in = 0.0
        if self.deafened:
            self.level_out = 0.0
            with self._lock:
                self._buf.clear()
                self._primed = False

    # ---------- потоки ----------
    def _open_in(self, device=None):
        s = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK,
                           device=device, callback=self._in_cb)
        s.start()
        return s

    def _open_out(self, device=None):
        s = sd.OutputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=CHUNK,
                            device=device, callback=self._out_cb)
        s.start()
        return s

    @staticmethod
    def _close(s):
        if s:
            try:
                s.stop()
                s.close()
            except Exception:
                pass

    def start(self) -> bool:
        if not AUDIO_OK:
            self.error = INSTALL_HINT
            return False
        try:
            self._in = self._open_in()
            self._out = self._open_out()
        except Exception as e:
            self.error = f"Нет доступа к звуку: {e}"
            self.stop()
            return False
        self.running = True
        self._sender = threading.Thread(target=self._send_loop, daemon=True)
        self._sender.start()
        return True

    def switch_input(self, name: str) -> bool:
        """Меняет микрофон прямо во время звонка. Пустое имя = системный по умолчанию."""
        if not self.running:
            return False
        idx = _find_device(name, "in") if name else _DEFAULT_DEVICES[0]
        with self._dev_lock:
            old, self._in = self._in, None
            self._close(old)
            try:
                self._in = self._open_in(idx)
            except Exception as e:
                self.error = f"Не удалось включить микрофон: {e}"
                return False
        return True

    def switch_output(self, name: str) -> bool:
        """Меняет динамики/наушники прямо во время звонка."""
        if not self.running:
            return False
        idx = _find_device(name, "out") if name else _DEFAULT_DEVICES[1]
        with self._dev_lock:
            old, self._out = self._out, None
            self._close(old)
            with self._lock:
                self._buf.clear()
                self._primed = False
            try:
                self._out = self._open_out(idx)
            except Exception as e:
                self.error = f"Не удалось включить динамики: {e}"
                return False
        return True

    def _in_cb(self, indata, frames, t, status):
        if self.muted or self.deafened:
            self.level_in = 0.0
            return
        pcm = _gain(indata.tobytes(), MIC_GAIN)
        self.level_in = _level(pcm)
        try:
            self._q.put_nowait(pcm)
        except queue.Full:
            pass

    def _send_loop(self):
        while True:
            pcm = self._q.get()
            if pcm is None:
                return
            try:
                self.on_chunk(pcm)
            except Exception:
                pass

    def _out_cb(self, outdata, frames, t, status):
        need = frames * 2
        if self.deafened:
            self.level_out = 0.0
            outdata[:] = np.zeros((frames, 1), dtype=np.int16)
            return
        with self._lock:
            if not self._primed and len(self._buf) >= self.PRIME:
                self._primed = True
            if self._primed and len(self._buf) >= need:
                data = bytes(self._buf[:need])
                del self._buf[:need]
            else:
                data = b"\x00" * need
                if self._primed:
                    self._primed = False   # буфер опустел — снова копим
        data = _gain(data, OUT_GAIN)
        self.level_out = _level(data)
        outdata[:] = np.frombuffer(data, dtype=np.int16).reshape(-1, 1)

    def feed(self, pcm: bytes):
        if self.deafened:
            return
        with self._lock:
            self._buf.extend(pcm)
            over = len(self._buf) - int(self.MAX_BUF)
            if over > 0:
                del self._buf[:over]

    def stop(self):
        self.running = False
        for s in (self._in, self._out):
            self._close(s)
        self._in = self._out = None
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass


class MicTest:
    """Живая шкала громкости микрофона для окна настроек."""

    def __init__(self):
        self.level = 0.0
        self.error = ""
        self._stream = None

    def start(self) -> bool:
        if not AUDIO_OK:
            self.error = INSTALL_HINT
            return False
        try:
            self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", callback=self._cb)
            self._stream.start()
        except Exception as e:
            self.error = f"Микрофон недоступен: {e}"
            self._stream = None
            return False
        return True

    def _cb(self, indata, frames, t, status):
        self.level = _level(_gain(indata.tobytes(), MIC_GAIN))

    @property
    def running(self):
        return self._stream is not None

    def stop(self):
        s, self._stream = self._stream, None
        self.level = 0.0
        if s:
            try:
                s.stop()
                s.close()
            except Exception:
                pass


_SOUNDS = {}


def _sound_path(name: str):
    here = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    for base in (here, getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(__file__))):
        if base and os.path.isfile(os.path.join(base, "sounds", name)):
            return os.path.join(base, "sounds", name)
    return None


def load_sound(name: str):
    """(массив int16, частота) из sounds/<name> или None, если файла/библиотек нет. Кэшируется."""
    if name in _SOUNDS:
        return _SOUNDS[name]
    res = None
    path = _sound_path(name)
    if path and AUDIO_OK:
        try:
            with wave.open(path, "rb") as wf:
                data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
                if wf.getnchannels() > 1:
                    data = data.reshape(-1, wf.getnchannels())
                res = (data, wf.getframerate())
        except Exception as e:
            print("Не удалось загрузить звук", name, e)
    _SOUNDS[name] = res
    return res


def notify_sound(busy: bool = False):
    """Сигнал о новом сообщении (sounds/notify.wav). busy=True (идёт звонок/воспроизведение) — не перебиваем звук."""
    snd = load_sound("notify.wav")
    if snd is not None:
        if not busy:
            try:
                sd.play(snd[0], snd[1])
            except Exception:
                pass
        return
    try:
        if winsound:
            winsound.MessageBeep(winsound.MB_OK)
        elif AUDIO_OK and not busy:
            t = np.arange(int(RATE * 0.16)) / RATE
            w = np.sin(2 * math.pi * 880 * t) * np.minimum(1, np.minimum(t, 0.16 - t) * 60)
            sd.play((w * 6000).astype(np.int16), RATE)
    except Exception:
        pass


class Ringer:
    """Гудки: «входящий» мелодичный, «исходящий» длинные гудки."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread = None

    def _tone(self, freqs, sec):
        t = np.arange(int(RATE * sec)) / RATE
        w = sum(np.sin(2 * math.pi * f * t) for f in freqs) / len(freqs)
        env = np.minimum(1, np.minimum(t, sec - t) * 40)       # без щелчков
        return (w * env * 9000).astype(np.int16)

    def _loop(self, kind):
        if not AUDIO_OK:
            return
        if kind == "incoming":
            snd = load_sound("ring.wav")
            if snd is not None:                      # свой рингтон, повторяется с паузой, пока не ответят
                data, rate = snd
                while not self._stop.is_set():
                    try:
                        sd.play(data, rate)
                    except Exception:
                        return
                    if self._stop.wait(len(data) / rate + 1.0):
                        return
                return
            pattern = [(self._tone([440, 480], 0.4), 0.2), (self._tone([440, 480], 0.4), 1.6)]
        else:
            pattern = [(self._tone([425], 1.0), 3.0)]
        while not self._stop.is_set():
            for tone, pause in pattern:
                try:
                    sd.play(tone, RATE)
                except Exception:
                    return
                if self._stop.wait(len(tone) / RATE + pause):
                    return

    def start(self, kind="incoming"):
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, args=(kind,), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if AUDIO_OK:
            try:
                sd.stop()
            except Exception:
                pass
