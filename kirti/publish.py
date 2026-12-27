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
from datetime import datetime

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
    """The click that publishes. `before_click` runs first (the caller stores that the post may go
    out from here on). Only a refusal of the click itself (the user said no to it, or pressed Stop)
    proves it never happened: marked `not_clicked`. "click: FAILED" proves nothing: sutradhar looks at
    the page after the click, and says FAILED when that look fails (2026-12-26). `once`: sutradhar
    never repeats this click by itself."""
    steps = [{**steps[0], "once": True}, *steps[1:]]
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


def linkedin(b: Browser, text, image="", dry_run=False, before_click=None, compose_only=False):
    if getattr(b, "tab", None):   # one tab per run
        b.navigate("https://www.linkedin.com/feed/")
    else:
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
    if compose_only:   # the text and image are in: the caller schedules it
        return {"composed": True}
    if dry_run:
        _discard_linkedin(b)
        return {"url": "", "dry_run": True}
    post = _one([f for f in b.find("Post", role="button") if f[2] == "Post"])
    if not post:
        raise PublishError("LinkedIn: no Post button")
    _final_click(b, [{"do": "click", "ref": post}, {"do": "wait", "ms": 4000}], before_click)
    _li_done(b)
    url = b.js("(()=>{const a=[...document.querySelectorAll('a')].find(a=>/View post/i.test(a.innerText));"
               "return a?a.href:''})()") or ""
    url = url or _latest_linkedin(b, text.splitlines()[0] if text else "")
    if not isinstance(url, str) or not url:   # no proof it's out: never "posted" on trust
        raise PublishError("LinkedIn: Post was pressed, but the post isn't on your activity page")
    return {"url": url}


LI_SAID = ("(()=>{let t='';const w=r=>{for(const e of r.querySelectorAll('[role=alert]'))t+=' '+(e.innerText||'');"
           "for(const e of r.querySelectorAll('*'))if(e.shadowRoot)w(e.shadowRoot)};w(document);"
           "return /Post (successful|scheduled)|View (scheduled )?post/i.test(t)?'done':''})()")


def _li_done(b, tries=45):
    """After Post or Schedule, LinkedIn still sends the picture (about 7 s measured, more on a slow line) and
    then says "Post successful" or "Post scheduled". Leaving the page before that loses the post: three posts
    (2026-12-10 to 12-26) and three scheduled ones were lost so. True when it said so within ~90 s."""
    for _ in range(tries):
        if b.js(LI_SAID) == "done":
            return True
        b.wait(2000)
    return False


# LinkedIn's scheduled list (a dialog in a shadow root): its text, and its own "Load more" (the feed behind
# has one too), pressed when `press`. Answers {text, more}.
LI_LIST = ("((press)=>{let t='',m=false;const w=r=>{for(const e of r.querySelectorAll('[role=dialog],dialog')){"
           "if(!/^\\s*Posting [A-Z]/m.test(e.innerText||''))continue;t=e.innerText;"
           "const x=[...e.querySelectorAll('button')].find(x=>x.innerText.trim()==='Load more');if(x){m=true;if(press)x.click()}}"
           "for(const e of r.querySelectorAll('*'))if(e.shadowRoot)w(e.shadowRoot)};w(document);return JSON.stringify({text:t,more:m})})(%s)")
LI_AT = re.compile(r"(?m)^\s*Posting ([A-Z][a-z]{2}, [A-Z][a-z]{2} \d{1,2}, \d{4} at \d{1,2}:\d{2} [AP]M)")


def linkedin_scheduled(b):
    """The posts in LinkedIn's own scheduler, as one text, or None unless the list was read to its end (its
    "Load more" is gone, and two reads agree). Its heading's count is no help: it says "(0)" over seven."""
    b.navigate("https://www.linkedin.com/feed/?shareActive=true&view=management")
    b.wait(7000)
    before = None
    for _ in range(20):
        v = _js_value(b, LI_LIST % "true", dict)
        page, n = str(v.get("text") or ""), len(LI_AT.findall(str(v.get("text") or "")))
        if n and not v.get("more") and n == before:
            return page
        before = n if n and not v.get("more") else None
        b.wait(2500)
    return None


