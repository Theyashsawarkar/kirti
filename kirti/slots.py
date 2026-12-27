"""When posts go out, and the systemd timers that make them go.

A story takes one day and goes out together: its blog post live at 09:00 (a
blog timer a minute before the first post), X at 09:01, LinkedIn at 09:02, on an allowed day (every day by default), at most `per_week` stories
per ISO week. Days spread out first (a free day between stories), then fill the
week's other days, then the next week.
Each scheduled post gets two user timers: the notice (Veto: `notice_hours`
before) and the post itself. Timers are unit files, so they survive reboots;
Persistent=true fires a missed one at boot, and `kirti publish` then decides
whether it's too late (it moves it to the next slot instead).
"""
import os
import re
import shlex
import shutil
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import db, paths
from .settings import DAYS, SETTINGS

BUSY = ("scheduled", "posting", "posted", "unsure")   # unsure: it may have gone out, so its day is taken


class NoSlot(RuntimeError):
    """No free slot: the days or per_week settings leave none."""


def _vary(con):
    """Whether posting times vary (the vary_time setting; KIRTI_VARY_TIME overrides it, for tests)."""
    return (os.environ.get("KIRTI_VARY_TIME") or _get(con, "vary_time")) == "on"


def _get(con, key):
    """A setting as it should be: one stored before settings were checked falls back to the default."""
    try:
        return SETTINGS[key].check(db.setting(con, key))
    except ValueError:
        return db.DEFAULTS[key]


def _days(con):
    return {DAYS.index(d) for d in _get(con, "days").split(",") if d in DAYS}


