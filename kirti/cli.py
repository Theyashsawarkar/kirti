"""kirti: the command line. The Vyom panel, the phone and agents use the same
functions through `kirti.core` so they all agree."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from . import __version__, db, harvest, importer, paths, slots, tracker, writer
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
                          state="draft", story=made[0] if made else 0)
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
    if when == "next":   # the next free slot after where it is now: "next" never moves a post earlier
        cur = datetime.fromisoformat(p["slot"]) if p["state"] == "scheduled" and p["slot"] else None
        slot = slots.free_slots(con, p["site"], after=max(cur, datetime.now()) if cur else None, n=1, ignore=a.id)[0]
    else:
        slot = when
    slots.disarm(a.id)
    db.update_post(con, a.id, state="scheduled", slot=slot.isoformat(timespec="minutes"), scheduler="kirti",
                   held_reason="")
    slots.arm(con, a.id)
    print(f"#{a.id}: moved to {slots.fmt(slot)}")


def cmd_mark_posted(a):
    """You posted it yourself (X by hand): it counts as posted, its timer goes."""
    con = _con()
    for pid in a.ids:
        p = db.post(con, pid)
        if not p or p["state"] == "posted":
            print(f"#{pid}: nothing to mark")
            continue
        slots.disarm(pid)
        db.update_post(con, pid, state="posted", posted_at=a.at or db.now(), url=a.url or p["url"], held_reason="",
                       scheduler="external")
        db.event(con, "post", pid, "posted by hand")
        con.commit()
        print(f"#{pid}: marked posted")


NET_KEYS = {"linkedin_per_day", "linkedin_per_week", "linkedin_per_run", "x_per_day", "x_per_run", "notes_per_month",
            "min_score", "categories"}


def cmd_net_set(a):
    """Change one of the network skill's limits in its network.toml (shared with the skill)."""
    if a.key not in NET_KEYS:
        sys.exit(f"kirti: {a.key} isn't a network setting ({', '.join(sorted(NET_KEYS))})")
    path = _network_toml()
    if a.key == "categories":
        cats = [c.strip() for c in a.value.split(",") if c.strip()]
        bad = [c for c in cats if c not in ("founder", "recruiter", "engineer", "community")]
        if bad or not cats:
            sys.exit(f"kirti: categories are founder, recruiter, engineer, community (got {a.value!r})")
        value = "[" + ", ".join(f'"{c}"' for c in cats) + "]"
    else:
        if not a.value.isdigit():
            sys.exit(f"kirti: {a.key} takes a whole number")
        value = a.value
    lines = path.read_text().splitlines() if path.exists() else []
    pat = re.compile(rf"^\s*{re.escape(a.key)}\s*=")
    for i, line in enumerate(lines):
        if pat.match(line):
            lines[i] = f"{a.key} = {value}"
            break
    else:
        lines.append(f"{a.key} = {value}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")
    print(f"{a.key} = {value}")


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
    csv_path = Path(a.network or _network_dir() / "contacted.csv")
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


def private_words(generic=True):
    """Words a post must never carry: the user's own list
    (~/.config/kirti/private.txt, one per line) and git's private patterns,
    read at run time so none of them is ever in this repo. `generic` adds
    "client" and "customer", which only mean trouble in a work post (a tool's
    changelog says "MCP client" all the time)."""
    words = {"client", "customer"} if generic else set()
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


def cmd_harvest(a):
    """New tags, changelog notes and lessons in the public tool repos, as ideas."""
    con = _con()
    made = harvest.harvest(con, private=private_words(generic=False), only=set(a.repo) or None)
    for iid, state, title in made:
        print(f"idea #{iid} {'held (names something private)' if state == 'held' else 'added'}: {title}")
    if not made:
        print("Nothing new.")


def _repo_for(con, idea):
    src = json.loads(idea["source"] or "{}")
    if src.get("repo"):
        return Path(src["repo"])
    for r in harvest.repos(con):
        if idea["tool"] and (r.name == idea["tool"] or (r.name == "dotfiles" and idea["tool"] == "vayu")):
            return r
    return None