def missing_in_list(page, text, when):
    """True when LinkedIn's list surely lacks this post: it isn't in it, though the list goes on to a later
    one. A post after the last listed one is no proof (the list may have ended early): False."""
    if page is None or _norm(split_link(text)[0])[:40] in _norm(page):
        return False
    return any(datetime.strptime(x, "%a, %b %d, %Y at %I:%M %p") > when for x in LI_AT.findall(page))


def _discard_linkedin(b):
    """Close the composer without posting: Dismiss (the schedule dialog, then the composer), then Discard."""
    try:
        for _ in range(3):
            d = _one([f for f in b.find("Discard", role="button") if f[2] == "Discard"])
            if d:
                b.act([{"do": "click", "ref": d}, {"do": "wait", "ms": 800}])
                return
            x = _one(b.find("Dismiss", role="button"))
            if not x:
                return
            b.act([{"do": "click", "ref": x}, {"do": "wait", "ms": 1000}])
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

# X's composer in its 2026-12 design ("xds": a dialog with data-composer, a plain textarea, the file input
# and a "Post" button in its form) and the one before it (data-testids), whichever the page has.
COMPOSER = "[role=dialog][data-composer] form"
TEXTAREA = f'{COMPOSER} textarea, [data-testid="tweetTextarea_0"]'
X_FILE = f"{COMPOSER} input[type=file], input[data-testid=fileInput]"
X_POST = "[data-kirti-send]"   # marked by _x_mark_send: the composer's Post (Schedule; on a reply: Reply) button
INTENT = "https://x.com/intent/post"
_X_MARK = ("(()=>{document.querySelectorAll('[data-kirti-send]').forEach(e=>e.removeAttribute('data-kirti-send'));"
           "const f=document.querySelector('" + COMPOSER + "');let b=f&&[...f.querySelectorAll('button')]"
           ".find(x=>{const w=x.innerText.trim().split(/\\s+/);return w.length&&w.every(t=>/^(Post|Schedule|Reply)$/.test(t))});"
           "if(!b)b=document.querySelector('[data-testid=\"tweetButton\"]');if(!b)return 'none';"
           "b.setAttribute('data-kirti-send','1');"
           "return (b.disabled||b.getAttribute('aria-disabled')==='true')?'disabled':b.innerText.trim()||'ok'})()")


def _x_mark_send(b):
    """Mark the composer's send button for a selector; its state: 'Post', 'Schedule', 'disabled' or 'none'."""
    v = b.js(_X_MARK)
    return v if isinstance(v, str) else "none"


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
    return _js_value(b, "JSON.stringify((e=>e?(e.value!==undefined&&e.tagName==='TEXTAREA'?e.value:e.innerText):'')"
                        f"(document.querySelector('{TEXTAREA}')))", str)


def _x_compose(b, text, reply_to=""):
    """X's own share link opens the composer with the text already in it: nothing is typed (typing into
    X's editor garbled posts and once sent a stray key, 2026-12-02). Read back before anything else."""
    q = {"text": text}
    if reply_to:
        q["in_reply_to"] = reply_to
    url = INTENT + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)
    for _ in range(3):
        if getattr(b, "tab", None):   # one tab for the whole run: retries don't pile up composers
            b.navigate(url)
        else:
            b.open(url)
        try:
            b.act([{"do": "wait", "selector": TEXTAREA, "timeout": 20000}, {"do": "wait", "ms": 1500}])
        except SutraError:
            continue
        if _norm(_x_text(b)) == _norm(text):
            return
    raise PublishError(f"X: the composer shows {_x_text(b)[:80]!r} instead of the post's text (signed out?)")


