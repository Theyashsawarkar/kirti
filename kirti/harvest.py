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

from . import db

LESSON = re.compile(r"^(lesson|learned|learnt|til)\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
WHY = re.compile(r"^why\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE)
SCORES = {"release": 85, "patch": 70, "feature": 65, "lesson": 70}


def git(repo, *args):
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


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
    return [p for p in found if (p / "CHANGELOG.md").exists() and want in git(p, "remote", "get-url", "origin").lower()]


def is_public(con, repo):
    """Asked of GitHub once per repo and remembered; unknown counts as private."""
    key = f"public.{repo.name}"
    known = db.setting(con, key)
    if known:
        return known == "yes"
    url = git(repo, "remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+)", url)
    if not m:
        return False
    exe = os.environ.get("KIRTI_GH", "gh")
    env = dict(os.environ)
    tok = subprocess.run([exe, "auth", "token", "--user", owner(con)], capture_output=True, text=True, check=False)
    if tok.returncode == 0 and tok.stdout.strip():
        env["GH_TOKEN"] = tok.stdout.strip()
    r = subprocess.run([exe, "repo", "view", m.group(1), "--json", "visibility", "-q", ".visibility"],
                       capture_output=True, text=True, check=False, env=env)
    if r.returncode != 0:
        return False
    vis = "yes" if r.stdout.strip().upper() == "PUBLIC" else "no"
    db.set_setting(con, key, vis)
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


def _add(con, title, detail, kind, tool, source, private, score=None):
    key = source["key"]
    if con.execute("SELECT 1 FROM ideas WHERE json_extract(source,'$.key')=?", (key,)).fetchone():
        return None
    state = "held" if any(w in f"{title}\n{detail}".lower() for w in private) else "waiting"
    cur = con.execute("INSERT INTO ideas(title,detail,kind,tool,score,state,created,source) VALUES(?,?,?,?,?,?,?,?)",
                      (title[:140], detail, kind, tool, score or SCORES[kind], state, db.now(), json.dumps(source)))
    db.event(con, "idea", cur.lastrowid, "harvested", idea_kind=kind, key=key)
    return cur.lastrowid, state


def harvest(con, private=(), now=None, only=None):
    """Reads each public repo; returns [(idea id, state, title)] for new ideas."""
    now = now or datetime.now()
    days = int(db.setting(con, "harvest_days") or 14)
    made = []
    for repo in repos(con):
        if only and repo.name not in only:
            continue
        if not repo.exists() or not is_public(con, repo):
            continue
        tool = repo.name if repo.name != "dotfiles" else "vayu"
        seen_key = f"seen.{repo.name}"
        seen = db.setting(con, seen_key)
        since = datetime.fromisoformat(seen) if seen else now - timedelta(days=days)
        sections = changelog_sections(repo)

        # Releases: every tag since the last look, as ONE idea for the newest (its notes and the ones
        # before it), replacing an older waiting release idea of this tool. A patch scores lower.
        tags = []
        for line in git(repo, "for-each-ref", "--sort=creatordate",
                        "--format=%(refname:short)\t%(creatordate:iso-strict)", "refs/tags").splitlines():
            tag, _, when = line.partition("\t")
            if when and datetime.fromisoformat(when).replace(tzinfo=None) > since:
                tags.append(tag)
        if tags:
            newest = tags[-1]
            notes = "\n\n".join(f"{tg}:\n{_section_for(sections, tg)}" for tg in reversed(tags)
                                if _section_for(sections, tg))[:6000]
            title = f"{tool} {newest}" + (f" (and {len(tags) - 1} release(s) before it)" if len(tags) > 1 else "")
            src = {"key": f"{repo.name}:tag:{newest}", "repo": str(repo), "tag": newest, "tags": tags}
            r = _add(con, title, notes, "release", tool, src, private,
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
                          "bullets": [b[:80] for b in fresh]}, private)
                if r:
                    made.append((*r, title))

        # Lessons from commit messages since the last look.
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
            r = _add(con, f"Lesson from {tool}: {lesson[:100]}", f"{subject}\n\n{body.strip()}", "lesson", tool,
                     {"key": f"{repo.name}:commit:{sha[:12]}", "repo": str(repo), "commit": sha[:12]}, private)
            if r:
                made.append((*r, f"Lesson from {tool}"))
        db.set_setting(con, seen_key, now.isoformat(timespec="seconds"))
    con.commit()
    return made
