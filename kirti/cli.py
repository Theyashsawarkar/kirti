"""kirti: the command line. The Vyom panel, the phone and agents use the same
functions through `kirti.core` so they all agree."""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, db, importer, paths, slots
from .publish import SITES, PublishError
from .sutra import Browser, Stopped, SutraError

SORTS = {
    "newest": "COALESCE(NULLIF(posted_at,''), NULLIF(slot,''), created) DESC, id DESC",
    "oldest": "COALESCE(NULLIF(posted_at,''), NULLIF(slot,''), created) ASC, id ASC",
    "soonest": "CASE WHEN slot='' THEN 1 ELSE 0 END, slot ASC, id ASC",
    "name": "topic COLLATE NOCASE ASC, id ASC",
    "name-desc": "topic COLLATE NOCASE DESC, id DESC",
    "reach": "CAST(COALESCE(json_extract(metrics,'$.reach'),0) AS INTEGER) DESC, id DESC",
}


def _con():
    return db.connect()


def _print(rows, as_json):
    if as_json:
        print(json.dumps([dict(r) for r in rows], ensure_ascii=False, indent=1))
        return
    if not rows:
        return
    for r in rows:
        when = slots.fmt(r["posted_at"] or r["slot"]) if (r["posted_at"] or r["slot"]) else "—"
        site = {"linkedin": "in", "x": "X "}[r["site"]]
        extra = f"  {r['url']}" if r["url"] else (f"  ({r['held_reason']})" if r["held_reason"] else "")
        print(f"{r['id']:>4}  {site}  {r['state']:<9}  {when:<18}  {r['topic'][:60]}{extra}")


# ───────────── commands ─────────────

def cmd_list(a):
    con = _con()
    where, args = [], []
    if a.state:
        where.append(f"state IN ({','.join('?' * len(a.state))})")
        args += a.state
    if a.site:
        where.append("site=?")
        args.append(a.site)
    for word in (a.search or "").split():
        where.append("(topic LIKE ? OR text LIKE ? OR tool LIKE ?)")
        args += [f"%{word}%"] * 3
    sql = "SELECT * FROM posts" + (" WHERE " + " AND ".join(where) if where else "") + f" ORDER BY {SORTS[a.sort]}"
    rows = con.execute(sql, args).fetchall()
    if not rows and not a.json:
        print(f"No posts match {a.search!r}." if a.search else "No posts yet.")
    _print(rows, a.json)


def cmd_show(a):
    con = _con()
    p = db.post(con, a.id)
    if not p:
        sys.exit(f"kirti: no post {a.id}")
    if a.json:
        print(json.dumps(dict(p), ensure_ascii=False, indent=1))
        return
    print(f"#{p['id']} {p['topic']}\n  {p['site']} · {p['state']} · {slots.fmt(p['slot']) if p['slot'] else 'no slot'}"
          f" · {p['scheduler'] or 'not scheduled'}")
    for k in ("url", "reply", "image", "held_reason", "error"):
        if p[k]:
            print(f"  {k}: {p[k]}")
    print("\n" + p["text"])


def _read(path_or_text):
    p = Path(path_or_text)
    return p.read_text().strip() if p.exists() else path_or_text


def cmd_add(a):
    """Add a post for one or both sites; schedule it, or publish it now."""
    con = _con()
    sites = ["linkedin", "x"] if a.site == "both" else [a.site]
    texts = {"linkedin": _read(a.text), "x": _read(a.x_text or a.text)}
    image = str(Path(a.image).resolve()) if a.image else ""
    if image and not Path(image).exists():
        sys.exit(f"kirti: no image at {image}")
    when = slots.parse_when(a.at)
    made = []
    for site in sites:
        pid = db.add_post(con, topic=a.topic, site=site, text=texts[site], kind=a.kind, tool=a.tool, image=image,
                          state="draft")
        made.append(pid)
        if when in ("now", "draft"):
            if when == "draft":
                print(f"#{pid} {site}: draft (no slot, no timer)")
            continue
        slot = slots.free_slots(con, site, n=1, ignore=pid)[0] if when == "next" else when
        db.update_post(con, pid, state="scheduled", slot=slot.isoformat(timespec="minutes"), scheduler="kirti")
        slots.arm(con, pid)
        print(f"#{pid} {site}: scheduled for {slots.fmt(slot)}")
    if when == "now":
        for pid in made:
            publish(con, pid, force=True)


def cmd_skip(a):
    con = _con()
    for pid in a.ids:
        p = db.post(con, pid)
        if not p:
            print(f"#{pid}: no such post")
            continue
        if p["state"] in ("posted", "posting"):
            print(f"#{pid}: already {p['state']}, can't skip")
            continue
        slots.disarm(pid)
        db.update_post(con, pid, state="skipped")
        print(f"#{pid}: skipped")


