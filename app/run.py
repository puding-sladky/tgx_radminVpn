"""Запуск тгx с автообновлением.

Пользователи открывают ЭТОТ файл (python run.py). Перед стартом он спрашивает у сервера, изменились ли файлы
программы, молча скачивает изменившиеся и только потом запускает клиент. Нет связи или что-то пошло не так —
запускается то, что уже лежит на диске. Ничего переустанавливать не нужно: достаточно закрыть и открыть заново.
"""
import hashlib
import json
import os
import re
import socket
import sys
import zlib

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

NAME_OK = re.compile(r"^[A-Za-z0-9_]+\.py$")
NEVER = {"run.py", "server.py", "demo.py", "tgbot.py"}     # сам лаунчер и серверные файлы не трогаем


def _server_addr():
    from protocol import DEFAULT_PORT
    host = ""
    try:
        with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
            host = str(json.load(f).get("host", "")).strip()
    except (OSError, ValueError):
        pass
    if not host:
        return None
    name, _, port = host.rpartition(":")
    if name and port.isdigit():
        return name, int(port)
    return host, DEFAULT_PORT


def _sha(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def check_updates(log=print):
    """Скачивает обновлённые файлы. Всё или ничего: пока все не скачаны и не проверены, на диске ничего не меняется."""
    try:
        from protocol import send_frame, recv_frame
        addr = _server_addr()
        if not addr:
            return []
        sock = socket.create_connection(addr, timeout=4)
        sock.settimeout(15)
        try:
            send_frame(sock, {"cmd": "update_manifest"})
            obj, _ = recv_frame(sock)
            files = obj.get("files") or {}
            new = {}
            for name, digest in files.items():
                if not NAME_OK.match(name) or name in NEVER or not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                    continue
                if _sha(os.path.join(HERE, name)) == digest:
                    continue                                    # этот файл уже свежий
                send_frame(sock, {"cmd": "update_file", "name": name})
                reply, blob = recv_frame(sock)
                data = zlib.decompress(blob) if blob and not reply.get("error") else b""
                if hashlib.sha256(data).hexdigest() != digest:
                    log(f"Обновление пропущено: {name} не прошёл проверку")
                    return []
                new[name] = data
        finally:
            sock.close()
        for name, data in new.items():                          # все файлы получены и проверены — пишем
            path = os.path.join(HERE, name)
            if os.path.exists(path):
                try:
                    os.replace(path, path + ".bak")             # на случай, если нужно откатиться
                except OSError:
                    pass
            with open(path + ".tmp", "wb") as f:
                f.write(data)
            os.replace(path + ".tmp", path)
        if new:
            log("Обновлено: " + ", ".join(sorted(new)))
        return sorted(new)
    except Exception as e:                                       # нет сети, сервер старый и т.п. — не страшно
        log(f"Обновление не проверено ({type(e).__name__}) — запускаю как есть")
        return []


if __name__ == "__main__":
    check_updates()
    import client
    client.MessengerClient().mainloop()
