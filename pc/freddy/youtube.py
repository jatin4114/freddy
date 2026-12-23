"""Plays the alarm playlist on youtube.com in its own Chrome window, driven over the DevTools protocol.

Most music videos refuse to play in another site's embedded player (YouTube error 150): 27 of the 31 songs in
the user's playlist did. On youtube.com itself they play, so the alarm opens the watch page and steers it from
here: volume ramp, ads muted and skipped when YouTube allows, broken videos skipped.
"""
import json
import logging
import random
import re
import socket
import threading
import time

import requests
import websocket

log = logging.getLogger("freddy.youtube")

STATUS_JS = """(() => {
  const p = document.querySelector('#movie_player');
  if (!p || !p.getVideoData) return null;
  const d = p.getVideoData() || {};
  const v = document.querySelector('video');
  return {t: v ? Math.round(v.currentTime) : 0, dur: v ? Math.round(v.duration || 0) : 0, paused: v ? v.paused : true, vid: d.video_id || '', title: d.title || '', state: p.getPlayerState(),
          ad: p.classList.contains('ad-showing'), error: !!document.querySelector('.ytp-error')};
})()"""
SKIP_JS = """(() => {
  const b = [...document.querySelectorAll('.ytp-skip-ad-button, .ytp-ad-skip-button, .ytp-ad-skip-button-modern, [id^=skip-button] button')]
    .find(e => e.offsetParent && getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).opacity !== '0');
  if (!b) return null;
  const r = b.getBoundingClientRect();
  return {x: r.left + r.width / 2, y: r.top + r.height / 2};
})()"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def playlist_ids(list_id, timeout=10):
    """Video ids on the playlist's first page (up to 100), in playlist order."""
    r = requests.get(f"https://www.youtube.com/playlist?list={list_id}", timeout=timeout,
                     headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    r.raise_for_status()
    body = r.text.split('"playlistVideoListRenderer"', 1)[-1]
    return list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', body)))


def watch_url(list_id, video_id=None):
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}&list={list_id}"
    return f"https://www.youtube.com/playlist?list={list_id}&playnext=1"