def cmd_move(a):
    con = _con()
    p = db.post(con, a.id)
    if not p or p["state"] in ("posted", "posting"):
        sys.exit(f"kirti: post {a.id} can't be moved")
    when = slots.parse_when(a.at)
    if when == "now":
        return publish(con, a.id, force=True)
    if when == "draft":
        slots.disarm(a.id)
        db.update_post(con, a.id, state="draft", slot="", held_reason="")
        return print(f"#{a.id}: back to a draft (no slot, no timer)")
    slot = slots.free_slots(con, p["site"], n=1, ignore=a.id)[0] if when == "next" else when
    slots.disarm(a.id)
    db.update_post(con, a.id, state="scheduled", slot=slot.isoformat(timespec="minutes"), scheduler="kirti",
                   held_reason="")
    slots.arm(con, a.id)
    print(f"#{a.id}: moved to {slots.fmt(slot)}")


def cmd_slots(a):
    con = _con()
    for site in (["linkedin", "x"] if not a.site else [a.site]):
        free = slots.free_slots(con, site, n=a.n)
        print(f"{site:<8} " + ", ".join(slots.fmt(s) for s in free))


def publish(con, pid, force=False, dry_run=False):
    """Put one post out now. Called by its timer (`kirti publish ID`)."""
    p = db.post(con, pid)
    if not p:
        sys.exit(f"kirti: no post {pid}")
    if p["state"] not in ("scheduled", "draft", "failed") and not dry_run:
        print(f"#{pid}: {p['state']}, nothing to do")
        return
    if p["slot"] and not force and not dry_run:
        late = datetime.now() - datetime.fromisoformat(p["slot"])
        if late > timedelta(hours=float(db.setting(con, "late_grace_hours"))):
            slot = slots.free_slots(con, p["site"], n=1, ignore=pid)[0]
            slots.disarm(pid)
            db.update_post(con, pid, slot=slot.isoformat(timespec="minutes"))
            slots.arm(con, pid)
            _notify(f"Kīrti moved a post to {slots.fmt(slot)}", f"{p['topic']}: its slot passed while the laptop was off.")
            print(f"#{pid}: missed its slot, moved to {slots.fmt(slot)}")
            return
    if not dry_run:
        db.update_post(con, pid, state="posting")
    log = []
    try:
        with Browser(log=log.append) as b:
            res = SITES[p["site"]](b, p["text"], image=p["image"], dry_run=dry_run,
                                   **({"handle": db.setting(con, "x_handle")} if p["site"] == "x" else {}))
    except Stopped as e:
        db.update_post(con, pid, state="held", held_reason=str(e), error="")
        print(f"#{pid}: held: {e}")
        return
    except (SutraError, PublishError) as e:
        if dry_run:
            sys.exit(f"#{pid}: dry run failed: {e}\n" + "\n".join(log[-12:]))
        db.update_post(con, pid, state="failed", error=str(e))
        _notify("Kīrti couldn't post", f"{p['topic']} ({p['site']}): {e}", urgent=True)
        sys.exit(f"#{pid}: failed: {e}")
    if dry_run:
        print(f"#{pid}: dry run went through every step; nothing was posted")
        return
    slots.disarm(pid)
    db.update_post(con, pid, state="posted", url=res.get("url", ""), reply=res.get("reply", ""),
                   posted_at=db.now(), error="")
    print(f"#{pid}: posted {res.get('url', '')}")


def cmd_publish(a):
    publish(_con(), a.id, force=a.force, dry_run=a.dry_run)


def _notify(title, body, urgent=False, actions=()):
    exe = os.environ.get("KIRTI_NOTIFY", "notify-send")
    if not shutil.which(exe.split()[0]):
        return ""
    cmd = [*exe.split(), "-a", "Kīrti", "-u", "critical" if urgent else "normal", title, body]
    for key, label in actions:
        cmd[len(exe.split()):len(exe.split())] = ["-A", f"{key}={label}"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, check=False,
                           timeout=12 * 3600 if actions else 10)
        return r.stdout.strip()
    except subprocess.TimeoutExpired:
        return ""


