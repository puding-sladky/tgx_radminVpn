"""Музыка в профиле — серверная часть.
Хранит один «трек профиля» на пользователя в profile_music.json рядом с server_data.db.
Отдельный файл, поэтому database.py трогать не нужно."""
import json
import os
import re
import threading

PATH = "profile_music.json"        # в рабочей папке сервера — рядом с server_data.db (в демо это demo_data)

_ID_RE = re.compile(r"^[0-9A-Za-z_:\-]{1,40}$")


def clean(track):
    """Проверяет трек, присланный клиентом. Возвращает чистый dict или None, если это мусор."""
    if not isinstance(track, dict):
        return None
    tid = str(track.get("id", "")).strip()
    title = str(track.get("title", "")).strip()[:120]
    if not _ID_RE.match(tid) or not title:
        return None
    cover = str(track.get("cover", "") or "").strip()
    if cover and not (cover.startswith("https://") and len(cover) <= 300):
        cover = ""
    dur = track.get("dur", 0)
    dur = float(dur) if isinstance(dur, (int, float)) and not isinstance(dur, bool) and 0 <= dur <= 36000 else 0.0
    return {"id": tid, "title": title, "artist": str(track.get("artist", "")).strip()[:120],
            "cover": cover, "dur": round(dur, 1)}


class ProfileMusic:
    def __init__(self, path=PATH):
        self.path = path
        self.lock = threading.Lock()
        self.data = {}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                self.data = loaded
        except (OSError, ValueError):
            pass

    def get(self, user):
        with self.lock:
            return self.data.get((user or "").lower())

    def set(self, user, track):
        """track=None — убрать музыку из профиля."""
        key = (user or "").lower()
        with self.lock:
            if track is None:
                self.data.pop(key, None)
            else:
                self.data[key] = track
            self._save()

    def _save(self):
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
        except OSError:
            pass
