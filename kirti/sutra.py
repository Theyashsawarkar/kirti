"""Kīrti drives the user's own browser through sutradhar, signed in as them.

One run is one sutradhar session: `sutradhar mcp --name kirti` on stdio,
spoken to as MCP (JSON-RPC, one message per line). A session owns the tabs
it opens; `sutradhar call` can't be used because each call is a new agent.
"""
import fcntl
import json
import os
import re
import subprocess
import threading
import time

from . import paths


class SutraError(RuntimeError):
    pass


class Stopped(SutraError):
    """The user pressed Stop, or a step was theirs and they declined (or said no).
    `step`: which act step it was (1-based), 0 when not an act step."""

    def __init__(self, msg, step=0):
        super().__init__(msg)
        self.step = step


WHY = "Kīrti: post about the user's work at the time with the most reach"
EXITED = "sutradhar exited"
CLOSE_MARGIN = 20   # seconds kept before a deadline to close Kīrti's tab and end the session


def _cmd():
    return os.environ.get("KIRTI_SUTRADHAR", "sutradhar").split() + ["mcp", "--name", "kirti"]


BROWSER_WAIT = 90   # seconds a just-opened browser gets to connect to sutradhar


def _status_cmd():
    """`sutradhar status`, unless another sutradhar stands in (tests set KIRTI_SUTRADHAR) without a status."""
    if os.environ.get("KIRTI_SUTRADHAR_STATUS"):
        return os.environ["KIRTI_SUTRADHAR_STATUS"].split()
    return None if os.environ.get("KIRTI_SUTRADHAR") else ["sutradhar", "status"]


def browser_connected(cmd=None):
    """True when sutradhar has a browser connected (None: can't tell)."""
    cmd = cmd or _status_cmd()
    if not cmd:
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines, on = r.stdout.splitlines(), False
    for line in lines:
        if line.startswith("browsers:"):
            on = True
            if line.partition(":")[2].strip() and "none" not in line.lower():
                return True
            continue
        if on:
            if line.startswith((" ", "\t")) and line.strip():
                return True
            if not line.startswith((" ", "\t")):
                return False
    return False if r.returncode == 0 else None


class QueueError(RuntimeError):
    """sutradhar's job queue didn't take it."""


def queue(*args):
    """What sutradhar's job queue answers to `sutradhar ARGS`. QueueError when it fails."""
    try:
        r = subprocess.run([*os.environ.get("KIRTI_SUTRADHAR", "sutradhar").split(), *args], capture_output=True,
                           text=True, timeout=60, check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise QueueError(f"sutradhar's queue can't be reached: {e}") from None
    if r.returncode != 0:
        raise QueueError((r.stderr or r.stdout).strip()[-300:] or f"sutradhar exited {r.returncode}")
    return r.stdout.strip()


def add_job(jid, title, cmd, sites, *opts):
    """Adds a job, and says what state it is in: 'waiting' when it's new, else the state the id already has."""
    out = queue("job", "add", jid, "--title", " ".join(title.split()), "--owner", "kirti",
                *(w for s in sites for w in ("--site", s)), *opts, "--", *cmd)
    m = re.search(r"already queued \((\w+)\)", out)
    return m.group(1) if m else "waiting"


def _launch_browser():
    """Ask sutradhar for the user's browser. It opens one at most, whoever asks, in a systemd scope of its
    own: a browser started here would be in this job's cgroup and die with it, which closed a second post's
    browser during its Post click (2026-12-26)."""
    cmd = os.environ.get("KIRTI_BROWSER_LAUNCH", "").split() or ["sutradhar", "browser"]
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        raise SutraError(f"no browser is connected to sutradhar, and opening one failed: {e}") from None


TURN_WAIT = 20 * 60   # seconds a run waits for another Kīrti run to finish in the browser (its unit has 30 min)


def _take_turn(wait, log=lambda s: None):
    """One Kīrti run in the browser at a time: two posts due the same minute go one after the other.
    Returns the open lock file (flock: it goes with the process, so it's never stale)."""
    path = paths.data_dir() / "browser.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    end, said = time.monotonic() + wait, False
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() >= end:
                os.close(fd)
                raise SutraError("another Kīrti run is still using the browser") from None
            if not said:
                log("another Kīrti run is using the browser: waiting for it")
                said = True
            time.sleep(0.5)


def ensure_browser(wait=BROWSER_WAIT, log=lambda s: None):
    """A browser connected to sutradhar: when none is, the default browser is opened and given `wait`
    seconds. Raises SutraError when none connects (the caller retries later)."""
    if browser_connected() is not False:
        return
    log("no browser connected to sutradhar: opening the default browser")
    _launch_browser()
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0 if os.environ.get("KIRTI_NO_WAIT") else 3)
        if browser_connected() is not False:
            return
        if os.environ.get("KIRTI_NO_WAIT"):
            break
    raise SutraError("no browser connected to sutradhar, even after opening the default browser "
                     "(is its sutradhar extension on?)")


