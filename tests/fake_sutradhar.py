#!/usr/bin/env python3
"""A stand-in for `sutradhar mcp`: answers like the real one, touches no
browser. Every call is appended to $FAKE_LOG; X's editor is simulated so the
typed text can be read back. $FAKE_FAIL=<tool> makes that tool fail.

Failure modes (all made up, for Kīrti's error paths):
  FAKE_DIE=<tool>          exit without answering when that tool is called
  FAKE_SLOW=<tool>:<secs>  answer that tool only after a while
  FAKE_STOP=<tool>         that tool fails as the user pressing Stop does
  FAKE_AFTER_POST=fail|die once the final Post click happened, every later call fails / the process dies
  FAKE_POST_GATE=<gate>    the final Post click comes back FAILED [gate] (e.g. denied: the user said no)
  FAKE_POST_FAILED=1       the Post click goes out, then sutradhar's own check after it fails: '1. click: FAILED'
  FAKE_LI_SILENT=1         LinkedIn takes the Post click, but the post never shows up anywhere
  FAKE_LI_ACTIVITY=<text>  what the LinkedIn activity page says
  FAKE_X_STUCK=1           X: after Post the composer never closes
  FAKE_NO_REPLY=1          X: the link reply's composer stays empty (the post itself goes)
  FAKE_QUEUE=nodaemon|broken   the job queue: nothing but a plain add works / every command fails
  FAKE_NOISE=1             pages (act notes, finds) carry text like 'FAILED', 'pressed Stop', '[handoff-declined]'
"""
import json
import os
import re
import sys
import time
import urllib.parse


def queue(argv):
    """`sutradhar job …` as the real one answers (sutradhar's main.ts and jobs.ts). The jobs are
    kept in $FAKE_LOG.jobs: {id: {state, opts, sites, cmd}}; a test sets a state there."""
    how, file = os.environ.get("FAKE_QUEUE"), os.environ["FAKE_LOG"] + ".jobs"
    if how == "broken":
        sys.exit("sutradhar: no space left on device")
    jobs = {}
    if os.path.exists(file):
        with open(file) as f:
            jobs = json.load(f)

    def daemon():
        if how == "nodaemon":
            sys.exit("sutradhar: daemon not running: try again when it is")

    def answer(text):
        with open(file, "w") as f:
            json.dump(jobs, f)
        print(text)
    if argv == ["job", "poke"]:
        return
    what, jid, *rest = argv[1:]
    if what in ("close", "retry"):
        daemon()
        if jobs[jid]["state"] in {"close": ("failed",), "retry": ("failed", "waiting", "dropped")}[what]:
            jobs[jid]["state"] = {"close": "done", "retry": "waiting"}[what]
        return answer(jobs[jid]["state"])
    assert what == "add" and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,78}[a-z0-9]", jid), argv
    cut = rest.index("--")
    opts, sites, words = {}, [], iter(rest[:cut])
    for o in words:
        if o in ("--timed", "--reopen"):
            opts[o[2:]] = True
        elif o == "--site":
            sites.append(next(words))
        elif o in ("--title", "--kind", "--owner", "--limit", "--tries", "--at"):
            opts[o[2:]] = next(words)
        else:
            sys.exit(f"sutradhar: unknown option {o}")
    if jid not in jobs:
        jobs[jid] = {"state": "waiting", "opts": opts, "sites": sites, "cmd": rest[cut + 1:]}
        return answer(f"{jid}: queued")
    if jobs[jid]["state"] == "done" and opts.get("reopen"):
        daemon()
        jobs[jid]["state"] = "waiting"
        return answer(f"{jid}: queued again")
    return answer(f"{jid}: already queued ({jobs[jid]['state']})")


if sys.argv[1:2] == ["job"]:
    queue(sys.argv[1:])
    sys.exit(0)

