"""Each story's cover: 1600 x 900, in Vayu's Spatial look ("weight and light", chosen 2026-12-14).

The real work is the subject. A front panel turns toward you in space, light catching its top edge, over a
soft, blurred copy of itself; another real screen of the tool waits far behind; a flat glass card carries
the tool's mark, the headline, one line from the story and, when there is one, a green chip for what's
done. The front panel is, in order:

  1. a screenshot made for this story (the writer's pick, a brief's own picture);
  2. the story's real artefact: a code, config or log block from its blog post, set in the tool's theme;
  3. the story's facts, set as a short list (never empty: no facts, no cover).

Rendered in headless Chromium (no network: every picture and font is inlined).
"""
import base64
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import art, infographic

W, H = 1600, 900
GREEN = "#40a02b"
FONT_DIRS = (Path(__file__).resolve().parent.parent / "assets" / "fonts",)


class CoverError(RuntimeError):
    """The cover couldn't be made (no picture, artefact or facts; no Chromium; nothing rendered)."""


def _data(path: Path, mime=None):
    mime = mime or {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".svg": "image/svg+xml",
                    ".woff2": "font/woff2", ".webp": "image/webp"}.get(path.suffix.lower(), "application/octet-stream")
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _font(name):
    for d in FONT_DIRS:
        f = d / name
        if f.is_file():
            return _data(f)
    return ""


def code_block(body, max_lines=13):
    """The blog post's most telling code/config/log block: (lang, text), or None. Prefers a block of 3 to 14
    lines (a whole idea that still reads at feed size), else the longest, cut to max_lines."""
    blocks = [(lang.strip(), text.rstrip("\n")) for lang, text in re.findall(r"```([^\n`]*)\n(.*?)```", body or "", re.DOTALL)]
    blocks = [(lang, text) for lang, text in blocks if text.strip()]
    if not blocks:
        return None
    good = [b for b in blocks if 3 <= len(b[1].splitlines()) <= 14]
    lang, text = good[0] if good else max(blocks, key=lambda b: len(b[1].splitlines()))
    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines - 1] + ["…"]
    return lang, "\n".join(lines)


def _highlight(lang, text):
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import TextLexer, get_lexer_by_name
        try:
            lexer = get_lexer_by_name(lang or "text")
        except Exception:  # noqa: BLE001 (an unknown language reads as plain text)
            lexer = TextLexer()
        return highlight(text, lexer, HtmlFormatter(nowrap=True, classprefix="t-"))
    except ImportError:
        return html.escape(text)


# Pygments' token classes in the theme's colours (Catppuccin Mocha, as varna's default).
CODE_CSS = """
.t-k,.t-kd,.t-kn,.t-kr,.t-kc,.t-ow{color:#cba6f7}.t-s,.t-s1,.t-s2,.t-sb,.t-sd,.t-sh,.t-si{color:#a6e3a1}
.t-c,.t-c1,.t-cm,.t-ch,.t-cs{color:#7f849c;font-style:italic}.t-m,.t-mi,.t-mf,.t-mh{color:#fab387}
.t-nf,.t-fm,.t-nc{color:#89b4fa}.t-nb,.t-bp{color:#f38ba8}.t-nt,.t-nl{color:#89dceb}.t-na{color:#f9e2af}
.t-o{color:#94e2d5}.t-nv,.t-vi{color:#f5e0dc}.t-gd{color:#f38ba8}.t-gi{color:#a6e3a1}.t-err{color:inherit;border:0}
"""


# A work story has no tool: a drawn briefcase in one stroke, on graphite (never a blank square).
WORK_ICON = ('<svg class="logo" viewBox="0 0 52 52"><rect width="52" height="52" rx="16" fill="#2c2e35"/>'
             '<g fill="none" stroke="#e6e7ea" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">'
             '<rect x="12" y="18" width="28" height="20" rx="4"/><path d="M20 18v-3a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v3M12 27h28"/></g></svg>')


