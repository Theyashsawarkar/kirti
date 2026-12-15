# Vendored from vishvakarma: skills/akarshan/scripts/hooks.py (scripts/vendor-akarshan.sh). Edit it there.
"""ākarṣaṇa: titles, hooks and covers per platform, checked against the facts and drawn to be read in a feed.

  hooks.py derive FACTS                  the shares and ratios the facts prove (what a title or cover may say)
  hooks.py check SPEC --facts FACTS      what's wrong with a hooks spec (errors fail, warnings advise)
  hooks.py html SPEC --platform P        a cover's page (HTML) for one platform, to look at or render yourself
  hooks.py render SPEC --out DIR         every platform's cover as PNG, through headless Chromium

FACTS is a text file, one fact per line, each with its measured numbers ("Merge to live 39–42 min -> 7.9 min").
SPEC is the JSON this skill's SKILL.md describes. Standard library only.
"""
import argparse
import base64
import html
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FONTS = HERE.parent / "assets" / "fonts"

KINDS = ("speed", "bug", "security", "money", "launch", "howto", "design", "crash", "volume")
MOODS = {"red": "#f38ba8", "yellow": "#f9e2af", "green": "#a6e3a1", "peach": "#fab387", "blue": "#89b4fa"}
WALLS = {"red": "#2a1117", "yellow": "#28220f", "green": "#11251a", "peach": "#2b1a10", "blue": "#111a2b"}
VISUALS = ("bars", "artefact", "split", "steps", "meme", "receipt", "count", "none")
# where each kind's cover starts (the first is the default); the reasons are in references/covers.md
RECOMMENDED = {
    "speed": ("bars", "split", "none"), "money": ("receipt", "bars", "split"), "volume": ("count", "bars"),
    "bug": ("artefact", "steps", "meme"), "crash": ("artefact", "meme", "none"), "security": ("artefact", "split", "none"),
    "launch": ("split", "none", "steps"), "howto": ("steps", "split"), "design": ("split", "artefact"),
}
# the shapes each platform shows best in a phone feed (references/covers.md: 4:5 fills ~70% of the screen)
PLATFORMS = {"linkedin": (1080, 1350), "x": (1080, 1350), "blog": (1600, 900), "og": (1200, 630)}
LIMITS = {"blog": 90, "search": 60, "description": 155, "og": 70, "linkedin_hook": 140, "x_hook": 280}

# ───────────────────────── numbers ─────────────────────────

NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
RANGE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*[–-]\s*(\d[\d,]*(?:\.\d+)?)")


def norm(n):
    n = n.replace(",", "")
    return n.rstrip("0").rstrip(".") if "." in n else n


def _down(x, step=1):
    return int(math.floor(x / step + 1e-9) * step)


def quantities(line):
    """A line's measurements as (low, high): a range like 39–42 is one, a single number is (n, n). A number that
    is already a ratio or a share (5x, 80%) isn't a measurement."""
    out, spans = [], []
    for m in RANGE.finditer(line):
        lo, hi = sorted((float(norm(m.group(1))), float(norm(m.group(2)))))
        out.append((lo, hi))
        spans.append(m.span())
    for m in NUM.finditer(line):
        if re.match(r"\s*(?:x\b|×|%)", line[m.end():]) or any(a <= m.start() < b for a, b in spans):
            continue
        v = float(norm(m.group()))
        out.append((v, v))
    return [q for q in out if q[0] > 0]


def derived(facts):
    """{number: how} for every share, ratio, difference and yearly figure two measurements on one fact line
    prove, read modestly: a range counts from its end nearer the other number; a result may round to the
    nearest unit (79.7% as 80), but to 5, 10 or one decimal only down."""
    out = {}
    for line in facts.splitlines():
        qs = quantities(line)
        for x in qs:
            for y in qs:
                big, small = x[0], y[1]
                if small <= 0 or big <= small:
                    continue
                pair = f"{big:g} vs {small:g}"
                less, more = (big - small) / big * 100, (big - small) / small * 100
                for pct, word in ((less, "less"), (more, "more")):
                    for v in {_down(pct), _down(pct, 5), _down(pct, 10), round(pct)}:
                        out.setdefault(str(v), f"{pct:.1f}% {word} ({pair})")
                r = big / small
                for v in {str(_down(r)), str(round(r)), norm(f"{math.floor(r * 10 + 1e-9) / 10:.1f}")}:
                    out.setdefault(v, f"{r:.2f}x ({pair})")
                d = big - small
                for v in {str(_down(d)), norm(f"{math.floor(d * 10 + 1e-9) / 10:.1f}")}:
                    out.setdefault(v, f"a difference of {d:g} ({pair})")
                for v in {str(_down(d * 12)), str(_down(d * 12, 10))}:
                    out.setdefault(v, f"{d:g} a month is {d * 12:g} a year ({pair})")
    return out


