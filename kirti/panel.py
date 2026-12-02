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
import shlex
import subprocess
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path

from gi.repository import Gdk, GLib, Gtk, Pango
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
NETWORK_TOML = Path.home() / ".config" / "vishvakarma" / "network.toml"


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
    icon = "\U000f00e6"     # nf-md-bullhorn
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
        self.sel_day = None
        self.sheet = None          # ("story", id) | ("person", key) | ("idea", id) | ("add", None)
        self.site = "linkedin"     # the version a story sheet shows
        self.scope = "this"        # act on this version or "both"
        self.editing = False
        self.draft = {}
        self.writing = None
        self._entry = self._idea_box = self._add_box = None
        self._cursor_w = None
        self._css = None

    # ───────── lifecycle
    def opened(self, args):
        super().opened(args)
        if args and args[0] in dict(self.tabs):
            self.tab = args[0]
        self.sheet, self.editing = None, False
        self.reload()

    def tab_changed(self, key):
        self.sheet = None
        self._rebuild()

    def reload(self):
        self.background(self._load, self._loaded)

    def _load(self):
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

    # ═════════ HOME
    def _home(self):
        stories, posts = self.data["stories"], self.data["posts"]
        now = datetime.now()
        d30, d60 = now - timedelta(days=30), now - timedelta(days=60)
        out = [p for p in posts if p["state"] == "posted" and p["posted_at"]]
        recent = [p for p in out if dt(p["posted_at"]) >= d30]
        before = [p for p in out if d60 <= dt(p["posted_at"]) < d30]
        reach = sum(metrics(p).get("views", 0) for p in recent)
        prev = sum(metrics(p).get("views", 0) for p in before)
        inter = sum(metrics(p).get("likes", 0) + metrics(p).get("comments", 0) + metrics(p).get("reposts", 0)
                    for p in recent)
        m0 = now.replace(day=1, hour=0, minute=0)
        this_month = [p for p in posts if p["state"] in ("posted", "scheduled") and
                      (p["posted_at"] or p["slot"]) and dt(p["posted_at"] or p["slot"]) >= m0]
        people = self.data["people"]
        acc = [p for p in people if p["status"] in ("accepted", "hello")]
        acc_m = [p for p in acc if p["last_ts"] and dt(p["last_ts"]) >= m0]
        req = [p for p in people if p["action"] == "connect" and p["status"] not in ("skipped", "already")]

        def tile(label, value, note, tone=""):
            return grow(V(L(label, "k-tiny"), L(value, "k-big"), L(note, "k-note", tone), spacing=0, cls="k-tile"))
        change = f"▲ {round((reach - prev) / prev * 100)}% vs the 30 before" if prev and reach >= prev else \
            f"▼ {round((prev - reach) / prev * 100)}% vs the 30 before" if prev else "the first 30 days tracked"
        nxt = min((s.next_at() for s in stories if s.next_at()), default=None)
        kpis = H(tile("Reach · last 30 days", k(reach), change, "up" if reach >= prev else "down"),
                 tile("Engagement", f"{inter / reach * 100:.1f}%" if reach else "—", f"{inter} reactions, comments, reposts"),
                 tile("Posts out · this month", f"{sum(1 for p in this_month if p['state'] == 'posted')} / {len(this_month)}",
                      f"next {in_h(nxt)}" if nxt else "nothing scheduled"),
                 tile("Network", f"+{len(acc_m)}", f"accepted this month · {round(len(acc) / len(req) * 100) if req else 0}%", "up"),
                 spacing=10)
        right = V(self._reach_card(out), self._best_card(stories), spacing=10)
        grow(right)
        cal = self._calendar(stories)
        grow(cal)
        row = H(cal, right, spacing=10)
        row.set_homogeneous(True)
        grow(row, True, True)
        return V(kpis, row, spacing=10)

    def _calendar(self, stories):
        m = self.month
        first = m - timedelta(days=m.weekday())
        days = {d.strip() for d in self.data["settings"]["days"].split(",")}
        by_day = {}
        for p in self.data["posts"]:
            when = p["slot"] or p["posted_at"]
            if when and p["state"] != "skipped":
                by_day.setdefault(when[:10], []).append(p)
        head = H(L(m.strftime("%B %Y"), "k-h"), spacing=8)
        legend = H(L("━", "k-li-t"), L("LinkedIn", "k-tiny"), L("━", "k-x-t"), L("X", "k-tiny"), spacing=4)
        legend.set_margin_start(8)
        head.append(grow(legend))
        for lab, d in (("‹", -1), ("Today", 0), ("›", 1)):
            head.append(ui.button(lab, lambda d=d: self._months(d)))
        grid = Gtk.Grid(column_spacing=5, row_spacing=5, column_homogeneous=True, row_homogeneous=True)
        grow(grid, True, True)
        dow = Gtk.Box(spacing=5, homogeneous=True)
        for n in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"):
            dow.append(L(n, "k-tiny", xalign=0.5))
        weeks = 6 if (first + timedelta(days=35)).month == m.month else 5
        for i in range(weeks * 7):
            d = first + timedelta(days=i)
            cell = V(L(d.day, "k-dnum"), spacing=2, cls="k-day")
            if slots.DAYS[d.weekday()] in days:
                cell.add_css_class("slot")
            if d.month != m.month:
                cell.add_css_class("other")
            if d == date.today():
                cell.add_css_class("today")
            if self.sel_day == d:
                cell.add_css_class("sel")
                self._cursor_w = cell
            for p in sorted(by_day.get(d.isoformat(), []), key=lambda p: p["site"])[:3]:
                st = vstate(p)
                tag = H(L("", "k-tagbar", f"k-{'li' if p['site'] == 'linkedin' else 'x'}-bg"),
                        L(p["tool"] or "work", "k-tagt", ellipsize=Pango.EllipsizeMode.END), spacing=4, cls="k-tag")
                if st in ("draft", "held"):
                    tag.add_css_class("dashed")
                if st == "posted":
                    tag.append(icon("posted", 10))
                elif st == "soon":
                    tag.append(icon("soon", 10))
                cell.append(tag)
            click(cell, lambda d=d: self._pick_day(d))
            grid.attach(cell, i % 7, i // 7, 1, 1)
        box = V(head, dow, grid, spacing=6, cls="k-glass")
        unslotted = [s for s in stories if s.needs_you() and not s.when()]
        if unslotted:
            row = H(L("Waiting for a slot:", "k-tiny"), spacing=6)
            for s in unslotted[:4]:
                chip = H(icon(s.state(), 12), L(s.tool, "k-tiny"), spacing=4, cls="k-chipbtn")
                click(chip, lambda s=s: self._goto_story(s.id))
                row.append(chip)
            box.append(row)
        if self.sel_day:
            GLib.idle_add(self._day_popover)
        return box

    def _day_popover(self):
        cell = self._cursor_w
        if cell is None or cell.get_root() is None or self.tab != "Home":
            return False
        d = self.sel_day
        posts = [p for p in self.data["posts"] if (p["slot"] or p["posted_at"] or "")[:10] == d.isoformat()
                 and p["state"] != "skipped"]
        pop = Gtk.Popover()
        pop.set_parent(cell)
        pop.set_autohide(True)
        pop.add_css_class("k-pop")
        box = V(L(d.strftime("%A %-d %B"), "k-h"), spacing=6)
        for p in posts:
            st = vstate(p)
            m = metrics(p)
            row = H(L(SG[p["site"]], "k-sm", f"k-{'li' if p['site'] == 'linkedin' else 'x'}", xalign=0.5),
                    grow(V(L(p["topic"][:48], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                           L(f"{(p['slot'] or p['posted_at'])[11:16]}" + (f" · {k(m['views'])} reach" if m.get("views") else ""),
                             "k-tiny"), spacing=0)), icon(st, 14), spacing=8, cls="k-poprow")
            click(row, lambda p=p: (pop.popdown(), self._goto_story(p["story"])))
            box.append(row)
        if not posts:
            slot_day = slots.DAYS[d.weekday()] in {x.strip() for x in self.data["settings"]["days"].split(",")}
            s = self.data["settings"]
            box.append(L(f"A free posting day: LinkedIn {s['slot.linkedin']}, X {s['slot.x']}." if slot_day
                         else "Not a posting day.", "k-tiny"))
        box.set_size_request(280, -1)
        pop.set_child(box)
        pop.connect("closed", lambda *_a: GLib.idle_add(pop.unparent))
        pop.popup()
        return False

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

    def _reach_card(self, out):
        days, series, marks = self._reach_series(out)
        chart = LineChart([(C["li"], [round(v) for v in series["linkedin"]]), (C["x"], [round(v) for v in series["x"]])],
                          labels=[d.strftime("%a %-d %b") for d in days], height=110, marks=marks, fmt=k)
        chart.names = ["LinkedIn", "X"]
        tot = {s: round(sum(series[s])) for s in SITES}
        head = H(L("Reach, last 30 days", "k-h"), spacing=8)
        head.append(grow(L("")))
        head.append(H(L("━", "k-li-t"), L(f"LinkedIn {k(tot['linkedin'])}", "k-tiny"),
                      L("━", "k-x-t"), L(f"X {k(tot['x'])}", "k-tiny"), spacing=4))
        axis = H(L(days[0].strftime("%-d %b"), "k-tiny"), grow(L("")), L(days[15].strftime("%-d %b"), "k-tiny", xalign=0.5),
                 grow(L("")), L("today", "k-tiny"), spacing=0)
        note = L("Dots: a post went out. Read from your own pages by the tracker (hover for each day).", "k-tiny")
        if not any(tot.values()):
            note = L("No readings yet: `kirti track` reads reach (the daily run does it each morning).", "k-tiny")
        return V(head, chart, axis, note, spacing=6, cls="k-glass")

    def _best_card(self, stories):
        best = sorted((s for s in stories if s.reach()), key=lambda s: -s.reach())[:3]
        box = V(H(L("Best posts", "k-h"), grow(L("")), L("by reach · click opens it", "k-tiny")), spacing=6, cls="k-glass")
        top = max((s.reach() for s in best), default=1)
        for s in best:
            bar = Gtk.ProgressBar(fraction=s.reach() / top, valign=Gtk.Align.CENTER)
            bar.add_css_class("k-bar")
            bar.set_size_request(110, -1)
            row = H(grow(V(L(s.topic, "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                           L(f"{s.tool} · {fmt_day(s.when())}", "k-tiny"), spacing=0)), bar,
                    L(k(s.reach()), "k-num"), spacing=10, cls="k-bestrow")
            click(row, lambda s=s: self._goto_story(s.id))
            box.append(row)
        if not best:
            box.append(L("Nothing measured yet. Posts show here once the tracker has read them.", "k-tiny"))
        grow(box, True, True)
        return box

    def _months(self, d):
        if d == 0:
            self.month, self.sel_day = date.today().replace(day=1), None
        else:
            y, mo = self.month.year + (self.month.month - 1 + d) // 12, (self.month.month - 1 + d) % 12 + 1
            self.month, self.sel_day = date(y, mo, 1), None
        self._rebuild()

    def _pick_day(self, d):
        self.sel_day = d
        if d.month != self.month.month:
            self.month = d.replace(day=1)
        self._rebuild()

    def _goto_story(self, sid):
        self.query["Posts"], self.filt["Posts"] = "", "all"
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

    def _post_list(self):
        q = self.query["Posts"]
        rank = {"failed": 0, "held": 1, "draft": 2, "soon": 3, "scheduled": 4, "posting": 4, "posted": 5, "skipped": 6}
        lst = [s for s in self.data["stories"] if self._post_ok(s, self.filt["Posts"])
               and words_match(" ".join([s.topic, s.tool] + [p["text"] for p in s.v.values()]), q)]

        def order(s):
            r, w = rank[s.state()], s.when()
            t = w.timestamp() if w else 0
            return (r, -t if r >= 5 else t, -s.id)
        return sorted(lst, key=order)

    def _posts(self):
        lst = self._post_list()
        self.cur["Posts"] = max(0, min(self.cur["Posts"], len(lst) - 1))
        segs = self._seg([(key, H(L(n), L(sum(1 for s in self.data["stories"] if self._post_ok(s, key)), "k-cnt"), spacing=4))
                          for key, n in self.POST_FILTERS], self.filt["Posts"], lambda key: self._filter("Posts", key))
        bar = H(segs, self._search("Posts", "Search posts: any words, any order  (/)"), spacing=8)
        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        for i, s in enumerate(lst):
            grid.attach(self._story_card(s, i), i % 3, i // 3, 1, 1)
        content = grid if lst else L(f"No posts match “{self.query['Posts']}”." if self.query["Posts"] else
                                     "No posts here yet.", "k-empty", xalign=0.5)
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
        if "scheduled" in st:
            acts.append((f"Post {who} now", lambda: self.v_post(1, "now"), "" if acts else "primary", "", "Space p n"))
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

    # ═════════ NETWORK
    NET_FILTERS = (("all", "Everyone"), ("hello", "Say hello"), ("accepted", "Accepted"), ("sent", "Waiting"), ("x", "On X"))

    def _hello_worthy(self, p):
        return p["status"] == "accepted" and p["category"] in ("founder", "recruiter")

    def _net_ok(self, p, f):
        if p["status"] in ("skipped", "withdrawn", "already") or p["action"] == "skip":
            return False
        ok = {"all": True, "hello": self._hello_worthy(p), "accepted": p["status"] in ("accepted", "hello"),
              "sent": p["status"] == "sent", "x": p["platform"] == "x"}[f]
        kf = self.kindf["Network"]
        return ok and (kf == "all" or p["category"] == kf)

    def _net_list(self):
        q = self.query["Network"]
        lst = [p for p in self.data["people"] if self._net_ok(p, self.filt["Network"])
               and words_match(f"{p['name']} {p['headline']} {p['company']} {p['why']}", q)]
        return sorted(lst, key=lambda p: (not self._hello_worthy(p), -(dt(p["last_ts"]).timestamp() if p["last_ts"] else 0),
                                          p["key"]))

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
        people = self.data["people"]
        lst = self._net_list()
        self.cur["Network"] = max(0, min(self.cur["Network"], len(lst) - 1))
        segs = self._seg([(key, H(L(n), L(sum(1 for p in people if self._net_ok(p, key)), "k-cnt"), spacing=4))
                          for key, n in self.NET_FILTERS], self.filt["Network"], lambda key: self._filter("Network", key))
        kinds = self._seg([("all", "All")] + [(c, icon(c, 15)) for c in CATS], self.kindf["Network"],
                          lambda key: self._kind("Network", key))
        bar = H(segs, kinds, self._search("Network", "Search people, companies, why  (/)"), spacing=8)
        lanes = H(self._run_lane(), self._hello_lane(), self._reply_lane(), spacing=10)
        lanes.set_homogeneous(True)
        lanes.set_size_request(-1, 196)
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
        for i, p in enumerate(lst):
            grid.attach(self._person_card(p, i), i % 3, i // 3, 1, 1)
        content = V(lanes, grid if lst else L("No one matches.", "k-empty", xalign=0.5), spacing=10)
        return V(bar, scroll(content), spacing=10)

    def _ring(self, value, cap, colour, label):
        r = ui.ring(min(1, value / cap) if cap else 0, colour, size=54, child=L(value, "k-ringn", xalign=0.5))
        return V(r, L(label, "k-tiny", xalign=0.5), spacing=4)

    def _run_lane(self):
        net = self.data["net"]
        lim = net.get("limits", {}) if isinstance(net.get("limits"), dict) else {}
        li_day, x_day, li_week = int(lim.get("linkedin_per_day", 20)), int(lim.get("x_per_day", 25)), int(lim.get("linkedin_per_week", 80))
        s = self.data["sent"]
        rings = H(self._ring(s["linkedin"], li_day, "blue", f"of {li_day} LinkedIn"),
                  self._ring(s["x"], x_day, "peach", f"of {x_day} X"),
                  self._ring(self.data["sent_week"], li_week, "gray", f"of {li_week} this week"), spacing=12)
        rings.set_halign(Gtk.Align.CENTER)
        return V(H(L("Today's outreach", "k-h"), spacing=6), rings,
                 L("The network skill runs it (ask Claude to grow your network); Kīrti keeps the ledger and the limits.",
                   "k-tiny", wrap=True), spacing=10, cls="k-lane")

    def _hello_lane(self):
        lst = [p for p in self.data["people"] if self._hello_worthy(p)]
        box = V(H(L("Say hello", "k-h"), L(f"{len(lst)} accepted, not messaged", "k-tiny"), spacing=8), spacing=6, cls="k-lane")
        for p in lst[:3]:
            row = H(self._avatar(p, 30), grow(V(L(p["name"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                                                L(p["why"] or p["headline"], "k-tiny", ellipsize=Pango.EllipsizeMode.END),
                                                spacing=0)), icon(p["category"] or "community", 14), spacing=8, cls="k-mini")
            click(row, lambda p=p: self._open_person(p["key"]))
            box.append(row)
        if not lst:
            box.append(L("No one waiting for a hello.", "k-tiny"))
        box.append(grow(L(""), False, True))
        box.append(L("You write it; Kīrti only reminds you.", "k-tiny"))
        return box

    def _reply_lane(self):
        rows = self._engage()
        box = V(H(L("Worth a reply on X", "k-h"), L(f"{len(rows)} posts", "k-tiny"), spacing=8), spacing=6, cls="k-lane")
        for r in rows[:2]:
            row = V(L(r.get("name", ""), "k-rowt"), L(r.get("text", "")[:120], "k-tiny", wrap=True, lines=2,
                                                       ellipsize=Pango.EllipsizeMode.END), spacing=2, cls="k-mini")
            click(row, lambda r=r: self._open(r.get("url")))
            box.append(row)
        if not rows:
            box.append(L("The next outreach run lists X posts where you could add something.", "k-tiny", wrap=True))
        return box

    def _engage(self):
        d = Path(self.data["net"].get("data_dir", "~/Documents/network")).expanduser()
        for f in (d / "engage.json", *sorted(d.glob("reports/*engage*.json"), reverse=True)):
            try:
                v = json.loads(f.read_text())
                return v if isinstance(v, list) else []
            except (OSError, json.JSONDecodeError):
                continue
        return []

    def _person_card(self, p, i):
        st = self._pstate(p)
        status = {"accepted": f"Accepted {ago(dt(p['last_ts']))}", "sent": f"Sent {ago(dt(p['first_ts']))}",
                  "followed": "Following", "hello": "Said hello", "withdrawn": "Withdrawn"}[st]
        right = H(icon("hello", 13), L("say hello", "k-hello"), spacing=4, cls="k-hellochip") if self._hello_worthy(p) \
            else L(f"fit {p['score']}", "k-tiny")
        card = V(H(self._avatar(p), grow(V(L(p["name"] or p["key"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                                          L(p["headline"], "k-tiny", ellipsize=Pango.EllipsizeMode.END), spacing=0)),
                   icon(p["category"] or "community", 16), spacing=10),
                 L(p["why"] or "—", "k-why", ellipsize=Pango.EllipsizeMode.END),
                 H(icon(st, 13), grow(L(status, "k-tiny")), right, spacing=6), spacing=8, cls="k-pcard")
        if self._hello_worthy(p):
            card.add_css_class("needs")
        if i == self.cur["Network"] and not self.sheet:
            card.add_css_class("cur")
            self._cursor_w = card
        click(card, lambda i=i: self._open_item("Network", i))
        return card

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
        return sorted(lst, key=lambda i: (-i["score"], i["created"]), reverse=False)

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
        bar = H(segs, kinds, self._search("Ideas", "Search ideas  (/)"), add, spacing=8)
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
            return
        self.sheet = None
        self.set_vim_mode("normal")
        self._do("idea", text, "--kind", "work")

    # ═════════ SETTINGS
    SECTIONS = (("Automation", "auto"), ("Schedule", "calendar"), ("Writer", "write"), ("Network", "network"),
                ("Privacy", "lock"), ("Accounts", "key"), ("About", "info"))
    KEYS = {"auto_level": 0,  # noqa: RUF012 (read-only: which section each setting is in)
            "notice_hours": 0, "late_grace_hours": 0, "days": 1, "per_week": 1, "slot.linkedin": 1,
            "slot.x": 1, "write_min_score": 2, "tool_gap_days": 2, "harvest_days": 2, "tools_off": 2}

    def _val(self, key):
        return self.draft.get(key, self.data["settings"].get(key, ""))

    def _changed(self, key):
        return key in self.draft and str(self.draft[key]) != str(self.data["settings"].get(key, ""))

    def _settings(self):
        sec = self.cur["Settings"]
        nav = V(spacing=3, cls="k-snav")
        for n, (name, ic) in enumerate(self.SECTIONS):
            item = H(icon(ic, 16, "ink" if n == sec else "sub"), grow(L(name)), spacing=10, cls="k-snavi")
            if any(self._changed(key) and s == n for key, s in self.KEYS.items()):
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
        top.append(grow(L("")))
        n = sum(1 for key in self.draft if self._changed(key))
        if self.editing:
            if n:
                top.append(L(f"{n} unsaved", "k-unsaved"))
            top.append(ui.button("Discard", self._discard, "", "", "Esc"))
            top.append(ui.button("Save", self._save, "primary", "", "Ctrl+S"))
        else:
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
        return r

    def _ro(self, text):
        return L(text, "k-ro")

    def _stepper(self, key, unit, step=1, lo=0, hi=999):
        v = int(float(self._val(key) or 0))
        if not self.editing:
            return self._ro(f"{v} {unit}".strip())
        return H(ui.button("−", lambda: self._put(key, max(lo, v - step))), L(v, "k-stepn", xalign=0.5), L(unit, "k-tiny"),
                 ui.button("+", lambda: self._put(key, min(hi, v + step))), spacing=6, cls="k-stepper")

    def _chips(self, key, opts):
        v = self._val(key)
        if not self.editing:
            return self._ro(v)
        return self._seg([(o, o) for o in opts], v, lambda o: self._put(key, o))

    def _put(self, key, value):
        self.draft[key] = str(value)
        self._rebuild()

    def _glass(self, *rows):
        return V(*rows, spacing=0, cls="k-scard")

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
        auto = ui.switch(self.data["auto_on"], lambda on: self._auto(on))
        auto.set_sensitive(self.editing)
        return [cards, V(L(f"HOW A POST GOES OUT AT {lv.upper()}", "k-sech"), flow, spacing=8, cls="k-scard"),
                self._glass(self._row(None, "Daily run", "harvest ideas, read reach and write the best idea, each morning at 10:30",
                                      auto),
                            self._row("notice_hours", "Notice before a post", "so you can skip it", self._stepper("notice_hours", "h", 1, 1, 48)),
                            self._row("late_grace_hours", "A missed slot moves on", "if the laptop slept through it by more than",
                                      self._stepper("late_grace_hours", "h", 1, 1, 12)))]

    def _s_schedule(self):
        days = [d.strip() for d in self._val("days").split(",") if d.strip()]
        chips = H(spacing=5)
        for d, letter in zip(slots.DAYS, "MTWTFSS"):
            c = L(letter, "k-dchip", xalign=0.5)
            if d in days:
                c.add_css_class("on")
            click(c, lambda d=d: self._toggle_day(d) if self.editing else self._ro_hint())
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
                                      "its usual best hour", self._chips("slot.linkedin", ("08:00", "09:00", "10:00", "12:30"))),
                            self._row("slot.x", H(L("𝕏", "k-sm", "k-x", xalign=0.5), L("X", "k-rowt"), spacing=8), "its usual best hour",
                                      self._chips("slot.x", ("12:00", "18:00", "20:00", "21:30")))),
                V(L("YOUR WEEK", "k-sech"), week, L(f"Up to {self._val('per_week')} posts a week on each site, on {len(days)} days.",
                                                     "k-tiny"), spacing=8, cls="k-scard")]

    def _toggle_day(self, d):
        days = [x.strip() for x in self._val("days").split(",") if x.strip()]
        days = [x for x in days if x != d] if d in days else days + [d]
        self._put("days", ",".join(x for x in slots.DAYS if x in days))

    def _s_writer(self):
        off = {t for t in self._val("tools_off").split(",") if t}
        tools = sorted({i["tool"] for i in self.data["ideas"] if i["tool"]} | {s.tool for s in self.data["stories"] if s.tool != "work"})
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        for n, t in enumerate(tools):
            _, lg = art.look(t)
            tile = H(logo(lg, 24) if lg else L("▣"), grow(L(t, "k-rowt")), icon("check", 14) if t not in off else L("off", "k-tiny"),
                     spacing=8, cls="k-tool")
            if t in off:
                tile.add_css_class("off")
            click(tile, lambda t=t: self._toggle_tool(t) if self.editing else self._ro_hint())
            grid.attach(tile, n % 5, n // 5, 1, 1)
        voice = ui.button("voice.md", lambda: self._open((slots.paths.config_dir() / "voice.md").as_uri()))
        return [self._glass(self._row("write_min_score", "Writes ideas scoring at least", "releases score highest, then features and lessons",
                                      self._stepper("write_min_score", "", 5, 0, 100)),
                            self._row("tool_gap_days", "Between two posts about one tool", "so every tool gets its turn",
                                      self._stepper("tool_gap_days", "days", 1, 0, 60)),
                            self._row("harvest_days", "A new repo: look back", "the first time Kīrti reads it",
                                      self._stepper("harvest_days", "days", 1, 1, 60)),
                            self._row(None, "Your voice", "how you write; the writer follows it", voice)),
                V(H(L("TOOLS KĪRTI POSTS ABOUT", "k-sech"), grow(L("")), L(f"public repos only · {len(tools) - len(off & set(tools))} on",
                                                                          "k-tiny")), grid, spacing=8, cls="k-scard")]

    def _toggle_tool(self, t):
        off = {x for x in self._val("tools_off").split(",") if x}
        off ^= {t}
        self._put("tools_off", ",".join(sorted(off)))

    def _s_network(self):
        net = self.data["net"]
        lim = net.get("limits", {}) if isinstance(net.get("limits"), dict) else {}
        cats = net.get("categories") or list(CATS)
        rows = [self._row(None, a, b, self._ro(str(lim.get(key, d)))) for key, a, b, d in
                (("linkedin_per_day", "LinkedIn requests a day", "a safe pace", 20), ("linkedin_per_week", "LinkedIn requests a week",
                                                                                     "LinkedIn warns near 100", 80),
                 ("x_per_day", "X follows a day", "", 25), ("notes_per_month", "Notes a month", "your plan's personalised invitations", 5))]
        kinds = H(spacing=8)
        kinds.set_homogeneous(True)
        for c in CATS:
            t = V(icon(c, 18, "text" if c in cats else "mute"), L(CAT_NAME[c], "k-rowt", xalign=0.5), spacing=6, cls="k-kind")
            if c not in cats:
                t.add_css_class("off")
            kinds.append(t)
        tags = H(spacing=6)
        for x in (net.get("interests") or [])[:8]:
            tags.append(L(x, "k-ichip"))
        open_cfg = ui.button("Open network.toml", lambda: self._open(NETWORK_TOML.as_uri()))
        return [self._glass(*rows), V(L("WHO TO REACH", "k-sech"), kinds, L("YOUR DIRECTION", "k-sech"), tags,
                                      H(L("These live in the network skill's settings.", "k-tiny"), grow(L("")), open_cfg),
                                      spacing=8, cls="k-scard")]

    def _s_privacy(self):
        return [V(H(icon("lock", 22, "peach"), V(L("Private words", "k-rowt"), L(
            "A post or idea that names any of them is held for you, whatever the automation level. They're never shown "
            "on screen and never put in a repo.", "k-tiny", wrap=True), spacing=2), spacing=14),
            self._row(None, "Your list and git's private patterns", "~/.config/kirti/private.txt · ~/.config/git/private-patterns",
                      H(self._ro(f"{self.data['private']} words"),
                        ui.button("Open", lambda: self._open((slots.paths.config_dir() / "private.txt").as_uri())), spacing=8)),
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
        self._rebuild()

    def _ro_hint(self):
        self.set_status("Read-only: press Enter (or Edit) to change settings", clear_after=4)

    def _edit(self):
        self.editing, self.draft = True, {}
        self._rebuild()

    def _discard(self):
        self.editing, self.draft = False, {}
        self._rebuild()

    def _save(self):
        changes = [(key, v) for key, v in self.draft.items() if self._changed(key)]
        self.editing, self.draft = False, {}
        if not changes:
            self.set_status("Nothing changed", clear_after=3)
            self._rebuild()
            return

        def work():
            for key, v in changes:
                subprocess.run(kirti("set", key, v), capture_output=True, check=False)
            return len(changes)
        self.background(work, lambda n: (self.set_status(f"Saved {n} change{'s' if n != 1 else ''}", "ok", clear_after=4),
                                         self.reload()))

    def _auto(self, on):
        if self.editing:
            self._do("auto", "--install" if on else "--uninstall")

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
        return {"Home": [Hint("[ ]", "month"), Hint("h j k l", "day"), Hint("Enter", "its posts"), Hint("Space g p", "posts")],
                "Posts": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("f", "filter"), Hint("/", "search")],
                "Network": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("f", "filter"), Hint("/", "search")],
                "Ideas": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("Space p w", "write"), Hint("Space a i", "add")],
                "Settings": [Hint("j k", "section"), Hint("Enter", "edit"), Hint("Ctrl+S", "save"), Hint("Esc", "discard")]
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
        return False

    def escape(self):
        if self.sheet:
            self._close_sheet()
            return True
        if self.tab == "Home" and self.sel_day:
            self.sel_day = None
            self._rebuild()
            return True
        return False

    def _cols(self):
        return {"Posts": 3, "Network": 3, "Ideas": 4}.get(self.tab, 1)

    def v_pick(self, n, arg):
        if self.data is None:
            return
        n = max(1, n or 1)
        if self.tab == "Home":
            d = self.sel_day or date.today()
            step = {"+1": 7, "-1": -7, "+r": 1, "-r": -1, "+5": 7, "-5": -7}.get(arg, 0)
            self._pick_day(d + timedelta(days=step * n)) if step else self._pick_day(date.today())
            return
        if self.tab == "Settings":
            self._sec(self.cur["Settings"] + (1 if arg.startswith("+") else -1) * n)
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
            if self.sel_day:
                p = next((p for p in self.data["posts"] if (p["slot"] or p["posted_at"] or "")[:10] == self.sel_day.isoformat()), None)
                if p:
                    self._goto_story(p["story"])
            return
        if self.tab == "Settings":
            if not self.editing:
                self._edit()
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

    def v_find(self, _n, _a):
        if self._entry is not None:
            self.set_vim_mode("insert")

    def v_filter(self, _n, _a):
        opts = {"Posts": self.POST_FILTERS, "Network": self.NET_FILTERS, "Ideas": self.IDEA_FILTERS}.get(self.tab)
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
            ok = [p for p in tg if p["state"] == "scheduled"]
            if ok:
                self.confirm(f"Post {names} now?", lambda: [self._do("publish", p["id"], "--force") for p in ok])
        elif what == "skip":
            self.confirm(f"Skip {names}? {'Neither' if len(ids) > 1 else 'It'} will go out.", lambda: self._do("skip", *ids))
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