def write_idea(con, iid, at=None):
    """Draft both posts for an idea, then apply the auto level. Returns the new post ids."""
    idea = con.execute("SELECT * FROM ideas WHERE id=?", (iid,)).fetchone()
    if not idea:
        sys.exit(f"kirti: no idea {iid}")
    if idea["state"] != "waiting":
        sys.exit(f"kirti: idea {iid} is {idea['state']}")
    if idea["kind"] == "work":
        sys.exit("kirti: a work lesson is written by hand for now (kirti add); the writer only writes about tools")
    repo = _repo_for(con, idea)
    if not repo or not repo.exists():
        sys.exit(f"kirti: idea {iid} has no repo to read")
    if not harvest.is_public(con, repo):
        sys.exit(f"kirti: {repo.name} isn't a public repo; Kīrti doesn't post about it")
    print(f"idea #{iid}: writing ({repo.name})…", flush=True)
    try:
        draft, problems = writer.write(dict(idea), repo, private_words(generic=False))
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as e:
        db.event(con, "idea", iid, "write failed", error=str(e))
        con.commit()
        sys.exit(f"kirti: the writer failed: {e}")
    image = ""
    try:
        image = str(writer.image_for(repo, dict(idea), draft))
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        problems.append(f"no image: {e}")
    level = db.setting(con, "auto_level")
    if problems:
        state, why = "held", "; ".join(problems)
    elif draft.get("guesses"):
        state, why = "held", "it guesses at your own experience: " + "; ".join(map(str, draft["guesses"]))[:300]
    else:
        state, why = ("draft" if level in ("off", "ask") else "scheduled"), ""
    if at:
        state = "draft" if at == "draft" else state
    texts = {"linkedin": draft.get("linkedin", ""), "x": draft.get("x", "")}
    source = {**json.loads(idea["source"] or "{}"), "idea": iid, "facts": draft.get("facts", []),
              "guesses": draft.get("guesses", [])}
    made = []
    for site in ("linkedin", "x"):
        text = texts[site].strip()
        if not text:
            continue
        pid = db.add_post(con, topic=draft.get("topic") or idea["title"], site=site, text=text, kind=idea["kind"],
                          tool=idea["tool"], image=image, state="draft", source=source, story=made[0] if made else 0)
        made.append(pid)
        if state == "held":
            db.update_post(con, pid, state="held", held_reason=why)
            print(f"#{pid} {site}: held: {why}")
        elif state == "draft":
            print(f"#{pid} {site}: draft, waiting for you (kirti approve {pid})")
        else:
            _schedule_written(con, pid, site, at)
    con.execute("UPDATE ideas SET state='written' WHERE id=?", (iid,))
    db.event(con, "idea", iid, "written", posts=made, state=state)
    con.commit()
    return made


def _schedule_written(con, pid, site, at=None):
    """A written post's slot: never sooner than the Veto notice allows, so the user always hears first."""
    when = slots.parse_when(at) if at and at not in ("draft",) else "next"
    if when == "now":
        when = "next"
    if when == "next":
        after = datetime.now() + timedelta(hours=float(db.setting(con, "notice_hours")) + 0.5)
        when = slots.free_slots(con, site, after=after, n=1, ignore=pid)[0]
    db.update_post(con, pid, state="scheduled", slot=when.isoformat(timespec="minutes"), scheduler="kirti")
    slots.arm(con, pid)
    print(f"#{pid} {site}: scheduled for {slots.fmt(when)}")


def cmd_write(a):
    write_idea(_con(), a.id, at=a.at)


def cmd_approve(a):
    """A draft (Ask level, or held after you looked at it) gets the next free slot."""
    con = _con()
    for pid in a.ids:
        p = db.post(con, pid)
        if not p or p["state"] not in ("draft", "held"):
            print(f"#{pid}: not a draft")
            continue
        db.update_post(con, pid, held_reason="")
        _schedule_written(con, pid, p["site"])


