"""When posts go out, and the systemd timers that make them go.

A slot is a site's posting time on an allowed day (Tue/Wed/Thu by default),
at most `per_week` posts per site per ISO week, one per site per day.
Each scheduled post gets two user timers: the notice (Veto: `notice_hours`
before) and the post itself. Timers are unit files, so they survive reboots;
Persistent=true fires a missed one at boot, and `kirti publish` then decides
whether it's too late (it moves it to the next slot instead).
"""
import os
import shlex
import shutil
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from . import db, paths

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
BUSY = ("scheduled", "posting", "posted")


def _days(con):
    return {DAYS.index(d.strip()) for d in db.setting(con, "days").split(",") if d.strip() in DAYS}


def _at(con, site):
    h, m = db.setting(con, f"slot.{site}").split(":")
    return time(int(h), int(m))


def taken(con, site):
    rows = con.execute(f"SELECT id, slot FROM posts WHERE site=? AND slot!='' AND state IN ({','.join('?'*len(BUSY))})",
                       (site, *BUSY)).fetchall()
    return [(r["id"], datetime.fromisoformat(r["slot"])) for r in rows]


def free_slots(con, site, after=None, n=3, ignore=None):
    """The next n free slots for a site after `after` (default now)."""
    after = after or datetime.now()
    per_week = int(db.setting(con, "per_week"))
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


def parse_when(s, now=None):
    """'2026-12-08 09:00', 'tue 9:00', 'tomorrow 20:00', 'next' (best free slot), 'now' or 'draft' (no slot)."""
    now = now or datetime.now()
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
        h, _, m = hm.partition(":")
        t = time(int(h), int(m or 0))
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
    return subprocess.run([*cmd, "--user", *args], capture_output=True, text=True, check=False)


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


def arm(con, pid):
    """Write and start this post's timers. Only posts Kīrti itself publishes."""
    p = db.post(con, pid)
    if not p or p["scheduler"] != "kirti" or p["state"] != "scheduled" or not p["slot"]:
        return False
    when = datetime.fromisoformat(p["slot"])
    _templates()
    _timer("publish", pid, when)
    names = [f"kirti-publish-{pid}.timer"]
    notice = when - timedelta(hours=float(db.setting(con, "notice_hours")))
    if db.setting(con, "auto_level") == "veto" and notice > datetime.now():
        _timer("notice", pid, notice, persistent=False)
        names.append(f"kirti-notice-{pid}.timer")
    _systemctl("daemon-reload")
    r = _systemctl("enable", "--now", *names)
    if r.returncode != 0:
        raise RuntimeError(f"systemctl couldn't start the timers: {r.stderr.strip()}")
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
        print("the daily run is on (10:30)" if r.returncode == 0 else f"systemctl: {r.stderr.strip()}")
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
