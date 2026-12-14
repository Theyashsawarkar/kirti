"""Kīrti's Vyom window (designs: ~/Documents/mockups/kirti-*.html, local):

- Home: a dashboard of numbers, each one a door to the screen it counts
  (reach, engagement, what needs you, requests, accept rate, hellos), the
  reach chart, the month's calendar, the network funnel, the best posts.
- Posts: one cover per story (a story is a post's LinkedIn + X versions);
  a sheet shows a version as its site does; act on one version or both.
- Network: a pipeline board, Waiting → Accepted → Say hello → Said hello.
- Ideas: cards with a sheet (the facts, what it becomes, Write).
- Settings: read-only until Enter; Ctrl+S saves, Esc discards.

What it shows comes from kirti/model.py (no GTK, tested); its keys from
kirti/vim.py. It reads the store in a thread; every change goes through the
`kirti` command, so the window, the timers and agents always agree.
"""
import json
import logging
import shlex
import subprocess
import time
import tomllib
from datetime import date, timedelta
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk, Pango
from vyom import Hint, ui
from vyom import Plugin as Base

from . import art, db, netcfg, paths, privacy, slots, vim
from . import model as M
from .chart import LineChart, PairBars, SplitBar
from .icons import WORD, C, icon, logo
from .model import (
    CAT_NAME,
    CATS,
    KIND_NAME,
    SITES,
    SN,
    Story,
    ago,
    dt,
    fmt_when,
    k,
    metrics,
    vstate,
)

log = logging.getLogger("vyom.kirti")
ROOT = Path(__file__).resolve().parent.parent
SG = {"linkedin": "in", "x": "𝕏"}
X_POSTS = not M.x_by_hand()   # X goes out on its own unless KIRTI_X_ENABLED=0


# ───────── small helpers
def L(text, *cls, **kw):
    kw.setdefault("xalign", 0)
    return ui.label(str(text), *[c for c in cls if c], **kw)


def W(text, *cls, chars=60, **kw):
    """A label that wraps: it never asks for more than `chars` of width."""
    kw.setdefault("xalign", 0)
    return ui.label(str(text), *[c for c in cls if c], wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                    max_width_chars=chars, **kw)


def H(*kids, spacing=8, cls=None):
    return ui.hbox(*kids, spacing=spacing, cls=cls)


def V(*kids, spacing=8, cls=None):
    return ui.vbox(*kids, spacing=spacing, cls=cls)


def grow(w, h=True, v=False):
    w.set_hexpand(h)
    w.set_vexpand(v)
    return w


def spacer():
    return grow(Gtk.Box())


class Fill(Gtk.Widget):
    """A picture that fills the room it is given and never asks for its image's own size.

    A Gtk.Picture's natural width is its image's width (can_shrink only lowers the minimum),
    so a 2000 px cover made Home 6800 px wide: wider than the panel, which sway then can't show
    (only the blur behind it). Height comes from set_size_request or the parent."""

    __gtype_name__ = "KirtiFill"

    def __init__(self, image, fit=Gtk.ContentFit.COVER):
        super().__init__()
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.pic = Gtk.Picture.new_for_filename(image)
        self.pic.set_content_fit(fit)
        self.pic.set_can_shrink(True)
        if fit == Gtk.ContentFit.CONTAIN:
            self.pic.set_overflow(Gtk.Overflow.HIDDEN)
            self.pic.add_css_class("k-pic")
        self.pic.set_parent(self)

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        if self.pic.get_content_fit() != Gtk.ContentFit.CONTAIN:
            self.pic.allocate(width, height, baseline, None)
            return
        # The whole picture: the Picture gets exactly the picture's shape, centred, so its rounded
        # corners (.k-pic) are the picture's own, not an empty letterbox's.
        ar = self.pic.get_paintable().get_intrinsic_aspect_ratio() if self.pic.get_paintable() else 0
        w, h = width, height
        if ar > 0:
            w, h = (width, int(width / ar)) if width / ar <= height else (int(height * ar), height)
        t = Gsk.Transform().translate(Graphene.Point().init((width - w) / 2, (height - h) / 2))
        self.pic.allocate(max(w, 1), max(h, 1), -1, t)

    def do_dispose(self):
        if self.pic is not None:
            self.pic.unparent()
            self.pic = None


class Aspect(Gtk.Widget):
    """Holds one child at a fixed shape: its height is its width times `ratio`, whatever width the
    layout gives it (a full-screen panel and a small one alike)."""

    __gtype_name__ = "KirtiAspect"

    def __init__(self, child, ratio):
        super().__init__()
        self.ratio = ratio
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.child = child
        child.set_parent(self)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, 0, -1, -1
        h = int(for_size * self.ratio) if for_size > 0 else 120
        return h, h, -1, -1

    def do_size_allocate(self, width, height, baseline):
        self.child.allocate(width, height, baseline, None)

    def do_dispose(self):
        if self.child is not None:
            self.child.unparent()
            self.child = None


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
    vp = sc.get_child()
    if isinstance(vp, Gtk.Viewport):   # focus moving (a sheet closing) never scrolls the list: the cursor does
        vp.set_scroll_to_focus(False)
    return sc


def bar(fraction, cls, tone=""):
    """A progress bar with no Adwaita outline; an empty one shows no fill."""
    b = Gtk.ProgressBar(fraction=max(0.0, min(1.0, fraction)), valign=Gtk.Align.CENTER)
    b.add_css_class(cls)
    if fraction <= 0:
        b.add_css_class("zero")
    if tone:
        b.add_css_class(tone)
    return b


def fill(grid, n, cols):
    """A homogeneous grid with fewer items than columns: empty cells keep each card its width."""
    for i in range(n, cols):
        grid.attach(Gtk.Box(), i, 0, 1, 1)
    return grid


