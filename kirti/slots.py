"""When posts go out, and the systemd timers that make them go.

A slot is a site's posting time on an allowed day (Tue/Wed/Thu by default),
at most `per_week` posts per site per ISO week, one per site per day.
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
    rows = con.execute(f"SELECT id, slot FROM posts WHERE site=? AND slot!='' AND state IN ({','.join('?'*len(BUSY))})",
                       (site, *BUSY)).fetchall()
    return [(r["id"], datetime.fromisoformat(r["slot"])) for r in rows]


def free_slots(con, site, after=None, n=3, ignore=None):
    """The next n free slots for a site after `after` (default now)."""
    after = after or datetime.now()
    per_week = int(_get(con, "per_week"))
    days, at = _days(con), _at(con, site)
    busy = [s for pid, s in taken(con, site) if pid != ignore]
    out, d = [], after.date()
    for _ in range(400):
        when = datetime.combine(d, at)
        if d.weekday() in days and when > after:
            same_day = any(s.date() == d for s in busy)
            week = d.isocalendar()[:2]
            in_week = sum(1 for s in busy if s.date().isocalendar()[:2] == week)
            if not same_day and in_week < per_week:
                out.append(when)
                busy.append(when)
                if len(out) >= n:
                    break
        d += timedelta(days=1)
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


def _templates():
    u = paths.units_dir()
    cmd = kirti_cmd()
    _write(u / "kirti-publish@.service",
           "[Unit]\nDescription=Kīrti: publish post %i\n\n[Service]\nType=oneshot\n"
           f"ExecStart={cmd} publish %i\nTimeoutStartSec=30min\n")
    _write(u / "kirti-notice@.service",
           "[Unit]\nDescription=Kīrti: tell the user post %i goes out soon\n\n[Service]\nType=simple\n"
           f"ExecStart={cmd} notice %i\n")


def _timer(kind, pid, when: datetime, persistent=True):
    _write(paths.units_dir() / f"kirti-{kind}-{pid}.timer",
           f"[Unit]\nDescription=Kīrti: {kind} post {pid}\n\n[Timer]\n"
           f"OnCalendar={when.strftime('%Y-%m-%d %H:%M:00')}\n"
           f"Persistent={'true' if persistent else 'false'}\nUnit=kirti-{kind}@{pid}.service\n\n"
           "[Install]\nWantedBy=timers.target\n")


class ArmError(RuntimeError):
    """systemctl couldn't start a post's timers (they were taken down again)."""


def arm(con, pid, when: datetime):
    """Write and start this post's timers for `when`. Called before the post is
    stored as scheduled, so a post is never 'scheduled' without its timer: on
    failure the timers are taken down and ArmError raised."""
    _templates()
    _timer("publish", pid, when)
    names = [f"kirti-publish-{pid}.timer"]
    notice = when - timedelta(hours=float(_get(con, "notice_hours")))
    if _get(con, "auto_level") == "veto" and notice > datetime.now():
        _timer("notice", pid, notice, persistent=False)
        names.append(f"kirti-notice-{pid}.timer")
    else:
        (paths.units_dir() / f"kirti-notice-{pid}.timer").unlink(missing_ok=True)
    r = _systemctl("daemon-reload")
    if r.returncode == 0:
        r = _systemctl("enable", "--now", *names)
    if r.returncode != 0:
        disarm(pid)
        raise ArmError(f"systemctl couldn't start the timers: {(r.stderr or '').strip() or 'exit ' + str(r.returncode)}")
    return True


def auto_timer(install=True):
    """kirti-auto.timer: the daily harvest-and-write run, at 10:30 (or when the laptop wakes after it)."""
    u = paths.units_dir()
    if install:
        _write(u / "kirti-auto.service", "[Unit]\nDescription=Kīrti: harvest ideas and write the best one\n\n"
               f"[Service]\nType=oneshot\nExecStart={kirti_cmd()} auto\nTimeoutStartSec=30min\n")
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


def disarm(pid):
    names = [f"kirti-{k}-{pid}.timer" for k in ("publish", "notice")]
    _systemctl("disable", "--now", *names)
    for n in names:
        (paths.units_dir() / n).unlink(missing_ok=True)
    _systemctl("daemon-reload")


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
