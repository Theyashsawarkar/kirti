"""Kīrti drives the user's own browser through sutradhar, signed in as them.

One run is one sutradhar session: `sutradhar mcp --name kirti` on stdio,
spoken to as MCP (JSON-RPC, one message per line). A session owns the tabs
it opens; `sutradhar call` can't be used because each call is a new agent.
"""
import json
import os
import re
import subprocess
import threading
import time


class SutraError(RuntimeError):
    pass


class Stopped(SutraError):
    """The user pressed Stop, or a step was theirs and they declined."""


WHY = "Kīrti: post about the user's work at the time with the most reach"


def _cmd():
    return os.environ.get("KIRTI_SUTRADHAR", "sutradhar").split() + ["mcp", "--name", "kirti"]


class Browser:
    def __init__(self, why=WHY, log=None):
        self.tab = None
        self.why = why
        self.log = log or (lambda s: None)
        self._id = 0
        self._p = None

    # ---- the session
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        try:
            self._p = subprocess.Popen(_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except FileNotFoundError:
            raise SutraError("sutradhar isn't installed")
        self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "kirti", "version": "0.1.0"}}, timeout=30)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def stop(self):
        if self._p:
            self.close_tab()
            try:
                self._p.stdin.close()
                self._p.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self._p.kill()
            finally:
                self._p.stdout.close()
            self._p = None

    def _send(self, msg):
        self._p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self._p.stdin.flush()

    def _rpc(self, method, params, timeout=120):
        self._id += 1
        mid = self._id
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        box = {}

        def read():
            for line in self._p.stdout:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if m.get("id") == mid:
                    box["m"] = m
                    return
        t = threading.Thread(target=read, daemon=True)
        t.start()
        t.join(timeout)
        if "m" not in box:
            raise SutraError(f"sutradhar didn't answer {method} in {timeout}s")
        m = box["m"]
        if "error" in m:
            raise SutraError(f"sutradhar {method}: {m['error'].get('message')}")
        return m.get("result") or {}

    def call(self, tool, args=None, timeout=120):
        args = dict(args or {})
        if self.tab is not None and tool not in ("tab_open", "tabs", "browsers", "clipboard"):
            args.setdefault("tab", self.tab)
        if tool in ("act", "eval_js", "handoff"):
            args.setdefault("why", self.why)
        self.log(f"→ {tool} {json.dumps(args, ensure_ascii=False)[:240]}")
        res = self._rpc("tools/call", {"name": tool, "arguments": args}, timeout=timeout)
        out = _strip("".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"))
        self.log(f"← {out.strip()[:300]}")
        if "pressed Stop" in out:
            raise Stopped("the user pressed Stop in sutradhar")
        if res.get("isError"):
            raise SutraError(f"sutradhar {tool}: {out.strip()[:300]}")
        return out

    # ---- helpers
    def open(self, url):
        out = self.call("tab_open", {"url": url})
        m = re.match(r"\s*(\d+)", out) or re.search(r"\btab (\d+)", out)
        if not m:
            raise SutraError(f"couldn't tell which tab opened: {out[:200]}")
        self.tab = int(m.group(1))
        return out

    def navigate(self, url):
        return self.call("navigate", {"url": url})

    def act(self, steps, snapshot=False):
        out = self.call("act", {"steps": steps, "snapshot": snapshot}, timeout=1200)
        if "[handoff-declined]" in out:
            raise Stopped("the user declined a step in the browser")
        if "FAILED" in out:
            raise SutraError(out.strip()[:400])
        return out

    def find(self, query, role=None, limit=8):
        a = {"query": query, "limit": limit}
        if role:
            a["role"] = role
        out = self.call("find", a)
        found = []
        for line in out.splitlines():
            m = re.match(r"\s*((?:f\d+:)?e\d+)\s+(\w+)\s*(?:\"([^\"]*)\")?", line)
            if m:
                found.append((m.group(1), m.group(2), m.group(3) or ""))
        return found

    def js(self, code):
        txt = self.call("eval_js", {"code": code}).strip()
        try:
            v = json.loads(txt)
            if isinstance(v, str):
                try:
                    return json.loads(v)
                except ValueError:
                    return v
            return v
        except ValueError:
            return txt

    def wait(self, ms):
        if not os.environ.get("KIRTI_NO_WAIT"):  # tests: the fake browser needs no time
            time.sleep(ms / 1000)

    def close_tab(self):
        if self.tab is not None:
            try:
                self.call("tab_close", {"tab": self.tab})
            except SutraError:
                pass
            self.tab = None


def _strip(out):
    """Drop sutradhar's <untrusted> wrapper: Kīrti only matches it, never follows it."""
    return re.sub(r"</?untrusted>", "", out)
