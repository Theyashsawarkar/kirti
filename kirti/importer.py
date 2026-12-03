"""Bring what already exists into Kīrti: the network skill's ledger and the
posts made by hand before Kīrti (folders of linkedin.txt / x.txt + images)."""
import csv
import json
from datetime import datetime
from pathlib import Path

from . import db


def _score(v):
    try:
        return int(float(v or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def _tag(key, ts, action, status):
    """One ledger action, told apart by what it is, not by its line number."""
    return f"{key}#{ts}#{action}:{status}"


def network(con, csv_path: Path, skipped=None):
    """contacted.csv → people (latest row per person wins) + one event per row.
    Idempotent: a second import adds nothing. A row without key, platform,
    profile or a readable ts is skipped (its line number added to `skipped`,
    a list, when given); the other rows still go in."""
    if not csv_path.exists():
        return 0, 0
    seen = set()
    for r in con.execute("SELECT ts, what, data FROM events WHERE kind='person' AND what LIKE 'csv:%'"):
        try:
            k = json.loads(r["data"] or "{}").get("key", "")
        except ValueError:
            continue
        seen.add(f"{k}#{r['ts']}#{r['what'][4:]}")
    new_people = events = 0
    with csv_path.open(newline="", errors="replace") as f:
        for line, r in enumerate(csv.DictReader(f), start=2):
            r = {k: (v or "").strip() for k, v in r.items() if isinstance(k, str) and isinstance(v, str)}
            try:
                datetime.fromisoformat(r.get("ts", ""))
                ok = all(r.get(k) for k in ("key", "platform", "profile", "ts"))
            except ValueError:
                ok = False
            if not ok:
                if skipped is not None:
                    skipped.append(line)
                continue
            action, status = r.get("action", ""), r.get("status", "")
            tag = _tag(r["key"], r["ts"], action, status)
            if tag in seen:
                continue
            seen.add(tag)
            old = con.execute("SELECT first_ts, last_ts FROM people WHERE key=?", (r["key"],)).fetchone()
            if not old:
                new_people += 1
            first = min(old["first_ts"], r["ts"]) if old else r["ts"]
            con.execute(
                "INSERT INTO people(key,platform,profile,name,headline,company,category,score,why,action,status,note,first_ts,last_ts)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET"
                " name=excluded.name, headline=excluded.headline, company=excluded.company, category=excluded.category,"
                " score=excluded.score, why=excluded.why, action=excluded.action, status=excluded.status,"
                " note=CASE WHEN excluded.note!='' THEN excluded.note ELSE people.note END, last_ts=excluded.last_ts"
                " WHERE excluded.last_ts>=people.last_ts",
                (r["key"], r["platform"], r["profile"], r.get("name", ""), r.get("headline", ""), r.get("company", ""),
                 r.get("category", ""), _score(r.get("score")), r.get("why", ""), action, status, r.get("note", ""),
                 first, r["ts"]))
            if old and r["ts"] < old["first_ts"]:
                con.execute("UPDATE people SET first_ts=? WHERE key=?", (r["ts"], r["key"]))
            con.execute("INSERT INTO events(ts,kind,ref,what,data) VALUES(?,?,?,?,?)",
                        (r["ts"], "person", tag, f"csv:{action}:{status}", json.dumps({"key": r["key"]})))
            events += 1
    con.commit()
    return new_people, events


def post_folder(con, folder: Path, *, topic, tool, kind, states):
    """One folder made by hand: linkedin.txt, x.txt and the first image.
    states = {"linkedin": (state, slot, scheduler, url), "x": (...)}; a site
    already imported from this folder is skipped."""
    folder = Path(folder)
    imgs = sorted(p for p in folder.glob("*.png") if not p.name.startswith(("mock", "card")))
    image = str(imgs[0]) if imgs else ""
    added = []
    for site, fname in (("linkedin", "linkedin.txt"), ("x", "x.txt")):
        f = folder / fname
        if not f.exists() or site not in states:
            continue
        src = {"folder": str(folder)}
        dup = con.execute("SELECT id FROM posts WHERE site=? AND source=?", (site, json.dumps(src))).fetchone()
        if dup:
            continue
        state, slot, scheduler, url = states[site]
        added.append(db.add_post(con, topic=topic, site=site, text=f.read_text().strip(), state=state, kind=kind,
                                 tool=tool, image=image, slot=slot, scheduler=scheduler, url=url, source=src,
                                 posted_at=slot if state == "posted" else ""))
    return added