def _x_ready(b, image):
    """True when the send button can be pressed (an image: attached and uploaded)."""
    if _x_mark_send(b) in ("none", "disabled"):
        return False
    if not image:
        return True
    v = b.js("JSON.stringify((()=>{const f=document.querySelector('" + COMPOSER + "')||document;"
             "return {att:f.querySelectorAll('img[alt^=\"Preview of\"], [data-testid=attachments] img').length,"
             "busy:[...f.querySelectorAll('img[alt^=\"Preview of\"]')].some(i=>{let p=i;for(let k=0;k<4&&p;k++)p=p.parentElement;"
             "return p&&p.querySelector('[role=progressbar]')})}})())")   # the character-count ring is a progressbar too
    st = v if isinstance(v, dict) else {}
    if isinstance(v, str):
        try:
            st = json.loads(v)
        except ValueError:
            st = {}
    return isinstance(st, dict) and st.get("att", 0) > 0 and not st.get("busy")


def _x_attach(b, image):
    """The image, uploaded once (again only if no preview came): up to a minute for the upload."""
    for _ in range(3):
        b.act([{"do": "upload", "selector": X_FILE, "force": True, "paths": [str(image)]}, {"do": "wait", "ms": 3000}])
        for _ in range(20):
            if _x_ready(b, image):
                return
            b.wait(3000)
        if _x_previews(b):   # it's there but never finished: uploading again would add a second one
            break
    raise PublishError("X: the image didn't attach")


def _x_previews(b):
    v = b.js("document.querySelectorAll('" + COMPOSER + " img[alt^=\"Preview of\"], [data-testid=attachments] img').length")
    return v if isinstance(v, int) else 0


def _x_sent(b):
    """The post went through: the composer closed (or emptied), or X left the share page."""
    return b.js("(()=>{const t=document.querySelector('" + TEXTAREA.replace("'", "\\'") + "');"
                "const v=t?(t.tagName==='TEXTAREA'?t.value:t.innerText):'';"
                "return !/\\/(intent|compose)\\//.test(location.pathname)||!t||!v.trim()})()") is True


def _x_send(b, before_click=None):
    """Press Post, then see it go through (up to 30 s). PublishError if it never does: after the
    click that is 'unsure' (checked by hand, never posted twice)."""
    if _x_mark_send(b) in ("none", "disabled"):
        raise PublishError("X: the composer's Post button isn't there or is disabled")
    steps = [{"do": "click", "selector": X_POST, "force": True}, {"do": "wait", "ms": 2000}]   # a layer covers its label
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


def x(b: Browser, text, image="", dry_run=False, handle="", before_click=None, before_reply=None):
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
            res["reply"] = reply_x(b, url, link, before_reply)
        except (PublishError, SutraError) as e:   # the post is out: the daily run tries the reply again
            res["reply_error"] = str(e)
    return res


def x_has_link(b, url, link):
    """True when the post's own page shows the link: its reply is out already."""
    b.navigate(url)
    b.wait(5000)
    page = str(b.js("document.body.innerText+' '+[...document.querySelectorAll('article a')].map(a=>a.innerText+' '+(a.title||'')).join(' ')") or "")
    slug = link.rstrip("/").rsplit("/", 1)[-1]
    return link.split("://", 1)[-1].rstrip("/") in page or (len(slug) > 12 and slug[:20] in page)


def reply_x(b: Browser, url, link, before_click=None):
    """The link, as a reply under the post (links in the post itself cut its reach). Returns the link.
    before_click runs just before the click (the caller stores it): a reply is never sent twice."""
    m = re.search(r"/status/(\d+)", url or "")
    if not m:
        raise PublishError("X: the post's own link wasn't found, so the link reply waits")
    _x_compose(b, link, reply_to=m.group(1))
    if not _x_ready(b, ""):
        b.wait(2000)
    _x_send(b, before_click)
    return link


