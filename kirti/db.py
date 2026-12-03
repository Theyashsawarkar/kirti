"""The store: one SQLite file. Every write goes through here."""
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from . import paths

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id          INTEGER PRIMARY KEY,
  topic       TEXT NOT NULL,              -- what it's about, one line
  kind        TEXT NOT NULL DEFAULT 'manual', -- release feature fix lesson work manual
  tool        TEXT NOT NULL DEFAULT '',   -- the Vayu tool it's about ('' for work)
  site        TEXT NOT NULL,              -- linkedin | x
  state       TEXT NOT NULL,              -- draft scheduled posting posted unsure failed skipped held
  text        TEXT NOT NULL,
  image       TEXT NOT NULL DEFAULT '',
  slot        TEXT NOT NULL DEFAULT '',   -- local ISO time it goes out
  scheduler   TEXT NOT NULL DEFAULT '',   -- kirti | linkedin | external
  url         TEXT NOT NULL DEFAULT '',
  reply       TEXT NOT NULL DEFAULT '',   -- X: posted as a reply under it (the link)
  held_reason TEXT NOT NULL DEFAULT '',
  source      TEXT NOT NULL DEFAULT '{}', -- json: repo, tag, commits
  metrics     TEXT NOT NULL DEFAULT '{}', -- json: reach, reactions, comments, reposts, at
  error       TEXT NOT NULL DEFAULT '',
  created     TEXT NOT NULL,
  updated     TEXT NOT NULL,
  posted_at   TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS posts_slot ON posts(slot);
CREATE TABLE IF NOT EXISTS people (
  key      TEXT PRIMARY KEY,   -- linkedin:<slug> | x:<handle>
  platform TEXT NOT NULL,
  profile  TEXT NOT NULL,
  name     TEXT NOT NULL DEFAULT '',
  headline TEXT NOT NULL DEFAULT '',
  company  TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT '',
  score    INTEGER NOT NULL DEFAULT 0,
  why      TEXT NOT NULL DEFAULT '',
  action   TEXT NOT NULL DEFAULT '',   -- connect follow skip
  status   TEXT NOT NULL DEFAULT '',   -- sent followed already skipped accepted withdrawn failed
  note     TEXT NOT NULL DEFAULT '',
  first_ts TEXT NOT NULL,
  last_ts  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id    INTEGER PRIMARY KEY,
  ts    TEXT NOT NULL,
  kind  TEXT NOT NULL,          -- post person run
  ref   TEXT NOT NULL DEFAULT '',
  what  TEXT NOT NULL,
  data  TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS ideas (
  id      INTEGER PRIMARY KEY,
  title   TEXT NOT NULL,
  detail  TEXT NOT NULL DEFAULT '',
  kind    TEXT NOT NULL DEFAULT 'manual',
  tool    TEXT NOT NULL DEFAULT '',
  score   INTEGER NOT NULL DEFAULT 50,
  state   TEXT NOT NULL DEFAULT 'waiting', -- waiting written dropped
  source  TEXT NOT NULL DEFAULT '{}',
  created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

DEFAULTS = {
    "auto_level": "veto",          # off ask veto full
    "per_week": "3",
    "days": "tue,wed,thu",
    "slot.linkedin": "09:00",
    "slot.x": "20:00",
    "notice_hours": "12",
    "late_grace_hours": "3",       # a slot missed by more than this moves to the next one
    "harvest_days": "14",          # a repo seen for the first time: only this far back
    "write_min_score": "60",       # the daily run writes only ideas scoring this or more
    "tool_gap_days": "14",         # days between two posts about one tool
    "tools_off": "",               # tools Kīrti doesn't post about (comma-separated)
}


def now():
    return datetime.now().replace(microsecond=0).isoformat()


def _private(p: Path, mode):
    """The store and its logs are the user's alone: the folder 0700, the files 0600."""
    try:
        if p.exists() and p.stat().st_mode & 0o777 != mode:
            p.chmod(mode)
    except OSError:
        pass


def connect(path=None):
    p = Path(path or paths.db_path())
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path or p.parent == paths.data_dir():
        _private(p.parent, 0o700)
    old = os.umask(0o077)   # the db, its -wal and -shm are made 0600
    try:
        con = sqlite3.connect(p, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA foreign_keys=ON")
        con.executescript(SCHEMA)
        _migrate(con)
    finally:
        os.umask(old)
    for f in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")):
        _private(f, 0o600)
    return con


def _migrate(con):
    """Stories (2026-12-02): a post's LinkedIn and X versions share a story id.
    Older rows are paired by topic, oldest id first. 2026-12-03: run_pid and
    clicked_at (a run that died mid-post is found and told apart: before or
    after the Post click), ideas.not_before (Later)."""
    cols = {r[1] for r in con.execute("PRAGMA table_info(posts)")}
    if "story" not in cols:
        con.execute("ALTER TABLE posts ADD COLUMN story INTEGER NOT NULL DEFAULT 0")
    if "run_pid" not in cols:
        con.execute("ALTER TABLE posts ADD COLUMN run_pid INTEGER NOT NULL DEFAULT 0")
    if "clicked_at" not in cols:
        con.execute("ALTER TABLE posts ADD COLUMN clicked_at TEXT NOT NULL DEFAULT ''")
    if "not_before" not in {r[1] for r in con.execute("PRAGMA table_info(ideas)")}:
        con.execute("ALTER TABLE ideas ADD COLUMN not_before TEXT NOT NULL DEFAULT ''")
    con.commit()
    if con.execute("SELECT 1 FROM posts WHERE story=0 LIMIT 1").fetchone():
        for (topic,) in con.execute("SELECT DISTINCT topic FROM posts WHERE story=0").fetchall():
            first = con.execute("SELECT MIN(id) FROM posts WHERE topic=?", (topic,)).fetchone()[0]
            con.execute("UPDATE posts SET story=? WHERE topic=? AND story=0", (first, topic))
        con.commit()


def setting(con, key):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else DEFAULTS.get(key, "")


def set_setting(con, key, value):
    con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)))
    con.commit()


