"""Putting a post on LinkedIn or X through sutradhar, the way the user would.

The recipes are what worked by hand on 2026-12-02 (PLAN.md, "Learned this
week"): controls are found by name, never by remembered refs or pixels, and
the text is checked in the page before the final click. dry_run does every
step but the last click, then discards the draft.
"""
import json
import os
import re
import urllib.parse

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
        url = _latest_linkedin(b, text.splitlines()[0] if text else "")
    return {"url": url if isinstance(url, str) else ""}


def _discard_linkedin(b):
    try:
        b.act([{"do": "press", "keys": "Escape"}, {"do": "wait", "ms": 1200}])
        d = _one(b.find("Discard", role="button"))
        if d:
            b.act([{"do": "click", "ref": d}, {"do": "wait", "ms": 800}])
    except SutraError:
        pass


def _latest_linkedin(b, text=""):
    """The post's own link, from the activity page: each post there has an analytics link with its
    activity id beside its text. The newest one whose text starts like ours (any, without a text)."""
    want = _norm(text)[:60]
    for _ in range(3):   # the page can be slow to list a post made a moment ago
        b.navigate("https://www.linkedin.com/in/me/recent-activity/all/")
        b.wait(4000)
        v = b.js("JSON.stringify((()=>{const out=[];for(const a of document.querySelectorAll('a[href*=\"urn:li:activity:\"]')){"
                 "const m=a.href.match(/urn:li:activity:\\d+/);if(!m||out.some(o=>o.urn===m[0]))continue;let p=a;"
                 "for(let i=0;i<15&&p&&!/Feed post/.test(p.innerText||'');i++)p=p.parentElement;"
                 "out.push({urn:m[0],text:p?p.innerText:''})}return out})())")
        posts = v if isinstance(v, list) else []
        if isinstance(v, str):
            try:
                posts = json.loads(v)
            except ValueError:
                posts = []
        for post in posts if isinstance(posts, list) else []:
            if not want or want in _norm(post.get("text", "")):
                return f"https://www.linkedin.com/feed/update/{post['urn']}/"
    return ""


# ───────────────────────── X ─────────────────────────

TEXTAREA = '[data-testid="tweetTextarea_0"]'


X_FILE = "input[data-testid=fileInput]"
X_POST = '[data-testid="tweetButton"]'
INTENT = "https://x.com/intent/post"


def _js_value(b, code, kind):
    """b.js already decodes a JSON.stringify'd answer; take it whichever way it came, as `kind`."""
    v = b.js(code)
    if isinstance(v, str) and kind is not str:
        try:
            v = json.loads(v)
        except ValueError:
            return kind()
    return v if isinstance(v, kind) else kind()


def _x_text(b):
    return _js_value(b, f"JSON.stringify(document.querySelector('{TEXTAREA}')?.innerText||'')", str)


def _x_compose(b, text, reply_to=""):
    """X's own share link opens the composer with the text already in it: nothing is typed (typing into
    X's editor garbled posts and once sent a stray key, 2026-12-02). Read back before anything else."""
    q = {"text": text}
    if reply_to:
        q["in_reply_to"] = reply_to
    url = INTENT + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
    for _ in range(3):
        b.open(url)
        try:
            b.act([{"do": "wait", "selector": TEXTAREA, "timeout": 20000}, {"do": "wait", "ms": 1500}])
        except SutraError:
            continue
        if _norm(_x_text(b)) == _norm(text):
            return
    raise PublishError(f"X: the composer shows {_x_text(b)[:80]!r} instead of the post's text (signed out?)")


def _x_ready(b, image):
    """True when the Post button can be pressed (an image: attached and uploaded)."""
    v = b.js("JSON.stringify((()=>{const p=document.querySelector('" + X_POST.replace("'", "\\'") + "');"
             "return {post:!!p&&!p.disabled&&p.getAttribute('aria-disabled')!=='true',"
             "att:document.querySelectorAll('[data-testid=attachments] img').length,"
             "busy:!!document.querySelector('[data-testid=attachments] [role=progressbar]')}})())")
    st = v if isinstance(v, dict) else {}
    if isinstance(v, str):
        try:
            st = json.loads(v)
        except ValueError:
            st = {}
    if not isinstance(st, dict):
        return False
    return bool(st.get("post")) and (not image or (st.get("att", 0) > 0 and not st.get("busy")))