def _logo(tool, hint=""):
    _c, logo = art.look(tool, hint) if tool else (art.NEUTRAL, None)
    if logo and logo.suffix == ".svg" and logo.is_file():   # an <img>, never inline: an SVG can carry script
        return f'<img class="logo" alt="" src="{_data(logo)}">'
    return WORK_ICON


def other_screen(tool, front=None, hint=""):
    """Another real screen of the tool, for the depth behind (never the front one)."""
    repo = art.repo_for(tool, hint) if tool else None
    if not repo:
        return None
    shots = sorted((repo / "assets" / "screenshots").glob("*.png"))
    for s in shots:
        if not front or s.resolve() != Path(front).resolve():
            return s
    return None


def page(*, tool, name, title, line, chip="", screenshot=None, code=None, facts=(), back=None, hint=""):
    """The cover's HTML (everything inlined)."""
    if screenshot:
        front = f'<img class="shot" src="{_data(Path(screenshot))}">'
        wall = _data(Path(screenshot))
    elif code:
        lang, text = code
        n = len(text.splitlines())
        csize, width = (36, 38) if n <= 5 else (31, 45) if n <= 9 else (26, 52)   # few lines: bigger, to fill the panel
        text = "\n".join(ln if len(ln) <= width else ln[:width - 1] + "…" for ln in text.splitlines())
        front = (f'<div class="code"><div class="cbar"><i></i><i></i><i></i><span>{html.escape(lang or "")}</span></div>'
                 f'<pre style="font-size:{csize}px">{_highlight(lang, text)}</pre></div>')
        wall = _data(back) if back else ""
    elif facts:
        front = '<div class="facts">' + "".join(f"<p>{html.escape(f)}</p>" for f in list(facts)[:4]) + "</div>"
        wall = _data(back) if back else ""
    else:
        raise CoverError("no screenshot, artefact or facts to show")
    colour = art.look(tool, hint)[0] if tool else art.NEUTRAL
    back_html = f'<div class="panel back"><img src="{_data(Path(back))}"></div>' if back else ""
    wall_css = f"background-image:url({wall})" if wall else f"background:radial-gradient(1200px 900px at 30% 30%,{colour}33,#0b0c0f 70%)"
    chip_html = f'<span class="chip"><i></i>{html.escape(chip)}</span>' if chip else ""
    fonts = "".join(f'@font-face{{font-family:"{fam}";src:url({_font(f)}) format("woff2");font-weight:100 900}}'
                    for fam, f in (("Inter", "inter-latin.woff2"), ("JetBrains Mono", "jetbrains-mono-latin.woff2")) if _font(f))
    hsize = 60 if len(title) <= 40 else 54 if len(title) <= 56 else 48
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
{fonts}
*{{box-sizing:border-box;margin:0}}
body{{width:{W}px;height:{H}px;overflow:hidden;background:#0b0c0f;font-family:"Inter",system-ui,sans-serif;color:#f1f2f4}}
.c{{position:absolute;inset:0;perspective:2600px;overflow:hidden}}
.wall{{position:absolute;inset:-80px;{wall_css};background-size:cover;background-position:center;filter:blur(60px) saturate(1.15) brightness(.5);transform:scale(1.15)}}
.wall::after{{content:"";position:absolute;inset:0;background:radial-gradient(1200px 800px at 30% 20%,rgba(255,255,255,.05),rgba(8,9,12,.55) 70%)}}
.panel{{position:absolute;border-radius:40px;overflow:hidden;background:#15161a;
  box-shadow:inset 0 0 0 1.5px rgba(255,255,255,.10),0 40px 90px rgba(0,0,0,.55),0 8px 20px rgba(0,0,0,.35)}}
.panel img{{display:block;width:100%;height:100%;object-fit:cover;object-position:0 0}}
.panel::after{{content:"";position:absolute;inset:0;border-radius:inherit;pointer-events:none;
  background:linear-gradient(180deg,rgba(255,255,255,.07),rgba(255,255,255,0) 30%);box-shadow:inset 0 1.5px 0 rgba(255,255,255,.18)}}
.back{{left:560px;top:70px;width:960px;height:600px;transform:translateZ(-420px);filter:brightness(.5) blur(2px)}}
.front{{left:100px;top:150px;width:1080px;height:680px;transform:rotateY(14deg) rotateX(4deg);transform-origin:left center}}
.code{{position:absolute;inset:0;background:#181825;padding:0 0 0 0}}
.cbar{{height:70px;display:flex;align-items:center;gap:14px;padding:0 34px;background:rgba(255,255,255,.04);font:500 22px "JetBrains Mono",monospace;color:#7f849c}}
.cbar i{{width:16px;height:16px;border-radius:50%;background:rgba(255,255,255,.16)}} .cbar span{{margin-left:12px}}
pre{{padding:34px 44px;font:500 26px/1.5 "JetBrains Mono",monospace;color:#cdd6f4;white-space:pre;overflow:hidden}}
{CODE_CSS}
.facts{{position:absolute;inset:0;background:#181825;padding:70px 300px 70px 70px;display:flex;flex-direction:column;gap:28px;justify-content:center}}
.facts p{{font:600 40px/1.25 "Inter",sans-serif;color:#e6e7ea;padding-left:46px;position:relative}}
.facts p::before{{content:"";position:absolute;left:0;top:16px;width:18px;height:18px;border-radius:50%;background:{colour}}}
.card{{position:absolute;right:60px;top:50%;transform:translateY(-50%);width:560px;max-height:800px;border-radius:52px;background:rgba(28,29,34,.74);padding:46px 50px;
  box-shadow:inset 0 1.5px 0 rgba(255,255,255,.18),inset 0 0 0 1.5px rgba(255,255,255,.09),0 40px 80px rgba(0,0,0,.55)}}
.t{{display:flex;align-items:center;gap:16px;font:600 26px "Inter",sans-serif;color:#c9cbd0;margin-bottom:24px}}
.logo{{width:52px;height:52px;border-radius:16px;display:block}} .logo.blank{{background:{colour}}}
h1{{font:750 {hsize}px/1.03 "Inter",sans-serif;letter-spacing:-1.8px;margin:0 0 20px;text-wrap:balance}}
.card p{{font:450 27px/1.4 "Inter",sans-serif;color:#b9bcc3;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}}
.chip{{display:inline-flex;align-items:center;gap:12px;margin-top:26px;padding:12px 22px;border-radius:999px;background:#f1f0ec;color:#121316;font:650 24px "Inter",sans-serif}}
.chip i{{width:12px;height:12px;border-radius:50%;background:{GREEN}}}
</style></head><body><div class="c"><div class="wall"></div>{back_html}
<div class="panel front">{front}</div>
<div class="card"><div class="t">{_logo(tool, hint)}{html.escape(name)}</div><h1>{html.escape(title)}</h1>
<p>{html.escape(line)}</p>{chip_html}</div></div></body></html>"""


def hook_page(*, tool, name, cover, hint=""):
    """Look "8c" (chosen 2026-12-14): the wall tinted toward the hook's mood, its number huge in the mood's
    colour, the line under it and the hook title; the chart that proves it on a panel turned toward you; the
    payoff, if any, as a small near-white chip with a green dot."""
    mood = cover.get("mood", "green")
    big = str(cover.get("big", ""))
    bsize = 200 if len(big) <= 4 else 160 if len(big) <= 6 else 130
    title = str(cover.get("title", ""))
    tsize = 54 if len(title) <= 40 else 48 if len(title) <= 60 else 42
    fix = str(cover.get("fix") or "")
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{{font-family:"Inter";src:url({_font("inter-latin.woff2")}) format("woff2");font-weight:100 900}}
@font-face{{font-family:"JetBrains Mono";src:url({_font("jetbrains-mono-latin.woff2")}) format("woff2");font-weight:100 900}}
html,body{{margin:0;width:{W}px;height:{H}px;overflow:hidden;background:#050506}}
.c{{position:absolute;inset:0;overflow:hidden;font-family:"Inter",sans-serif;
  background:radial-gradient(1100px 760px at 22% 30%,{infographic.WALLS.get(mood, "#1b1c22")} 0,#0b0c0f 62%,#050506 100%)}}
.who{{display:flex;align-items:center;gap:16px;font:600 28px "Inter";color:#d6d7db}}
.logo{{width:52px;height:52px;border-radius:16px;display:block}}
.left{{position:absolute;left:80px;top:70px;width:600px}}
.big{{display:inline-block;font:850 {bsize}px/.9 "Inter";letter-spacing:-{bsize // 25}px;color:{infographic.mood_c(mood)};margin:44px 0 16px;white-space:nowrap}}
.sub{{font:650 32px/1.2 "Inter";color:#e6e7ea}}
h1{{font:760 {tsize}px/1.06 "Inter";letter-spacing:-1.6px;margin:34px 0 0;text-wrap:balance;color:#fff}}
.fix{{position:absolute;left:80px;bottom:70px;display:inline-flex;align-items:center;gap:12px;background:#f4f4f2;color:#141416;
  border-radius:999px;padding:12px 26px;font:680 26px "Inter"}}
.fix i{{width:14px;height:14px;border-radius:50%;background:{GREEN}}}
.stage{{position:absolute;inset:0;perspective:2000px}}
.panel{{position:absolute;right:70px;top:110px;width:820px;height:680px;border-radius:44px;background:#131419;box-sizing:border-box;
  transform:rotateY(-12deg) rotateX(3deg);transform-origin:100% 50%;border:1px solid rgba(255,255,255,.07);
  box-shadow:0 60px 120px -20px rgba(0,0,0,.85),inset 0 1.5px 0 rgba(255,255,255,.14);padding:36px 40px}}
svg text{{font-family:"Inter",sans-serif}}
</style></head><body><div class="c">
<div class="stage"><div class="panel">{infographic.svg(cover)}</div></div>
<div class="left"><div class="who">{_logo(tool, hint)}{html.escape(name)}</div>
<div class="big">{html.escape(big)}</div><div class="sub">{html.escape(str(cover.get("sub", "")))}</div>
<h1>{html.escape(title)}</h1></div>
{f'<span class="fix"><i></i>{html.escape(fix)}</span>' if fix else ""}
</div><script>
document.fonts.ready.then(() => {{ for (const el of document.querySelectorAll(".big,.sub,h1")) {{   // never past its column
  let px = parseFloat(getComputedStyle(el).fontSize);
  while ((el.scrollWidth > 600 || el.getBoundingClientRect().bottom > 790) && px > 20) {{ px -= 2; el.style.fontSize = px + "px"; }}
}} }});
</script></body></html>"""


def fit_headline(title, limit=64):
    return title if len(title) <= limit else title[:limit - 1].rsplit(" ", 1)[0] + "…"


def clip(text, limit):
    """Cut at a word, with an ellipsis, never mid-word."""
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def first_sentence(text, limit=120):
    s = re.split(r"(?<=[.!?])\s", (text or "").strip(), maxsplit=1)[0]
    return s if len(s) <= limit else s[:limit - 1].rsplit(" ", 1)[0] + "…"


def render(out: Path, **kw):
    """Write the cover PNG to `out` (and its HTML beside it). Raises CoverError."""
    doc = hook_page(**{k: kw[k] for k in ("tool", "name", "cover", "hint") if k in kw}) if kw.get("cover") else page(**kw)
    exe = os.environ.get("KIRTI_CHROMIUM") or shutil.which("chromium") or shutil.which("google-chrome-stable")
    if not exe:
        raise CoverError("no chromium to render the cover")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "cover.html"
        src.write_text(doc)
        r = subprocess.run([*exe.split(), "--headless", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp}/p",
                            f"--window-size={W},{H}", "--virtual-time-budget=3000", f"--screenshot={out}", src.as_uri()],
                           capture_output=True, text=True, timeout=90, check=False)
    out.with_suffix(".html").write_text(doc)
    if not out.exists() or out.stat().st_size == 0:
        raise CoverError(f"the cover didn't render: {r.stderr.strip()[-200:]}")
    return out
