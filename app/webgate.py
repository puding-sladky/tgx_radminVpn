"""Веб-шлюз для телефонов (iPhone / Android).

Что делает:
  * отдаёт мобильную версию мессенджера (папка web/) по http://<адрес сервера>:8080 ;
  * мост WebSocket <-> обычный TCP-порт сервера: браузер шлёт и получает те же кадры, что и программа
    для компьютера, поэтому сервер и база остаются прежними.

Нужен только стандартный Python. Для микрофона в Safari страница обязана открываться по https —
либо положите рядом cert.pem и key.pem (тогда включится https на порту 8443), либо пустите
порт 8080 через туннель (см. README.txt, раздел «iPhone»).
"""
import base64
import hashlib
import http.server
import os
import socket
import ssl
import struct
import sys
import threading

from protocol import _HEADER, _recv_exact, MAX_JSON, MAX_BLOB

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WS_MESSAGE = MAX_JSON + MAX_BLOB + 16
PING_EVERY = 25                      # секунд; чтобы туннели и роутеры не рвали «молчащее» соединение

HERE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))


def _web_dir() -> str:
    for base in (HERE, getattr(sys, "_MEIPASS", None), os.path.dirname(os.path.abspath(__file__))):
        if base and os.path.isfile(os.path.join(base, "web", "index.html")):
            return os.path.join(base, "web")
    return os.path.join(HERE, "web")


WEB_DIR = _web_dir()
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".webmanifest": "application/manifest+json", ".png": "image/png", ".svg": "image/svg+xml",
         ".ico": "image/x-icon", ".mp3": "audio/mpeg", ".wav": "audio/wav"}


def _read_exact(f, n: int) -> bytes:
    out = bytearray()
    while len(out) < n:
        chunk = f.read(n - len(out))
        if not chunk:
            raise ConnectionError("WebSocket закрыт")
        out.extend(chunk)
    return bytes(out)


def _unmask(data: bytes, mask: bytes) -> bytes:
    if not data:
        return data
    n = len(data)
    key = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big")


def _ws_frame(opcode: int, payload: bytes = b"") -> bytes:
    n = len(payload)
    if n < 126:
        head = struct.pack("!BB", 0x80 | opcode, n)
    elif n < 65536:
        head = struct.pack("!BBH", 0x80 | opcode, 126, n)
    else:
        head = struct.pack("!BBQ", 0x80 | opcode, 127, n)
    return head + payload


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "tgx"

    def log_message(self, *a):
        pass

    # ---------- обычные страницы ----------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/ws" and "websocket" in self.headers.get("Upgrade", "").lower():
            return self._bridge()
        if path in ("", "/"):
            path = "/index.html"
        full = os.path.normpath(os.path.join(WEB_DIR, path.lstrip("/")))
        if not full.startswith(os.path.normpath(WEB_DIR) + os.sep) or not os.path.isfile(full):
            body = b"404"
            self.send_response(404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        with open(full, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", TYPES.get(os.path.splitext(full)[1].lower(), "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # ---------- WebSocket <-> TCP ----------
    def _bridge(self):
        key = self.headers.get("Sec-WebSocket-Key", "")
        if not key:
            self.send_error(400)
            return
        accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self.wfile.flush()
        self.close_connection = True
        sock = self.connection
        sock.settimeout(None)
        try:
            tcp = socket.create_connection(("127.0.0.1", self.server.tcp_port), timeout=5)
        except OSError:
            self._safe_send(sock, threading.Lock(), _ws_frame(0x8, struct.pack("!H", 1011)))
            return
        tcp.settimeout(None)
        tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        wlock = threading.Lock()
        closed = threading.Event()

        def down():                      # сервер -> браузер: кадр целиком одним бинарным сообщением
            try:
                while not closed.is_set():
                    head = _recv_exact(tcp, _HEADER.size)
                    jl, bl = _HEADER.unpack(head)
                    if jl > MAX_JSON or bl > MAX_BLOB:
                        break
                    body = _recv_exact(tcp, jl + bl)
                    with wlock:
                        sock.sendall(_ws_frame(0x2, head + body))
            except Exception:
                pass
            closed.set()
            try:
                with wlock:
                    sock.sendall(_ws_frame(0x8, struct.pack("!H", 1000)))
            except Exception:
                pass
            for s in (tcp, sock):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

        def pinger():
            while not closed.wait(PING_EVERY):
                try:
                    with wlock:
                        sock.sendall(_ws_frame(0x9))
                except Exception:
                    return

        threading.Thread(target=down, daemon=True).start()
        threading.Thread(target=pinger, daemon=True).start()
        f = self.rfile
        msg, msg_op = bytearray(), None
        try:
            while not closed.is_set():
                b1, b2 = _read_exact(f, 2)
                fin, op, masked, ln = b1 & 0x80, b1 & 0x0F, b2 & 0x80, b2 & 0x7F
                if ln == 126:
                    ln = struct.unpack("!H", _read_exact(f, 2))[0]
                elif ln == 127:
                    ln = struct.unpack("!Q", _read_exact(f, 8))[0]
                if ln > MAX_WS_MESSAGE:
                    break
                mask = _read_exact(f, 4) if masked else None
                data = _read_exact(f, ln) if ln else b""
                if mask:
                    data = _unmask(data, mask)
                if op == 0x8:            # close
                    break
                if op == 0x9:            # ping -> pong
                    with wlock:
                        sock.sendall(_ws_frame(0xA, data))
                    continue
                if op == 0xA:
                    continue
                if op in (0x1, 0x2):
                    msg, msg_op = bytearray(data), op
                elif op == 0x0:
                    msg.extend(data)
                if len(msg) > MAX_WS_MESSAGE:
                    break
                if fin and msg_op == 0x2 and msg:
                    tcp.sendall(bytes(msg))      # кадр уже собран браузером в нужном формате
                if fin:
                    msg, msg_op = bytearray(), None
        except Exception:
            pass
        closed.set()
        for s in (tcp,):
            try:
                s.close()
            except OSError:
                pass

    @staticmethod
    def _safe_send(sock, lock, data):
        try:
            with lock:
                sock.sendall(data)
        except Exception:
            pass


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    tcp_port = 5050


def _lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "IP-вашего-компьютера"


def _serve(httpd):
    try:
        httpd.serve_forever()
    except Exception as e:
        print("Веб-шлюз остановлен:", e)


def start(tcp_port: int, http_port: int = 8080, https_port: int = 8443):
    """Запускает шлюз в фоновых потоках. Бросает исключение, если нет папки web/ или порт занят."""
    if not os.path.isfile(os.path.join(WEB_DIR, "index.html")):
        raise FileNotFoundError(f"нет {os.path.join(WEB_DIR, 'index.html')}")
    ip = _lan_ip()
    httpd = _Server(("0.0.0.0", http_port), Handler)
    httpd.tcp_port = tcp_port
    threading.Thread(target=_serve, args=(httpd,), daemon=True).start()
    print(f"Версия для телефона: http://{ip}:{http_port}  (чаты и текст; для микрофона нужен https — см. README)")
    cert, key = os.path.join(HERE, "cert.pem"), os.path.join(HERE, "key.pem")
    if os.path.isfile(cert) and os.path.isfile(key):
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            hs = _Server(("0.0.0.0", https_port), Handler)
            hs.tcp_port = tcp_port
            hs.socket = ctx.wrap_socket(hs.socket, server_side=True)
            threading.Thread(target=_serve, args=(hs,), daemon=True).start()
            print(f"Версия для телефона по https: https://{ip}:{https_port}")
        except Exception as e:
            print("https для телефона не запущен:", e)
