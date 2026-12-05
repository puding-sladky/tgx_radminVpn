"""Общий сетевой протокол клиента и сервера.

Кадр:  [4 байта: длина JSON][4 байта: длина бинарных данных][JSON][бинарные данные]
JSON хранит команду/событие, бинарная часть — голосовое сообщение или аватар.
"""
import json
import socket
import struct

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5050

_HEADER = struct.Struct(">II")
MAX_JSON = 1 * 1024 * 1024          # 1 МБ на JSON
MAX_BLOB = 30 * 1024 * 1024         # 30 МБ на бинарную часть (≈ 15 минут WAV 16 кГц)


class ProtocolError(Exception):
    pass


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(65536, n - len(buf)))
        if not chunk:
            raise ConnectionError("Соединение закрыто")
        buf.extend(chunk)
    return bytes(buf)


def send_frame(sock: socket.socket, obj: dict, blob: bytes = b"") -> None:
    data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_JSON or len(blob) > MAX_BLOB:
        raise ProtocolError("Слишком большой пакет")
    sock.sendall(_HEADER.pack(len(data), len(blob)) + data + blob)


def recv_frame(sock: socket.socket) -> tuple[dict, bytes]:
    json_len, blob_len = _HEADER.unpack(_recv_exact(sock, _HEADER.size))
    if json_len > MAX_JSON or blob_len > MAX_BLOB:
        raise ProtocolError("Слишком большой пакет")
    obj = json.loads(_recv_exact(sock, json_len).decode("utf-8"))
    blob = _recv_exact(sock, blob_len) if blob_len else b""
    return obj, blob
