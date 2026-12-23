"""Smart Life (Tuya) lights, controlled over the home Wi-Fi.

Tuya devices only accept commands encrypted with their own "local key", which Tuya's cloud gives to the owner's
Smart Life account. To get it once: the dashboard asks for the User Code (Smart Life > Me > Settings > Account and
Security > User Code) and shows a QR code; scanning it in Smart Life approves read access to the device list. This
is the sign-in Home Assistant's own Tuya integration uses (Tuya only offers QR sign-in to that client id), so Smart
Life names the approval "Home Assistant". After that the bulbs are driven locally with tinytuya; the cloud is only
asked again for "Refresh from Smart Life".

data/smartlife.json holds the sign-in token and the local keys: it is a secret like data/supabase.key.

Freddy's light code speaks WiZ's getPilot/setPilot; get_pilot()/set_pilot() translate, so a Tuya bulb works on the
Lights card, as an alarm light, in the sunrise and in the test-ring restore without changes elsewhere.
"""
import colorsys
import io
import json
import logging
import socket
import threading
import time

from .config import DATA

log = logging.getLogger("freddy.smartlife")
STORE = DATA / "smartlife.json"
CLIENT_ID = "HA_3y9q4ak7g4ephrvke"      # Home Assistant's Tuya client id; QR sign-in is only offered to it
SCHEMA = "haauthorize"
PREFIX = "tuya:"                         # light ids in Freddy: "tuya:<device id>" next to WiZ MAC addresses
LIGHT_CATEGORIES = {"dj", "dd", "xdd", "fwd", "dc", "fsd", "tgq", "tgkg"}   # bulbs, strips, ceiling, dimmers
K_MIN, K_MAX = 2700, 6500                # Tuya white runs warm (0) to cool (1000); typical bulbs span these kelvins


def _load():
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(data):
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(STORE)


