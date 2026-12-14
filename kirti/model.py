"""What Kīrti's window shows, without GTK: a story and its state, the lists
(filter, search, sort), Home's numbers, the reach series, the Settings
fields, a version's checks, which links may open. kirti/panel.py draws these;
tests/test_model.py checks them."""
import json
import os
import re
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from . import netcfg, privacy, writer
from .netcfg import NET_RANGES as CLI_NET_RANGES
from .settings import DAYS, LEVELS, SETTINGS

SITES = ("linkedin", "x")
SN = {"linkedin": "LinkedIn", "x": "X"}
KIND_NAME = {"release": "Release", "feature": "New features", "lesson": "Lesson", "work": "Work lesson",
             "fix": "Fix", "manual": "Post"}
IDEA_KINDS = ("release", "feature", "lesson", "work")
IDEA_KIND_LABEL = {"release": "Releases", "feature": "Features", "lesson": "Lessons", "work": "Work"}
CATS = ("founder", "recruiter", "engineer", "community")
CAT_NAME = {"founder": "Founders", "recruiter": "Recruiters", "engineer": "Engineers", "community": "Builders"}
NET_DEFAULTS = {"linkedin_per_day": 15, "linkedin_per_week": 100, "linkedin_per_run": 15, "x_per_day": 15, "x_per_week": 100,
                "notes_per_month": 5, "min_score": 55}
# The same names as `kirti list --sort` (name, name-desc), plus what fits each page.
SORTS = {"Posts": (("smart", "Needs you first"), ("newest", "Newest"), ("oldest", "Oldest"), ("name", "A–Z"),
                   ("name-desc", "Z–A"), ("reach", "Most reach")),
         "Network": (("newest", "Newest"), ("oldest", "Oldest"), ("name", "A–Z"), ("name-desc", "Z–A"), ("fit", "Best fit")),
         "Ideas": (("score", "Best first"), ("newest", "Newest"), ("oldest", "Oldest"), ("name", "A–Z"), ("name-desc", "Z–A"))}
POST_FILTERS = (("all", "All"), ("need", "Needs you"), ("up", "Coming up"), ("posted", "Posted"), ("skipped", "Skipped"))
IDEA_FILTERS = (("waiting", "Waiting"), ("written", "Written"), ("held", "Held"), ("dropped", "Dropped"))
COLS = (("sent", "Waiting"), ("hello", "Accepted: hello next"), ("said", "Said hello"))
NEEDS_YOU = ("failed", "unsure", "held", "draft")
# Smart order: what needs you first (failed, unsure, held, draft), then what's coming, then what went out.
WORDS = {"posted": "posted", "scheduled": "scheduled", "soon": "soon", "posting": "posting", "skipped": "skipped"}
RANK = {"failed": 0, "unsure": 0, "held": 1, "draft": 2, "soon": 3, "scheduled": 4, "posting": 4, "posted": 5, "skipped": 6}


# ───────── small helpers
def k(n):
    n = int(n or 0)
    return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "k" if n >= 1000 else str(n)


def dt(s):
    return datetime.fromisoformat(s) if s else None


def fmt_day(d):
    return d.strftime("%a %-d %b") if d else ""


def fmt_when(d):
    return f"{fmt_day(d)} · {d:%H:%M}" if d else "no slot yet"


def in_h(d, now=None):
    if not d:
        return ""
    s = (d - (now or datetime.now())).total_seconds()
    if s < 0:
        return ""
    h = s / 3600
    return f"in {round(h)} h" if h < 24 else f"in {round(h / 24)} d"


def slot_short(d):
    """A slot as a pill says it: "Tue 15 Dec 09:00" (the day, the date and the time)."""
    return f"{d:%a %-d %b %H:%M}" if d else ""


def slot_pill(d):
    """A slot on a card's small pill: "16 Dec 09:00" (the card's line gives the weekday)."""
    return f"{d:%-d %b %H:%M}" if d else ""


def when_words(d, now=None):
    """When a slot comes, as a person says it: "today, in 3 h", "tomorrow", "in 4 days, this week",
    "in 5 days, next week", "in 13 days", "next month, in 23 days". "" once it's past."""
    if not d:
        return ""
    now = now or datetime.now()
    n = (d.date() - now.date()).days
    if n < 0 or (n == 0 and d < now):
        return ""
    if n == 0:
        h = (d - now).total_seconds() / 3600
        return "today, within the hour" if h < 1 else f"today, in {round(h)} h"
    if n == 1:
        return "tomorrow"
    week, this = d.isocalendar()[:2], now.isocalendar()[:2]
    if week == this:
        return f"in {n} days, this week"
    if (d - timedelta(days=7)).isocalendar()[:2] == this:
        return f"in {n} days, next week"
    nxt = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    if (d.year, d.month) == nxt and n >= 14:
        return f"next month, in {n} days"
    return f"in {n} days"


def when_line(d, now=None):
    """A card's line for its next slot: "in 5 days, next week · Tue 15 Dec"."""
    w = when_words(d, now)
    return f"{w} · {fmt_day(d)}" if w else ""


