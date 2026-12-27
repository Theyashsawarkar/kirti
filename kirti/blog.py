"""The blog post behind a story: written with the LinkedIn and X versions, published first.

The writer drafts a long post for Vāṅmaya (the user's blog, its own repo) with every story,
and the two social posts stay short and end with its link. The post waits in Kīrti's store
(the `blogs` table, one row per story) until the story's first version is due; then
`ensure_live` writes it into the blog repo, builds the site, commits and pushes (the blog's own
workflow uploads it), and waits until its page answers. Only then is the social post clicked.
A story whose blog post can't go live isn't posted: the version is held and the user told.

The blog repo is ~/personal/vanmaya (the `blog_repo` setting, or KIRTI_BLOG_REPO; set either to
"" to write stories without a blog post). It must have blog.toml and scripts/build.py.
"""
import base64
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from . import db, paths, privacy

SLUG_MARK = "SLUG"            # the writer writes the link with this; Kīrti puts the real slug in
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MIN_WORDS, MAX_WORDS = 300, 2500
TITLE_MAX, SUMMARY_MAX = 90, 200
GIT_TIMEOUT, BUILD_TIMEOUT = 120, 180
LIVE_WAIT = 15 * 60           # the blog's workflow (upload + cache refresh) normally takes 1-3 minutes
LIVE_POLL = 15


class BlogError(RuntimeError):
    """The blog post couldn't be checked, written, pushed or seen live."""


class BlogPrivate(BlogError):
    """It names something private: the user looks at it, trying again won't help."""


def repo(con):
    """The blog repo, or None when stories are written without a blog post."""
    raw = os.environ.get("KIRTI_BLOG_REPO")
    if raw is None:
        raw = db.setting(con, "blog_repo") or ""
    if not raw.strip():
        return None
    r = Path(raw.replace("~", str(Path.home()), 1) if raw.startswith("~") else raw)
    return r if (r / "blog.toml").is_file() and (r / "scripts" / "build.py").is_file() else None


