"""SQLite store: reminders, events, songs played, and small key-value state."""
import sqlite3
import threading
from datetime import datetime, timedelta

from .config import DATA

SCHEMA = """
create table if not exists reminders (
    id integer primary key, text text not null, due_at text not null, created_at text not null,
    source text, status text not null default 'pending', sent_at text);
create table if not exists events (id integer primary key, at text not null, kind text not null, detail text);
create table if not exists songs (id integer primary key, at text not null, source text, ref text, title text);
create table if not exists kv (key text primary key, value text);
"""


def now_iso():
    return datetime.now().replace(microsecond=0).isoformat()


class DB:
    def __init__(self, path=DATA / "freddy.db"):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            cols = {r[1] for r in self.conn.execute("pragma table_info(reminders)")}
            if "remote_id" not in cols:      # stage 2: reminders are mirrored to Supabase
                self.conn.execute("alter table reminders add column remote_id text")
                self.conn.execute("alter table reminders add column dirty integer not null default 0")
                self.conn.execute("update reminders set dirty=1 where status='pending'")
                self.conn.commit()

    def _q(self, sql, args=(), commit=False):
        with self.lock:
            cur = self.conn.execute(sql, args)
            if commit:
                self.conn.commit()
            return cur

    # reminders
    def add_reminder(self, text, due: datetime, source="web"):
        cur = self._q("insert into reminders (text, due_at, created_at, source, dirty) values (?,?,?,?,1)",
                      (text, due.replace(microsecond=0).isoformat(), now_iso(), source), commit=True)
        return cur.lastrowid

    def due_reminders(self, now: datetime):
        return [dict(r) for r in self._q(
            "select * from reminders where status='pending' and due_at<=? order by due_at",
            (now.replace(microsecond=0).isoformat(),))]

    def pending_reminders(self):
        return [dict(r) for r in self._q("select * from reminders where status='pending' order by due_at")]

    def reminders_between(self, start: datetime, end: datetime):
        return [dict(r) for r in self._q(
            "select * from reminders where status='pending' and due_at>=? and due_at<? order by due_at",
            (start.isoformat(), end.isoformat()))]

    def set_reminder_status(self, rid, status):
        self._q("update reminders set status=?, sent_at=?, dirty=1 where id=?", (status, now_iso(), rid), commit=True)

    # reminders <-> Supabase (see cloud.py)
    def reminder(self, rid):
        row = self._q("select * from reminders where id=?", (rid,)).fetchone()
        return dict(row) if row else None

    def dirty_reminders(self):
        return [dict(r) for r in self._q("select * from reminders where dirty=1 order by id")]

    def set_remote_id(self, rid, remote_id):
        self._q("update reminders set remote_id=? where id=?", (remote_id, rid), commit=True)

    def clear_dirty(self, rid):
        self._q("update reminders set dirty=0 where id=?", (rid,), commit=True)

    def upsert_remote_reminder(self, remote_id, text, due: datetime, status, source):
        """A reminder added or changed on the phone. Local edits not yet pushed win."""
        due_s = due.replace(microsecond=0).isoformat()
        row = self._q("select id, dirty from reminders where remote_id=?", (remote_id,)).fetchone()
        if row:
            if not row["dirty"]:
                self._q("update reminders set text=?, due_at=?, status=? where id=?",
                        (text, due_s, status, row["id"]), commit=True)
        else:
            self._q("insert into reminders (text, due_at, created_at, source, status, remote_id, dirty) "
                    "values (?,?,?,?,?,?,0)", (text, due_s, now_iso(), source, status, remote_id), commit=True)

    # events
    def log(self, kind, detail=""):
        self._q("insert into events (at, kind, detail) values (?,?,?)", (now_iso(), kind, str(detail)[:500]), commit=True)

    def recent_events(self, limit=15):
        return [dict(r) for r in self._q("select * from events order by id desc limit ?", (limit,))]

    def last_event(self, kind):
        row = self._q("select * from events where kind=? order by id desc limit 1", (kind,)).fetchone()
        return dict(row) if row else None

    # songs
    def song_played(self, source, ref, title):
        self._q("insert into songs (at, source, ref, title) values (?,?,?,?)", (now_iso(), source, ref, title), commit=True)

    def recent_song_refs(self, days=14):
        since = (datetime.now() - timedelta(days=days)).isoformat()
        return {r["ref"] for r in self._q("select ref from songs where at>=?", (since,))}

    def recent_songs(self, limit=10):
        return [dict(r) for r in self._q("select * from songs order by id desc limit ?", (limit,))]

    # key-value
    def get(self, key, default=None):
        row = self._q("select value from kv where key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key, value):
        self._q("insert into kv (key, value) values (?,?) on conflict(key) do update set value=excluded.value",
                (key, str(value)), commit=True)