def literal(facts):
    return {norm(n) for n in NUM.findall(facts)}


ARROW = re.compile(r"->|→|=>|⇒|\bto\b\s*~?\d")


def measured(facts):
    """The figures of a before -> after (a fact line with an arrow): what titles and covers say as a share, not as
    the figure itself. A version (demo 0.2) or a count (236 databases) is on no such line."""
    return {norm(n) for line in facts.splitlines() if ARROW.search(line) for n in NUM.findall(line)}


# ───────────────────────── checking ─────────────────────────

def _words(s):
    return len(re.findall(r"[\w%×~+−-]+", s or ""))


def x_length(s):
    """X's weighted length: a link counts 23, an emoji or other wide character 2."""
    s = re.sub(r"https?://\S+", "x" * 23, s or "")
    return sum(2 if ord(c) > 0x2FFF else 1 for c in s)


def _texts(spec):
    """(where, text) for everything a reader sees before the story: titles, hooks, covers."""
    out = [(f"titles.{k}", v) for k, v in (spec.get("titles") or {}).items() if isinstance(v, str)]
    for name, c in covers(spec).items():
        for k in ("number", "says", "headline", "chip", "note"):
            if c.get(k):
                out.append((f"cover.{name}.{k}", str(c[k])))
        for lab in c.get("labels") or []:
            out.append((f"cover.{name}.labels", str(lab)))
        v = c.get("visual") or {}
        for k in ("left", "right", "setup", "punch", "title"):
            if isinstance(v.get(k), str):
                out.append((f"cover.{name}.visual.{k}", v[k]))
        for item in v.get("items") or []:
            if isinstance(item, dict):
                out += [(f"cover.{name}.visual.items", str(item.get(k))) for k in ("label", "text") if item.get(k)]
            else:
                out.append((f"cover.{name}.visual.items", str(item)))
    return out


def covers(spec):
    """Each platform's cover: the shared `cover`, with that platform's own keys over it."""
    base = spec.get("cover") or {}
    own = spec.get("platforms") or {}
    return {p: {**base, **(own.get(p) or {})} for p in PLATFORMS}