def cmd_auto(a):
    """The daily run: harvest, then write the best idea if a slot in the next week is free."""
    if a.install or a.uninstall:
        return slots.auto_timer(install=a.install)
    con = _con()
    level = db.setting(con, "auto_level")
    made = harvest.harvest(con, private=private_words(generic=False))
    print(f"harvest: {len(made)} new idea(s)")
    if a.track:
        try:
            print(f"reach: read {len(tracker.track(con))} posted version(s)")
        except (SutraError, Stopped) as e:
            print(f"reach: not read ({e})")
    if level == "off":
        return print("auto_level is off: nothing written")
    week = (datetime.now() + timedelta(days=7)).isoformat(timespec="minutes")
    planned = con.execute("SELECT COUNT(*) FROM posts WHERE state IN ('scheduled','draft','held') AND site='linkedin' "
                          "AND (slot='' OR slot<=?)", (week,)).fetchone()[0]
    if planned >= int(db.setting(con, "per_week")):
        return print(f"{planned} post(s) already planned this week: nothing written")
    today = datetime.now().date().isoformat()
    if con.execute("SELECT 1 FROM events WHERE kind='idea' AND what='written' AND ts>=?", (today,)).fetchone():
        return print("already wrote one today")
    # A tool posted about (or planned) in the last two weeks waits its turn.
    recent = (datetime.now() - timedelta(days=int(db.setting(con, "tool_gap_days")))).isoformat(timespec="minutes")
    off = [t for t in db.setting(con, "tools_off").split(",") if t]
    marks = ",".join("?" * len(off)) or "''"
    best = con.execute("SELECT * FROM ideas WHERE state='waiting' AND kind!='work' AND score>=? AND tool NOT IN "
                       "(SELECT tool FROM posts WHERE tool!='' AND state NOT IN ('skipped','failed') "
                       f"AND (slot>=? OR created>=?)) AND tool NOT IN ({marks}) "
                       "ORDER BY score DESC, created DESC, id DESC LIMIT 1",
                       (int(db.setting(con, "write_min_score")), recent, recent, *off)).fetchone()
    if not best:
        return print("no idea scores high enough to write")
    write_idea(con, best["id"])


OUTREACH_PROMPT = (
    "Run the network skill: today's LinkedIn outreach within the limits it reports (net.py status), in the user's own "
    "browser through sutradhar. Use personalised notes only if LinkedIn's 'Add a note' box says some remain. Follow on X "
    "within its limit too. Log every action with net.py, write the report, and end with one short paragraph: how many "
    "requests and follows went out and who the best three were. Never message anyone.")


def cmd_outreach(a):
    """Today's outreach: the network skill, run by Claude in your browser, within the limits in network.toml."""
    lock = paths.data_dir() / "outreach.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < 3 * 3600:
        sys.exit("kirti: an outreach run is already going (started " + datetime.fromtimestamp(lock.stat().st_mtime)
                 .strftime("%H:%M") + ")")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(os.getpid()))
    log = paths.data_dir() / f"outreach-{datetime.now():%Y-%m-%d-%H%M}.log"
    skill = Path.home() / ".claude/skills/network/scripts"
    exe = os.environ.get("KIRTI_CLAUDE", "claude")
    cmd = [*exe.split(), "-p", OUTREACH_PROMPT + (f" Focus: {a.focus}." if a.focus else ""), "--output-format", "json",
           "--allowedTools", "mcp__sutradhar", f"Bash(python3 {skill}/net.py:*)", "Read", "Write", "Skill"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3 * 3600, check=False)
        out = r.stdout
        try:
            out = json.loads(out).get("result", out)
        except (json.JSONDecodeError, AttributeError):
            pass
        log.write_text(f"$ {' '.join(cmd[:2])} …\n\n{out}\n{r.stderr}")
        summary = (out or r.stderr or "").strip().splitlines()[-1:] or ["finished"]
        ok = r.returncode == 0
        _notify("Outreach done" if ok else "Outreach stopped", summary[0][:300], urgent=not ok)
        print(summary[0] if ok else f"kirti: outreach stopped: {summary[0]}")
        if not ok:
            sys.exit(1)
    finally:
        lock.unlink(missing_ok=True)
    importer.network(_con(), _network_dir() / "contacted.csv")


def _network_toml():
    return Path(os.environ.get("KIRTI_NETWORK_TOML") or Path.home() / ".config/vishvakarma/network.toml")


def _network_dir():
    try:
        cfg = tomllib.loads(_network_toml().read_text())
    except (OSError, tomllib.TOMLDecodeError):
        cfg = {}
    return Path(str(cfg.get("data_dir", "~/Documents/network"))).expanduser()


