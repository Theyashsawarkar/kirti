#!/usr/bin/env python3
"""A stand-in for `sutradhar mcp`: answers like the real one, touches no
browser. Every call is appended to $FAKE_LOG; X's editor is simulated so the
typed text can be read back. $FAKE_FAIL=<tool> makes that tool fail."""
import json
import os
import sys

buf = []          # X editor contents, one char per item
FINDS = {
    "Start a post": 'e1  button "Start a post"',
    "Media": 'e2  button "Media"',
    "Next": 'e3  button "Next"',
    "textbox": 'e4  textbox\ne5  textbox "Search"',
    "Post": 'e6  button "Post"\ne8  button "Post settings"',
    "Discard": 'e7  button "Discard"',
}


def answer(tool, a):
    if os.environ.get("FAKE_FAIL") == tool:
        return "something broke", True
    if tool == "tab_open":
        return f"91  [yours · sutra] New Tab — {a.get('url')}", False
    if tool == "find":
        q = a["query"]
        return FINDS.get(q, f'e9  span "{q}"'), False
    if tool == "act":
        out = []
        for i, s in enumerate(a["steps"], 1):
            if s["do"] == "press" and s["keys"] == "Control+a":
                buf.clear()
            elif s["do"] == "press" and s["keys"] == "Backspace" and buf:
                buf.pop()
            elif s["do"] == "press" and s["keys"] == "Enter":
                buf.append("\n")
            elif (s["do"] == "type" and "tweetTextarea" in s.get("selector", "")
                  and not os.environ.get("FAKE_GARBLE")):
                buf.extend(s["value"])
            out.append(f"{i}. {s['do']}: ok")
        return "\n".join(out), False
    if tool == "eval_js":
        c = a["code"]
        if "tweetTextarea" in c:
            return json.dumps(json.dumps("".join(buf))), False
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
        res = {"content": [{"type": "text", "text": f"<untrusted>\n{text}\n</untrusted>"}], "isError": err}
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": res}) + "\n")
    sys.stdout.flush()
