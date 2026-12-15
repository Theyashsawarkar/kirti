"""A story's hook and the chart that proves it, drawn for its cover (kirti/cover.py, look "8c", chosen 2026-12-14).

The writer gives each story a `cover`:

    {"big": "128", "sub": "test files failed after minute 12",
     "title": "Our test database died at minute 12. 128 files failed after it.",
     "mood": "red", "fix": "Fixed: merge to live in 7.9 min",
     "chart": {"type": "cascade", ...}}

`mood` is the hook's feeling and picks the one colour that leads (the theme's meaning colours): red when
something broke or was at risk, yellow when it was stuck or waiting, green for a win or a saving, peach for a
gotcha to look at closely. Green otherwise appears only as the payoff (the fix chip, the "now" bar).

Chart types (every number in them comes from the story's facts; `check()` holds a cover whose numbers don't):

  bars      {"title", "rows": [{"label", "before", "before_text", "after", "after_text"}], "note"}
  timeline  {"title", "from", "to", "unit", "spans": [{"from", "to", "label", "tone"}],
             "marks": [{"at", "label", "tone"}], "note"}
  cascade   {"title", "end", "unit", "break_at", "break_label", "fail_label", "note"}
  ticks     {"title", "before_label", "before_count", "before_text", "now_label", "now_count", "now_text"}
  flow      {"title", "nodes": ["…", …], "highlight": i, "highlight_label", "footer", "footer_tone"}
  compare   {"title", "before": {"head", "lines": [...]}, "now": {"head", "lines": [...]}}

`tone` is bad, wait, ok or plain.
"""
import html
import math
import re

MOODS = {"red": "#f38ba8", "yellow": "#f9e2af", "green": "#a6e3a1", "peach": "#fab387"}
WALLS = {"red": "#2a1117", "yellow": "#28220f", "green": "#11251a", "peach": "#2b1a10"}
GREEN, GREY, DIM, INK, LINE, CARD = "#a6e3a1", "#5b5e6b", "#9a9ca5", "#e6e7ea", "#2c2e36", "#1c1d23"
TYPES = ("bars", "timeline", "cascade", "ticks", "flow", "compare")


def _e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _t(x, y, s, size=28, w=500, fill=INK, a="start", mono=False):
    fam = ' font-family="JetBrains Mono"' if mono else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{w}" fill="{fill}" '
            f'text-anchor="{a}"{fam}>{_e(s)}</text>')


def _r(x, y, w, h, fill, r=12, extra=""):
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{h:.1f}" rx="{r}" fill="{fill}" {extra}/>'


def _tone(t, mood):
    return {"bad": MOODS["red"] if mood != "red" else mood_c(mood), "wait": MOODS["yellow"],
            "ok": GREEN}.get(t, GREY)


def mood_c(mood):
    return MOODS.get(mood, MOODS["green"])


def _head(c, mood):
    return _t(0, 40, c.get("title", ""), 30, 700)


def bars(c, mood):
    rows = [r for r in c.get("rows", []) if isinstance(r, dict)][:3]
    top = max([_num(r.get("before")) for r in rows] + [_num(r.get("after")) for r in rows] + [1e-9])
    bc = mood_c(mood) if mood in ("red", "yellow") else GREY
    s, y, X, W = _head(c, mood), 100, 250, 520
    for r in rows:
        b, a = _num(r.get("before")), _num(r.get("after"))
        s += _t(0, y + 30, r.get("label", ""), 30, 700)
        wb, wa = max(W * b / top, 36), max(W * a / top, 36)
        s += _r(X, y, wb, 44, bc, 22) + _t(X + wb + 16, y + 33, r.get("before_text", ""), 28, 600, DIM)
        s += _r(X, y + 60, wa, 44, GREEN, 22) + _t(X + wa + 16, y + 93, r.get("after_text", ""), 30, 750, GREEN)
        y += 150
    s += _r(0, y + 4, 24, 24, bc, 12) + _t(36, y + 24, "before", 24, 500, DIM)
    s += _r(160, y + 4, 24, 24, GREEN, 12) + _t(196, y + 24, "now", 24, 500, DIM)
    if c.get("note"):
        s += _t(0, y + 90, c["note"], 28, 700, mood_c(mood))
    return s