def check(spec, facts):
    """(errors, warnings) for a hooks spec against the story's facts."""
    err, warn = [], []
    kind = spec.get("kind")
    if kind not in KINDS:
        err.append(f"kind must be one of {', '.join(KINDS)}")
    heat = spec.get("heat", 1)
    if not isinstance(heat, int) or not 0 <= heat <= 3:
        err.append("heat must be 0, 1, 2 or 3")
    titles = spec.get("titles") or {}
    for k in ("blog", "search", "description", "linkedin_hook", "x_hook"):
        if not str(titles.get(k, "")).strip():
            err.append(f"titles.{k} is missing")
    for k, n in LIMITS.items():
        t = str(titles.get(k, ""))
        size = x_length(t) if k == "x_hook" else len(t)
        if size > n:
            err.append(f"titles.{k} is {size} characters; keep it to {n}")
    if str(titles.get("blog", "")).rstrip().endswith("?"):
        warn.append("titles.blog is a question: question titles lose on average; use a statement, keep the question for a hook line")
    if heat == 3 and kind in ("security", "money"):
        err.append(f"heat 3 (a joke) on a {kind} story: trust is the point, keep it at 2 or less")
    # numbers: what the reader sees first may show shares and ratios the facts prove; exact figures wait for the story
    have, proven, pairs = literal(facts), derived(facts), measured(facts)
    counts = {norm(str(c)) for c in spec.get("counts") or []}
    seen = set()
    for where, text in _texts(spec):
        for m in NUM.finditer(text):
            n, after = norm(m.group()), text[m.end():]
            if (where, n) in seen or n in ("0", "1"):
                continue
            seen.add((where, n))
            share = re.match(r"\s*(?:%|x\b|×)", after)
            if share:
                if n not in proven and n not in have:
                    err.append(f"{where}: {m.group()}{after[:1].strip() or '%'} isn't proven by the facts (hooks.py derive)")
            elif n not in have and n not in proven:
                err.append(f"{where}: {m.group()} isn't in the facts")
            elif n in pairs and n not in counts and not re.match(r"\s*(?:st|nd|rd|th)\b", after):
                warn.append(f"{where}: shows {m.group()}, an exact figure, before the story; lead with the share "
                            "(the exact before → after goes in the middle of the post), or list it in \"counts\" if it's the hook itself")
        if re.search(r"\d+\s*%\s*(?:faster|quicker|slower)", text) and spec.get("metric", "time") == "time":
            err.append(f"{where}: '% faster/slower' for a time change is wrong (40 → 8 min is 80% less time, 5x "
                       "faster; 8 → 40 min is 5x slower); say '% less …' or 'Nx', or set \"metric\": \"rate\" if a rate changed")
        if re.search(r"\d+(?:\.\d+)?\s*[x×]\s*cheaper", text):
            err.append(f"{where}: 'x cheaper' is ambiguous; say '% less' or 'a quarter of the cost'")
    # covers
    for name, c in covers(spec).items():
        mood = c.get("mood")
        if mood not in MOODS:
            err.append(f"cover.{name}.mood must be one of {', '.join(MOODS)}")
        if not str(c.get("headline", "")).strip():
            err.append(f"cover.{name}.headline is missing")
        n = _words(c.get("headline"))
        if n > 9:
            err.append(f"cover.{name}.headline is {n} words; at most 9 (6 reads best)")
        elif n > 6:
            warn.append(f"cover.{name}.headline is {n} words; 6 or fewer read best in a feed")
        if len(str(c.get("number", ""))) > 7:
            err.append(f"cover.{name}.number is over 7 characters")
        labs = c.get("labels") or []
        if len(labs) > 4 or any(_words(x) > 3 for x in labs):
            err.append(f"cover.{name}.labels: at most 4, of 1 to 3 words each")
        if _words(c.get("chip")) > 7:
            err.append(f"cover.{name}.chip is over 7 words")
        v = (c.get("visual") or {}).get("type", "none")
        if v not in VISUALS:
            err.append(f"cover.{name}.visual.type must be one of {', '.join(VISUALS)}")
        elif kind in RECOMMENDED and v not in RECOMMENDED[kind] and name == "linkedin":
            warn.append(f"cover visual {v!r} for a {kind} story: the evidence favours {', '.join(RECOMMENDED[kind])}")
        if v == "meme" and kind in ("speed", "money", "launch", "security"):
            warn.append(f"cover.{name}: a meme on a {kind} story: memes help advice and gotcha posts, and lose on wins")
    last = spec.get("last_visuals") or []
    lv = (covers(spec)["linkedin"].get("visual") or {}).get("type", "none")
    if last and last[-1] == lv:
        warn.append(f"the last post used the {lv!r} cover too: vary the layout so no two in a row look alike")
    return err, warn


# ───────────────────────── drawing ─────────────────────────

def _e(s):
    return html.escape(str(s or ""))


def _logo(path):
    """The tool's logo as an <img> (an SVG inlined could run its own script), else a square in the mood colour."""
    p = Path(str(path or ""))
    kinds = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
    if path and p.is_file() and p.suffix.lower() in kinds and p.stat().st_size < 2_000_000:
        data = base64.b64encode(p.read_bytes()).decode()
        return f'<img alt="" src="data:{kinds[p.suffix.lower()]};base64,{data}">'
    return "<i></i>"