def cmd_notice(a):
    """The Veto notice: what goes out when, with Skip on it."""
    con = _con()
    p = db.post(con, a.id)
    if not p or p["state"] != "scheduled":
        return
    others = con.execute("SELECT site, slot FROM posts WHERE topic=? AND state='scheduled' AND id!=?",
                         (p["topic"], p["id"])).fetchall()
    when = slots.fmt(p["slot"])
    also = "".join(f", then {'X' if o['site'] == 'x' else 'LinkedIn'} {slots.fmt(o['slot'])}" for o in others)
    site = "LinkedIn" if p["site"] == "linkedin" else "X"
    choice = _notify(f"Posting {when}", f"{p['topic']} · {site}{also}. Do nothing and it goes.",
                     actions=[("skip", "Skip"), ("open", "Look")])
    if choice == "skip":
        ids = [p["id"]] + [r["id"] for r in con.execute(
            "SELECT id FROM posts WHERE topic=? AND state='scheduled' AND id!=?", (p["topic"], p["id"]))]
        cmd_skip(argparse.Namespace(ids=ids))
    elif choice == "open":
        subprocess.Popen(["vyom", "kirti"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def cmd_import(a):
    con = _con()
    csv_path = Path(a.network or Path.home() / "Documents" / "network" / "contacted.csv")
    people, events = importer.network(con, csv_path)
    print(f"network: {people} new people, {events} actions from {csv_path}")
    if a.history:
        n = _import_history(con)
        print(f"posts: {n} imported from {paths.images_dir()}")


def _import_history(con):
    """The posts made by hand before Kīrti (2026-11-23 and 2026-12-02)."""
    pics = Path.home() / "Pictures"
    n = 0
    n += len(importer.post_folder(
        con, pics / "sutradhar-post", topic="sutradhar: one extension for agents in your browser", tool="sutradhar",
        kind="release", states={"linkedin": ("posted", "2026-11-23T16:30", "external", ""),
                                "x": ("posted", "2026-11-23T16:52", "external", "")}))
    n += len(importer.post_folder(
        con, pics / "posts" / "ekatva-2026-12-02", topic="ekatva 1.0 nightly: root and secrets from the phone",
        tool="ekatva", kind="release",
        states={"linkedin": ("scheduled", "2026-12-03T09:00", "linkedin", ""),
                "x": ("scheduled", "2026-12-02T20:02", "external", "")}))
    return n


def private_words():
    """Words a work post must never carry: the user's own list
    (~/.config/kirti/private.txt, one per line) and git's private patterns,
    read at run time so none of them is ever in this repo."""
    words = {"client", "customer"}
    for f in (paths.config_dir() / "private.txt", Path.home() / ".config" / "git" / "private-patterns"):
        if f.exists():
            for line in f.read_text().splitlines():
                w = line.strip()
                if w and not w.startswith("#") and w.isprintable() and not any(c in w for c in "\\[](){}*+?^$|"):
                    words.add(w.lower())
    return words


def cmd_idea(a):
    """Something to post about later: a work lesson, a note, a link."""
    con = _con()
    text = a.text.strip()
    if not text:
        sys.exit("kirti: an idea needs some words")
    title, _, detail = text.partition("\n")
    cur = con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created) VALUES(?,?,?,?,?,?,?)",
                      (title[:140], detail, a.kind, a.tool, 50 if a.kind == "work" else 60, "waiting", db.now()))
    db.event(con, "idea", cur.lastrowid, "added", idea_kind=a.kind)
    con.commit()
    warn = sorted(w for w in private_words() if w in text.lower()) if a.kind == "work" else []
    if warn:  # never echo the private word itself: say how many
        con.execute("UPDATE ideas SET state='held' WHERE id=?", (cur.lastrowid,))
        con.commit()
        print(f"idea #{cur.lastrowid} held: it names something private ({len(warn)} match)")
    else:
        print(f"idea #{cur.lastrowid} added")


def cmd_ideas(a):
    con = _con()
    rows = con.execute("SELECT * FROM ideas WHERE state='waiting' ORDER BY score DESC, id DESC").fetchall()
    for r in rows:
        print(f"{r['id']:>4}  {r['kind']:<8} {r['score']:>3}  {r['title']}")
    if not rows:
        print("No ideas waiting.")