def timeline(c, mood):
    lo, hi = _num(c.get("from")), _num(c.get("to"), 1)
    hi = hi if hi > lo else lo + 1
    X = lambda v: 30 + (min(max(_num(v), lo), hi) - lo) / (hi - lo) * 930
    s, base = _head(c, mood), 290
    s += f'<line x1="30" y1="{base}" x2="960" y2="{base}" stroke="{LINE}" stroke-width="5" stroke-linecap="round"/>'
    for sp in [x for x in c.get("spans", []) if isinstance(x, dict)][:5]:
        x1, x2 = X(sp.get("from")), X(sp.get("to"))
        col = _tone(sp.get("tone"), mood)
        s += _r(x1, base - 32, max(x2 - x1, 30), 64, col, 32)
        if sp.get("label"):
            s += _t((x1 + x2) / 2, base - 56, sp["label"], 26, 700, col, "middle")
    for i, m in enumerate([x for x in c.get("marks", []) if isinstance(x, dict)][:5]):
        x, col = X(m.get("at")), _tone(m.get("tone"), mood) if m.get("tone") != "plain" else DIM
        s += f'<line x1="{x:.1f}" y1="{base + 40}" x2="{x:.1f}" y2="{base + 60}" stroke="{col}" stroke-width="4"/>'
        s += _t(min(max(x, 70), 900), base + 96 + (i % 2) * 34, m.get("label", ""), 24, 650, col, "middle")
    s += _t(30, 130, f'{c.get("from_label", "")}', 22, 500, DIM)
    if c.get("note"):
        s += _t(0, 540, c["note"], 30, 700, mood_c(mood))
    return s


def cascade(c, mood):
    end = max(_num(c.get("end"), 1), 1)
    brk = min(max(_num(c.get("break_at")), 0), end)
    unit = c.get("unit", "")
    X = lambda v: 40 + v * (900 / end)
    col, base = mood_c(mood), 440
    s = _head(c, mood)
    if c.get("end_label"):
        s += _t(980, 40, c["end_label"], 26, 700, col, "end")
    s += f'<line x1="40" y1="{base}" x2="940" y2="{base}" stroke="{LINE}" stroke-width="4" stroke-linecap="round"/>'
    for v in sorted({0, brk, round(end / 2), end}):
        s += _t(X(v), base + 40, f"{v:g} {unit}".strip(), 22, 700 if v == brk else 500, col if v == brk else DIM, "middle")
    n_ok = 5
    for i in range(n_ok):
        x = X(brk * (i + 0.6) / (n_ok + 0.4))
        s += _r(x - 8, base - 130, 16, 130, GREY, 7)
    s += _t(X(brk / 2), base - 150, c.get("ok_label", ""), 22, 500, DIM, "middle")
    s += (f'<line x1="{X(brk):.1f}" y1="{base - 250}" x2="{X(brk):.1f}" y2="{base}" stroke="{col}" stroke-width="5" '
          f'stroke-dasharray="2 10" stroke-linecap="round"/>')
    s += _t(X(brk) + 16, base - 224, c.get("break_label", ""), 26, 700, col)
    n = 17
    for i in range(n):
        v = brk + (end - brk) * (0.04 + 0.92 * i / (n - 1))
        x, a = X(v), min(78, 8 + i * 6)
        s += (f'<rect x="{x - 8:.1f}" y="{base - 130}" width="16" height="130" rx="7" fill="{col}" '
              f'opacity="{0.55 + 0.45 * i / n:.2f}" transform="rotate({a} {x + 8:.1f} {base})"/>')
    s += _t((X(brk) + X(end)) / 2, base - 168, c.get("fail_label", ""), 24, 650, col, "middle")
    if c.get("note"):
        s += _t(40, 560, c["note"], 28, 700, GREEN)
    return s


def ticks(c, mood):
    nb = int(min(max(_num(c.get("before_count")), 0), 60))
    nn = int(min(max(_num(c.get("now_count")), 0), 60))
    col = mood_c(mood) if mood in ("red", "yellow", "peach") else GREY
    s = _head(c, mood)

    def row(y, label, n, tone, text, text_col):
        out = _t(0, y + 8, label, 26, 600, DIM)
        out += f'<line x1="170" y1="{y}" x2="980" y2="{y}" stroke="{LINE if n else GREEN}" stroke-width="{4 if n else 6}" stroke-linecap="round"/>'
        for i in range(n):
            x = 170 + (i + 0.5) * (810 / max(n, 1))
            out += f'<line x1="{x:.1f}" y1="{y - 50}" x2="{x:.1f}" y2="{y}" stroke="{tone}" stroke-width="5" stroke-linecap="round"/>'
        out += _t(170, y + 56, text, 26, 650, text_col)
        return out
    s += row(190, c.get("before_label", "before"), nb, col, c.get("before_text", ""), col if col != GREY else DIM)
    s += row(400, c.get("now_label", "now"), nn, GREEN, c.get("now_text", ""), GREEN)
    return s


