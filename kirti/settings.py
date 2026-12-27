"""Kīrti's settings: what each one takes, its range and what it does.

One table, read by `kirti set` (which refuses anything outside it) and by the
window's Settings page, so both offer the same choices.
"""
import re

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
LEVELS = ("off", "ask", "veto", "full")


class Setting:
    def __init__(self, key, kind, help, lo=None, hi=None, choices=()):
        self.key, self.kind, self.help, self.lo, self.hi, self.choices = key, kind, help, lo, hi, tuple(choices)

    def describe(self):
        if self.kind == "choice":
            return " | ".join(self.choices)
        if self.kind in ("int", "number"):
            return f"{'whole number' if self.kind == 'int' else 'number'} {self.lo}–{self.hi}"
        return {"days": "days, e.g. tue,wed,thu", "time": "HH:MM, 24-hour", "list": "names, comma-separated",
                "handle": "an X handle, e.g. my_handle", "text": "text"}[self.kind]

    def check(self, value):
        """The value as it is stored, or ValueError saying what this setting takes."""
        v = str(value).strip()
        bad = ValueError(f"{self.key} takes {self.describe()} (got {value!r})")
        if self.kind == "choice":
            if v not in self.choices:
                raise bad
            return v
        if self.kind in ("int", "number"):
            try:
                n = int(v) if self.kind == "int" else float(v)
            except ValueError:
                raise bad from None
            if not (self.lo <= n <= self.hi):
                raise bad
            return str(n if self.kind == "int" else (int(n) if n == int(n) else n))
        if self.kind == "days":
            days = [d.strip().lower()[:3] for d in v.split(",") if d.strip()]
            if not days or any(d not in DAYS for d in days):
                raise bad
            return ",".join(d for d in DAYS if d in days)
        if self.kind == "time":
            m = re.fullmatch(r"(\d{1,2}):(\d{2})", v)
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                raise bad
            return f"{int(m.group(1)):02d}:{m.group(2)}"
        if self.kind == "list":
            return ",".join(t.strip() for t in v.split(",") if t.strip())
        if self.kind == "handle":
            h = v.lstrip("@")
            if not re.fullmatch(r"[A-Za-z0-9_]{1,15}", h):
                raise bad
            return h
        return v


SETTINGS = {s.key: s for s in (
    Setting("auto_level", "choice", "Choose how much Kīrti does alone: off (nothing), ask (drafts wait for you), "
            "veto (posts unless you skip the notice), full", choices=LEVELS),
    Setting("per_week", "int", "Limit posts per site per week", 1, 7),
    Setting("vary_time", "choice", "Choose whether posting times vary day to day around the set time (sahaja: "
            "on) or go out on the set minute every day (off)", choices=("on", "off")),
    Setting("writer", "choice", "Choose how a story is written: single (one model call) or staged (a call per "
            "skill: facts, blog post, then titles and posts side by side, each checked)", choices=("single", "staged")),
    Setting("days", "days", "Choose the days posts go out on"),
    Setting("slot.linkedin", "time", "Set the time LinkedIn posts go out"),
    Setting("slot.x", "time", "Set the time X posts go out"),
    Setting("notice_hours", "number", "Set how many hours before a post its Veto notice comes", 0, 72),
    Setting("late_grace_hours", "number", "Set how late a missed post may still go out (hours); later, it moves",
            0, 48),
    Setting("queue", "choice", "Choose whether posts, the daily run and outreach go through sutradhar's job queue, "
            "one after another (on), or run straight from their timers (off)", choices=("off", "on")),
    Setting("harvest_days", "int", "Set how far back a repo seen for the first time is read (days)", 1, 365),
    Setting("write_min_score", "int", "Set the lowest idea score the daily run writes", 0, 100),
    Setting("tool_gap_days", "int", "Set the days between two posts about one tool", 0, 365),
    Setting("tools_off", "list", "List the tools Kīrti never posts about"),
    Setting("x_handle", "handle", "Set your X handle (to find a new post's link and its reach)"),
    Setting("github_owner", "text", "Set the GitHub owner whose public repos are harvested"),
    Setting("repos", "list", "List the repo paths harvest reads (default: every public tool repo)"),
    Setting("blog_repo", "text", "Set the blog repo each story's blog post goes to first (empty: no blog posts)"),
    Setting("site_repo", "text", "Set the website repo (owner/name) rebuilt as each blog post goes live (empty: none)"),
)}


def check(key, value):
    """The stored form of `value` for `key`, or ValueError."""
    if key not in SETTINGS:
        raise ValueError(f"{key!r} isn't a setting (see `kirti set --help`)")
    return SETTINGS[key].check(value)


def help_text():
    w = max(map(len, SETTINGS))
    return "\n".join(f"  {k:<{w}}  {s.help} ({s.describe()})" for k, s in SETTINGS.items())