def config(r):
    try:
        return tomllib.loads((r / "blog.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise BlogError(f"can't read {r / 'blog.toml'}: {e}") from None


def base(r):
    return "https://" + str(config(r).get("domain", "")).strip().strip("/")


def categories(r):
    """{key: title} from blog.toml."""
    return {k: str(v.get("title", k)) for k, v in (config(r).get("categories") or {}).items()}


def series(r):
    """{key: "title: blurb"} from blog.toml's [series]: posts that name one are its parts, in date order."""
    return {k: f"{v.get('title', k)}: {v.get('blurb', '')}".strip(": ")
            for k, v in (config(r).get("series") or {}).items()}


def link_template(r):
    return f"{base(r)}/p/{SLUG_MARK}/"


def url(r, slug):
    return f"{base(r)}/p/{slug}/"


def slugify(title):
    s = re.sub(r"[^a-z0-9\s-]", "", title.lower().replace("&", " and "))
    s = re.sub(r"[\s_-]+", "-", s).strip("-")
    if len(s) > 60:
        s = s[:60].rsplit("-", 1)[0]
    return s or "post"


def free_slug(con, r, title):
    """A slug for the title that no post in the blog repo and no story in Kīrti has."""
    taken = {p.stem for p in (r / "posts").glob("*.md")} | {row[0] for row in con.execute("SELECT slug FROM blogs")}
    s, n = slugify(title), 2
    first = s
    while s in taken:
        s, n = f"{first}-{n}", n + 1
    return s


# ───────────────────────── the draft ─────────────────────────

def problems(b, cats, series_keys=None):
    """What's wrong with a draft's blog part, as sentences the writer can act on ([] = fine)."""
    if not isinstance(b, dict):
        return ["'blog' must be {\"title\", \"summary\", \"category\", \"body\"}"]
    errs = [f"blog '{k}' must be a non-empty string" for k in ("title", "summary", "category", "body")
            if not isinstance(b.get(k), str) or not b[k].strip()]
    if errs:
        return errs
    if len(b["title"]) > TITLE_MAX:
        errs.append(f"the blog title is {len(b['title'])} characters; keep it under {TITLE_MAX}")
    if len(b["summary"]) > SUMMARY_MAX:
        errs.append(f"the blog summary is {len(b['summary'])} characters; keep it under {SUMMARY_MAX}")
    if b["category"] not in cats:
        errs.append(f"the blog category must be one of {', '.join(cats)}")
    ser = b.get("series") or ""
    if not isinstance(ser, str) or (ser and ser not in (series_keys or {})):
        errs.append("the blog series must be empty or one of: " + (", ".join(series_keys or {}) or "(none yet)"))
    words = len(re.findall(r"\w+", b["body"]))
    if words < MIN_WORDS:
        errs.append(f"the blog post is {words} words; write at least {MIN_WORDS}: it's where the detail goes")
    if words > MAX_WORDS:
        errs.append(f"the blog post is {words} words; keep it under {MAX_WORDS}")
    if re.search(r"^\+\+\+\s*$", b["body"], re.MULTILINE):
        errs.append("the blog body can't contain a '+++' line (it ends the front matter)")
    prose = re.sub(r"(?ms)^(```|~~~).*?^\1[^\n]*$", "", b["body"])   # a '# ' in a code block is a comment
    if re.search(r"^# ", prose, re.MULTILINE):
        errs.append("the blog body has no '# ' title line: the title is shown above it; use '## ' for sections")
    return errs


def public_texts(b):
    b = b if isinstance(b, dict) else {}
    return [("blog title", b.get("title")), ("blog summary", b.get("summary")), ("blog post", b.get("body")),
            ("search title", b.get("seo_title")), ("search description", b.get("description")),
            ("link-preview title", b.get("og_title"))]


def save(con, story, slug, b, tool="", cover="", commit=True, og="", share=None):
    """share: the post's own search title, description and link-preview title (akarshan's "search",
    "description", "og")."""
    share = share if isinstance(share, dict) else {}
    con.execute("INSERT INTO blogs(story,slug,title,summary,category,series,tool,body,cover,og,seo_title,description,"
                "og_title,state,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'draft',?,?)",
                (story, slug, b["title"].strip(), b["summary"].strip(), b["category"], str(b.get("series") or ""), tool,
                 b["body"].strip() + "\n", str(cover or ""), str(og or ""), str(share.get("search") or "").strip(),
                 str(share.get("description") or "").strip(), str(share.get("og") or "").strip(), db.now(), db.now()))
    db.event(con, "blog", story, "created", slug=slug)
    if commit:
        con.commit()


def reopen(con, story, commit=True):
    """A changed post that was out goes out again (same slug and first date) at the next ensure_live."""
    con.execute("UPDATE blogs SET state='draft', updated=? WHERE story=? AND state IN ('pushed','live')",
                (db.now(), story))
    if commit:
        con.commit()


def get(con, story):
    return con.execute("SELECT * FROM blogs WHERE story=?", (story,)).fetchone()


def _toml_str(s):
    return json.dumps(s, ensure_ascii=False)   # a JSON string is a valid TOML basic string


def markdown(b, day=None):
    """The post file the blog builds from."""
    meta = [f"title = {_toml_str(b['title'])}", f"summary = {_toml_str(b['summary'])}",
            f"date = {(day or date.today()).isoformat()}", f"category = {_toml_str(b['category'])}"]
    ser = _field(b, "series")
    if ser:
        meta.append(f"series = {_toml_str(ser)}")
    for key, field in (("seo_title", "seo_title"), ("description", "description"), ("og_title", "og_title")):
        if _field(b, field):
            meta.append(f"{key} = {_toml_str(_field(b, field))}")
    if _field(b, "og"):
        meta.append(f"og = {_toml_str(og_name(b))}")
    if b["tool"]:
        meta.append(f"tool = {_toml_str(b['tool'])}")
    if b["cover"]:
        meta.append(f"cover = {_toml_str(cover_name(b))}")
    return "+++\n" + "\n".join(meta) + "\n+++\n" + b["body"]


def _field(b, k):
    """A column that rows from before it was added, or plain dicts, may not have."""
    try:
        return b[k] or ""
    except (KeyError, IndexError):
        return ""


def og_name(b):
    return f"{b['slug']}-og{Path(_field(b, 'og')).suffix or '.png'}" if _field(b, "og") else ""


def cover_name(b):
    return f"{b['slug']}{Path(b['cover']).suffix or '.png'}" if b["cover"] else ""


def privacy_hits(b):
    hits = []
    for name, text in public_texts(dict(b)):
        if isinstance(text, str):
            hits += [f"{label} in the {name}" for label in privacy.matches(text)]
    return list(dict.fromkeys(hits))


STAND_IN_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def check_builds(r, b):
    """Builds the blog with this post added, in a scratch folder: a post the builder refuses is
    found when it's written, not at its slot."""
    with tempfile.TemporaryDirectory() as tmp:
        posts = Path(tmp) / "posts"
        shutil.copytree(r / "posts", posts) if (r / "posts").is_dir() else posts.mkdir()
        b = dict(b)
        if not (b.get("cover") and Path(b["cover"]).is_file()):   # the blog refuses a post without a cover: before
            stand_in = Path(tmp) / "cover.png"                    # the image is made, a stand-in shows it builds
            stand_in.write_bytes(base64.b64decode(STAND_IN_PNG))
            b["cover"] = str(stand_in)
        (posts / "media").mkdir(exist_ok=True)
        shutil.copy2(b["cover"], posts / "media" / cover_name(b))
        if _field(b, "og") and Path(b["og"]).is_file():
            shutil.copy2(b["og"], posts / "media" / og_name(b))
        else:
            b["og"] = ""
        (posts / f"{b['slug']}.md").write_text(markdown(b))
        res = _run([sys.executable, "-I", str(r / "scripts" / "build.py"), "--posts", str(posts),
                    "--out", str(Path(tmp) / "docs")], r, BUILD_TIMEOUT)
        if res.returncode != 0:
            return (res.stderr or res.stdout).strip()[-300:] or f"build.py exited {res.returncode}"
    return ""


# ───────────────────────── going live ─────────────────────────

def _run(cmd, cwd, timeout):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"{cmd[0]} took longer than {timeout} s")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def _git(r, *args, timeout=GIT_TIMEOUT):
    res = _run(["git", "-C", str(r), *args], r, timeout)
    if res.returncode != 0:
        raise BlogError(f"git {args[0]} failed: {(res.stderr or res.stdout).strip()[-300:]}")
    return res.stdout.strip()


def answers(link, timeout=20):
    """True when the page is up (200)."""
    if os.environ.get("KIRTI_BLOG_LIVE"):   # tests: "1" up, anything else down
        return os.environ["KIRTI_BLOG_LIVE"] == "1"
    try:
        req = urllib.request.Request(link, method="HEAD", headers={"User-Agent": "kirti"})
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _lock():
    f = paths.data_dir() / "blog.lock"
    f.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)   # a second version of the same story waits for the first to finish
    return fd


