"""The store: one SQLite file. Every write goes through here."""
import json
import os
import sqlite3
import time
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
CREATE TABLE IF NOT EXISTS outcomes (       -- every reading of a posted version, never overwritten (anvikshiki)
  id       INTEGER PRIMARY KEY,
  post     INTEGER NOT NULL,
  site     TEXT NOT NULL,
  hours    REAL NOT NULL,                   -- hours after it went out
  views    INTEGER NOT NULL DEFAULT 0,
  likes    INTEGER NOT NULL DEFAULT 0,
  comments INTEGER NOT NULL DEFAULT 0,
  reposts  INTEGER NOT NULL DEFAULT 0,
  taken    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS outcomes_post ON outcomes(post);
CREATE TABLE IF NOT EXISTS blogs (
  story        INTEGER PRIMARY KEY,       -- the story (posts.story) it's the long version of
  slug         TEXT NOT NULL UNIQUE,      -- its page: <blog>/p/<slug>/
  title        TEXT NOT NULL,
  summary      TEXT NOT NULL,
  category     TEXT NOT NULL,
  tool         TEXT NOT NULL DEFAULT '',
  body         TEXT NOT NULL,             -- Markdown
  cover        TEXT NOT NULL DEFAULT '',  -- the story's image, copied in as its cover
  state        TEXT NOT NULL DEFAULT 'draft', -- draft pushed live
  url          TEXT NOT NULL DEFAULT '',
  error        TEXT NOT NULL DEFAULT '',
  published_at TEXT NOT NULL DEFAULT '',
  created      TEXT NOT NULL,
  updated      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wins (
  id       INTEGER PRIMARY KEY,
  day      TEXT NOT NULL,              -- when it happened (YYYY-MM-DD)
  title    TEXT NOT NULL,              -- the achievement, one line (private: may name the employer)
  detail   TEXT NOT NULL DEFAULT '',
  metrics  TEXT NOT NULL DEFAULT '[]', -- json: ["merge to live 41 min -> 8 min", ...]
  tags     TEXT NOT NULL DEFAULT '[]', -- json: ["CI/CD", "AWS"]
  origin   TEXT NOT NULL DEFAULT '',   -- where it came from: "idea 12", "by hand"
  idea     INTEGER NOT NULL DEFAULT 0,
  story    INTEGER NOT NULL DEFAULT 0,
  created  TEXT NOT NULL
);
"""

DEFAULTS = {
    "auto_level": "veto",          # off ask veto full
    "writer": "single",            # single | staged (kirti/stages.py)
    "vary_time": "on",             # posting times vary around slot.* (sahaja)
    "per_week": "7",
    "days": "mon,tue,wed,thu,fri,sat,sun",
    "slot.linkedin": "10:00",
    "slot.x": "10:00",
    "notice_hours": "12",
    "late_grace_hours": "3",       # a slot missed by more than this moves to the next one
    "harvest_days": "14",          # a repo seen for the first time: only this far back
    "write_min_score": "60",       # the daily run writes only ideas scoring this or more
    "tool_gap_days": "14",         # days between two posts about one tool
    "tools_off": "",               # tools Kīrti doesn't post about (comma-separated)
    "queue": "off",                # on: the browser's work goes through sutradhar's job queue
    "blog_repo": "~/personal/vanmaya",   # each story's blog post goes here first ('' = no blog posts)
    "site_repo": "Theyashsawarkar/theyashsawarkar.dev",   # its site-aws.yml runs as each blog post goes live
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
        con = sqlite3.connect(p, timeout=busy_seconds())
        try:
            con.row_factory = sqlite3.Row
            if con.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                _busy(lambda: con.execute("PRAGMA journal_mode=WAL"))
            con.execute("PRAGMA foreign_keys=ON")
            if con.execute("PRAGMA user_version").fetchone()[0] < VERSION:
                _busy(lambda: _migrate(con))
            if con.execute("SELECT 1 FROM posts WHERE story=0 LIMIT 1").fetchone():
                _pair_stories(con)
        except BaseException:
            con.close()   # a damaged or read-only store: the caller says so, nothing is left open
            raise
    finally:
        os.umask(old)
    for f in (p, p.with_name(p.name + "-wal"), p.with_name(p.name + "-shm")):
        _private(f, 0o600)
    return con


def busy_seconds():
    """How long a store kept busy by another process is waited for (KIRTI_BUSY_SECONDS, default 10)."""
    try:
        return max(0.1, float(os.environ.get("KIRTI_BUSY_SECONDS") or 10))
    except ValueError:
        return 10.0


def _busy(fn, budget=None):
    """fn(), tried again with a growing pause while another process holds the store (SQLite's own busy
    wait doesn't cover every lock: switching to WAL, starting a write transaction during a migration)."""
    end, pause = time.monotonic() + (budget if budget is not None else busy_seconds()), 0.02
    while True:
        try:
            return fn()
        except sqlite3.OperationalError as e:
            if "locked" not in str(e) and "busy" not in str(e) or time.monotonic() + pause > end:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.5)


VERSION = 8   # PRAGMA user_version once the schema and every migration below are in

COLUMNS = (   # added after the first release: (table, column, definition)
    ("posts", "story", "INTEGER NOT NULL DEFAULT 0"),             # 2026-12-02: stories
    ("posts", "run_pid", "INTEGER NOT NULL DEFAULT 0"),           # 2026-12-03: the run posting it
    ("posts", "clicked_at", "TEXT NOT NULL DEFAULT ''"),          # … and whether it got to the Post click
    ("posts", "run_start", "TEXT NOT NULL DEFAULT ''"),           # … and that run's process start (pid reuse)
    ("posts", "had", "TEXT NOT NULL DEFAULT ''"),                 # … and what it was before: "state clicked_at"
    ("ideas", "not_before", "TEXT NOT NULL DEFAULT ''"),          # Later
    ("blogs", "series", "TEXT NOT NULL DEFAULT ''"),             # a key of [series] in blog.toml
    ("blogs", "og", "TEXT NOT NULL DEFAULT ''"),                 # the link-preview image (1200x630)
    ("blogs", "seo_title", "TEXT NOT NULL DEFAULT ''"),          # the search engine's title
    ("blogs", "description", "TEXT NOT NULL DEFAULT ''"),        # the search description
    ("blogs", "og_title", "TEXT NOT NULL DEFAULT ''"),           # the link preview's title
)


def _migrate(con):
    """The schema and its migrations, in one write transaction (BEGIN IMMEDIATE), each step
    re-checked inside it: two processes starting at once never both ALTER."""
    con.commit()
    con.execute("BEGIN IMMEDIATE")
    try:
        if con.execute("PRAGMA user_version").fetchone()[0] >= VERSION:   # another process just did it
            con.rollback()
            return
        for stmt in SCHEMA.split(";\n"):
            if stmt.strip():
                con.execute(stmt)
        for table, col, decl in COLUMNS:
            if col not in {r[1] for r in con.execute(f"PRAGMA table_info({table})")}:
                try:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                except sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e):
                        raise
        con.execute(f"PRAGMA user_version={VERSION}")
        con.commit()
    except BaseException:
        con.rollback()
        raise


def _pair_stories(con):
    """Rows from before stories (story=0) are paired by topic, oldest id first."""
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