def cmd_status(a):
    con = _con()
    counts = dict(con.execute("SELECT state, COUNT(*) FROM posts GROUP BY state").fetchall())
    nxt = con.execute("SELECT * FROM posts WHERE state='scheduled' AND slot!='' ORDER BY slot LIMIT 1").fetchone()
    people = dict(con.execute("SELECT status, COUNT(*) FROM people GROUP BY status").fetchall())
    out = {
        "auto_level": db.setting(con, "auto_level"),
        "next": dict(nxt) if nxt else None,
        "posts": counts,
        "people": people,
    }
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return
    print(f"Kīrti {__version__} · {out['auto_level']} · {db.setting(con, 'per_week')} a week on "
          f"{db.setting(con, 'days')}")
    if nxt:
        print(f"next: #{nxt['id']} {nxt['site']} {slots.fmt(nxt['slot'])} · {nxt['topic']}")
    print("posts: " + (", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "none"))
    print("people: " + (", ".join(f"{v} {k}" for k, v in sorted(people.items())) or "none"))


def cmd_set(a):
    con = _con()
    if a.value is None:
        print(db.setting(con, a.key))
    else:
        db.set_setting(con, a.key, a.value)
        print(f"{a.key} = {a.value}")


def cmd_doctor(a):
    ok = True
    for tool, why in (("sutradhar", "drives the browser"), ("systemctl", "runs the timers"),
                      ("notify-send", "the notices")):
        found = shutil.which(os.environ.get("KIRTI_SUTRADHAR", tool) if tool == "sutradhar" else tool)
        print(f"{'✓' if found else '✗'} {tool}: {why}")
        ok &= bool(found)
    con = _con()
    print(f"✓ store: {paths.db_path()}")
    if not db.setting(con, "x_handle"):
        print("✗ x_handle unset: `kirti set x_handle <handle>` (to find the X post's link)")
        ok = False
    sys.exit(0 if ok else 1)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kirti", description="Kīrti: your posts and network, on time, on their own.")
    ap.add_argument("--version", action="version", version=f"kirti {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status", help="what's next, counts")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)

    s = sub.add_parser("list", help="posts: search, sort and filter")
    s.add_argument("search", nargs="?", default="", help="words, any order, case-insensitive")
    s.add_argument("--state", action="append", choices=["draft", "scheduled", "posting", "posted", "failed",
                                                         "skipped", "held"])
    s.add_argument("--site", choices=["linkedin", "x"])
    s.add_argument("--sort", choices=list(SORTS), default="newest")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_list)

    s = sub.add_parser("show", help="one post in full")
    s.add_argument("id", type=int)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("add", help="add a post, scheduled or now")
    s.add_argument("--site", choices=["linkedin", "x", "both"], default="both")
    s.add_argument("--topic", required=True)
    s.add_argument("--text", required=True, help="a file, or the text itself")
    s.add_argument("--x-text", help="X's own text (a file or the text); default --text")
    s.add_argument("--image", default="")
    s.add_argument("--at", default="next", help="'next' (best free slot), 'now', 'draft' (no slot), 'tue 9:00', 'YYYY-MM-DD HH:MM'")
    s.add_argument("--tool", default="")
    s.add_argument("--kind", default="manual", choices=["release", "feature", "fix", "lesson", "work", "manual"])
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("skip", help="don't post these")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_skip)

    s = sub.add_parser("move", help="move a post to another slot")
    s.add_argument("id", type=int)
    s.add_argument("--at", default="next")
    s.set_defaults(fn=cmd_move)

    s = sub.add_parser("slots", help="the next free slots")
    s.add_argument("--site", choices=["linkedin", "x"])
    s.add_argument("-n", type=int, default=3)
    s.set_defaults(fn=cmd_slots)

    s = sub.add_parser("publish", help="post one now (its timer runs this)")
    s.add_argument("id", type=int)
    s.add_argument("--force", action="store_true", help="even if its slot passed long ago")
    s.add_argument("--dry-run", action="store_true", help="every step but the last click; the draft is discarded")
    s.set_defaults(fn=cmd_publish)

    s = sub.add_parser("notice", help="the Veto notice for a post (its timer runs this)")
    s.add_argument("id", type=int)
    s.set_defaults(fn=cmd_notice)

    s = sub.add_parser("import", help="the network ledger and the posts made before Kīrti")
    s.add_argument("--network", help="contacted.csv (default ~/Documents/network/contacted.csv)")
    s.add_argument("--history", action="store_true", help="also the hand-made posts of Nov and Dec 2026")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("idea", help="note something to post about later")
    s.add_argument("text")
    s.add_argument("--kind", default="work", choices=["work", "lesson", "feature", "fix", "release", "manual"])
    s.add_argument("--tool", default="")
    s.set_defaults(fn=cmd_idea)

    s = sub.add_parser("ideas", help="the ideas waiting")
    s.set_defaults(fn=cmd_ideas)

    s = sub.add_parser("set", help="read or change a setting")
    s.add_argument("key")
    s.add_argument("value", nargs="?")
    s.set_defaults(fn=cmd_set)

    s = sub.add_parser("doctor", help="check what Kīrti needs")
    s.set_defaults(fn=cmd_doctor)

    a = ap.parse_args(argv)
    a.fn(a)