def ensure_live(con, story, wait=LIVE_WAIT, say=print, day=None):
    """The story's blog post, live: written into the blog repo, built, committed, pushed and seen
    answering. Returns its URL ('' when the story has no blog post). Raises BlogError.
    day: the story's day. The post is dated it: the blog builds it at its address at once (posts scheduled
    on X and LinkedIn link it) and lists it from that day. A post not listed yet is dated again if its
    story moves."""
    wait = float(os.environ.get("KIRTI_BLOG_WAIT") or wait)   # tests: 0
    fd = _lock()
    try:
        b = get(con, story)
        if not b:
            return ""
        if day is not None:
            was = (b["published_at"] or "")[:10]
            listed = b["state"] == "live" and was and was <= date.today().isoformat()
            if was != day.isoformat() and not listed:
                con.execute("UPDATE blogs SET published_at=?, state=CASE WHEN state='draft' THEN 'draft' ELSE 'dated' END, "
                            "updated=? WHERE story=?", (day.isoformat(), db.now(), story))
                con.commit()
                b = get(con, story)
        r = repo(con)
        if not r:
            raise BlogError("the blog repo isn't there (blog_repo setting / KIRTI_BLOG_REPO)")
        link = url(r, b["slug"])
        if b["state"] == "live" and answers(link):
            return link
        hits = privacy_hits(b)
        if hits:   # the lists may have grown since it was written
            raise BlogPrivate("the blog post names something private or secret: " + "; ".join(hits))
        if b["state"] not in ("pushed", "live"):   # 'dated': written again with its new day
            _write_and_push(r, b, say)
            con.execute("UPDATE blogs SET state='pushed', url=?, error='', updated=? WHERE story=?",
                        (link, db.now(), story))
            db.event(con, "blog", story, "pushed", url=link)
            con.commit()
        say(f"blog: waiting for {link} to answer…")
        end = time.monotonic() + wait
        while not answers(link):
            if time.monotonic() >= end:
                raise BlogError(f"pushed, but {link} didn't answer within {int(wait // 60)} min (the blog's deploy?)")
            time.sleep(LIVE_POLL)
        con.execute("UPDATE blogs SET state='live', published_at=COALESCE(NULLIF(published_at,''),?), error='', "
                    "updated=? WHERE story=?",
                    (db.now(), db.now(), story))
        db.event(con, "blog", story, "live", url=link)
        con.commit()
        say(f"blog: live at {link}")
        refresh_site(con, say)
        return link
    except BlogError as e:
        con.execute("UPDATE blogs SET error=?, updated=? WHERE story=?", (str(e)[:500], db.now(), story))
        con.commit()
        raise
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


