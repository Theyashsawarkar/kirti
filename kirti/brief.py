"""A brief: a story from the user's work (or anything that isn't one of their public tool repos), handed
to Kīrti as facts and files, by the user or by another agent (`kirti idea --file report.html ...`).

The files are copied into a private folder of their own (~/.local/share/kirti/briefs/idea<N>/, 0700):
the writer reads only that folder, the way it reads a tool's repo. An HTML report also gets a .txt
copy of its text, so the writer reads words, not markup. The files may name the employer, a client or
a repo: they never leave the machine; what goes out is the writer's text, and every public text is
checked against the private lists (kirti/privacy.py) before it can be posted.

An image given with --image is the story's picture (and the blog post's cover); the user cleans it
(no names, IDs or URLs) before handing it over. Without one, Kīrti renders a card from the post.
"""
import html
import json
import re
import shutil
from pathlib import Path

from . import paths

TEXT_LIMIT = 60000        # characters of each file the writer is pointed at
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".webp")
TEXT_TYPES = (".md", ".txt", ".html", ".htm", ".json", ".csv", ".log", ".yml", ".yaml", ".toml")


class BriefError(Exception):
    """A file can't be used for a brief."""


def root():
    return paths.data_dir() / "briefs"


def folder_of(idea):
    """The brief's folder for an idea (a dict/row with 'source'), or None when it has none."""
    try:
        src = json.loads(idea["source"] or "{}")
    except (TypeError, KeyError, json.JSONDecodeError):
        return None
    f = src.get("brief")
    return Path(f) if f else None


def image_of(idea):
    """The brief's own picture, when one was given and is still there."""
    f = folder_of(idea)
    try:
        name = json.loads(idea["source"] or "{}").get("image") or ""
    except (TypeError, KeyError, json.JSONDecodeError):
        return None
    p = f / name if f and name else None
    return p if p and p.is_file() else None


def text_of_html(s):
    """An HTML page's readable text: no style, script or tags; table cells kept apart."""
    s = re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h[1-6]|figcaption|section|table)>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", " | ", s)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln and ln != "|")


def make(iid, files=(), image=None):
    """Copies the files (and the image) into the idea's brief folder; returns the idea's source fields."""
    folder = root() / f"idea{iid}"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    root().chmod(0o700)
    names = []
    for f in files:
        src = Path(f).expanduser()
        if not src.is_file():
            raise BriefError(f"no file {src}")
        if src.suffix.lower() not in TEXT_TYPES:
            raise BriefError(f"{src.name}: a brief takes text files ({', '.join(TEXT_TYPES)})")
        dst = folder / src.name
        shutil.copy2(src, dst)
        names.append(dst.name)
        if src.suffix.lower() in (".html", ".htm"):
            txt = folder / (src.stem + ".txt")
            txt.write_text(text_of_html(src.read_text(errors="replace"))[:TEXT_LIMIT])
            names.append(txt.name)
    # what the image card says when the story has no picture of its own (writer.render_card)
    (folder / "site.toml").write_text('name = "Yash Sawarkar"\nkind = "From my work"\n')
    out = {"brief": str(folder), "files": names}
    if image:
        src = Path(image).expanduser()
        if not src.is_file() or src.suffix.lower() not in IMAGE_TYPES:
            raise BriefError(f"{src}: the image must be a {'/'.join(IMAGE_TYPES)} file")
        dst = folder / ("image" + src.suffix.lower())
        shutil.copy2(src, dst)
        out["image"] = dst.name
    return out


def readable(folder):
    """The files the writer should read, text first (an HTML report's .txt rather than its markup)."""
    f = Path(folder)
    have = {p.name for p in f.iterdir() if p.is_file()}
    out = []
    for name in sorted(have):
        p = f / name
        if p.suffix.lower() in (".html", ".htm") and (p.stem + ".txt") in have:
            continue
        if p.suffix.lower() in TEXT_TYPES and name != "site.toml":
            out.append(name)
    return out
