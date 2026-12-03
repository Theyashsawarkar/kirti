"""The harvester: what happened in the user's public tool repos, as ideas.

New tags become *release* ideas (with that version's CHANGELOG notes), new
"Unreleased" CHANGELOG lines become one *feature* idea per tool per week,
and commits that carry a lesson ("Lesson:", "Learned:", or a fix with a
"Why:" line) become *lesson* ideas. Each idea has a source key, so a run is
idempotent; a repo seen for the first time only yields what happened in the
last `harvest_days` days. Only public repos under the user's GitHub account
are read: a private repo is never a post.
"""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from . import db, privacy

LESSON = re.compile(r"^(lesson|learned|learnt|til)\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
WHY = re.compile(r"^why\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
SCORES = {"release": 85, "patch": 70, "feature": 65, "lesson": 70}
REPO = re.compile(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$")
PUBLIC_DAYS = 7     # how long a yes/no from GitHub is trusted
TIMEOUT = 60        # seconds for one git or gh call


def git(repo, *args):
    """git's output ("" on an error). A call that hangs raises TimeoutExpired: the caller tries later."""
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False, timeout=TIMEOUT)
    return r.stdout.strip() if r.returncode == 0 else ""


def full_name(repo):
    """owner/name of the repo's GitHub origin (dots kept: foo.js stays foo.js), or ""."""
    m = REPO.search(git(repo, "remote", "get-url", "origin"))
    return m.group(1) if m else ""


def owner(con):
    return db.setting(con, "github_owner") or "Theyashsawarkar"


def repos(con):
    """The repos to read: `kirti set repos a,b` (paths), else every repo in
    ~/personal and ~/dotfiles whose origin is the user's GitHub account and that
    keeps a CHANGELOG.md."""
    listed = db.setting(con, "repos")
    if listed:
        return [Path(p).expanduser() for p in listed.split(",") if p.strip()]
    home = Path(os.environ.get("KIRTI_REPOS_HOME", Path.home()))
    found = [home / "dotfiles"] + sorted(p for p in (home / "personal").glob("*") if p.is_dir())
    want = f"{owner(con)}/".lower()
    out = []
    for p in found:
        if not (p / "CHANGELOG.md").exists():
            continue
        try:
            if full_name(p).lower().startswith(want):
                out.append(p)
        except subprocess.TimeoutExpired:
            continue
    return out


def is_public(con, repo, fresh=False):
    """Asked of GitHub and remembered for PUBLIC_DAYS days (`fresh` asks again now);
    unknown (no GitHub origin, gh failing or hanging) counts as private and isn't remembered."""
    try:
        name = full_name(repo)
    except subprocess.TimeoutExpired:
        return False
    if not name:
        return False
    key = f"public.{name.lower()}"
    known = (db.setting(con, key) or "").split()
    if not fresh and len(known) == 2:
        try:
            if datetime.now() - datetime.fromisoformat(known[1]) < timedelta(days=PUBLIC_DAYS):
                return known[0] == "yes"
        except ValueError:
            pass
    exe = os.environ.get("KIRTI_GH", "gh")
    env = dict(os.environ)
    try:
        tok = subprocess.run([exe, "auth", "token", "--user", owner(con)], capture_output=True, text=True,
                             check=False, timeout=TIMEOUT)
        if tok.returncode == 0 and tok.stdout.strip():
            env["GH_TOKEN"] = tok.stdout.strip()
        r = subprocess.run([exe, "repo", "view", name, "--json", "visibility", "-q", ".visibility"],
                           capture_output=True, text=True, check=False, env=env, timeout=TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        return False
    if r.returncode != 0:
        return False
    vis = "yes" if r.stdout.strip().upper() == "PUBLIC" else "no"
    db.set_setting(con, key, f"{vis} {datetime.now().isoformat(timespec='seconds')}")
    return vis == "yes"


def changelog_sections(repo):
    """{heading: body} for each `## ` section of the repo's CHANGELOG.md, in order."""
    text = (repo / "CHANGELOG.md").read_text(errors="replace")
    out, head, body = {}, None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if head is not None:
                out[head] = "\n".join(body).strip()
            head, body = line[3:].strip(), []
        elif head is not None:
            body.append(line)
    if head is not None:
        out[head] = "\n".join(body).strip()
    return out


def bullets(body):
    """Top-level CHANGELOG bullets, each joined to one line."""
    items, cur = [], []
    for line in body.splitlines():
        if line.startswith(("- ", "* ")):
            if cur:
                items.append(" ".join(cur))
            cur = [line[2:].strip()]
        elif cur and line.strip():
            cur.append(line.strip())
    if cur:
        items.append(" ".join(cur))
    return items


def _section_for(sections, tag):
    v = tag.lstrip("v")
    for head, body in sections.items():
        if re.match(rf"^\[?v?{re.escape(v)}\]?(\s|$|\()", head):
            return body
    return ""


def _minor_or_more(tags):
    """True if any tag is an x.y.0 (a minor or major release), not only patches."""
    return any(re.match(r"^v?\d+\.\d+\.0(\D|$)", tg) or re.match(r"^v?\d+\.\d+$", tg) for tg in tags)


def _add(con, title, detail, kind, tool, source, score=None):
    key = source["key"]
    if con.execute("SELECT 1 FROM ideas WHERE json_extract(source,'$.key')=?", (key,)).fetchone():
        return None
    state = "held" if privacy.matches(f"{title}\n{detail}") else "waiting"
    cur = con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
                      (title[:140], detail, kind, tool, score or SCORES[kind], state, db.now(), json.dumps(source)))
    db.event(con, "idea", cur.lastrowid, "harvested", idea_kind=kind, key=key)
    return cur.lastrowid, state


def plural(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def harvest(con, now=None, only=None):
    """Reads each public repo; returns [(idea id, state, title)] for new ideas. Ideas naming
    something private (kirti/privacy.py) are held. A repo whose git hangs is tried next run.
    Everything git says is gathered first; each repo's ideas then go in one short transaction,
    so the store is never held while git runs."""
    now = now or datetime.now()
    days = int(db.setting(con, "harvest_days") or 14)
    made = []
    for repo in repos(con):
        if only and repo.name not in only:
            continue
        if not repo.exists() or not is_public(con, repo):
            continue
        con.commit()
        seen = db.setting(con, f"seen.{repo.name}")
        since = datetime.fromisoformat(seen) if seen else now - timedelta(days=days)
        try:
            found = _gather(repo, since)
        except subprocess.TimeoutExpired:
            continue   # its "seen" mark isn't moved: the next run reads the same span
        try:
            made += _store(con, repo, now, found)
            db.set_setting(con, f"seen.{repo.name}", now.isoformat(timespec="seconds"))   # commits
        except BaseException:
            con.rollback()
            raise
    con.commit()
    return made


def _gather(repo, since):
    """What happened in a repo since `since`, from git and its CHANGELOG (no store access)."""
    sections = changelog_sections(repo)
    tags = []
    for line in git(repo, "for-each-ref", "--sort=creatordate",
                    "--format=%(refname:short)\t%(creatordate:iso-strict)", "refs/tags").splitlines():
        tag, _, when = line.partition("\t")
        # Tag dates carry their own zone; `since` is local time: compare in local time.
        if when and datetime.fromisoformat(when).astimezone().replace(tzinfo=None) > since:
            tags.append(tag)
    lessons = []
    log = git(repo, "log", f"--since={since.isoformat(timespec='seconds')}", "--format=%H%x1f%s%x1f%b%x1e")
    for rec in log.split("\x1e"):
        parts = rec.strip().split("\x1f")
        if len(parts) < 3:
            continue
        sha, subject, body = parts
        m = LESSON.search(body)
        why = WHY.search(body)
        if m:
            lesson = m.group(2).strip()
        elif why and re.match(r"(?i)fix", subject):
            lesson = f"{subject}: {why.group(1).strip()}"
        else:
            continue
        lessons.append((sha, subject, body, lesson))
    return {"sections": sections, "tags": tags, "lessons": lessons}


def _store(con, repo, now, found):
    """The ideas from one repo's `_gather`, in one transaction (the caller commits)."""
    made = []
    tool = repo.name if repo.name != "dotfiles" else "vayu"
    sections, tags = found["sections"], found["tags"]

    # Releases: every tag since the last look, as ONE idea for the newest (its notes and the ones
    # before it), replacing an older waiting release idea of this tool. A patch scores lower.
    if tags:
        newest = tags[-1]
        notes = "\n\n".join(f"{tg}:\n{_section_for(sections, tg)}" for tg in reversed(tags)
                            if _section_for(sections, tg))[:6000]
        title = f"{tool} {newest}" + (f" (and {plural(len(tags) - 1, 'release')} before it)" if len(tags) > 1 else "")
        src = {"key": f"{repo.name}:tag:{newest}", "repo": str(repo), "tag": newest, "tags": tags}
        r = _add(con, title, notes, "release", tool, src,
                 score=SCORES["release"] if _minor_or_more(tags) else SCORES["patch"])
        if r:
            con.execute("UPDATE ideas SET state='dropped' WHERE tool=? AND kind='release' AND state='waiting' "
                        "AND id!=?", (tool, r[0]))
            made.append((*r, title))

    # Unreleased notes: one idea per tool per ISO week, with what's new since the last idea.
    unreleased = bullets(sections.get("Unreleased", ""))
    if unreleased:
        week = now.strftime("%G-W%V")
        had = set()
        for (src,) in con.execute("SELECT source FROM ideas WHERE tool=? AND kind='feature'", (tool,)):
            had.update(json.loads(src).get("bullets", []))
        fresh = [b for b in unreleased if b[:80] not in had]
        if fresh:
            title = f"What's new in {tool}"
            r = _add(con, title, "\n".join(f"- {b}" for b in fresh), "feature", tool,
                     {"key": f"{repo.name}:unreleased:{week}", "repo": str(repo),
                      "bullets": [b[:80] for b in fresh]})
            if r:
                made.append((*r, title))

    # Lessons from commit messages since the last look.
    for sha, subject, body, lesson in found["lessons"]:
        r = _add(con, f"Lesson from {tool}: {lesson[:100]}", f"{subject}\n\n{body.strip()}", "lesson", tool,
                 {"key": f"{repo.name}:commit:{sha[:12]}", "repo": str(repo), "commit": sha[:12]})
        if r:
            made.append((*r, f"Lesson from {tool}"))
    return made