def _font_face():
    faces = []
    for fam, f in (("Inter", "inter-latin.woff2"), ("JetBrains Mono", "jetbrains-mono-latin.woff2"), ("Caveat", "caveat-latin.woff2")):
        p = FONTS / f
        if p.is_file():
            faces.append(f'@font-face{{font-family:"{fam}";src:url("{p.as_uri()}") format("woff2");font-weight:100 900}}')
    return "".join(faces)


# type sizes per shape (px on the canvas), large enough to read at phone-feed width
# (portrait shown ~310–390 px wide: the smallest text 52 px; landscape 1600 shown ~380 px on a card: 46 px)
SIZES = {
    "portrait": {"mark": 46, "hero": 300, "says": 62, "head": 84, "label": 54, "chip": 48, "small": 52},
    "landscape": {"mark": 40, "hero": 250, "says": 52, "head": 74, "label": 48, "chip": 42, "small": 46},
    "og": {"mark": 36, "hero": 210, "says": 48, "head": 66, "label": 44, "chip": 38, "small": 44},
}


def _visual(v, mood, z):
    t = v.get("type", "none")
    acc = MOODS[mood]
    if t == "bars":
        items = v.get("items") or []
        top = max([float(i.get("value", 0)) for i in items] + [1])
        rows = []
        for i in items:
            m = MOODS.get(i.get("mood"), acc)
            w = max(6, 100 * float(i.get("value", 0)) / top)
            rows.append(f'<div class="row"><div class="lab">{_e(i.get("label"))}</div><div class="track">'
                        f'<div class="bar" style="width:{w:.1f}%;background:{m}"></div>'
                        f'<b style="color:{m}">{_e(i.get("text", ""))}</b></div></div>')
        return f'<div class="v bars">{"".join(rows)}</div>'
    if t == "artefact":
        ok, end, brk = float(v.get("ok_until", 1)), float(v.get("end", 4)), float(v.get("break_at", v.get("ok_until", 1)))
        okw = 100 * ok / end
        return (f'<div class="v art"><div class="artcap">{_e(v.get("title", ""))}</div>'
                f'<div class="strip"><div class="ok" style="width:{okw:.1f}%"></div><div class="bad"></div>'
                f'<div class="ring" style="left:{100 * brk / end:.1f}%"></div></div>'
                f'<div class="legend"><span style="color:#40a02b">{_e(v.get("ok_label", "fine"))}</span>'
                f'<span style="color:#d20f39">{_e(v.get("bad_label", "fails"))}</span></div>'
                f'<div class="hand">{_e(v.get("note", ""))}</div></div>')
    if t == "split":
        return (f'<div class="v split"><div class="half l"><i>{_e(v.get("left_tag", "before"))}</i><p>{_e(v.get("left"))}</p></div>'
                f'<div class="vs">vs</div><div class="half r"><i>{_e(v.get("right_tag", "now"))}</i>'
                f'<p>{_e(v.get("right"))}</p></div></div>')
    if t == "steps":
        items = v.get("items") or []
        cols = ["#f9e2af", "#f5f0e6", "#f9e2af", "#a6e3a1"]
        notes = "".join(f'<div class="note" style="background:{cols[k % 4] if k < len(items) - 1 else "#a6e3a1"};'
                        f'transform:rotate({(-2.5, 2, -1.5, 3)[k % 4]}deg)"><b>{k + 1}</b>'
                        f'{_e(x if isinstance(x, str) else x.get("text"))}</div>'
                        for k, x in enumerate(items[:4]))
        return f'<div class="v steps">{notes}</div>'
    if t == "meme":
        return (f'<div class="v meme"><div class="setup">{_e(v.get("setup"))}</div>'
                f'<div class="punch">{_e(v.get("punch"))}</div></div>')
    if t == "receipt":
        lines = "".join(f'<div class="ln{" gone" if x.get("gone") else ""}"><span>{_e(x.get("label"))}</span>'
                        f'<span>{_e(x.get("text"))}</span></div>'
                        for x in v.get("items") or [])
        return (f'<div class="v receipt"><div class="rh">{_e(v.get("title", "RECEIPT"))}</div>{lines}'
                f'<div class="tot"><span>{_e(v.get("total_label", "total"))}</span><span>{_e(v.get("total", ""))}</span></div>'
                + (f'<div class="stamp">{_e(v["stamp"])}</div>' if v.get("stamp") else "") + "</div>")
    if t == "count":
        n, hot = int(v.get("n", 0)), set(v.get("hot") or [])
        cells = "".join(f'<i style="background:{MOODS["red"] if k in hot else acc}"></i>' for k in range(min(n, 400)))
        return f'<div class="v count" style="--cols:{int(v.get("cols", 0)) or max(5, round(math.sqrt(n * 1.6)))}">{cells}</div>'
    return ""


