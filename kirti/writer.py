"""The writer: an idea becomes a LinkedIn post and an X post, with an image.

The words come from one headless Claude Code run (`claude -p`) in the tool's
repo, with read-only tools, the user's voice file and the idea's facts. It
answers with JSON (the contract below). Kīrti then checks what it got: the
lengths (X counts the way X does), the privacy list, and that the link is
the tool's own. The image is the tool's newest public screenshot, or a card
rendered from the post (headless Chromium, never the user's screen).
Nothing here posts: it returns drafts for the review gate.
"""
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import unicodedata
from datetime import date
from pathlib import Path

from . import paths

X_LIMIT, LI_LIMIT, LI_FOLD = 280, 3000, 210
URL = re.compile(r"https?://\S+")
CONTRACT = """Answer with one JSON object and nothing else:
{"topic": "one line, what the post is about",
 "linkedin": "the LinkedIn post",
 "x": "the X post",
 "card": {"title": "a short headline for the image", "points": ["3 short points, under 70 characters each"]},
 "image": "the file in assets/screenshots/ (listed below) that shows exactly what the post is about, else \"card\"",
 "facts": ["each claim the posts make, with the file or commit it comes from"],
 "guesses": ["anything written as the user's own experience that you could not check, or []"]}"""

DEFAULT_VOICE = """# How I write (Kīrti's voice file: edit freely)

- First person, plain words, short sentences. No hype ("game-changer",
  "revolutionary"), no "I'm excited to announce".
- Open with one emoji that fits, and start each list item with one; never a
  row of emojis, never one on every sentence.
- Lead with what the tool does for a person, then how. If agents can use it
  (an MCP server), say so plainly.
- LinkedIn: the first two lines must make someone want to click "see more".
  A short list of what's new, one line on why it matters, the link alone on
  the last line, then 3 to 5 hashtags.
- X: one idea, under 280 characters (emoji count 2), the link alone on the
  last line (it goes in a reply), at most one hashtag.
- Never claim numbers, users or results that aren't in the facts.
- Never name an employer, a client, a coworker or anything private.
"""


def voice():
    f = paths.config_dir() / "voice.md"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(DEFAULT_VOICE)
    return f.read_text()


def x_weight(text):
    """X's weighted length: a link is 23, emoji and wide characters 2, the rest 1."""
    total, pos = 0, 0
    for m in URL.finditer(text):
        total += _chars(text[pos:m.start()]) + 23
        pos = m.end()
    return total + _chars(text[pos:])


def _chars(s):
    n = 0
    for ch in s:
        o = ord(ch)
        if unicodedata.category(ch) in ("Mn", "Cf") or o in (0xFE0F, 0x200D):
            continue
        n += 2 if (o > 0x2000 and unicodedata.east_asian_width(ch) in ("W", "F")) or o >= 0x1F000 else 1
    return n


def site_url(repo):
    cname = repo / "docs" / "CNAME"
    if cname.exists() and cname.read_text().strip():
        return f"https://{cname.read_text().strip()}/"
    url = subprocess.run(["git", "-C", str(repo), "remote", "get-url", "origin"], capture_output=True,
                         text=True, check=False).stdout.strip()
    m = re.search(r"github\.com[:/](.+?)(\.git)?$", url)
    return f"https://github.com/{m.group(1)}" if m else ""


def site_info(repo):
    f = repo / "site.toml"
    try:
        return tomllib.loads(f.read_text()) if f.exists() else {}
    except tomllib.TOMLDecodeError:
        return {}


def prompt(idea, repo, link):
    info = site_info(repo)
    shots = ", ".join(sorted(p.name for p in (repo / "assets" / "screenshots").glob("*.png"))) or "none"
    about = f"{info.get('name', repo.name)}: {info.get('tagline', '')} ({info.get('kind', '')})".strip()
    return f"""You write social posts for the author of the open-source tool in this folder ({about}).
Read README.md and CHANGELOG.md here (and the commits named below, with git log / git show) so every
claim is true of the tool as it is now. Don't change any file.

What happened (Kīrti's idea #{idea['id']}, a {idea['kind']}):
{idea['title']}
{idea['detail']}

The link for both posts: {link}

Screenshots you may pick for the image (open them to look; pick one only if it shows what the post
is about, in the tool's current look): {shots}

The author's voice (follow it exactly):
{voice()}

Rules: LinkedIn at most {LI_LIMIT} characters, and its first {LI_FOLD} characters must stand on their own.
X at most {X_LIMIT} weighted characters (emoji count 2, a link 23). No private data, no real people's names
other than the author's own tools, nothing about an employer or clients.

{CONTRACT}"""


def check(draft, link, private):
    """What's wrong with a draft, as sentences the writer can act on ([] = fine)."""
    errs = []
    for k in ("linkedin", "x", "topic"):
        if not isinstance(draft.get(k), str) or not draft[k].strip():
            errs.append(f"'{k}' is missing")
    if errs:
        return errs
    li, x = draft["linkedin"].strip(), draft["x"].strip()
    if len(li) > LI_LIMIT:
        errs.append(f"the LinkedIn post is {len(li)} characters; the limit is {LI_LIMIT}")
    if x_weight(x) > X_LIMIT:
        errs.append(f"the X post weighs {x_weight(x)}; the limit is {X_LIMIT}")
    for name, text in (("LinkedIn", li), ("X", x)):
        for u in URL.findall(text):
            if link and u.rstrip("/.,)") != link.rstrip("/"):
                errs.append(f"the {name} post links to {u}; use only {link}")
    low = f"{li}\n{x}".lower()
    hits = [w for w in private if re.search(rf"\b{re.escape(w)}\b", low)]
    if hits:
        errs.append(f"the posts name something private ({len(hits)} word(s)); leave out employers and clients")
    return errs


