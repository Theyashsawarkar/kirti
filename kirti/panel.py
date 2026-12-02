"""Kīrti's Vyom window: Week (a two-week strip and the agenda on the left,
the picked post as its site shows it on the right), Posted, Network, Ideas,
Settings. Vim keys (kirti/vim.py): NORMAL mode, j / k move the cursor on
every tab, Space is the leader.

Reads the store in a background thread and changes things through the
`kirti` command, so the window, the phone and the timers always agree.
"""
import json
import logging
import shlex
import subprocess
import tomllib
from datetime import date, datetime, timedelta
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango
from vyom import Hint, ui
from vyom import Plugin as Base

from . import db, slots, vim

log = logging.getLogger("vyom.kirti")

SITE = {"linkedin": "in", "x": "𝕏"}
SITE_NAME = {"linkedin": "LinkedIn", "x": "X"}
LIMIT = {"linkedin": 3000, "x": 280}
STATE_COLOR = {"scheduled": "gray", "posting": "yellow", "posted": "green", "failed": "red", "held": "red",
               "skipped": "gray", "draft": "blue"}
DOT = {"posted": "k-dot-ok", "scheduled": "k-dot-set", "posting": "k-dot-warn", "draft": "k-dot-idea",
       "held": "k-dot-bad", "failed": "k-dot-bad"}
SORTS = {
    "Posted": [("newest", "Newest"), ("oldest", "Oldest"), ("name", "A–Z"), ("name-desc", "Z–A")],
    "Network": [("newest", "Newest"), ("oldest", "Oldest"), ("name", "A–Z"), ("score", "Best fit")],
    "Ideas": [("score", "Best first"), ("newest", "Newest"), ("name", "A–Z")],
}
ROOT = Path(__file__).resolve().parent.parent


def _logo(size):
    """assets/logo.svg drawn as a vector at this size (never a scaled bitmap)."""
    img = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(ROOT / "assets" / "logo.svg"))))
    img.set_pixel_size(size)
    return img


def _kirti(*args):
    return shlex.split(slots.kirti_cmd()) + list(args)


def _when(s):
    return slots.fmt(s) if s else "no slot yet"