# X's posts on a page, in its 2026-12 design ("xds": <article role=none>, the link on a[id$=-time], the text in
# span[id$=-text], the counts in the buttons' labels) and the one before (data-testid="tweet"): each as
# {first, url, label (the counts, lower case), at (ms), pinned}.
X_POSTS = r"""(() => JSON.stringify([...document.querySelectorAll('article')].map(a => {
  const old = a.matches('[data-testid="tweet"]');
  const tm = old ? a.querySelector('time') : null;
  const ln = old ? (tm && tm.parentElement) : a.querySelector('a[id$="-time"]');
  const href = ln ? (ln.getAttribute('href') || '') : '';
  const tx = old ? a.querySelector('[data-testid="tweetText"]') : a.querySelector('span[id$="-text"]');
  let at = 0;
  if (old && tm) at = Date.parse(tm.getAttribute('datetime'));
  else if (ln) { const sc = ln.parentElement && ln.parentElement.querySelector('script'); const m = sc && /"timestamp":(\d+)/.exec(sc.textContent); at = m ? +m[1] : 0; }
  const g = old ? a.querySelector('[role=group][aria-label]') : null;
  const label = (g ? g.getAttribute('aria-label') : [...a.querySelectorAll('[aria-label]')].map(e => e.getAttribute('aria-label'))
                .filter(l => /\d/.test(l) && /repl|repost|like|view|bookmark/i.test(l)).join(' ')).toLowerCase();
  const pinned = /Pinned/.test((a.querySelector('[id$="-social"]') || {}).textContent || '') || (old && /Pinned/.test(a.innerText.slice(0, 80)));
  return {first: tx ? tx.innerText.slice(0, 120) : '', url: /\/status\/\d+/.test(href) ? 'https://x.com' + href.split('?')[0] : '',
          label, at, pinned};
}).filter(p => p.url)))()"""


def _latest_x(b, handle, text=""):
    """The newest post on the profile whose text starts like ours (X can be slow to list it)."""
    want = _norm(text)[:50]
    for _ in range(4):
        b.navigate(f"https://x.com/{handle}")
        try:
            b.act([{"do": "wait", "selector": "article a[href*='/status/']", "timeout": 15000}])
        except SutraError:
            continue
        v = b.js(X_POSTS)
        posts = v if isinstance(v, list) else []
        if isinstance(v, str):
            try:
                posts = json.loads(v)
            except ValueError:
                posts = []
        posts = sorted((p for p in posts if isinstance(p, dict) and not p.get("pinned")), key=lambda p: -(p.get("at") or 0))
        for p in posts:
            seen = _norm(p.get("first", ""))
            if not want or (seen and (want in seen or seen[:40] in want)):
                return p["url"]
        b.wait(4000)
    return ""


AGES = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 30 * 86400, "yr": 365 * 86400}


def proved_missing(b, site, text, since, handle=""):
    """True only when the profile shows a post isn't there: the list was read, it reaches back past `since`
    (it has something older), and nothing in it starts like ours. Anything less (an empty page, a list that
    ends too soon) is no proof: False."""
    want = _norm(split_link(text)[0])[:40]
    if not want:
        return False
    if site == "linkedin":
        b.navigate("https://www.linkedin.com/in/me/recent-activity/all/")
        b.wait(4000)
        b.act([{"do": "scroll", "direction": "down", "amount": "end"}, {"do": "wait", "ms": 2500}])
        page = str(b.js("document.body.innerText") or "")
        if want in _norm(page):
            return False
        gone_for = (datetime.now() - since).total_seconds()
        ages = [int(n) * AGES[u] for n, u in re.findall(r"(?m)^\s*(\d+)\s*(mo|yr|m|h|d|w)\s*•", page)]
        return len(ages) >= 3 and any(a > gone_for for a in ages)
    if not handle:
        return False
    b.navigate(f"https://x.com/{handle}")
    b.act([{"do": "wait", "selector": "article a[href*='/status/']", "timeout": 15000}, {"do": "wait", "ms": 1500}])
    posts = [p for p in _js_value(b, X_POSTS, list) if isinstance(p, dict)]
    if any(_norm(p.get("first", ""))[:40] and (want in _norm(p["first"]) or _norm(p["first"])[:40] in want) for p in posts):
        return False
    return len(posts) >= 3 and any(0 < (p.get("at") or 0) < since.timestamp() * 1000 and not p.get("pinned") for p in posts)