def _x_attach(b, image):
    for _ in range(3):
        b.act([{"do": "upload", "selector": X_FILE, "force": True, "paths": [str(image)]}, {"do": "wait", "ms": 3000}])
        for _ in range(20):   # the upload: up to a minute
            if _x_ready(b, image):
                return
            b.wait(3000)
    raise PublishError("X: the image didn't attach")


def _x_sent(b):
    """The post went through: X leaves the share page (for the home page, which has a composer of its
    own, empty) or empties the composer."""
    return b.js("(()=>{const t=document.querySelector('" + TEXTAREA + "');"
                "return !/\\/intent\\//.test(location.pathname)||!t||!t.innerText.trim()})()") is True


def _x_send(b, before_click=None):
    """Press Post, then see it go through (up to 30 s). PublishError if it never does: after the
    click that is 'unsure' (checked by hand, never posted twice)."""
    steps = [{"do": "click", "selector": X_POST}, {"do": "wait", "ms": 2000}]
    if before_click:
        _final_click(b, steps, before_click)
    else:
        b.act(steps)
    for _ in range(14):
        if _x_sent(b):
            return
        b.wait(2000)
    raise PublishError("X: Post was pressed but the composer never closed")


def x_enabled():
    """X posts go out on their own (the share-link recipe, 2026-12-08). KIRTI_X_ENABLED=0 turns that
    off: X versions are then posted by hand, and their timer only reminds the user."""
    return os.environ.get("KIRTI_X_ENABLED", "1") != "0"


X_OFF = "X publishing is off (KIRTI_X_ENABLED=0): post it on X by hand"


def x(b: Browser, text, image="", dry_run=False, handle="", before_click=None):
    if not x_enabled():
        raise PublishError(X_OFF)
    body, link = split_link(text)
    _x_compose(b, body)
    if image:
        _x_attach(b, image)
    elif not _x_ready(b, ""):
        raise PublishError("X: the Post button stays disabled")
    if dry_run:
        _discard_x(b)
        return {"url": "", "dry_run": True, "reply": link}
    _x_send(b, before_click)
    url = _latest_x(b, handle, body) if handle else ""
    res = {"url": url, "reply": ""}
    if link:
        try:
            res["reply"] = reply_x(b, url, link)
        except (PublishError, SutraError) as e:   # the post is out: the daily run tries the reply again
            res["reply_error"] = str(e)
    return res


def reply_x(b: Browser, url, link):
    """The link, as a reply under the post (links in the post itself cut its reach). Returns the link."""
    m = re.search(r"/status/(\d+)", url or "")
    if not m:
        raise PublishError("X: the post's own link wasn't found, so the link reply waits")
    _x_compose(b, link, reply_to=m.group(1))
    if not _x_ready(b, ""):
        b.wait(2000)
    _x_send(b)
    return link


def _latest_x(b, handle, text=""):
    """The newest post on the profile whose text starts like ours (X can be slow to list it)."""
    want = _norm(text)[:50]
    for _ in range(4):
        b.navigate(f"https://x.com/{handle}")
        try:
            b.act([{"do": "wait", "selector": 'article[data-testid="tweet"]', "timeout": 15000}])
        except SutraError:
            continue
        v = b.js("JSON.stringify([...document.querySelectorAll('article[data-testid=\"tweet\"]')]"
                 ".filter(a=>!/Pinned/.test(a.innerText)).map(a=>{const tm=a.querySelector('time');"
                 "const l=tm&&tm.parentElement.getAttribute('href');const tx=a.querySelector('[data-testid=tweetText]');"
                 "return {url:l?'https://x.com'+l.split('?')[0]:'',t:tm?Date.parse(tm.getAttribute('datetime')):0,"
                 "text:tx?tx.innerText:''}}).filter(p=>p.url).sort((p,q)=>q.t-p.t))")
        posts = v if isinstance(v, list) else []
        if isinstance(v, str):
            try:
                posts = json.loads(v)
            except ValueError:
                posts = []
        for p in posts if isinstance(posts, list) else []:
            seen = _norm(p.get("text", ""))
            if not want or (seen and (want in seen or seen[:40] in want)):
                return p["url"]
        b.wait(4000)
    return ""


SITES = {"linkedin": linkedin, "x": x}


def _discard_x(b):
    try:
        b.act([{"do": "press", "keys": "Escape"}, {"do": "wait", "ms": 1200}])
        d = _one([f for f in b.find("Discard", role="button") if f[2] == "Discard"])
        if d:
            b.act([{"do": "click", "ref": d}, {"do": "wait", "ms": 800}])
    except SutraError:
        pass
