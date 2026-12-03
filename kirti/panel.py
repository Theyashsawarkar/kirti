"""Kīrti's Vyom window (2026-12-02 designs, ~/Documents/mockups/kirti-*.html):

- Home: four numbers, the month's calendar, reach over 30 days, best posts.
- Posts: one cover per story (a story is a post's LinkedIn + X versions);
  a sheet shows a version as its site does; act on one version or both.
- Network: today's run, who to say hello to, posts worth a reply, people.
- Ideas: minimal cards; a sheet with the facts, what it becomes, Write.
- Settings: read-only until Enter; Ctrl+S saves, Esc discards.

Vim keys (kirti/vim.py). Reads the store in a thread; changes go through
the `kirti` command, so the window, the timers and agents always agree.
"""
import json
import logging
import os
import shlex
import subprocess
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango
from vyom import Hint, ui
from vyom import Plugin as Base

from . import art, db, slots, vim
from .chart import LineChart
from .icons import WORD, C, icon, logo

log = logging.getLogger("vyom.kirti")
ROOT = Path(__file__).resolve().parent.parent
SN = {"linkedin": "LinkedIn", "x": "X"}
SG = {"linkedin": "in", "x": "𝕏"}
SITES = ("linkedin", "x")
KIND_NAME = {"release": "Release", "feature": "New features", "lesson": "Lesson", "work": "Work lesson",
             "fix": "Fix", "manual": "Post"}
CATS = ("founder", "recruiter", "engineer", "community")
CAT_NAME = {"founder": "Founders", "recruiter": "Recruiters", "engineer": "Engineers", "community": "Builders"}
NETWORK_TOML = Path(os.environ.get("KIRTI_NETWORK_TOML") or Path.home() / ".config" / "vishvakarma" / "network.toml")
NET_DEFAULTS = {"linkedin_per_day": 20, "linkedin_per_week": 80, "linkedin_per_run": 15, "x_per_day": 25,
                "notes_per_month": 5, "min_score": 55}
SORTS = {"Posts": (("smart", "Needs you first"), ("newest", "Newest"), ("oldest", "Oldest"), ("az", "A–Z"), ("za", "Z–A"),
         ("reach", "Most reach")),
         "Network": (("newest", "Newest"), ("oldest", "Oldest"), ("az", "A–Z"), ("za", "Z–A"), ("fit", "Best fit")),
         "Ideas": (("score", "Best first"), ("newest", "Newest"), ("oldest", "Oldest"), ("az", "A–Z"), ("za", "Z–A"))}
X_POSTS = bool(os.environ.get("KIRTI_X_ENABLED"))   # X's posting recipe is off until fixed: X goes out by hand


# ───────── small helpers
def L(text, *cls, **kw):
    kw.setdefault("xalign", 0)
    return ui.label(str(text), *[c for c in cls if c], **kw)


def H(*kids, spacing=8, cls=None):
    return ui.hbox(*kids, spacing=spacing, cls=cls)


def V(*kids, spacing=8, cls=None):
    return ui.vbox(*kids, spacing=spacing, cls=cls)


def grow(w, h=True, v=False):
    w.set_hexpand(h)
    w.set_vexpand(v)
    return w


def click(w, fn):
    g = Gtk.GestureClick()
    g.connect("released", lambda *_a: fn())
    w.add_controller(g)
    w.set_cursor(Gdk.Cursor.new_from_name("pointer"))
    return w


def scroll(child, h=False):
    sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.AUTOMATIC if h else Gtk.PolicyType.NEVER,
                            vscrollbar_policy=Gtk.PolicyType.NEVER if h else Gtk.PolicyType.AUTOMATIC)
    sc.set_propagate_natural_width(False)
    sc.set_child(child)
    return sc


def k(n):
    n = int(n or 0)
    return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "k" if n >= 1000 else str(n)


def dt(s):
    return datetime.fromisoformat(s) if s else None


def fmt_day(d):
    return d.strftime("%a %-d %b") if d else ""


def fmt_when(d):
    return f"{fmt_day(d)} · {d:%H:%M}" if d else "no slot yet"


def in_h(d):
    if not d:
        return ""
    s = (d - datetime.now()).total_seconds()
    if s < 0:
        return ""
    h = s / 3600
    return f"in {round(h)} h" if h < 24 else f"in {round(h / 24)} d"