SITES = {"linkedin": linkedin, "x": x}


def _discard_x(b):
    """Throw the composer away without sending: leaving the page drops it (2026-12-14)."""
    try:
        b.navigate("https://x.com/home")   # the same tab: a new one would leave this composer open
    except SutraError:
        pass


# ───────────────────────── On the sites' own schedulers ─────────────────────────
# A story can be scheduled on X and LinkedIn themselves, so it goes out with the laptop off (2026-12-14,
# by hand first: site notes for x.com and linkedin.com). The text is read back as for a post; the time the
# dialog shows is read back before the last click.

def _x_day_name(when):
    return f"{when:%A}, {when:%B} {when.day}, {when.year}"


def _x_banner(b):
    """The composer's 'Will send on … at 10:00 AM' line once a time is set ('' when there is none)."""
    return _js_value(b, "JSON.stringify((()=>{const f=document.querySelector('" + COMPOSER + "')||document;"
                        "const m=/Will send on [A-Z][a-z]{2}, [A-Z][a-z]{2} [0-9]{1,2}, [0-9]{4} at [0-9]{1,2}:[0-9]{2} [AP]M/"
                        ".exec(f.textContent||'');return m?m[0]:''})())", str)


def _click_named(b, name, role="button", exact=True, tries=3, wait=600):
    """Find a control by its name and click it, finding it again if the page re-rendered in between."""
    for i in range(tries):
        found = [f for f in b.find(name, role=role, limit=8) if not exact or f[2] == name]
        if not found:
            if i + 1 < tries:
                b.wait(500)
                continue
            return False
        try:
            b.act([{"do": "click", "ref": found[-1][0], "force": True}, {"do": "wait", "ms": wait}])
            return True
        except SutraError as e:
            if "gone" not in str(e) or i + 1 == tries:
                raise
    return False