def _at(con, site, day=None):
    """The site's posting time: its setting, or on a given day (with vary_time on) a time sahaja draws for that
    day inside a window around it (45 min before to 75 min after), so posts don't go out on the same minute
    every day. Seeded by the day and the window: both sites with the same setting get the same time."""
    h, m = _get(con, f"slot.{site}").split(":")
    base = time(int(h), int(m))
    if day is None or not _vary(con):
        return base
    try:
        from . import skills
        pace = skills.module("sahaja")
    except Exception:   # noqa: BLE001 (no sahaja: the set time)
        return base
    mins = base.hour * 60 + base.minute
    lo, hi = max(0, mins - 45), min(23 * 60 + 45, mins + 75)
    lo, hi = -(-lo // 15) * 15, hi // 15 * 15          # on quarter hours: X's scheduler offers only those
    window = f"{lo // 60:02d}:{lo % 60:02d}-{hi // 60:02d}:{hi % 60:02d}"
    recent = [pace.post_time(day - timedelta(days=k), window) for k in (2, 1)]
    return pace.post_time(day, window, quarter=True, recent=recent).time()


def taken(con, site=None):
    """(id, when) of each post holding a day (one site's, or every site's): a posted one on the day it
    really went out (a post sent early leaves its old slot free)."""
    return [(pid, when) for pid, _story, _site, when in _busy(con) if site is None or _site == site]


def _busy(con):
    rows = con.execute(f"SELECT id, story, site, slot, state, posted_at FROM posts WHERE slot!='' AND state IN "
                       f"({','.join('?'*len(BUSY))})", BUSY).fetchall()
    return [(r["id"], r["story"] or r["id"], r["site"],
             datetime.fromisoformat(r["posted_at"] if r["state"] == "posted" and r["posted_at"] else r["slot"]))
            for r in rows]


def _first_time(con):
    """The earliest a post can go out in a day: the set time, or 45 min before it when times vary (sahaja's
    window starts there), so a day still counts only when every time it could draw is ahead."""
    t = min(_at(con, s) for s in ("linkedin", "x"))
    if not _vary(con):
        return t
    m = max(0, t.hour * 60 + t.minute - 45)
    return time(m // 60, m % 60)


def _pick(after, days, per_week, busy):
    """The best free day from `after` on: in the first week with room, a day with a free day on
    each side (a gap of one day), else any free day of that week; a full week passes to the next."""
    taken_days = set(busy)
    d = after
    for _ in range(60):   # weeks
        monday = d - timedelta(days=d.weekday())
        week = [monday + timedelta(days=i) for i in range(7)]
        in_week = sum(1 for t in taken_days if monday <= t < monday + timedelta(days=7))
        if in_week < per_week:
            free = [x for x in week if x >= d and x.weekday() in days and x not in taken_days]
            gapped = [x for x in free if x - timedelta(days=1) not in taken_days and x + timedelta(days=1) not in taken_days]
            if gapped or free:
                return (gapped or free)[0]
        d = monday + timedelta(days=7)
    return None


def free_days(con, after=None, n=3, ignore=(), story=None):
    """The next n free story days after `after` (default now). A story (its LinkedIn and X versions)
    takes one day; the days spread out with a free day between them while the week allows, then
    fill the days left, then the next week. A day counts from its first site's time, so both
    versions of a story still fit in it. `ignore`: post ids that don't hold their day; `story`:
    a story whose own posts don't either."""
    after = after or datetime.now()
    per_week = int(_get(con, "per_week"))
    days = _days(con)
    skip = set(ignore if isinstance(ignore, (set, frozenset, list, tuple)) else (ignore,))
    busy = [w.date() for pid, st, _s, w in _busy(con) if pid not in skip and (story is None or st != story)]
    start = after.date() if datetime.combine(after.date(), _first_time(con)) > after else after.date() + timedelta(days=1)
    out = []
    while len(out) < n:
        day = _pick(start, days, per_week, busy)
        if day is None:
            break
        out.append(day)
        busy.append(day)
    return out


def free_slots(con, site, after=None, n=3, ignore=None):
    """The next n free slots for one site (its time on the next free story days)."""
    return [datetime.combine(d, _at(con, site, d)) for d in free_days(con, after, n, ignore=() if ignore is None else ignore)]


def next_slot(con, site, after=None, ignore=None):
    """The next free slot for a post (`ignore`: its id). A version whose story already has a day
    goes on that day, when its time there is still ahead and the site is free; else the next
    free story day. NoSlot says what to change."""
    after = after or datetime.now()
    story = None
    if isinstance(ignore, int):
        row = con.execute("SELECT story FROM posts WHERE id=?", (ignore,)).fetchone()
        story = (row["story"] or ignore) if row else None
    if story is not None:
        busy = _busy(con)
        for pid, st, s, w in sorted(busy, key=lambda b: b[3]):
            if st == story and pid != ignore and s != site:
                when = datetime.combine(w.date(), _at(con, site, w.date()))
                clash = any(s2 == site and w2.date() == w.date() and p2 != ignore for p2, _st, s2, w2 in busy)
                if when > after and not clash:
                    return when
    free = free_days(con, after, 1, ignore=() if ignore is None else ignore, story=story)
    if not free:
        name = "LinkedIn" if site == "linkedin" else "X"
        raise NoSlot(f"no free {name} slot in the next year: check `kirti set days` and `kirti set per_week`")
    return datetime.combine(free[0], _at(con, site, free[0]))


HELP_WHEN = "'next' (best free slot), 'now', 'draft' (no slot), 'tue 9:00', 'tomorrow 20:00' or 'YYYY-MM-DD HH:MM'"


def parse_when(s, now=None, past_ok=False):
    """'2026-12-08 09:00', 'tue 9:00', 'tomorrow 20:00', 'next' (best free slot), 'now' or 'draft' (no slot).
    A time that has passed is refused (ValueError) unless past_ok."""
    now = now or datetime.now()
    when = _parse_when(s, now)
    if isinstance(when, datetime) and when <= now and not past_ok:
        raise ValueError(f"{s.strip()!r} has already passed: give a time to come, or 'now'")
    return when


def _parse_when(s, now):
    s = s.strip().lower()
    if s in ("now", "next", "draft"):
        return s
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    parts = s.split()
    if len(parts) == 2:
        day, hm = parts
        m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?", hm)
        if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
            raise ValueError(f"can't read the time in {s!r}: use HH:MM, 00:00 to 23:59")
        t = time(int(m.group(1)), int(m.group(2) or 0))
        if day == "today":
            d = now.date()
        elif day == "tomorrow":
            d = now.date() + timedelta(days=1)
        elif day[:3] in DAYS:
            ahead = (DAYS.index(day[:3]) - now.weekday()) % 7
            d = now.date() + timedelta(days=ahead)
            if datetime.combine(d, t) <= now:
                d += timedelta(days=7)
        else:
            raise ValueError(f"can't read the day in {s!r}")
        return datetime.combine(d, t)
    raise ValueError(f"can't read {s!r}: use 'YYYY-MM-DD HH:MM', 'tue 9:00', 'next' or 'now'")


# ───────────── timers ─────────────

def _systemctl(*args):
    cmd = os.environ.get("KIRTI_SYSTEMCTL", "systemctl").split()
    try:
        return subprocess.run([*cmd, "--user", *args], capture_output=True, text=True, check=False, timeout=60)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 1, "", "systemctl didn't answer in 60s")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 1, "", f"systemctl couldn't run: {e}")