def ago(d):
    if not d:
        return ""
    n = (datetime.now() - d).days
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} d ago" if n < 7 else f"{n // 7} w ago"


def vstate(p):
    """A version's state as the window shows it: scheduled within a day is 'soon'."""
    if not p:
        return None
    if p["state"] == "scheduled" and p["slot"] and dt(p["slot"]) - datetime.now() < timedelta(hours=24):
        return "soon"
    return p["state"]


def metrics(p):
    try:
        return json.loads(p["metrics"] or "{}") if p else {}
    except json.JSONDecodeError:
        return {}


def words_match(text, query):
    t = text.lower()
    return all(w in t for w in query.lower().split())


def kirti(*args):
    return shlex.split(slots.kirti_cmd()) + [str(a) for a in args]


class Story:
    """A post's LinkedIn and X versions, as one thing."""

    def __init__(self, sid, versions):
        self.id = sid
        self.v = {p["site"]: p for p in versions}
        first = versions[0]
        self.topic, self.tool, self.kind = first["topic"], first["tool"] or "work", first["kind"]
        self.image = next((p["image"] for p in versions if p["image"] and Path(p["image"]).exists()), "")
        try:
            self.source = json.loads(first["source"] or "{}")
        except json.JSONDecodeError:
            self.source = {}

    def state(self):
        s = [vstate(p) for p in self.v.values()]
        for w in ("failed", "held", "draft", "soon", "scheduled", "posting"):
            if w in s:
                return w
        return "skipped" if all(x == "skipped" for x in s) else "posted"

    def needs_you(self):
        return self.state() in ("held", "draft", "failed")

    def reach(self):
        return sum(metrics(p).get("views", 0) for p in self.v.values())

    def when(self):
        ts = [dt(p["slot"] or p["posted_at"]) for p in self.v.values() if p["slot"] or p["posted_at"]]
        return min(ts) if ts else None

    def next_at(self):
        ts = [dt(p["slot"]) for p in self.v.values() if p["state"] == "scheduled" and p["slot"]]
        return min(ts) if ts else None


class Plugin(Base):
    name = "kirti"
    title = "Kīrti"
    icon = Gio.FileIcon.new(Gio.File.new_for_path(str(ROOT / "assets" / "conch.svg")))   # the śaṅkha, from the logo
    color = "peach"
    layout = "card"
    width = 900             # Vyom's centred-panel size; __init__ reads [vyom] width x height
    height = 520
    # Vyom's API reads these as class attributes.
    tabs = [("Home", "Home"), ("Posts", "Posts"), ("Network", "Network"), ("Ideas", "Ideas"),  # noqa: RUF012
            ("Settings", "Settings")]
    tab = "Home"
    modal = True
    start_mode = "normal"
    card_cursor = False      # j / k / h / l move Kīrti's own cursor
    key_groups = vim.GROUPS
    hints = [Hint("j k", "move")]  # noqa: RUF012

    def __init__(self, vyom, conf):
        super().__init__(vyom, conf)
        v = (getattr(vyom, "conf", None) or {}).get("vyom", {})
        self.width, self.height = float(v.get("width", 900)), float(v.get("height", 520))
        self.scale = float(v.get("scale", 1.25))
        self.data = None
        self.cur = {"Posts": 0, "Network": 0, "Ideas": 0, "Settings": 0}
        self.query = {"Posts": "", "Network": "", "Ideas": ""}
        self.filt = {"Posts": "all", "Network": "all", "Ideas": "waiting"}
        self.kindf = {"Network": "all", "Ideas": "all"}
        self.month = date.today().replace(day=1)
        self.sheet = None          # ("story", id) | ("person", key) | ("idea", id) | ("add", None)
        self.site = "linkedin"     # the version a story sheet shows
        self.scope = "this"        # act on this version or "both"
        self.editing = False
        self.draft = {}
        self.sorts = {"Posts": "smart", "Network": "newest", "Ideas": "score"}
        self.pext = {}             # Posts: filters Home set (site, day)
        self.nsite, self.ncol, self.next_, self.nfrom = "linkedin", 0, {}, False   # Network board: site, column, Home's filters
        self.hcur = (0, 0)         # Home: the tile the keyboard is on (row, col)
        self._doors = []
        self._drilling = False
        self.fcur = self.fsub = 0    # Settings: the field the keyboard is on, and the item inside a set
        self.writing = None
        self._entry = self._idea_box = self._add_box = None
        self._cursor_w = None
        self._css = None
        self._ledger_seen = 0.0

    # ───────── lifecycle
    def opened(self, args):
        super().opened(args)
        self.sheet, self.editing = None, False
        self._clear_home_filters()
        if args and args[0] in dict(self.tabs):
            self.tab = args[0]
            if self.panel and hasattr(self.panel, "select_tab"):
                self.panel.select_tab(args[0])   # its tab bar shows where you are, not Home
        self.reload()

    def tab_changed(self, key):
        self.sheet = None
        if not self._drilling:   # a tab chosen by hand opens without Home's filters
            self._clear_home_filters(key)
        self._drilling = False
        self._rebuild()

    def _clear_home_filters(self, tab=None):
        if tab in (None, "Posts"):
            self.pext = {}
        if tab in (None, "Network") and self.nfrom:
            self.next_, self.nfrom, self.kindf["Network"] = {}, False, "all"

    def reload(self):
        self.background(self._load, self._loaded)

    def _import_ledger(self):
        """The network skill writes its own ledger (contacted.csv); Kīrti reads it in when it changed."""
        try:
            net = tomllib.loads(NETWORK_TOML.read_text()) if NETWORK_TOML.exists() else {}
        except (OSError, tomllib.TOMLDecodeError):
            net = {}
        csv_path = Path(str(net.get("data_dir", "~/Documents/network"))).expanduser() / "contacted.csv"
        if not csv_path.exists() or csv_path.stat().st_mtime <= self._ledger_seen:
            return
        r = subprocess.run(kirti("import", "--network", str(csv_path)), capture_output=True, text=True, check=False, timeout=60)
        if r.returncode == 0:
            self._ledger_seen = csv_path.stat().st_mtime

    def _load(self):
        try:
            self._import_ledger()
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("kirti: network ledger not read: %s", e)
        con = db.connect()
        try:
            posts = [dict(r) for r in con.execute("SELECT * FROM posts ORDER BY id")]
            people = [dict(r) for r in con.execute("SELECT * FROM people")]
            ideas = [dict(r) for r in con.execute("SELECT * FROM ideas")]
            settings = {key: db.setting(con, key) for key in (*db.DEFAULTS, "x_handle", "tools_off", "tool_gap_days")}
            today = date.today().isoformat()
            week0 = (date.today() - timedelta(days=date.today().weekday())).isoformat()
            sent = {s: con.execute("SELECT COUNT(*) FROM people WHERE platform=? AND first_ts>=? AND action IN "
                                   "('connect','follow')", (s, today)).fetchone()[0] for s in SITES}
            sent_week = con.execute("SELECT COUNT(*) FROM people WHERE platform='linkedin' AND first_ts>=? AND "
                                    "action='connect'", (week0,)).fetchone()[0]
        finally:
            con.close()
        stories = {}
        for p in posts:
            stories.setdefault(p["story"] or p["id"], []).append(p)
        net = {}
        try:
            net = tomllib.loads(NETWORK_TOML.read_text()) if NETWORK_TOML.exists() else {}
        except (OSError, tomllib.TOMLDecodeError):
            net = {}
        private = sum(1 for f in (Path.home() / ".config/kirti/private.txt", Path.home() / ".config/git/private-patterns")
                      if f.exists() for line in f.read_text().splitlines() if line.strip() and not line.startswith("#"))
        auto_on = (slots.paths.units_dir() / "kirti-auto.timer").exists()
        return {"posts": posts, "stories": [Story(sid, ps) for sid, ps in stories.items()], "people": people,
                "ideas": ideas, "settings": settings, "sent": sent, "sent_week": sent_week, "net": net,
                "private": private, "auto_on": auto_on}

    def _loaded(self, data):
        if isinstance(data, Exception):
            self.set_status(f"Couldn't read Kīrti's store: {data}", "bad")
            return
        self.data = data
        self._style(data)
        self._rebuild()

    def _style(self, data):
        """One stylesheet for the covers: each tool's colour, from its repo."""
        tools = {s.tool for s in data["stories"]} | {i["tool"] or "work" for i in data["ideas"]}
        css = art.css_for(tools)
        if self._css is None:
            self._css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self._css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        self._css.load_from_string(css)

    def _rebuild(self):
        if self.panel:
            self.panel.rebuild_card()

    # ───────── the card
    def build_card(self):
        self._entry = self._idea_box = self._add_box = self._cursor_w = None
        self._doors = []
        if self.data is None:
            return V(L("Reading posts…", "dim"), cls="kirti")
        page = {"Home": self._home, "Posts": self._posts, "Network": self._network, "Ideas": self._ideas,
                "Settings": self._settings}[self.tab]()
        body = V(page, spacing=10, cls="kirti")
        grow(body, True, True)
        body.set_size_request(-1, int(self.height * self.scale) - 104)
        over = Gtk.Overlay()
        over.set_child(body)
        sheet = self._sheet()
        if sheet is not None:
            scrim = Gtk.Box()
            scrim.add_css_class("k-scrim")
            click(scrim, self._close_sheet)
            over.add_overlay(scrim)
            sheet.set_halign(Gtk.Align.CENTER)
            sheet.set_valign(Gtk.Align.CENTER)
            over.add_overlay(sheet)
        if self._cursor_w is not None:
            GLib.idle_add(self._reveal, self._cursor_w)
        GLib.idle_add(self._calm_focus)
        return over

    def _reveal(self, w):
        sc = w.get_ancestor(Gtk.ScrolledWindow)
        if sc is None or w.get_root() is None:
            return False
        ok, b = w.compute_bounds(sc.get_child())
        if ok:
            adj = sc.get_vadjustment()
            y, hgt, page = b.get_y(), b.get_height(), adj.get_page_size()
            if y < adj.get_value():
                adj.set_value(max(0, y - 8))
            elif y + hgt > adj.get_value() + page:
                adj.set_value(y + hgt - page + 8)
        return False

    def _calm_focus(self):
        vim_ = getattr(self.panel, "vim", None) if self.panel else None
        if vim_ is not None and vim_.mode == "normal" and isinstance(self.panel.get_focus(), Gtk.Text):
            self.panel.set_focus(None)
        return False

    # ───────── shared pieces
    def _seg(self, opts, current, pick):
        b = Gtk.Box(spacing=2)
        b.add_css_class("k-seg")
        for key, label in opts:
            w = label if isinstance(label, Gtk.Widget) else L(label)
            item = Gtk.Box(spacing=4)
            item.append(w)
            item.add_css_class("k-segi")
            if key == current:
                item.add_css_class("on")
            click(item, lambda key=key: pick(key))
            b.append(item)
        return b

    def _search(self, tab, placeholder):
        e = Gtk.SearchEntry(placeholder_text=placeholder, hexpand=True)
        e.set_text(self.query[tab])
        e.connect("search-changed", lambda w: self._typed(tab, w.get_text()))
        self._entry = e
        return e

    def _typed(self, tab, text):
        self.query[tab] = text
        self.cur[tab] = 0
        GLib.timeout_add(220, self._typed_settled, tab, text)

    def _typed_settled(self, tab, text):
        if self.query[tab] == text and self.tab == tab:
            pos = self._entry.get_position() if self._entry else -1
            self._rebuild()
            if self._entry:
                self._entry.grab_focus()
                self._entry.set_position(pos)
        return False

    def _badge(self, site, p, compact=False):
        """A version as a small pill: its site, a state icon, and its time or reach."""
        b = Gtk.Box(spacing=4)
        b.add_css_class("k-vb")
        sm = L(SG[site], "k-sm", f"k-{'li' if site == 'linkedin' else 'x'}", xalign=0.5)
        b.append(sm)
        if p is None:
            b.append(L("—", "dim"))
            return b
        st = vstate(p)
        b.append(icon(st, 13))
        m = metrics(p)
        text = k(m["views"]) if m.get("views") is not None and p["state"] == "posted" else \
            (dt(p["slot"]).strftime("%a %H:%M") if st in ("soon", "scheduled") and p["slot"] and not compact else "")
        if text:
            b.append(L(text, "k-vbt"))
        b.set_tooltip_text(f"{SN[site]}: {WORD.get(st, st)}")
        return b

    def _cover(self, tool, height, image="", glyph=96, cls=()):
        """A cover: the post's own image if it has one, else the tool's colour with its logo."""
        o = Gtk.Overlay()
        base = Gtk.Box()
        base.add_css_class("k-cover")
        base.add_css_class(f"tc-{art.cls(tool)}")
        for c in cls:
            base.add_css_class(c)
        base.set_size_request(-1, height)
        base.set_overflow(Gtk.Overflow.HIDDEN)
        if image:
            pic = Gtk.Picture.new_for_filename(image)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_can_shrink(True)
            grow(pic, True, True)
            base.append(pic)
            o.set_child(base)
            shade = Gtk.Box()
            shade.add_css_class("k-shade")
            o.add_overlay(shade)
        else:
            o.set_child(base)
            _, lg = art.look(tool)
            if lg or tool in ("work", ""):
                img = logo(lg, glyph) if lg else icon("work", int(glyph * 0.6), "sub", tip=False)
                img.add_css_class("k-glyph")
                img.set_halign(Gtk.Align.CENTER if "center" in cls else Gtk.Align.END)
                img.set_valign(Gtk.Align.CENTER)
                img.set_margin_end(0 if "center" in cls else 70 if "banner" in cls else 18)
                o.add_overlay(img)
        o.set_overflow(Gtk.Overflow.HIDDEN)
        o.add_css_class("k-coverwrap")
        return o

    def _closebtn(self):
        b = Gtk.Button()
        b.set_child(icon("close", 14, "sub", tip=False))
        b.add_css_class("k-close")
        b.set_tooltip_text("Close (Esc)")
        b.connect("clicked", lambda *_a: self._close_sheet())
        b.set_valign(Gtk.Align.CENTER)
        return b

    def _close_sheet(self):
        self.sheet = None
        self._rebuild()

    def _do(self, *args, then=None, quiet=False):
        """Run `kirti …` in the background; say what happened; reload."""
        if not quiet:
            self.set_status("Working…")

        def work():
            return subprocess.run(kirti(*args), capture_output=True, text=True, check=False, timeout=1800)

        def done(r):
            if isinstance(r, Exception):
                self.set_status(str(r), "bad")
            elif not quiet:
                msg = (r.stdout or r.stderr).strip().splitlines()
                self.set_status(msg[-1] if msg else "Done", "ok" if r.returncode == 0 else "bad", clear_after=6)
            if then:
                then(r)
            self.reload()
        self.background(work, done)

    def _open(self, url):
        if url:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ═════════ HOME: every number at a glance; each one opens its screen with that filter on
    def _stats(self):
        posts, people = self.data["posts"], self.data["people"]
        now = datetime.now()
        d30, d60 = now - timedelta(days=30), now - timedelta(days=60)
        out = [p for p in posts if p["state"] == "posted" and p["posted_at"]]
        recent = [p for p in out if dt(p["posted_at"]) >= d30]
        before = [p for p in out if d60 <= dt(p["posted_at"]) < d30]
        reach = sum(metrics(p).get("views", 0) for p in recent)
        prev = sum(metrics(p).get("views", 0) for p in before)
        inter = sum(metrics(p).get("likes", 0) + metrics(p).get("comments", 0) + metrics(p).get("reposts", 0) for p in recent)
        net = self.data["net"]
        cap = {key: int(net.get(key, d)) for key, d in NET_DEFAULTS.items()}
        reqs = [p for p in people if p["platform"] == "linkedin" and p["action"] == "connect"
                and p["status"] in ("sent", "accepted", "hello")]
        acc = [p for p in reqs if p["status"] in ("accepted", "hello")]
        m0 = now.replace(day=1, hour=0, minute=0, second=0).isoformat()
        notes = sum(1 for p in people if p["note"] and (p["first_ts"] or "") >= m0)
        kinds = {c: (sum(1 for p in reqs if p["category"] == c), sum(1 for p in acc if p["category"] == c)) for c in CATS}
        since = min((p["first_ts"] for p in reqs if p["first_ts"]), default="")
        return {"out": out, "reach": reach, "prev": prev, "inter": inter, "cap": cap, "reqs": reqs, "acc": acc,
                "said": [p for p in reqs if p["status"] == "hello"], "hello": [p for p in people if self._hello_worthy(p)],
                "waiting": [p for p in reqs if p["status"] == "sent"], "xf": [p for p in people if p["platform"] == "x"
                                                                              and p["status"] == "followed"],
                "notes_left": max(0, cap["notes_per_month"] - notes), "kinds": kinds, "since": since,
                "need": [s for s in self.data["stories"] if s.needs_you()],
                "up": [s for s in self.data["stories"] if s.state() in ("soon", "scheduled")]}

    def _door(self, w, fn, row, tip=""):
        """Something on Home that opens a screen: clickable, and on the keyboard's path (h j k l, Enter)."""
        col = sum(1 for d in self._doors if d[0] == row)
        self._doors.append((row, col, fn))
        w.add_css_class("k-door")
        if tip:
            w.set_tooltip_text(tip)
        if (row, col) == self.hcur and not self.sheet:
            w.add_css_class("cur")
            self._cursor_w = w
        click(w, fn)
        return w

    def _home(self):
        st = self._stats()
        reach, prev = st["reach"], st["prev"]
        change = (f"▲ {round((reach - prev) / prev * 100)}% on the 30 days before" if prev and reach >= prev else
                  f"▼ {round((prev - reach) / prev * 100)}% on the 30 days before" if prev else "the first 30 days tracked")

        def kpi(label, value, note, fn, tone="", vtone=""):
            return self._door(grow(V(L(label.upper(), "k-kick"), L(value, "k-big", vtone), L(note, "k-note", tone,
                                                                                            ellipsize=Pango.EllipsizeMode.END,
                                                                                            max_width_chars=18),
                                     spacing=0, cls="k-tile")), fn, 0)
        need = st["need"]
        nd = sum(1 for s in need if s.state() == "draft")
        rate = round(len(st["acc"]) / len(st["reqs"]) * 100) if st["reqs"] else 0
        kpis = H(kpi("Reach · 30 d", k(reach), change, lambda: self._drill("Posts", filt="posted", sort="reach"),
                     "up" if reach >= prev else "down"),
                 kpi("Engagement", f"{st['inter'] / reach * 100:.1f}%" if reach else "—", "reactions ÷ reach",
                     lambda: self._drill("Posts", filt="posted", sort="reach")),
                 kpi("Needs you", str(len(need)), f"{nd} draft · {len(need) - nd} held" if need else "nothing waiting",
                     lambda: self._drill("Posts", filt="need"), vtone="yellow" if need else ""),
                 kpi("Requests · week", f"{self.data['sent_week']} / {st['cap']['linkedin_per_week']}", "LinkedIn, this week",
                     lambda: self._drill("Network", col=0, week=True)),
                 kpi("Accept rate", f"{rate}%", f"{len(st['acc'])} of {len(st['reqs'])} said yes",
                     lambda: self._drill("Network", col=1)),
                 kpi("Say hello", str(len(st["hello"])), "accepted, worth a hello",
                     lambda: self._drill("Network", col=2), vtone="peach" if st["hello"] else ""),
                 spacing=10)
        kpis.set_homogeneous(True)
        cal = self._calendar()
        cal.set_size_request(int(self.width * self.scale * 0.36), -1)
        cal.set_hexpand(False)
        mid = H(grow(self._reach_card(st["out"])), cal, spacing=10)
        low = H(self._funnel_card(st), self._yes_card(st), self._best_card(), spacing=10)
        low.set_homogeneous(True)
        grow(low, True, True)
        return V(kpis, mid, low, spacing=10)

    def _calendar(self):
        m = self.month
        first = m - timedelta(days=m.weekday())
        by_day = {}
        for p in self.data["posts"]:
            when = p["slot"] or p["posted_at"]
            if when and p["state"] != "skipped":
                by_day.setdefault(when[:10], set()).add(p["site"])
        up = sum(1 for s in self.data["stories"] if s.state() in ("soon", "scheduled"))
        head = H(L(m.strftime("%B").upper(), "k-kick"), grow(L("")), L(f"{up} coming up" if up else "", "k-tiny"), spacing=8)
        grid = Gtk.Grid(column_spacing=4, row_spacing=4, column_homogeneous=True)
        for n, c in enumerate("MTWTFSS"):
            grid.attach(L(c, "k-tiny", xalign=0.5), n, 0, 1, 1)
        weeks = 6 if (first + timedelta(days=35)).month == m.month else 5
        for i in range(weeks * 7):
            d = first + timedelta(days=i)
            if d.month != m.month:
                continue
            pips = H(*[L("", "k-pip", "k-li-bg" if s == "linkedin" else "k-x-bg") for s in sorted(by_day.get(d.isoformat(), ()))],
                     spacing=3)
            pips.set_halign(Gtk.Align.END)
            cell = H(L(d.day, "k-cday"), grow(L("")), pips, spacing=2, cls="k-cd")
            if d == date.today():
                cell.add_css_class("today")
            click(cell, lambda d=d: self._drill("Posts", filt="all", day=d))
            grid.attach(cell, i % 7, i // 7 + 1, 1, 1)
        box = V(head, grid, spacing=6, cls="k-glass")
        return self._door(box, lambda: self._drill("Posts", filt="up"), 1, "Coming up (a day opens that day's posts; [ ] month)")

    def _reach_card(self, out):
        days, series, marks = self._reach_series(out)
        chart = LineChart([(C["li"], [round(v) for v in series["linkedin"]]), (C["x"], [round(v) for v in series["x"]])],
                          labels=[d.strftime("%a %-d %b") for d in days], height=120, marks=marks, fmt=k,
                          on_click=lambda i: self._drill("Posts", filt="posted", day=days[i]))
        chart.names = ["LinkedIn", "X"]
        tot = {s: round(sum(series[s])) for s in SITES}
        li = H(L("━", "k-li-t"), L(f"LinkedIn {k(tot['linkedin'])}", "k-tiny"), spacing=4, cls="k-leg")
        xx = H(L("━", "k-x-t"), L(f"X {k(tot['x'])}", "k-tiny"), spacing=4, cls="k-leg")
        click(li, lambda: self._drill("Posts", filt="posted", site="linkedin", sort="reach"))
        click(xx, lambda: self._drill("Posts", filt="posted", site="x", sort="reach"))
        head = H(L("REACH, LAST 30 DAYS", "k-kick"), grow(L("")), li, xx, spacing=10)
        axis = H(L(days[0].strftime("%-d %b"), "k-tiny"), grow(L("")), L(days[15].strftime("%-d %b"), "k-tiny", xalign=0.5),
                 grow(L("")), L("today", "k-tiny"), spacing=0)
        box = V(head, chart, axis, spacing=6, cls="k-glass")
        if not any(tot.values()):
            box.append(L("No readings yet: the daily run reads reach each morning (or `kirti track`).", "k-tiny"))
        return self._door(box, lambda: self._drill("Posts", filt="posted", sort="reach"), 1,
                          "Posted, by reach (a day on the chart opens that day's posts)")

    def _funnel_card(self, st):
        since = dt(st["since"]).strftime("%-d %b") if st["since"] else "—"
        stages = H(spacing=6)
        stages.set_homogeneous(True)
        rows = (("Sent", len(st["reqs"]), "requests", 0), ("Accepted", len(st["acc"]), "", 1), ("Said hello", len(st["said"]), "", 3))
        for n, (name, v, sub, col) in enumerate(rows):
            if n:
                base = rows[n - 1][1]
                sub = f"{round(v / base * 100) if base else 0}% of those"
            stages.append(self._door(V(L(name, "k-tiny"), L(v, "k-mid"), L(sub, "k-tiny"), spacing=0, cls="k-fstage"),
                                     lambda col=col: self._drill("Network", col=col), 2))
        chips = H(spacing=6)
        for name, v, fn in (("On X", len(st["xf"]), lambda: self._drill("Network", site="x")),
                            ("Waiting", len(st["waiting"]), lambda: self._drill("Network", col=0)),
                            ("Notes left", f"{st['notes_left']}/{st['cap']['notes_per_month']}", lambda: self._drill("Network"))):
            c = H(L(name, "k-tiny"), L(v, "k-chipn"), spacing=5, cls="k-chipbtn")
            click(c, fn)
            chips.append(c)
        box = V(H(L(f"NETWORK, SINCE {since.upper()}", "k-kick"), spacing=6), stages, chips, spacing=8, cls="k-glass")
        grow(box, True, True)
        return box

    def _yes_card(self, st):
        box = V(L("WHO SAYS YES", "k-kick"), spacing=4, cls="k-glass")
        top = max((s for s, _ in st["kinds"].values()), default=1) or 1
        for c in CATS:
            sent, acc = st["kinds"][c]
            bars = Gtk.Overlay()
            back = Gtk.ProgressBar(fraction=sent / top, valign=Gtk.Align.CENTER)
            back.add_css_class("k-bar-sent")
            front = Gtk.ProgressBar(fraction=acc / top, valign=Gtk.Align.CENTER)
            front.add_css_class("k-bar-acc")
            bars.set_child(back)
            bars.add_overlay(front)
            grow(bars)
            row = H(L(CAT_NAME[c], "k-rowt", width_chars=9), bars,
                    L(f"{acc}/{sent} · {round(acc / sent * 100) if sent else 0}%", "k-tiny", width_chars=10, xalign=1), spacing=8)
            box.append(self._door(row, lambda c=c: self._drill("Network", col=1, kind=c), 2,
                                  f"{CAT_NAME[c]} who accepted"))
        box.append(H(L("●", "k-dot-acc"), L("accepted", "k-tiny"), L("●", "k-dot-sent"), L("sent", "k-tiny"), spacing=4))
        grow(box, True, True)
        return box

    def _best_card(self):
        best = sorted((s for s in self.data["stories"] if s.reach()), key=lambda s: -s.reach())[:3]
        box = V(L("BEST POSTS", "k-kick"), spacing=2, cls="k-glass")
        for s in best:
            cov = self._cover(s.tool, 34, s.image, glyph=20, cls=("mini",))
            cov.set_size_request(34, 34)
            row = H(cov, grow(V(L(s.topic, "k-rowt", ellipsize=Pango.EllipsizeMode.END, max_width_chars=24),
                                L(f"{s.tool} · {fmt_day(s.when())}", "k-tiny"), spacing=0)), L(k(s.reach()), "k-num"),
                    spacing=10, cls="k-bestrow")
            box.append(self._door(row, lambda s=s: self._goto_story(s.id), 2))
        if not best:
            box.append(L("Nothing measured yet: posts show here once the tracker has read them.", "k-tiny", wrap=True))
        grow(box, True, True)
        return box

    def _drill(self, tab, **f):
        """Open a screen from Home with its filter on; the screen shows it as a pill (✕ clears it)."""
        self.sheet = None
        if tab == "Posts":
            self.query["Posts"], self.filt["Posts"] = "", f.get("filt", "all")
            self.pext = {key: f[key] for key in ("site", "day") if f.get(key)}
            if f.get("sort"):
                self.sorts["Posts"] = f["sort"]
            self.cur["Posts"] = 0
        elif tab == "Network":
            self.query["Network"] = ""
            self.nsite = f.get("site", "linkedin")
            self.ncol = f.get("col", 0)
            self.kindf["Network"] = f.get("kind", "all")
            self.next_ = {key: f[key] for key in ("week",) if f.get(key)}
            self.nfrom = "col" in f or "kind" in f or "week" in f
            self.cur["Network"] = 0
        if self.panel and self.tab != tab:
            self._drilling = True
            self.panel.select_tab(tab)
            self._drilling = False
        else:
            self._rebuild()

    def _reach_series(self, out):
        """Reach per day over the last 30 days, per site: each version's readings spread over the days they came in."""
        today = date.today()
        days = [today - timedelta(days=29 - i) for i in range(30)]
        idx = {d: i for i, d in enumerate(days)}
        series = {s: [0.0] * 30 for s in SITES}
        marks = []
        for p in out:
            m, posted = metrics(p), dt(p["posted_at"])
            views = m.get("views", 0)
            if not views:
                continue
            pts = [(0.0, 0)] + [(float(h), v) for h, v in m.get("curve", [])]
            if len(pts) == 2:       # one reading: the usual shape (most reach comes on day 0 and 1)
                h, v = pts[1]
                pts = [(0, 0), (min(h, 24), v * (0.6 if h > 24 else 1)), (min(h, 48), v * (0.85 if h > 48 else 1)), (h, v)]
            prev_v = 0
            for h, v in sorted(pts)[1:]:
                d = (posted + timedelta(hours=h)).date()
                if d in idx:
                    series[p["site"]][idx[d]] += max(0, v - prev_v)
                prev_v = max(prev_v, v)
            if posted.date() in idx:
                marks.append((idx[posted.date()], C["li" if p["site"] == "linkedin" else "x"]))
        return days, series, marks

    def _months(self, d):
        if d == 0:
            self.month = date.today().replace(day=1)
        else:
            y, mo = self.month.year + (self.month.month - 1 + d) // 12, (self.month.month - 1 + d) % 12 + 1
            self.month = date(y, mo, 1)
        self._rebuild()

    def _goto_story(self, sid):
        self.query["Posts"], self.filt["Posts"], self.pext = "", "all", {}
        lst = self._post_list()
        self.cur["Posts"] = next((i for i, s in enumerate(lst) if s.id == sid), 0)
        self.sheet, self.site, self.scope = ("story", sid), "linkedin", "this"
        if self.panel and self.tab != "Posts":
            self.panel.select_tab("Posts")
        else:
            self._rebuild()
        self.sheet = ("story", sid)
        self._rebuild()

    # ═════════ POSTS
    POST_FILTERS = (("all", "All"), ("need", "Needs you"), ("up", "Coming up"), ("posted", "Posted"), ("skipped", "Skipped"))

    def _post_ok(self, s, f):
        st = s.state()
        return {"all": st != "skipped", "need": s.needs_you(), "up": st in ("soon", "scheduled", "posting"),
                "posted": st == "posted", "skipped": st == "skipped"}[f]

    def _sortbtn(self, tab):
        name = dict(SORTS[tab])[self.sorts[tab]]
        b = ui.button(f"⇅ {name}", lambda: self.v_sort(1, ""), "", "", "s")
        b.set_tooltip_text("Sort (s: the next order)")
        b.add_css_class("k-sortbtn")
        return b

    def v_sort(self, _n, _a):
        if self.tab in SORTS:
            keys = [key for key, _ in SORTS[self.tab]]
            self.sorts[self.tab] = keys[(keys.index(self.sorts[self.tab]) + 1) % len(keys)]
            self.cur[self.tab] = 0
            self.set_status(f"Sorted: {dict(SORTS[self.tab])[self.sorts[self.tab]]}", clear_after=2)
            self._rebuild()

    def _pills(self, items, clear):
        """The filters Home set, as pills: ✕ clears one."""
        box = H(spacing=6)
        for key, text in items:
            x = L("✕", "k-pillx")
            pill = H(L(text, "k-pillt"), x, spacing=6, cls="k-applied")
            pill.set_tooltip_text("Set from Home: click to clear")
            click(pill, lambda key=key: clear(key))
            box.append(pill)
        return box

    def _story_on(self, s, day):
        return any((p["slot"] or p["posted_at"] or "")[:10] == day.isoformat() for p in s.v.values())

    def _post_list(self):
        q = self.query["Posts"]
        rank = {"failed": 0, "held": 1, "draft": 2, "soon": 3, "scheduled": 4, "posting": 4, "posted": 5, "skipped": 6}
        site, day = self.pext.get("site"), self.pext.get("day")
        lst = [s for s in self.data["stories"] if self._post_ok(s, self.filt["Posts"])
               and (not site or site in s.v and (self.filt["Posts"] != "posted" or s.v[site]["state"] == "posted"))
               and (not day or self._story_on(s, day))
               and words_match(" ".join([s.topic, s.tool] + [p["text"] for p in s.v.values()]), q)]

        def smart(s):
            r, w = rank[s.state()], s.when()
            t = w.timestamp() if w else 0
            return (r, -t if r >= 5 else t, -s.id)

        def when(s):
            w = s.when()
            return w.timestamp() if w else 0
        reach = (lambda s: metrics(s.v[site]).get("views", 0)) if site else (lambda s: s.reach())
        by = {"smart": smart, "newest": lambda s: (-when(s), -s.id), "oldest": lambda s: (when(s), s.id),
              "az": lambda s: (s.topic.lower(), s.id), "za": lambda s: (s.topic.lower(), s.id), "reach": lambda s: (-(reach(s) or 0), -s.id)}
        srt = self.sorts["Posts"]
        return sorted(lst, key=by[srt], reverse=srt == "za")

    def _posts(self):
        lst = self._post_list()
        self.cur["Posts"] = max(0, min(self.cur["Posts"], len(lst) - 1))
        segs = self._seg([(key, H(L(n), L(sum(1 for s in self.data["stories"] if self._post_ok(s, key)), "k-cnt"), spacing=4))
                          for key, n in self.POST_FILTERS], self.filt["Posts"], lambda key: self._filter("Posts", key))
        pills = [(key, {"site": lambda v: f"on {SN[v]}", "day": lambda v: v.strftime("%a %-d %b")}[key](v))
                 for key, v in self.pext.items()]
        bar = H(segs, self._pills(pills, self._clear_pext), grow(L("")), self._search("Posts", "Search posts: any words, any order  (/)"),
                self._sortbtn("Posts"), spacing=8)
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        for i, s in enumerate(lst):
            grid.attach(self._story_card(s, i), i % 3, i // 3, 1, 1)
        why = [f"“{self.query['Posts']}”"] if self.query["Posts"] else []
        why += [t for _, t in pills]
        content = grid if lst else L(f"No posts match {', '.join(why)}." if why else "No posts here yet.", "k-empty", xalign=0.5)
        return V(bar, scroll(content), spacing=10)

    def _story_card(self, s, i):
        st = s.state()
        cov = self._cover(s.tool, 168, s.image, glyph=86)
        top = H(self._badge("linkedin", s.v.get("linkedin")), self._badge("x", s.v.get("x")), spacing=6)
        top.append(grow(L("")))
        top.append(L(s.tool, "k-covertool"))
        top.set_valign(Gtk.Align.START)
        top.set_margin_top(10)
        top.set_margin_start(10)
        top.set_margin_end(12)
        cov.add_overlay(top)
        reach = s.reach()
        sub = {"draft": ("draft", "waiting for your approve"), "held": ("held", "held for you"),
               "failed": ("failed", "didn't go out: open it")}.get(st)
        line = H(icon(sub[0], 12), L(sub[1], "k-coversub"), spacing=5) if sub else \
            H(icon("eye", 12, "text"), L(f"{k(reach)} reach", "k-coversub"), spacing=5) if reach else \
            L(f"next {in_h(s.next_at())}" if s.next_at() else "", "k-coversub")
        bottom = V(L(s.topic, "k-covertitle", wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END), line, spacing=4)
        bottom.set_valign(Gtk.Align.END)
        bottom.set_margin_start(14)
        bottom.set_margin_end(14)
        bottom.set_margin_bottom(12)
        cov.add_overlay(bottom)
        card = V(cov, spacing=0, cls="k-card")
        if s.needs_you():
            card.add_css_class("needs")
        if st == "skipped":
            card.add_css_class("dim")
        if i == self.cur["Posts"] and not self.sheet:
            card.add_css_class("cur")
            self._cursor_w = card
        click(card, lambda i=i: self._open_item("Posts", i))
        return card

    def _story_sheet(self, s):
        v = s.v.get(self.site) or next(iter(s.v.values()))
        site = v["site"]
        self.site = site
        tabs = Gtk.Box(spacing=4)
        tabs.add_css_class("k-vtabs")
        for x in SITES:
            p = s.v.get(x)
            sub = (k(metrics(p).get("views")) + " reach" if p and metrics(p).get("views") else
                   dt(p["slot"]).strftime("%a %H:%M") if p and p["slot"] and p["state"] != "posted" else
                   WORD.get(vstate(p), "").split(":")[0] if p else "no version")
            mark = L(SG[x], "k-sm", "big", f"k-{'li' if x == 'linkedin' else 'x'}", xalign=0.5)
            mark.set_valign(Gtk.Align.CENTER)
            t = H(mark,
                  V(L(SN[x], "k-rowt"), H(icon(vstate(p), 12) if p else L(""), L(sub, "k-tiny"), spacing=4), spacing=0),
                  spacing=8, cls="k-vt")
            if x == site:
                t.add_css_class("on")
                t.add_css_class("li" if x == "linkedin" else "x")
            click(t, lambda x=x: self._set_site(x))
            tabs.append(t)
        close = self._closebtn()
        thumb = self._cover(s.tool, 44, glyph=30, cls=("center",))
        thumb.set_size_request(44, 44)
        thumb.set_valign(Gtk.Align.CENTER)
        head = H(thumb, grow(V(L(s.topic, "k-stitle", ellipsize=Pango.EllipsizeMode.END),
                              L(f"{s.tool} · {s.source.get('tag') or s.kind}", "k-tiny"), spacing=0)),
                 tabs, close, spacing=12, cls="k-shead")
        post = scroll(self._feed(s, v))
        post.add_css_class("k-spost")
        grow(post, True, True)
        info = V(spacing=10, cls="k-sinfo")
        note = v["held_reason"] or v["error"] or ("Written by Kīrti: every claim cites its source." if s.source.get("idea")
                                                   and s.state() == "draft" else "")
        if note:
            info.append(H(icon(vstate(v) if vstate(v) in ("held", "failed", "draft") else "info", 14),
                          L(note, "k-notet", wrap=True), spacing=8, cls=f"k-note-{'red' if vstate(v) in ('held', 'failed') else 'blue'}"))
        when = V(L("WHEN", "k-sech"), spacing=4, cls="k-sec")
        for x in SITES:
            p = s.v.get(x)
            if not p:
                continue
            r = H(L(SG[x], "k-sm", f"k-{'li' if x == 'linkedin' else 'x'}", xalign=0.5), icon(vstate(p), 15),
                  grow(L(WORD.get(vstate(p), p["state"]).split(":")[0])), L(fmt_when(dt(p["slot"] or p["posted_at"])), "k-num"),
                  spacing=8, cls="k-wrow")
            if x == site:
                r.add_css_class("on")
            when.append(r)
        info.append(when)
        m = metrics(v)
        if v["state"] == "posted" and m:
            stats = H(spacing=6)
            for n, lab in ((k(m.get("views")), "reach"), (m.get("likes", 0), "likes"), (m.get("comments", 0), "comments"),
                           (f"{(m.get('likes', 0) + m.get('comments', 0) + m.get('reposts', 0)) / m['views'] * 100:.1f}%"
                            if m.get("views") else "—", "engaged")):
                stats.append(grow(V(L(n, "k-statn"), L(lab, "k-tiny"), spacing=0, cls="k-stat")))
            sec = V(L("HOW IT DID", "k-sech"), stats, spacing=6, cls="k-sec")
            curve = m.get("curve", [])
            if len(curve) >= 2:
                sec.append(LineChart([(C["li" if site == "linkedin" else "x"], [c[1] for c in curve])], height=50))
            sec.append(L(f"Read {ago(dt(m.get('at')))} from your {SN[site]} page", "k-tiny"))
            info.append(sec)
        else:
            info.append(self._checks(v))
        info.append(grow(L(""), False, True))
        if v["scheduler"] in ("kirti", "") or v["state"] != "scheduled":
            scope = self._seg([("this", f"{SN[site]} only"), ("both", "Both versions")], self.scope, self._set_scope)
            scope.add_css_class("k-scope")
            info.append(scope)
            info.append(self._story_actions(s))
        else:
            info.append(L("Scheduled outside Kīrti (LinkedIn's own scheduler): change it there.", "k-tiny", wrap=True))
        body = H(post, info, spacing=0)
        info.set_size_request(int(self.width * self.scale * 0.42), -1)
        box = V(head, grow(body, True, True), spacing=0, cls="k-sheet")
        box.set_size_request(int(self.width * self.scale * 0.92), int(self.height * self.scale * 0.82))
        return box

    def _feed(self, s, p):
        """The version as its site shows it: LinkedIn's fold, X's reply."""
        site = p["site"]
        text = p["text"]
        who = H(L("Y", "k-av", xalign=0.5), V(L("You", "k-rowt"),
                L(("@you · " if site == "x" else "") + (fmt_when(dt(p["posted_at"] or p["slot"])) if p["slot"] or p["posted_at"]
                                                        else "not posted yet"), "k-tiny"), spacing=0), spacing=10)
        box = V(who, spacing=8, cls=f"k-fp-{'li' if site == 'linkedin' else 'x'}")
        if site == "linkedin" and len(text) > 210:
            cut = text[:210].rsplit(" ", 1)[0]
            box.append(L(cut, "k-ptext", wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
            box.append(L("…see more   (readers see the part above first)", "k-fold"))
            box.append(L(text[len(cut):].lstrip(), "k-ptext", "k-after", wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
        else:
            box.append(L(text, "k-ptext", wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
        if s.image:
            pic = Gtk.Picture.new_for_filename(s.image)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_size_request(-1, 180)
            pic.add_css_class("k-img")
            box.append(pic)
        if p["reply"]:
            box.append(H(icon("reply", 13, "li"), L(f"your reply: {p['reply']}", "k-tiny"), spacing=6))
        m = metrics(p)
        if m.get("views"):
            box.append(L(f"👁 {k(m['views'])}   👍 {m.get('likes', 0)}   💬 {m.get('comments', 0)}   🔁 {m.get('reposts', 0)}",
                         "k-react"))
        return box

    def _checks(self, p):
        lim = 3000 if p["site"] == "linkedin" else 280
        n = len(p["text"])
        rows = [(n <= lim, f"{n:,} of {lim:,} characters"), (bool(p["image"]), "Image attached" if p["image"] else "No image")]
        if p["site"] == "linkedin":
            rows.append((n <= 210 or "\n" in p["text"][:210], "The opening fits before “see more”"))
        if p["reply"] or (p["site"] == "x" and "http" in p["text"]):
            rows.append((True, "The link goes in a reply"))
        if any(w in p["text"].lower() for w in (" i ", "my ", "i've", "i'm")):
            rows.append((None, "Speaks as you: confirm it's true"))
        sec = V(L(f"CHECKS · {SN[p['site']].upper()}", "k-sech"), spacing=4, cls="k-sec")
        for ok, text in rows:
            sec.append(H(L("●", "k-dot", "ok" if ok else "warn" if ok is None else "bad"), L(text, "k-checkt"), spacing=8))
        return sec

    def _targets(self, s):
        return [s.v[x] for x in (SITES if self.scope == "both" else (self.site,)) if x in s.v]

    def _story_actions(self, s):
        tg = self._targets(s)
        who = "both" if self.scope == "both" else SN[self.site]
        st = {p["state"] for p in tg}
        acts = []
        if st & {"draft", "held", "failed"}:
            acts.append((f"Approve {who}", lambda: self.v_post(1, "approve"), "primary", "", "Space p a"))
            acts.append(("Edit", lambda: self.v_post(1, "edit"), "", "", ""))
        by_hand = not X_POSTS and any(p["site"] == "x" and p["state"] in ("scheduled", "failed") for p in tg)
        auto_now = any(p["state"] == "scheduled" and (p["site"] != "x" or X_POSTS) for p in tg)
        if auto_now:
            sites = " and ".join(SN[p["site"]] for p in tg if p["state"] == "scheduled" and (p["site"] != "x" or X_POSTS))
            acts.append((f"Post {sites} now", lambda: self.v_post(1, "now"), "" if acts else "primary", "", "Space p n"))
        if by_hand:
            acts.append(("Post on X by hand", lambda: self.v_post(1, "byhand"), "" if acts else "primary", "", ""))
            acts.append(("Mark posted", lambda: self.v_post(1, "posted"), "", "", ""))
        if "scheduled" in st:
            acts.append(("Next slot", lambda: self.v_post(1, "move"), "", "", ""))
        if st & {"draft", "held", "scheduled", "failed"}:
            acts.append((f"Skip {who}", lambda: self.v_post(1, "skip"), "danger", "", ""))
        if not acts and "posted" in st:
            acts.append((f"Open {who if self.scope == 'both' else 'on ' + who}", lambda: self.v_open(1, ""), "primary", "", "o"))
            acts.append(("Copy link", lambda: self.v_copy(1, "link"), "", "", ""))
        if not acts and "skipped" in st:
            acts.append(("Restore as draft", lambda: self.v_post(1, "restore"), "", "", ""))
        row = ui.buttons(acts) if acts else L("")
        if isinstance(row, Gtk.Box):
            row.set_homogeneous(False)
            row.add_css_class("k-acts")
        return row

    def _set_site(self, x):
        self.site = x
        self._rebuild()

    def _set_scope(self, s):
        self.scope = s
        self._rebuild()

    def _clear_pext(self, key):
        self.pext.pop(key, None)
        self._rebuild()

    # ═════════ NETWORK: a pipeline board, Waiting → Accepted → Say hello → Said hello
    COLS = (("sent", "Waiting"), ("accepted", "Accepted"), ("hello", "Say hello"), ("said", "Said hello"))

    def _hello_worthy(self, p):
        return p["status"] == "accepted" and p["category"] in ("founder", "recruiter")

    def _col_of(self, p):
        st = p["status"]
        if st == "sent":
            return 0
        if st == "accepted":
            return 2 if self._hello_worthy(p) else 1
        if st == "hello":
            return 3
        return None

    def _net_people(self):
        """Everyone on the board's site after search, kind and Home's filters, sorted."""
        q, kf, site = self.query["Network"], self.kindf["Network"], self.nsite
        week0 = (date.today() - timedelta(days=date.today().weekday())).isoformat()
        lst = [p for p in self.data["people"] if p["platform"] == site and p["action"] != "skip"
               and p["status"] not in ("skipped", "withdrawn", "already", "failed")
               and (kf == "all" or p["category"] == kf) and (not self.next_.get("week") or (p["first_ts"] or "") >= week0)
               and words_match(f"{p['name']} {p['headline']} {p['company']} {p['why']} {CAT_NAME.get(p['category'], '')}", q)]
        ts = lambda p: dt(p["last_ts"] or p["first_ts"]).timestamp() if (p["last_ts"] or p["first_ts"]) else 0
        by = {"newest": lambda p: (-ts(p), p["key"]), "oldest": lambda p: (ts(p), p["key"]),
              "az": lambda p: ((p["name"] or p["key"]).lower().lstrip("@"), p["key"]),
              "za": lambda p: ((p["name"] or p["key"]).lower().lstrip("@"), p["key"]), "fit": lambda p: (-(p["score"] or 0), p["key"])}
        srt = self.sorts["Network"]
        return sorted(lst, key=by[srt], reverse=srt == "za")

    def _columns(self):
        people = self._net_people()
        if self.nsite == "x":
            return [people]
        cols = [[] for _ in self.COLS]
        for p in people:
            c = self._col_of(p)
            if c is not None:
                cols[c].append(p)
        return cols

    def _net_list(self):
        cols = self._columns()
        self.ncol = max(0, min(self.ncol, len(cols) - 1))
        return cols[self.ncol]

    def _avatar(self, p, size=40):
        name = (p["name"] or p["key"].split(":")[-1]).lstrip("@")
        ini = "".join(w[0] for w in name.replace("_", " ").split()[:2]).upper() or "?"
        hue = sum(map(ord, p["key"])) % 360
        o = Gtk.Overlay()
        a = L(ini, "k-pav", xalign=0.5)
        a.set_size_request(size, size)
        a.add_css_class(f"hue{hue // 30}")
        o.set_child(a)
        sm = L(SG["linkedin" if p["platform"] == "linkedin" else "x"], "k-sm", "tiny",
               f"k-{'li' if p['platform'] == 'linkedin' else 'x'}", xalign=0.5)
        sm.set_halign(Gtk.Align.END)
        sm.set_valign(Gtk.Align.END)
        o.add_overlay(sm)
        return o

    def _pstate(self, p):
        return p["status"] if p["status"] in ("sent", "accepted", "followed", "hello", "withdrawn") else "sent"

    def _network(self):
        st = self._stats()
        cap, s = st["cap"], self.data["sent"]

        def meter(name, v, top):
            bar = Gtk.ProgressBar(fraction=min(1, v / top) if top else 0, valign=Gtk.Align.CENTER)
            bar.add_css_class("k-mbar")
            bar.set_size_request(48, -1)
            return H(L(name, "k-tiny"), L(f"{v}", "k-chipn"), L(f"/{top}", "k-tiny"), bar, spacing=4)
        meters = H(meter("Today", s["linkedin"], cap["linkedin_per_day"]), meter("Week", self.data["sent_week"], cap["linkedin_per_week"]),
                   H(L("Notes", "k-tiny"), L(st["notes_left"], "k-chipn"), L(f"/{cap['notes_per_month']} left", "k-tiny"), spacing=4),
                   spacing=14, cls="k-meter")
        run = ui.button("Run today's outreach", self._outreach, "primary", "", "Space r")
        pills = []
        if self.nfrom and self.kindf["Network"] != "all":
            pills.append(("kind", CAT_NAME[self.kindf["Network"]]))
        if self.next_.get("week"):
            pills.append(("week", "this week"))
        top = H(meters, run, grow(L("")), spacing=8)
        sites = self._seg([("linkedin", H(L("in", "k-sm", "k-li", xalign=0.5), L(f"LinkedIn · {len(st['reqs'])}"), spacing=6)),
                           ("x", H(L("𝕏", "k-sm", "k-x", xalign=0.5), L(f"X · {len(st['xf'])}"), spacing=6))],
                          self.nsite, self._set_nsite)
        kinds = self._seg([("all", "All")] + [(c, icon(c, 15)) for c in CATS], self.kindf["Network"],
                          lambda key: self._kind("Network", key))
        c, names = kinds.get_first_child(), ["All kinds", *[CAT_NAME[x] for x in CATS]]
        for name in names:
            if c is None:
                break
            c.set_tooltip_text(name)
            c = c.get_next_sibling()
        rows = self._engage()
        if rows:
            chip = H(icon("reply", 13), L(f"Worth a reply on X · {len(rows)}", "k-tiny"), spacing=5, cls="k-chipbtn")
            click(chip, lambda: self._replies(chip, rows))
            top.append(chip)
        second = H(sites, kinds, self._pills(pills, self._clear_next), self._search("Network", "Search people, roles, why  (/)"),
                   self._sortbtn("Network"), spacing=8)
        cols = self._columns()
        self.ncol = max(0, min(self.ncol, len(cols) - 1))
        self.cur["Network"] = max(0, min(self.cur["Network"], len(cols[self.ncol]) - 1))
        board = Gtk.Grid(column_spacing=10, column_homogeneous=True)
        grow(board, True, True)
        heads = [("followed", "Following on X")] if self.nsite == "x" else self.COLS
        for c, (key, name) in enumerate(heads):
            people = cols[c]
            col = V(spacing=7)
            for i, p in enumerate(people):
                col.append(self._bcard(p, c, i))
            if not people:
                col.append(L(self._empty_net(name), "k-tiny", wrap=True, xalign=0.5, justify=Gtk.Justification.CENTER))
            ico = {"sent": "sent", "accepted": "accepted", "hello": "hello", "said": "hello", "followed": "followed"}[key]
            head = H(icon(ico, 15, "peach" if key == "hello" else None), L(name, "k-colt"), grow(L("")), L(len(people), "k-tiny"),
                     spacing=7, cls="k-colh")
            box = V(head, scroll(col), spacing=4, cls="k-colm")
            if self.nsite == "linkedin" and c == self.ncol and self.nfrom:
                box.add_css_class("focus")
            click(head, lambda c=c: self._pick_col(c))
            board.attach(box, c, 0, 1 if self.nsite == "linkedin" else 4, 1)
        return V(top, second, board, spacing=8)

    def _empty_net(self, col):
        bits = [f"“{self.query['Network']}”"] if self.query["Network"] else []
        if self.kindf["Network"] != "all":
            bits.append(CAT_NAME[self.kindf["Network"]].lower())
        return f"No one in {col}" + (f" for {', '.join(bits)}" if bits else "") + "."

    def _bcard(self, p, c, i):
        card = H(self._avatar(p, 34), grow(V(L(p["name"] or p["key"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                                            H(icon(p["category"] or "community", 11), L(p["headline"], "k-tiny",
                                                                                         ellipsize=Pango.EllipsizeMode.END),
                                              spacing=4), spacing=0)), spacing=9, cls="k-bcard")
        card.set_tooltip_text(p["why"] or "")
        if c == self.ncol and i == self.cur["Network"] and not self.sheet:
            card.add_css_class("cur")
            self._cursor_w = card
        click(card, lambda c=c, i=i: (setattr(self, "ncol", c), self._open_item("Network", i)))
        return card

    def _pick_col(self, c):
        self.ncol, self.cur["Network"] = c, 0
        self._rebuild()

    def _set_nsite(self, site):
        self.nsite, self.ncol, self.cur["Network"] = site, 0, 0
        self._rebuild()

    def _clear_next(self, key):
        if key == "kind":
            self.kindf["Network"] = "all"
        self.next_.pop(key, None)
        self._rebuild()

    def _replies(self, anchor, rows):
        pop = Gtk.Popover()
        pop.set_parent(anchor)
        pop.add_css_class("k-pop")
        box = V(L("Worth a reply on X (you write it)", "k-h"), spacing=6)
        for r in rows[:6]:
            row = V(L(r.get("name", ""), "k-rowt"), L(r.get("text", "")[:140], "k-tiny", wrap=True, lines=2,
                                                       ellipsize=Pango.EllipsizeMode.END), spacing=2, cls="k-poprow")
            click(row, lambda r=r: (pop.popdown(), self._open(r.get("url"))))
            box.append(row)
        box.set_size_request(320, -1)
        pop.set_child(box)
        pop.connect("closed", lambda *_a: GLib.idle_add(pop.unparent))
        pop.popup()

    def _outreach(self):
        cap, s = self._stats()["cap"], self.data["sent"]
        left = max(0, min(cap["linkedin_per_run"], cap["linkedin_per_day"] - s["linkedin"],
                          cap["linkedin_per_week"] - self.data["sent_week"]))
        if not left:
            self.set_status("Nothing left to send: today's or this week's limit is used up", "bad", clear_after=5)
            return
        self.confirm(f"Run today's outreach? Up to {left} LinkedIn requests in your browser, and X follows.",
                     lambda: self._do("outreach", quiet=False))

    def v_outreach(self, _n, _a):
        self._outreach()

    def _engage(self):
        d = Path(self.data["net"].get("data_dir", "~/Documents/network")).expanduser()
        for f in (d / "engage.json", *sorted(d.glob("reports/*engage*.json"), reverse=True)):
            try:
                v = json.loads(f.read_text())
                return v if isinstance(v, list) else []
            except (OSError, json.JSONDecodeError):
                continue
        return []

    def _open_person(self, key):
        self.sheet = ("person", key)
        self._rebuild()

    def _person_sheet(self, p):
        st = self._pstate(p)
        close = self._closebtn()
        head = H(self._avatar(p, 48), grow(V(L(p["name"] or p["key"], "k-stitle"), L(f"{p['headline']} · {p['company']}", "k-tiny",
                                                                                     ellipsize=Pango.EllipsizeMode.END), spacing=0)),
                 H(icon(p["category"] or "community", 15), L(WORD.get(p["category"], "Person")), spacing=6, cls="k-pill"),
                 H(icon(st, 15), L(WORD[st]), spacing=6, cls="k-pill"), close, spacing=12, cls="k-shead")
        why = V(L("WHY KĪRTI PICKED THEM", "k-sech"), L(p["why"] or "—", "k-body", wrap=True), spacing=6, cls="k-sec")
        bar = Gtk.ProgressBar(fraction=min(1, (p["score"] or 0) / 100), valign=Gtk.Align.CENTER)
        bar.add_css_class("k-bar")
        why.append(H(L("fit", "k-tiny"), grow(bar), L(p["score"], "k-num"), spacing=8))
        about = V(L("ABOUT", "k-sech"), spacing=4, cls="k-sec")
        for a, b in (("Role", p["headline"]), ("Where", p["company"] or "—"), ("Found on", SN.get(p["platform"], p["platform"])),
                     ("Kind", WORD.get(p["category"], "—"))):
            about.append(H(L(a, "k-tiny", width_chars=10), L(b or "—", "k-body", ellipsize=Pango.EllipsizeMode.END), spacing=8))
        left = V(why, about, spacing=10)
        if p["note"]:
            left.append(V(L("THE NOTE YOU SENT", "k-sech"), L(f"“{p['note']}”", "k-body", "dim", wrap=True), spacing=6, cls="k-sec"))
        tl = V(L("TIMELINE", "k-sech"), spacing=4, cls="k-sec")
        tl.append(H(icon("followed" if p["platform"] == "x" else "sent", 15),
                    grow(L("Followed on X" if p["platform"] == "x" else "Request sent" + (" with a note" if p["note"] else ""))),
                    L(ago(dt(p["first_ts"])), "k-tiny"), spacing=8, cls="k-wrow"))
        if st in ("accepted", "hello"):
            tl.append(H(icon("accepted", 15), grow(L("Accepted")), L(ago(dt(p["last_ts"])), "k-tiny"), spacing=8, cls="k-wrow"))
        if st == "hello":
            tl.append(H(icon("hello", 15), grow(L("You said hello")), spacing=8, cls="k-wrow"))
        right = V(tl, spacing=10)
        if self._hello_worthy(p):
            right.append(H(icon("hello", 14), L("Accepted and worth a short hello. You write it.", "k-notet", wrap=True),
                           spacing=8, cls="k-note-peach"))
        right.append(grow(L(""), False, True))
        acts = [("Open profile", lambda: self._open(p["profile"]), "primary", "", "o")]
        if self._hello_worthy(p):
            acts.append(("I said hello", lambda: self._do("hello", p["key"]), "", "", ""))
        right.append(ui.buttons(acts))
        body = H(grow(left), grow(right), spacing=14)
        body.set_homogeneous(True)
        body.add_css_class("k-sbody")
        box = V(head, grow(body, True, True), spacing=0, cls="k-sheet")
        box.set_size_request(int(self.width * self.scale * 0.86), int(self.height * self.scale * 0.72))
        return box

    # ═════════ IDEAS
    IDEA_FILTERS = (("waiting", "Waiting"), ("written", "Written"), ("dropped", "Dropped"))

    def _idea_ok(self, i, f):
        kf = self.kindf["Ideas"]
        return i["state"] == f and (kf == "all" or i["kind"] == kf)

    def _idea_list(self):
        q = self.query["Ideas"]
        lst = [i for i in self.data["ideas"] if self._idea_ok(i, self.filt["Ideas"]) and
               words_match(f"{i['title']} {i['detail']} {i['tool']}", q)]
        by = {"score": lambda i: (-i["score"], i["created"]), "newest": lambda i: (i["created"] or "", i["id"]),
              "oldest": lambda i: (i["created"] or "", i["id"]), "az": lambda i: (self._short(i["title"]).lower(), i["id"]),
              "za": lambda i: (self._short(i["title"]).lower(), i["id"])}
        srt = self.sorts["Ideas"]
        return sorted(lst, key=by[srt], reverse=srt in ("newest", "za"))

    @staticmethod
    def _short(title):
        import re
        t = re.sub(r" \(and \d+ release\(s\) before it\)", "", title)
        t = re.sub(r"^\w+ v[\d.]+(-[\w.]+)?: ", "", t)
        t = re.sub(r"^Lesson( from \w+)?: ", "", t).replace("What's new in ", "What's new in ")
        t = t or title
        return t[0].upper() + t[1:]

    def _ideas(self):
        ideas = self.data["ideas"]
        lst = self._idea_list()
        self.cur["Ideas"] = max(0, min(self.cur["Ideas"], len(lst) - 1))
        segs = self._seg([(key, H(L(n), L(sum(1 for i in ideas if self._idea_ok(i, key)), "k-cnt"), spacing=4))
                          for key, n in self.IDEA_FILTERS], self.filt["Ideas"], lambda key: self._filter("Ideas", key))
        kinds = self._seg([("all", "All")] + [(c, icon(c, 15)) for c in ("release", "feature", "lesson", "work")],
                          self.kindf["Ideas"], lambda key: self._kind("Ideas", key))
        add = ui.button("Add an idea", lambda: self.v_add_idea(1, ""), "primary", "", "Space a i")
        bar = H(segs, kinds, self._search("Ideas", "Search ideas  (/)"), self._sortbtn("Ideas"), add, spacing=8)
        nxt = next((i for i in sorted((i for i in ideas if i["state"] == "waiting" and i["kind"] != "work"),
                                      key=lambda i: -i["score"])), None)
        auto = H(icon("check", 14), L("Kīrti writes the best idea itself each morning at 10:30 when the week has room · next:",
                                      "k-tiny"), L(self._short(nxt["title"]) if nxt else "—", "k-autob"), spacing=8,
                 cls="k-autoline")
        if not self.data["auto_on"]:
            auto = H(icon("info", 14, "sub"), L("The daily run is off: turn it on in Settings → Automation, or press Write on a card.",
                                                  "k-tiny"), spacing=8, cls="k-autoline")
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        for n, i in enumerate(lst):
            grid.attach(self._idea_card(i, n), n % 4, n // 4, 1, 1)
        content = grid if lst else L("No ideas here.", "k-empty", xalign=0.5)
        return V(bar, auto, scroll(content), spacing=10)

    def _idea_card(self, i, n):
        tool = i["tool"] or "work"
        cov = self._cover(tool, 98, glyph=54, cls=("center",))
        kind = icon(i["kind"] if i["kind"] in ("release", "feature", "lesson", "work") else "release", 15)
        kb = Gtk.Box()
        kb.append(kind)
        kb.add_css_class("k-kindb")
        kb.set_halign(Gtk.Align.START)
        kb.set_valign(Gtk.Align.START)
        cov.add_overlay(kb)
        if i["score"] >= 80:
            star = icon("star", 14, "yellow")
            star.set_tooltip_text("Top pick")
            star.set_halign(Gtk.Align.END)
            star.set_valign(Gtk.Align.START)
            star.set_margin_top(10)
            star.set_margin_end(10)
            cov.add_overlay(star)
        card = V(cov, L(self._short(i["title"]), "k-ititle", wrap=True, lines=2, ellipsize=Pango.EllipsizeMode.END),
                 L(tool, "k-tiny"), spacing=4, cls="k-icard")
        card.set_tooltip_text(f"{KIND_NAME.get(i['kind'], i['kind'])} · {tool} · score {i['score']}")
        if self.writing == i["id"]:
            card.append(L("writing…", "k-writing"))
        if n == self.cur["Ideas"] and not self.sheet:
            card.add_css_class("cur")
            self._cursor_w = card
        click(card, lambda n=n: self._open_item("Ideas", n))
        return card

    def _idea_sheet(self, i):
        tool = i["tool"] or "work"
        work = i["kind"] == "work"
        src = json.loads(i["source"] or "{}")
        banner = self._cover(tool, 150, glyph=104, cls=("banner",))
        close = self._closebtn()
        close.set_halign(Gtk.Align.END)
        close.set_valign(Gtk.Align.START)
        close.set_margin_top(12)
        close.set_margin_end(12)
        banner.add_overlay(close)
        score = ui.ring(i["score"] / 100, "green" if i["score"] >= 80 else "gray", size=26, width=3,
                        child=L(i["score"], "k-tinyb", xalign=0.5))
        meta = H(H(icon(i["kind"] if i["kind"] in ("release", "feature", "lesson", "work") else "release", 13),
                   L(KIND_NAME.get(i["kind"], i["kind"])), spacing=5, cls="k-kpill"),
                 L(f"{tool}{' · ' + src['tag'] if src.get('tag') else ''} · found {ago(dt(i['created']))}", "k-bmeta"),
                 H(score, L("Top pick" if i["score"] >= 80 else "Worth a post" if i["score"] >= 65 else "Maybe later", "k-bmeta"),
                   spacing=6, cls="k-scorepill"), spacing=8)
        ttl = V(meta, L(self._short(i["title"]), "k-btitle", wrap=True), spacing=6)
        ttl.set_valign(Gtk.Align.END)
        ttl.set_margin_start(22)
        ttl.set_margin_bottom(16)
        ttl.set_margin_end(180)
        banner.add_overlay(ttl)
        facts = V(L("WHAT HAPPENED", "k-sech"), spacing=8)
        lines = [ln.lstrip("-•* ").strip() for ln in (i["detail"] or "").splitlines() if ln.strip()
                 and not ln.strip().endswith(":")][:6] or [i["title"]]
        for ln in lines:
            facts.append(H(L("●", "k-fdot"), L(ln[:220], "k-fact", wrap=True), spacing=10))
        chips = H(spacing=6)
        for s in [f"tag {src['tag']}" if src.get("tag") else "", f"commit {src['commit']}" if src.get("commit") else "",
                  "CHANGELOG" if i["kind"] in ("release", "feature") else "", "added by you" if not src else ""]:
            if s:
                chips.append(H(icon("source", 12), L(s, "k-tiny"), spacing=4, cls="k-srcchip"))
        facts.append(chips)
        becomes = V(L("YOU'LL WRITE IT" if work else "IT BECOMES", "k-sech"), spacing=8)
        if work:
            becomes.append(H(icon("work", 16), L("A work lesson: Kīrti doesn't write about work. Write it yourself (kirti add); "
                                               "it's checked for private names before it goes out.", "k-notet", wrap=True),
                             spacing=10, cls="k-note-blue"))
        else:
            for sm, cls_, t, sub in (("in", "k-li", "LinkedIn post", "the full story; its opening fits before “see more”"),
                                     ("𝕏", "k-x", "X post", "one idea, under 280 · link in a reply")):
                becomes.append(H(L(sm, "k-sm", "big", cls_, xalign=0.5), V(L(t, "k-rowt"), L(sub, "k-tiny"), spacing=0),
                                 spacing=12, cls="k-bv"))
            _, lg = art.look(tool)
            becomes.append(H(logo(lg, 30) if lg else L("▣"), V(L("Card image", "k-rowt"), L(f"in {tool}'s colours", "k-tiny"),
                                                               spacing=0), spacing=12, cls="k-bv"))
            becomes.append(L("Every claim cites the sources. The story then waits in Posts for your approve.", "k-tiny", wrap=True))
        if self.writing == i["id"]:
            becomes.append(H(L("●", "k-pulse"), L("Writing both versions… (claude, read-only in the repo)", "k-writing"), spacing=8))
        body = H(grow(facts), grow(becomes), spacing=22, cls="k-ibody")
        body.set_homogeneous(True)
        foot = H(spacing=10, cls="k-ifoot")
        if i["state"] == "waiting":
            foot.append(ui.button("Write it myself" if work else "Write both versions",
                                  (lambda: self.set_status("Write it with: kirti add --kind work …", clear_after=6)) if work
                                  else (lambda: self.v_write(1, "")), "primary", "", "" if work else "Space p w"))
            foot.append(ui.button("Later", lambda: self._idea_do("later", i["id"])))
            foot.append(grow(L("")))
            foot.append(ui.button("Drop", lambda: self._idea_do("drop", i["id"]), "danger", "", "Space p d"))
        elif i["state"] == "written":
            foot.append(ui.button("Open the story in Posts", lambda: self._story_for_idea(i["id"]), "primary"))
        else:
            foot.append(ui.button("Bring it back", lambda: self._idea_do("restore", i["id"])))
        box = V(banner, grow(body, True, True), foot, spacing=0, cls="k-sheet")
        box.set_size_request(int(self.width * self.scale * 0.8), int(self.height * self.scale * 0.8))
        return box

    def _story_for_idea(self, iid):
        s = next((s for s in self.data["stories"] if s.source.get("idea") == iid), None)
        if s:
            self._goto_story(s.id)
        else:
            self.set_status("Its story isn't in the store", "bad", clear_after=4)

    def _idea_do(self, what, iid):
        self.sheet = None
        self._do(what, iid)

    def _add_sheet(self):
        e = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        e.add_css_class("k-addtext")
        e.set_size_request(-1, 120)
        self._add_box = e
        box = V(H(L("Add an idea", "k-stitle"), grow(L("")), L("Enter adds · Shift+Enter new line · Esc cancels", "k-tiny"),
                  spacing=8),
                L("A lesson from work, a note, a link. The first line is its title. Never a client's, company's or person's "
                  "name: Kīrti holds an idea that names anything on your private list.", "k-tiny", wrap=True),
                e, H(ui.button("Add idea", self._save_idea, "primary", "", "Enter"), spacing=8), spacing=10, cls="k-sheet", )
        box.add_css_class("pad")
        box.set_size_request(560, -1)
        GLib.idle_add(lambda: (e.grab_focus(), self.set_vim_mode("insert"), False)[-1])
        return box

    def _save_idea(self):
        if self._add_box is None:
            return
        buf = self._add_box.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if not text:
            self.set_status("Type the idea first", "bad", clear_after=3)
            return
        self.sheet = None
        self.set_vim_mode("normal")
        self._do("idea", text, "--kind", "work")

    # ═════════ SETTINGS
    SECTIONS = (("Automation", "auto"), ("Schedule", "calendar"), ("Writer", "write"), ("Network", "network"),
                ("Privacy", "lock"), ("Accounts", "key"), ("About", "info"))

    LEVELS = ("off", "ask", "veto", "full")
    LI_SLOTS = ("08:00", "09:00", "10:00", "12:30")
    X_SLOTS = ("12:00", "18:00", "20:00", "21:30")

    def _fields(self, sec=None):
        """The editable fields of a section, in order: (key, kind, args). The keyboard
        walks them while editing: j / k pick one, h / l change it, Enter toggles."""
        sec = self.cur["Settings"] if sec is None else sec
        return {0: [("auto_level", "choice", self.LEVELS), ("auto_on", "toggle", ()),
                    ("notice_hours", "step", (1, 1, 48)), ("late_grace_hours", "step", (1, 1, 12))],
                1: [("days", "set", slots.DAYS), ("per_week", "step", (1, 1, 7)),
                    ("slot.linkedin", "choice", self.LI_SLOTS), ("slot.x", "choice", self.X_SLOTS)],
                2: [("write_min_score", "step", (5, 0, 100)), ("tool_gap_days", "step", (1, 0, 60)),
                    ("harvest_days", "step", (1, 1, 60)), ("voice", "open", ()), ("tools_off", "set", tuple(self._tools()))],
                3: [("net.linkedin_per_day", "step", (1, 1, 40)), ("net.linkedin_per_week", "step", (5, 5, 100)),
                    ("net.linkedin_per_run", "step", (1, 1, 40)), ("net.x_per_day", "step", (1, 1, 60)),
                    ("net.notes_per_month", "step", (1, 0, 30)), ("net.min_score", "step", (5, 0, 100)),
                    ("net.categories", "set", CATS)],
                4: [("private", "open", ())]}.get(sec, [])

    def _tools(self):
        return sorted({i["tool"] for i in self.data["ideas"] if i["tool"]} | {s.tool for s in self.data["stories"] if s.tool != "work"})

    def _saved(self, key):
        """What a setting is now, before this edit."""
        if key == "auto_on":
            return "1" if self.data["auto_on"] else "0"
        if key.startswith("net."):
            v = self.data["net"].get(key[4:], NET_DEFAULTS.get(key[4:], ""))
            return ",".join(v) if isinstance(v, list) else str(v)
        return str(self.data["settings"].get(key, ""))

    def _val(self, key):
        return self.draft.get(key, self._saved(key))

    def _changed(self, key):
        return key in self.draft and str(self.draft[key]) != self._saved(key)

    def _section_of(self, key):
        return next((n for n in range(len(self.SECTIONS)) if any(f[0] == key for f in self._fields(n))), -1)

    def _here(self, key):
        """Is the keyboard on this field (while editing)?"""
        f = self._fields()
        return self.editing and f and f[min(self.fcur, len(f) - 1)][0] == key

    def _settings(self):
        sec = self.cur["Settings"]
        nav = V(spacing=3, cls="k-snav")
        for n, (name, ic) in enumerate(self.SECTIONS):
            item = H(icon(ic, 16, "ink" if n == sec else "sub"), grow(L(name)), spacing=10, cls="k-snavi")
            if any(self._changed(key) and self._section_of(key) == n for key in self.draft):
                item.append(L("●", "k-ndot"))
            if n == sec:
                item.add_css_class("on")
            click(item, lambda n=n: self._sec(n))
            nav.append(item)
        nav.set_valign(Gtk.Align.START)
        nav.set_size_request(186, -1)
        nav.set_hexpand(False)
        name = self.SECTIONS[sec][0]
        page = V(L(name, "k-sh1"), *getattr(self, f"_s_{name.lower()}")(), spacing=12)
        top = H(spacing=8)
        n = sum(1 for key in self.draft if self._changed(key))
        if self.editing:
            top.append(H(icon("edit", 13, "yellow"), L("editing: j k field · h l change · Enter toggle · [ ] section", "k-tiny"),
                         spacing=6))
            top.append(grow(L("")))
            if n:
                top.append(L(f"{n} unsaved", "k-unsaved"))
            top.append(ui.button("Discard", self._discard, "", "", "Esc"))
            top.append(ui.button("Save", self._save, "primary", "", "Ctrl+S"))
        else:
            top.append(grow(L("")))
            top.append(H(icon("lock", 13, "sub"), L("read-only", "k-tiny"), spacing=4))
            top.append(ui.button("Edit", self._edit, "", "", "Enter"))
        right = V(top, scroll(page), spacing=6)
        grow(right, True, True)
        return H(nav, right, spacing=14)

    def _row(self, key, label, note, ctl):
        r = H(grow(V(L(label, "k-rowt") if isinstance(label, str) else label, L(note, "k-tiny") if note else L(""), spacing=0)),
              ctl, spacing=14, cls="k-srow")
        if key and self._changed(key):
            r.add_css_class("dirty")
        if key and self._here(key):
            r.add_css_class("cur")
            self._cursor_w = r
        if key and self.editing:
            click(r, lambda key=key: self._goto_field(key))
        return r

    def _goto_field(self, key):
        f = self._fields()
        i = next((n for n, x in enumerate(f) if x[0] == key), None)
        if i is not None and i != self.fcur:
            self.fcur, self.fsub = i, 0
            self._rebuild()

    def _ro(self, text):
        return L(text, "k-ro")

    def _round(self, ic, fn):
        b = Gtk.Button()
        b.add_css_class("k-stepb")
        b.set_child(icon(ic, 14, "text", tip=False))
        b.set_can_focus(False)
        b.connect("clicked", lambda *_: fn())
        return b

    def _stepper(self, key, unit, step=1, lo=0, hi=999):
        v = int(float(self._val(key) or 0))
        if not self.editing:
            return self._ro(f"{v} {unit}".strip())
        return H(self._round("minus", lambda: self._put(key, max(lo, v - step))), L(v, "k-stepn", xalign=0.5), L(unit, "k-tiny"),
                 self._round("plus", lambda: self._put(key, min(hi, v + step))), spacing=6, cls="k-stepper")

    def _chips(self, key, opts):
        v = self._val(key)
        if not self.editing:
            return self._ro(v)
        return self._seg([(o, o) for o in opts], v, lambda o: self._put(key, o))

    def _put(self, key, value):
        self.draft[key] = str(value)
        self._goto_field(key)
        self._rebuild()

    def _glass(self, *rows):
        return V(*rows, spacing=0, cls="k-scard")

    def _sub_cls(self, w, key, i):
        """Mark the item the keyboard is on inside a set (days, tools, kinds)."""
        if self._here(key) and i == self.fsub:
            w.add_css_class("kcur")
        return w

    def _s_automation(self):
        lv = self._val("auto_level")
        cards = H(spacing=10)
        cards.set_homogeneous(True)
        for key, name, text, ic, colour in (("off", "Off", "Nothing is written or posted.", "off", "mute"),
                                            ("ask", "Ask", "Kīrti writes drafts; each waits for your approve.", "ask", "blue"),
                                            ("veto", "Veto", (f"Writes and schedules on its own; a notice {self._val('notice_hours')} h "
                                             "before each post lets you skip it."), "veto", "green"),
                                            ("full", "Full", "Writes, schedules and posts with no notice.", "full", "peach")):
            c = V(H(icon(ic, 20, colour), L(name, "k-lvn"), spacing=8), L(text, "k-tiny", wrap=True), spacing=8, cls="k-lvl")
            if key == lv:
                c.add_css_class("on")
                c.get_first_child().append(L("now", "k-now"))
            if self._changed("auto_level") and key == lv:
                c.add_css_class("dirty")
            if self._here("auto_level") and key == lv:
                c.add_css_class("kcur")
            click(c, lambda key=key: self._put("auto_level", key) if self.editing else self._ro_hint())
            cards.append(c)
        flow = H(spacing=6)
        steps = [("write", "Writes", "from an idea, both versions")]
        if lv == "ask":
            steps.append(("ask", "Waits for you", "you approve it"))
        if lv != "off":
            steps.append(("calendar", "Schedules", "the next free slot"))
        if lv == "veto":
            steps.append(("bell", "Tells you", f"{self._val('notice_hours')} h before; skip or let it go"))
        steps.append(("full", "Posts", "through your browser") if lv != "off" else ("off", "Nothing happens", "ideas still collect"))
        for n, (ic, t, sub) in enumerate(steps):
            if n:
                flow.append(L("→", "k-tiny"))
            flow.append(V(icon(ic, 15, "peach"), L(t, "k-rowt"), L(sub, "k-tiny"), spacing=2, cls="k-fstep"))
        on = self._val("auto_on") == "1"
        auto = ui.switch(on, lambda st: self._put("auto_on", "1" if st else "0") if self.editing else None)
        auto.set_sensitive(self.editing)
        return [cards, V(L(f"HOW A POST GOES OUT AT {lv.upper()}", "k-sech"), flow, spacing=8, cls="k-scard"),
                self._glass(self._row("auto_on", "Daily run", "harvest ideas, read reach and write the best idea, each morning at 10:30",
                                      auto),
                            self._row("notice_hours", "Notice before a post", "so you can skip it", self._stepper("notice_hours", "h", 1, 1, 48)),
                            self._row("late_grace_hours", "A missed slot moves on", "if the laptop slept through it by more than",
                                      self._stepper("late_grace_hours", "h", 1, 1, 12)))]

    def _s_schedule(self):
        days = [d.strip() for d in self._val("days").split(",") if d.strip()]
        chips = H(spacing=5)
        for i, (d, letter) in enumerate(zip(slots.DAYS, "MTWTFSS")):
            c = L(letter, "k-dchip", xalign=0.5)
            if d in days:
                c.add_css_class("on")
            self._sub_cls(c, "days", i)
            click(c, lambda d=d: self._toggle_set("days", d) if self.editing else self._ro_hint())
            chips.append(c)
        week = Gtk.Grid(column_spacing=6, column_homogeneous=True)
        for n, (d, name) in enumerate(zip(slots.DAYS, ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))):
            col = V(L(name, "k-rowt"), spacing=4, cls="k-wkd")
            if d in days:
                col.add_css_class("on")
                col.append(L(f"in {self._val('slot.linkedin')}", "k-wkp", "li"))
                col.append(L(f"𝕏 {self._val('slot.x')}", "k-wkp", "x"))
            else:
                col.append(L("—", "k-tiny"))
            week.attach(col, n, 0, 1, 1)
        return [self._glass(self._row("days", "Posting days", "Kīrti posts only on these", chips),
                            self._row("per_week", "Posts a week", "per site, at most one a day", self._stepper("per_week", "per site", 1, 1, 7)),
                            self._row("slot.linkedin", H(L("in", "k-sm", "k-li", xalign=0.5), L("LinkedIn", "k-rowt"), spacing=8),
                                      "its usual best hour", self._chips("slot.linkedin", self.LI_SLOTS)),
                            self._row("slot.x", H(L("𝕏", "k-sm", "k-x", xalign=0.5), L("X", "k-rowt"), spacing=8), "its usual best hour",
                                      self._chips("slot.x", self.X_SLOTS))),
                V(L("YOUR WEEK", "k-sech"), week, L(f"Up to {self._val('per_week')} posts a week on each site, on {len(days)} days.",
                                                     "k-tiny"), spacing=8, cls="k-scard")]

    def _toggle_set(self, key, item):
        """Turn one item of a list setting on or off (days, tools off, kinds)."""
        cur = [x.strip() for x in self._val(key).split(",") if x.strip()]
        cur = [x for x in cur if x != item] if item in cur else [*cur, item]
        order = {"days": slots.DAYS, "net.categories": CATS}.get(key)
        self._put(key, ",".join(x for x in order if x in cur) if order else ",".join(sorted(cur)))

    def _s_writer(self):
        off = {t for t in self._val("tools_off").split(",") if t}
        tools = self._tools()
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        for n, t in enumerate(tools):
            _, lg = art.look(t)
            tile = H(logo(lg, 24) if lg else L("▣"), grow(L(t, "k-rowt")), icon("check", 14) if t not in off else L("off", "k-tiny"),
                     spacing=8, cls="k-tool")
            if t in off:
                tile.add_css_class("off")
            self._sub_cls(tile, "tools_off", n)
            click(tile, lambda t=t: self._toggle_set("tools_off", t) if self.editing else self._ro_hint())
            grid.attach(tile, n % 5, n // 5, 1, 1)
        voice = ui.button("voice.md", self._open_voice)
        card = V(H(L("TOOLS KĪRTI POSTS ABOUT", "k-sech"), grow(L("")),
                   L(f"public repos only · {len(tools) - len(off & set(tools))} on", "k-tiny")), grid, spacing=8, cls="k-scard")
        if self._here("tools_off"):
            card.add_css_class("cur")
            self._cursor_w = card
        return [self._glass(self._row("write_min_score", "Writes ideas scoring at least", "releases score highest, then features and lessons",
                                      self._stepper("write_min_score", "", 5, 0, 100)),
                            self._row("tool_gap_days", "Between two posts about one tool", "so every tool gets its turn",
                                      self._stepper("tool_gap_days", "days", 1, 0, 60)),
                            self._row("harvest_days", "A new repo: look back", "the first time Kīrti reads it",
                                      self._stepper("harvest_days", "days", 1, 1, 60)),
                            self._row("voice", "Your voice", "how you write; the writer follows it (Enter opens it)", voice)),
                card]

    def _open_voice(self):
        self._open((slots.paths.config_dir() / "voice.md").as_uri())

    def _open_private(self):
        self._open((slots.paths.config_dir() / "private.txt").as_uri())

    def _s_network(self):
        rows = [self._row(f"net.{key}", a, b, self._stepper(f"net.{key}", unit, *rng)) for key, a, b, unit, rng in (
            ("linkedin_per_day", "LinkedIn requests a day", "a safe pace", "a day", (1, 1, 40)),
            ("linkedin_per_week", "LinkedIn requests a week", "LinkedIn warns near 100", "a week", (5, 5, 100)),
            ("linkedin_per_run", "LinkedIn requests a run", "one sitting of the network skill", "a run", (1, 1, 40)),
            ("x_per_day", "X follows a day", "", "a day", (1, 1, 60)),
            ("notes_per_month", "Notes a month", "your plan's personalised invitations", "a month", (1, 0, 30)),
            ("min_score", "Reach people scoring at least", "how well they fit your direction", "", (5, 0, 100)))]
        cats = [c for c in self._val("net.categories").split(",") if c]
        kinds = H(spacing=8)
        kinds.set_homogeneous(True)
        for i, c in enumerate(CATS):
            t = V(icon(c, 18, "text" if c in cats else "mute"), L(CAT_NAME[c], "k-rowt", xalign=0.5), spacing=6, cls="k-kind")
            if c not in cats:
                t.add_css_class("off")
            self._sub_cls(t, "net.categories", i)
            click(t, lambda c=c: self._toggle_set("net.categories", c) if self.editing else self._ro_hint())
            kinds.append(t)
        who = V(L("WHO TO REACH", "k-sech"), kinds, spacing=8, cls="k-scard")
        if self._changed("net.categories"):
            who.add_css_class("dirty")
        if self._here("net.categories"):
            who.add_css_class("cur")
            self._cursor_w = who
        tags = H(spacing=6)
        for x in (self.data["net"].get("interests") or [])[:8]:
            tags.append(L(x, "k-ichip"))
        open_cfg = ui.button("Open network.toml", lambda: self._open(NETWORK_TOML.as_uri()))
        return [self._glass(*rows), who,
                V(L("YOUR DIRECTION", "k-sech"), tags,
                  H(L("Shared with the network skill: it reads these limits on its next run.", "k-tiny"), grow(L("")), open_cfg),
                  spacing=8, cls="k-scard")]

    def _s_privacy(self):
        return [V(H(icon("lock", 22, "peach"), V(L("Private words", "k-rowt"), L(
            "A post or idea that names any of them is held for you, whatever the automation level. They're never shown "
            "on screen and never put in a repo.", "k-tiny", wrap=True), spacing=2), spacing=14),
            self._row("private", "Your list and git's private patterns", "~/.config/kirti/private.txt · ~/.config/git/private-patterns",
                      H(self._ro(f"{self.data['private']} words"), ui.button("Open", self._open_private), spacing=8)),
            self._row(None, "Work lessons", "Kīrti never writes about work: you do", H(icon("check", 14), self._ro("always"), spacing=6)),
            spacing=8, cls="k-scard")]

    def _s_accounts(self):
        h = self.data["settings"].get("x_handle") or "unset"

        def acc(sm, cls_, name, who):
            return H(L(sm, "k-sm", "big", cls_, xalign=0.5), grow(V(L(name, "k-rowt"), L(who, "k-tiny"), spacing=0)),
                     H(icon("check", 15), L("through your browser", "k-ok"), spacing=6), spacing=14, cls="k-acc")
        return [V(acc("in", "k-li", "LinkedIn", "your profile · posts, reach, outreach"),
                  acc("𝕏", "k-x", "X", f"@{h} · posts, reach, follows (posting by hand for now)"),
                  acc("◇", "k-sut", "sutradhar", "Kīrti works in your own browser: no passwords, no API keys"),
                  spacing=0, cls="k-scard"),
                H(icon("info", 15, "sub"), L("Signing in happens in your browser. Kīrti never sees or keeps a password.", "k-tiny"),
                  spacing=10, cls="k-note-gray")]

    def _s_about(self):
        try:
            info = tomllib.loads((ROOT / "site.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError):
            info = {}
        from . import __version__
        return [H(logo(ROOT / "assets" / "logo.svg", 84), V(L(info.get("shloka", ""), "k-verse", wrap=True),
                                                             L(info.get("shloka_meaning", ""), "k-tiny", wrap=True),
                                                             L(info.get("shloka_source", ""), "k-tiny"), spacing=6), spacing=20,
                  cls="k-scard"),
                self._glass(self._row(None, "Version", "", self._ro(__version__)),
                            self._row(None, "Website", "", self._ro("kirti.theyashsawarkar.dev")),
                            self._row(None, "Store", "", self._ro("~/.local/share/kirti/kirti.db")))]

    def _sec(self, n):
        self.cur["Settings"] = max(0, min(len(self.SECTIONS) - 1, n))
        self.fcur = self.fsub = 0
        self._rebuild()

    def _ro_hint(self):
        self.set_status("Read-only: press Enter (or Edit) to change settings", clear_after=4)

    def _hints_changed(self):
        if self.panel and hasattr(self.panel, "refresh_hints"):
            self.panel.refresh_hints()

    def _edit(self):
        self.editing, self.draft, self.fcur, self.fsub = True, {}, 0, 0
        self._rebuild()
        self._hints_changed()

    def _discard(self):
        n = sum(1 for key in self.draft if self._changed(key))
        self.editing, self.draft = False, {}
        if n:
            self.set_status(f"Discarded {n} change{'s' if n != 1 else ''}", clear_after=3)
        self._rebuild()
        self._hints_changed()

    # ── keyboard while editing: j / k field, h / l change, Enter toggles
    def _field_move(self, d):
        f = self._fields()
        if f:
            self.fcur, self.fsub = max(0, min(len(f) - 1, self.fcur + d)), 0
            self._rebuild()

    def _field_change(self, d):
        f = self._fields()
        if not f:
            return
        key, kind, args = f[min(self.fcur, len(f) - 1)]
        if kind == "step":
            step, lo, hi = args
            self._put(key, max(lo, min(hi, int(float(self._val(key) or 0)) + d * step)))
        elif kind == "choice":
            v = self._val(key)
            i = args.index(v) if v in args else 0
            self._put(key, args[max(0, min(len(args) - 1, i + d))])
        elif kind == "toggle":
            self._put(key, "1" if d > 0 else "0")
        elif kind == "set" and args:
            self.fsub = max(0, min(len(args) - 1, self.fsub + d))
            self._rebuild()

    def _field_enter(self):
        f = self._fields()
        if not f:
            return
        key, kind, args = f[min(self.fcur, len(f) - 1)]
        if kind == "toggle":
            self._put(key, "0" if self._val(key) == "1" else "1")
        elif kind == "set" and args:
            self._toggle_set(key, args[min(self.fsub, len(args) - 1)])
        elif kind == "open":
            {"voice": self._open_voice, "private": self._open_private}[key]()
        elif kind == "choice":
            self._field_change(1)

    def _save(self):
        changes = [(key, v) for key, v in self.draft.items() if self._changed(key)]
        self.editing, self.draft = False, {}
        self._hints_changed()
        if not changes:
            self.set_status("Nothing changed", clear_after=3)
            self._rebuild()
            return

        def work():
            bad = []
            for key, v in changes:
                if key == "auto_on":
                    cmd = kirti("auto", "--install" if v == "1" else "--uninstall")
                elif key.startswith("net."):
                    cmd = kirti("net-set", key[4:], v)
                else:
                    cmd = kirti("set", key, v)
                r = subprocess.run(cmd, capture_output=True, text=True, check=False)
                if r.returncode:
                    bad.append(f"{key}: {(r.stderr or r.stdout).strip().splitlines()[-1:] or ['failed']}")
            return len(changes), bad

        def done(r):
            if isinstance(r, Exception):
                self.set_status(f"Couldn't save: {r}", "bad")
            elif r[1]:
                self.set_status("Not saved: " + "; ".join(r[1]), "bad")
            else:
                self.set_status(f"Saved {r[0]} change{'s' if r[0] != 1 else ''}", "ok", clear_after=4)
            self.reload()
        self.background(work, done)

    # ═════════ sheets, filters, cursor
    def _sheet(self):
        if not self.sheet or not self.data:
            return None
        kind, ref = self.sheet
        if kind == "story":
            s = next((s for s in self.data["stories"] if s.id == ref), None)
            return self._story_sheet(s) if s else None
        if kind == "person":
            p = next((p for p in self.data["people"] if p["key"] == ref), None)
            return self._person_sheet(p) if p else None
        if kind == "idea":
            i = next((i for i in self.data["ideas"] if i["id"] == ref), None)
            return self._idea_sheet(i) if i else None
        if kind == "add":
            return self._add_sheet()
        return None

    def _filter(self, tab, key):
        self.filt[tab], self.cur[tab] = key, 0
        self._rebuild()

    def _kind(self, tab, key):
        self.kindf[tab], self.cur[tab] = key, 0
        self._rebuild()

    def _items(self, tab=None):
        tab = tab or self.tab
        return {"Posts": self._post_list, "Network": self._net_list, "Ideas": self._idea_list}.get(tab, list)()

    def _open_item(self, tab, i):
        self.cur[tab] = i
        items = self._items(tab)
        if not items:
            return
        it = items[i]
        self.sheet = {"Posts": ("story", getattr(it, "id", None)), "Network": ("person", it.get("key") if isinstance(it, dict) else None),
                      "Ideas": ("idea", it.get("id") if isinstance(it, dict) else None)}[tab]
        if tab == "Posts":
            self.site, self.scope = ("linkedin" if "linkedin" in it.v else "x"), "this"
        self._rebuild()

    def _current(self):
        items = self._items()
        if self.sheet and self.sheet[0] == "story":
            return next((s for s in self.data["stories"] if s.id == self.sheet[1]), None)
        i = self.cur.get(self.tab, 0)
        return items[i] if 0 <= i < len(items) else None

    # ───────── vim keys (kirti/vim.py): Vyom calls v_<verb>(count, arg)
    def keys(self, tab):
        return vim.keys(tab)

    def editables(self):
        return [w for w in (self._entry, self._add_box) if w is not None]

    def insert_target(self):
        return self._add_box or self._entry

    def tab_hints(self):
        if self.sheet and self.sheet[0] == "story":
            return [Hint("Tab", "LinkedIn / X"), Hint("b", "this / both"), Hint("Space p", "act"), Hint("Esc", "close")]
        if self.sheet:
            return [Hint("j k", "next"), Hint("o", "open"), Hint("Esc", "close")]
        return {"Home": [Hint("h j k l", "tile"), Hint("Enter", "open it"), Hint("[ ]", "month")],
                "Posts": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("f", "filter"), Hint("/", "search"), Hint("s", "sort")],
                "Network": [Hint("h l", "column"), Hint("j k", "person"), Hint("Enter", "open"), Hint("f", "kind"), Hint("/", "search"),
                            Hint("s", "sort"), Hint("Space r", "outreach")],
                "Ideas": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("Space p w", "write"), Hint("Space a i", "add")],
                "Settings": ([Hint("j k", "field"), Hint("h l", "change"), Hint("Enter", "toggle"), Hint("[ ]", "section"),
                              Hint("Ctrl+S", "save"), Hint("Esc", "discard")] if self.editing else
                             [Hint("j k", "section"), Hint("Enter", "edit")])
                }.get(self.tab, [])

    def key(self, name, row, mods):
        """Keys Kīrti takes before Vyom's: a sheet's Tab / b / Esc, Settings' Ctrl+S, the add box's Enter."""
        if self.data is None:
            return False
        if self.sheet and self.sheet[0] == "add":
            if name == "Escape":
                self.sheet = None
                self.set_vim_mode("normal")
                self._rebuild()
                return True
            if name in ("Return", "KP_Enter") and "shift" not in mods:
                self._save_idea()
                return True
            return False
        if self.tab == "Settings" and self.editing:
            if name == "s" and "ctrl" in mods:
                self._save()
                return True
            if name == "Escape":
                self._discard()
                return True
        if self.sheet and self.sheet[0] == "story" and not mods - {"shift"}:
            if name in ("Tab", "ISO_Left_Tab", "v"):
                s = self._current()
                if s and len(s.v) > 1:
                    self.site = "x" if self.site == "linkedin" else "linkedin"
                    self._rebuild()
                return True
            if name == "b":
                self.scope = "both" if self.scope == "this" else "this"
                self._rebuild()
                return True
        if self.sheet and name == "Escape":
            self._close_sheet()
            return True
        if self.tab == "Home" and name in ("bracketleft", "bracketright") and not mods:
            self._months(-1 if name == "bracketleft" else 1)
            return True
        if self.tab == "Settings" and name in ("bracketleft", "bracketright") and not mods:
            self._sec(self.cur["Settings"] + (-1 if name == "bracketleft" else 1))
            return True
        return False

    def escape(self):
        if self.sheet:
            self._close_sheet()
            return True
        return False

    def _cols(self):
        return {"Posts": 3, "Network": 1, "Ideas": 4}.get(self.tab, 1)

    def _home_move(self, arg, n):
        rows = {}
        for r, c, _fn in self._doors:
            rows[r] = max(rows.get(r, 0), c + 1)
        if not rows:
            return
        r, c = self.hcur
        if arg in ("+r", "-r"):
            c = max(0, min(rows.get(r, 1) - 1, c + (n if arg == "+r" else -n)))
        elif arg in ("first", "last"):
            r, c = (0, 0) if arg == "first" else (max(rows), 0)
        else:
            nr = max(0, min(max(rows), r + (n if arg.startswith("+") else -n)))
            if nr != r:   # land in the same part of the next row
                c = round(c / max(1, rows[r] - 1) * (rows[nr] - 1)) if rows[r] > 1 else 0
                r = nr
        self.hcur = (r, c)
        self._rebuild()

    def v_pick(self, n, arg):
        if self.data is None:
            return
        n = max(1, n or 1)
        if self.tab == "Home":
            self._home_move(arg, n)
            return
        if self.tab == "Network" and arg in ("+r", "-r") and not self.sheet:
            cols = len(self._columns())
            self.ncol, self.cur["Network"] = max(0, min(cols - 1, self.ncol + (n if arg == "+r" else -n))), 0
            self._rebuild()
            return
        if self.tab == "Settings":
            if self.editing:
                if arg in ("+r", "-r"):
                    self._field_change(n if arg == "+r" else -n)
                else:
                    f = len(self._fields())
                    self._field_move({"first": -f, "last": f, "+1": n, "-1": -n, "+5": 3, "-5": -3}[arg])
            else:
                last = len(self.SECTIONS) - 1
                self._sec({"first": 0, "last": last}.get(arg, self.cur["Settings"] + (n if arg.startswith("+") else -n)))
            return
        items = self._items()
        if not items:
            return
        cols, i = self._cols(), self.cur[self.tab]
        if arg == "first":
            i = 0
        elif arg == "last":
            i = len(items) - 1
        else:
            step = {"+1": cols, "-1": -cols, "+r": 1, "-r": -1, "+5": cols * 2, "-5": -cols * 2}[arg]
            i = max(0, min(len(items) - 1, i + step * n))
        self.cur[self.tab] = i
        if self.sheet:
            self._open_item(self.tab, i)
        else:
            self._rebuild()

    def v_enter(self, _n, _a):
        if self.tab == "Home":
            door = next((fn for r, c, fn in self._doors if (r, c) == self.hcur), None)
            if door:
                door()
            return
        if self.tab == "Settings":
            self._field_enter() if self.editing else self._edit()
            return
        if not self.sheet:
            self._open_item(self.tab, self.cur.get(self.tab, 0))

    def v_open(self, _n, _a):
        it = self._current()
        if isinstance(it, Story):
            for p in self._targets(it):
                self._open(p["url"])
            if not any(p["url"] for p in self._targets(it)):
                self.set_status("No link yet: it isn't posted", clear_after=3)
        elif isinstance(it, dict) and "profile" in it:
            self._open(it["profile"])

    def v_copy(self, _n, what):
        it = self._current()
        if not isinstance(it, Story):
            return
        p = it.v.get(self.site) or next(iter(it.v.values()))
        text = p["text"] if what == "text" else p["url"]
        if text:
            Gdk.Display.get_default().get_clipboard().set(text)
            self.set_status("Copied", "ok", clear_after=3)
        else:
            self.set_status(f"No link yet: {SN[p['site']]} isn't posted", clear_after=3)

    def v_find(self, _n, _a):
        if self._entry is not None:
            self.set_vim_mode("insert")

    def v_filter(self, _n, _a):
        if self.tab == "Network":   # f: the next kind
            keys = ["all", *CATS]
            self._kind("Network", keys[(keys.index(self.kindf["Network"]) + 1) % len(keys)])
            return
        opts = {"Posts": self.POST_FILTERS, "Ideas": self.IDEA_FILTERS}.get(self.tab)
        if opts:
            keys = [o[0] for o in opts]
            self._filter(self.tab, keys[(keys.index(self.filt[self.tab]) + 1) % len(keys)])

    def v_month(self, _n, arg):
        self._months(int(arg))

    def v_post(self, _n, what):
        s = self._current()
        if not isinstance(s, Story):
            self.set_status("Open a post first (Posts, Enter)", "bad", clear_after=3)
            return
        if not self.sheet:
            self.site = "linkedin" if "linkedin" in s.v else "x"
        tg = self._targets(s)
        ids = [p["id"] for p in tg]
        names = " and ".join(SN[p["site"]] for p in tg)
        if what == "approve":
            ok = [p["id"] for p in tg if p["state"] in ("draft", "held", "failed")]
            if ok:
                self._do("approve", *ok)
        elif what == "move":
            for p in tg:
                if p["state"] == "scheduled" and p["scheduler"] == "kirti":
                    self._do("move", p["id"], "--at", "next")
        elif what == "now":
            ok = [p for p in tg if p["state"] == "scheduled" and (p["site"] != "x" or X_POSTS)]
            if ok:
                self.confirm(f"Post {' and '.join(SN[p['site']] for p in ok)} now?",
                             lambda: [self._do("publish", p["id"], "--force") for p in ok])
            elif any(p["site"] == "x" for p in tg):
                self.v_post(1, "byhand")
        elif what == "byhand":
            p = next((p for p in tg if p["site"] == "x"), None)
            if p:
                Gdk.Display.get_default().get_clipboard().set(p["text"])
                self._open("https://x.com/compose/post")
                self.set_status("X's text is copied: paste it in X and post, then press Mark posted", "ok", clear_after=8)
        elif what == "posted":
            for p in tg:
                if p["state"] in ("scheduled", "failed", "draft", "held"):
                    self._do("mark-posted", p["id"])
        elif what == "skip":
            self.confirm(f"Skip {names}? {'Neither will' if len(ids) > 1 else 'It won’t'} go out.", lambda: self._do("skip", *ids))
        elif what == "restore":
            for p in tg:
                if p["state"] == "skipped":
                    self._do("move", p["id"], "--at", "draft")
        elif what == "edit":
            self.set_status(f"Edit with: kirti show {ids[0]} (an editor view is next)", clear_after=6)

    def v_scope(self, _n, _a):
        self.scope = "both" if self.scope == "this" else "this"
        self._rebuild()

    def v_write(self, _n, _a):
        it = self._current() if self.tab == "Ideas" else None
        if self.sheet and self.sheet[0] == "idea":
            it = next((i for i in self.data["ideas"] if i["id"] == self.sheet[1]), it)
        if not isinstance(it, dict) or "title" not in it:
            self.set_status("Pick an idea first (Ideas)", "bad", clear_after=3)
            return
        if it["kind"] == "work":
            self.set_status("A work lesson is yours to write (kirti add)", "bad", clear_after=4)
            return
        self.writing = it["id"]
        self._rebuild()

        def done(r):
            self.writing = None
            if not isinstance(r, Exception) and r.returncode == 0:
                self.sheet = None
        self._do("write", it["id"], then=done)

    def v_idea(self, _n, what):
        it = self._current() if self.tab == "Ideas" else None
        if self.sheet and self.sheet[0] == "idea":
            it = next((i for i in self.data["ideas"] if i["id"] == self.sheet[1]), it)
        if isinstance(it, dict) and "title" in it:
            self._idea_do(what, it["id"])

    def v_add_idea(self, _n, _a):
        if self.panel and self.tab != "Ideas":
            self.panel.select_tab("Ideas")
        self.sheet = ("add", None)
        self._rebuild()

    def v_go(self, _n, tab):
        if self.panel:
            self.panel.select_tab(tab)

    def v_edit(self, _n, _a):
        if self.tab != "Settings":
            self.v_go(1, "Settings")
        self._edit() if not self.editing else self._save()
