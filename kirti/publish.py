"""Putting a post on LinkedIn or X through sutradhar, the way the user would.

The recipes are what worked by hand on 2026-12-02 (PLAN.md, "Learned this
week"): controls are found by name, never by remembered refs or pixels, and
the text is checked in the page before the final click. dry_run does every
step but the last click, then discards the draft.
"""
import os
import re

from .sutra import Browser, Stopped, SutraError

LINK = re.compile(r"https?://\S+")


class PublishError(RuntimeError):
    pass


def split_link(text):
    """X: links cut reach and the editor garbles typed URLs, so a line that is
    only a link comes out of the post and goes into a reply under it."""
    keep, links = [], []
    for line in text.splitlines():
        if LINK.fullmatch(line.strip()):
            links.append(line.strip())
        else:
            keep.append(line)
    body = "\n".join(keep).strip("\n")
    return body, (links[0] if links else "")


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").replace("\u200b", "")).strip()


def _final_click(b, steps, before_click):
    """The click that publishes. `before_click` runs first (the caller stores that the
    post may go out from here on). A Stopped on the click step itself (the user said
    no to it, or pressed Stop) means it never happened: marked `not_clicked`."""
    if before_click:
        before_click()
    try:
        b.act(steps)
    except Stopped as e:
        if e.step == 1:
            e.not_clicked = True
        raise


def _one(found, want_role=None, exclude=()):
    for ref, role, name in found:
        if want_role and role != want_role:
            continue
        if name in exclude:
            continue
        return ref
    return None


# ───────────────────────── LinkedIn ─────────────────────────

LI_FILE = "input[type=file][accept*=image]"


def _li_editor_ready(b):
    """True when LinkedIn's image Editor is open with its Next button enabled (it can be in a shadow root)."""
    v = b.js("(()=>{let ok=false;const walk=r=>{for(const el of r.querySelectorAll('*')){if(el.shadowRoot)"
             "walk(el.shadowRoot);if(el.localName==='button'&&el.innerText.trim()==='Next'&&!el.disabled)ok=true}};"
             "walk(document);return ok})()")
    return v is True


def linkedin(b: Browser, text, image="", dry_run=False, before_click=None):
    b.open("https://www.linkedin.com/feed/")
    b.wait(3500)
    start = _one(b.find("Start a post", role="button"))
    if not start:
        raise PublishError("LinkedIn: no 'Start a post' button (signed out?)")
    b.act([{"do": "click", "ref": start}, {"do": "wait", "ms": 2500}])
    if image:
        media = _one(b.find("Media", role="button"))
        if not media:
            raise PublishError("LinkedIn: the composer's Media button wasn't found")
        # LinkedIn's Media click makes a hidden file input, sometimes seconds later, and often
        # doesn't take the files itself (seen 2026-12-02): once the input is there, set them on it.
        for _ in range(4):
            if _li_editor_ready(b):
                break
            if b.js(f"!!document.querySelector('{LI_FILE}')") is True:
                b.act([{"do": "upload", "selector": LI_FILE, "force": True, "paths": [str(image)]},
                       {"do": "wait", "ms": 4000}])
            else:
                b.act([{"do": "upload", "ref": media, "paths": [str(image)]}, {"do": "wait", "ms": 3500}])
        else:
            if not _li_editor_ready(b):
                raise PublishError("LinkedIn: the image didn't attach (the image editor never opened)")
        nxt = _one(b.find("Next", role="button"))
        if nxt:
            b.act([{"do": "click", "ref": nxt}, {"do": "wait", "ms": 2000}])
    editor = _one(b.find("textbox", role="textbox"), exclude=("Search",))
    if not editor:
        raise PublishError("LinkedIn: the post editor wasn't found")
    b.act([{"do": "type", "ref": editor, "value": text, "clear": True}, {"do": "wait", "ms": 1500}])
    # The text is in the editor: read it back (hashtags become links, so compare plain text).
    shown = b.js("(()=>{let t='';const walk=r=>{for(const el of r.querySelectorAll('*')){if(el.shadowRoot)"
                 "walk(el.shadowRoot);if(!t&&el.matches('[contenteditable=true][role=textbox]'))t=el.innerText}};"
                 "walk(document);return t})()")
    flat = " ".join(str(shown or "").split())
    missing = [line for line in text.splitlines() if line.strip() and " ".join(line.split()) not in flat]
    if missing:
        _discard_linkedin(b)
        raise PublishError(f"LinkedIn: the editor doesn't show {missing[0][:60]!r}"
                           f" ({len(missing)} line(s) differ)")
    if dry_run:
        _discard_linkedin(b)
        return {"url": "", "dry_run": True}
    post = _one([f for f in b.find("Post", role="button") if f[2] == "Post"])
    if not post:
        raise PublishError("LinkedIn: no Post button")
    _final_click(b, [{"do": "click", "ref": post}, {"do": "wait", "ms": 4000}], before_click)
    url = b.js("(()=>{const a=[...document.querySelectorAll('a')].find(a=>/View post/i.test(a.innerText));"
               "return a?a.href:''})()") or ""
    if not url:
        url = _latest_linkedin(b)
    return {"url": url if isinstance(url, str) else ""}