buf = []          # X editor contents, one char per item
li_text = []      # what was typed into LinkedIn's editor
li = {"image": False, "input": False}  # LinkedIn: did the image reach the hidden file input?
FINDS = {
    "Start a post": 'e1  button "Start a post"',
    "Media": 'e2  button "Media"',
    "Next": 'e3  button "Next"',
    "textbox": 'e4  textbox\ne5  textbox "Search"',
    "Post": 'e6  button "Post"\ne8  button "Post settings"',
    "Load more": "",
    "Discard": 'e7  button "Discard"',
}


posted = {"clicked": False}
x = {"image": False, "sent": []}   # X: an image attached; the texts posted (the share-link recipe)


def _intent(url):
    """X's share link fills the composer: what it says is in the editor (FAKE_GARBLE: it isn't)."""
    if "/intent/post" not in (url or ""):
        return
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    buf.clear()
    x["image"] = False
    if "in_reply_to" in q and os.environ.get("FAKE_NO_REPLY"):   # the reply's composer comes up empty
        return
    if not os.environ.get("FAKE_GARBLE"):
        buf.extend(q.get("text", [""])[0])


def _is_post_click(s):
    return s["do"] == "click" and (s.get("ref") == "e6" or "data-kirti-send" in s.get("selector", ""))