def kirti_cmd():
    """How a timer runs Kīrti: the installed command, else this checkout."""
    exe = shutil.which("kirti")
    if exe:
        return shlex.quote(exe)
    root = Path(__file__).resolve().parent.parent
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(root / 'bin' / 'kirti'))}"


def _write(path: Path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body)
    tmp.replace(path)


# A unit runs `kirti enqueue ID-SLOT`: with the `queue` setting on it adds a job to sutradhar's queue, off it does
# `kirti publish --timer ID-SLOT` itself. A failed add is repeated until it works (systemd's default gives up).
AGAIN = "Restart=on-failure\nRestartSec=30\n"


def _templates():
    u = paths.units_dir()
    cmd = kirti_cmd()
    _write(u / "kirti-publish@.service",
           "[Unit]\nDescription=Kīrti: publish post %i\nStartLimitIntervalSec=0\n\n[Service]\nType=oneshot\n"
           f"ExecStart={cmd} enqueue %i\nTimeoutStartSec=30min\n{AGAIN}")
    _write(u / "kirti-blog@.service",
           "[Unit]\nDescription=Kīrti: put post %i's blog post live\n\n[Service]\nType=oneshot\n"
           f"ExecStart={cmd} blog %i --live\nTimeoutStartSec=15min\n")
    _write(u / "kirti-notice@.service",
           "[Unit]\nDescription=Kīrti: tell the user post %i goes out soon\n\n[Service]\nType=simple\n"
           f"ExecStart={cmd} notice %i\n")


def templates_stale():
    """True when a unit on disk that uses the browser is from before `kirti enqueue`."""
    u = paths.units_dir()
    try:
        return any(f.exists() and " enqueue " not in f.read_text()
                   for f in (u / n for n in ("kirti-publish@.service", *SERVICES)))
    except OSError:
        return False


def refresh_templates():
    """Rewrite the unit templates and the installed daily runs (a timer from an older Kīrti then runs `enqueue`).
    Returns '' or what went wrong (an unwritable units folder): never raises."""
    try:
        _templates()
        for name, body in SERVICES.items():
            if (paths.units_dir() / name).exists():
                _write(paths.units_dir() / name, body())
    except OSError as e:
        return f"couldn't rewrite the timer units in {paths.units_dir()}: {e.strerror or e}"
    r = _systemctl("daemon-reload")
    return "" if r.returncode == 0 else f"systemctl daemon-reload failed: {(r.stderr or '').strip()}"


def stamp(when: datetime):
    return when.strftime("%Y%m%d%H%M")


def _timer(kind, pid, when: datetime, persistent=True):
    # The publish unit's instance carries the slot it was armed for (ID-YYYYMMDDHHMM): a timer
    # left behind for an older slot, or for a post that is no longer scheduled, does nothing.
    inst = f"{pid}-{stamp(when)}" if kind == "publish" else f"{pid}"
    _write(paths.units_dir() / f"kirti-{kind}-{pid}.timer",
           f"[Unit]\nDescription=Kīrti: {kind} post {pid}\n\n[Timer]\n"
           f"OnCalendar={when.strftime('%Y-%m-%d %H:%M:00')}\n"
           f"Persistent={'true' if persistent else 'false'}\nUnit=kirti-{kind}@{inst}.service\n\n"
           "[Install]\nWantedBy=timers.target\n")