def ask_claude(text, cwd, timeout=900):
    exe = os.environ.get("KIRTI_CLAUDE", "claude")
    cmd = [*exe.split(), "-p", text, "--output-format", "json",
           "--allowedTools", "Read", "Grep", "Glob", "Bash(git log:*)", "Bash(git show:*)"]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"claude failed: {(r.stderr or r.stdout).strip()[:300]}")
    out = r.stdout
    try:
        out = json.loads(out).get("result", out)
    except (json.JSONDecodeError, AttributeError):
        pass
    m = re.search(r"\{.*\}", out, re.DOTALL)
    if not m:
        raise RuntimeError("claude gave no JSON")
    return json.loads(m.group(0))


def write(idea, repo, private):
    """Returns (draft, problems). Tries twice: the second run is told what was wrong."""
    link = site_url(repo)
    p = prompt(idea, repo, link)
    draft = ask_claude(p, repo)
    errs = check(draft, link, private)
    if errs:
        draft = ask_claude(p + "\n\nYour last answer had these problems; fix them:\n- " + "\n- ".join(errs), repo)
        errs = check(draft, link, private)
    draft["link"] = link
    return draft, errs


# ───────────────────────── the image ─────────────────────────

def screenshot_for(repo, draft):
    """The screenshot the writer picked, if it really is one of the tool's own."""
    name = Path(str(draft.get("image") or "")).name
    shot = repo / "assets" / "screenshots" / name
    return shot if name and name != "card" and shot.suffix == ".png" and shot.is_file() else None


CARD = """<!doctype html><html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0}}
body{{width:1600px;height:900px;background:#000;color:#efe7dc;font-family:"Inter","Onest",system-ui,sans-serif;
  display:flex;align-items:center;padding:0 120px}}
.glass{{width:100%;padding:72px 80px;border-radius:48px;background:rgba(255,255,255,.06);
  border:1px solid rgba(255,255,255,.10)}}
.hd{{display:flex;gap:26px;align-items:center;margin-bottom:40px}}
.logo{{width:104px;height:104px;border-radius:30px;overflow:hidden}} .logo svg,.logo img{{width:104px;height:104px}}
.name{{font-size:40px;font-weight:700}} .kind{{font-size:24px;color:#b9ad9f;margin-top:4px}}
h1{{font-size:64px;line-height:1.08;letter-spacing:-1.2px;margin-bottom:40px}}
li{{list-style:none;font-size:30px;color:#d8cfc3;margin:16px 0;padding-left:34px;position:relative}}
li:before{{content:"";position:absolute;left:0;top:14px;width:14px;height:14px;border-radius:7px;background:#f5a97f}}
.url{{margin-top:44px;font-size:24px;color:#958a7d}}
</style></head><body><div class="glass">
<div class="hd"><div class="logo">{logo}</div><div><div class="name">{name}</div><div class="kind">{kind}</div></div></div>
<h1>{title}</h1><ul>{points}</ul><div class="url">{url}</div></div></body></html>"""


def render_card(repo, draft, out):
    """A 1600x900 card in the Spatial look, from the draft's card field; headless Chromium."""
    info = site_info(repo)
    logo_f = repo / info.get("logo", "assets/logo.svg")
    logo = logo_f.read_text() if logo_f.suffix == ".svg" and logo_f.exists() else ""
    card = draft.get("card") or {}
    page = CARD.format(
        logo=logo, name=html.escape(info.get("name", repo.name)), kind=html.escape(info.get("kind", "")),
        title=html.escape(card.get("title") or draft["topic"]),
        points="".join(f"<li>{html.escape(p)}</li>" for p in (card.get("points") or [])[:3]),
        url=html.escape(draft.get("link", "").removeprefix("https://").rstrip("/")))
    exe = os.environ.get("KIRTI_CHROMIUM") or shutil.which("chromium") or shutil.which("google-chrome-stable")
    if not exe:
        raise RuntimeError("no chromium to render the card")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "card.html"
        src.write_text(page)
        r = subprocess.run([*exe.split(), "--headless", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/p",
                            "--window-size=1600,900", f"--screenshot={out}", src.as_uri()],
                           capture_output=True, text=True, timeout=90, check=False)
    (out.parent / "card.html").write_text(page)
    if not out.exists():
        raise RuntimeError(f"the card didn't render: {r.stderr.strip()[-200:]}")
    return out


def image_for(repo, idea, draft):
    """The screenshot the writer picked for this post; else a card made from the post."""
    shot = screenshot_for(repo, draft)
    folder = paths.images_dir() / f"{repo.name}-{date.today().isoformat()}"
    if shot:
        folder.mkdir(parents=True, exist_ok=True)
        dst = folder / shot.name
        shutil.copy2(shot, dst)
        return dst
    return render_card(repo, draft, folder / "card.png")
