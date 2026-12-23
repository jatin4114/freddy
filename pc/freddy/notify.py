"""Phone and watch pushes through ntfy (free app). Outgoing only, apart from the Stop and Snooze buttons.

ntfy.sh topics have no password, so anyone who learns the topic name could post to it. Freddy therefore no longer
reads messages typed into the topic (chat and commands go through the Freddy phone app, which signs in to Supabase).
The only thing it reads is <topic>-cmd, and only "stop <code>" or "snooze <code>" with a random code that was put
into the buttons of a notification Freddy sent in the last two hours (new code every 10 minutes, kept in memory).
Someone subscribed to the topic can still see a code while it is valid, so at worst they could stop or snooze an
alarm that is ringing right now; desk mode refuses stops anyway.
"""
import collections
import json
import logging
import secrets
import threading
import time

import requests

log = logging.getLogger("freddy.ntfy")


class Ntfy:
    def __init__(self, cfg, db, on_message):
        self.cfg, self.db, self.on_message = cfg, db, on_message
        self.sent_ids = collections.deque(maxlen=200)
        self.connected = False
        self.codes = {}                 # one-time button code -> valid until (time.time())
        self._code = (0.0, None)

    @property
    def topic(self):
        return self.cfg["ntfy_topic"]

    @property
    def cmd_topic(self):
        return self.topic + "-cmd"

    def url(self, topic=None):
        return f"{self.cfg['ntfy_server'].rstrip('/')}/{topic or self.topic}"

    def code(self):
        """The button code for notifications sent now: a new one every 10 minutes, each valid for 2 hours."""
        made, code = self._code
        if not code or time.time() - made > 600:
            code = secrets.token_urlsafe(12)
            self._code = (time.time(), code)
            self.codes = {c: t for c, t in self.codes.items() if t > time.time()}
            self.codes[code] = time.time() + 2 * 3600
        return code

    def button(self, label, body):
        return {"action": "http", "label": label, "url": self.url(self.cmd_topic), "method": "POST",
                "body": f"{body} {self.code()}", "clear": True}

    def check_button(self, text):
        """"stop <code>" -> "stop" when the code is one Freddy made and still valid, else None."""
        parts = text.split()
        if len(parts) != 2 or parts[0].lower() not in ("stop", "snooze"):
            return None
        until = self.codes.get(parts[1])
        return parts[0].lower() if until and until > time.time() else None

    def send(self, message, title=None, priority=3, tags=None, actions=None):
        body = {"topic": self.topic, "message": message, "title": title or self.cfg["name"], "priority": priority}
        if tags:
            body["tags"] = tags
        if actions:
            body["actions"] = actions
        try:
            r = requests.post(self.cfg["ntfy_server"].rstrip("/") + "/", data=json.dumps(body).encode("utf-8"), timeout=10)
            r.raise_for_status()
            self.sent_ids.append(r.json().get("id"))
            return True
        except Exception as e:
            log.warning("ntfy send failed: %s", e)
            return False

    def start(self):
        threading.Thread(target=self._listen, daemon=True, name="ntfy").start()

    def _listen(self):
        backoff = 2
        while True:
            since = self.db.get("ntfy_since") or str(int(time.time()))
            url = f"{self.url(self.cmd_topic)}/json?since={since}"
            try:
                with requests.get(url, stream=True, timeout=(10, 90)) as r:
                    r.raise_for_status()
                    self.connected, backoff = True, 2
                    for raw in r.iter_lines(chunk_size=1):     # ntfy's stream is not chunked: read as bytes arrive
                        if not raw:
                            continue
                        ev = json.loads(raw)
                        if ev.get("event") != "message":
                            continue
                        self.db.set("ntfy_since", ev["id"])
                        if ev["id"] in self.sent_ids or (ev.get("title") or "").startswith(self.cfg["name"]):
                            continue           # one of Freddy's own messages
                        age = time.time() - float(ev.get("time") or time.time())
                        is_cmd = ev.get("topic") == self.cmd_topic
                        if age > 15 * 60 or (is_cmd and age > 120):
                            log.info("ignoring old message (%d s): %s", age, ev.get("message"))
                            continue           # sent while Freddy was off; too old to act on
                        action = self.check_button((ev.get("message") or "").strip())
                        if not action:
                            log.warning("ignored a ntfy message without a valid button code")
                            continue
                        log.info("ntfy button: %s", action)
                        threading.Thread(target=self.on_message, args=(action, True), daemon=True).start()
            except Exception as e:
                self.connected = False
                log.info("ntfy stream closed (%s); reconnecting in %s s", type(e).__name__, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
