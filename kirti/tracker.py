"""The tracker: how far each posted version reached, read from your own pages.

One sutradhar session reads everything in two visits: LinkedIn's activity
page (each of your posts shows "N impressions", its reactions, comments and
reposts) and your X profile (each post's stats label: "3 replies, 1 like,
44 views"). A page post is matched to a stored post by its opening words, so
no link needs to be kept. Each read adds a point to the post's curve
(hours since posting, reach), which the window draws.
Read-only: it never clicks anything.
"""
import json
import re
import unicodedata
from datetime import datetime

from . import db
from .sutra import Browser

LI_READ = r"""(() => { const out = [];
  for (const b of document.body.innerText.split(/\nFeed post\n/).slice(1)) {
    const imp = b.match(/([\d.,]+)\s*([KkMm]?)\s+impressions?/); if (!imp) continue;
    const lines = b.split("\n").map(s => s.trim());
    const ti = lines.findIndex(s => /^\d+\s*(m|h|d|w|mo|yr)\b.*•/.test(s));
    const first = lines.slice(ti + 1).find(s => s.length > 3) || "";
    const at = b.search(/… more|…see more/); const after = at >= 0 ? b.slice(at) : b;
    out.push({first: first.slice(0, 120), impressions: imp[1] + imp[2], reactions: (after.match(/\n(\d[\d,]*)\n/) || [])[1] || "0",
      comments: (b.match(/(\d[\d,]*) comments?/) || [])[1] || "0", reposts: (b.match(/(\d[\d,]*) reposts?/) || [])[1] || "0"});
  } return JSON.stringify(out); })()"""

X_READ = r"""(() => JSON.stringify([...document.querySelectorAll('article[data-testid="tweet"]')].map(a => {
  const t = a.querySelector('[data-testid="tweetText"]'), tm = a.querySelector('time'), g = a.querySelector('[role=group][aria-label]');
  const link = tm && tm.parentElement && tm.parentElement.getAttribute('href');
  return {first: t ? t.innerText.slice(0, 120) : "", url: link ? 'https://x.com' + link.split('?')[0] : "",
          label: g ? g.getAttribute('aria-label') : "", at: tm ? tm.getAttribute('datetime') : ""}; })))()"""


def num(s):
    """'1.2K' → 1200, '1,234' → 1234."""
    s = str(s or "0").strip().replace(",", "")
    m = re.match(r"([\d.]+)\s*([KkMm]?)", s)
    if not m:
        return 0
    v = float(m.group(1)) * {"k": 1000, "m": 1_000_000}.get(m.group(2).lower(), 1)
    return round(v)


def key(text):
    """A post's opening words, without emoji, links or spacing: what both sites show of it."""
    t = re.sub(r"https?://\S+", "", text or "")
    t = "".join(ch for ch in unicodedata.normalize("NFKC", t) if ch.isalnum())
    return t.lower()[:40]


def x_label(label):
    """'3 replies, 1 like, 44 views' → {'comments': 3, 'likes': 1, 'views': 44, ...}"""
    out = {"views": 0, "likes": 0, "comments": 0, "reposts": 0}
    for n, word in re.findall(r"([\d.,]+[KkMm]?)\s+(repl|repost|like|view|bookmark)", label or ""):
        field = {"repl": "comments", "repost": "reposts", "like": "likes", "view": "views"}.get(word)
        if field:
            out[field] = num(n)
    return out


def record(con, p, m, url=""):
    """Add a reading to a post: its latest numbers and a point on its curve (not committed)."""
    old = json.loads(p["metrics"] or "{}")
    posted = datetime.fromisoformat(p["posted_at"]) if p["posted_at"] else datetime.now()
    hours = round((datetime.now() - posted).total_seconds() / 3600, 1)
    curve = [pt for pt in old.get("curve", []) if pt[0] < hours - 0.5] + [[hours, m["views"]]]
    new = {**m, "at": db.now(), "curve": curve[-40:]}
    fields = {"metrics": json.dumps(new)}
    if url and not p["url"]:
        fields["url"] = url
    con.execute(f"UPDATE posts SET {', '.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), p["id"]))


def _save(con, readings, done):
    """One site's readings in one short transaction: the browser is never visited while it's open."""
    for p, m, url in readings:
        record(con, p, m, url=url)
        done[p["id"]] = m["views"]
    con.commit()


def track(con, days=30, handle=None, log=None, deadline=None):
    """Read reach for every version posted in the last `days` days. Returns {post id: views}.
    Each site's readings are stored as soon as that site is read, so a later failure keeps them.
    deadline (time.monotonic()): the browser session stops there (SutraError), what was read is kept."""
    since = datetime.now().timestamp() - days * 86400
    posted = [p for p in con.execute("SELECT * FROM posts WHERE state='posted' AND posted_at!='' "
                                     "ORDER BY posted_at DESC, id DESC").fetchall()
              if datetime.fromisoformat(p["posted_at"]).timestamp() >= since]
    want = {s: [(key(p["text"]), p) for p in posted if p["site"] == s] for s in ("linkedin", "x")}
    handle = handle or db.setting(con, "x_handle")
    done = {}
    if not posted:
        return done
    con.commit()   # no transaction is open while the browser is driven
    try:
        with Browser(log=log, deadline=deadline) as b:
            if want["linkedin"]:
                b.open("https://www.linkedin.com/in/me/recent-activity/all/")
                b.wait(4000)
                b.act([{"do": "scroll", "direction": "down", "amount": "end"}, {"do": "wait", "ms": 2000}])
                rows, used = _json(b.js(LI_READ)), set()
                readings = []
                for row in rows:
                    p = _match(want["linkedin"], row.get("first", ""), used)
                    if p:
                        readings.append((p, {"views": num(row.get("impressions")), "likes": num(row.get("reactions")),
                                             "comments": num(row.get("comments")), "reposts": num(row.get("reposts"))},
                                         ""))
                _save(con, readings, done)
            if want["x"] and handle:
                b.navigate(f"https://x.com/{handle}")
                b.act([{"do": "wait", "selector": 'article[data-testid="tweet"]', "timeout": 15000},
                       {"do": "scroll", "direction": "down", "amount": "page"}, {"do": "wait", "ms": 1500}])
                rows, used = _json(b.js(X_READ)), set()
                readings = []
                for row in rows:
                    p = _match(want["x"], row.get("first", ""), used)
                    if p:
                        readings.append((p, x_label(row.get("label", "")), row.get("url", "")))
                _save(con, readings, done)
    finally:
        db.event(con, "run", "track", "tracked", posts=len(done))
        con.commit()
    return done


def _json(v):
    if isinstance(v, list):
        return v
    try:
        v = json.loads(v) if isinstance(v, str) else []
    except json.JSONDecodeError:
        return []
    return v if isinstance(v, list) else []


MIN_KEY = 8   # an opening shorter than this (in letters and digits) matches too much to trust


def _common(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _match(candidates, first, used=None):
    """The stored post a page post is, by opening words: the closest of the posts whose
    key agrees with it all along the shorter one (up to 30 letters), newest first when
    two read the same; a post is matched once per page."""
    used = set() if used is None else used
    k = key(first)
    if len(k) < MIN_KEY:
        return None
    best, best_n = None, 0
    for kk, p in candidates:
        if p["id"] in used or len(kk) < MIN_KEY:
            continue
        n = _common(k, kk)
        if n >= min(30, len(k), len(kk)) and n > best_n:
            best, best_n = p, n
    if best is not None:
        used.add(best["id"])
    return best
