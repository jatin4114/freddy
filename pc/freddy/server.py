"""Freddy's local web page and API on http://127.0.0.1:8765 (this PC only)."""
import io
import json
import logging
import math
import struct
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .config import WEB

log = logging.getLogger("freddy.server")
TYPES = {".html": "text/html; charset=utf-8", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
         ".ogg": "audio/ogg", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml",
         ".ico": "image/x-icon", ".webmanifest": "application/manifest+json"}


def chime_wav():
    """A soft three-note bell, the last fallback when no song is available."""
    sr, notes, out = 44100, [(659.25, 0.0), (783.99, 0.45), (987.77, 0.9)], []
    total = int(sr * 3.2)
    for i in range(total):
        t, v = i / sr, 0.0
        for f, start in notes:
            if t >= start:
                d = t - start
                v += math.sin(2 * math.pi * f * d) * math.exp(-2.2 * d) * 0.3
        out.append(int(max(-1, min(1, v)) * 32000))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(out)}h", *out))
    return buf.getvalue()


def make_handler(app):
    chime = chime_wav()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code, body, ctype="application/json"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
            elif isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _file(self, path: Path):
            if not path.is_file():
                return self._send(404, {"error": "not found"})
            self._send(200, path.read_bytes(), TYPES.get(path.suffix.lower(), "application/octet-stream"))

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                return self._file(WEB / "index.html")
            if u.path == "/alarm":
                return self._file(WEB / "alarm.html")
            if u.path == "/favicon.ico":                              # Teddy, the logo (brand/make_teddy.py)
                return self._file(WEB / "icons" / "favicon.ico")
            if u.path == "/manifest.webmanifest":
                return self._file(WEB / "manifest.webmanifest")
            if u.path.startswith("/icons/"):
                return self._file(WEB / "icons" / Path(u.path[len("/icons/"):]).name)    # no folders, no ..
            if u.path == "/chime.wav":
                return self._send(200, chime, "audio/wav")
            if u.path.startswith("/songs/"):
                name = Path(u.path[len("/songs/"):]).name          # no folders, no ..
                from urllib.parse import unquote
                return self._file(Path(app.cfg["songs_dir"]) / unquote(name))
            if u.path == "/camera.mjpg":
                return self._camera()
            if u.path == "/api/state":
                return self._send(200, app.state())
            if u.path == "/api/settings/schema":
                from .settings_schema import SCHEMA
                return self._send(200, {"groups": SCHEMA})
            if u.path == "/api/alarm/info":
                return self._send(200, app.alarm.info())
            if u.path == "/api/alarm/state":
                return self._send(200, {"state": app.alarm.state, "yt": app.alarm.yt_status()})
            return self._send(404, {"error": "not found"})

        def _host_ok(self):
            """Only requests addressed to this PC's own name for the dashboard. A web page that points its own domain
            at 127.0.0.1 (DNS rebinding) still sends its domain as Host, so it is refused here."""
            port = int(app.cfg["port"])
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _camera(self):
            """Live webcam view for the dashboard (multipart JPEG). Only for pages served from this PC."""
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            seq = None
            try:
                while True:
                    app.presence.want_view()
                    seq, jpg = app.presence.next_jpeg(seq, timeout=2.0)
                    if jpg is None:
                        continue                   # camera paused, at night or busy: keep the stream open
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                     + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass                               # the page was closed

        def do_POST(self):
            # The right Host (blocks DNS rebinding) and a custom header other websites cannot send (blocks CSRF).
            if not self._host_ok() or self.headers.get("X-Freddy") != "1":
                return self._send(403, {"error": "missing X-Freddy header"})
            n = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"error": "bad json"})
            path = urlparse(self.path).path
            try:
                result = app.api(path, body)
            except KeyError:
                return self._send(404, {"error": "unknown action"})
            except Exception as e:
                log.exception("api %s failed", path)
                return self._send(500, {"error": str(e)})
            return self._send(200, result if result is not None else {"ok": True})

    return Handler


def start_server(app):
    server = ThreadingHTTPServer(("127.0.0.1", int(app.cfg["port"])), make_handler(app))
    threading.Thread(target=server.serve_forever, daemon=True, name="web").start()
    return server