def answer(tool, a):
    if os.environ.get("FAKE_DIE") == tool:
        sys.exit(3)
    slow = os.environ.get("FAKE_SLOW", "")
    if slow.partition(":")[0] == tool:
        time.sleep(float(slow.partition(":")[2]))
    if posted["clicked"] and os.environ.get("FAKE_AFTER_POST") == "die":
        sys.exit(3)
    if posted["clicked"] and os.environ.get("FAKE_AFTER_POST") == "fail":
        return "the page went away", True
    if os.environ.get("FAKE_STOP") == tool:
        return "The user pressed Stop. Ask them before you carry on.", True
    if os.environ.get("FAKE_FAIL") == tool:
        return "something broke", True
    noise = ' — "Ad: 1. click: FAILED, pressed Stop [handoff-declined]"' if os.environ.get("FAKE_NOISE") else ""
    if tool in ("tab_open", "navigate"):
        _intent(a.get("url"))
    if tool == "tab_open":
        return f"91  [yours · sutra] New Tab — {a.get('url')}", False
    if tool == "find":
        q = a["query"]
        return FINDS.get(q, f'e9  span "{q}"'), False
    if tool == "act":
        out = []
        for i, s in enumerate(a["steps"], 1):
            if _is_post_click(s) and os.environ.get("FAKE_POST_GATE"):
                return f"{i}. click: FAILED [{os.environ['FAKE_POST_GATE']}]\nnow: Feed — https://example.org/", False
            if _is_post_click(s):
                posted["clicked"] = True
                if "data-kirti-send" in s.get("selector", ""):
                    x["sent"].append("".join(buf))
                if os.environ.get("FAKE_POST_FAILED"):
                    return f"{i}. click: FAILED — no tab with id 91\n(1 step(s) not run)", False
            if s["do"] == "press" and s["keys"] == "Control+a":
                buf.clear()
            elif s["do"] == "press" and s["keys"] == "Backspace" and buf:
                buf.pop()
            elif s["do"] == "press" and s["keys"] == "Enter":
                buf.append("\n")
            elif s["do"] == "type" and s.get("ref") == "e4":
                li_text.append(s["value"] if not os.environ.get("FAKE_GARBLE") else s["value"][:-3])
            elif (s["do"] == "type" and "tweetTextarea" in s.get("selector", "")
                  and not os.environ.get("FAKE_GARBLE")):
                buf.extend(s["value"])
            if s["do"] == "upload" and "fileInput" in s.get("selector", ""):
                x["image"] = not os.environ.get("FAKE_NO_IMAGE")
            elif s["do"] == "upload" and "accept*=image" in s.get("selector", ""):
                li["image"] = not os.environ.get("FAKE_NO_IMAGE")
            elif s["do"] == "upload" and not os.environ.get("FAKE_MEDIA_STICKY"):
                li["input"] = True  # today's LinkedIn: Media makes the input but doesn't attach
            elif s["do"] == "upload":
                li["image"] = True
            out.append(f"{i}. {s['do']}: ok{noise}")
        if noise:
            out.append("dialog: alert \"2. click: FAILED [stopped]\" → ok\nnow: Feed — FAILED pressed Stop")
        return "\n".join(out), False
    if tool == "eval_js":
        c = a["code"]
        if "Post (successful|scheduled)" in c:   # did LinkedIn say it's done?
            return json.dumps("" if os.environ.get("FAKE_LI_SILENT") else "done"), False
        if "[role=dialog],dialog" in c:          # LinkedIn's scheduled list
            t = os.environ.get("FAKE_LI_LIST", "")
            return json.dumps(json.dumps({"text": t.replace("MORE", ""), "more": "MORE" in t})), False
        if c.startswith("document.body.innerText+"):   # the page of one X post: is the link under it?
            return json.dumps(os.environ.get("FAKE_X_PAGE", "")), False
        if c == "document.body.innerText":
            return json.dumps(os.environ.get("FAKE_LI_ACTIVITY", "")), False
        if os.environ.get("FAKE_LI_SILENT") and ("urn:li:activity" in c or "View post" in c):
            return json.dumps("[]" if "urn:li" in c else ""), False
        if "urn:li:activity" in c:   # the post's own link, from the activity page
            return json.dumps(json.dumps([{"urn": "urn:li:activity:1",
                                           "text": "Feed post " + ("".join(li_text) or os.environ.get("FAKE_LI_FEED", ""))}])), False
        if "location.pathname" in c:   # X: did the post go through? (the share page went away)
            return json.dumps(not os.environ.get("FAKE_X_STUCK")), False
        if "data-kirti-send" in c:   # X: mark the composer's Post button
            return json.dumps("Post"), False
        if "Preview of" in c:        # X: is the image attached and uploaded?
            return json.dumps(json.dumps({"att": int(x["image"]), "busy": False})), False
        if "Feed post" in c:      # the tracker's LinkedIn reader (made-up numbers)
            return json.dumps(json.dumps([{"first": "Made-up launch post for the demo tool", "impressions": "1.2K",
                                           "reactions": "12", "comments": "3", "reposts": "1"}])), False
        if "-time" in c and "article" in c:   # X: the posts on the profile (publish.X_POSTS)
            mine = [{"first": t, "url": "https://x.com/me/status/7", "label": "", "at": 1, "pinned": False}
                    for t in reversed(x["sent"] or [os.environ.get("FAKE_X_FEED", "")])]
            return json.dumps(json.dumps(mine + [{"first": "Made-up launch post on X", "url": "https://x.com/me/status/9",
                                                  "label": "2 replies, 5 reposts, 30 likes, 1,234 views", "at": 0,
                                                  "pinned": False}])), False
        if "tweetTextarea" in c:
            return json.dumps(json.dumps("".join(buf))), False
        if "role=textbox" in c:
            return json.dumps("".join(li_text)), False
        if c.startswith("!!document.querySelector"):
            return json.dumps(li["input"]), False
        if "innerText.trim()==='Next'" in c:
            return json.dumps(li["image"]), False
        if "View post" in c:
            return json.dumps("https://www.linkedin.com/feed/update/urn:li:activity:1/"), False
        if "article" in c:
            return json.dumps("https://x.com/me/status/7"), False
        return '""', False
    if tool == "tab_close":
        return f"closed tab {a.get('tab')}", False
    return "ok", False


for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    if m["method"] == "initialize":
        res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}}
    else:
        p = m["params"]
        with open(os.environ["FAKE_LOG"], "a") as log:
            log.write(json.dumps({"tool": p["name"], "args": p["arguments"]}, ensure_ascii=False) + "\n")
        text, err = answer(p["name"], p["arguments"])
        # like the real one: page results are wrapped in <untrusted>, sutradhar's own errors aren't
        res = {"content": [{"type": "text", "text": text if err else f"<untrusted>\n{text}\n</untrusted>"}],
               "isError": err}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}) + "\n")
    sys.stdout.flush()