def ago(d, now=None):
    if not d:
        return ""
    n = ((now or datetime.now()) - d).days
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} d ago" if n < 7 else f"{n // 7} w ago"


def pct(part, whole):
    """A rate, or '—' when there is nothing to divide by (never a made-up 0%)."""
    return f"{round(part / whole * 100)}%" if whole else "—"


def tilde(p):
    p, home = str(p), str(Path.home())
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


def vstate(p, now=None):
    """A version's state as the window shows it: scheduled within a day is 'soon'."""
    if not p:
        return None
    if p["state"] == "scheduled" and p["slot"] and dt(p["slot"]) - (now or datetime.now()) < timedelta(hours=24):
        return "soon"
    return p["state"]


def x_by_hand():
    """X goes out on its own (publish.x_enabled); KIRTI_X_ENABLED=0 turns that off: then by hand."""
    return os.environ.get("KIRTI_X_ENABLED", "1") == "0"


def by_hand(p):
    """An X version you post yourself (only while X posting is turned off): no Veto notice,
    a reminder at its slot, then Mark posted."""
    return bool(p) and p["state"] == "scheduled" and p["site"] == "x" and x_by_hand()


def vword(p, now=None):
    """A version's state in a word or two ("Post by hand" for an X version that waits for you)."""
    if by_hand(p):
        return "Post by hand"
    return {"posted": "Posted", "scheduled": "Scheduled", "soon": "Goes out within a day", "draft": "Draft",
            "held": "Held", "skipped": "Skipped", "failed": "Failed", "posting": "Posting now",
            "unsure": "May have gone out"}.get(vstate(p, now), p["state"])


def metrics(p):
    """A version's readings (parsed once, kept on the row: a big store reads them a lot)."""
    if not p:
        return {}
    if isinstance(p, dict) and "_metrics" in p:
        return p["_metrics"]
    try:
        m = json.loads(p["metrics"] or "{}")
    except json.JSONDecodeError:
        m = {}
    if isinstance(p, dict):
        p["_metrics"] = m
    return m


def words_match(text, query):
    """Every word of the query, in any order, case-insensitive."""
    words = (query or "").lower().split()
    if not words:
        return True
    t = (text or "").lower()
    return all(w in t for w in words)


_SAFE = re.compile(r"^https://((www\.)?linkedin\.com|(www\.)?x\.com|(www\.)?twitter\.com)/[^\s]*$")


def safe_link(url):
    """Only a LinkedIn or X page opens from the window: a ledger row or a post's
    link is data someone else wrote, and xdg-open would run whatever it names."""
    return bool(url) and bool(_SAFE.match(str(url).strip()))


def network_toml():
    """The network skill's config (KIRTI_NETWORK_TOML in tests), looked up each time."""
    return netcfg.toml_path()


def read_net():
    """network.toml as a dict; {} when it's missing or broken (netcfg.problem() says what's wrong)."""
    try:
        return netcfg.load()
    except netcfg.NetConfigError:
        return {}


def private_count():
    """How many private words Kīrti holds posts for (never the words themselves)."""
    return privacy.count()


def mask_idea(idea):
    """A held idea's (title, detail) with what it shouldn't show hidden (private words, secret
    shapes, and for a work idea "client" and the like), exactly as `kirti ideas` shows it."""
    return privacy.redact_idea(idea)


# ───────── stories (a post's LinkedIn and X versions, as one thing)
class Story:
    def __init__(self, sid, versions):
        self.id = sid
        self.v = {p["site"]: p for p in versions}
        self._state, self._when = None, 0
        first = versions[0]
        self.topic, self.tool, self.kind = first["topic"], first["tool"] or "work", first["kind"]
        self.image = next((p["image"] for p in versions if p["image"] and Path(p["image"]).exists()), "")
        try:
            self.source = json.loads(first["source"] or "{}")
        except json.JSONDecodeError:
            self.source = {}

    def state(self):
        """Worked out once per load (a story is made fresh from the store each time)."""
        if self._state is None:
            s = [vstate(p) for p in self.v.values()]
            self._state = next((w for w in ("unsure", "failed", "held", "draft", "soon", "scheduled", "posting") if w in s),
                               "skipped" if all(x == "skipped" for x in s) else "posted")
        return self._state

    def needs_you(self):
        return self.state() in NEEDS_YOU

    def reach(self):
        return sum(metrics(p).get("views", 0) for p in self.v.values())

    def when(self):
        if self._when == 0:
            ts = [dt(p["slot"] or p["posted_at"]) for p in self.v.values() if p["slot"] or p["posted_at"]]
            self._when = min(ts) if ts else None
        return self._when

    def next_at(self):
        ts = [dt(p["slot"]) for p in self.v.values() if p["state"] == "scheduled" and p["slot"]]
        return min(ts) if ts else None

    def needs_line(self):
        """What a cover says when the story needs you, as (state, words), or None: one phrase when
        the versions agree, each version's word when they don't ("LinkedIn: check it · X: failed")."""
        st = self.state()
        if st not in NEEDS_YOU:
            return None
        whole = {"draft": "waiting for your OK", "held": "held: look at it first", "failed": "didn't go out: open it",
                 "unsure": "may have gone out: check"}
        word = {"draft": "draft", "held": "held", "failed": "failed", "unsure": "check it"}
        each = {site: vstate(p) for site, p in self.v.items()}
        if len(set(each.values())) > 1 and sum(1 for x in each.values() if x in NEEDS_YOU) >= 1 and len(each) > 1:
            parts = [f"{SN[site]}: {word.get(x, WORDS.get(x, x))}" for site, x in sorted(each.items())]
            return st, " · ".join(parts)
        return st, whole[st]

    def outside_line(self):
        """A cover's line for a version scheduled outside Kīrti: 'in LinkedIn's scheduler · Wed 09:00'."""
        p = next((p for p in self.v.values() if p["state"] == "scheduled" and p["scheduler"] in ("linkedin", "x", "external")
                  and p["slot"]), None)
        if p is None:
            return ""
        where = "in LinkedIn's scheduler" if p["scheduler"] == "linkedin" else "yours to post"
        return f"{where} · {slot_short(dt(p['slot']))}"

    def subtitle(self):
        """'vyom · v0.13.1', never 'work · work': empty and repeated parts left out."""
        parts = [self.tool, self.source.get("tag") or KIND_NAME.get(self.kind, self.kind)]
        out = []
        for x in parts:
            if x and x.lower() not in (o.lower() for o in out) and not (x == "Work lesson" and self.tool == "work"):
                out.append(x)
        return " · ".join(out)


def stories(posts):
    by = {}
    for p in posts:
        by.setdefault(p["story"] or p["id"], []).append(p)
    return [Story(sid, ps) for sid, ps in by.items()]


def post_ok(s, f):
    st = s.state()
    return {"all": st != "skipped", "need": s.needs_you(), "up": st in ("soon", "scheduled", "posting"),
            "posted": st == "posted", "skipped": st == "skipped"}[f]


def story_on(s, day):
    return any((p["slot"] or p["posted_at"] or "")[:10] == day.isoformat() for p in s.v.values())


def post_list(stories_, filt="all", query="", sort="smart", site=None, day=None):
    lst = [s for s in stories_ if post_ok(s, filt)
           and (not site or site in s.v and (filt != "posted" or s.v[site]["state"] == "posted"))
           and (not day or story_on(s, day))
           and words_match(" ".join([s.topic, s.tool] + [p["text"] for p in s.v.values()]), query)]

    def when(s):
        w = s.when()
        return w.timestamp() if w else 0

    def smart(s):
        r = RANK[s.state()]
        return (r, -when(s) if r >= 5 else when(s), -s.id)
    reach = (lambda s: metrics(s.v[site]).get("views", 0)) if site else (lambda s: s.reach())
    by = {"smart": smart, "newest": lambda s: (-when(s), -s.id), "oldest": lambda s: (when(s), s.id),
          "name": lambda s: (s.topic.lower(), s.id), "name-desc": lambda s: (s.topic.lower(), s.id),
          "reach": lambda s: (-(reach(s) or 0), -s.id)}
    return sorted(lst, key=by.get(sort, smart), reverse=sort == "name-desc")


def no_match(noun, query, filt="", pills=()):
    """The empty state of a search: names the search and the filter, and says what to press."""
    what = f"{filt} {noun}" if filt else noun
    text = f"No {what} match “{query}”" if query else f"No {what} match {', '.join(pills)}"
    keys = (["/ starts a new search"] if query else []) + (["f changes the filter"] if filt else []) + \
        (["✕ on a pill clears it"] if pills else [])
    return f"{text}: {', '.join(keys)}." if keys else f"{text}."


def version_actions(p):
    """What one version offers: [(id, label, key, kind)], each key on one action only."""
    st = p["state"]
    if st == "unsure":
        return [("posted", "It went out", "Space m p", "primary"), ("again", "Post again", "Space p n", "")]
    if st in ("draft", "held"):
        return [("approve", "Approve", "Space p a", "primary"), ("edit", "Edit", "Space p e", ""),
                ("skip", "Skip", "Space p s", "danger")]
    if st == "failed":
        acts = [("approve", "Try again", "Space p a", "primary"), ("edit", "Edit", "Space p e", "")]
        if p["site"] == "x" and x_by_hand():
            acts += [("byhand", "Post by hand", "Space p n", ""), ("posted", "Mark posted", "Space m p", "")]
        return [*acts, ("skip", "Skip", "Space p s", "danger")]
    if st == "scheduled" and p["scheduler"] in ("linkedin", "x", "external"):
        # scheduled outside Kīrti (LinkedIn's own scheduler, or by you): Kīrti never posts or moves it
        return [("posted", "Mark posted", "Space m p", "primary")]
    if st == "scheduled" and p["scheduler"] in ("linkedin", "x", "external"):   # held elsewhere: Kīrti only records it
        return [("posted", "Mark posted", "Space m p", "primary")]
    if st == "scheduled":
        acts = [("byhand", "Post by hand", "Space p n", "primary"), ("posted", "Mark posted", "Space m p", "")] if by_hand(p) \
            else [("now", "Post now", "Space p n", "primary")]
        if p["scheduler"] in ("kirti", "", "hand"):
            acts += [("edit", "Edit", "Space p e", ""), ("move", "Next slot", "Space p m", "")]
        return [*acts, ("skip", "Skip", "Space p s", "danger")]
    if st == "posted":
        return [("open", f"Open on {SN[p['site']]}", "o", "primary"), ("copylink", "Copy link", "Space y l", "")]
    if st == "skipped":
        return [("restore", "Restore", "Space p r", "primary")]
    return []


BOTH = {"approve": "Approve both", "edit": "Edit both", "posted": "Mark both posted", "again": "Post both again", "byhand": "Post by hand",
        "now": "Post both now", "move": "Next slot for both", "skip": "Skip both", "open": "Open both", "restore": "Restore both"}


def story_actions(versions):
    """The actions for the versions acted on: one version's own, or for several only what every one of
    them offers (each key still on one button, doing what it says); [] when they need different things."""
    lists = [version_actions(p) for p in versions]
    if len(lists) == 1:
        return lists[0]
    common = set.intersection(*[{a[0] for a in acts} for acts in lists]) if lists else set()
    return [(i, BOTH[i], key, kind) for i, _label, key, kind in lists[0] if i in common and i in BOTH]


def checks(p):
    """A version's checks before it goes out: [(ok, text)], ok None = worth a look.
    The same limits and counting the writer uses (X weighs links and emoji)."""
    text = p["text"] or ""
    if p["site"] == "linkedin":
        n, lim, what = len(text), writer.LI_LIMIT, "characters"
    else:
        n, lim, what = writer.x_weight(text), writer.X_LIMIT, "of X's weighted characters"
    rows = [(n <= lim, f"{n:,} of {lim:,} {what}"),
            (True, "Image attached") if p["image"] else (None, "No image: a picture draws more eyes")]
    if p["site"] == "linkedin":
        rows.append((len(text) <= writer.LI_FOLD or "\n" in text[:writer.LI_FOLD], "The opening fits before “see more”"))
    if p["reply"] or (p["site"] == "x" and "http" in text):
        rows.append((True, "The link goes in a reply"))
    if any(w in f" {text.lower()} " for w in (" i ", " my ", " i've ", " i'm ")):
        rows.append((None, "Speaks as you: confirm it's true"))
    return rows


# ───────── Home
def stats(posts, people, stories_, net, sent_week=0, now=None):
    now = now or datetime.now()
    d30, d60 = now - timedelta(days=30), now - timedelta(days=60)
    out = [p for p in posts if p["state"] == "posted" and p["posted_at"]]
    s30, s60 = d30.isoformat(timespec="seconds"), d60.isoformat(timespec="seconds")   # ISO times compare as text
    recent = [p for p in out if p["posted_at"] >= s30]
    before = [p for p in out if s60 <= p["posted_at"] < s30]
    reach = sum(metrics(p).get("views", 0) for p in recent)
    prev = sum(metrics(p).get("views", 0) for p in before)
    inter = sum(metrics(p).get("likes", 0) + metrics(p).get("comments", 0) + metrics(p).get("reposts", 0) for p in recent)
    cap = {}
    for key, d in NET_DEFAULTS.items():
        try:
            cap[key] = int(net.get(key, d))
        except (TypeError, ValueError):
            cap[key] = d
    reqs = [p for p in people if p["platform"] == "linkedin" and p["action"] == "connect"
            and p["status"] in ("sent", "accepted", "hello")]
    acc = [p for p in reqs if p["status"] in ("accepted", "hello")]
    m0 = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    notes = sum(1 for p in people if p["note"] and (p["first_ts"] or "") >= m0)
    sent_by, acc_by = Counter(p["category"] for p in reqs), Counter(p["category"] for p in acc)
    kinds = {c: (sent_by[c], acc_by[c]) for c in CATS}
    since = min((p["first_ts"] for p in reqs if p["first_ts"]), default="")
    if not out:
        change = ""
    elif prev:
        d = round((reach - prev) / prev * 100)
        change = f"{'▲' if d >= 0 else '▼'} {abs(d)}% on the 30 days before"
    else:
        change = "the first 30 days tracked"
    return {"out": out, "reach": reach, "prev": prev, "change": change, "inter": inter, "cap": cap, "reqs": reqs,
            "acc": acc, "rate": pct(len(acc), len(reqs)),
            "said": [p for p in reqs if p["status"] == "hello"], "hello": [p for p in people if hello_worthy(p)],
            "waiting": [p for p in reqs if p["status"] == "sent"],
            "xf": [p for p in people if p["platform"] == "x" and p["status"] == "followed"],
            "notes_left": max(0, cap["notes_per_month"] - notes), "kinds": kinds, "since": since,
            "need": [s for s in stories_ if s.needs_you()],
            "up": [s for s in stories_ if s.state() in ("soon", "scheduled")], "sent_week": sent_week}


def reach_series(out, today=None):
    """Reach per day over the last 30 days, per site: each version's readings spread
    over the days they came in. marks: (day index, site) where a version went out."""
    today = today or date.today()
    days = [today - timedelta(days=29 - i) for i in range(30)]
    idx = {d: i for i, d in enumerate(days)}
    series = {s: [0.0] * 30 for s in SITES}
    marks = []
    for p in out:
        m, posted = metrics(p), dt(p["posted_at"])
        views = m.get("views", 0)
        if not views or not posted:
            continue
        pts = [(0.0, 0)] + [(float(h), v) for h, v in m.get("curve", [])]
        if len(pts) == 1:
            pts.append((0.0, views))
        if len(pts) == 2:       # one reading: the usual shape (most reach comes on day 0 and 1)
            h, v = pts[1]
            pts = [(0, 0), (min(h, 24), v * (0.6 if h > 24 else 1)), (min(h, 48), v * (0.85 if h > 48 else 1)), (h, v)]
        prev_v = 0
        for h, v in sorted(pts)[1:]:
            d = (posted + timedelta(hours=h)).date()
            if d in idx and p["site"] in series:
                series[p["site"]][idx[d]] += max(0, v - prev_v)
            prev_v = max(prev_v, v)
        if posted.date() in idx:
            marks.append((idx[posted.date()], p["site"]))
    return days, series, marks


# ───────── Home's tiles: is it going well? (LinkedIn and X side by side, worst first)
GOOD_ENGAGEMENT = 2.0   # likes, comments and reposts per 100 who saw it: a good post on LinkedIn gets about this


def _daily(dates, days):
    """How many of `dates` (datetimes) fall on each of `days`."""
    idx = {d: i for i, d in enumerate(days)}
    out = [0] * len(days)
    for w in dates:
        if w and w.date() in idx:
            out[idx[w.date()]] += 1
    return out


def _running(vals):
    tot, out = 0, []
    for v in vals:
        tot += v
        out.append(tot)
    return out


def home_tiles(st, people, stories_, today=None):
    """Home's six tiles, the one that needs you first. Each: key, name, state (good / watch / bad),
    li and x (the two numbers; x None when it's LinkedIn only), delta and its tone, say (one plain
    line), series {site: 30 daily values} for the chart, fmt (how a value reads), and go (where
    Enter takes you: (tab, filters))."""
    today = today or date.today()
    days, reach, _marks = reach_series(st["out"], today)
    start = datetime.combine(days[0], datetime.min.time())
    before = start - timedelta(days=30)
    out = st["out"]
    recent = {s: [p for p in out if p["site"] == s and dt(p["posted_at"]) >= start] for s in SITES}
    older = {s: [p for p in out if p["site"] == s and before <= dt(p["posted_at"]) < start] for s in SITES}
    views = lambda ps: sum(metrics(p).get("views", 0) for p in ps)
    inter = lambda ps: sum(metrics(p).get(m, 0) for p in ps for m in ("likes", "comments", "reposts"))
    tiles = []

    # reach
    tot = {s: round(sum(reach[s])) for s in SITES}
    now_r, was_r = sum(tot.values()), sum(views(older[s]) for s in SITES)
    if not now_r:
        state, delta, tone = ("watch" if was_r else "good"), ("nothing read in 30 days" if was_r else "nothing posted yet"), ""
    elif not was_r:
        state, delta, tone = "good", "the first 30 days tracked", "up"
    else:
        ratio = now_r / was_r
        state = "good" if ratio >= 0.8 else "watch"
        delta = (f"▲ {ratio:.1f}× the 30 days before".replace(".0×", "×") if ratio >= 1.05 else
                 f"▼ {round((1 - ratio) * 100)}% on the 30 days before" if ratio < 0.95 else "● about the same as before")
        tone = "up" if ratio >= 1.05 else "down" if ratio < 0.95 else ""
    best = max((sv for sv in stories_ if sv.reach() and sv.when() and sv.when() >= start), key=lambda sv: sv.reach(), default=None)
    say = (f"Best: {best.tool}, {k(metrics(best.v.get('linkedin') or {}).get('views', 0))} on LinkedIn, "
           f"{k(metrics(best.v.get('x') or {}).get('views', 0))} on X." if best else "Reach is read each morning from your own pages.")
    tiles.append({"key": "reach", "name": "Reach", "state": state, "li": k(tot["linkedin"]), "x": k(tot["x"]), "delta": delta, "tone": tone,
                      "say": say, "series": {s: [round(v) for v in reach[s]] for s in SITES}, "fmt": "n", "go": ("Posts", {"filt": "posted", "sort": "reach"})})

    # engagement: per 100 who saw it, over the posts so far in the window
    rate = {s: (inter(recent[s]) / views(recent[s]) * 100 if views(recent[s]) else None) for s in SITES}
    ser = {}
    for s in SITES:
        line, vs, it = [], 0, 0
        for d in days:
            for p in recent[s]:
                if dt(p["posted_at"]).date() == d:
                    vs += metrics(p).get("views", 0)
                    it += inter([p])
            line.append(round(it / vs * 100, 1) if vs else 0)
        ser[s] = line
    li_rate = rate["linkedin"]
    if li_rate is None and rate["x"] is None:
        state, delta, tone = "good", "nothing measured yet", ""
    elif (li_rate or 0) >= GOOD_ENGAGEMENT:
        state, delta, tone = "good", f"▲ above the {GOOD_ENGAGEMENT:g}% a good post gets", "up"
    else:
        state, delta, tone = "watch", f"▼ under the {GOOD_ENGAGEMENT:g}% a good post gets", "down"
    fr = lambda r: "—" if r is None else f"{r:.1f}%"
    tiles.append({"key": "engage", "name": "Engagement", "state": state, "li": fr(rate["linkedin"]), "x": fr(rate["x"]), "delta": delta, "tone": tone,
                      "say": "Likes, comments and reposts for each 100 who saw it.", "series": ser, "fmt": "%",
                      "go": ("Posts", {"filt": "posted", "sort": "reach"})})

    # new people: LinkedIn connections that said yes, X people followed
    acc_d = [dt(p["last_ts"]) for p in st["acc"]]
    fol_d = [dt(p["first_ts"]) for p in people if p["platform"] == "x" and p["status"] == "followed"]
    li_n, x_n = _daily(acc_d, days), _daily(fol_d, days)
    week = sum(li_n[-7:])
    reqs_week = st.get("sent_week", 0)
    if not st["reqs"] and not any(x_n):
        state, delta, tone = "good", "no outreach yet", ""
    elif week or not reqs_week:
        state, delta, tone = "good", f"▲ {week} said yes this week · {st['rate']} accept", "up" if week else ""
    else:
        state, delta, tone = "watch", f"● no one said yes this week ({reqs_week} asked)", "down"
    tiles.append({"key": "people", "name": "New people", "state": state, "li": f"+{sum(li_n)}", "x": f"+{sum(x_n)}", "delta": delta, "tone": tone,
                      "say": "LinkedIn: connections who said yes. X: people you followed.", "series": {"linkedin": _running(li_n), "x": _running(x_n)},
                      "fmt": "n", "go": ("Network", {"col": 1})})

    # reach per post (each site's own average, as it builds up over the window)
    avg = {s: (views(recent[s]) / len(recent[s]) if recent[s] else None) for s in SITES}
    ser = {}
    for s in SITES:
        line, vs, n = [], 0, 0
        for d in days:
            for p in recent[s]:
                if dt(p["posted_at"]).date() == d:
                    vs, n = vs + metrics(p).get("views", 0), n + 1
            line.append(round(vs / n) if n else 0)
        ser[s] = line
    was = {s: (views(older[s]) / len(older[s]) if older[s] else None) for s in SITES}
    a, b = avg["linkedin"], was["linkedin"]
    if a is None:
        state, delta, tone = "good", "no posts in 30 days", ""
    elif b:
        state = "good" if a >= b * 0.8 else "watch"
        delta, tone = (f"▲ from {k(round(b))} a post before", "up") if a >= b else (f"▼ from {k(round(b))} a post before", "down")
    else:
        state, delta, tone = "good", "the first 30 days tracked", ""
    tiles.append({"key": "perpost", "name": "Reach per post", "state": state, "li": k(round(a)) if a is not None else "—",
                      "x": k(round(avg["x"])) if avg["x"] is not None else "—", "delta": delta, "tone": tone,
                      "say": "Each site's average over the posts of the last 30 days.", "series": ser, "fmt": "n",
                      "go": ("Posts", {"filt": "posted", "sort": "reach"})})

    # posting: posts out per day, and what's next
    posted = {s: _daily([dt(p["posted_at"]) for p in out if p["site"] == s], days) for s in SITES}
    nxt = min((sv.next_at() for sv in stories_ if sv.next_at()), default=None)
    soon = nxt and nxt - datetime.combine(today, datetime.min.time()) <= timedelta(days=3)
    nxt_story = next((sv for sv in stories_ if sv.next_at() == nxt), None) if nxt else None
    state = "good" if soon else "watch"
    delta, tone = (("● next " + when_words(nxt), "") if soon else ("● nothing scheduled in the next 3 days", "down"))
    tiles.append({"key": "posting", "name": "Posting", "state": state, "li": str(sum(posted["linkedin"][-7:])), "x": str(sum(posted["x"][-7:])),
                      "delta": delta, "tone": tone, "say": (f"Next: {nxt_story.topic}" if nxt_story else "Approve a draft or write an idea (Ideas)."),
                      "series": {site: _running(v) for site, v in posted.items()}, "fmt": "n", "go": ("Posts", {"filt": "up"})})

    # hellos waiting (LinkedIn only)
    hello = st["hello"]
    hd = _daily([dt(p["last_ts"]) for p in hello], days)
    tiles.append({"key": "hello", "name": "Hellos waiting", "state": "watch" if hello else "good", "li": str(len(hello)), "x": None,
                      "delta": ("● accepted, not greeted yet" if hello else "● everyone has been greeted"), "tone": "" ,
                      "say": ("The next outreach says hello to them." if hello else "Who accepts lands here."),
                      "series": {"linkedin": _running(hd)}, "fmt": "n", "go": ("Network", {"col": 1})})

    rank = {"bad": 0, "watch": 1, "good": 2}
    return sorted(tiles, key=lambda t: rank[t["state"]])   # stable: same state keeps this order


def network_weeks(st, people, today=None, n=5):
    """The last n weeks (Monday to Sunday, this week last): LinkedIn requests sent and accepted in each,
    as (label, sent, accepted). A request counts in the week it was sent; a yes in the week it came."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    starts = [monday - timedelta(weeks=n - 1 - i) for i in range(n)]
    def week_of(d):
        if not d:
            return None
        i = (d.date() - starts[0]).days // 7
        return i if 0 <= i < n else None
    sent, acc = [0] * n, [0] * n
    for p in st["reqs"]:
        i = week_of(dt(p["first_ts"]))
        if i is not None:
            sent[i] += 1
    for p in st["acc"]:
        i = week_of(dt(p["last_ts"]))
        if i is not None:
            acc[i] += 1
    return [("this week" if i == n - 1 else s.strftime("%-d %b"), sent[i], acc[i]) for i, s in enumerate(starts)]


def scale_top(values):
    """A round top for the chart's y labels (1, 2, 5 × 10ⁿ), never below 1."""
    top = max([1, *values])
    mag = 10 ** (len(str(int(top))) - 1)
    for f in (1, 2, 5, 10):
        if top <= f * mag:
            return f * mag
    return 10 * mag


def home_move(doors, hcur, arg, n=1):
    """Home's keyboard: doors are (row, col) tiles; returns the new (row, col)."""
    rows = {}
    for r, c in doors:
        rows[r] = max(rows.get(r, 0), c + 1)
    if not rows:
        return hcur
    r, c = hcur
    if r not in rows:
        r, c = min(rows), 0
    if arg in ("+r", "-r"):
        c = max(0, min(rows[r] - 1, c + (n if arg == "+r" else -n)))
    elif arg in ("first", "last"):
        r, c = (min(rows), 0) if arg == "first" else (max(rows), 0)
    else:
        step = n * (2 if arg in ("+5", "-5") else 1)
        nr = max(min(rows), min(max(rows), r + (step if arg.startswith("+") else -step)))
        while nr not in rows and min(rows) < nr < max(rows):   # skip a row with no doors
            nr += 1 if arg.startswith("+") else -1
        if nr != r:   # land in the same part of the next row
            c = round(c / max(1, rows[r] - 1) * (rows[nr] - 1)) if rows[r] > 1 else 0
            r = nr
    return r, c


def spatial_move(rects, cur, arg, n=1):
    """Home's keyboard by what the eye sees: `rects` maps each door to its (x, y, w, h) on screen.
    h j k l go to the nearest door that way (overlapping ones first, then the closest edge, then the
    closest centre), so a card's own rows are walked with j / k and the card beside with h / l.
    Returns None when there's nothing to go by (the page isn't laid out yet)."""
    if not rects or cur not in rects:
        return None
    if arg in ("first", "last"):
        order = sorted(rects, key=lambda key: (rects[key][1], rects[key][0]))
        return order[0] if arg == "first" else max(rects, key=lambda key: (rects[key][1] + rects[key][3], -rects[key][0]))
    d = {"+1": "down", "-1": "up", "+5": "down", "-5": "up", "+r": "right", "-r": "left"}.get(arg)
    if d is None:
        return cur
    steps = max(1, n) * (2 if arg in ("+5", "-5") else 1)
    for _ in range(steps):
        nxt = _nearest(rects, cur, d)
        if nxt is None:
            break
        cur = nxt
    return cur


def _nearest(rects, cur, d):
    x, y, w, h = rects[cur]
    cx, cy = x + w / 2, y + h / 2
    best, score = None, None
    for key, (a, b, c, e) in rects.items():
        if key == cur:
            continue
        ca, cb = a + c / 2, b + e / 2
        if d in ("down", "up"):
            gap = (b - (y + h)) if d == "down" else (y - (b + e))
            ahead = (cb > cy + 1) if d == "down" else (cb < cy - 1)
            side = max(0, max(x, a) - min(x + w, a + c))          # 0 when they overlap across
            off = abs(ca - cx)
        else:
            gap = (a - (x + w)) if d == "right" else (x - (a + c))
            ahead = (ca > cx + 1) if d == "right" else (ca < cx - 1)
            side = max(0, max(y, b) - min(y + h, b + e))
            off = abs(cb - cy)
        if not ahead or gap < -min(h if d in ("down", "up") else w, e if d in ("down", "up") else c) / 2:
            continue
        s = (side > 0, max(0, gap) + 2 * side, off)
        if score is None or s < score:
            best, score = key, s
    return best


# ───────── Network
def hello_worthy(p):
    return p["status"] == "accepted" and p["platform"] == "linkedin"   # the next outreach greets each one


def col_of(p):
    st = p["status"]
    if st == "sent":
        return 0
    if st == "accepted":
        return 1 if hello_worthy(p) else None
    if st == "hello":
        return 2
    return None


def pstate(p):
    return p["status"] if p["status"] in ("sent", "accepted", "followed", "hello", "withdrawn") else "sent"


def person_name(p):
    return (p["name"] or p["key"].split(":")[-1]).lstrip("@")


def net_people(people, site="linkedin", query="", kind="all", week=False, sort="newest", today=None):
    """Everyone on the board's site after search, kind and Home's filters, sorted."""
    today = today or date.today()
    week0 = (today - timedelta(days=today.weekday())).isoformat()
    lst = [p for p in people if p["platform"] == site and p["action"] != "skip"
           and p["status"] not in ("skipped", "withdrawn", "already", "failed")
           and (kind == "all" or p["category"] == kind) and (not week or (p["first_ts"] or "") >= week0)
           and words_match(f"{p['name']} {p['headline']} {p['company']} {p['why']} {CAT_NAME.get(p['category'], '')}", query)]

    ts = lambda p: p["last_ts"] or p["first_ts"] or ""   # ISO times sort as text: no parsing
    if sort == "newest":   # newest first, ties by key (two stable sorts)
        return sorted(sorted(lst, key=lambda p: p["key"]), key=ts, reverse=True)
    name = lambda p: (person_name(p).lower(), p["key"])
    by = {"oldest": lambda p: (ts(p), p["key"]), "name": name, "name-desc": name,
          "fit": lambda p: (-(p["score"] or 0), p["key"])}
    return sorted(lst, key=by.get(sort, by["oldest"]), reverse=sort == "name-desc")


def columns(people, site="linkedin"):
    """The board: one list per column (LinkedIn), or one list (X follows)."""
    if site == "x":
        return [people]
    cols = [[] for _ in COLS]
    for p in people:
        c = col_of(p)
        if c is not None:
            cols[c].append(p)
    return cols


# ───────── Ideas
def short(title):
    """An idea's title without the harvest's boilerplate ('vyom v0.13.1: …', '(and 2 releases
    before it)'). Tool names keep their own case; only a sentence's first letter goes up."""
    t = re.sub(r" \(and \d+ release(?:s|\(s\))? before it\)", "", title or "")
    rest = re.sub(r"^\w+ v[\d.]+(-[\w.]+)?: ", "", t)
    rest = re.sub(r"^Lesson( from \w+)?: ", "", rest)
    if rest != t and rest:   # the prefix went: what's left is a sentence
        return rest[:1].upper() + rest[1:]
    t = t or title or ""
    if re.fullmatch(r"\w[\w.-]* v[\d.]+(-[\w.]+)?", t):   # "narada v0.15.0": framed like the other titles, the name as written
        return f"Release: {t}"
    return t


def idea_ok(i, filt="waiting", kind="all"):
    """Waiting shows the ones being written too (they say "Writing…")."""
    states = ("waiting", "writing") if filt == "waiting" else (filt,)
    return i["state"] in states and (kind == "all" or i["kind"] == kind)


def idea_list(ideas, filt="waiting", kind="all", query="", sort="score"):
    # The words a card shows (its short title, "Release: narada v0.15.0") are found too, beside the stored ones.
    seen = (lambda i: f"{short(i['title'])} {i['title']} {i['detail']} {i['tool']}") if (query or "").strip() else (lambda i: "")
    lst = [i for i in ideas if idea_ok(i, filt, kind) and words_match(seen(i), query)]
    name = lambda i: (short(i["title"]).lower(), i["id"])
    # score: the order the daily run picks in (best first, then the oldest)
    by = {"score": lambda i: (-(i["score"] or 0), i["created"] or "", i["id"]),
          "newest": lambda i: (i["created"] or "", i["id"]), "oldest": lambda i: (i["created"] or "", i["id"]),
          "name": name, "name-desc": name}
    return sorted(lst, key=by.get(sort, by["score"]), reverse=sort in ("newest", "name-desc"))


# ───────── Settings: each section's editable fields, in order: (key, kind, args)
LI_SLOTS = ("08:00", "09:00", "10:00", "12:30")
X_SLOTS = ("12:00", "18:00", "20:00", "21:30")
# A number setting's range comes from kirti/settings.py; only its step lives here.
STEP = {"write_min_score": 5, "net.linkedin_per_week": 5, "net.x_per_week": 5, "net.min_score": 5}
# The network skill's limits aren't Kīrti settings (`kirti net-set` writes its network.toml): their ranges.
NET_RANGES = {f"net.{key}": (lo, hi) for key, (lo, hi, _default) in CLI_NET_RANGES.items()}


def step_range(key):
    """(step, low, high) for a number setting."""
    lo, hi = (SETTINGS[key].lo, SETTINGS[key].hi) if key in SETTINGS else NET_RANGES[key]
    return STEP.get(key, 1), int(lo), int(hi)


def choices(base, value):
    """A time's chips: the usual hours, plus the one set now (`kirti set slot.x 07:30`), in order."""
    return tuple(sorted({*base, value})) if value else tuple(base)


def fields(sec, tools=(), val=lambda _key: ""):
    """`val(key)` gives a setting's value now (a time chip set from the shell joins its choices)."""
    step = lambda key: ("step", step_range(key))
    f = {0: [("auto_level", "choice", LEVELS), ("auto_on", "toggle", ()), ("notice_hours", *step("notice_hours")),
             ("late_grace_hours", *step("late_grace_hours"))],
         1: [("days", "set", tuple(DAYS)), ("per_week", *step("per_week")),
             ("slot.linkedin", "choice", choices(LI_SLOTS, val("slot.linkedin"))),
             ("slot.x", "choice", choices(X_SLOTS, val("slot.x")))],
         2: [("write_min_score", *step("write_min_score")), ("tool_gap_days", *step("tool_gap_days")),
             ("harvest_days", *step("harvest_days")), ("voice", "open", ()), ("tools_off", "set", tuple(tools))],
         3: [*[(f"net.{key}", *step(f"net.{key}")) for key in ("linkedin_per_day", "linkedin_per_week", "linkedin_per_run",
                                                                 "x_per_day", "x_per_week", "notes_per_month", "min_score")],
             ("net.categories", "set", CATS)],
         4: [("private", "open", ())],
         5: [("x_handle", "text", ())]}
    return f.get(sec, [])


def toggle_in(value, item, order=None):
    """Turn one item of a list setting on or off; keeps the list's own order."""
    cur = [x.strip() for x in (value or "").split(",") if x.strip()]
    cur = [x for x in cur if x != item] if item in cur else [*cur, item]
    return ",".join(x for x in order if x in cur) if order else ",".join(sorted(cur))


def doctor_lines(text):
    """`kirti doctor`'s lines as (ok, what): ✓ ok, ✗ not."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if line[:1] in ("✓", "✗"):
            out.append((line[0] == "✓", line[1:].strip()))
    return out


def doctor_problems(lines):
    """`kirti doctor`'s failures in plain words, without the commands it suggests (the window
    has its own way to fix each); the X handle is left out: Accounts has its own row for it."""
    out = []
    for ok, what in lines:
        if ok or what.startswith("x_handle"):
            continue
        out.append(what.split(": `")[0].replace("`", ""))
    return out


def handle_problem(text):
    """None when `text` is a valid X handle (kirti/settings.py's rule), else what's wrong."""
    try:
        SETTINGS["x_handle"].check(text)
    except ValueError:
        return "An X handle is up to 15 letters, digits or _, like my_handle"
    return None


def account_state(lines, *names):
    """Did `kirti doctor` check this account? True / False, None when it didn't say."""
    for ok, what in lines:
        w = what.lower()
        if any(re.search(rf"\b{re.escape(n)}\b", w) for n in names):
            return ok
    return None