def schedule_x(b: Browser, text, when, image="", dry_run=False, before_click=None):
    """X's own scheduler: the post (its link stays in it: X can't schedule a reply) goes out at `when`
    (a quarter hour: the picker lists those). Checked: the banner says exactly that time before the click."""
    if not x_enabled():
        raise PublishError(X_OFF)
    if when.minute % 15:
        raise PublishError(f"X's time list has quarter hours only, not {when:%H:%M}")
    _x_compose(b, text)
    if image:
        _x_attach(b, image)
    elif not _x_ready(b, ""):
        raise PublishError("X: the Post button stays disabled")
    try:
        # The composer is hidden from the page tools, so the picker is driven by its labels (2026-12-14).
        # A pointer click on the opener does nothing with an image attached; focused, Enter or Space opens
        # it, sometimes seconds later.
        opener = f"{COMPOSER} button[aria-label='Schedule post']"
        is_open = "!!document.querySelector('button[aria-label=\"Next month\"]')"
        b.act([{"do": "focus", "selector": opener}])
        for key in ("Enter", " ", "Enter"):
            b.act([{"do": "press", "keys": key}])
            for _ in range(10):
                if b.js(is_open) is True:
                    break
                b.wait(500)
            if b.js(is_open) is True:
                break
        else:
            raise PublishError("X: the scheduler didn't open")

        def press(find_js, what):
            if b.js("(()=>{const e=(" + find_js + ")();if(!e||e.disabled)return false;e.click();return true})()") is not True:
                raise PublishError(f"X: {what} isn't in the scheduler")
            b.wait(500)

        month = f"{when:%B %Y}"
        for _ in range(26):   # the calendar opens on the month it showed last: walk to ours
            shown = _js_value(b, "JSON.stringify(([...document.querySelectorAll('button[aria-label]')].map(x=>x.getAttribute('aria-label'))"
                                 ".find(t=>/^[A-Z][a-z]+ [0-9]{4}$/.test(t)))||'')", str)
            if shown == month:
                break
            ahead = not shown or datetime.strptime(shown, "%B %Y") < datetime.strptime(month, "%B %Y")
            nav = "Next month" if ahead else "Previous month"
            press(f"()=>document.querySelector('button[aria-label=\"{nav}\"]')", nav)
        else:
            raise PublishError(f"X: the calendar never showed {month}")
        day = _x_day_name(when)
        # The month before stays on the page after turning it, with our month's first days greyed out in it.
        press(f"()=>[...document.querySelectorAll('button[aria-label=\"{day}\"]')].find(x=>!x.disabled)", day)
        label = when.strftime("%I:%M %p").lstrip("0")
        press(f"()=>[...document.querySelectorAll('[role=option]')].find(o=>o.textContent.trim()==='{label}')", label)
        press("()=>[...document.querySelectorAll('button')].find(x=>/^Schedule( Update)?$/.test(x.innerText.trim()))",
              "the Schedule button")
        b.wait(1000)
        want = f"Will send on {when:%a, %b} {when.day}, {when.year} at {label}"
        banner = _x_banner(b)
        if banner != want:
            raise PublishError(f"X: the composer says {banner or 'no time'!r}, not {want!r}")
        if _norm(_x_text(b)) != _norm(text):
            raise PublishError("X: the composer's text changed while scheduling")
    except (PublishError, SutraError):
        _discard_x(b)
        raise
    if dry_run:
        _discard_x(b)
        return {"dry_run": True, "when": when.isoformat(timespec="minutes")}
    _x_send(b, before_click)   # "Post" with a time set schedules it
    return {"when": when.isoformat(timespec="minutes")}


def _li_when(b):
    """What the schedule dialog says: "Posting at Mon, Dec 28, 10:00 AM" (or its complaint)."""
    return _js_value(b, "JSON.stringify((()=>{let t='';const walk=r=>{for(const el of r.querySelectorAll('*')){if(el.shadowRoot)"
                        "walk(el.shadowRoot);const x=(el.textContent||'').trim();if(!t&&el.children.length===0&&"
                        "/^(Posting at |Please enter)/.test(x))t=x}};walk(document);return t})())", str)