def kirti(*args):
    return shlex.split(slots.kirti_cmd()) + [str(a) for a in args]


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
    tab_keys = "Tab"   # Tab / Shift+Tab switch the tabs; H / L step through the page's own sections (vim.py)
    start_mode = "normal"
    card_cursor = False      # j / k / h / l move Kīrti's own cursor
    key_groups = vim.GROUPS
    hints = [Hint("j k", "move")]  # noqa: RUF012
    SORTS = M.SORTS
    POST_FILTERS = M.POST_FILTERS
    IDEA_FILTERS = M.IDEA_FILTERS
    COLS = M.COLS
    # A list shows a page of cards at a time: as many as fit the space it has (worked out once it's laid out,
    # and again when the panel's size changes, _fit); these are the first guess. The page is the cursor's.
    PAGES = {"Posts": 6, "Ideas": 8, "Network": 8}  # noqa: RUF012   (per column on the board)
    GAPS = {"Posts": 12, "Ideas": 12, "Network": 7}  # noqa: RUF012   (the space between rows)
    NOTE_H = 30               # the status line's strip under every page
    SECTIONS = (("Automation", "auto"), ("Schedule", "calendar"), ("Writer", "write"), ("Network", "network"),
                ("Privacy", "lock"), ("Accounts", "key"), ("About", "info"))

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
        self._back = []            # where Esc goes back to: (tab, Home's tile, month, opened a post), newest last
        self._nav = False          # a tab change made by going there or back, not by hand
        self.fcur = self.fsub = 0    # Settings: the field the keyboard is on, and the item inside a set
        self.writing = None
        self._entry = self._idea_box = self._add_box = None
        self._cursor_w = None
        self._css = None
        self._ledger_seen = 0.0
        self._note = None          # (text, kind): Kīrti's own status line, beside the footer's keys
        self._note_w = None
        self._strip = None
        self._over, self._sheet_ws, self._body_h = None, [], 0
        self._cards, self._cur_key, self._relist = {}, None, None
        self._busy = False
        self._memos = {}
        self.build_ms = 0.0
        self.per = dict(self.PAGES)   # cards per page, fitted to the space (_fit)
        self._fits, self._surf = 0, None
        self._note_timer = 0
        self._editors, self._edit_orig, self._edit_ids = {}, {}, []   # the editor sheet: post id → its text box
        self._typing = None        # Settings: the text field being typed in (x_handle)
        self._field_entry = None
        self._doctor = None        # `kirti doctor`'s lines, read once in the background (Settings → Accounts)

    # ───────── lifecycle
    def opened(self, args):
        super().opened(args)
        self.editing = False
        self._set_sheet(None, rebuild=False)
        self._clear_home_filters()
        if args and args[0] in dict(self.tabs):
            self.tab = args[0]
            if self.panel and hasattr(self.panel, "select_tab"):
                self.panel.select_tab(args[0])   # its tab bar shows where you are, not Home
        self.reload()

    def tab_changed(self, key):
        self._set_sheet(None, rebuild=False)
        if not self._drilling:   # a tab chosen by hand opens without Home's filters
            self._clear_home_filters(key)
        if not (self._drilling or self._nav):   # a tab chosen by hand: Esc has nowhere to go back to
            self._back.clear()
        self._drilling = self._nav = False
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
            csv_path = netcfg.data_dir() / "contacted.csv"
        except netcfg.NetConfigError:   # a broken network.toml: never guess another ledger (the page says why)
            return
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
            stuck = con.execute("SELECT COUNT(*) FROM ideas WHERE state='writing'").fetchone()[0]
        finally:
            con.close()
        if stuck and not self.writing:   # a write that was killed: `kirti ideas` takes its claim back (a live one keeps it)
            try:
                subprocess.run(kirti("ideas", "--state", "writing"), capture_output=True, text=True, check=False, timeout=60)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("kirti: stuck writes not recovered: %s", e)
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
        for i in ideas:   # a held idea is shown with its private words hidden (never the words themselves)
            if i["state"] == "held":
                i["title"], i["detail"] = M.mask_idea(i)
        auto_on = (slots.paths.units_dir() / "kirti-auto.timer").exists()
        return {"posts": posts, "stories": M.stories(posts), "people": people, "ideas": ideas, "settings": settings,
                "sent": sent, "sent_week": sent_week, "net": M.read_net(), "private": M.private_count(), "auto_on": auto_on,
                "net_problem": netcfg.problem(), "private_unreadable": privacy.unreadable()}

    def _loaded(self, data):
        if isinstance(data, Exception):
            self._say(f"Couldn't read Kīrti's store: {data}", "bad", 0)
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

    # ───────── Kīrti's own status line: a passing note beside the footer's keys, never in their place
    def _say(self, text, kind="", secs=4):
        """kind: "" (plain), "ok" (green), "bad" (red: something failed). secs 0: until the next note."""
        self._note = (text, kind) if text else None
        if self._note_timer:
            GLib.source_remove(self._note_timer)
            self._note_timer = 0
        self._show_note()
        if text and secs:
            def clear():
                self._note_timer = 0
                if self._note and self._note[0] == text:
                    self._note = None
                    self._show_note()
                return False
            self._note_timer = GLib.timeout_add(int(secs * 1000), clear)

    def _show_note(self):
        w = self._note_w
        if w is None:
            return
        text, kind = self._note or ("", "")
        lab = w.get_last_child()
        lab.set_label(text)
        w.set_tooltip_text(text or None)
        for c in ("ok", "bad"):
            w.remove_css_class(c)
        if kind in ("ok", "bad"):
            w.add_css_class(kind)
        w.set_visible(bool(text))
        if self._strip is not None:
            self._strip.set_visible(bool(text))

    def _note_widget(self):
        dot = L("●", "k-tdot")
        w = H(dot, L("", "k-toastt", ellipsize=Pango.EllipsizeMode.END, max_width_chars=70), spacing=7, cls="k-toast")
        w.set_halign(Gtk.Align.END)
        w.set_valign(Gtk.Align.END)
        w.set_margin_end(10)
        w.set_margin_bottom(2)
        w.set_can_target(False)
        self._note_w = w
        self._show_note()
        return w

    # ───────── the card
    def build_card(self):
        t0 = time.monotonic()
        self._busy = True          # keys typed while a page builds are dropped, never run as commands
        GLib.idle_add(self._unbusy, priority=GLib.PRIORITY_LOW)
        self._entry = self._idea_box = self._add_box = self._cursor_w = self._field_entry = None
        self._doors = []
        self._cards, self._cur_key, self._relist = {}, None, None
        if self.data is None:
            return V(L("Reading posts…", "dim"), cls="kirti")
        page = {"Home": self._home, "Posts": self._posts, "Network": self._network, "Ideas": self._ideas,
                "Settings": self._settings}[self.tab]()
        grow(page, True, True)
        strip = Gtk.Box()          # the status line's own room while it shows: it never covers the page
        strip.set_size_request(-1, self.NOTE_H)
        strip.set_visible(bool(self._note))
        self._strip = strip
        body = V(page, strip, spacing=4, cls="kirti")
        grow(body, True, True)
        body_h = int(self.height * self.scale) - 104
        body.set_size_request(-1, body_h)
        over = Gtk.Overlay()
        over.set_child(body)
        self._over, self._body_h, self._sheet_ws = over, body_h, []
        self._attach_sheet()
        if self._cursor_w is not None:
            GLib.idle_add(self._reveal, self._cursor_w)
        GLib.idle_add(self._calm_focus)
        self._fits = 0
        GLib.timeout_add(60, self._fit)
        self.build_ms = (time.monotonic() - t0) * 1000
        if self.build_ms < 100:   # a quick build: nothing piled up behind it
            self._busy = False
        return over

    def _unbusy(self):
        self._busy = False
        return False

    def _attach_sheet(self):
        """The sheet (and its scrim) over the page, then the status line on top."""
        over = self._over
        for w in self._sheet_ws:
            over.remove_overlay(w)
        if self._note_w is not None and self._note_w.get_parent() is over:
            over.remove_overlay(self._note_w)
        self._sheet_ws = []
        sheet = self._sheet()
        if sheet is not None:
            scrim = Gtk.Box()
            scrim.add_css_class("k-scrim")
            click(scrim, self._close_sheet)
            sheet.set_halign(Gtk.Align.CENTER)
            sheet.set_valign(Gtk.Align.START)
            sheet.set_margin_top(6)
            w, h = sheet.get_size_request()
            # margin and all, it ends 14 px above the status line: never over it
            sheet.set_size_request(w, min(h, self._body_h - self.NOTE_H - 14 - 6))
            for x in (scrim, sheet):
                over.add_overlay(x)
                self._sheet_ws.append(x)
        over.add_overlay(self._note_widget())

    def _show_sheet(self):
        """Open, change or close a sheet without building the page under it again."""
        if self._over is None or self._over.get_root() is None or self.data is None:
            self._rebuild()
            return
        self._attach_sheet()
        if not self.sheet:   # back on the list: the picked card in view once the page is laid out again
            self._mark(self._cursor_key())
            if self._cursor_w is not None:
                self._cursor_w._k_tries = 0
                GLib.timeout_add(60, self._reveal, self._cursor_w)
        GLib.idle_add(self._calm_focus)

    def _cursor_key(self):
        return {"Home": self.hcur, "Network": (self.ncol, self.cur["Network"])}.get(self.tab, self.cur.get(self.tab, 0))

    def _mark(self, key):
        """Move the cursor's highlight to the card `key` without building anything. False: not on the page."""
        w = self._cards.get(key)
        if w is None:
            return False
        old = self._cards.get(self._cur_key)
        if old is not None:
            old.remove_css_class("cur")
        w.add_css_class("cur")
        self._cur_key, self._cursor_w = key, w
        GLib.idle_add(self._reveal, w)
        return True

    def _card(self, key, w):
        """Register a card for the cursor; it carries the highlight if the cursor is on it."""
        self._cards[key] = w
        if key == self._cursor_key():
            w.add_css_class("cur")
            self._cur_key, self._cursor_w = key, w
        return w

    def _reveal(self, w):
        """Scroll the cursor's card into view; tried again (briefly) until new cards are laid out."""
        sc = w.get_ancestor(Gtk.ScrolledWindow)
        if sc is None or w.get_root() is None:
            return False
        inner = sc.get_child()
        if isinstance(inner, Gtk.Viewport):   # the scrolled content's own coordinates, not the visible window's
            inner = inner.get_child()
        ok, b = w.compute_bounds(inner)
        adj = sc.get_vadjustment()
        tries = getattr(w, "_k_tries", 0)
        if (not ok or b.get_height() <= 0 or adj.get_upper() < b.get_y() + b.get_height()) and tries < 12:
            w._k_tries = tries + 1
            GLib.timeout_add(25, self._reveal, w)
            return False
        if ok:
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
    def _seg(self, opts, current, pick, tips=None):
        b = Gtk.Box(spacing=2)
        b.add_css_class("k-seg")
        for key, label in opts:
            w = label if isinstance(label, Gtk.Widget) else L(label)
            item = Gtk.Box(spacing=4)
            item.append(w)
            item.add_css_class("k-segi")
            if key == current:
                item.add_css_class("on")
            if tips:
                item.set_tooltip_text(tips)
            click(item, lambda key=key: pick(key))
            b.append(item)
        return b

    def _search(self, tab, placeholder):
        e = Gtk.SearchEntry(placeholder_text=placeholder, hexpand=True)
        e.add_css_class("k-search")
        e.set_size_request(150, -1)
        e.set_text(self.query[tab])
        e.connect("search-changed", lambda w: self._typed(tab, w.get_text()))
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, kv, _code, st: self._search_key(e, kv, st))
        e.add_controller(keys)
        self._entry = e
        return e

    @staticmethod
    def _search_key(e, kv, state):
        if kv in (Gdk.KEY_u, Gdk.KEY_U) and state & Gdk.ModifierType.CONTROL_MASK:   # Ctrl+U: clear the search
            e.set_text("")
            return True
        return False

    def _typed(self, tab, text):
        if text == self.query[tab]:   # a rebuilt box saying its text again: not a new search (the cursor stays)
            return
        self.query[tab] = text
        self.cur[tab] = 0
        GLib.timeout_add(150, self._typed_settled, tab, text)

    def _typed_settled(self, tab, text):
        if self.query[tab] == text and self.tab == tab:
            pos = self._entry.get_position() if self._entry else -1
            self._rebuild()
            if self._entry:
                self._entry.grab_focus()
                self._entry.set_position(pos)
        return False

    def _btn(self, text, fn, kind="", key=""):
        b = ui.button(text, fn, kind, "", key)
        b.add_css_class("k-btn")
        return b

    def _actbar(self, acts, per_row=3):
        """An action bar: left-aligned, the primary first, a destructive one last on the right.
        acts: [(text, fn, kind, key)]; every action with a key shows it on its button."""
        danger = [a for a in acts if a[2] == "danger"]
        rest = [a for a in acts if a[2] != "danger"]
        rows = [rest[i:i + per_row] for i in range(0, len(rest), per_row)] or [[]]
        if danger and len(rows[-1]) + len(danger) > per_row:
            rows.append([])
        box = V(spacing=8, cls="k-acts")
        for n, chunk in enumerate(rows):
            row = Gtk.Box(spacing=8)
            for text, fn, kind, key in chunk:
                row.append(self._btn(text, fn, kind, key))
            if n == len(rows) - 1 and danger:
                row.append(spacer())
                for text, fn, kind, key in danger:
                    row.append(self._btn(text, fn, kind, key))
            box.append(row)
        return box

    def _badge(self, site, p, compact=False, time_only=False):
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
            ((f"{dt(p['slot']):%H:%M}" if time_only else M.slot_pill(dt(p["slot"])))
             if st in ("soon", "scheduled") and p["slot"] and not compact else "")
        if text:
            b.append(L(text, "k-vbt"))
        b.set_tooltip_text(f"{SN[site]}: {WORD.get(st, st)}")
        return b

    def _cover(self, tool, height, image="", glyph=96, cls=(), whole=None):
        """A cover: the post's own image if it has one, else the tool's colour with its logo.
        whole=(top, bottom): the whole image is shown (never cropped), between those margins (a card's
        badges above it and its title below it)."""
        o = Gtk.Overlay()
        base = Gtk.Box()
        base.add_css_class("k-cover")
        base.add_css_class(f"tc-{art.cls(tool)}")
        for c in cls:
            base.add_css_class(c)
        base.set_size_request(-1, height)
        base.set_overflow(Gtk.Overflow.HIDDEN)
        if image:
            pic = grow(Fill(image, Gtk.ContentFit.CONTAIN if whole else Gtk.ContentFit.COVER), True, True)
            if whole:
                pic.set_margin_top(whole[0])
                pic.set_margin_bottom(whole[1])
                pic.set_margin_start(12)
                pic.set_margin_end(12)
                base.add_css_class("pic")   # plain graphite around it: no tool glow, no shade on the picture
            base.append(pic)
            o.set_child(base)
            if not whole:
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

    def _set_sheet(self, sheet, rebuild=True):
        """The one way a sheet opens or closes: the footer's keys follow it, and a closed
        sheet leaves no scope behind (Space p on the grid acts on the picked version)."""
        self.sheet = sheet
        if sheet is None:
            self.scope = "this"
        if rebuild:
            self._show_sheet()
        self._hints_changed()

    def _close_sheet(self):
        if self.sheet and self.sheet[0] == "edit":
            self._edit_discard()      # asks first when the text changed
            return
        if self.sheet and self.sheet[0] == "add":
            self.set_vim_mode("normal")
        self._set_sheet(None)

    def _do(self, *args, then=None, quiet=False, stdin=None):
        """Run `kirti …` in the background; say what happened (a failure in red); reload."""
        if not quiet:
            self._say("Working…", "", 0)

        def work():
            # No timeout here: each command keeps its own limit (outreach 3 h, the writer's claude
            # runs), and a kill from here would orphan claude and leave the run half done. Its own
            # session, so it isn't taken down with the window either.
            return subprocess.run(kirti(*args), capture_output=True, text=True, check=False, start_new_session=True,
                                  input=stdin)

        def done(r):
            if isinstance(r, Exception):
                self._say(f"kirti {args[0]}: {r}", "bad", 10)
            elif r.returncode:
                msg = ((r.stderr or "").strip() or (r.stdout or "").strip() or f"kirti {args[0]} failed").splitlines()
                self._say(msg[-1].removeprefix("kirti: "), "bad", 10)
            elif not quiet:
                msg = (r.stdout or "").strip().splitlines()
                self._say(msg[-1] if msg else "Done", "ok", 6)
            if then:
                then(r)
            self.reload()
        self.background(work, done)

    def _open(self, url):
        if url:
            subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _open_link(self, url):
        """A link from the store or the ledger: only a LinkedIn or X page opens."""
        if not url:
            self._say("No link yet", "", 3)
        elif M.safe_link(url):
            self._open(url)
        else:
            self._say("Not a LinkedIn or X link: not opened", "bad", 5)

    # ═════════ HOME: every number at a glance; each one opens its screen with that filter on
    def _memo(self, name, key, fn):
        """A list or count worked out once per store load and settings (a big store has thousands of rows:
        a cursor move must not sort them all again)."""
        key = (id(self.data), key)
        hit = self._memos.get(name)
        if hit is None or hit[0] != key:
            hit = (key, fn())
            self._memos[name] = hit
        return hit[1]

    def _stats(self):
        d = self.data
        return self._memo("stats", (), lambda: M.stats(d["posts"], d["people"], d["stories"], d["net"], d["sent_week"]))

    def _door(self, w, fn, row, tip=""):
        """Something on Home that opens a screen: clickable, and on the keyboard's path (h j k l, Enter)."""
        col = sum(1 for d in self._doors if d[0] == row)
        self._doors.append((row, col, fn))
        w.add_css_class("k-door")
        if tip:
            w.set_tooltip_text(tip)
        self._card((row, col), w)
        click(w, fn)
        return w

    def _home(self):
        st = self._stats()
        reach, prev = st["reach"], st["prev"]

        def kpi(label, value, note, fn, tone="", vtone=""):
            return self._door(grow(V(L(label.upper(), "k-kick"), L(value, "k-big", vtone),
                                     L(note, "k-note", tone, ellipsize=Pango.EllipsizeMode.END, max_width_chars=18),
                                     spacing=0, cls="k-tile")), fn, 0)
        need = st["need"]
        nd = sum(1 for s in need if s.state() == "draft")
        nf = sum(1 for s in need if s.state() in ("failed", "unsure"))
        need_note = " · ".join(x for x in (f"{nd} draft" if nd else "", f"{nf} to check" if nf else "",
                                           f"{len(need) - nd - nf} held" if len(need) - nd - nf else "") if x)
        kpis = H(kpi("Reach · 30 d", k(reach), st["change"] or "nothing posted yet",
                     lambda: self._drill("Posts", filt="posted", sort="reach"),
                     ("up" if reach >= prev else "down") if prev else ""),
                 kpi("Engagement", f"{st['inter'] / reach * 100:.1f}%" if reach else "—", "reactions ÷ reach",
                     lambda: self._drill("Posts", filt="posted", sort="reach")),
                 kpi("Needs you", str(len(need)), need_note or "nothing waiting",
                     lambda: self._drill("Posts", filt="need"), vtone="yellow" if need else ""),
                 kpi("Requests · week", f"{self.data['sent_week']} / {st['cap']['linkedin_per_week']}", "LinkedIn, this week",
                     lambda: self._drill("Network", col=0, week=True)),
                 kpi("Accept rate", st["rate"], f"{len(st['acc'])} of {len(st['reqs'])} said yes" if st["reqs"] else "no requests yet",
                     lambda: self._drill("Network", col=1)),
                 kpi("Hello next", str(len(st["hello"])), "accepted; the next outreach greets them" if st["hello"]
                     else "no one waiting", lambda: self._drill("Network", col=1), vtone="peach" if st["hello"] else ""),
                 spacing=10)
        kpis.set_homogeneous(True)
        reach = grow(self._tiles(st))   # left first: doors are walked in the order they're made
        cal = self._calendar()
        cal.set_size_request(int(self.width * self.scale * 0.36), -1)
        cal.set_hexpand(False)
        mid = H(reach, cal, spacing=10)
        grow(mid, True, True)
        low = H(self._funnel_card(st), self._yes_card(st), self._best_card(), spacing=10)
        low.set_homogeneous(True)
        return V(kpis, mid, low, spacing=10)

    def _calendar(self):
        """This month and the next ones, as many as the card has room for (they scroll inside it when the
        panel is small): a pip per site on each day a post goes out or went out. [ ] move the first month."""
        by_day = {}
        for p in self.data["posts"]:
            when = p["slot"] or p["posted_at"]
            if when and p["state"] != "skipped":
                by_day.setdefault(when[:10], set()).add(p["site"])
        up = sum(1 for s in self.data["stories"] if s.state() in ("soon", "scheduled"))
        months = V(spacing=14)
        m = self.month
        for _ in range(self.CAL_MONTHS):
            months.append(self._month(m, by_day))
            m = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                    propagate_natural_height=False, child=months)
        grow(scroll, True, True)
        head = H(L("CALENDAR", "k-kick"), spacer(), L(f"{up} coming up" if up else "", "k-tiny"), spacing=8)
        box = V(head, scroll, spacing=6, cls="k-glass")
        return self._door(box, lambda: self._drill("Posts", filt="up"), 1, "Coming up (a day opens that day's posts; [ ] month)")

    CAL_MONTHS = 3   # this month and the next two; the card shows what fits and scrolls the rest

    def _month(self, m, by_day):
        first = m - timedelta(days=m.weekday())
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
            cell = H(L(d.day, "k-cday"), spacer(), pips, spacing=2, cls="k-cd")
            if d == date.today():
                cell.add_css_class("today")
            click(cell, lambda d=d: self._drill("Posts", filt="all", day=d))
            grid.attach(cell, i % 7, i // 7 + 1, 1, 1)
        name = m.strftime("%B") + ("" if m.year == date.today().year else m.strftime(" %Y"))
        return V(L(name, "k-rowt"), grid, spacing=6)

    def _tiles(self, st):
        """Six tiles, the one that needs you first: LinkedIn and X side by side, as numbers and as two
        lines on one chart, and a corner that says Good, Watch or Needs you."""
        tiles = self._memo("tiles", (), lambda: M.home_tiles(st, self.data["people"], self.data["stories"]))
        days = [date.today() - timedelta(days=29 - i) for i in range(30)]
        labels = [d.strftime("%a %-d %b") for d in days]
        grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True, row_homogeneous=True)
        verdict = {"good": "Good", "watch": "Watch", "bad": "Needs you"}
        for n, t in enumerate(tiles):
            nums = H(spacing=18)
            for site, val in (("linkedin", t["li"]), ("x", t["x"])):
                if val is None:
                    continue
                nums.append(V(H(L("", "k-sw", "k-li-bg" if site == "linkedin" else "k-x-bg"),
                                L("LinkedIn" if site == "linkedin" else "X", "k-tiny"), spacing=5),
                              L(val, "k-big"), spacing=0))
            if t["x"] is None:
                only = L("LinkedIn only", "k-tiny")
                only.set_valign(Gtk.Align.END)
                nums.append(only)
            series = [(C["li"], t["series"]["linkedin"])] + ([(C["x"], t["series"]["x"])] if "x" in t["series"] else [])
            fmt = (lambda v: f"{v:g}%") if t["fmt"] == "%" else k
            chart = LineChart(series, labels=labels, height=52, fmt=fmt, soft=True,
                              top=M.scale_top([v for _, vs in series for v in vs]) if t["fmt"] != "%" else None)
            chart.names = ["LinkedIn", "X"]
            grow(chart, True, True)
            pill = L(verdict[t["state"]], "k-verdict", t["state"])
            pill.set_hexpand(False)
            pill.set_halign(Gtk.Align.END)
            box = V(H(L(t["name"], "k-rowt"), spacer(), pill, spacing=6),
                    nums, L(t["delta"], "k-note", t["tone"], ellipsize=Pango.EllipsizeMode.END, max_width_chars=16),
                    chart, L(t["say"], "k-tiny", ellipsize=Pango.EllipsizeMode.END, max_width_chars=18),
                    spacing=4, cls="k-glass")
            box.add_css_class("k-stile")
            if t["state"] != "good":
                box.add_css_class(t["state"])
            tab, f = t["go"]
            self._door(box, lambda tab=tab, f=f: self._drill(tab, **f), 1, f"{t['name']}: open it")
            grid.attach(box, n % 3, n // 3, 1, 1)
        grow(grid, True, True)
        return grid

    def _ask(self, question, action, **kw):
        """Vyom's confirm dialog, with its button's name and tone; an older Vyom takes only the question."""
        try:
            self.confirm(question, action, **kw)
        except TypeError:
            self.confirm(question, action)

    def _track(self):
        self._ask("Read reach now? Kīrti opens your own LinkedIn and X pages in your browser, read-only.",
                  lambda: self._do("track"), yes="Read reach")

    def _verdict(self, state):
        pill = L({"good": "Good", "watch": "Watch", "bad": "Needs you"}[state], "k-verdict", state)
        pill.set_hexpand(False)
        pill.set_halign(Gtk.Align.END)
        return pill

    def _funnel_card(self, st):
        """Your network: the numbers, then each week's requests sent and accepted side by side."""
        since = dt(st["since"]).strftime("%-d %b") if st["since"] else ""
        hello = len(st["hello"])
        state = "watch" if hello else "good"
        nums = H(spacing=20)
        for name, v, tone, site, col in (("Sent", len(st["reqs"]), "", "", 0), ("Accepted", len(st["acc"]), "", "", 1),
                                         ("Said hello", len(st["said"]), "yellow" if hello else "", "", 2),
                                         ("On X", len(st["xf"]), "", "x", None)):
            lab = H(L("", "k-sw", "k-x-bg"), L(name, "k-tiny"), spacing=5) if site else L(name, "k-tiny")
            cell = V(lab, L(v, "k-mid", tone), spacing=0)
            click(cell, (lambda: self._drill("Network", site="x")) if site else (lambda col=col: self._drill("Network", col=col)))
            nums.append(cell)
        weeks = M.network_weeks(st, self.data["people"])
        bars = PairBars([(sent, acc) for _, sent, acc in weeks], ("#8d929b", C["li"]), height=58,
                        tips=[f"{lab}: {sent} sent, {acc} accepted" for lab, sent, acc in weeks])
        labels = H(*[L(lab, "k-tiny", xalign=0.5) for lab, _, _ in weeks], spacing=0)
        labels.set_homogeneous(True)
        say = (f"Each week: sent (grey) and accepted (blue). {hello} accepted {'is' if hello == 1 else 'are'} waiting for a hello."
               if hello else "Each week: requests sent (grey) and accepted (blue).")
        title = f"Network since {since}" if since else "Network"
        box = V(H(L(title, "k-rowt"), spacer(), self._verdict(state), spacing=6), nums, bars, labels,
                L(say, "k-tiny", ellipsize=Pango.EllipsizeMode.END, max_width_chars=24), spacing=6, cls="k-glass")
        if not st["reqs"]:
            box.append(W("No requests yet: Space r runs today's outreach (Network).", "k-tiny", chars=40))
        grow(box, True, False)
        return self._door(box, lambda: self._drill("Network", col=1 if hello else 0), 2,
                          "Network (a number opens its column)")

    def _yes_card(self, st):
        """Who says yes: a small card per kind of person, with their accept rate; the best one tinted."""
        rates = {c: (st["kinds"][c][1] / st["kinds"][c][0] if st["kinds"][c][0] else None) for c in CATS}
        best = max((c for c in CATS if rates[c]), key=lambda c: rates[c], default=None)
        overall = len(st["acc"]) / len(st["reqs"]) if st["reqs"] else None
        state = "good" if overall is None or overall >= 0.1 else "watch"
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True, row_homogeneous=True)
        for n, c in enumerate(CATS):
            sent, acc = st["kinds"][c]
            tone = "green" if c == best else "yellow" if sent >= 10 and not acc else "dim" if not sent else ""
            cell = V(L(CAT_NAME[c], "k-tiny"), L(M.pct(acc, sent), "k-mid", tone), L(f"{acc} of {sent}", "k-tiny"),
                     spacing=0, cls="k-kind")
            if c == best:
                cell.add_css_class("best")
            grid.attach(self._door(cell, lambda c=c: self._drill("Network", col=1, kind=c), 2, f"{CAT_NAME[c]} who accepted"),
                        n % 2, n // 2, 1, 1)
        grow(grid, True, True)
        box = V(H(L("Who says yes", "k-rowt"), spacer(), self._verdict(state), spacing=6), grid, spacing=8, cls="k-glass")
        grow(box, True, False)
        return box

    def _best_card(self):
        """The three posts that reached the most people, as their covers: the reach, the tool, and how
        LinkedIn and X split it."""
        best = sorted((s for s in self.data["stories"] if s.reach()), key=lambda s: -s.reach())[:3]
        row = H(spacing=8)
        row.set_homogeneous(True)
        for n, s in enumerate(best, 1):
            li = metrics(s.v.get("linkedin") or {}).get("views", 0) if s.v.get("linkedin") else 0
            xx = metrics(s.v.get("x") or {}).get("views", 0) if s.v.get("x") else 0
            o = Gtk.Overlay()
            o.set_child(self._cover(s.tool, 116, s.image, glyph=40, cls=("gal",)))
            medal = L(str(n), "k-medal")
            medal.set_halign(Gtk.Align.START)
            medal.set_valign(Gtk.Align.START)
            o.add_overlay(medal)
            foot = V(L(k(s.reach()), "k-mid"), L(s.tool, "k-tiny", ellipsize=Pango.EllipsizeMode.END, max_width_chars=12),
                     SplitBar(li, xx, (C["li"], C["x"])), spacing=2, cls="k-galfoot")
            foot.set_valign(Gtk.Align.END)
            o.add_overlay(foot)
            o.set_overflow(Gtk.Overflow.HIDDEN)
            o.add_css_class("k-galcard")
            o.set_tooltip_text(f"{s.topic}\nLinkedIn {k(li)} · X {k(xx)}")
            row.append(self._door(o, lambda s=s: self._goto_story(s.id), 2))
        box = V(H(L("Best posts", "k-rowt"), spacer(), L("most reach", "k-tiny"), spacing=6), row, spacing=8, cls="k-glass")
        if not best:
            box.append(W("Nothing measured yet: your best posts show here once reach is read (R reads it now).", "k-tiny",
                         chars=40))
        grow(box, True, False)
        return box

    def _drill(self, tab, **f):
        """Open a screen from Home with its filter on; the screen shows it as a pill (✕ clears it)."""
        self._set_sheet(None, rebuild=False)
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
        if self.tab != tab:
            self._back.append((self.tab, self.hcur, self.month, False))
        if self.panel and self.tab != tab:
            self._drilling = True
            self.panel.select_tab(tab)
            self._drilling = False
        else:
            self._rebuild()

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
        self.site, self.scope = "linkedin", "this"
        if self.tab != "Posts":   # Home opened this post: one Esc closes it and goes back
            self._back.append((self.tab, self.hcur, self.month, True))
        if self.panel and self.tab != "Posts":
            self._nav = True
            self.panel.select_tab("Posts")
        self._set_sheet(("story", sid))

    # ═════════ POSTS
    def _sortbtn(self, tab):
        name = dict(M.SORTS[tab])[self.sorts[tab]]
        b = ui.button(f"⇅ {name}", lambda: self.v_sort(1, ""), "", "", "s")
        b.set_tooltip_text("Sort (s: the next order)")
        b.add_css_class("k-sortbtn")
        b.get_child().set_halign(Gtk.Align.CENTER)
        return b

    def v_sort(self, _n, _a):
        if self.tab in M.SORTS:
            keys = [key for key, _ in M.SORTS[self.tab]]
            cur = self.sorts[self.tab] if self.sorts[self.tab] in keys else keys[0]
            self.sorts[self.tab] = keys[(keys.index(cur) + 1) % len(keys)]
            self.cur[self.tab] = 0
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

    def _post_ok(self, s, f):
        return M.post_ok(s, f)

    def _post_list(self):
        args = (self.filt["Posts"], self.query["Posts"], self.sorts["Posts"], self.pext.get("site"), self.pext.get("day"))
        return self._memo("posts", args, lambda: M.post_list(self.data["stories"], *args))

    def _posts(self):
        lst = self._post_list()
        self.cur["Posts"] = max(0, min(self.cur["Posts"], len(lst) - 1))
        counts = self._memo("pcounts", (), lambda: {key: sum(1 for s in self.data["stories"] if M.post_ok(s, key))
                                                     for key, _n in M.POST_FILTERS})
        segs = self._seg([(key, H(L(n), L(counts[key], "k-cnt"), spacing=4))
                          for key, n in M.POST_FILTERS], self.filt["Posts"], lambda key: self._filter("Posts", key),
                         "Filter (f: the next one)")
        pills = [(key, {"site": lambda v: f"on {SN[v]}", "day": lambda v: v.strftime("%a %-d %b")}[key](v))
                 for key, v in self.pext.items()]
        bar_ = H(segs, self._pills(pills, self._clear_pext), self._search("Posts", "Search posts: any words, any order  (/)"),
                 self._sortbtn("Posts"), spacing=8)
        def cards():
            grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            a = self._page_start("Posts")
            for m, s in enumerate(lst[a:a + self.per["Posts"]]):
                grid.attach(self._story_card(s, a + m), m % 3, m // 3, 1, 1)
            fill(grid, len(lst) - a, 3)
            return grid
        if lst:
            content = self._listing(cards)
        else:
            f = self.filt["Posts"]
            if self.query["Posts"] or pills:
                text = M.no_match("posts", self.query["Posts"], dict(M.POST_FILTERS)[f] if f != "all" else "",
                                  [t for _, t in pills])
            elif not self.data["stories"]:
                text = "No posts yet. Ideas become posts: Space g i opens Ideas, and Space p w writes the picked one."
            else:
                text = f"Nothing under {dict(M.POST_FILTERS)[self.filt['Posts']]}. f shows the next filter."
            content = W(text, "k-empty", chars=60, xalign=0.5, justify=Gtk.Justification.CENTER)
        return V(bar_, scroll(content), spacing=10)

    def _story_card(self, s, i):
        """A post card, calm to read: its picture in a 16:9 frame (whole, never cropped), then one quiet
        line (the tool, and when it goes out or its reach), the title, and a pill per version."""
        st = s.state()
        frame = Aspect(self._cover(s.tool, 0, s.image, glyph=72, cls=("center", "frame"), whole=(10, 10)), 0.5)
        frame.add_css_class("k-frame")
        reach, sub = s.reach(), s.needs_line()
        when = (H(icon(sub[0], 12), L(sub[1], "k-meta", ellipsize=Pango.EllipsizeMode.END), spacing=5) if sub else
                H(icon("eye", 12, "sub"), L(f"{k(reach)} reach", "k-meta"), spacing=5) if reach else
                L(s.outside_line() or M.when_line(s.next_at()), "k-meta", ellipsize=Pango.EllipsizeMode.END))
        meta = H(L(s.tool, "k-metatool", ellipsize=Pango.EllipsizeMode.END, max_width_chars=14),
                 L("·", "k-metadot"), when, spacing=7)
        title = L(s.topic, "k-ctitle", ellipsize=Pango.EllipsizeMode.END, xalign=0, max_width_chars=30)   # one line:
        title.set_tooltip_text(s.topic)                                                                      # every card the same height
        title.set_valign(Gtk.Align.START)
        li, x = s.v.get("linkedin"), s.v.get("x")
        waiting = ("soon", "scheduled")   # both pills show a time: the second says only its hour on the same day
        same = bool(li and x and vstate(li) in waiting and vstate(x) in waiting and li["slot"] and x["slot"]
                    and li["slot"][:10] == x["slot"][:10])
        pills = H(self._badge("linkedin", li), self._badge("x", x, time_only=same), spacing=6)
        text = V(meta, title, pills, spacing=8)
        text.set_margin_start(6)
        text.set_margin_end(6)
        text.set_margin_bottom(4)
        card = V(frame, text, spacing=12, cls="k-card")
        card.add_css_class("calm")
        card.set_vexpand(False)
        card.set_valign(Gtk.Align.START)
        if s.needs_you():
            card.add_css_class("needs")
        self._card(i, card)   # a skipped post is drawn as clearly as any other: its pills say it's skipped
        click(card, lambda i=i: self._open_item("Posts", i))
        return card

    def _story_sheet(self, s):
        v = s.v.get(self.site) or next(iter(s.v.values()))
        site = v["site"]
        self.site = site
        sw, sh = int(self.width * self.scale * 0.92), int(self.height * self.scale * 0.82)
        iw = sw // 2
        tabs = Gtk.Box(spacing=4)
        tabs.add_css_class("k-vtabs")
        for x in SITES:
            p = s.v.get(x)
            sub = (k(metrics(p).get("views")) + " reach" if p and metrics(p).get("views") else
                   "by hand · " + M.slot_short(dt(p["slot"])) if M.by_hand(p) and p["slot"] else
                   M.slot_short(dt(p["slot"])) if p and p["slot"] and p["state"] != "posted" else
                   WORD.get(vstate(p), "").split(":")[0] if p else "no version")
            mark = L(SG[x], "k-sm", "big", f"k-{'li' if x == 'linkedin' else 'x'}", xalign=0.5)
            mark.set_valign(Gtk.Align.CENTER)
            t = H(mark,
                  V(L(SN[x], "k-rowt"), H(icon(vstate(p), 12) if p else L(""), L(sub, "k-tiny"), spacing=4), spacing=0),
                  spacing=8, cls="k-vt")
            if x == site:
                t.add_css_class("on")
                t.add_css_class("li" if x == "linkedin" else "x")
            t.set_tooltip_text("Switch version (Tab or v)")
            click(t, lambda x=x: self._set_site(x))
            tabs.append(t)
        close = self._closebtn()
        thumb = self._cover(s.tool, 44, glyph=30, cls=("center",))
        thumb.set_size_request(44, 44)
        thumb.set_valign(Gtk.Align.CENTER)
        head = H(thumb, grow(V(L(s.topic, "k-stitle", ellipsize=Pango.EllipsizeMode.END, max_width_chars=40),
                              L(s.subtitle(), "k-tiny"), spacing=0)),
                 tabs, close, spacing=12, cls="k-shead")
        post = scroll(self._feed(s, v))
        post.add_css_class("k-spost")
        post.set_size_request(iw, -1)
        grow(post, True, True)
        info = V(spacing=10, cls="k-sinfo")
        st = vstate(v)
        note = v["held_reason"] or v["error"] or ("Written by Kīrti: every claim cites its source." if s.source.get("idea")
                                                   and st == "draft" else "")
        if st == "unsure" and not v["error"]:
            note = "The Post click went through but Kīrti couldn't confirm it: look on the site, then say what happened."
        if note:
            tone = {"failed": "red", "held": "yellow", "unsure": "yellow"}.get(st, "gray")
            info.append(H(icon(st if st in ("held", "failed", "draft", "unsure") else "info", 14),
                          grow(W(note, "k-notet", chars=44)), spacing=8, cls=f"k-note-{tone}"))
        when = V(L("WHEN", "k-sech"), spacing=4, cls="k-sec")
        for x in SITES:
            p = s.v.get(x)
            if not p:
                continue
            r = H(L(SG[x], "k-sm", f"k-{'li' if x == 'linkedin' else 'x'}", xalign=0.5), icon(vstate(p), 15),
                  grow(L(M.vword(p), "k-warnt" if M.by_hand(p) else "", ellipsize=Pango.EllipsizeMode.END)),
                  L(fmt_when(dt(p["slot"] or p["posted_at"])), "k-num"), spacing=8, cls="k-wrow")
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
        foot = H(spacing=14, cls="k-sfoot")   # the actions span the sheet's width: they never widen it
        if v["scheduler"] in ("kirti", "", "hand") or v["state"] != "scheduled":
            if len(s.v) > 1:
                scope = self._seg([("this", f"{SN[site]} only"), ("both", "Both versions")], self.scope, self._set_scope,
                                  "Act on this version or both (b)")
                scope.add_css_class("k-scope")
                scope.set_valign(Gtk.Align.START)
                foot.append(scope)
            foot.append(grow(self._story_actions(s)))
        else:   # scheduled in LinkedIn's own scheduler (or posted by you): Kīrti only records it
            where = "LinkedIn's own scheduler" if v["scheduler"] == "linkedin" else "outside Kīrti (you post it)"
            foot.append(grow(W(f"Scheduled in {where}: change it there; Mark posted once it's out.", "k-tiny", chars=140)))
            foot.append(self._story_actions(s))
        info.set_size_request(iw, -1)
        info.set_hexpand(False)
        side = scroll(info)            # a long note or many checks scroll: the sheet keeps its size
        side.set_size_request(iw, -1)
        body = H(post, side, spacing=0)
        body.set_homogeneous(True)   # the same columns on every story and version
        box = V(head, grow(body, True, True), foot, spacing=0, cls="k-sheet")
        box.set_size_request(sw, sh)
        return box

    def _feed(self, s, p):
        """The version as its site shows it: LinkedIn's fold, X's reply."""
        site = p["site"]
        text = p["text"]
        who = H(L("Y", "k-av", xalign=0.5), V(L("You", "k-rowt"),
                L(("@you · " if site == "x" else "") + (fmt_when(dt(p["posted_at"] or p["slot"])) if p["slot"] or p["posted_at"]
                                                        else "not posted yet"), "k-tiny"), spacing=0), spacing=10)
        box = V(who, spacing=8, cls=f"k-fp-{'li' if site == 'linkedin' else 'x'}")
        fold = M.writer.LI_FOLD
        if site == "linkedin" and len(text) > fold:
            cut = text[:fold].rsplit(" ", 1)[0]
            box.append(W(cut, "k-ptext", chars=50))
            box.append(L("…see more   (readers see the part above first)", "k-fold"))
            box.append(W(text[len(cut):].lstrip(), "k-ptext", "k-after", chars=50))
        else:
            box.append(W(text, "k-ptext", chars=50))
        if s.image:
            pic = grow(Fill(s.image, Gtk.ContentFit.CONTAIN), True, False)
            pic.set_size_request(-1, 180)
            pic.add_css_class("k-img")
            box.append(pic)
        if p["reply"]:
            box.append(H(icon("reply", 13, "li"), W(f"your reply: {p['reply']}", "k-tiny", chars=50), spacing=6))
        m = metrics(p)
        if m.get("views"):
            box.append(L(f"👁 {k(m['views'])}   👍 {m.get('likes', 0)}   💬 {m.get('comments', 0)}   🔁 {m.get('reposts', 0)}",
                         "k-react"))
        return box

    def _checks(self, p):
        sec = V(L(f"CHECKS · {SN[p['site']].upper()}", "k-sech"), spacing=4, cls="k-sec")
        for ok, text in M.checks(p):
            sec.append(H(L("●", "k-dot", "ok" if ok else "warn" if ok is None else "bad"), W(text, "k-checkt", chars=40), spacing=8))
        return sec

    def _targets(self, s):
        return [s.v[x] for x in (SITES if self.scope == "both" else (self.site,)) if x in s.v]

    def _story_actions(self, s):
        acts = M.story_actions(self._targets(s))
        if not acts:
            if self.scope == "both":
                return W("The two versions need different things: Tab picks one, then act on it.", "k-tiny", chars=60)
            return L("")
        return self._actbar([(label, lambda i=i: self._act(s, i), kind, key) for i, label, key, kind in acts], per_row=4)

    def _act_key(self, key):
        """A key on a post does what its button says, or says why there's nothing to do."""
        s = self._current()
        if not isinstance(s, Story):
            self._say("Open a post first (Posts, Enter)", "", 3)
            return
        if not self.sheet:
            self.site, self.scope = ("linkedin" if "linkedin" in s.v else "x"), "this"
        act = next((a for a in M.story_actions(self._targets(s)) if a[2] == key), None)
        if act:
            self._act(s, act[0])
        elif self.scope == "both":
            self._say("Not for both versions: Tab picks one", "", 4)
        else:
            self._say(f"Nothing for {key} on this version", "", 3)

    def _act(self, s, what):
        """Run one of a post's actions on the versions acted on (this one or both)."""
        tg = self._targets(s)
        ids = [p["id"] for p in tg]
        names = " and ".join(SN[p["site"]] for p in tg)
        topic = s.topic if len(s.topic) <= 90 else s.topic[:88].rstrip() + "…"
        if what == "approve":
            self._do("approve", *ids)
        elif what == "move":
            for i in ids:
                self._do("move", i, "--at", "next")
        elif what == "now":
            self._ask(f"Post it on {names} now?", lambda: [self._do("publish", i, "--force") for i in ids], yes="Post now",
                      detail=f"“{topic}” goes out in your browser right away, instead of at its slot.")
        elif what == "again":
            self._ask(f"Post {names} again? Look on the site first: if it went out, this posts it twice.",
                      lambda: [self._do("publish", i, "--again") for i in ids], yes="Post again", danger=True)
        elif what == "byhand":
            p = next((p for p in tg if p["site"] == "x"), None)
            if p:
                Gdk.Display.get_default().get_clipboard().set(p["text"])
                self._open("https://x.com/compose/post")
                self._say("X's text is copied: paste it in X and post, then Mark posted (Space m p)", "ok", 8)
        elif what == "posted":
            odd = [p for p in tg if p["state"] in ("failed", "unsure")]
            if odd:   # it may not be out: say each version's state before marking it
                states = " and ".join(f"{SN[p['site']]} ({'may be posted' if p['state'] == 'unsure' else p['state']})"
                                      for p in tg)
                self._ask(f"Mark {states} as posted? Only if {'they are' if len(tg) > 1 else 'it is'} on your "
                          "profile.", lambda: self._do("mark-posted", *ids), yes="Mark posted")
            else:
                self._do("mark-posted", *ids)
        elif what == "skip":
            self._ask(f"Skip it on {names}?", lambda: self._do("skip", *ids), yes="Skip", danger=True,
                      detail=f"“{topic}” won’t go out there. You can bring it back from Skipped.")
        elif what == "restore":
            for i in ids:
                self._do("move", i, "--at", "draft")
        elif what == "edit":
            self._edit_ids = ids
            self._set_sheet(("edit", s.id))
        elif what == "open":
            for p in tg:
                self._open_link(p["url"])
        elif what == "copylink":
            self.v_copy(1, "link")

    def _set_site(self, x):
        self.site = x
        self._show_sheet()

    def _set_scope(self, s):
        self.scope = s
        self._show_sheet()

    def _clear_pext(self, key):
        self.pext.pop(key, None)
        self._rebuild()

    # ═════════ NETWORK: a pipeline board, Waiting → Accepted → Say hello → Said hello
    def _hello_worthy(self, p):
        return M.hello_worthy(p)

    def _net_people(self):
        args = (self.nsite, self.query["Network"], self.kindf["Network"], bool(self.next_.get("week")), self.sorts["Network"])
        return self._memo("people", args, lambda: M.net_people(self.data["people"], *args))

    def _columns(self):
        args = (self.nsite, self.query["Network"], self.kindf["Network"], bool(self.next_.get("week")), self.sorts["Network"])
        return self._memo("columns", args, lambda: M.columns(self._net_people(), self.nsite))

    def _net_list(self):
        cols = self._columns()
        self.ncol = max(0, min(self.ncol, len(cols) - 1))
        return cols[self.ncol]

    def _avatar(self, p, size=40):
        """A round avatar with its site's badge on the corner, outside the initials."""
        name = M.person_name(p)
        ini = "".join(w[0] for w in name.replace("_", " ").split()[:2]).upper() or "?"
        hue = sum(map(ord, p["key"])) % 360
        o = Gtk.Overlay()
        room = Gtk.Box()
        room.set_size_request(size + 6, size + 6)
        o.set_child(room)
        a = L(ini, "k-pav", xalign=0.5)
        a.set_size_request(size, size)
        a.set_halign(Gtk.Align.START)
        a.set_valign(Gtk.Align.START)
        a.add_css_class(f"hue{hue // 30}")
        o.add_overlay(a)
        sm = L(SG["linkedin" if p["platform"] == "linkedin" else "x"], "k-sm", "tiny",
               f"k-{'li' if p['platform'] == 'linkedin' else 'x'}", xalign=0.5)
        sm.set_halign(Gtk.Align.END)
        sm.set_valign(Gtk.Align.END)
        o.add_overlay(sm)
        o.set_valign(Gtk.Align.CENTER)
        return o

    def _network(self):
        st = self._stats()
        cap, s = st["cap"], self.data["sent"]

        def meter(name, v, top, what):
            over = bool(top) and v > top      # past the limit: a warning (yellow), not just "full"
            b = bar(min(1, v / top) if top else 0, "k-mbar", "over" if over else "high" if top and v == top else "")
            b.set_size_request(48, -1)
            m = H(L(name, "k-tiny"), L(f"{v}", "k-chipn", "k-warnt" if over else ""), L(f"/{top}", "k-tiny"), b, spacing=4)
            m.set_tooltip_text(f"Over {what}'s limit: outreach sends nothing more until it resets" if over else
                               f"{v} of {what}'s {top}")
            return m
        meters = H(meter("Today", s["linkedin"], cap["linkedin_per_day"], "today"),
                   meter("Week", self.data["sent_week"], cap["linkedin_per_week"], "this week"),
                   H(L("Notes", "k-tiny"), L(st["notes_left"], "k-chipn"), L(f"/{cap['notes_per_month']} left", "k-tiny"), spacing=4),
                   spacing=14, cls="k-meter")
        run = self._btn("Run today's outreach", self._outreach, "primary", "Space r")
        pills = []
        if self.nfrom and self.kindf["Network"] != "all":
            pills.append(("kind", CAT_NAME[self.kindf["Network"]]))
        if self.next_.get("week"):
            pills.append(("week", "this week"))
        top = H(meters, run, spacer(), spacing=8)
        sites = self._seg([("linkedin", H(L("in", "k-sm", "k-li", xalign=0.5), L(f"LinkedIn · {len(st['reqs'])}"), spacing=6)),
                           ("x", H(L("𝕏", "k-sm", "k-x", xalign=0.5), L(f"X · {len(st['xf'])}"), spacing=6))],
                          self.nsite, self._set_nsite, "LinkedIn or X (v)")
        kinds = self._seg([("all", "All")] + [(c, CAT_NAME[c]) for c in CATS], self.kindf["Network"],
                          lambda key: self._kind("Network", key), "Kind (f or t: the next one)")
        rows = self._engage()
        if rows:
            chip = H(icon("reply", 13), L(f"Worth a reply on X · {len(rows)}", "k-tiny"), spacing=5, cls="k-chipbtn")
            click(chip, lambda: self._replies(chip, rows))
            top.append(chip)
        second = H(sites, kinds, self._pills(pills, self._clear_next), self._search("Network", "Search people  (/)"),
                   self._sortbtn("Network"), spacing=8)
        cols = self._columns()
        self.ncol = max(0, min(self.ncol, len(cols) - 1))
        self.cur["Network"] = max(0, min(self.cur["Network"], len(cols[self.ncol]) - 1))
        heads = [("followed", "Following on X")] if self.nsite == "x" else M.COLS
        board = self._board(cols, heads)
        grow(board, True, True)
        out = V(top, second, board, spacing=8)
        if self.data.get("net_problem"):
            out.prepend(self._problem(f"network.toml can't be used: {self.data['net_problem']}. Outreach and the ledger wait "
                                      "until it's fixed (Settings → Network opens it)."))
        return out

    def _column(self, c, people):
        col = V(spacing=self.GAPS["Network"])
        a = self._page_start("Network") if c == self.ncol else 0   # the pages turn in the column you're in
        for m, p in enumerate(people[a:a + self.per["Network"]]):
            col.append(self._bcard(p, c, a + m))
        return col

    def _board(self, cols, heads):
        board = Gtk.Grid(column_spacing=10, column_homogeneous=True)
        grow(board, True, True)
        for c, (key, name) in enumerate(heads):
            people = cols[c]
            if people and c == self.ncol:   # the column you're in: its cards alone are built again (G, gg)
                col = self._listing(lambda c=c, people=people: self._column(c, people))
            elif people:
                col = self._column(c, people)
            else:
                col = W(self._empty_net(key, name), "k-tiny", chars=24, xalign=0.5, justify=Gtk.Justification.CENTER)
            ico = {"sent": "sent", "accepted": "accepted", "hello": "hello", "said": "hello", "followed": "followed"}[key]
            head = H(icon(ico, 15, "peach" if key == "hello" else None), L(name, "k-colt"), spacer(), L(len(people), "k-tiny"),
                     spacing=7, cls="k-colh")
            box = V(head, scroll(col), spacing=4, cls="k-colm")
            if self.nsite == "linkedin" and c == self.ncol and self.nfrom:
                box.add_css_class("focus")
            click(head, lambda c=c: self._pick_col(c))
            board.attach(box, c, 0, 1 if self.nsite == "linkedin" else 4, 1)
        return board

    def _problem(self, text):
        """Something Kīrti can't use, said in red where it matters."""
        return H(icon("failed", 14), grow(W(text, "k-notet", chars=90)), spacing=8, cls="k-note-red")

    def _empty_net(self, key, col):
        bits = [f"“{self.query['Network']}”"] if self.query["Network"] else []
        if self.kindf["Network"] != "all":
            bits.append(CAT_NAME[self.kindf["Network"]].lower())
        if bits:
            return f"No one in {col} for {', '.join(bits)}."
        return {"sent": "No one waiting. Space r runs today's outreach.",
                "accepted": "No one has accepted yet.",
                "hello": "No one to greet: who accepts lands here, and the next outreach says hello.",
                "said": "No hellos yet: the daily outreach sends them.",
                "followed": "No X follows yet. Space r runs today's outreach."}.get(key, f"No one in {col}.")

    def _bcard(self, p, c, i):
        card = H(self._avatar(p, 34), grow(V(L(p["name"] or p["key"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                                            H(icon(p["category"] or "community", 11), L(p["headline"], "k-tiny",
                                                                                         ellipsize=Pango.EllipsizeMode.END),
                                              spacing=4), spacing=0)), spacing=9, cls="k-bcard")
        card.set_tooltip_text(p["why"] or "")
        self._card((c, i), card)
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
            row = V(L(r.get("name", ""), "k-rowt"), L(r.get("text", "")[:140], "k-tiny", wrap=True, lines=2, max_width_chars=44,
                                                       ellipsize=Pango.EllipsizeMode.END), spacing=2, cls="k-poprow")
            click(row, lambda r=r: (pop.popdown(), self._open_link(r.get("url"))))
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
            self._say("Nothing left to send: today's or this week's limit is used up", "bad", 5)
            return
        self._ask(f"Run today's outreach? Up to {left} LinkedIn requests in your browser, X follows, and a hello "
                  "to who accepted.", lambda: self._do("outreach"), yes="Run outreach")

    def v_outreach(self, _n, _a):
        self._outreach()

    def _engage(self):
        try:
            d = netcfg.data_dir()
        except netcfg.NetConfigError:
            return []
        for f in (d / "engage.json", *sorted(d.glob("reports/*engage*.json"), reverse=True)):
            try:
                v = json.loads(f.read_text())
                return [r for r in v if isinstance(r, dict)] if isinstance(v, list) else []
            except (OSError, json.JSONDecodeError):
                continue
        return []

    def _person_sheet(self, p):
        st = M.pstate(p)
        close = self._closebtn()
        sub = " · ".join(x for x in (p["headline"], p["company"]) if x)
        head = H(self._avatar(p, 48), grow(V(L(p["name"] or p["key"], "k-stitle", ellipsize=Pango.EllipsizeMode.END),
                                             L(sub, "k-tiny", ellipsize=Pango.EllipsizeMode.END, max_width_chars=50), spacing=0)),
                 H(icon(p["category"] or "community", 15), L(WORD.get(p["category"], "Person")), spacing=6, cls="k-pill"),
                 H(icon(st, 15), L(WORD[st]), spacing=6, cls="k-pill"), close, spacing=12, cls="k-shead")
        for w in (head.get_first_child().get_next_sibling().get_next_sibling(), close.get_prev_sibling()):
            w.set_valign(Gtk.Align.CENTER)
        why = V(L("WHY KĪRTI PICKED THEM", "k-sech"), W(p["why"] or "—", "k-body", chars=40), spacing=6, cls="k-sec")
        score = p["score"] or 0
        why.append(H(L("fit", "k-tiny"), grow(bar(min(1, score / 100), "k-bar", "high" if score >= 80 else "")), L(score, "k-num"),
                     spacing=8))
        about = V(L("ABOUT", "k-sech"), spacing=4, cls="k-sec")
        for a, b in (("Role", p["headline"]), ("Where", p["company"] or "—"), ("Found on", SN.get(p["platform"], p["platform"])),
                     ("Kind", WORD.get(p["category"], "—"))):
            about.append(H(L(a, "k-tiny", width_chars=10), L(b or "—", "k-body", ellipsize=Pango.EllipsizeMode.END), spacing=8))
        left = V(why, about, spacing=10)
        if p["note"]:
            left.append(V(L("THE NOTE YOU SENT", "k-sech"), W(f"“{p['note']}”", "k-body", "dim", chars=40), spacing=6, cls="k-sec"))
        tl = V(L("TIMELINE", "k-sech"), spacing=4, cls="k-sec")
        tl.append(H(icon("followed" if p["platform"] == "x" else "sent", 15),
                    grow(L("Followed on X" if p["platform"] == "x" else "Request sent" + (" with a note" if p["note"] else ""))),
                    L(ago(dt(p["first_ts"])), "k-tiny"), spacing=8, cls="k-wrow"))
        if st in ("accepted", "hello"):
            tl.append(H(icon("accepted", 15), grow(L("Accepted")), L(ago(dt(p["last_ts"])), "k-tiny"), spacing=8, cls="k-wrow"))
        if st == "hello":
            tl.append(H(icon("hello", 15), grow(L("You said hello")), spacing=8, cls="k-wrow"))
        right = V(tl, spacing=10)
        if M.hello_worthy(p):
            right.append(H(icon("hello", 14), W("Accepted: the next outreach sends them a short, personal hello. Said it yourself? Space m h marks it.",
                                                "k-notet", chars=40), spacing=8, cls="k-note-peach"))
        right.append(grow(L(""), False, True))
        acts = [("Open profile", lambda: self._open_link(p["profile"]), "primary", "o")]
        if M.hello_worthy(p):
            acts.append(("I said hello", lambda: self._do("hello", p["key"]), "", "Space m h"))
        right.append(self._actbar(acts))
        body = H(grow(left), grow(right), spacing=14)
        body.set_homogeneous(True)
        body.add_css_class("k-sbody")
        box = V(head, grow(body, True, True), spacing=0, cls="k-sheet")
        box.set_size_request(int(self.width * self.scale * 0.86), int(self.height * self.scale * 0.72))
        return box

    # ═════════ IDEAS
    def _idea_list(self):
        args = (self.filt["Ideas"], self.kindf["Ideas"], self.query["Ideas"], self.sorts["Ideas"])
        return self._memo("ideas", args, lambda: M.idea_list(self.data["ideas"], *args))

    def _writing(self, i):
        return self.writing == i["id"] or i["state"] == "writing"

    def _ideas(self):
        ideas = self.data["ideas"]
        lst = self._idea_list()
        self.cur["Ideas"] = max(0, min(self.cur["Ideas"], len(lst) - 1))
        counts = self._memo("icounts", self.kindf["Ideas"], lambda: {key: sum(1 for i in ideas if M.idea_ok(i, key, self.kindf["Ideas"]))
                                                                    for key, _n in M.IDEA_FILTERS})
        segs = self._seg([(key, H(L(n), L(counts[key], "k-cnt"), spacing=4))
                          for key, n in M.IDEA_FILTERS], self.filt["Ideas"], lambda key: self._filter("Ideas", key),
                         "Filter (f: the next one)")
        kinds = self._seg([("all", "All")] + [(c, M.IDEA_KIND_LABEL[c]) for c in M.IDEA_KINDS],
                          self.kindf["Ideas"], lambda key: self._kind("Ideas", key), "Kind (t: the next one)")
        bar_ = H(segs, kinds, self._search("Ideas", "Search ideas  (/)"), self._sortbtn("Ideas"), spacing=8)
        nxt = next((i for i in sorted((i for i in ideas if i["state"] == "waiting" and i["kind"] != "work"),
                                      key=lambda i: -i["score"])), None)
        add = self._btn("Add an idea", lambda: self.v_add_idea(1, ""), "primary", "Space a i")
        filt = self.filt["Ideas"]
        if self.data["auto_on"]:
            auto = H(icon("check", 14), L("Kīrti writes the best idea itself each morning at 10:30 when the week has room · next:",
                                          "k-tiny", ellipsize=Pango.EllipsizeMode.END),
                     L(M.short(nxt["title"]) if nxt else "—", "k-autob", ellipsize=Pango.EllipsizeMode.END, max_width_chars=30),
                     spacer(), add, spacing=8, cls="k-autoline")
        else:
            auto = H(icon("info", 14, "sub"), L("The daily run is off: turn it on in Settings → Automation, or press Space p w on an "
                                                "idea to write it now.", "k-tiny", ellipsize=Pango.EllipsizeMode.END),
                     spacer(), add, spacing=8, cls="k-autoline")
            auto.add_css_class("off")
        if filt in ("written", "dropped"):
            auto = None    # the daily run's line is for what waits
        if filt == "held":
            auto = H(icon("held", 14), W("Held: these name something on your private list, so Kīrti keeps them back. The words "
                                         "stay hidden here. Restore (Space p r) puts one back; Drop (Space p d) removes it.",
                                         "k-tiny", chars=110), spacer(), spacing=8, cls="k-autoline")
            auto.add_css_class("held")
        def cards():
            grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
            a = self._page_start("Ideas")
            for m, i in enumerate(lst[a:a + self.per["Ideas"]]):
                grid.attach(self._idea_card(i, a + m), m % 4, m // 4, 1, 1)
            fill(grid, len(lst) - a, 4)
            return grid
        if lst:
            content = self._listing(cards)
        elif self.query["Ideas"]:
            kind = M.IDEA_KIND_LABEL.get(self.kindf["Ideas"], "").lower()
            content = W(M.no_match(f"{kind} ideas".strip(), self.query["Ideas"], dict(M.IDEA_FILTERS)[filt]), "k-empty",
                        xalign=0.5, justify=Gtk.Justification.CENTER)
        else:
            text = {"waiting": "No ideas waiting. Space a i adds one; the daily run finds new ones in your public repos.",
                    "written": "Nothing written yet: Space p w on a waiting idea writes its posts.",
                    "held": "Nothing held: no idea names anything on your private list.",
                    "dropped": "Nothing dropped."}[self.filt["Ideas"]]
            content = W(text, "k-empty", xalign=0.5, justify=Gtk.Justification.CENTER)
        return V(*[w for w in (bar_, auto, scroll(content)) if w is not None], spacing=10)

    def _idea_card(self, i, n):
        tool = i["tool"] or "work"
        cov = self._cover(tool, 98, glyph=54, cls=("center",))
        kind = icon(i["kind"] if i["kind"] in M.IDEA_KINDS else "release", 15)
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
        title = M.short(i["title"]) if i["state"] != "held" or i["title"] else "Names something private"
        card = V(cov, L(title, "k-ititle", ellipsize=Pango.EllipsizeMode.END, max_width_chars=24, tooltip_text=title),
                 L(tool, "k-tiny"), spacing=4, cls="k-icard")
        card.set_tooltip_text(f"{KIND_NAME.get(i['kind'], i['kind'])} · {tool} · score {i['score']}")
        if self._writing(i):
            card.append(L("Writing…", "k-writing"))
        elif i["state"] == "held":
            card.append(H(icon("held", 12), L("names something private", "k-heldt"), spacing=5))
        self._card(n, card)
        click(card, lambda n=n: self._open_item("Ideas", n))
        return card

    def _idea_sheet(self, i):
        tool = i["tool"] or "work"
        work = i["kind"] == "work"
        held = i["state"] == "held"
        try:
            src = json.loads(i["source"] or "{}")
        except json.JSONDecodeError:
            src = {}
        banner = self._cover(tool, 150, glyph=104, cls=("banner",))
        close = self._closebtn()
        close.set_halign(Gtk.Align.END)
        close.set_valign(Gtk.Align.START)
        close.set_margin_top(12)
        close.set_margin_end(12)
        banner.add_overlay(close)
        score = ui.ring(i["score"] / 100, "green" if i["score"] >= 80 else "gray", size=26, width=3,
                        child=L(i["score"], "k-tinyb", xalign=0.5))
        meta = H(H(icon(i["kind"] if i["kind"] in M.IDEA_KINDS else "release", 13),
                   L(KIND_NAME.get(i["kind"], i["kind"])), spacing=5, cls="k-kpill"),
                 L(" · ".join(x for x in (tool, src.get("tag"), f"found {ago(dt(i['created']))}" if i["created"] else "") if x),
                   "k-bmeta"),
                 H(score, L("Top pick" if i["score"] >= 80 else "Worth a post" if i["score"] >= 65 else "Maybe later", "k-bmeta"),
                   spacing=6, cls="k-scorepill"), spacing=8)
        title = M.short(i["title"]) or "An idea that names something private"
        ttl = V(meta, W(title, "k-btitle", chars=40), spacing=6)
        ttl.set_valign(Gtk.Align.END)
        ttl.set_margin_start(22)
        ttl.set_margin_bottom(16)
        ttl.set_margin_end(180)
        banner.add_overlay(ttl)
        facts = V(L("WHAT HAPPENED", "k-sech"), spacing=8)
        lines = [ln.lstrip("-•* ").strip() for ln in (i["detail"] or "").splitlines() if ln.strip()
                 and not ln.strip().endswith(":")][:6] or [title]
        for ln in lines:
            facts.append(H(L("●", "k-fdot"), W(ln[:220], "k-fact", chars=44), spacing=10))
        chips = H(spacing=6)
        for s in [f"tag {src['tag']}" if src.get("tag") else "", f"commit {src['commit']}" if src.get("commit") else "",
                  "CHANGELOG" if i["kind"] in ("release", "feature") else "", "added by you" if not src else ""]:
            if s:
                chips.append(H(icon("source", 12), L(s, "k-tiny"), spacing=4, cls="k-srcchip"))
        facts.append(chips)
        dropped = i["state"] == "dropped"
        becomes = V(L("WHY IT'S HELD" if held else "IF YOU RESTORE IT" if dropped else "YOU'LL WRITE IT" if work
                      else "IT BECOMES", "k-sech"), spacing=8)
        if dropped:
            becomes.append(H(icon("restore", 16),
                             W("Restore puts it back in Waiting: " + ("it's yours to write, as before." if work else
                               "the daily run may write it again (both versions and a card), then it waits for your OK."),
                               "k-notet", chars=44), spacing=10, cls="k-note-gray"))
        elif held:
            becomes.append(H(icon("held", 16), W("Held: it names something on your private list (the words stay hidden here). "
                                                 "Restore puts it back in Waiting once you've taken them out; Drop removes it.",
                                                 "k-notet", chars=44), spacing=10, cls="k-note-yellow"))
        elif work:
            becomes.append(H(icon("work", 16), W("A work lesson: Kīrti doesn't write about work, so this one is yours to write. "
                                                 "Whatever you post is checked for private names first.", "k-notet", chars=44),
                             spacing=10, cls="k-note-gray"))
        else:
            for sm, cls_, t, sub in (("in", "k-li", "LinkedIn post", "the full story; its opening fits before “see more”"),
                                     ("𝕏", "k-x", "X post", f"one idea, under {M.writer.X_LIMIT} · link in a reply")):
                becomes.append(H(L(sm, "k-sm", "big", cls_, xalign=0.5), V(L(t, "k-rowt"), L(sub, "k-tiny"), spacing=0),
                                 spacing=12, cls="k-bv"))
            _, lg = art.look(tool)
            becomes.append(H(logo(lg, 30) if lg else L("▣"), V(L("Card image", "k-rowt"), L(f"in {tool}'s colours", "k-tiny"),
                                                               spacing=0), spacing=12, cls="k-bv"))
            then = {"off": "waits in Posts as a draft", "ask": "waits in Posts for your OK",
                    "veto": f"is scheduled at the next free slot, with a notice {self.data['settings'].get('notice_hours', 12)} h before",
                    "full": "is scheduled at the next free slot and goes out on its own"}.get(
                self.data["settings"].get("auto_level", "veto"), "waits in Posts")
            becomes.append(W(f"Every claim cites the sources. The story then {then}.", "k-tiny", chars=44))
        if self._writing(i):
            becomes.append(H(L("●", "k-pulse"), L("Writing both versions… (claude, read-only in the repo)", "k-writing"), spacing=8))
        body = H(grow(facts), grow(becomes), spacing=22, cls="k-ibody")
        body.set_homogeneous(True)
        acts = []
        if self.writing == i["id"]:
            pass
        elif self._writing(i):   # written elsewhere, or a write that was killed: Restore takes it back
            acts = [("Restore", lambda: self._idea_do("restore", i["id"]), "", "Space p r")]
        elif held:
            acts = [("Restore", lambda: self._idea_do("restore", i["id"]), "primary", "Space p r"),
                    ("Drop", lambda: self._idea_do("drop", i["id"]), "danger", "Space p d")]
        elif i["state"] == "waiting":
            acts = [("Write it myself" if work else "Write both versions",
                     (lambda: self._say("Write it in a terminal: kirti add --kind work", "", 8)) if work
                     else (lambda: self.v_write(1, "")), "primary", "" if work else "Space p w"),
                    ("Later", lambda: self._idea_do("later", i["id"]), "", "Space p l"),
                    ("Drop", lambda: self._idea_do("drop", i["id"]), "danger", "Space p d")]
        elif i["state"] == "written":
            acts = [("Open the story in Posts", lambda: self._story_for_idea(i["id"]), "primary", "o")]
        else:
            acts = [("Restore", lambda: self._idea_do("restore", i["id"]), "primary", "Space p r")]
        foot = self._actbar(acts)
        foot.add_css_class("k-ifoot")
        box = V(banner, grow(body, True, True), foot, spacing=0, cls="k-sheet")
        box.set_size_request(int(self.width * self.scale * 0.8), int(self.height * self.scale * 0.8))
        return box

    def _story_for_idea(self, iid):
        s = next((s for s in self.data["stories"] if s.source.get("idea") == iid), None)
        if s:
            self._goto_story(s.id)
        else:
            self._say("Its story isn't in the store", "bad", 4)

    def _idea_do(self, what, iid):
        self._set_sheet(None, rebuild=False)
        self._do(what, iid)

    def _add_sheet(self):
        e = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        e.add_css_class("k-addtext")
        e.set_size_request(-1, 120)
        e.set_top_margin(10)
        e.set_bottom_margin(10)
        e.set_left_margin(12)
        e.set_right_margin(12)
        self._add_box = e
        field = Gtk.Box()
        field.add_css_class("k-addfield")
        field.append(grow(e, True, True))
        box = V(H(L("Add an idea", "k-stitle"), spacer(), L("Enter adds · Shift+Enter new line · Esc cancels", "k-tiny"),
                  spacing=8),
                W("A lesson from work, a note, a link. The first line is its title. Never a client's, company's or person's "
                  "name: Kīrti holds an idea that names anything on your private list.", "k-tiny", chars=70),
                field, self._actbar([("Add idea", self._save_idea, "primary", "Enter")]), spacing=10, cls="k-sheet")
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
            self._say("Type the idea first", "bad", 3)
            return
        self.set_vim_mode("normal")
        self._set_sheet(None, rebuild=False)
        self._do("idea", text, "--kind", "work")

    # ═════════ SETTINGS
    LEVELS, LI_SLOTS, X_SLOTS = M.LEVELS, M.LI_SLOTS, M.X_SLOTS

    def _fields(self, sec=None):
        """The editable fields of a section, in order: (key, kind, args). The keyboard
        walks them while editing: j / k pick one, h / l change it, Enter toggles."""
        return M.fields(self.cur["Settings"] if sec is None else sec, self._tools(), self._saved_or_draft)

    def _tools(self):
        return sorted({i["tool"] for i in self.data["ideas"] if i["tool"]} | {s.tool for s in self.data["stories"] if s.tool != "work"})

    def _saved(self, key):
        """What a setting is now, before this edit."""
        if key == "auto_on":
            return "1" if self.data["auto_on"] else "0"
        if key.startswith("net."):
            v = self.data["net"].get(key[4:], M.NET_DEFAULTS.get(key[4:], ",".join(CATS) if key == "net.categories" else ""))
            return ",".join(v) if isinstance(v, list) else str(v)
        return str(self.data["settings"].get(key, ""))

    def _saved_or_draft(self, key):
        return self._val(key) if self.data else ""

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
            top.append(spacer())
            if n:
                top.append(L(f"{n} unsaved", "k-unsaved"))
            top.append(self._btn("Save", self._save, "primary", "Ctrl+S"))
            top.append(self._btn("Discard", self._discard, "", "Esc"))
        else:
            top.append(spacer())
            top.append(H(icon("lock", 13, "sub"), L("read-only", "k-tiny"), spacing=4))
            if self._fields():
                top.append(self._btn("Edit", self._edit, "", "Enter"))
        right = V(top, scroll(page), spacing=6)
        grow(right, True, True)
        return H(nav, right, spacing=14)

    def _row(self, key, label, note, ctl):
        text = V(L(label, "k-rowt") if isinstance(label, str) else label, spacing=0)
        if note:
            text.append(W(note, "k-tiny", chars=60))
        text.set_valign(Gtk.Align.CENTER)
        ctl.set_valign(Gtk.Align.CENTER)
        r = H(grow(text), ctl, spacing=14, cls="k-srow")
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

    def _ro(self, text, *cls):
        return L(text, "k-ro", *cls)

    def _round(self, ic, fn):
        b = Gtk.Button()
        b.add_css_class("k-stepb")
        b.set_child(icon(ic, 14, "text", tip=False))
        b.set_can_focus(False)
        b.connect("clicked", lambda *_: fn())
        return b

    def _stepper(self, key, unit):
        step, lo, hi = M.step_range(key)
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
                                            ("ask", "Ask", "Kīrti writes drafts; each waits for your OK.", "ask", "blue"),
                                            ("veto", "Veto", (f"Writes and schedules on its own; a notice {self._val('notice_hours')} h "
                                             "before each post lets you skip it."), "veto", "green"),
                                            ("full", "Full", "Writes, schedules and posts with no notice.", "full", "peach")):
            c = V(H(icon(ic, 20, colour), L(name, "k-lvn"), spacing=8), W(text, "k-tiny", chars=24), spacing=8, cls="k-lvl")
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
            steps.append(("ask", "Waits for you", "you give it your OK"))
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
                            self._row("notice_hours", "Notice before a post", "so you can skip it", self._stepper("notice_hours", "h")),
                            self._row("late_grace_hours", "A missed slot moves on", "if the laptop slept through it by more than",
                                      self._stepper("late_grace_hours", "h")))]

    def _s_schedule(self):
        days = [d.strip() for d in self._val("days").split(",") if d.strip()]
        chips = H(spacing=5)
        for i, (d, letter) in enumerate(zip(M.DAYS, "MTWTFSS")):
            c = L(letter, "k-dchip", xalign=0.5)
            if d in days:
                c.add_css_class("on")
            self._sub_cls(c, "days", i)
            click(c, lambda d=d: self._toggle_set("days", d) if self.editing else self._ro_hint())
            chips.append(c)
        week = Gtk.Grid(column_spacing=6, column_homogeneous=True)
        for n, (d, name) in enumerate(zip(M.DAYS, ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))):
            col = V(L(name, "k-rowt"), spacing=4, cls="k-wkd")
            if d in days:
                col.add_css_class("on")
                col.append(L(f"in {self._val('slot.linkedin')}", "k-wkp", "li"))
                col.append(L(f"𝕏 {self._val('slot.x')}", "k-wkp", "x"))
            else:
                col.append(L("—", "k-tiny"))
            week.attach(col, n, 0, 1, 1)
        return [self._glass(self._row("days", "Posting days", "Kīrti posts only on these", chips),
                            self._row("per_week", "Posts a week", "per site, at most one a day", self._stepper("per_week", "per site")),
                            self._row("slot.linkedin", H(L("in", "k-sm", "k-li", xalign=0.5), L("LinkedIn", "k-rowt"), spacing=8),
                                      "its usual best hour", self._chips("slot.linkedin", M.LI_SLOTS)),
                            self._row("slot.x", H(L("𝕏", "k-sm", "k-x", xalign=0.5), L("X", "k-rowt"), spacing=8), "its usual best hour",
                                      self._chips("slot.x", M.X_SLOTS))),
                V(L("YOUR WEEK", "k-sech"), week, L(f"Up to {self._val('per_week')} posts a week on each site, on {len(days)} days.",
                                                     "k-tiny"), spacing=8, cls="k-scard")]

    def _toggle_set(self, key, item):
        """Turn one item of a list setting on or off (days, tools off, kinds)."""
        self._put(key, M.toggle_in(self._val(key), item, {"days": M.DAYS, "net.categories": CATS}.get(key)))

    def _s_writer(self):
        off = {t for t in self._val("tools_off").split(",") if t}
        tools = self._tools()
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        for n, t in enumerate(tools):
            _, lg = art.look(t)
            tile = H(logo(lg, 24) if lg else L("▣"), grow(L(t, "k-rowt", ellipsize=Pango.EllipsizeMode.END)),
                     icon("check", 14) if t not in off else L("off", "k-tiny"), spacing=8, cls="k-tool")
            if t in off:
                tile.add_css_class("off")
            self._sub_cls(tile, "tools_off", n)
            click(tile, lambda t=t: self._toggle_set("tools_off", t) if self.editing else self._ro_hint())
            grid.attach(tile, n % 5, n // 5, 1, 1)
        voice = self._btn("voice.md", self._open_voice, "", "Enter" if self._here("voice") else "")
        card = V(H(L("TOOLS KĪRTI POSTS ABOUT", "k-sech"), spacer(),
                   L(f"public repos only · {len(tools) - len(off & set(tools))} on", "k-tiny")), grid, spacing=8, cls="k-scard")
        if not tools:
            card.append(W("No tools yet: the daily run finds your public repos.", "k-tiny", chars=60))
        if self._here("tools_off"):
            card.add_css_class("cur")
            self._cursor_w = card
        return [self._glass(self._row("write_min_score", "Writes ideas scoring at least", "releases score highest, then features and lessons",
                                      self._stepper("write_min_score", "")),
                            self._row("tool_gap_days", "Between two posts about one tool", "so every tool gets its turn",
                                      self._stepper("tool_gap_days", "days")),
                            self._row("harvest_days", "A new repo: look back", "the first time Kīrti reads it",
                                      self._stepper("harvest_days", "days")),
                            self._row("voice", "Your voice", "how you write; the writer follows it (Enter opens it)", voice)),
                card]

    def _open_voice(self):
        self._open((slots.paths.config_dir() / "voice.md").as_uri())

    def _open_private(self):
        self._open((slots.paths.config_dir() / "private.txt").as_uri())

    def _s_network(self):
        rows = [self._row(f"net.{key}", a, b, self._stepper(f"net.{key}", unit)) for key, a, b, unit in (
            ("linkedin_per_day", "LinkedIn requests a day", "a safe pace", "a day"),
            ("linkedin_per_week", "LinkedIn requests a week", "the target: 100; LinkedIn warns past it", "a week"),
            ("linkedin_per_run", "LinkedIn requests a run", "one sitting of the network skill", "a run"),
            ("x_per_day", "X follows a day", "a safe pace", "a day"),
            ("x_per_week", "X follows a week", "the target: 100", "a week"),
            ("notes_per_month", "Notes a month", "your plan's personalised invitations", "a month"),
            ("hellos_per_day", "Hellos a day", "a short message to each person who accepted", "a day"),
            ("min_score", "Reach people scoring at least", "how well they fit your direction", ""))]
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
        open_cfg = self._btn("Open network.toml", lambda: self._open(M.network_toml().as_uri()))
        bad = [self._problem(f"network.toml can't be used: {self.data['net_problem']}")] if self.data.get("net_problem") else []
        return [*bad, self._glass(*rows), who,
                V(L("YOUR DIRECTION", "k-sech"), tags,
                  H(W("Shared with the network skill: it reads these limits on its next run.", "k-tiny", chars=50), spacer(), open_cfg),
                  spacing=8, cls="k-scard")]

    def _s_privacy(self):
        n = self.data["private"]
        bad = [self._problem(f"{x}: a post can't be checked against it until it reads") for x in self.data["private_unreadable"]]
        return [*bad, V(H(icon("lock", 22, "peach"), V(L("Private words", "k-rowt"), W(
            "A post or idea that names any of them is held for you, whatever the automation level. They're never shown "
            "on screen and never put in a repo.", "k-tiny", chars=70), spacing=2), spacing=14),
            self._row("private", "Your list and git's private patterns",
                      f"{M.tilde(paths.config_dir() / 'private.txt')} · ~/.config/git/private-patterns",
                      H(self._ro(f"{n} word{'s' if n != 1 else ''}"), self._btn("Open", self._open_private, "",
                                                                                 "Enter" if self._here("private") else ""),
                        spacing=8)),
            self._row(None, "Work lessons", "Kīrti never writes about work: you do", H(icon("check", 14), self._ro("always"), spacing=6)),
            spacing=8, cls="k-scard")]

    def _s_accounts(self):
        if self._doctor is None:
            self._doctor = []
            self.background(lambda: subprocess.run(kirti("doctor"), capture_output=True, text=True, check=False, timeout=60),
                            self._doctored)
        lines = self._doctor or []
        h = (self.data["settings"].get("x_handle") or "").lstrip("@")

        def acc(sm, cls_, name, who, *names):
            ok = M.account_state(lines, *names)
            if ok is None:
                state = H(icon("soon", 15, "yellow"), L("checking…" if self._doctor == [] else "not checked", "k-warnt"), spacing=6)
            elif ok:
                state = H(icon("check", 15), L("checked", "k-ok"), spacing=6)
            else:
                state = H(icon("failed", 15, "yellow"), L("needs a look", "k-warnt"), spacing=6)
            return H(L(sm, "k-sm", "big", cls_, xalign=0.5), grow(V(L(name, "k-rowt"), L(who, "k-tiny"), spacing=0)),
                     state, spacing=14, cls="k-acc")
        problems = M.doctor_problems(lines)
        box = V(acc("in", "k-li", "LinkedIn", "your profile · posts, reach, outreach", "linkedin"),
                acc("𝕏", "k-x", "X", (f"@{h}" if h else "X handle not set") + " · posts, reach, follows" + (" (posting by hand)" if M.x_by_hand() else ""),
                    "x", "x_handle"),
                acc("◇", "k-sut", "sutradhar", "Kīrti works in your own browser: no passwords, no API keys", "sutradhar"),
                spacing=0, cls="k-scard")
        out = [box, self._glass(self._row("x_handle", "Your X handle", "finds a new X post's link and its reach",
                                          self._handle_field()))]
        if problems:
            out.append(V(*[W(p, "k-warnt", chars=80) for p in problems[:4]], spacing=4, cls="k-note-yellow"))
        out.append(H(icon("info", 15, "sub"), W("Signing in happens in your browser. Kīrti never sees or keeps a password. "
                                                "The states come from kirti doctor.", "k-tiny", chars=80), spacing=10,
                     cls="k-note-gray"))
        return out

    def _handle_field(self):
        v = self._val("x_handle").lstrip("@")
        if self._typing == "x_handle":
            e = Gtk.Entry(text=v, placeholder_text="my_handle", width_chars=18)
            e.add_css_class("k-search")
            e.add_css_class("k-field")
            self._field_entry = e
            GLib.idle_add(lambda: (e.get_root() is not None and self.set_vim_mode("insert"), False)[-1])
            return H(L("@", "k-ro"), e, spacing=4)
        if self.editing and self._here("x_handle"):
            return H(self._ro(f"@{v}" if v else "not set", "" if v else "k-warnt"), L("Enter types it", "k-tiny"), spacing=10)
        return self._ro(f"@{v}" if v else "not set", "" if v else "k-warnt")

    def _handle_done(self, keep):
        """Enter keeps what was typed (if it's a valid handle), Esc drops it; back to NORMAL either way."""
        e, self._typing = self._field_entry, None
        if keep and e is not None:
            text = e.get_text().strip().lstrip("@")
            bad = M.handle_problem(text) if text else None
            if bad:
                self._typing = "x_handle"
                self._say(bad, "bad", 5)
                return
            self.draft["x_handle"] = text
        self.set_vim_mode("normal")
        self._rebuild()

    def _doctored(self, r):
        self._doctor = M.doctor_lines(r.stdout) if not isinstance(r, Exception) else [(False, f"kirti doctor: {r}")]
        if self.tab == "Settings" and self.SECTIONS[self.cur["Settings"]][0] == "Accounts":
            self._rebuild()

    def _s_about(self):
        try:
            info = tomllib.loads((ROOT / "site.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError):
            info = {}
        from . import __version__
        verse = V(L(info.get("shloka", ""), "k-verse", wrap=True), W(info.get("shloka_meaning", ""), "k-tiny", chars=70),
                  L(info.get("shloka_source", ""), "k-tiny"), spacing=6)
        verse.set_valign(Gtk.Align.CENTER)
        return [H(logo(ROOT / "assets" / "logo.svg", 84), verse, spacing=20, cls="k-scard"),
                self._glass(self._row(None, "Version", "", self._ro(__version__)),
                            self._row(None, "Website", "", self._ro("kirti.theyashsawarkar.dev")),
                            self._row(None, "Store", "", self._ro(M.tilde(paths.db_path()))))]

    def _sec(self, n):
        self._typing = None
        GLib.idle_add(lambda: (self._hints_changed(), False)[-1])   # Enter edits only where there's a field
        self.cur["Settings"] = max(0, min(len(self.SECTIONS) - 1, n))
        self.fcur = self.fsub = 0
        self._rebuild()

    def _ro_hint(self):
        self._say("Read-only: press Enter (or Edit) to change settings", "", 4)

    def _hints_changed(self):
        if self.panel and hasattr(self.panel, "refresh_hints"):
            self.panel.refresh_hints()

    def _edit(self):
        if not self._fields():
            self._say(f"Nothing to change in {self.SECTIONS[self.cur['Settings']][0]}", "", 3)
            return
        self.editing, self.draft, self.fcur, self.fsub = True, {}, 0, 0
        self._rebuild()
        self._hints_changed()

    def _discard(self):
        self._typing = None
        n = sum(1 for key in self.draft if self._changed(key))
        self.editing, self.draft = False, {}
        if n:
            self._say(f"Discarded {n} change{'s' if n != 1 else ''}", "", 3)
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
        elif kind == "text":   # Enter types it (INSERT); Enter again keeps it, Esc drops it
            self._typing = key
            self._rebuild()
        elif kind == "step":   # a number: h / l change it; Enter moves on
            last = self.fcur >= len(f) - 1
            if not last:
                self._field_move(1)
            self._say("h / l change a number" + ("" if last else "; Enter moved to the next field"), "", 4)

    def _save(self):
        self._typing = None
        changes = [(key, v) for key, v in self.draft.items() if self._changed(key)]
        self.editing, self.draft = False, {}
        self._hints_changed()
        if not changes:
            self._say("Nothing changed", "", 3)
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
                    last = ((r.stderr or r.stdout).strip().splitlines() or ["failed"])[-1]
                    bad.append(f"{key}: {last.removeprefix('kirti: ')}")
            return len(changes), bad

        def done(r):
            if isinstance(r, Exception):
                self._say(f"Couldn't save: {r}", "bad", 10)
            elif r[1]:
                self._say("Not saved: " + "; ".join(r[1]), "bad", 10)
            else:
                self._say(f"Saved {r[0]} change{'s' if r[0] != 1 else ''}", "ok", 4)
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
        if kind == "edit":
            s = next((s for s in self.data["stories"] if s.id == ref), None)
            return self._edit_sheet(s) if s else None
        return None

    # ───────── the editor: a version's text (or both), checked as you type; Ctrl+S saves, Esc discards
    def _edit_sheet(self, s):
        sw, sh = int(self.width * self.scale * 0.92), int(self.height * self.scale * 0.82)
        vs = [p for p in s.v.values() if p["id"] in self._edit_ids] or [s.v.get(self.site) or next(iter(s.v.values()))]
        old = self._editors
        self._editors = {}
        cols = H(spacing=14)
        cols.set_homogeneous(True)
        for p in vs:
            tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
            tv.add_css_class("k-addtext")
            for side in ("top", "bottom", "left", "right"):
                getattr(tv, f"set_{side}_margin")(12)
            text = old[p["id"]].get_buffer().get_property("text") if p["id"] in old else p["text"]
            tv.get_buffer().set_text(text)
            self._edit_orig.setdefault(p["id"], p["text"])
            field = Gtk.Box()
            field.add_css_class("k-addfield")
            field.append(grow(scroll(tv), True, True))
            grow(field, True, True)
            count, advice = L("", "k-tiny"), L("", "k-warnt", wrap=True, xalign=0, max_width_chars=50)
            tv.get_buffer().connect("changed", lambda b, p=p, c=count, a=advice: self._edit_check(p, b, c, a))
            self._edit_check(p, tv.get_buffer(), count, advice)
            self._editors[p["id"]] = tv
            mark = L(SG[p["site"]], "k-sm", f"k-{'li' if p['site'] == 'linkedin' else 'x'}", xalign=0.5)
            cols.append(V(H(mark, L(SN[p["site"]], "k-rowt"), spacer(), count, spacing=8), field, advice, spacing=8))
        head = H(L(f"Edit · {s.topic}", "k-stitle", ellipsize=Pango.EllipsizeMode.END, max_width_chars=60), spacer(),
                 L("typing: Esc stops · NORMAL: Esc discards", "k-tiny"), self._closebtn(), spacing=12, cls="k-shead")
        foot = self._actbar([("Save", self._edit_save, "primary", "Ctrl+S"), ("Discard", self._edit_discard, "", "Esc")])
        foot.add_css_class("k-sfoot")
        body = V(cols, spacing=0, cls="k-sbody")
        grow(body, True, True)
        box = V(head, body, foot, spacing=0, cls="k-sheet")
        box.set_size_request(sw, sh)
        first = next(iter(self._editors.values()))
        GLib.idle_add(lambda: (first.get_root() is not None and (first.grab_focus(), self.set_vim_mode("insert")), False)[-1])
        return box

    def _edit_check(self, p, buf, count, advice):
        """The live checks: length against the site's limit, and private words as advice (never the words)."""
        text = buf.get_property("text")
        if p["site"] == "x":
            n, lim, what = M.writer.x_weight(text), M.writer.X_LIMIT, "weighted"
        else:
            n, lim, what = len(text), M.writer.LI_LIMIT, "characters"
        count.set_label(f"{n:,} / {lim:,} {what}")
        for c in ("k-ok", "k-badt"):
            count.remove_css_class(c)
        count.add_css_class("k-ok" if n <= lim else "k-badt")
        hits = privacy.matches(text, generic=p["kind"] == "work")
        fold = p["site"] == "linkedin" and len(text) > M.writer.LI_FOLD and "\n" not in text[:M.writer.LI_FOLD]
        notes = ([f"Names {', '.join(hits)}: it will be held for you to look at"] if hits else []) + \
            (["The opening runs past “see more”: a line break in the first 210 characters helps"] if fold else [])
        advice.set_label("\n".join(notes))
        advice.set_visible(bool(notes))

    def _edit_changed(self):
        return {pid: tv.get_buffer().get_property("text") for pid, tv in self._editors.items()
                if tv.get_buffer().get_property("text") != self._edit_orig.get(pid)}

    def _edit_save(self):
        changed = self._edit_changed()
        if not changed:
            self._say("Nothing changed", "", 3)
            return
        if any(not t.strip() for t in changed.values()):
            self._say("A post can't be empty", "bad", 4)
            return
        self.set_vim_mode("normal")
        self._edit_close()
        for pid, text in changed.items():
            self._do("edit", pid, "--text", "-", stdin=text, then=lambda res, pid=pid, text=text: self._edit_held(res, pid, text))

    def _edit_held(self, res, pid, text):
        """Saved but held (the check found something private or secret): you may say it's fine."""
        if not isinstance(res, Exception) and res.returncode == 1 and "and held" in (res.stdout or ""):
            self._ask(f"Save #{pid} anyway?", lambda: self._do("edit", pid, "--text", "-", "--force", stdin=text),
                      detail="It was saved but held: the check found something private or secret. Only if you looked "
                             "and it's fine.", yes="Save anyway", danger=True)

    def _edit_discard(self):
        if self._edit_changed():
            self._ask("Discard your changes to the text?", self._edit_close, yes="Discard", danger=True)
        else:
            self._edit_close()

    def _edit_close(self):
        """Back to the story the editor was opened from (same version and scope)."""
        story = self.sheet[1] if self.sheet and self.sheet[0] == "edit" else None
        self._editors, self._edit_orig, self._edit_ids = {}, {}, []
        self.set_vim_mode("normal")
        self._set_sheet(("story", story) if story is not None else None)

    def _listing(self, cards):
        """A list's cards in a holder that can be built again alone (G, gg: only the cards, not the page)."""
        holder = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        grow(holder, True, True)
        holder.append(cards())
        self._relist = (holder, cards)
        return holder

    def _swap_list(self):
        """Build a list's cards again (a new window of them) without the page around them."""
        if not self._relist or self._relist[0].get_root() is None:
            self._rebuild()
            return
        holder, cards = self._relist
        self._cards, self._cur_key, self._cursor_w = {}, None, None
        holder.remove(holder.get_first_child())
        holder.append(cards())
        if self._cursor_w is not None:   # once it's laid out
            GLib.timeout_add(40, self._reveal, self._cursor_w)

    def _page_start(self, tab):
        """The first card of the cursor's page."""
        per = max(1, self.per[tab])
        return self.cur[tab] // per * per

    def v_page(self, n, arg):
        """Ctrl+f / Ctrl+b: the next or previous page; the cursor keeps its place on the page."""
        if self.data is None or self.tab not in self.per or self.sheet:
            return
        items = self._items()
        if not items:
            return
        per = max(1, self.per[self.tab])
        i = self.cur[self.tab]
        d = max(1, n or 1) * (1 if arg.startswith("+") else -1)
        last_page = (len(items) - 1) // per
        page = max(0, min(last_page, i // per + d))
        if page == i // per:
            return
        self.cur[self.tab] = min(len(items) - 1, page * per + i % per)
        self._swap_list()

    def _fit(self):
        """As many cards per page as the list's space holds: worked out from the laid-out page (a card's
        height and the scroller's), so a full-screen panel shows more. Builds the cards again only if it changed."""
        tab = self.tab
        if tab not in self.per or self.data is None or not self._cards:
            return False
        self._watch_size()
        w = self._cursor_w or next(iter(self._cards.values()))
        sc = w.get_ancestor(Gtk.ScrolledWindow)
        if sc is None or w.get_root() is None:
            return False
        room = sc.get_height()
        mine = [w for key, w in self._cards.items() if tab != "Network" or (isinstance(key, tuple) and key[0] == self.ncol)]
        tops = []
        for c in mine:
            ok, b = c.compute_bounds(sc)
            if ok:
                tops.append((round(b.get_y()), b.get_height()))
        if room <= 0 or not tops or max(h for _y, h in tops) <= 0:
            self._fits += 1
            return self._fits < 20      # not laid out yet: once more, soon
        gap, cols = self.GAPS[tab], self._cols()
        rows_at = sorted({y for y, _h in tops})
        first = rows_at[0]
        # a row's pitch from where the rows really are (a card's frame and margins included), else its height
        pitch = (rows_at[-1] - first) / (len(rows_at) - 1) if len(rows_at) > 1 else max(h for _y, h in tops) + gap
        card = pitch - gap
        def fit(space):
            return max(1, int((space - first - card) // pitch) + 1)
        rows = fit(room)
        per = rows * cols
        if per != self.per[tab]:
            self.per[tab] = per
            if tab == "Network":
                self._rebuild()    # every column pages the same
            else:
                self._swap_list()
        return False

    def _watch_size(self):
        """The panel's size changing (full screen and back) fits the pages again."""
        surf = self.panel.get_surface() if self.panel and hasattr(self.panel, "get_surface") else None
        if surf is not None and surf is not self._surf:
            self._surf = surf
            surf.connect("notify::height", lambda *_a: GLib.timeout_add(120, self._refit))

    def _refit(self):
        self._fits = 0
        self._fit()
        return False

    def _filter(self, tab, key):
        self.filt[tab], self.cur[tab] = key, 0
        self._rebuild()
        self._hints_changed()   # Ideas' keys follow the filter (Held: restore, drop)

    def _kind(self, tab, key):
        self.kindf[tab], self.cur[tab] = key, 0
        self._rebuild()

    def _items(self, tab=None):
        tab = tab or self.tab
        return {"Posts": self._post_list, "Network": self._net_list, "Ideas": self._idea_list}.get(tab, list)()

    def _open_item(self, tab, i):
        self.cur[tab] = i
        items = self._items(tab)
        if not items or not 0 <= i < len(items):
            return
        it = items[i]
        if tab == "Posts":
            self.site, self.scope = ("linkedin" if "linkedin" in it.v else "x"), "this"
        self._set_sheet({"Posts": ("story", getattr(it, "id", None)),
                         "Network": ("person", it.get("key") if isinstance(it, dict) else None),
                         "Ideas": ("idea", it.get("id") if isinstance(it, dict) else None)}[tab])

    def _current(self):
        if self.sheet and self.sheet[0] == "story":
            return next((s for s in self.data["stories"] if s.id == self.sheet[1]), None)
        if self.sheet and self.sheet[0] == "person":
            return next((p for p in self.data["people"] if p["key"] == self.sheet[1]), None)
        if self.sheet and self.sheet[0] == "idea":
            return next((i for i in self.data["ideas"] if i["id"] == self.sheet[1]), None)
        items = self._items()
        i = self.cur.get(self.tab, 0)
        return items[i] if 0 <= i < len(items) else None

    # ───────── vim keys (kirti/vim.py): Vyom calls v_<verb>(count, arg)
    def keys(self, tab):
        return vim.keys(tab)

    def editables(self):
        return [w for w in (self._entry, self._add_box, self._field_entry, *self._editors.values()) if w is not None]

    def insert_target(self):
        ed = next((w for w in self._editors.values() if w.has_focus()), next(iter(self._editors.values()), None))
        return ed or self._add_box or self._field_entry or self._entry

    def tab_hints(self):
        # Esc is the footer's own (Vyom's "Esc back"): Kīrti doesn't repeat it.
        if self.sheet and self.sheet[0] == "story":
            s = self._current()
            two = s is not None and len(s.v) > 1
            return ([Hint("H L", "LinkedIn / X"), Hint("b", "this / both")] if two else []) + \
                [Hint("Space p", "act"), Hint("o", "open"), Hint("j k", "next post")]
        if self.sheet and self.sheet[0] == "edit":
            return [Hint("i", "type"), Hint("Ctrl+S", "save"), Hint("Esc", "discard")]
        if self.sheet and self.sheet[0] == "person":
            p = self._current()
            return [Hint("o", "profile")] + ([Hint("Space m h", "said hello")] if p and M.hello_worthy(p) else []) + \
                [Hint("j k", "next person")]
        if self.sheet and self.sheet[0] == "idea":
            i = self._current()
            st = i["state"] if isinstance(i, dict) else ""
            acts = {"waiting": [Hint("Space p w", "write"), Hint("Space p l", "later"), Hint("Space p d", "drop")],
                    "held": [Hint("Space p r", "restore"), Hint("Space p d", "drop")], "dropped": [Hint("Space p r", "restore")],
                    "written": [Hint("o", "its story")]}.get(st, [])
            return [*acts, Hint("j k", "next idea")]
        if self.sheet:
            return [Hint("Enter", "add"), Hint("Shift+Enter", "new line")]
        return {"Home": [Hint("h j k l", "tile"), Hint("Enter", "open it"), Hint("H L", "month"), Hint("R", "read reach")],
                "Posts": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("H L", "All · Needs you · …"), Hint("/", "search"),
                          Hint("s", "sort"), Hint("Ctrl+f Ctrl+b", "page")],
                "Network": [Hint("h l", "column"), Hint("j k", "person"), Hint("Enter", "open"), Hint("H L", "kind"),
                            Hint("v", "LinkedIn / X"), Hint("/", "search"), Hint("s", "sort"), Hint("Ctrl+f Ctrl+b", "page"),
                            Hint("Space r", "outreach")],
                "Ideas": [Hint("h j k l", "move"), Hint("Enter", "open"), Hint("H L", "filter"), Hint("t", "kind"),
                          *{"waiting": [Hint("Space p w", "write"), Hint("Space a i", "add")],
                            "held": [Hint("Space p r", "restore"), Hint("Space p d", "drop")],
                            "dropped": [Hint("Space p r", "restore")], "written": [Hint("o", "its story")]}[self.filt["Ideas"]]],
                "Settings": ([Hint("j k", "field"), Hint("h l", "change"), Hint("Enter", "toggle"), Hint("H L", "section"),
                              Hint("Ctrl+S", "save")] if self.editing else
                             [Hint("j k", "section"), Hint("H L", "section"), *([Hint("Enter", "edit")] if self.data and self._fields() else [])])
                }.get(self.tab, [])

    def mode_hints(self, mode):
        if mode == "insert" and self.sheet and self.sheet[0] == "add":
            return [Hint("Enter", "add"), Hint("Shift+Enter", "new line"), Hint("Esc", "cancel")]
        if mode == "insert" and self.sheet and self.sheet[0] == "edit":
            return [Hint("Ctrl+S", "save"), Hint("Esc", "stop typing")]
        if mode == "insert" and self._typing:
            return [Hint("Enter", "keep"), Hint("Esc", "drop")]
        if mode == "insert":
            return [Hint("Ctrl+U", "clear"), Hint("Esc", "done")]
        return self.tab_hints()

    def key(self, name, row, mods):
        """Keys Kīrti takes before Vyom's (each has a `# keybind:` line in kirti/vim.py, SHEET):
        the add box's Enter and Esc, Settings' Esc, and [ ] on Home and Settings."""
        if self.data is None:
            return False
        # Typed while a page was building: dropped, not run late. Keys that only change the view (H / L, Tab)
        # still count: L L must move two sections, never one; and q (close) and Esc (back) always work.
        if self._busy and self.vim_mode() == "normal" and name not in ("H", "L", "Tab", "ISO_Left_Tab", "q", "Escape"):
            self._say("Busy building the page: that key was dropped", "", 2)
            return True
        if self.sheet and self.sheet[0] == "edit":
            if name == "s" and "ctrl" in mods:
                self._edit_save()
                return True
            if name == "Escape" and self.vim_mode() == "normal":
                self._edit_discard()
                return True
            return False      # Esc while typing: back to NORMAL (Vyom's); the text stays
        if self.sheet and self.sheet[0] == "add":
            if name == "Escape":
                self._close_sheet()
                return True
            if name in ("Return", "KP_Enter") and "shift" not in mods:
                self._save_idea()
                return True
            return False
        if self._typing and name in ("Escape", "Return", "KP_Enter"):
            self._handle_done(name != "Escape")
            return True
        if self.tab == "Settings" and self.editing and name == "Escape":
            self._discard()
            return True
        if self.sheet and name == "Escape":
            return self.escape()
        if self.tab == "Home" and name in ("bracketleft", "bracketright") and not mods:
            self._months(-1 if name == "bracketleft" else 1)
            return True
        if self.tab == "Settings" and name in ("bracketleft", "bracketright") and not mods:
            self._sec(self.cur["Settings"] + (-1 if name == "bracketleft" else 1))
            return True
        return False

    def escape(self):
        """Esc goes back one step: closes the sheet, else leaves a screen Home opened (back to the
        same tile); with nowhere to go back to, Vyom closes the panel (q always closes it)."""
        if self.sheet:
            if self._back and self._back[-1][3] and self.sheet[0] == "story":
                self._set_sheet(None, rebuild=False)
                self._go_back()
                return True
            self._close_sheet()
            return True
        if self._back:
            self._go_back()
            return True
        return False

    def _go_back(self):
        tab, self.hcur, self.month, _sheet = self._back.pop()
        self._clear_home_filters()
        if self.panel and self.tab != tab:
            self._nav = True
            self.panel.select_tab(tab)
        else:
            self._rebuild()

    def _cols(self):
        return {"Posts": 3, "Network": 1, "Ideas": 4}.get(self.tab, 1)

    def _home_move(self, arg, n):
        if self._doors:
            keys = [(r, c) for r, c, _fn in self._doors]
            nxt = M.spatial_move(self._door_rects(keys), self.hcur, arg, n)
            self.hcur = nxt if nxt is not None else M.home_move(keys, self.hcur, arg, n)
            if not self._mark(self.hcur):
                self._rebuild()

    def _door_rects(self, keys):
        """Where each Home door is on screen, {(row, col): (x, y, w, h)}; {} before it's laid out."""
        out = {}
        for key in keys:
            w = self._cards.get(key)
            if w is None or w.get_root() is None or not w.get_mapped():
                continue
            ok, b = w.compute_bounds(w.get_root())
            if ok and b.get_width() > 0:
                out[key] = (b.get_x(), b.get_y(), b.get_width(), b.get_height())
        return out if len(out) == len(keys) else {}

    def v_pick(self, n, arg):
        if self.data is None:
            return
        n = max(1, n or 1)
        if self.tab == "Home":
            self._home_move(arg, n)
            return
        if self.tab == "Network" and arg in ("+r", "-r") and not self.sheet:
            cols = len(self._columns())
            was = self._page_start("Network")
            self.ncol, self.cur["Network"] = max(0, min(cols - 1, self.ncol + (n if arg == "+r" else -n))), 0
            # the column you left was on a later page (it goes back to its first), or the new one isn't built
            if was or not self._mark((self.ncol, 0)):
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
        if self.sheet and self.sheet[0] == "add":
            return
        items = self._items()
        if not items:
            return
        cols, i = self._cols(), self.cur[self.tab]
        if self.sheet:    # in a sheet, j / k walk the list one by one
            cols = 1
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
        elif not self._mark(self._cursor_key()):   # off this page: show the cursor's page
            self._swap_list()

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
            urls = [p["url"] for p in self._targets(it) if p["url"]]
            for u in urls:
                self._open_link(u)
            if not urls:
                self._say("No link yet: it isn't posted", "", 3)
        elif isinstance(it, dict) and "profile" in it:
            self._open_link(it["profile"])
        elif isinstance(it, dict) and it.get("state") == "written":
            self._story_for_idea(it["id"])

    def v_copy(self, _n, what):
        it = self._current()
        if not isinstance(it, Story):
            self._say("Open a post first (Posts, Enter)", "", 3)
            return
        p = it.v.get(self.site) or next(iter(it.v.values()))
        text = p["text"] if what == "text" else p["url"]
        if text:
            Gdk.Display.get_default().get_clipboard().set(text)
            self._say("Copied", "ok", 3)
        else:
            self._say(f"No link yet: {SN[p['site']]} isn't posted", "", 3)

    def v_find(self, _n, _a):
        if self._entry is not None and not self.sheet:
            # / starts a new search, as in vim (it never appends to the old one). Selecting the old
            # query instead takes the primary selection, which ate the typing on a headless sway.
            if self._entry.get_text():
                self._entry.set_text("")
            self.set_vim_mode("insert")

    def v_filter(self, _n, _a):
        if self.tab == "Network":   # f: the next kind (the columns are the states)
            self.v_kind(1, "")
            return
        opts = {"Posts": M.POST_FILTERS, "Ideas": M.IDEA_FILTERS}.get(self.tab)
        if opts:
            keys = [o[0] for o in opts]
            self._filter(self.tab, keys[(keys.index(self.filt[self.tab]) + 1) % len(keys)])

    def v_section(self, n, arg):
        """H / L: the page's own sections, the row under the tabs. Posts and Ideas: their filters; Network:
        the kinds of people; Home: the month; Settings: its sections; an open post: LinkedIn / X."""
        d = int(arg) * max(1, n or 1)
        if self.sheet:
            if self.sheet[0] == "story":
                self.v_version(1, "")
            return
        if self.tab == "Home":
            self._months(d)
        elif self.tab == "Settings":
            self._sec(self.cur["Settings"] + d)
        elif self.tab in ("Posts", "Ideas"):
            keys = [o[0] for o in {"Posts": M.POST_FILTERS, "Ideas": M.IDEA_FILTERS}[self.tab]]
            self._filter(self.tab, keys[(keys.index(self.filt[self.tab]) + d) % len(keys)])
        elif self.tab == "Network":
            keys = ["all", *CATS]
            self._kind("Network", keys[(keys.index(self.kindf["Network"]) + d) % len(keys)])

    def v_kind(self, _n, _a):
        keys = {"Network": ["all", *CATS], "Ideas": ["all", *M.IDEA_KINDS]}.get(self.tab)
        if keys and not self.sheet:
            self._kind(self.tab, keys[(keys.index(self.kindf[self.tab]) + 1) % len(keys)])

    def v_version(self, _n, _a):
        """v (or Tab in a post): a post's other version; on Network, LinkedIn / X."""
        if self.sheet and self.sheet[0] == "story":
            s = self._current()
            if s and len(s.v) > 1:
                self.site = "x" if self.site == "linkedin" else "linkedin"
                self._show_sheet()
            elif s:
                self._say(f"This post has only its {SN[next(iter(s.v))]} version", "", 3)
        elif self.tab == "Network" and not self.sheet:
            self._set_nsite("x" if self.nsite == "linkedin" else "linkedin")

    def v_month(self, _n, arg):
        self._months(int(arg))

    def v_track(self, _n, _a):
        self._track()

    def v_save(self, _n, _a):
        if self.tab == "Settings" and self.editing:
            self._save()

    def v_mark(self, _n, what):
        it = self._current()
        if what == "hello":
            if isinstance(it, dict) and "profile" in it and M.hello_worthy(it):
                self._do("hello", it["key"])
            else:
                self._say("Pick someone in Say hello first (Network)", "", 3)
        elif what == "posted":
            self._act_key("Space m p")

    POST_KEYS = {"approve": "Space p a", "now": "Space p n", "move": "Space p m", "skip": "Space p s",  # noqa: RUF012
                 "edit": "Space p e", "restore": "Space p r"}

    def v_post(self, _n, what):
        it = self._current()
        if what == "restore" and isinstance(it, dict) and "title" in it:
            self.v_idea(1, "restore")
            return
        self._act_key(self.POST_KEYS[what])

    def v_scope(self, _n, _a):
        if self.sheet and self.sheet[0] == "story":
            self.scope = "both" if self.scope == "this" else "this"
            self._show_sheet()

    def v_write(self, _n, _a):
        if self.writing:
            self._say("Already writing an idea: one at a time", "", 4)
            return
        it = self._current() if self.tab == "Ideas" else None
        if not isinstance(it, dict) or "title" not in it:
            self._say("Pick an idea first (Ideas)", "", 3)
            return
        if it["kind"] == "work":
            self._say("A work lesson is yours to write: kirti add --kind work", "", 4)
            return
        if it["state"] != "waiting":
            self._say({"writing": "It's being written", "written": "It's written: o opens its story",
                       "held": "It's held: restore it first (Space p r)"}.get(it["state"], "Only a waiting idea is written"), "", 4)
            return
        self.writing = it["id"]
        self._rebuild()

        def done(r):
            self.writing = None
            if not isinstance(r, Exception) and r.returncode == 0:
                self._set_sheet(None, rebuild=False)
        self._do("write", it["id"], then=done)

    def v_idea(self, _n, what):
        it = self._current() if self.tab == "Ideas" else None
        if isinstance(it, dict) and "title" in it:
            if what == "restore" and it["state"] not in ("dropped", "held", "writing"):
                self._say("Only a dropped, held or stuck idea is restored", "", 3)
                return
            if self.writing == it["id"] or (self._writing(it) and what != "restore"):
                self._say("It's being written (Restore takes back a write that stopped)", "", 4)
                return
            self._idea_do(what, it["id"])

    def v_add_idea(self, _n, _a):
        if self.panel and self.tab != "Ideas":
            self.panel.select_tab("Ideas")
        self._set_sheet(("add", None))

    def v_go(self, _n, tab):
        if self.panel:
            self.panel.select_tab(tab)

    def v_edit(self, _n, _a):
        if self.tab != "Settings":
            self.v_go(1, "Settings")
        self._edit() if not self.editing else self._save()
