"""WiZ smart bulbs over the home Wi-Fi (UDP port 38899): no account, no cloud.

Bulbs are kept by MAC address, so a new IP from the router is found again by a broadcast.
Smart Life (Tuya) lights join in through smartlife.py: their ids look like "tuya:<device id>" and _call() hands them
the same getPilot/setPilot messages, translated.
"""
import json
import logging
import socket
import threading
import time

from .config import DATA
from .smartlife import PREFIX as TUYA, smartlife

log = logging.getLogger("freddy.lights")


def norm(light_id):
    """WiZ lights are kept by MAC (lower case, no colons); Smart Life ones as "tuya:<device id>"."""
    light_id = str(light_id).strip()
    return light_id if light_id.startswith(TUYA) else light_id.lower().replace(":", "")
PORT = 38899
IPS_FILE = DATA / "light_ips.json"     # last address of each bulb: the broadcast search misses now and then


def _udp(ip, method, params=None, timeout=1.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(json.dumps({"method": method, "params": params or {}}).encode(), (ip, PORT))
        return json.loads(s.recvfrom(4096)[0]).get("result")
    finally:
        s.close()


def discover(seconds=2.0):
    """{mac: {"ip", "on", "dimming", "room"}} for every WiZ bulb that answers a broadcast."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", 0))
    s.settimeout(0.4)
    found = {}
    try:
        for _ in range(2):
            s.sendto(json.dumps({"method": "getPilot", "params": {}}).encode(), ("255.255.255.255", PORT))
            end = time.time() + seconds / 2
            while time.time() < end:
                try:
                    data, (ip, _) = s.recvfrom(4096)
                except socket.timeout:
                    continue
                r = json.loads(data).get("result") or {}
                if r.get("mac"):
                    found[r["mac"]] = {"ip": ip, "on": bool(r.get("state")), "dimming": r.get("dimming"),
                                       "room": r.get("roomId")}
    finally:
        s.close()
    return found


class Lights:
    def __init__(self, cfg):
        self.cfg = cfg
        try:
            self._ips = json.loads(IPS_FILE.read_text(encoding="utf-8"))     # mac -> last known ip
        except Exception:
            self._ips = {}
        self._lock = threading.Lock()
        self._ramp_token = 0

    @property
    def macs(self):
        return [norm(m) for m in (self.cfg.get("alarm_lights") or [])]

    def _ip(self, mac, refresh=False):
        if refresh or mac not in self._ips:
            for _ in range(2):         # a broadcast reply gets lost now and then
                found = discover()
                for m, d in found.items():
                    self._ips[m] = d["ip"]
                if mac in found:
                    break
            try:
                IPS_FILE.write_text(json.dumps(self._ips), encoding="utf-8")
            except OSError:
                pass
        return self._ips.get(mac)

    def _call(self, mac, method, params=None):
        if mac.startswith(TUYA):
            return smartlife.get_pilot(mac) if method == "getPilot" else smartlife.set_pilot(mac, params or {})
        for refresh in (False, True):
            ip = self._ip(mac, refresh)
            if not ip:
                continue
            try:
                return _udp(ip, method, params)
            except (socket.timeout, OSError):
                continue
        raise ConnectionError(f"WiZ bulb {mac} did not answer")

    def status(self):
        out = []
        for mac in self.macs:
            try:
                r = self._call(mac, "getPilot") or {}
                out.append({"mac": mac, "ok": True, "on": bool(r.get("state")), "dimming": r.get("dimming"), "pilot": r})
            except Exception as e:
                out.append({"mac": mac, "ok": False, "error": str(e)})
        return out

    def set(self, on, dimming=None, temp=None, stop_ramp=True):
        """Switch every alarm light. Returns how many answered."""
        if stop_ramp:
            self._ramp_token += 1
        params = {"state": bool(on)}
        if on and dimming is not None:
            params["dimming"] = max(10, min(100, int(dimming)))     # WiZ accepts 10-100
        if on and temp is not None:
            params["temp"] = max(2200, min(6500, int(temp)))
        ok = 0
        for mac in self.macs:
            try:
                self._call(mac, "setPilot", params)
                ok += 1
            except Exception as e:
                log.warning("light %s: %s", mac, e)
        return ok

    # ---- dashboard: every bulb, one at a time -------------------------------------------------------------------
    def all(self, search=False):
        """Every known WiZ bulb with its state: [{mac, ip, ok, on, dimming, temp, color, alarm}]. search=True looks for
        new bulbs on the Wi-Fi first (2 s); otherwise it asks the bulbs already known."""
        if search:
            for m, d in discover().items():
                self._ips[m] = d["ip"]
            try:
                IPS_FILE.write_text(json.dumps(self._ips), encoding="utf-8")
            except OSError:
                pass
            try:
                smartlife.scan()
            except Exception as e:
                log.info("Smart Life scan: %s", e)
        out = []
        for mac in sorted(set(self._ips) | set(self.macs) | set(smartlife.light_ids())):
            tuya = mac.startswith(TUYA)
            row = {"mac": mac, "ip": smartlife.ip(mac) if tuya else self._ips.get(mac), "alarm": mac in self.macs,
                   "ok": False, "kind": "Smart Life" if tuya else "WiZ", "label": smartlife.name(mac) if tuya else None}
            try:
                r = self._call(mac, "getPilot") or {}
                rgb = [r.get(k) for k in ("r", "g", "b")]
                row.update(ok=True, on=bool(r.get("state")), dimming=r.get("dimming"), temp=r.get("temp"),
                           scene=r.get("sceneId") or 0,
                           color="#%02x%02x%02x" % tuple(rgb) if all(v is not None for v in rgb) else None)
            except Exception as e:
                row["error"] = str(e)
            out.append(row)
        return out

    def control(self, mac, on=None, dimming=None, temp=None, color=None):
        """Set one bulb: on/off, brightness 10-100 %, white temperature 2200-6500 K, or a colour "#rrggbb"."""
        mac = norm(mac)
        if mac not in self._ips and mac not in self.macs and mac not in smartlife.light_ids():
            raise ValueError("unknown light")
        self._ramp_token += 1              # a manual change ends a running wake-light rise or sleep fade
        params = {}
        if on is not None:
            params["state"] = bool(on)
        if dimming is not None:
            params["dimming"] = max(10, min(100, int(dimming)))
        if color:
            c = color.lstrip("#")
            r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
            params.update(r=r, g=g, b=b)
        elif temp is not None:
            params["temp"] = max(2200, min(6500, int(temp)))
        if params.get("state") is False:
            params = {"state": False}
        elif len(params) > (1 if "state" in params else 0):
            params["state"] = True         # changing brightness or colour switches the bulb on
        if not params:
            return {}
        self._call(mac, "setPilot", params)
        return params

    def restore(self, pilots):
        """Put lights back to states saved from status()["pilot"] (on/off, brightness, white or colour or scene)."""
        self._ramp_token += 1
        keep = ("state", "dimming", "temp", "sceneId", "r", "g", "b", "c", "w", "speed")
        for mac, p in pilots.items():
            if not p:
                continue
            params = {k: p[k] for k in keep if k in p and not (k == "sceneId" and not p[k])}
            if params.get("dimming") is not None:
                params["dimming"] = max(10, int(params["dimming"]))
            try:
                self._call(mac, "setPilot", params)
            except Exception as e:
                log.warning("light %s: %s", mac, e)

    def sleep(self, seconds=0):
        """Sleep mode: every light that is on goes off; with seconds, it first dims to 10 % over that time. Any
        manual change or the wake light ends the fade."""
        self._ramp_token += 1
        token = self._ramp_token

        def run():
            on = {r["mac"]: r.get("dimming") or 100 for r in self.all() if r.get("ok") and r.get("on")}
            steps = int(seconds // 10) if seconds > 0 else 0
            for i in range(1, steps + 1):
                time.sleep(seconds / steps)
                if token != self._ramp_token:
                    return
                for mac, d in on.items():
                    try:
                        self._call(mac, "setPilot", {"state": True, "dimming": max(10, round(d + (10 - d) * i / steps))})
                    except Exception as e:
                        log.warning("light %s: %s", mac, e)
            if token != self._ramp_token:
                return
            for mac in on:
                try:
                    self._call(mac, "setPilot", {"state": False})
                except Exception as e:
                    log.warning("light %s: %s", mac, e)
            log.info("sleep mode: %d light(s) off%s", len(on), f" after a {seconds:.0f} s fade" if steps else "")

        threading.Thread(target=run, daemon=True, name="sleep-lights").start()

    def wake(self, seconds, lo=20, hi=100, temp=2700):
        """The alarm light: warm white, brightness rising from lo % to hi % over `seconds`. Runs in its own thread;
        any manual change (or a test ring putting the lights back) ends it."""
        self._ramp_token += 1
        token = self._ramp_token

        def run():
            start = time.time()
            while token == self._ramp_token:
                f = 1.0 if seconds <= 0 else min(1.0, (time.time() - start) / seconds)
                self.set(True, dimming=lo + (hi - lo) * f, temp=temp, stop_ramp=False)
                if f >= 1:
                    log.info("wake light at %d %%", hi)
                    return
                time.sleep(3)

        log.info("wake light: %d K, %d -> %d %% over %d s", temp, lo, hi, seconds)
        threading.Thread(target=run, daemon=True, name="wake-light").start()