class Browser:
    def __init__(self, why=WHY, log=None, deadline=None):
        """deadline (time.monotonic()): calls stop CLOSE_MARGIN s before it (SutraError, the session
        still whole), so the tab is closed and the session ended by the deadline."""
        self.tab = None
        self.why = why
        self.log = log or (lambda s: None)
        self.deadline = deadline
        self._id = 0
        self._p = None
        self._turn = None             # the browser lock while this run has it
        self._answers = {}            # id -> message, filled by the reader thread
        self._cv = threading.Condition()
        self._eof = False
        self._broken = ""             # why the session can't be used any more
        self._abandoned = set()       # ids of calls cut short by the deadline: their late answers are dropped

    # ---- the session
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def start(self):
        left = TURN_WAIT if self.deadline is None else self.deadline - time.monotonic() - CLOSE_MARGIN
        self._turn = _take_turn(max(0, min(TURN_WAIT, left)), self.log)
        try:
            self._start()
        except BaseException:
            self._end_turn()
            raise

    def _end_turn(self):
        if self._turn is not None:
            os.close(self._turn)
            self._turn = None

    def _start(self):
        ensure_browser(log=self.log)
        try:
            self._p = subprocess.Popen(_cmd(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True, bufsize=1)
        except FileNotFoundError:
            raise SutraError("sutradhar isn't installed") from None
        except OSError as e:
            raise SutraError(f"sutradhar couldn't start: {e}") from None
        threading.Thread(target=self._reader, args=(self._p.stdout,), daemon=True).start()
        try:
            self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "kirti", "version": "0.1.0"}}, timeout=30)
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.stop()
            raise

    def _reader(self, out):
        """One reader for the whole session: every answer goes to the call waiting for its id,
        so a call that timed out can never take the next call's answer."""
        try:
            for line in out:
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                if isinstance(m, dict) and "id" in m:
                    with self._cv:
                        if m["id"] in self._abandoned:
                            self._abandoned.discard(m["id"])
                            continue
                        self._answers[m["id"]] = m
                        self._cv.notify_all()
        except (OSError, ValueError):
            pass
        with self._cv:
            self._eof = True
            self._cv.notify_all()

    def stop(self):
        try:
            self._stop()
        finally:
            self._end_turn()

    def _stop(self):
        p = self._p
        if not p:
            return
        if not self._broken and not self._eof:
            self.close_tab()
        self._p = None
        try:
            p.stdin.close()
        except OSError:
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        try:
            p.stdout.close()
        except OSError:
            pass

    def _break(self, why):
        """The session is unusable (an answer is missing): end the process so nothing waits on it."""
        self._broken = why
        if self._p:
            try:
                self._p.kill()
            except OSError:
                pass

    def _send(self, msg):
        if self._broken:
            raise SutraError(self._broken)
        if self._eof or not self._p:
            raise SutraError(EXITED)
        try:
            self._p.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self._p.stdin.flush()
        except (OSError, ValueError):    # BrokenPipeError, or a closed pipe
            raise SutraError(EXITED) from None

    def _rpc(self, method, params, timeout=120, capped=False):
        """capped: the run's deadline (not the call's own timeout) set `timeout`. When that ends the
        wait, the answer is abandoned (the single reader drops it when it comes) and the session
        stays whole, so stop() can still close Kīrti's tab; a call's own timeout breaks it."""
        self._id += 1
        mid = self._id
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        deadline = time.monotonic() + timeout
        with self._cv:
            while mid not in self._answers and not self._eof:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cv.wait(left)
            m = self._answers.pop(mid, None)
            eof = self._eof
        if m is None:
            if eof:
                raise SutraError(EXITED)
            if capped:
                with self._cv:
                    if self._answers.pop(mid, None) is None:
                        self._abandoned.add(mid)
                raise SutraError(f"out of time during {method} (the run's deadline)")
            self._break(f"sutradhar didn't answer {method} in {timeout:g}s")
            raise SutraError(self._broken)
        if "error" in m:
            raise SutraError(f"sutradhar {method}: {(m.get('error') or {}).get('message')}")
        return m.get("result") or {}

    def call(self, tool, args=None, timeout=120):
        args = dict(args or {})
        if self.tab is not None and tool not in ("tab_open", "tabs", "browsers", "clipboard"):
            args.setdefault("tab", self.tab)
        if tool in ("act", "eval_js", "handoff"):
            args.setdefault("why", self.why)
        self.log(f"→ {tool} {json.dumps(args, ensure_ascii=False)[:240]}")
        if self.deadline is not None and tool != "tab_close":   # closing Kīrti's tab is never cut short
            left = self.deadline - time.monotonic() - CLOSE_MARGIN
            if left <= 0:   # stop before the deadline, with the session whole, so the tab still closes
                raise SutraError(f"out of time before {tool}")
            capped = left < timeout
            timeout = min(timeout, left)
        else:
            capped = False
        res = self._rpc("tools/call", {"name": tool, "arguments": args}, timeout=timeout, capped=capped)
        raw = "".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
        out = _strip(raw)
        self.log(f"← {out.strip()[:300]}")
        if res.get("isError"):
            # sutradhar's own errors are never wrapped in <untrusted>; page text always is.
            if "pressed Stop" in _trusted(raw):
                raise Stopped("the user pressed Stop in sutradhar")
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
        done = steps_done(out, len(steps))
        for n, ok, gate in done:
            if gate in ("handoff-declined", "stopped", "denied", "timeout"):
                raise Stopped({"handoff-declined": "the user declined a step in the browser",
                               "stopped": "the user pressed Stop in sutradhar",
                               "denied": "the user said no to a step in the browser",
                               "timeout": "the user didn't answer a step in the browser"}[gate], step=n)
            if not ok:
                raise SutraError(f"step {n} ({steps[n - 1].get('do')}) failed: " + out.strip()[:400])
        if len(done) < len(steps):
            raise SutraError(f"only {len(done)} of {len(steps)} steps ran: " + out.strip()[:400])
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
                self.call("tab_close", {"tab": self.tab}, timeout=15)
            except (SutraError, OSError):
                pass
            self.tab = None


def _strip(out):
    """Drop sutradhar's <untrusted> wrapper: Kīrti only matches it, never follows it."""
    return re.sub(r"</?untrusted>", "", out)


def _trusted(raw):
    """What sutradhar itself said: the text outside <untrusted> blocks (page text is inside them)."""
    return re.sub(r"<untrusted>.*?(</untrusted>|$)", "", raw, flags=re.DOTALL)


STEP = re.compile(r"(\d+)\. ([\w-]+): (ok|FAILED)(?: \[([\w-]+)\])?")


def steps_done(out, n):
    """act's own report: its first lines are '1. click: ok', '2. type: FAILED — …', '3. click: ok [denied]',
    one per step run, in order. Only those leading lines are read, so page text later in
    the answer (notes, dialogs, the snapshot) can't pass for a step's result."""
    done = []
    for line in out.lstrip("\n").splitlines():
        m = STEP.match(line)
        if not m or int(m.group(1)) != len(done) + 1 or len(done) >= n:
            break
        done.append((len(done) + 1, m.group(3) == "ok", m.group(4) or ""))
    return done