def _discard_linkedin(b):
    try:
        b.act([{"do": "press", "keys": "Escape"}, {"do": "wait", "ms": 1200}])
        d = _one(b.find("Discard", role="button"))
        if d:
            b.act([{"do": "click", "ref": d}, {"do": "wait", "ms": 800}])
    except SutraError:
        pass


def _latest_linkedin(b):
    b.navigate("https://www.linkedin.com/in/me/recent-activity/all/")
    b.wait(3500)
    v = b.js("(()=>{const a=[...document.querySelectorAll('a[href*=\"/feed/update/urn\"]')][0];"
             "return a?a.href.split('?')[0]:''})()")
    return v if isinstance(v, str) else ""


# ───────────────────────── X ─────────────────────────

TEXTAREA = '[data-testid="tweetTextarea_0"]'


def _type_x(b: Browser, text):
    """X's editor drops the first keys and garbles fast typing: wake it with
    one key, then type line by line with real keys and short pauses."""
    b.act([{"do": "wait", "selector": TEXTAREA, "timeout": 15000},
           {"do": "click", "selector": TEXTAREA, "trusted": True},
           {"do": "press", "keys": "Control+a", "trusted": True},
           {"do": "press", "keys": "Backspace", "trusted": True},
           {"do": "wait", "ms": 600},
           {"do": "type", "selector": TEXTAREA, "trusted": True, "value": "x"},
           {"do": "wait", "ms": 1500},
           {"do": "press", "keys": "Backspace", "trusted": True},
           {"do": "wait", "ms": 600}])
    steps = []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line:
            steps += [{"do": "type", "selector": TEXTAREA, "trusted": True, "value": line}, {"do": "wait", "ms": 400}]
        if i < len(lines) - 1:
            steps += [{"do": "press", "keys": "Enter", "trusted": True}, {"do": "wait", "ms": 250}]
    b.act(steps)


def _x_text(b):
    v = b.js(f"JSON.stringify(document.querySelector('{TEXTAREA}')?.innerText||'')")
    return v if isinstance(v, str) else ""


def _type_x_checked(b, text, tries=2):
    for _ in range(tries):
        _type_x(b, text)
        if _norm(_x_text(b)) == _norm(text):
            return
    raise PublishError(f"X: the editor shows {_x_text(b)[:80]!r} instead of the post's text")


X_BROKEN = ("X publishing is off: on 2026-12-02 /compose/post opened the home page's inline composer, typing after "
            "Enter garbled the text and a stray warm-up key went out. Post on X by hand until the recipe is fixed.")


def x_enabled():
    """X publishing is off until its recipe is fixed (tests set KIRTI_X_ENABLED): X versions are posted
    by hand, and their timer only reminds the user."""
    return bool(os.environ.get("KIRTI_X_ENABLED"))


def x(b: Browser, text, image="", dry_run=False, handle="", before_click=None):
    if not x_enabled():
        raise PublishError(X_BROKEN)
    body, link = split_link(text)
    b.open("https://x.com/compose/post")
    b.wait(2500)
    if image:
        b.act([{"do": "wait", "selector": TEXTAREA, "timeout": 15000},
               {"do": "upload", "selector": "[role=dialog] input[type=file]", "paths": [str(image)]},
               {"do": "wait", "ms": 3000}])
    _type_x_checked(b, body)
    if dry_run:
        _discard_x(b)
        return {"url": "", "dry_run": True, "reply": link}
    _final_click(b, [{"do": "click", "selector": '[data-testid="tweetButton"]'}, {"do": "wait", "ms": 4000}],
                 before_click)
    url = _latest_x(b, handle) if handle else ""
    if link and url:
        b.navigate(url)
        b.wait(3000)
        _type_x_checked(b, link, tries=3)
        b.act([{"do": "click", "selector": '[data-testid="tweetButtonInline"]'}, {"do": "wait", "ms": 3000}])
    return {"url": url, "reply": link}


def _latest_x(b, handle):
    b.navigate(f"https://x.com/{handle}")
    b.act([{"do": "wait", "selector": 'article[data-testid="tweet"]', "timeout": 15000}])
    v = b.js("(()=>{const arts=[...document.querySelectorAll('article[data-testid=\"tweet\"]')]"
             ".filter(a=>!/Pinned/.test(a.innerText));let best='',t=0;for(const a of arts){const tm=a.querySelector('time');"
             "const l=tm&&tm.parentElement.getAttribute('href');const d=tm?Date.parse(tm.getAttribute('datetime')):0;"
             "if(l&&d>t){t=d;best='https://x.com'+l.split('?')[0]}}return best})()")
    return v if isinstance(v, str) else ""


SITES = {"linkedin": linkedin, "x": x}


def _discard_x(b):
    try:
        b.act([{"do": "press", "keys": "Escape"}, {"do": "wait", "ms": 1200}])
        d = _one([f for f in b.find("Discard", role="button") if f[2] == "Discard"])
        if d:
            b.act([{"do": "click", "ref": d}, {"do": "wait", "ms": 800}])
    except SutraError:
        pass