def _soon(slot):
    if not slot:
        return ""
    left = (datetime.fromisoformat(slot) - datetime.now()).total_seconds()
    if left < 0:
        return ""
    h = int(left // 3600)
    return f"in {h // 24} d" if h >= 48 else f"in {h} h" if h >= 1 else f"in {int(left // 60)} min"


def _words_match(text, query):
    t = text.lower()
    return all(w in t for w in query.lower().split())


def _label(text, *cls, **kw):
    lbl = ui.label(text, *cls, xalign=kw.pop("xalign", 0), **kw)
    return lbl


class Plugin(Base):
    name = "kirti"
    title = "Kīrti"
    icon = "\U000f00e6"     # nf-md-bullhorn
    color = "peach"
    layout = "card"
    # The same size as every centred Vyom panel ([vyom] width x height); set in __init__ from the config.
    width = 900
    height = 520
    # Vyom's API reads these as class attributes.
    tabs = [("Week", "Week"), ("Posted", "Posted"), ("Network", "Network"),  # noqa: RUF012
            ("Ideas", "Ideas"), ("Settings", "Settings")]
    tab = "Week"
    modal = True                # vim keys: NORMAL / INSERT, Space leader (kirti/vim.py)
    start_mode = "normal"
    card_cursor = False         # j / k move Kīrti's own cursor (posts, rows), not focus between buttons
    key_groups = vim.GROUPS
    hints = [Hint("j k", "move")]  # noqa: RUF012

    def __init__(self, vyom, conf):
        super().__init__(vyom, conf)
        v = (getattr(vyom, "conf", None) or {}).get("vyom", {})
        self.width = float(v.get("width", 900))
        self.height = float(v.get("height", 520))
        self.scale = float(v.get("scale", 1.25))
        self.data = None
        self.picked = None          # post id on the Week tab
        self.week0 = None           # Monday of the first week shown
        self.cursor = {"Posted": 0, "Network": 0, "Ideas": 0}
        self.query = {"Posted": "", "Network": "", "Ideas": ""}
        self.sort = {k: v[0][0] for k, v in SORTS.items()}
        self.editing = False        # Settings open read-only
        self._entry = None          # the tab's search box
        self._idea_box = None
        self._want = None           # the box `i` / Space a i should type in
        self._rows = []             # (widget, item) on the current list tab
        self._cursor_row = None

    # ───────── lifecycle
    def opened(self, args):
        super().opened(args)
        if args and args[0] in dict(self.tabs):
            self.tab = args[0]
        today = date.today()
        self.week0 = today - timedelta(days=today.weekday())
        self.editing = False
        self.reload()

    def tab_changed(self, key):
        self._rebuild()

    def reload(self):
        self.background(self._load, self._loaded)

    def _load(self):
        con = db.connect()
        try:
            posts = [dict(r) for r in con.execute("SELECT * FROM posts ORDER BY COALESCE(NULLIF(slot,''), created)")]
            people = [dict(r) for r in con.execute("SELECT * FROM people")]
            ideas = [dict(r) for r in con.execute("SELECT * FROM ideas WHERE state='waiting'")]
            settings = {k: db.setting(con, k) for k in (*db.DEFAULTS, "x_handle")}
            today = date.today().isoformat()
            week = (date.today() - timedelta(days=date.today().weekday())).isoformat()
            sent_today = {p: con.execute("SELECT COUNT(*) FROM events e JOIN people pe ON pe.key=json_extract(e.data,'$.key')"
                                         " WHERE e.kind='person' AND e.ts>=? AND pe.platform=? AND e.what LIKE ?",
                                         (today, p, "csv:connect:sent" if p == "linkedin" else "csv:follow:followed")
                                         ).fetchone()[0] for p in ("linkedin", "x")}
            sent_week = con.execute("SELECT COUNT(*) FROM events WHERE kind='person' AND ts>=? AND what='csv:connect:sent'",
                                    (week,)).fetchone()[0]
        finally:
            con.close()
        return {"posts": posts, "people": people, "ideas": ideas, "settings": settings,
                "sent_today": sent_today, "sent_week": sent_week}

    def _loaded(self, data):
        if isinstance(data, Exception):
            self.set_status(f"Couldn't read Kīrti's store: {data}", "bad")
            return
        self.data = data
        agenda = [p for _, items in self._agenda() for p in items]
        if self.picked not in {p["id"] for p in agenda}:
            self.picked = agenda[0]["id"] if agenda else None
        self._rebuild()

    def _rebuild(self):
        if self.panel:
            self.panel.rebuild_card()

    # ───────── the card
    def build_card(self):
        self._entry, self._idea_box, self._rows, self._cursor_row = None, None, [], None
        if self.data is None:
            return ui.vbox(ui.meta("Reading posts…"), spacing=8, cls="kirti")
        build = {"Week": self._week, "Posted": self._posted, "Network": self._network, "Ideas": self._ideas,
                 "Settings": self._settings}[self.tab]
        root = ui.vbox(self._header(), build(), spacing=12, cls="kirti")
        root.set_vexpand(True)
        # A card is as tall as its content; Kīrti's tabs are scrolling lists, so give the body the
        # standard panel height (minus the tab bar and the footer) and every tab is the same size.
        root.set_size_request(-1, int(self.height * self.scale) - 104)
        if self._cursor_row is not None:
            GLib.idle_add(self._reveal, self._cursor_row)
        GLib.idle_add(self._calm_focus)
        return root

    def _calm_focus(self):
        """In NORMAL mode no box holds the keyboard (a focused search box looks like it takes typing)."""
        vim_ = getattr(self.panel, "vim", None) if self.panel else None
        if vim_ is not None and vim_.mode == "normal" and isinstance(self.panel.get_focus(), Gtk.Text):
            self.panel.set_focus(None)
        return False

    def _reveal(self, row):
        """Scroll the list so the cursor's row shows."""
        sc = row.get_ancestor(Gtk.ScrolledWindow)
        if sc is None or row.get_root() is None:
            return False
        ok, pt = row.compute_point(sc.get_child(), ui_point(0, 0))
        if ok:
            adj = sc.get_vadjustment()
            y, h, page = pt.y, row.get_height(), adj.get_page_size()
            if y < adj.get_value():
                adj.set_value(max(0, y - 8))
            elif y + h > adj.get_value() + page:
                adj.set_value(y + h - page + 8)
        return False

    def _header(self):
        s = self.data["settings"]
        nxt = next((p for p in self.data["posts"] if p["state"] == "scheduled" and p["slot"]
                    and p["slot"] >= datetime.now().isoformat(timespec="minutes")), None)
        held = sum(1 for p in self.data["posts"] if p["state"] in ("held", "failed"))
        waiting = sum(1 for p in self.data["posts"] if p["state"] == "draft")
        left = ui.vbox(_label("Kīrti", "k-title"),
                       ui.meta(f"{s['auto_level'].capitalize()} · {s['per_week']} a week per site · "
                               f"{s['days'].replace(',', ' ')}"), spacing=0)
        row = ui.hbox(_logo(36), left, spacing=12)
        right = ui.hbox(spacing=8)
        right.set_hexpand(True)
        right.set_halign(Gtk.Align.END)
        if waiting:
            right.append(ui.chip(f"{waiting} to approve", "blue"))
        if held:
            right.append(ui.chip(f"{held} held", "red"))
        if nxt:
            soon = datetime.fromisoformat(nxt["slot"]) - datetime.now() < timedelta(hours=24)
            right.append(ui.chip(f"next {SITE[nxt['site']]} {_when(nxt['slot'])}", "yellow" if soon else "gray"))
        row.append(right)
        return row

    # ───────── Week
    def _agenda(self):
        """[(section, posts)]: what goes out next, what waits for you, what went out lately."""
        now = datetime.now().isoformat(timespec="minutes")
        lately = (datetime.now() - timedelta(days=14)).isoformat(timespec="minutes")
        posts = [p for p in self.data["posts"] if p["state"] != "skipped"]
        nxt = sorted((p for p in posts if p["state"] in ("scheduled", "posting") and p["slot"]),
                     key=lambda p: (p["slot"], p["id"]))
        waiting = sorted((p for p in posts if p["state"] in ("draft", "held", "failed")),
                         key=lambda p: (p["state"] == "draft", p["slot"] or p["created"], p["id"]))
        done = sorted((p for p in posts if p["state"] == "posted" and (p["posted_at"] or p["slot"]) >= lately),
                      key=lambda p: (p["posted_at"] or p["slot"], p["id"]), reverse=True)[:6]
        del now
        return [(t, items) for t, items in (("Up next", nxt), ("Waiting for you", waiting), ("Posted lately", done))
                if items]

    def _week(self):
        left = ui.vbox(self._strip(), spacing=12)
        agenda = ui.vbox(spacing=4)
        sections = self._agenda()
        for title, items in sections:
            agenda.append(_label(f"{title} · {len(items)}", "k-section"))
            for p in items:
                agenda.append(self._agenda_row(p))
        if not sections:
            agenda.append(ui.meta("Nothing planned. Ideas waiting: "
                                  f"{len(self.data['ideas'])} (Space g i)."))
        left.append(agenda)
        lscroll = self._scroll(left)
        lscroll.add_css_class("k-glass")
        lscroll.set_overflow(Gtk.Overflow.HIDDEN)
        lscroll.set_size_request(330, -1)
        lscroll.set_hexpand(False)
        p = self._picked_post()
        right = self._preview(p) if p else ui.vbox(ui.meta("Pick a post with j / k."), cls="k-glass")
        right.set_hexpand(True)
        return ui.hbox(lscroll, right, spacing=12)

    def _strip(self):
        """Two weeks as 14 small days: a dot per site, coloured by state; today ringed; j k don't stop here."""
        s = self.data["settings"]
        days = {d.strip() for d in s["days"].split(",")}
        end = self.week0 + timedelta(days=13)
        head = ui.hbox(_label(f"{self.week0.strftime('%-d %b')} – {end.strftime('%-d %b')}", "k-strip-title"),
                       spacing=6)
        head.get_first_child().set_hexpand(True)
        head.append(ui.button("‹", lambda: self._weeks(-1)))
        head.append(ui.button("›", lambda: self._weeks(1)))
        grid = Gtk.Grid(column_spacing=4, row_spacing=4, column_homogeneous=True)
        for i, name in enumerate(("M", "T", "W", "T", "F", "S", "S")):
            grid.attach(_label(name, "k-dow", xalign=0.5), i, 0, 1, 1)
        picked = self._picked_post()
        pday = (picked["slot"] or picked["posted_at"] or "")[:10] if picked else ""
        for i in range(14):
            d = self.week0 + timedelta(days=i)
            iso = d.isoformat()
            here = [p for p in self.data["posts"] if p["state"] != "skipped"
                    and (p["slot"] or p["posted_at"] or "")[:10] == iso]
            dots = ui.hbox(spacing=3)
            dots.set_halign(Gtk.Align.CENTER)
            for site in ("linkedin", "x"):
                q = next((p for p in here if p["site"] == site), None)
                dots.append(_label("●" if q else "·", "k-dot", DOT.get(q["state"], "") if q else "k-dot-none",
                                   xalign=0.5))
            cell = ui.vbox(_label(str(d.day), "k-dnum", xalign=0.5), dots, spacing=0, cls="k-day")
            if slots.DAYS[d.weekday()] not in days:
                cell.add_css_class("k-off")
            if d == date.today():
                cell.add_css_class("k-today")
            if iso == pday:
                cell.add_css_class("k-day-picked")
            if here:
                click = Gtk.GestureClick()
                click.connect("pressed", lambda *_a, pid=here[0]["id"]: self._pick(pid))
                cell.add_controller(click)
            grid.attach(cell, i % 7, 1 + i // 7, 1, 1)
        legend = ui.meta("left dot LinkedIn, right dot X · green posted, red held")
        return ui.vbox(head, grid, legend, spacing=8)

    def _agenda_row(self, p):
        slot = p["slot"] or p["posted_at"]
        when = (datetime.fromisoformat(slot).strftime("%a %-d %b · %H:%M") if slot else
                {"draft": "draft: Space p a approves it", "held": "held: look at it first",
                 "failed": "failed: see why"}.get(p["state"], ""))
        soon = _soon(p["slot"]) if p["state"] == "scheduled" else ""
        title = p["tool"] or p["topic"]
        txt = ui.vbox(_label(title, "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                      _label(f"{when}{' · ' + soon if soon else ''}", "k-rows", ellipsize=Pango.EllipsizeMode.END),
                      spacing=0)
        txt.set_hexpand(True)
        row = ui.hbox(_label(SITE[p["site"]], "k-site", xalign=0.5), txt,
                      _label("●", "k-dot", DOT.get(p["state"], "")), spacing=10, cls="k-arow")
        if p["id"] == self.picked:
            row.add_css_class("k-cur")
            self._cursor_row = row
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_a: self._pick(p["id"]))
        row.add_controller(click)
        return row

    def _preview(self, p):
        twin = self._twin(p)
        head = ui.hbox(_label(SITE[p["site"]], "k-site", xalign=0.5), _label(SITE_NAME[p["site"]], "k-colhd"),
                       ui.chip(p["state"], STATE_COLOR.get(p["state"], "gray")),
                       ui.meta(_when(p["slot"] or p["posted_at"]) + (f" · {_soon(p['slot'])}"
                                                                     if p["state"] == "scheduled" else "")),
                       spacing=8)
        count = _label(f"{len(p['text']):,} / {LIMIT[p['site']]:,}", "k-count", xalign=1)
        count.set_hexpand(True)
        head.append(count)
        box = ui.vbox(head, spacing=10, cls="k-glass")
        box.add_css_class("k-preview")
        if p["held_reason"] or p["error"]:
            box.append(ui.notice(p["held_reason"] or "Couldn't post", p["error"],
                                 color="red" if p["state"] in ("held", "failed") else "yellow"))
        box.append(self._scroll(self._feed_post(p)))
        checks = ui.hbox(spacing=6)
        for text, ok in self._check_list(p):
            checks.append(ui.hbox(_label("●", "k-dot", f"k-dot-{ok}"), _label(text, "k-check"), spacing=5,
                                  cls="k-pill"))
        box.append(checks)
        src = json.loads(p["source"] or "{}")
        frm = " · ".join(str(src[k]) for k in ("repo", "tag") if src.get(k)) or p["kind"]
        meta = f"from {frm}"
        if twin:
            meta += f" · on {SITE_NAME[twin['site']]} {_when(twin['slot'] or twin['posted_at'])} (v)"
        box.append(ui.meta(meta))
        acts = self._actions(p)
        if acts:
            box.append(ui.buttons(acts))
        return box

    def _feed_post(self, p):
        """The post as its site shows it: LinkedIn folds after ~210 characters ("…see more")."""
        who = ui.hbox(_label("Y", "k-avatar", xalign=0.5),
                      ui.vbox(_label("You", "k-rowt"), _label(SITE_NAME[p["site"]] + " · 🌐", "k-rows"), spacing=0),
                      spacing=10)
        card = ui.vbox(who, spacing=10, cls="k-post")
        text = p["text"]
        if p["site"] == "linkedin" and len(text) > 210:
            cut = text[:210].rsplit(" ", 1)[0]
            card.append(_label(cut, "k-text", wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
            card.append(_label("…see more  (what readers see before they click)", "k-fold"))
            card.append(_label(text[len(cut):].lstrip(), "k-text", "k-after", wrap=True,
                               wrap_mode=Pango.WrapMode.WORD_CHAR))
        else:
            card.append(_label(text, "k-text", wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR))
        if p["image"] and Path(p["image"]).exists():
            pic = ui.picture(p["image"], height=200)
            pic.add_css_class("k-img")
            card.append(pic)
        if p["reply"]:
            card.append(ui.meta(f"↳ reply under it: {p['reply']}"))
        return card

    def _actions(self, p):
        if p["scheduler"] not in ("kirti", ""):
            return []
        if p["state"] in ("draft", "held") and not p["slot"]:
            return [("Approve", lambda: self.v_post(1, "approve"), "primary", "", "Space p a"),
                    ("Skip", lambda: self.v_post(1, "skip"), "danger", "", "Space p s")]
        if p["state"] in ("scheduled", "held", "failed", "draft"):
            return [("Post now", lambda: self.v_post(1, "now"), "primary", "", "Space p n"),
                    ("Next slot", lambda: self.v_post(1, "move"), "", "", "Space p m"),
                    ("Skip", lambda: self.v_post(1, "skip"), "danger", "", "Space p s")]
        if p["url"]:
            return [("Open", lambda: self._open(p["url"]), "", "", "o")]
        return []

    def _check_list(self, p):
        out = [(f"{len(p['text']):,} of {LIMIT[p['site']]:,}", "ok" if len(p["text"]) <= LIMIT[p["site"]] else "bad"),
               ("image" if p["image"] else "no image", "ok" if p["image"] else "warn")]
        if p["site"] == "x" and "http" in p["text"]:
            out.append(("link goes in a reply", "ok"))
        if any(w in p["text"].lower() for w in (" i approved", " i built", " i had ", "my ai agent")):
            out.append(("a line about you: confirm it", "warn"))
        return out

    # ───────── the lists
    def _searchbar(self, tab, placeholder):
        e = Gtk.SearchEntry(placeholder_text=placeholder, hexpand=True)
        e.set_text(self.query[tab])
        e.connect("search-changed", lambda w: self._search(tab, w.get_text()))
        self._entry = e
        seg = ui.segmented(SORTS[tab], self.sort[tab], lambda k: self._sort(tab, k))
        return ui.hbox(e, seg, spacing=10)

    def _list_row(self, tab, i, item, *children):
        row = ui.hbox(*children, spacing=10, cls="k-row")
        if i == self.cursor[tab]:
            row.add_css_class("k-cur")
            self._cursor_row = row
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_a: self._move_to(tab, i))
        row.add_controller(click)
        self._rows.append((row, item))
        return row

    def _posted_rows(self):
        q = self.query["Posted"]
        rows = [p for p in self.data["posts"] if p["state"] == "posted"
                and _words_match(f"{p['topic']} {p['text']} {p['tool']}", q)]
        key = self.sort["Posted"]

        def when(p):
            return p["posted_at"] or p["slot"] or p["created"]
        if key in ("newest", "oldest"):
            rows.sort(key=lambda p: (when(p), p["id"]), reverse=key == "newest")
        else:
            rows.sort(key=lambda p: (p["topic"].lower(), p["id"]), reverse=key == "name-desc")
        return rows

    def _posted(self):
        rows = self._posted_rows()
        self._clamp("Posted", len(rows))
        lst = ui.vbox(spacing=6)
        for i, p in enumerate(rows):
            m = json.loads(p["metrics"] or "{}")
            nums = " · ".join(f"{v} {k}" for k, v in m.items() if k != "at") or "reach: after the tracker runs"
            txt = ui.vbox(_label(p["topic"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                          _label(f"{_when(p['posted_at'] or p['slot'])} · {nums}", "k-rows"), spacing=1)
            txt.set_hexpand(True)
            lst.append(self._list_row("Posted", i, p, _label(SITE[p["site"]], "k-site", xalign=0.5), txt,
                                      ui.meta("Enter opens") if i == self.cursor["Posted"] and p["url"] else
                                      ui.meta("")))
        q = self.query["Posted"]
        if not rows:
            lst.append(ui.meta(f"No posts match “{q}”." if q else "Nothing posted yet."))
        total = sum(1 for p in self.data["posts"] if p["state"] == "posted")
        note = ui.meta(f"{len(rows)} of {total} · sorted {dict(SORTS['Posted'])[self.sort['Posted']].lower()}")
        return ui.vbox(self._searchbar("Posted", "Search posts: any words, any order  (/)"), note, self._scroll(lst),
                       spacing=10)

    def _network_rows(self):
        q = self.query["Network"]
        people = self.data["people"]
        rows = [p for p in people if p["action"] != "skip"
                and _words_match(f"{p['name']} {p['headline']} {p['company']} {p['why']}", q)]
        key = self.sort["Network"]
        rows.sort(key=lambda p: (p["last_ts"], p["key"]), reverse=key != "oldest")
        if key == "name":
            rows.sort(key=lambda p: (p["name"].lower(), p["key"]))
        elif key == "score":
            rows.sort(key=lambda p: (-p["score"], p["key"]))
        if key in ("newest", "score"):  # say hello first: accepted founders and recruiters
            rows.sort(key=lambda p: 0 if p["status"] == "accepted" and p["category"] in ("founder", "recruiter") else 1)
        return rows[:300]

    def _network(self):
        people = self.data["people"]
        s = self.data["sent_today"]
        stat = ui.hbox(spacing=10)
        for title, n, cap in (("LinkedIn today", s["linkedin"], 20), ("X today", s["x"], 25),
                              ("This week", self.data["sent_week"], 80)):
            stat.append(ui.hbox(ui.ring(min(1, n / cap), "gray", size=42, child=_label(str(n), "k-ringn", xalign=0.5)),
                                ui.vbox(_label(title, "k-rowt"), _label(f"of {cap}", "k-rows"), spacing=0),
                                spacing=10, cls="k-pillbox"))
        funnel = {k: sum(1 for p in people if p["status"] in v) for k, v in
                  (("requested", ("sent", "accepted")), ("accepted", ("accepted",)), ("followed", ("followed",)))}
        rate = f"{funnel['accepted'] * 100 // funnel['requested']}%" if funnel["requested"] else "—"
        stat.append(ui.vbox(_label(f"{funnel['requested']} requested · {funnel['accepted']} accepted ({rate})",
                                   "k-rowt"),
                            _label(f"{funnel['followed']} followed on X", "k-rows"), spacing=0, cls="k-pillbox"))
        rows = self._network_rows()
        self._clamp("Network", len(rows))
        lst = ui.vbox(spacing=6)
        for i, p in enumerate(rows):
            if p["status"] == "accepted" and p["category"] in ("founder", "recruiter"):
                chip = ui.chip("accepted · say hello", "peach")
            else:
                chip = ui.chip(p["status"] or p["action"], "green" if p["status"] == "accepted" else "gray")
            txt = ui.vbox(_label(p["name"] or p["key"], "k-rowt"),
                          _label((p["headline"] or p["why"])[:100], "k-rows", ellipsize=Pango.EllipsizeMode.END),
                          spacing=1)
            txt.set_hexpand(True)
            lst.append(self._list_row("Network", i, p, _label("in" if p["platform"] == "linkedin" else "𝕏", "k-site",
                                                              xalign=0.5), txt, chip))
        q = self.query["Network"]
        if not rows:
            lst.append(ui.meta(f"No one matches “{q}”." if q else "No one yet."))
        return ui.vbox(stat, self._searchbar("Network", "Search people or companies  (/)"), self._scroll(lst),
                       spacing=10)

    def _idea_rows(self):
        q = self.query["Ideas"]
        rows = [i for i in self.data["ideas"] if _words_match(f"{i['title']} {i['detail']} {i['tool']}", q)]
        key = self.sort["Ideas"]
        if key == "score":
            rows.sort(key=lambda i: (-i["score"], -i["id"]))
        elif key == "newest":
            rows.sort(key=lambda i: (i["created"], i["id"]), reverse=True)
        else:
            rows.sort(key=lambda i: (i["title"].lower(), i["id"]))
        return rows

    def _ideas(self):
        add = Gtk.Entry(placeholder_text="Add an idea: a lesson from work, a note…  (Space a i; never a client's name)",
                        hexpand=True)
        add.connect("activate", lambda w: self._add_idea(w.get_text()))
        self._idea_box = add
        rows = self._idea_rows()
        self._clamp("Ideas", len(rows))
        lst = ui.vbox(spacing=6)
        for i, it in enumerate(rows):
            txt = ui.vbox(_label(it["title"], "k-rowt", ellipsize=Pango.EllipsizeMode.END),
                          _label(it["detail"].replace("\n", " ")[:140], "k-rows", ellipsize=Pango.EllipsizeMode.END),
                          spacing=1)
            txt.set_hexpand(True)
            tail = _label(str(it["score"]), "k-count")
            row = self._list_row("Ideas", i, it, ui.chip(it["kind"], "blue" if it["kind"] == "work" else "gray"),
                                 txt, tail)
            if i == self.cursor["Ideas"] and it["kind"] != "work":
                row.append(ui.button("Write", lambda iid=it["id"]: self._do("write", iid), "", "", "Space p w"))
            lst.append(row)
        q = self.query["Ideas"]
        if not rows:
            lst.append(ui.meta(f"No ideas match “{q}”." if q else
                               "No ideas yet. Add one above; Kīrti also finds them in your tools' releases."))
        return ui.vbox(add, self._searchbar("Ideas", "Search ideas  (/)"), self._scroll(lst), spacing=10)

    def _add_idea(self, text):
        text = text.strip()
        if not text:
            return
        self.background(lambda: subprocess.run(_kirti("idea", text, "--kind", "work"), capture_output=True,
                                               text=True, check=False),
                        lambda _r: (self.set_status("Idea added", "ok", clear_after=4), self.reload()))

    # ───────── Settings
    def _settings(self):
        s = self.data["settings"]
        edit = ui.button("Done" if self.editing else "Edit", self._toggle_edit, "primary" if self.editing else "",
                         "", "Space e e")
        level = ui.segmented([("off", "Off"), ("ask", "Ask"), ("veto", "Veto"), ("full", "Full")], s["auto_level"],
                             lambda k: self._set("auto_level", k))
        level.set_sensitive(self.editing)
        explain = {
            "off": "Nothing is written or posted.",
            "ask": "Every draft waits for your Approve before it's scheduled.",
            "veto": f"Writes and schedules on its own. {s['notice_hours']} h before a post goes out you get a notice; "
                    "skip it there, here or on the phone, or it goes.",
            "full": "Writes, schedules and posts with no notice; a daily digest says what went out.",
        }[s["auto_level"]]
        per = ui.segmented([("1", "1"), ("2", "2"), ("3", "3"), ("5", "5")], s["per_week"],
                           lambda k: self._set("per_week", k))
        per.set_sensitive(self.editing)
        left = ui.vbox(_label("How automatic", "k-colhd"), level, ui.meta(explain),
                       _label("Posts a week, per site", "k-colhd"), per,
                       ui.meta("Privacy-flagged drafts are always held, whatever the level."), spacing=10,
                       cls="k-glass")
        right = ui.vbox(_label("Slots", "k-colhd"),
                        ui.kv([("Days", s["days"]), ("LinkedIn", s["slot.linkedin"]), ("X", s["slot.x"]),
                               ("Notice before", f"{s['notice_hours']} h"),
                               ("Missed slot", f"moves if later than {s['late_grace_hours']} h"),
                               ("X handle", s.get("x_handle") or "unset")], wrap=False),
                        ui.meta("Change these with `kirti set <key> <value>`."), spacing=10, cls="k-glass")
        head = ui.hbox(ui.meta("Read-only until Edit (Space e e), so stray keys change nothing."), spacing=10)
        head.get_first_child().set_hexpand(True)
        head.append(edit)
        cols = ui.hbox(left, right, spacing=12)
        cols.set_homogeneous(True)
        return ui.vbox(head, cols, self._about(), spacing=12)

    def _about(self):
        """The tool's logo and its verse (Devanagari; from site.toml, so it's the one verified copy)."""
        try:
            info = tomllib.loads((ROOT / "site.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError):
            return ui.vbox()
        text = ui.vbox(_label(info["shloka"], "k-verse", wrap=True), ui.meta(info["shloka_meaning"]),
                       _label(info["shloka_source"], "k-count"), spacing=6)
        text.set_hexpand(True)
        return ui.hbox(_logo(64), text, spacing=18, cls="k-glass")

    def _toggle_edit(self):
        self.editing = not self.editing
        self._rebuild()

    def _set(self, key, value):
        if not self.editing:
            return
        self.background(lambda: subprocess.run(_kirti("set", key, value), capture_output=True, text=True,
                                               check=False), lambda _r: self.reload())

    # ───────── shared
    def _scroll(self, child):
        sc = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        sc.set_propagate_natural_width(False)
        sc.set_child(child)
        return sc

    def _clamp(self, tab, n):
        self.cursor[tab] = max(0, min(self.cursor[tab], n - 1))

    def _search(self, tab, text):
        self.query[tab] = text
        self.cursor[tab] = 0
        # Rebuild after the typing pauses, keeping the box's focus and text.
        GLib.timeout_add(250, self._search_settled, tab, text)

    def _search_settled(self, tab, text):
        if self.query[tab] == text and self.tab == tab:
            pos = self._entry.get_position() if self._entry else -1
            self._rebuild()
            if self._entry:
                self._entry.grab_focus()
                self._entry.set_position(pos)
        return False

    def _sort(self, tab, key):
        self.sort[tab] = key
        self.cursor[tab] = 0
        self._rebuild()

    def _picked_post(self):
        return next((p for p in self.data["posts"] if p["id"] == self.picked), None) if self.data else None

    def _twin(self, p):
        return next((q for q in self.data["posts"] if q["topic"] == p["topic"] and q["site"] != p["site"]
                     and q["state"] != "skipped"), None)

    def _pick(self, pid):
        self.picked = pid
        self._rebuild()

    def _move_to(self, tab, i):
        self.cursor[tab] = i
        self._rebuild()

    def _weeks(self, n):
        self.week0 += timedelta(days=14 * n)
        self._rebuild()

    def _current(self):
        """What the cursor is on: (kind, item)."""
        if self.tab == "Week":
            return "post", self._picked_post()
        rows = {"Posted": self._posted_rows, "Network": self._network_rows, "Ideas": self._idea_rows}.get(self.tab)
        if rows is None:
            return None, None
        items = rows()
        i = self.cursor[self.tab]
        item = items[i] if 0 <= i < len(items) else None
        return {"Posted": "post", "Network": "person", "Ideas": "idea"}[self.tab], item

    def _do(self, *args):
        name = {"publish": "Posting", "skip": "Skipping", "move": "Moving", "approve": "Approving",
                "write": "Writing (about a minute)"}.get(args[0], args[0])
        self.set_status(f"{name}…")

        def work():
            return subprocess.run(_kirti(*map(str, args)), capture_output=True, text=True, check=False,
                                  timeout=1800)

        def then(r):
            if isinstance(r, Exception):
                self.set_status(str(r), "bad")
            else:
                msg = (r.stdout or r.stderr).strip().splitlines()
                self.set_status(msg[-1] if msg else "done", "ok" if r.returncode == 0 else "bad", clear_after=6)
            self.reload()
        self.background(work, then)

    def _open(self, url):
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    # ───────── vim keys (kirti/vim.py): Vyom calls v_<verb>(count, arg)
    def keys(self, tab):
        return vim.keys(tab)

    def editables(self):
        return [w for w in (self._entry, self._idea_box) if w is not None]

    def insert_target(self):
        want, self._want = self._want, None
        return want or self._entry or self._idea_box

    def tab_hints(self):
        per = {"Week": [Hint("j k", "post"), Hint("v", "other site"), Hint("Space p", "post actions"),
                        Hint("[ ]", "weeks")],
               "Posted": [Hint("j k", "row"), Hint("⏎", "open"), Hint("/", "search"), Hint("Space s", "sort")],
               "Network": [Hint("j k", "row"), Hint("⏎", "profile"), Hint("/", "search"), Hint("Space s", "sort")],
               "Ideas": [Hint("j k", "row"), Hint("Space p w", "write"), Hint("Space a i", "add"), Hint("/", "search")],
               "Settings": [Hint("Space e e", "edit")]}
        return per.get(self.tab, [])

    def v_pick(self, n, arg):
        if self.data is None:
            return
        if self.tab == "Week":
            ids = [p["id"] for _, items in self._agenda() for p in items]
            if not ids:
                return
            i = ids.index(self.picked) if self.picked in ids else 0
            self.picked = ids[self._step(i, len(ids), n, arg)]
            self._rebuild()
            return
        rows = {"Posted": self._posted_rows, "Network": self._network_rows, "Ideas": self._idea_rows}.get(self.tab)
        if rows is None:
            return
        total = len(rows())
        if total:
            self.cursor[self.tab] = self._step(self.cursor[self.tab], total, n, arg)
            self._rebuild()

    @staticmethod
    def _step(i, total, n, arg):
        if arg == "first":
            return 0
        if arg == "last":
            return total - 1
        return max(0, min(total - 1, i + int(arg) * max(1, n or 1)))

    def v_enter(self, _n, _a):
        kind, item = self._current()
        if kind == "idea" and item:
            self.v_write(1, "")
        else:
            self.v_open(1, "")

    def v_open(self, _n, _a):
        kind, item = self._current()
        url = (item or {}).get("profile" if kind == "person" else "url")
        if url:
            self._open(url)
        else:
            self.set_status("Nothing to open here yet", "bad", clear_after=3)

    def v_twin(self, _n, _a):
        p = self._picked_post()
        twin = self._twin(p) if p else None
        if twin:
            self._pick(twin["id"])
        else:
            self.set_status("This post is on one site only", clear_after=3)

    def v_weeks(self, n, arg):
        self._weeks(int(arg) * max(1, n or 1))

    def v_find(self, _n, _a):
        if self._entry is None:
            return
        self._want = self._entry
        self.set_vim_mode("insert")

    def v_add_idea(self, _n, _a):
        if self.tab != "Ideas":
            self.tab = "Ideas"
            if self.panel:
                self.panel.select_tab("Ideas") if hasattr(self.panel, "select_tab") else self._rebuild()
        GLib.idle_add(self._focus_idea)

    def _focus_idea(self):
        if self._idea_box is not None:
            self._want = self._idea_box
            self.set_vim_mode("insert")
        return False

    def v_post(self, _n, what):
        kind, p = self._current()
        if kind != "post" or not p:
            self.set_status("Pick a post first (Week, j / k)", "bad", clear_after=3)
            return
        if p["scheduler"] not in ("kirti", ""):
            self.set_status("Scheduled outside Kīrti: change it there", "bad", clear_after=4)
            return
        if p["state"] in ("posted", "posting", "skipped"):
            self.set_status(f"It's {p['state']}", clear_after=3)
            return
        name = f"“{p['tool'] or p['topic']}” on {SITE_NAME[p['site']]}"
        if what == "approve":
            if p["state"] in ("draft", "held") and not p["slot"]:
                self._do("approve", p["id"])
            else:
                self.set_status("Only a draft needs approving", clear_after=3)
        elif what == "move":
            self._do("move", p["id"], "--at", "next")
        elif what == "now":
            self.confirm(f"Post {name} now?", lambda: self._do("publish", p["id"], "--force"))
        elif what == "skip":
            self.confirm(f"Skip {name}? It won't go out.", lambda: self._do("skip", p["id"]))

    def v_write(self, _n, _a):
        kind, it = self._current()
        if kind != "idea" or not it:
            self.set_status("Pick an idea first (Space g i, then j / k)", "bad", clear_after=3)
        elif it["kind"] == "work":
            self.set_status("A work lesson is yours to write (kirti add)", "bad", clear_after=4)
        else:
            self.confirm(f"Write posts for “{it['title']}”? (claude, about a minute)",
                         lambda: self._do("write", it["id"]))

    def v_copy(self, _n, what):
        kind, item = self._current()
        text = (item or {}).get("text" if what == "text" else ("profile" if kind == "person" else "url"))
        if not text:
            self.set_status("Nothing to copy", "bad", clear_after=3)
            return
        Gdk.Display.get_default().get_clipboard().set(text)
        self.set_status("Copied", "ok", clear_after=3)

    def v_sort(self, _n, key):
        if self.tab not in SORTS:
            return
        if key not in dict(SORTS[self.tab]):
            self.set_status(f"{self.tab} can't sort that way", clear_after=3)
            return
        self._sort(self.tab, key)

    def v_go(self, _n, tab):
        if self.panel and hasattr(self.panel, "select_tab"):
            self.panel.select_tab(tab)
        else:
            self.tab = tab
            self._rebuild()

    def v_edit(self, _n, _a):
        if self.tab != "Settings":
            self.v_go(1, "Settings")
        self._toggle_edit()


def ui_point(x, y):
    from gi.repository import Graphene
    return Graphene.Point().init(x, y)