CSS = """
*{box-sizing:border-box;margin:0}
html,body{width:WPX;height:HPX;overflow:hidden;background:#0d0e12}
body{--k:1}
body{font-family:"Inter",system-ui,sans-serif;color:#f1f2f4;-webkit-font-smoothing:antialiased}
.c{position:absolute;inset:0;padding:PADpx;display:flex;gap:GAPpx;background:radial-gradient(120% 90% at 22% 18%, WALL 0%, #101114 70%)}
.portrait .c{flex-direction:column}
.landscape .c,.og .c{flex-direction:row;align-items:stretch}
.col{display:flex;flex-direction:column;gap:GAPpx;min-width:0}
.landscape .col.text{flex:0 0 46%}.og .col.text{flex:1 1 auto}
.landscape .col.pic{flex:1 1 auto;justify-content:center}
.portrait .col.pic{flex:1 1 auto;justify-content:center}
.og .col.pic{display:none}
.mark{display:flex;align-items:center;gap:.45em;font:650 calc(var(--k)*MARKpx) Inter;color:#d6d7db}
.mark i{width:1.25em;height:1.25em;border-radius:.38em;background:ACC33;border:3px solid ACC88;display:inline-block}
.mark img{width:1.25em;height:1.25em;border-radius:.3em;object-fit:contain}
.hero{font:850 calc(var(--k)*HEROpx)/.92 Inter;letter-spacing:-.04em;color:ACC;white-space:nowrap}
.says{font:700 calc(var(--k)*SAYSpx)/1.12 Inter;color:#eef0f3;margin-top:-.2em}
.head{font:800 calc(var(--k)*HEADpx)/1.05 Inter;letter-spacing:-.025em;color:#fff;text-wrap:balance}
.chip{align-self:flex-start;display:inline-flex;align-items:center;gap:.5em;padding:.38em .8em;border-radius:999px;
  background:#f1f0ec;color:#121316;font:700 calc(var(--k)*CHIPpx) Inter;white-space:nowrap}
.chip:before{content:"";width:.42em;height:.42em;border-radius:50%;background:#40a02b}
.portrait .chip{margin-top:auto}
.v{width:100%}
.bars .row{margin-bottom:.6em;font-size:calc(var(--k)*LABELpx)}
.bars .lab{font:650 1em Inter;color:#b9bdc6;margin-bottom:.25em}
.bars .track{display:flex;align-items:center;gap:.4em}
.bars .bar{height:1.3em;border-radius:.4em;flex:none}
.bars b{font:850 1.2em Inter;white-space:nowrap}
.art{background:#f6f3ec;border-radius:40px;padding:1em;color:#16171b;font-size:calc(var(--k)*LABELpx);position:relative}
.artcap{font:700 .9em Inter;color:#55565d;margin-bottom:.6em}
.strip{position:relative;display:flex;height:2.2em;border-radius:.5em;overflow:visible}
.strip .ok{background:#40a02b;border-radius:.5em 0 0 .5em}
.strip .bad{flex:1;border-radius:0 .5em .5em 0;background:repeating-linear-gradient(90deg,#d20f39 0 .7em,#e8506c .7em .85em)}
.ring{position:absolute;top:50%;width:3.2em;height:3.2em;margin:-1.6em 0 0 -1.6em;
  border:.16em solid #d20f39;border-radius:50% 46% 52% 44%;transform:rotate(-12deg)}
.legend{display:flex;justify-content:space-between;font:700 .9em Inter;margin-top:.5em}
.hand{font:700 1.5em Caveat,cursive;color:#d20f39;margin-top:.3em;transform:rotate(-2deg)}
.split{display:flex;align-items:center;gap:.4em;font-size:calc(var(--k)*LABELpx)}
.half{flex:1;border-radius:36px;padding:.9em .8em;min-height:5.5em}
.half i{display:block;font:700 .7em "JetBrains Mono";letter-spacing:.12em;text-transform:uppercase;margin-bottom:.5em;font-style:normal}
.half p{font:750 1em/1.2 Inter}
.half.l{background:#3a141d;color:#f6d7df}.half.l i{color:#f38ba8}
.half.r{background:#13311d;color:#d6f3dc}.half.r i{color:#a6e3a1}
.vs{width:2.2em;height:2.2em;border-radius:50%;background:#f1f0ec;color:#111;display:grid;place-items:center;font:900 .8em Inter;flex:none}
.steps{display:grid;grid-template-columns:1fr 1fr;gap:.5em;font-size:calc(var(--k)*LABELpx)}
.note{color:#1a1b1f;border-radius:.25em .25em .7em .25em;padding:.55em .6em;
  font:700 1.15em/1.08 Caveat,cursive;box-shadow:0 .4em .9em rgba(0,0,0,.35)}
.note b{display:block;font:800 .7em Inter;opacity:.55}
.meme{background:#f7f7f5;border-radius:40px;padding:.8em;font-size:calc(var(--k)*LABELpx);color:#16171b}
.setup{font:700 .95em/1.3 Inter;white-space:pre-line;margin-bottom:.6em}
.punch{background:#16171b;color:#f9e2af;border-radius:28px;padding:.7em .8em;font:800 1.05em/1.25 "JetBrains Mono";white-space:pre-line}
.receipt{background:#faf8f3;color:#26272c;border-radius:18px 18px 4px 4px;padding:.9em 1em;
  font:500 calc(var(--k)*LABELpx*.86)/1.5 "JetBrains Mono";transform:rotate(2deg)}
.rh{text-align:center;font-weight:800;letter-spacing:.12em;margin-bottom:.5em}
.ln{display:flex;justify-content:space-between;gap:1em}.ln.gone{color:#b0263e;text-decoration:line-through;text-decoration-thickness:.12em}
.tot{display:flex;justify-content:space-between;border-top:.12em dashed #26272c;
  margin-top:.5em;padding-top:.4em;font-weight:800;font-size:1.25em}
.tot span:last-child{color:#2f8a3a}
.stamp{position:absolute;right:1em;bottom:2.6em;transform:rotate(-14deg);
  border:.14em solid #2f8a3a;color:#2f8a3a;border-radius:.4em;padding:0 .4em;font:900 1em Inter;letter-spacing:.1em}
.receipt{position:relative}
.count{display:grid;grid-template-columns:repeat(var(--cols),1fr);gap:.18em;font-size:calc(var(--k)*LABELpx)}
.count i{aspect-ratio:1;border-radius:22%}
"""

