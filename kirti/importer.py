"""Bring what already exists into Kīrti: the network skill's ledger and the
posts made by hand before Kīrti (folders of linkedin.txt / x.txt + images)."""
import csv
import json
from pathlib import Path

from . import db


def network(con, csv_path: Path):
    """contacted.csv → people (latest row per person wins) + one event per row.
    Idempotent: a second import adds nothing."""
    if not csv_path.exists():
        return 0, 0
    seen = {r["ref"] for r in con.execute("SELECT ref FROM events WHERE kind='person' AND what LIKE 'csv:%'")}
    new_people = events = 0
    with csv_path.open(newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            tag = f"{r['key']}#{i}"
            if tag in seen:
                continue
            old = con.execute("SELECT first_ts FROM people WHERE key=?", (r["key"],)).fetchone()
            first = old["first_ts"] if old else r["ts"]
            if not old:
                new_people += 1
            con.execute(
                "INSERT INTO people(key,platform,profile,name,headline,company,category,score,why,action,status,note,first_ts,last_ts)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET"
                " name=excluded.name, headline=excluded.headline, company=excluded.company, category=excluded.category,"
                " score=excluded.score, why=excluded.why, action=excluded.action, status=excluded.status,"
                " note=CASE WHEN excluded.note!='' THEN excluded.note ELSE people.note END, last_ts=excluded.last_ts",
                (r["key"], r["platform"], r["profile"], r.get("name", ""), r.get("headline", ""), r.get("company", ""),
                 r.get("category", ""), int(r.get("score") or 0), r.get("why", ""), r.get("action", ""),
                 r.get("status", ""), r.get("note", ""), first, r["ts"]))
            con.execute("INSERT INTO events(ts,kind,ref,what,data) VALUES(?,?,?,?,?)",
                        (r["ts"], "person", tag, f"csv:{r.get('action','')}:{r.get('status','')}",
                         json.dumps({"key": r["key"]})))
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
