"""The phone's live camera: straight over the home Wi-Fi, or through Supabase when the phone is away.

Wi-Fi: a websocket on this PC (port `remote_port`), answering only addresses on the local network (and Tailscale's
100.64/10), and only with the secret in data/remote.token, which the phone reads from pc_state (owner-only in
Supabase). It sends JPEG frames as binary messages and a JSON status every few seconds. The phone may send
{"fps": n, "width": w, "pause": bool, "camera_paused": bool}.

Supabase: while the phone asks for it (command `camera/cloud`, renewed every ~45 s), small frames are broadcast on the
private Realtime channel `freddy-cam`, which only the signed-in owner may read.

Frames come from the same camera the face check uses (no second capture), so watching never changes what the alarm
sees. Nothing is written to disk.
"""
import base64
import ipaddress
import json
import logging
import secrets
import socket
import threading
import time

import cv2
import numpy as np
import requests

from .config import DATA

log = logging.getLogger("freddy.remote")
logging.getLogger("websockets").setLevel(logging.WARNING)   # it logs every connect and close
TOKEN_FILE = DATA / "remote.token"
CLOUD_TOPIC = "freddy-cam"
LAN_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10",
                                                "127.0.0.0/8", "169.254.0.0/16")]


def token():
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return TOKEN_FILE.read_text(encoding="utf-8").strip()


def new_token():
    """A new secret for the Wi-Fi camera: phones with the old one are refused from now on."""
    TOKEN_FILE.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    return token()