class Player:
    """Watches and steers the YouTube tab until `running()` turns false.

    With hold=True (the preload before an alarm) it keeps the tab muted, lets it load and sit through any ad, then
    parks it paused at the start of the song: status "ready". release() is the alarm: it unmutes and plays at once.
    """

    def __init__(self, port, running, volume, on_song, relaunch=None, hold=False):
        self.port, self.running, self.volume, self.on_song = port, running, volume, on_song
        self._hold, self._released = hold, False
        self.relaunch = relaunch         # opens the YouTube window again if its DevTools port never answers
        self._connected = False
        self._relaunches = 0             # at most 2: when the window never opens, or is lost and does not come back
        self._lost_since = None
        self._last_err = ""
        self.status = "loading"          # loading, ad, ready (preloaded, paused), playing, failed
        self.title = ""
        self._ws, self._n, self._vid = None, 0, None
        self._started = time.time()
        self._played_once = False
        self._errors = 0
        self._gave_up = False
        self._ad_logged = 0.0

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="youtube").start()

    def release(self):
        """The alarm rings: stop holding, play now. The give-up timer starts again from here."""
        log.info("youtube released (was %s after %d s of preload)", self.status, time.time() - self._started)
        self._hold, self._released, self._started = False, True, time.time()

    def _connect(self):
        for t in requests.get(f"http://127.0.0.1:{self.port}/json/list", timeout=2).json():
            if t.get("type") == "page" and "youtube.com" in t.get("url", ""):
                self._ws = websocket.create_connection(t["webSocketDebuggerUrl"], timeout=5, suppress_origin=True)
                return True
        return False

    def _send(self, method, params):
        self._n += 1
        self._ws.send(json.dumps({"id": self._n, "method": method, "params": params}))
        while True:
            m = json.loads(self._ws.recv())
            if m.get("id") == self._n:
                return m.get("result", {})

    def _eval(self, expr):
        return self._send("Runtime.evaluate", {"expression": expr, "returnByValue": True}).get("result", {}).get("value")

    def _click(self, x, y):
        """A real mouse click: YouTube ignores script clicks on its Skip button."""
        for kind in ("mousePressed", "mouseReleased"):
            self._send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})

    def _loop(self):
        try:
            while self.running():
                try:
                    if not self._ws:
                        if not self._connect():
                            raise ConnectionError("Chrome is up but has no YouTube tab yet")
                        if not self._connected:
                            log.info("connected to the YouTube tab after %d s", time.time() - self._started)
                        self._connected, self._lost_since = True, None
                    self._step()
                except Exception as e:
                    self._last_err = f"{type(e).__name__}: {e}"[:200]
                    if self._ws:
                        log.info("youtube tab lost: %s", e)
                        self._lost_since = self._lost_since or time.time()
                    self._ws = None
                    if self.status == "playing":
                        self.status = "loading"
                waited = time.time() - self._started
                gone = (not self._connected and waited > 20) or (self._lost_since and time.time() - self._lost_since > 8)
                if gone and self._relaunches < 2 and self.relaunch:
                    self._relaunches += 1
                    self._lost_since, self._started = None, time.time()
                    log.warning("YouTube window not reachable (%s); opening it again", self._last_err)
                    try:
                        self.port = self.relaunch()
                    except Exception as e:
                        log.warning("reopening YouTube failed: %s", e)
                if not self._hold and not self._played_once and (self.status == "loading" and waited > 45 or waited > 180):
                    if not self._gave_up:
                        self._gave_up = True
                        log.warning("YouTube has not started after %d s (connected: %s, last error: %s); "
                                    "the local song keeps playing", waited, self._connected, self._last_err or "none")
                    self.status = "failed"
                time.sleep(1)
        finally:
            if self._ws:
                try:
                    self._eval("document.querySelector('#movie_player') && document.querySelector('#movie_player').pauseVideo()")
                    self._ws.close()
                except Exception:
                    pass

    def _step(self):
        s = self._eval(STATUS_JS)
        if not s:
            return
        p = "document.querySelector('#movie_player')"
        if self._hold:
            self._step_held(s, p)
            return
        if s["ad"]:
            if self.status != "ad" or time.time() - self._ad_logged > 10:
                self._ad_logged = time.time()
                log.info("youtube ad %s/%s s%s", s["t"], s["dur"], " (paused)" if s["paused"] else "")
            self.status = "ad"
            self._eval(f"{p}.mute()")
            if s["paused"]:
                self._eval("document.querySelector('video').play()")
            spot = self._eval(SKIP_JS)
            if spot:
                log.info("skipping a YouTube ad")
                self._click(spot["x"], spot["y"])
        elif s["error"]:
            self._errors += 1
            if self._errors <= 3 or self._errors % 30 == 0:
                log.info("youtube video %s will not play; skipping (%d)", s["vid"], self._errors)
            self._eval(f"{p}.nextVideo()")
            if self._errors > 6 and not self._played_once:
                self.status = "failed"
        elif s["state"] == 1:
            self._eval(f"{p}.unMute(); {p}.setVolume({int(self.volume())})")
            self.status, self._played_once = "playing", True
            if s["vid"] and s["vid"] != self._vid:
                self._vid, self.title = s["vid"], s["title"]
                log.info("youtube playing: %s", s["title"])
                self.on_song(s["vid"], s["title"])
        elif s["state"] in (2, 5, -1) and (self._released or time.time() - self._started > 6):
            self._eval(f"{p}.playVideo()")     # paused or cued: start it
        elif self.status == "ad":
            self.status = "loading"            # the ad ended; the song is about to start


    def _step_held(self, s, p):
        """Preload: muted; play just enough to load the song and get past ads, then wait paused at 0:00."""
        self._eval(f"{p}.mute()")
        if s["ad"]:
            if self.status != "ad":
                log.info("youtube preload: ad %s s, muted", s["dur"])
            self.status = "ad"
            if s["paused"]:
                self._eval("document.querySelector('video').play()")
            spot = self._eval(SKIP_JS)
            if spot:
                self._click(spot["x"], spot["y"])
        elif s["error"]:
            self._errors += 1
            if self._errors <= 3 or self._errors % 30 == 0:
                log.info("youtube preload: video %s will not play; skipping (%d)", s["vid"], self._errors)
            self._eval(f"{p}.nextVideo()")
            if self._errors > 6 and self.status != "ready":
                self.status = "failed"         # the page plays the local song the moment the alarm rings
        elif s["state"] == 1:                  # the song itself started: park it
            self._eval(f"{p}.pauseVideo(); {p}.seekTo(0, true)")
            if self.status != "ready":
                log.info("youtube preloaded and waiting: %s (%d s)", s["title"], time.time() - self._started)
            self.status = "ready"
        elif s["state"] in (5, -1):            # cued or unstarted: start it (muted) so it loads and plays any ad
            self._eval(f"{p}.playVideo()")
        elif s["state"] == 2 and self.status not in ("ready",):
            self._eval(f"{p}.playVideo()")


def pick(ids, recent):
    fresh = [v for v in ids if v not in recent]
    return random.choice(fresh or ids) if ids else None