def flow(c, mood):
    nodes = [str(n) for n in c.get("nodes", [])][:6] or ["…"]
    hi = int(_num(c.get("highlight"), -1))
    n, s, y = len(nodes), _head(c, mood), 170
    gap = 24
    w = (980 - gap * (n - 1)) / n
    s = ('<defs><marker id="ar" viewBox="0 0 10 10" refX="6" refY="5" markerWidth="5" markerHeight="5" orient="auto">'
         f'<path d="M0 0L10 5L0 10z" fill="{DIM}"/></marker></defs>') + s
    for i, t in enumerate(nodes):
        x = i * (w + gap)
        on = i == hi
        s += _r(x, y, w, 110, "#22332a" if on and mood == "green" else ("#2a1d22" if on else CARD), 26,
                f'stroke="{mood_c(mood)}" stroke-width="3"' if on else "")
        lines = _wrap(t, max(int(w / 14), 6))[:2]
        size = 26 if max(len(x_) for x_ in lines) * 14 <= w else 22
        for j, part in enumerate(lines):
            s += _t(x + w / 2, y + 64 + (j - (len(lines) - 1) / 2) * 30, part, size, 650, INK, "middle")
        if i < n - 1:
            s += (f'<path d="M{x + w + 3:.1f} {y + 55} L{x + w + gap - 4:.1f} {y + 55}" stroke="{DIM}" stroke-width="4" '
                  'marker-end="url(#ar)"/>')
    if 0 <= hi < n and c.get("highlight_label"):
        s += _t(min(max(hi * (w + gap) + w / 2, 200), 780), y + 160, c["highlight_label"], 24, 650, mood_c(mood), "middle")
    if c.get("footer"):
        col = _tone(c.get("footer_tone"), mood) if c.get("footer_tone") in ("bad", "wait", "ok") else INK
        s += _r(0, 410, 980, 120, "#1b1c22", 30) + _t(40, 482, c["footer"], 30, 700, col)
    return s


def compare(c, mood):
    s = _head(c, mood)
    for i, key in enumerate(("before", "now")):
        side = c.get(key) if isinstance(c.get(key), dict) else {}
        x = i * 505
        col = (mood_c(mood) if mood in ("red", "yellow", "peach") else GREY) if key == "before" else GREEN
        s += _r(x, 80, 475, 470, CARD, 30, f'stroke="{col}" stroke-width="3"')
        s += _t(x + 34, 140, side.get("head", key), 30, 750, col)
        y = 200
        for line in [str(v) for v in side.get("lines", [])][:5]:
            for part in _wrap(line, 27)[:2]:
                s += _t(x + 34, y, part, 28, 500, INK)
                y += 38
            y += 22
    return s


def _wrap(text, n):
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > n:
            out.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    return out + ([cur] if cur else [])


DRAW = {"bars": bars, "timeline": timeline, "cascade": cascade, "ticks": ticks, "flow": flow, "compare": compare}


def svg(cover):
    c = cover.get("chart") if isinstance(cover.get("chart"), dict) else {}
    draw = DRAW.get(c.get("type"), compare)
    return f'<svg viewBox="0 0 1000 600" width="740" height="610">{draw(c, cover.get("mood", "green"))}</svg>'


# --- the guard ----------------------------------------------------------------------------------------------

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _norm(n):
    n = n.replace(",", "")
    return n.rstrip("0").rstrip(".") if "." in n else n


SCALE = ("before", "after", "from", "to", "at")   # positions on a chart, never printed (their *_text and labels are)
WORDS = {w: str(i) for i, w in enumerate(["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"])}


def _texts(x):
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ("type", "tone", "footer_tone", "mood", "highlight"):
                continue
            if k in SCALE and isinstance(v, (int, float)):
                continue
            yield from _texts(v)
    elif isinstance(x, list):
        for v in x:
            yield from _texts(v)
    elif isinstance(x, (int, float)) and not isinstance(x, bool):
        yield f"{x:g}"
    elif x is not None:
        yield str(x)


def _down(x, step=1):
    return int(math.floor(x / step + 1e-9) * step)


_RANGE = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*[–-]\s*(\d[\d,]*(?:\.\d+)?)")


def _quantities(line):
    """The numbers on a line as (low, high): a range like 39–42 is one measurement, a single number is (n, n)."""
    out, spans = [], []
    for m in _RANGE.finditer(line):
        lo, hi = sorted((float(_norm(m.group(1))), float(_norm(m.group(2)))))
        out.append((lo, hi))
        spans.append(m.span())
    for m in _NUM.finditer(line):
        if re.match(r"\s*(?:x\b|×|%)", line[m.end():]):   # already a ratio or a share, not a measurement
            continue
        if not any(a <= m.start() < b for a, b in spans):
            v = float(_norm(m.group()))
            out.append((v, v))
    return [q for q in out if q[0] > 0]