def lan_ips():
    """This PC's addresses on the local network (no traffic is sent: a UDP connect only picks the route)."""
    ips = set()
    for probe in ("192.168.0.1", "10.0.0.1", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 80))
                ips.add(s.getsockname()[0])
        except OSError:
            pass
    try:
        ips.update(a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    return sorted(ip for ip in ips if is_local(ip) and not ip.startswith("127.") and not ip.startswith("169.254."))


def is_local(ip):
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
        if a.version == 6:
            return a.is_loopback or a.is_link_local or a.is_private
        return any(a in n for n in LAN_NETS)
    except ValueError:
        return False


def shrink(jpg, width, quality):
    """Re-encode a frame smaller for the phone."""
    img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return jpg
    h, w = img.shape[:2]
    if width and width < w:
        img = cv2.resize(img, (int(width), int(h * width / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(quality)])
    return buf.tobytes() if ok else jpg


class Remote:
    def __init__(self, app):
        self.app = app
        self.lan_viewers = {}                # id -> {"ip", "since"}
        self.cloud_until = 0.0               # broadcast frames to Supabase until then
        self.cloud_since = None
        self.cloud_frames = 0
        self.status = "off"
        self._lock = threading.Lock()
        self._sockets = {}                   # id -> open Wi-Fi websocket, closed when the secret changes
        self._cloud_thread = None
        self._lan = (0.0, [])

    # ---- shared ----------------------------------------------------------------
    @property
    def cfg(self):
        return self.app.cfg

    def camera_status(self):
        p = self.app.presence
        return {"type": "status", "camera": p.status, "paused": bool(self.cfg["camera_paused"]), "quiet": p.quiet,
                "present": p.present, "alarm": self.app.alarm.state, "at": time.strftime("%H:%M:%S")}

    def lan(self):
        if time.time() - self._lan[0] > 60:
            self._lan = (time.time(), lan_ips())
        return self._lan[1]

    def info(self):
        """For pc_state (the phone) and the dashboard."""
        port = int(self.cfg.get("remote_port", 8766))
        return {"camera": bool(self.cfg.get("remote_camera", True)), "cloud": bool(self.cfg.get("remote_camera_cloud", True)),
                "cloud_fps": self.cfg.get("remote_cloud_fps", 2), "port": port, "status": self.status,
                "lan": [f"ws://{ip}:{port}/camera" for ip in self.lan()],
                "watching": [{"via": "wifi", "ip": v["ip"], "since": v["since"]} for v in list(self.lan_viewers.values())]
                + ([{"via": "supabase", "since": self.cloud_since}] if self.cloud_active else [])}

    def _event(self, text):
        log.info(text)
        self.app.db.log("camera", text)

    # ---- Wi-Fi -------------------------------------------------------------------
    def start(self):
        threading.Thread(target=self._serve, daemon=True, name="remote").start()

    def _serve(self):
        from websockets.sync.server import serve
        port = int(self.cfg.get("remote_port", 8766))

        def check(conn, request):
            ip = conn.remote_address[0] if conn.remote_address else ""
            if not is_local(ip):
                return conn.respond(403, "local network only\n")
            path, _, query = request.path.partition("?")
            given = dict(p.partition("=")[::2] for p in query.split("&") if p).get("t", "")
            if path != "/camera" or not secrets.compare_digest(given, token()):
                return conn.respond(403, "forbidden\n")
            if not self.cfg.get("remote_camera", True):
                return conn.respond(423, "live camera to the phone is switched off on the PC\n")
            return None

        while True:
            try:
                with serve(self._client, "0.0.0.0", port, process_request=check, max_size=2 ** 16,
                           compression=None, ping_interval=20, ping_timeout=20) as server:
                    self.status = f"listening on port {port}"
                    log.info("phone camera socket on port %s (%s)", port, ", ".join(lan_ips()) or "no LAN address")
                    server.serve_forever()
            except OSError as e:
                self.status = f"port {port} busy: {e}"
                log.warning("phone camera socket: %s", e)
            time.sleep(30)

    def _client(self, ws):
        cid, ip = id(ws), ws.remote_address[0]
        opts = {"fps": 8, "width": 640, "quality": 70, "pause": False}
        with self._lock:
            first = not self.lan_viewers
            self.lan_viewers[cid] = {"ip": ip, "since": time.strftime("%H:%M:%S")}
            self._sockets[cid] = ws
        self._event(f"phone watching the camera over Wi-Fi ({ip})")
        stop = threading.Event()

        def reader():
            try:
                for msg in ws:
                    if isinstance(msg, bytes):
                        continue
                    try:
                        m = json.loads(msg)
                    except ValueError:
                        continue
                    if "fps" in m:
                        opts["fps"] = max(1, min(15, int(m["fps"])))
                    if "width" in m:
                        opts["width"] = max(160, min(1280, int(m["width"])))
                    if "quality" in m:
                        opts["quality"] = max(30, min(90, int(m["quality"])))
                    if "pause" in m:
                        opts["pause"] = bool(m["pause"])
                    if "camera_paused" in m:
                        self.app.cfg.update({"camera_paused": bool(m["camera_paused"])})
                        self._event(f"camera {'paused' if m['camera_paused'] else 'resumed'} from the phone")
                        self.app.cloud.kick()
                    ws.send(json.dumps(self.camera_status()))
            except Exception:
                pass
            finally:
                stop.set()

        threading.Thread(target=reader, daemon=True, name="remote-read").start()
        seq, last_status, last_frame = None, 0.0, 0.0
        p = self.app.presence
        try:
            ws.send(json.dumps(self.camera_status()))
            while not stop.is_set() and self.cfg.get("remote_camera", True):
                now = time.time()
                if now - last_status > 3:
                    ws.send(json.dumps(self.camera_status()))
                    last_status = now
                if opts["pause"]:
                    stop.wait(0.3)
                    continue
                p.want_view()
                seq, jpg = p.next_jpeg(seq, timeout=1.0)
                if jpg is None or time.time() - last_frame < 1 / opts["fps"]:
                    continue
                last_frame = time.time()
                ws.send(shrink(jpg, opts["width"], opts["quality"]))
        except Exception:
            pass
        finally:
            stop.set()
            with self._lock:
                self.lan_viewers.pop(cid, None)
                self._sockets.pop(cid, None)
            try:
                ws.close()
            except Exception:
                pass
            self._event(f"phone stopped watching over Wi-Fi ({ip})")

    def rotate(self):
        """New camera secret (dashboard button, phone command `remote/rotate`, and each new phone sign-in). Open
        Wi-Fi streams are closed; the phone reads the new secret from pc_state and reconnects."""
        new_token()
        with self._lock:
            socks = list(self._sockets.values())
        for ws in socks:
            try:
                ws.close(1008, "new secret")
            except Exception:
                pass
        self._event("camera secret changed" + (f"; closed {len(socks)} stream(s)" if socks else ""))
        self.app.cloud.kick()
        return {"ok": True, "closed": len(socks)}

    # ---- Supabase ------------------------------------------------------------------
    @property
    def cloud_active(self):
        return time.time() < self.cloud_until

    def cloud_watch(self, seconds=60, on=True):
        """Called by the phone's `camera/cloud` command; renewing it keeps the frames coming."""
        if not on:
            self.cloud_until = 0
            return {"ok": True, "watching": False}
        if not self.cfg.get("remote_camera", True) or not self.cfg.get("remote_camera_cloud", True):
            return {"ok": False, "error": "live camera through Supabase is switched off on the PC"}
        was = self.cloud_active
        self.cloud_until = time.time() + max(10, min(120, float(seconds)))
        if not was:
            self.cloud_since, self.cloud_frames = time.strftime("%H:%M:%S"), 0
            self._event("phone watching the camera through Supabase")
        if not (self._cloud_thread and self._cloud_thread.is_alive()):
            self._cloud_thread = threading.Thread(target=self._cloud_loop, daemon=True, name="remote-cloud")
            self._cloud_thread.start()
        return {"ok": True, "watching": True, "topic": CLOUD_TOPIC, **self.camera_status()}

    def _broadcast(self, event, payload):
        c = self.app.cloud
        r = requests.post(c.url + "/realtime/v1/api/broadcast",
                          headers={"apikey": c.key, "Authorization": f"Bearer {c.key}"},
                          json={"messages": [{"topic": CLOUD_TOPIC, "event": event, "payload": payload, "private": True}]},
                          timeout=10)
        if r.status_code >= 300:
            raise RuntimeError(f"broadcast {r.status_code}: {r.text[:200]}")

    def _cloud_loop(self):
        p, seq, last_status, errors = self.app.presence, None, 0.0, 0
        while self.cloud_active and self.cfg.get("remote_camera", True) and self.cfg.get("remote_camera_cloud", True):
            t0 = time.time()
            try:
                if t0 - last_status > 3:
                    self._broadcast("status", self.camera_status())
                    last_status = t0
                p.want_view()
                seq, jpg = p.next_jpeg(seq, timeout=1.0)
                if jpg is not None:
                    small = shrink(jpg, int(self.cfg.get("remote_cloud_width", 360)), 55)
                    self._broadcast("frame", {"jpg": base64.b64encode(small).decode(), "at": time.strftime("%H:%M:%S")})
                    self.cloud_frames += 1
                errors = 0
            except Exception as e:
                errors += 1
                if errors in (1, 10):
                    log.warning("camera to Supabase: %s", e)
                if errors > 30:
                    break
                time.sleep(2)
            fps = max(0.2, min(5.0, float(self.cfg.get("remote_cloud_fps", 2))))
            time.sleep(max(0.0, 1 / fps - (time.time() - t0)))
        self.cloud_until = 0
        self._event(f"phone stopped watching through Supabase ({self.cloud_frames} frames)")