class ArmError(RuntimeError):
    """systemctl couldn't start a post's timers (they were taken down again)."""


class DisarmError(RuntimeError):
    """systemctl couldn't stop a post's timers. Harmless (a publish timer only posts a post that is
    still scheduled for the slot it was armed for), but said."""


BLOG_LEAD_MIN = 1   # a story's blog post goes live this many minutes before its first post


def blog_due(con, pid):
    """True when this post's story has a blog post that isn't live yet."""
    row = con.execute("SELECT b.state FROM posts p JOIN blogs b ON b.story = p.story WHERE p.id=?", (pid,)).fetchone()
    return bool(row) and row["state"] != "live"


def arm(con, pid, when: datetime, notice=True):
    """Write and start this post's timers for `when`. Called before the post is
    stored as scheduled, so a post is never 'scheduled' without its timer: on
    failure the timers are taken down and ArmError raised. notice=False: no Veto
    notice (an X version posted by hand: its timer only reminds the user)."""
    names = [f"kirti-publish-{pid}.timer"]
    drop_notice = False
    try:
        _templates()
        _timer("publish", pid, when)
        before = when - timedelta(hours=float(_get(con, "notice_hours")))
        if notice and _get(con, "auto_level") == "veto" and before > datetime.now():
            _timer("notice", pid, before, persistent=False)
            names.append(f"kirti-notice-{pid}.timer")
        else:
            drop_notice = True
        if blog_due(con, pid):   # the story's blog post goes live a minute ahead, so the post links a live page
            _timer("blog", pid, when - timedelta(minutes=BLOG_LEAD_MIN))
            names.append(f"kirti-blog-{pid}.timer")
    except OSError as e:
        raise ArmError(f"couldn't write the timer units in {paths.units_dir()}: {e.strerror or e}") from None
    r = _systemctl("daemon-reload")
    if r.returncode == 0:
        r = _systemctl("enable", "--now", *names)
    if r.returncode != 0:
        try:
            disarm(pid)
        except DisarmError:
            pass
        raise ArmError(f"systemctl couldn't start the timers: {(r.stderr or '').strip() or 'exit ' + str(r.returncode)}")
    if drop_notice:   # no notice for this slot (by hand, or not the Veto level): one left from before goes
        try:
            disarm(pid, kinds=("notice",))
        except DisarmError:
            pass
    return True


def has_timer(pid):
    """True when this post's publish timer unit is on disk."""
    return (paths.units_dir() / f"kirti-publish-{pid}.timer").exists()


def arm_notice(con, pid, when: datetime, notice=True):
    """Bring only this post's Veto notice in line with the level and notice_hours (after
    `kirti set`): written and started, or taken down. The publish timer is never touched, so a
    failure here can't leave a scheduled post without it. Raises ArmError / DisarmError."""
    before = when - timedelta(hours=float(_get(con, "notice_hours")))
    if not (notice and _get(con, "auto_level") == "veto" and before > datetime.now()):
        disarm(pid, kinds=("notice",))
        return False
    try:
        _templates()
        _timer("notice", pid, before, persistent=False)
    except OSError as e:
        raise ArmError(f"couldn't write the notice's unit in {paths.units_dir()}: {e.strerror or e}") from None
    r = _systemctl("daemon-reload")
    if r.returncode == 0:
        r = _systemctl("enable", "--now", f"kirti-notice-{pid}.timer")
    if r.returncode != 0:
        raise ArmError(f"systemctl couldn't start the notice: {(r.stderr or '').strip() or 'exit ' + str(r.returncode)}")
    return True


AUTO_TIMEOUT_MIN = 40   # the daily run's unit stops it here (cli.AUTO_BUDGET keeps a margin before it)


def _auto_service():
    return ("[Unit]\nDescription=Kīrti: harvest ideas, write the best one, read reach\n\n"
            f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} enqueue auto\nTimeoutStartSec={AUTO_TIMEOUT_MIN}min\n")