def derived(source):
    """Numbers a cover may show that the facts don't spell out but prove: from two measurements on the same
    line (a before and an after), the share less or more, the ratio, the difference, and a monthly figure as a
    year. Always the modest reading: a range counts from its end nearer the other number; a result may be
    rounded to the nearest unit (79.7% as ~80%), but to 5 or 10 and to one decimal only DOWN."""
    out = set()
    for line in (source or "").splitlines():
        qs = _quantities(line)
        for x in qs:
            for y in qs:
                big, small = x[0], y[1]            # the bigger one's low end, the smaller one's high end
                if small <= 0 or big <= small:
                    continue
                for pct in ((big - small) / big * 100, (big - small) / small * 100):   # % less, % more
                    out |= {str(_down(pct, k)) for k in (1, 5, 10)} | {str(round(pct))}   # ~80% for 79.7
                r = big / small                                                        # 5x, 4.3x
                out |= {str(_down(r)), str(round(r)), _norm(f"{math.floor(r * 10 + 1e-9) / 10:.1f}")}
                out |= {str(_down(big - small)), _norm(f"{math.floor((big - small) * 10 + 1e-9) / 10:.1f}")}
                out |= {str(_down((big - small) * 12, k)) for k in (1, 10)}           # per month, as a year
    return out


def problems(cover, source):
    """What's wrong with a cover: missing parts, an unknown chart or mood, and every number it shows that the
    story's own text (facts, blog post) doesn't have. A chart's scale numbers count too."""
    out = []
    if not isinstance(cover, dict):
        return ["no cover"]
    for k in ("big", "sub", "title", "mood"):
        if not str(cover.get(k, "")).strip():
            out.append(f"cover has no {k}")
    if cover.get("mood") not in MOODS:
        out.append(f"mood {cover.get('mood')!r} isn't red, yellow, green or peach")
    c = cover.get("chart")
    if not isinstance(c, dict) or c.get("type") not in TYPES:
        out.append("chart type must be one of " + ", ".join(TYPES))
    if len(str(cover.get("title", ""))) > 80:
        out.append("title is over 80 characters")
    if len(str(cover.get("big", ""))) > 9:
        out.append("big is over 9 characters")
    have = {_norm(n) for n in _NUM.findall(source or "")}
    have |= {d for w, d in WORDS.items() if re.search(rf"\b{w}\b", source or "", re.IGNORECASE)}
    have |= derived(source)
    seen = set()
    for t in _texts({k: v for k, v in cover.items()}):
        for n in _NUM.findall(t):
            m = _norm(n)
            if m not in have and m not in ("0", "1") and m not in seen:
                seen.add(m)
                out.append(f"{n} isn't in the story's facts")
    return out


GUIDE = """The cover is a thumbnail that has to stop a developer's thumb in a feed. Give it as "cover":
{"big": "the story's most striking true number or tiny phrase, at most 9 characters (128, 5x, 0, 1 line, µs ≠ ms)",
 "sub": "what the big number counts, under 45 characters",
 "title": "the hook, about 6 to 10 words, under 70 characters: what a person would tell a friend, not a changelog line",
 "mood": "red (something broke or was at risk) | yellow (stuck or waiting) | green (a win or a saving) | peach (a gotcha to look at closely)",
 "fix": "the payoff for a red/yellow/peach story, under 36 characters (\\"Fixed: merge to live in 7.9 min\\"), or \\"\\" for green",
 "chart": one chart that proves the title, drawn from the facts}
Pick the hook that makes people curious, from these framings: before -> after, the tiny cause of a big effect,
the reveal (what everyone assumes is wrong), the question, the gotcha, the hunt, the worst day, the domino.
Plain words; no tool versions, no file names, no jargon a developer from another stack wouldn't know.
Chart types (labels short; every number on the cover must be in the facts or the blog post, used as written):
 bars      {"type":"bars","title":"…","rows":[{"label":"Development","before":42,"before_text":"39–42 min","after":7.9,"after_text":"7.9 min"}],"note":"…"}  (1 to 3 rows)
 timeline  {"type":"timeline","title":"…","from":0,"to":24,"spans":[{"from":16.9,"to":18.75,"label":"down","tone":"wait"}],"marks":[{"at":16.9,"label":"16:54","tone":"wait"}],"note":"…"}
 cascade   {"type":"cascade","title":"…","end":81,"unit":"min","break_at":12,"break_label":"what broke","ok_label":"what ran fine","fail_label":"what failed after it","end_label":"…"}  (the domino)
 ticks     {"type":"ticks","title":"One idle minute","before_label":"before","before_count":60,"before_text":"woke every second","now_label":"now","now_count":0,"now_text":"nothing wakes it"}
 flow      {"type":"flow","title":"…","nodes":["git push","GitHub Actions","OIDC role","S3"],"highlight":2,"highlight_label":"…","footer":"…","footer_tone":"ok"}  (2 to 6 nodes)
 compare   {"type":"compare","title":"…","before":{"head":"Before","lines":["…","…"]},"now":{"head":"Now","lines":["…"]}}  (when nothing else fits)
tone is bad, wait, ok or plain. Mark an invented illustration value with "(an example)" in the chart title."""
