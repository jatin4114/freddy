"""Supabase Realtime over a websocket, so the PC hears the phone within a second instead of polling.

Speaks the Phoenix protocol Supabase Realtime uses: join one channel listening for Postgres changes on the
given tables, send a heartbeat every 25 s, reconnect with back-off when the network drops. Each change is
handed to `on_change(table, type, record)`. If this cannot connect, the cloud loop simply keeps polling.
"""
import json
import logging
import threading
import time

import websocket          # websocket-client

log = logging.getLogger("freddy.realtime")


class Realtime:
    def __init__(self, url, key_fn, tables, on_change, on_connect=None):
        self.ws_url = url.replace("https://", "wss://").replace("http://", "ws://") + "/realtime/v1/websocket"
        self.key_fn, self.tables, self.on_change, self.on_connect = key_fn, tables, on_change, on_connect
        self.connected = False
        self.last_error = None
        self.last_event = None
        self._ref = 0
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="realtime")
        self._thread.start()

    def _next_ref(self):
        self._ref += 1
        return str(self._ref)

    def _send(self, ws, topic, event, payload, join_ref=None):
        msg = {"topic": topic, "event": event, "payload": payload, "ref": self._next_ref()}
        if join_ref:
            msg["join_ref"] = join_ref
        ws.send(json.dumps(msg))

    def _run(self):
        wait = 2
        while True:
            key = self.key_fn()
            if not key:
                time.sleep(30)
                continue
            try:
                self._session(key)
                wait = 2
            except Exception as e:
                if self.connected or self.last_error != str(e):
                    log.warning("realtime dropped: %s (polling until it is back)", e)
                self.last_error = str(e)
            self.connected = False
            time.sleep(wait)
            wait = min(wait * 2, 120)

    def _session(self, key):
        ws = websocket.create_connection(f"{self.ws_url}?apikey={key}&vsn=1.0.0", timeout=15)
        try:
            topic, join = "realtime:freddy-pc", self._next_ref()
            config = {"broadcast": {"self": False}, "presence": {"key": ""}, "private": False,
                      "postgres_changes": [{"event": "*", "schema": "public", "table": t} for t in self.tables]}
            ws.send(json.dumps({"topic": topic, "event": "phx_join", "payload": {"config": config},
                                "ref": join, "join_ref": join}))
            ws.settimeout(5)
            beat = time.time()
            while True:
                if time.time() - beat > 25:
                    self._send(ws, "phoenix", "heartbeat", {})
                    beat = time.time()
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                if not raw:
                    raise ConnectionError("closed by Supabase")
                msg = json.loads(raw)
                ev, payload = msg.get("event"), msg.get("payload") or {}
                if ev == "phx_reply" and msg.get("ref") == join:
                    if payload.get("status") != "ok":
                        raise ConnectionError(f"join refused: {payload.get('response')}")
                elif ev == "system" and payload.get("extension") == "postgres_changes" and payload.get("status") == "ok":
                    log.info("realtime connected: %s", ", ".join(self.tables))
                    self.connected, self.last_error = True, None
                    if self.on_connect:
                        self.on_connect()            # catch up on anything missed while disconnected
                elif ev == "postgres_changes":
                    d = payload.get("data") or {}
                    self.last_event = time.time()
                    try:
                        self.on_change(d.get("table"), d.get("type"), d.get("record") or {})
                    except Exception:
                        log.exception("realtime handler failed")
                elif ev == "system" and payload.get("status") == "error":
                    raise ConnectionError(f"realtime: {payload.get('message')}")
                elif ev in ("phx_error", "phx_close") and msg.get("topic") == topic:
                    raise ConnectionError(f"channel {ev}: {payload}")
        finally:
            try:
                ws.close()
            except Exception:
                pass