CHECK_MIN = 30   # minutes until Kīrti looks at the profile for a post that may or may not be out


def check_soon():
    """`kirti check` in CHECK_MIN minutes (once: a second one while it waits is refused, which is fine).
    The daily run looks too, so a reboot in between loses nothing."""
    cmd = os.environ.get("KIRTI_SYSTEMD_RUN", "" if os.environ.get("KIRTI_SYSTEMCTL") else "systemd-run").split()
    if not cmd:
        return
    try:
        subprocess.run([*cmd, "--user", "--quiet", "--collect", "--unit=kirti-check", f"--on-active={CHECK_MIN}min",
                        "--", *shlex.split(kirti_cmd()), "check"], capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass


def auto_timer(install=True):
    """kirti-auto.timer: the daily harvest-and-write run, at 10:30 (or when the laptop wakes after it)."""
    u = paths.units_dir()
    if install:
        _write(u / "kirti-auto.service", _auto_service())
        _write(u / "kirti-auto.timer", "[Unit]\nDescription=Kīrti: the daily run\n\n[Timer]\n"
               "OnCalendar=*-*-* 10:30:00\nPersistent=true\nRandomizedDelaySec=10min\n\n"
               "[Install]\nWantedBy=timers.target\n")
        _systemctl("daemon-reload")
        r = _systemctl("enable", "--now", "kirti-auto.timer")
        if r.returncode != 0:
            raise ArmError(f"systemctl couldn't start the daily run: {(r.stderr or '').strip()}")
        print("the daily run is on (10:30)")
    else:
        _systemctl("disable", "--now", "kirti-auto.timer")
        for n in ("kirti-auto.timer", "kirti-auto.service"):
            (u / n).unlink(missing_ok=True)
        _systemctl("daemon-reload")
        print("the daily run is off")


OUTREACH_AT = "11:30"         # the daily outreach, after the daily run (10:30) has written
OUTREACH_TIMEOUT_MIN = 200    # cmd_outreach stops claude at 3 h; the unit only stops a run that hung past that


def _outreach_service():
    return ("[Unit]\nDescription=Kīrti: today's outreach (the network skill, within your limits)\n\n"
            f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} enqueue outreach\nTimeoutStartSec={OUTREACH_TIMEOUT_MIN}min\n")


SERVICES = {"kirti-auto.service": _auto_service, "kirti-outreach.service": _outreach_service}


def due_timer_on():
    """kirti-due.timer is there only while the `queue` setting is on."""
    return (paths.units_dir() / "kirti-due.timer").exists()


def due_timer(install=True):
    """The units the queue needs, before the `queue` setting goes on: every unit on `kirti enqueue`, and
    kirti-due.timer, which adds at each login what is due and isn't queued. A timer, not a service the session
    wants: the session would wait for that one. install=False takes it down. Returns '' or what went wrong."""
    u = paths.units_dir()
    if not install:
        _systemctl("disable", "--now", "kirti-due.timer")
        try:
            for n in ("kirti-due.timer", "kirti-due.service"):
                (u / n).unlink(missing_ok=True)
        except OSError as e:
            return f"couldn't remove {u / 'kirti-due.timer'}: {e.strerror or e}"
        _systemctl("daemon-reload")
        return ""
    why = refresh_templates()
    if why:
        return why
    try:
        _write(u / "kirti-due.service", "[Unit]\nDescription=Kīrti: queue the posts that are due\n"
               "Wants=desktop-ready.service\nAfter=desktop-ready.service\nStartLimitIntervalSec=0\n\n"
               f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} enqueue --due\n{AGAIN}")
        _write(u / "kirti-due.timer", "[Unit]\nDescription=Kīrti: at login, queue the posts that are due\n\n"
               "[Timer]\nOnStartupSec=1min\n\n[Install]\nWantedBy=timers.target\n")
    except OSError as e:
        why = f"couldn't write {u / 'kirti-due.timer'}: {e.strerror or e}"
    else:
        r = _systemctl("daemon-reload")
        if r.returncode == 0:
            r = _systemctl("enable", "kirti-due.timer")
        if r.returncode != 0:
            why = f"systemctl couldn't enable kirti-due.timer: {(r.stderr or '').strip()}"
    if why:
        due_timer(install=False)
    return why


def outreach_timer(install=True):
    """kirti-outreach.timer: the network skill every day (or when the laptop wakes after its time), within
    network.toml's limits, so about a day's share of the week's target goes out daily."""
    u = paths.units_dir()
    if install:
        _write(u / "kirti-outreach.service", _outreach_service())
        _write(u / "kirti-outreach.timer", "[Unit]\nDescription=Kīrti: the daily outreach\n\n[Timer]\n"
               f"OnCalendar=*-*-* {OUTREACH_AT}:00\nPersistent=true\nRandomizedDelaySec=150min\n\n"
               "[Install]\nWantedBy=timers.target\n")
        _systemctl("daemon-reload")
        r = _systemctl("enable", "--now", "kirti-outreach.timer")
        if r.returncode != 0:
            raise ArmError(f"systemctl couldn't start the daily outreach: {(r.stderr or '').strip()}")
        print(f"the daily outreach is on ({OUTREACH_AT})")
    else:
        _systemctl("disable", "--now", "kirti-outreach.timer")
        for n in ("kirti-outreach.timer", "kirti-outreach.service"):
            (u / n).unlink(missing_ok=True)
        _systemctl("daemon-reload")
        print("the daily outreach is off")


def periodic_timer(name, what, args, calendar, delay="30min", timeout_min=60, install=True):
    """kirti-<name>.timer: `kirti <args>` on a calendar (systemd OnCalendar), at a random point within `delay`
    of it (sahaja: never on the same minute), caught up after a sleep (Persistent)."""
    u = paths.units_dir()
    if install:
        _write(u / f"kirti-{name}.service", f"[Unit]\nDescription=Kīrti: {what}\n\n[Service]\nType=oneshot\n"
               f"ExecStart={kirti_cmd()} {args}\nTimeoutStartSec={timeout_min}min\n")
        _write(u / f"kirti-{name}.timer", f"[Unit]\nDescription=Kīrti: {what}\n\n[Timer]\nOnCalendar={calendar}\n"
               f"Persistent=true\nRandomizedDelaySec={delay}\n\n[Install]\nWantedBy=timers.target\n")
        _systemctl("daemon-reload")
        r = _systemctl("enable", "--now", f"kirti-{name}.timer")
        if r.returncode != 0:
            raise ArmError(f"systemctl couldn't start {what}: {(r.stderr or '').strip()}")
        print(f"{what}: on ({calendar})")
    else:
        _systemctl("disable", "--now", f"kirti-{name}.timer")
        for n in (f"kirti-{name}.timer", f"kirti-{name}.service"):
            (u / n).unlink(missing_ok=True)
        _systemctl("daemon-reload")
        print(f"{what}: off")


def disarm(pid, kinds=("publish", "notice", "blog")):
    """Stop and remove this post's timers (or only those `kinds`). Raises DisarmError when systemctl
    fails (the unit files are removed anyway, so the timer won't come back after a reboot)."""
    u = paths.units_dir()
    names = [n for n in (f"kirti-{k}-{pid}.timer" for k in kinds) if (u / n).exists()]
    if not names:
        return
    r = _systemctl("disable", "--now", *names)
    try:
        for n in names:
            (u / n).unlink(missing_ok=True)
    except OSError as e:
        raise DisarmError(f"couldn't remove the timer from {u}: {e.strerror or e}") from None
    r2 = _systemctl("daemon-reload")
    bad = r if r.returncode != 0 else r2
    if bad.returncode != 0:
        raise DisarmError(f"systemctl couldn't stop the timer: {(bad.stderr or '').strip() or 'exit ' + str(bad.returncode)}")


def fmt(when):
    if not when:
        return "—"
    if isinstance(when, str):
        when = datetime.fromisoformat(when)
    today = date.today()
    if when.date() == today:
        d = "today"
    elif when.date() == today + timedelta(days=1):
        d = "tomorrow"
    else:
        d = when.strftime("%a %-d %b")
    return f"{d} {when.strftime('%H:%M')}"
