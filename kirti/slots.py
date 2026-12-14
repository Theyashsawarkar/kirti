"""When posts go out, and the systemd timers that make them go.

A slot is a site's posting time on an allowed day (every day by default), at
most `per_week` posts per site per ISO week, one per site per day. Posts spread
out first (a free day between them), then fill the week's other days, then the
next week.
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


def _get(con, key):
    """A setting as it should be: one stored before settings were checked falls back to the default."""
    try:
        return SETTINGS[key].check(db.setting(con, key))
    except ValueError:
        return db.DEFAULTS[key]


def _days(con):
    return {DAYS.index(d) for d in _get(con, "days").split(",") if d in DAYS}


def _at(con, site):
    h, m = _get(con, f"slot.{site}").split(":")
    return time(int(h), int(m))


def taken(con, site):
    """(id, when) of each post holding a day: a posted one on the day it really went out (a post sent
    early leaves its old slot free)."""
    rows = con.execute(f"SELECT id, slot, state, posted_at FROM posts WHERE site=? AND slot!='' AND state IN ({','.join('?'*len(BUSY))})",
                       (site, *BUSY)).fetchall()
    return [(r["id"], datetime.fromisoformat(r["posted_at"] if r["state"] == "posted" and r["posted_at"] else r["slot"]))
            for r in rows]


def _pick(after, days, per_week, busy):
    """The best free day from `after` on: in the first week with room, a day with a free day on
    each side (a gap of one day), else any free day of that week; a full week passes to the next."""
    taken_days = {b.date() for b in busy}
    d = after.date()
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


def free_slots(con, site, after=None, n=3, ignore=None):
    """The next n free slots for a site after `after` (default now): spread out with a day
    between posts while the week allows, then filling the days left, then the next week."""
    after = after or datetime.now()
    per_week = int(_get(con, "per_week"))
    days, at = _days(con), _at(con, site)
    skip = ignore if isinstance(ignore, (set, frozenset, list, tuple)) else {ignore}
    busy = [s for pid, s in taken(con, site) if pid not in skip]
    out = []
    start = after if datetime.combine(after.date(), at) > after else datetime.combine(after.date() + timedelta(days=1), time())
    while len(out) < n:
        day = _pick(start, days, per_week, busy)
        if day is None:
            break
        when = datetime.combine(day, at)
        out.append(when)
        busy.append(when)
    return out


def next_slot(con, site, after=None, ignore=None):
    """The next free slot, or NoSlot with what to change."""
    free = free_slots(con, site, after=after, n=1, ignore=ignore)
    if not free:
        name = "LinkedIn" if site == "linkedin" else "X"
        raise NoSlot(f"no free {name} slot in the next year: check `kirti set days` and `kirti set per_week`")
    return free[0]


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


TIMER_FLAG = "--timer"   # what a unit runs: `kirti publish --timer ID-SLOT` (see cli.publish)


def _templates():
    u = paths.units_dir()
    cmd = kirti_cmd()
    _write(u / "kirti-publish@.service",
           "[Unit]\nDescription=Kīrti: publish post %i\n\n[Service]\nType=oneshot\n"
           f"ExecStart={cmd} publish {TIMER_FLAG} %i\nTimeoutStartSec=30min\n")
    _write(u / "kirti-notice@.service",
           "[Unit]\nDescription=Kīrti: tell the user post %i goes out soon\n\n[Service]\nType=simple\n"
           f"ExecStart={cmd} notice %i\n")


def templates_stale():
    """True when the publish unit on disk is from before --timer (it would run a plain `kirti publish ID`)."""
    f = paths.units_dir() / "kirti-publish@.service"
    try:
        return f.exists() and TIMER_FLAG not in f.read_text()
    except OSError:
        return False


def refresh_templates():
    """Rewrite the unit templates (a timer from an older Kīrti then runs `publish --timer`).
    Returns '' or what went wrong (an unwritable units folder): never raises."""
    try:
        _templates()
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
            f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} auto\nTimeoutStartSec={AUTO_TIMEOUT_MIN}min\n")


def refresh_auto_unit():
    """An installed daily-run unit from an older Kīrti (a shorter TimeoutStartSec) is rewritten.
    Returns '' or what went wrong; never raises."""
    f = paths.units_dir() / "kirti-auto.service"
    try:
        if not f.exists() or f"TimeoutStartSec={AUTO_TIMEOUT_MIN}min" in f.read_text():
            return ""
        _write(f, _auto_service())
    except OSError as e:
        return f"couldn't rewrite {f}: {e.strerror or e}"
    r = _systemctl("daemon-reload")
    return "" if r.returncode == 0 else f"systemctl daemon-reload failed: {(r.stderr or '').strip()}"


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


def outreach_timer(install=True):
    """kirti-outreach.timer: the network skill every day (or when the laptop wakes after its time), within
    network.toml's limits, so about a day's share of the week's target goes out daily."""
    u = paths.units_dir()
    if install:
        _write(u / "kirti-outreach.service",
               "[Unit]\nDescription=Kīrti: today's outreach (the network skill, within your limits)\n\n"
               f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} outreach\nTimeoutStartSec={OUTREACH_TIMEOUT_MIN}min\n")
        _write(u / "kirti-outreach.timer", "[Unit]\nDescription=Kīrti: the daily outreach\n\n[Timer]\n"
               f"OnCalendar=*-*-* {OUTREACH_AT}:00\nPersistent=true\nRandomizedDelaySec=20min\n\n"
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


def disarm(pid, kinds=("publish", "notice")):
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