FIT = """<script>
// one scale for every size on the cover: lowered a step at a time until nothing spills out of its box
document.fonts.ready.then(() => {
  const c = document.querySelector('.c'), b = document.body;
  // a tilted note or receipt pokes its corners out by a few pixels: that isn't spilling over
  const out = (a, b) => a > b * 1.04 + 4;
  const over = () => out(c.scrollHeight, c.clientHeight) || out(c.scrollWidth, c.clientWidth) ||
    [...document.querySelectorAll('.col, .hero, .head, .v')].some(e => out(e.scrollWidth, e.clientWidth));
  let k = 1;
  while (k > .45 && over()) { k -= .03; b.style.setProperty('--k', k.toFixed(2)); }
  b.dataset.ready = '1';
});
</script>"""


def page(spec, platform):
    """The cover page (HTML) for one platform, at its size."""
    c = covers(spec)[platform]
    w, h = PLATFORMS[platform]
    shape = "portrait" if h > w else ("og" if platform == "og" else "landscape")
    z = SIZES[shape]
    mood = c.get("mood") if c.get("mood") in MOODS else "green"
    acc = MOODS[mood]
    pad, gap = (72, 30) if shape == "portrait" else ((84, 48) if shape == "landscape" else (60, 30))
    css = CSS
    for k, val in (("WPX", f"{w}px"), ("HPX", f"{h}px"), ("PAD", str(pad)), ("GAP", str(gap)), ("WALL", WALLS[mood]),
                   ("ACC33", acc + "33"), ("ACC88", acc + "88"), ("ACC", acc), ("MARK", str(z["mark"])),
                   ("HERO", str(z["hero"])), ("SAYS", str(z["says"])), ("HEAD", str(z["head"])), ("CHIP", str(z["chip"])),
                   ("LABEL", str(z["label"]))):
        css = css.replace(k, val)
    mark = f'<div class="mark">{_logo(c.get("logo"))}{_e(c.get("mark", ""))}</div>' if c.get("mark") else ""
    hero = f'<div class="hero">{_e(c.get("number"))}</div>' if c.get("number") else ""
    says = f'<div class="says">{_e(c.get("says"))}</div>' if c.get("says") else ""
    head = f'<div class="head">{_e(c.get("headline"))}</div>'
    chip = f'<div class="chip">{_e(c.get("chip"))}</div>' if c.get("chip") and shape != "og" else ""
    vis = _visual(c.get("visual") or {}, mood, z)
    if shape == "portrait":
        body = f'<div class="col text">{mark}{hero}{says}</div><div class="col pic">{vis}</div><div class="col text">{head}{chip}</div>'
    else:
        body = f'<div class="col text">{mark}{hero}{says}{head}{chip}</div><div class="col pic">{vis}</div>'
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{_font_face()}{css}</style></head>'
            f'<body class="{shape}"><div class="c">{body}</div>{FIT}</body></html>')