def cmd_track(a):
    """Read each posted version's reach from your own LinkedIn and X pages (read-only)."""
    con = _con()
    try:
        done = tracker.track(con, days=a.days)
    except (SutraError, Stopped) as e:
        sys.exit(f"kirti: couldn't read reach: {e}")
    for pid, views in sorted(done.items()):
        p = db.post(con, pid)
        print(f"#{pid} {p['site']}: {views} reach · {p['topic'][:60]}")
    if not done:
        print("Nothing posted lately to read.")


def cmd_idea_state(a):
    """drop / later / restore an idea (the window's Drop, Later, Bring it back)."""
    con = _con()
    for iid in a.ids:
        row = con.execute("SELECT * FROM ideas WHERE id=?", (iid,)).fetchone()
        if not row:
            print(f"idea #{iid}: no such idea")
            continue
        if a.cmd == "drop":
            con.execute("UPDATE ideas SET state='dropped' WHERE id=?", (iid,))
        elif a.cmd == "later":   # down the list for a week: a lower score and a fresh date
            con.execute("UPDATE ideas SET score=MAX(0, score-10), created=? WHERE id=?", (db.now(), iid))
        else:
            con.execute("UPDATE ideas SET state='waiting' WHERE id=?", (iid,))
        db.event(con, "idea", iid, a.cmd)
        print(f"idea #{iid}: {a.cmd if a.cmd != 'restore' else 'back in the list'}")
    con.commit()


def cmd_hello(a):
    """Mark that you said hello to someone who accepted (Kīrti never messages anyone)."""
    con = _con()
    n = con.execute("UPDATE people SET status='hello', last_ts=? WHERE key=? AND status='accepted'",
                    (db.now(), a.key)).rowcount
    con.commit()
    print("marked: you said hello" if n else "kirti: no accepted person with that key")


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

    s = sub.add_parser("outreach", help="today's outreach: the network skill in your browser, within your limits")
    s.add_argument("--focus", default="", help="e.g. 'LinkedIn only'")
    s.set_defaults(fn=cmd_outreach)

    s = sub.add_parser("mark-posted", help="you posted these yourself (X by hand)")
    s.add_argument("ids", nargs="+", type=int)
    s.add_argument("--url", default="")
    s.add_argument("--at", default="")
    s.set_defaults(fn=cmd_mark_posted)

    s = sub.add_parser("net-set", help="change a network limit in network.toml (shared with the network skill)")
    s.add_argument("key")
    s.add_argument("value")
    s.set_defaults(fn=cmd_net_set)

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

    s = sub.add_parser("harvest", help="new tags, changelog notes and lessons in your public tool repos, as ideas")
    s.add_argument("repo", nargs="*", help="only these repos (folder names)")
    s.set_defaults(fn=cmd_harvest)

    s = sub.add_parser("write", help="draft an idea's posts (claude -p), then follow the auto level")
    s.add_argument("id", type=int)
    s.add_argument("--at", help="'draft' to keep it a draft, or a time; default the auto level's choice")
    s.set_defaults(fn=cmd_write)

    s = sub.add_parser("approve", help="give drafts the next free slots")
    s.add_argument("ids", type=int, nargs="+")
    s.set_defaults(fn=cmd_approve)

    s = sub.add_parser("auto", help="the daily run: harvest, and write the best idea when the week has room")
    s.add_argument("--install", action="store_true", help="run it every day at 10:30 (a systemd user timer)")
    s.add_argument("--uninstall", action="store_true")
    s.add_argument("--no-track", dest="track", action="store_false", help="skip reading reach")
    s.set_defaults(fn=cmd_auto)

    s = sub.add_parser("track", help="read each posted version's reach from your own pages (read-only)")
    s.add_argument("--days", type=int, default=30, help="posts from the last N days")
    s.set_defaults(fn=cmd_track)

    for name, what in (("drop", "drop ideas"), ("later", "push ideas down the list for a week"),
                       ("restore", "bring dropped ideas back")):
        s = sub.add_parser(name, help=what)
        s.add_argument("ids", type=int, nargs="+")
        s.set_defaults(fn=cmd_idea_state)

    s = sub.add_parser("hello", help="mark that you said hello to someone who accepted")
    s.add_argument("key", help="linkedin:<slug> or x:<handle>")
    s.set_defaults(fn=cmd_hello)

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