class SmartLife:
    def __init__(self):
        self.data = _load()
        self._pending = None             # (user_code, qr token, started) while waiting for the scan
        self._bulbs = {}                 # device id -> tinytuya.BulbDevice
        self._lock = threading.Lock()
        self.status = "signed in" if self.data.get("token") else "not connected"

    # ---- sign-in ----------------------------------------------------------------------------------------------
    def start(self, user_code):
        """Ask Tuya for a QR sign-in; returns the QR code as SVG for the dashboard."""
        from tuya_sharing import LoginControl
        import segno
        user_code = (user_code or "").strip()
        if not user_code:
            raise ValueError("Paste the User Code from Smart Life first")
        r = LoginControl().qr_code(CLIENT_ID, SCHEMA, user_code)
        if not r.get("success"):
            raise ValueError(f"Smart Life said: {r.get('msg') or r.get('code') or r}")
        token = r["result"]["qrcode"]
        self._pending = (user_code, token, time.time())
        self.status = "waiting for the scan"
        buf = io.BytesIO()
        segno.make(f"tuyaSmart--qrLogin?token={token}", error="m").save(buf, kind="svg", scale=6, border=2,
                                                                        dark="#000", light="#fff")
        return buf.getvalue().decode()

    def poll(self):
        """While waiting: has the QR code been scanned and approved? Then fetch the devices and their keys."""
        if not self._pending:
            return {"state": "idle", "status": self.status}
        user_code, token, started = self._pending
        if time.time() - started > 300:
            self._pending, self.status = None, "QR code expired; try again"
            return {"state": "expired", "status": self.status}
        from tuya_sharing import LoginControl
        ok, info = LoginControl().login_result(token, CLIENT_ID, user_code)
        if not ok:
            return {"state": "waiting", "status": self.status}
        self._pending = None
        self.data = {"user_code": user_code, "terminal_id": info["terminal_id"], "endpoint": info["endpoint"],
                     "token": {k: info.get(k) for k in ("t", "uid", "expire_time", "access_token", "refresh_token")},
                     "devices": {}}
        _save(self.data)
        n = self.refresh()
        return {"state": "done", "status": self.status, "devices": n}

    def refresh(self):
        """Read the device list (names, local keys) from Smart Life, then find the lights on the Wi-Fi."""
        from tuya_sharing import Manager, SharingTokenListener
        d = self.data
        if not d.get("token"):
            raise ValueError("Smart Life is not connected")
        store = self

        class Keep(SharingTokenListener):
            def update_token(self, token_info):
                store.data["token"] = {k: token_info.get(k) for k in ("t", "uid", "expire_time", "access_token",
                                                                       "refresh_token")}
                _save(store.data)

        m = Manager(CLIENT_ID, d["user_code"], d["terminal_id"], d["endpoint"], d["token"], Keep())
        m.update_device_cache()
        old = d.get("devices") or {}
        devices = {}
        for dev in m.device_map.values():
            keep = old.get(dev.id, {})
            devices[dev.id] = {"name": dev.name, "local_key": dev.local_key, "category": dev.category,
                               "product": getattr(dev, "product_name", ""), "light": dev.category in LIGHT_CATEGORIES,
                               "ip": keep.get("ip"), "version": keep.get("version")}
        d["devices"] = devices
        _save(d)
        self._bulbs.clear()
        self.scan()
        lights = [v["name"] for v in devices.values() if v["light"]]
        self.status = f"signed in; {len(devices)} device(s), lights: {', '.join(lights) or 'none'}"
        log.info("Smart Life: %s", self.status)
        return len(devices)

    # ---- on the Wi-Fi -------------------------------------------------------------------------------------------
    def scan(self, seconds=7):
        """Tuya devices announce themselves every few seconds (UDP 6666/6667); note each one's address and version."""
        import tinytuya
        devices = self.data.get("devices") or {}
        if not devices:
            return 0
        seen = {}

        def listen(port):
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                u.bind(("", port))
            except OSError:
                return
            u.settimeout(0.5)
            end = time.time() + seconds
            while time.time() < end and len(seen) < len(devices):
                try:
                    data, (ip, _) = u.recvfrom(4096)
                    msg = json.loads(tinytuya.decrypt_udp(data))
                    seen[msg.get("gwId")] = (ip, str(msg.get("version") or "3.3"))
                except (socket.timeout, ValueError, OSError):
                    pass
                except Exception:
                    pass
            u.close()
        threads = [threading.Thread(target=listen, args=(p,), daemon=True) for p in (6666, 6667)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        for dev_id, (ip, ver) in seen.items():
            if dev_id in devices:
                devices[dev_id].update(ip=ip, version=ver)
                self._bulbs.pop(dev_id, None)
        _save(self.data)
        return len(seen)

    def light_ids(self):
        return [PREFIX + i for i, v in (self.data.get("devices") or {}).items() if v.get("light")]

    def name(self, light_id):
        return ((self.data.get("devices") or {}).get(light_id[len(PREFIX):]) or {}).get("name")

    def ip(self, light_id):
        return ((self.data.get("devices") or {}).get(light_id[len(PREFIX):]) or {}).get("ip")

    def _bulb(self, dev_id, rescan=True):
        import tinytuya
        b = self._bulbs.get(dev_id)
        if b:
            return b
        info = (self.data.get("devices") or {}).get(dev_id)
        if not info:
            raise ValueError("unknown Smart Life device")
        if not info.get("ip") and rescan:
            self.scan()
            info = self.data["devices"][dev_id]
        if not info.get("ip"):
            raise ConnectionError(f"{info['name']} is not on the Wi-Fi (switched off at the wall?)")
        b = tinytuya.BulbDevice(dev_id, info["ip"], info["local_key"], version=float(info.get("version") or 3.5))
        b.set_socketTimeout(3)
        b.set_socketRetryLimit(1)
        self._bulbs[dev_id] = b
        return b

    def _do(self, dev_id, fn):
        """Run fn(bulb); if the bulb does not answer, look for it on the Wi-Fi again (new address) and retry once."""
        with self._lock:
            for attempt in (0, 1):
                try:
                    r = fn(self._bulb(dev_id))
                    if isinstance(r, dict) and r.get("Error"):
                        raise ConnectionError(r["Error"])
                    return r
                except (ConnectionError, OSError, RuntimeError) as e:
                    self._bulbs.pop(dev_id, None)
                    if attempt:
                        raise ConnectionError(f"Smart Life light did not answer: {e}")
                    self.scan()

    # ---- the WiZ-shaped calls lights.py makes -----------------------------------------------------------------
    def get_pilot(self, light_id):
        dev_id = light_id[len(PREFIX):]

        def read(b):
            b.status()                            # ask the lamp now; tinytuya would otherwise answer from its cache
            st = b.state()
            if st.get("Error"):
                return st
            pilot = {"state": bool(st.get("is_on")), "sceneId": 0}
            if st.get("mode") == "colour":
                h, s, v = b.colour_hsv()          # the colour at full strength; its brightness goes in dimming
                r, g, bl = (round(c * 255) for c in colorsys.hsv_to_rgb(h, s, 1.0))
                pilot.update(r=r, g=g, b=bl, dimming=max(10, round(v * 100)))
            else:
                pct = b.get_brightness_percentage() if st.get("brightness") is not None else 100
                pilot["dimming"] = max(10, round(pct))
                if st.get("colourtemp") is not None:
                    pilot["temp"] = round(K_MIN + (K_MAX - K_MIN) * b.get_colourtemp_percentage() / 100)
            return pilot
        return self._do(dev_id, read)

    def set_pilot(self, light_id, params):
        dev_id = light_id[len(PREFIX):]

        def write(b):
            if params.get("state") is False:
                return b.turn_off()
            dim = params.get("dimming")
            if all(k in params for k in ("r", "g", "b")):
                h, s, _ = colorsys.rgb_to_hsv(params["r"] / 255, params["g"] / 255, params["b"] / 255)
                if dim is None:                    # keep the brightness it has now, like the WiZ bulbs do
                    if b.get_mode() == "colour":
                        dim = b.colour_hsv()[2] * 100
                    else:
                        dim = b.get_brightness_percentage()
                return b.set_hsv(h, s, max(0.1, min(1.0, dim / 100)))
            if "temp" in params:
                k = max(K_MIN, min(K_MAX, int(params["temp"])))
                if dim is not None:
                    cur = dim
                else:                              # keep how bright it is now, coming from white or a colour
                    cur = b.get_brightness_percentage() if b.get_mode() == "white" else b.colour_hsv()[2] * 100
                return b.set_white_percentage(max(1, min(100, int(cur))), round((k - K_MIN) / (K_MAX - K_MIN) * 100))
            if dim is not None:
                if b.get_mode() == "colour":
                    h, s, _ = b.colour_hsv()
                    return b.set_hsv(h, s, max(0.1, min(1.0, dim / 100)))
                return b.set_brightness_percentage(max(1, min(100, int(dim))))
            if params.get("state"):
                return b.turn_on()
            return None
        self._do(dev_id, write)
        return {"result": {"success": True}}


smartlife = SmartLife()