def chromium():
    """The browser command, as a list: $CHROMIUM (a path or a command with arguments) or the first one installed."""
    if os.environ.get("CHROMIUM"):
        return shlex.split(os.environ["CHROMIUM"])
    for name in ("chromium", "chromium-browser", "google-chrome-stable", "google-chrome", "chrome"):
        if shutil.which(name):
            return [shutil.which(name)]
    return None


def render(spec, out, platforms=None):
    """Writes <platform>.png (and .html) into out; returns the paths. Needs headless Chromium."""
    exe = chromium()
    if not exe:
        raise SystemExit("no Chromium found (set CHROMIUM to its path)")
    out.mkdir(parents=True, exist_ok=True)
    made = []
    for p in platforms or PLATFORMS:
        w, h = PLATFORMS[p]
        page_path = out / f"{p}.html"
        page_path.write_text(page(spec, p))
        png = out / f"{p}.png"
        with tempfile.TemporaryDirectory() as prof:
            subprocess.run([*exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={prof}",
                            "--virtual-time-budget=3000", f"--window-size={w},{h}", f"--screenshot={png}",
                            page_path.as_uri()], check=True, capture_output=True, timeout=120)
        made.append(png)
    return made


# ───────────────────────── command line ─────────────────────────

def _load(p):
    return json.loads(Path(p).read_text())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hooks.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("derive", help="the shares and ratios the facts prove")
    d.add_argument("facts")
    c = sub.add_parser("check", help="check a hooks spec against the facts")
    c.add_argument("spec")
    c.add_argument("--facts", required=True)
    h = sub.add_parser("html", help="a cover's page for one platform")
    h.add_argument("spec")
    h.add_argument("--platform", choices=list(PLATFORMS), default="linkedin")
    r = sub.add_parser("render", help="every platform's cover as PNG")
    r.add_argument("spec")
    r.add_argument("--out", required=True)
    r.add_argument("--platform", action="append", choices=list(PLATFORMS))
    a = ap.parse_args(argv)
    if a.cmd == "derive":
        for n, how in sorted(derived(Path(a.facts).read_text()).items(), key=lambda kv: float(kv[0])):
            print(f"{n:>8}  {how}")
        return 0
    if a.cmd == "check":
        err, warn = check(_load(a.spec), Path(a.facts).read_text())
        for e in err:
            print(f"error: {e}")
        for w in warn:
            print(f"warning: {w}")
        print("ok" if not err else f"{len(err)} error(s)")
        return 1 if err else 0
    if a.cmd == "html":
        sys.stdout.write(page(_load(a.spec), a.platform))
        return 0
    for p in render(_load(a.spec), Path(a.out), a.platform):
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