def schedule_linkedin(b: Browser, text, when, image="", dry_run=False, before_click=None):
    """LinkedIn's own scheduler puts the post out at `when`. Its Date box ignores typing (2026-12-14):
    the day is picked in its calendar; the time is typed. Checked: 'Posting at …' says exactly that."""
    linkedin(b, text, image, compose_only=True)
    try:
        # the clock left of Post: named "Scheduled" while the queue is empty, just a count ("1") after that;
        # found by its clock icon either way
        clicked = b.js("(()=>{let a=null;const walk=r=>{for(const el of r.querySelectorAll('a,button')){if(!a&&el.querySelector("
                       "'svg[id^=\"clock\"]'))a=el}for(const el of r.querySelectorAll('*'))if(el.shadowRoot&&!a)walk(el.shadowRoot)};"
                       "walk(document);if(!a)return false;a.click();return true})()")
        # since 2026-12-26 it's in the ⋯ beside Post: "Post options" > "Schedule this post"
        if clicked is not True and not (_click_named(b, "Post options", wait=1500)
                                        and _click_named(b, "Schedule this post", role="menuitem")):
            raise PublishError("LinkedIn: the composer's way to schedule (a clock, or Post options) wasn't found")
        b.wait(2000)
        if not _one(b.find("Embedded calendar", role="button")):   # with posts queued it may open the list first
            _click_named(b, "Schedule post", role="link")
            b.wait(1500)
        cal = _one(b.find("Embedded calendar", role="button"))
        if not cal:
            raise PublishError("LinkedIn: the schedule dialog's calendar button wasn't found")
        b.act([{"do": "click", "ref": cal}, {"do": "wait", "ms": 1000}])
        name = f"Select {when:%B} {when.day}, {when.year}"
        # the month before shows the next month's first days greyed out (disabled): turn the page past those
        greyed = ("(()=>{let s='none';const walk=r=>{for(const el of r.querySelectorAll('button')){const n=el.getAttribute"
                  "('aria-label')||el.innerText.trim();if(n===" + json.dumps(name) + "){if(el.disabled||el.getAttribute("
                  "'aria-disabled')==='true'){if(s==='none')s='disabled'}else s='ok'}}for(const el of r.querySelectorAll('*'))"
                  "if(el.shadowRoot)walk(el.shadowRoot)};walk(document);return s})()")
        day = None
        for _ in range(14):
            day = _one(b.find(name, role="button", limit=4))
            if day and b.js(greyed) == "disabled":
                day = None
            if day:
                break
            nxt = _one(b.find("Next month", role="button"))
            if not nxt:
                break
            b.act([{"do": "click", "ref": nxt}, {"do": "wait", "ms": 600}])
        if not day:
            raise PublishError(f"LinkedIn: {when:%-d %b %Y} isn't in the scheduler's calendar")
        b.act([{"do": "click", "ref": day}, {"do": "wait", "ms": 800}])
        time_box = _one(b.find("Time*", role="textbox"))
        if not time_box:
            raise PublishError("LinkedIn: the schedule dialog's Time box wasn't found")
        hour = when.strftime("%I:%M %p").lstrip("0")
        want = f"Posting at {when:%a, %b} {when.day}, {hour}"
        for _ in range(3):   # LinkedIn sometimes keeps its own time over the typed one
            b.act([{"do": "type", "ref": time_box, "value": hour, "clear": True}, {"do": "wait", "ms": 1200}])
            line = _li_when(b)
            if line == want:
                break
            b.wait(1500)
            time_box = _one(b.find("Time*", role="textbox")) or time_box
        if line != want:
            raise PublishError(f"LinkedIn: the schedule dialog says {line or 'nothing'!r}, not {want!r}")
        confirm = _one(b.find("Confirm", role="button"))
        if not confirm:
            raise PublishError("LinkedIn: the schedule dialog's Confirm button wasn't found")
        # typing opens the "Time options" menu over the dialog: Confirm is pressed through it
        b.act([{"do": "click", "ref": confirm, "force": True}, {"do": "wait", "ms": 2000}])
        go = _one([f for f in b.find("Schedule", role="button") if f[2] == "Schedule"])
        if not go:
            raise PublishError("LinkedIn: the composer's Schedule button didn't appear")
    except (PublishError, SutraError):
        _discard_linkedin(b)
        raise
    if dry_run:
        _discard_linkedin(b)
        return {"dry_run": True, "when": when.isoformat(timespec="minutes")}
    _final_click(b, [{"do": "click", "ref": go}, {"do": "wait", "ms": 1000}], before_click)
    if not _li_done(b):
        page = linkedin_scheduled(b)
        if missing_in_list(page, text, when):
            e = PublishError("LinkedIn: Schedule was pressed, but the post isn't in LinkedIn's scheduled list")
            e.not_clicked = True
            raise e
        if page is None or _norm(split_link(text)[0])[:40] not in _norm(page):
            raise PublishError("LinkedIn: Schedule was pressed, but LinkedIn never said the post is scheduled")
    return {"when": when.isoformat(timespec="minutes")}