SITE_WORKFLOW = "site-aws.yml"


def refresh_site(con, say=print):
    """Starts the website's deploy (its Blog page lists the newest posts), so a new post shows there in
    minutes, not at its hourly rebuild. Never fails the post: it's live either way."""
    site = os.environ.get("KIRTI_SITE_REPO")
    if site is None:
        site = db.setting(con, "site_repo") or ""
    site = site.strip()
    if not site:
        return False
    gh = os.environ.get("KIRTI_GH", "gh")
    env = dict(os.environ)
    owner = site.split("/")[0]
    tok = _run([gh, "auth", "token", "--user", owner], None, 20)
    if tok.returncode == 0 and tok.stdout.strip():
        env["GH_TOKEN"] = tok.stdout.strip()
    try:
        r = subprocess.run([gh, "workflow", "run", SITE_WORKFLOW, "-R", site], capture_output=True, text=True,
                           timeout=60, check=False, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        say(f"blog: the website's deploy didn't start ({e}); its hourly rebuild lists the post")
        return False
    if r.returncode != 0:
        say(f"blog: the website's deploy didn't start ({(r.stderr or r.stdout).strip()[:200]}); "
            "its hourly rebuild lists the post")
        return False
    say(f"blog: {site} is rebuilding, so its Blog page lists the post")
    return True


def _write_and_push(r, b, say):
    if _git(r, "rev-parse", "--abbrev-ref", "HEAD") != "main":
        raise BlogError(f"{r} isn't on main")
    _git(r, "pull", "--ff-only", "-q")
    post = r / "posts" / f"{b['slug']}.md"
    post.parent.mkdir(exist_ok=True)
    again = post.exists()   # a revised post keeps its first date
    first = (b["published_at"] or "")[:10]
    post.write_text(markdown(b, day=date.fromisoformat(first) if first else None))
    files = [post]
    if b["cover"]:
        src = Path(b["cover"])
        if not src.is_file():
            raise BlogError(f"the cover {src} is gone")
        dst = r / "posts" / "media" / cover_name(b)
        dst.parent.mkdir(exist_ok=True)
        shutil.copy2(src, dst)
        files.append(dst)
    if _field(b, "og"):
        src = Path(b["og"])
        if not src.is_file():
            raise BlogError(f"the link-preview image {src} is gone")
        dst = r / "posts" / "media" / og_name(b)
        shutil.copy2(src, dst)
        files.append(dst)
    res = _run([sys.executable, "-I", str(r / "scripts" / "build.py")], r, BUILD_TIMEOUT)
    if res.returncode != 0:
        raise BlogError(f"the blog didn't build: {(res.stderr or res.stdout).strip()[-300:]}")
    rel = [str(f.relative_to(r)) for f in files]
    _git(r, "add", "--", *rel, "docs")
    if _run(["git", "diff", "--cached", "--quiet", "--", *rel, "docs"], r, 30).returncode == 0:
        say(f"blog: {rel[0]} is already as written; nothing to push")   # written again unchanged: already up
        return
    _git(r, "commit", "-q", "-m", f"{'Update' if again else 'Post'}: {b['title']}", "--", *rel, "docs")
    say(f"blog: committed {rel[0]}; pushing…")
    _git(r, "push", "-q", "origin", "HEAD:main")