def event(con, kind, ref, what, **data):
    con.execute("INSERT INTO events(ts,kind,ref,what,data) VALUES(?,?,?,?,?)",
                (now(), kind, str(ref), what, json.dumps(data, ensure_ascii=False)))


def add_post(con, *, topic, site, text, state="draft", kind="manual", tool="", image="", slot="",
             scheduler="", url="", reply="", source=None, posted_at="", created=None, story=0, commit=True):
    """story: the id of the story this version belongs to (0: a new story, numbered by this post).
    commit=False leaves the transaction open, for several rows that go in together or not at all."""
    t = created or now()
    cur = con.execute(
        "INSERT INTO posts(topic,kind,tool,site,state,text,image,slot,scheduler,url,reply,source,created,updated,posted_at,story)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (topic, kind, tool, site, state, text, str(image or ""), slot, scheduler, url, reply,
         json.dumps(source or {}, ensure_ascii=False), t, t, posted_at, story))
    if not story:
        con.execute("UPDATE posts SET story=id WHERE id=?", (cur.lastrowid,))
    event(con, "post", cur.lastrowid, "created", state=state, site=site)
    if commit:
        con.commit()
    return cur.lastrowid


def update_post(con, pid, *, what=None, commit=True, **fields):
    """Change a post; a new state is logged as one event (named `what`, default the state)."""
    if not fields:
        return
    fields["updated"] = now()
    cols = ", ".join(f"{k}=?" for k in fields)
    con.execute(f"UPDATE posts SET {cols} WHERE id=?", (*fields.values(), pid))
    if "state" in fields:
        event(con, "post", pid, what or fields["state"],
              **{k: v for k, v in fields.items() if k in ("url", "error", "slot")})
    if commit:
        con.commit()


def story_posts(con, story):
    return con.execute("SELECT * FROM posts WHERE story=? ORDER BY site", (story,)).fetchall()


def post(con, pid):
    return con.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
