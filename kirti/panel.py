"""Kīrti's Vyom window (design B, "Desk"): Week (the calendar, the picked
post as each site shows it, its checks), Posted, Network, Ideas, Settings.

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

from gi.repository import Gio, GLib, Gtk, Pango
from vyom import Hint, ui
from vyom import Plugin as Base

from . import db, slots

log = logging.getLogger("vyom.kirti")

# KEYBINDS
# keybind: Vyom/kirti | j | Pick the next post in the week
# keybind: Vyom/kirti | k | Pick the previous post in the week
# keybind: Vyom/kirti | s | Skip the picked post (it won't go out)
# keybind: Vyom/kirti | p | Post the picked post now
# keybind: Vyom/kirti | m | Move the picked post to the next free slot
# keybind: Vyom/kirti | a | Approve the picked draft (it gets the next free slot)
# keybind: Vyom/kirti | o | Open the picked post's link in the browser
# keybind: Vyom/kirti | r | Reload posts, people and ideas
# keybind: Vyom/kirti | / | Search the list on this tab
# END KEYBINDS

SITE = {"linkedin": "in", "x": "𝕏"}
STATE_COLOR = {"scheduled": "gray", "posting": "yellow", "posted": "green", "failed": "red", "held": "red",
               "skipped": "gray", "draft": "blue"}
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
    return slots.fmt(s) if s else "—"


def _soon(slot):
    if not slot:
        return ""
    left = datetime.fromisoformat(slot) - datetime.now()
    if left.total_seconds() < 0:
        return "due"
    h = int(left.total_seconds() // 3600)
    return f"in {h} h" if h >= 1 else f"in {int(left.total_seconds() // 60)} min"


def _words_match(text, query):
    t = text.lower()
    return all(w in t for w in query.lower().split())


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
    hints = [Hint("j k", "pick"), Hint("s", "skip"), Hint("p", "post now"),  # noqa: RUF012
             Hint("m", "move"), Hint("Tab", "tabs")]

    def __init__(self, vyom, conf):
        super().__init__(vyom, conf)
        v = (getattr(vyom, "conf", None) or {}).get("vyom", {})
        self.width = float(v.get("width", 900))
        self.height = float(v.get("height", 520))
        self.data = None
        self.picked = None          # post id on the Week tab
        self.week0 = None           # Monday of the first week shown
        self.query = {"Posted": "", "Network": "", "Ideas": ""}
        self.sort = {k: v[0][0] for k, v in SORTS.items()}
        self.editing = False        # Settings open read-only
        self._entry = None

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
        # Open on the next post due to go out; then what's waiting for you.
        upcoming = sorted((p for p in data["posts"] if p["state"] in ("scheduled", "held", "failed", "posting", "draft")),
                          key=lambda p: (not p["slot"], p["slot"] or p["created"]))
        if self.picked not in {p["id"] for p in data["posts"]}:
            self.picked = upcoming[0]["id"] if upcoming else None
        self._rebuild()

    def _rebuild(self):
        if self.panel:
            self.panel.rebuild_card()

    # ───────── the card
    def build_card(self):
        if self.data is None:
            return ui.vbox(ui.meta("Reading posts…"), spacing=8, cls="kirti")
        build = {"Week": self._week, "Posted": self._posted, "Network": self._network, "Ideas": self._ideas,
                 "Settings": self._settings}[self.tab]
        root = ui.vbox(self._header(), build(), spacing=14, cls="kirti")
        root.set_vexpand(True)
        # A card is as tall as its content; Kīrti's tabs are scrolling lists, so give the body the
        # standard panel height (minus the tab bar) and every tab opens at the same size as the others.
        scale = float(((getattr(self.vyom, "conf", None) or {}).get("vyom", {})).get("scale", 1.25))
        root.set_size_request(-1, int(self.height * scale) - 64)
        return root

    def _header(self):
        s = self.data["settings"]
        nxt = next((p for p in self.data["posts"] if p["state"] == "scheduled" and p["slot"]), None)
        held = sum(1 for p in self.data["posts"] if p["state"] in ("held", "failed"))
        left = ui.vbox(ui.label("Kīrti", "k-title", xalign=0),
                       ui.meta(f"{s['auto_level'].capitalize()} · {s['per_week']} a week · your profile"), spacing=0)
        row = ui.hbox(_logo(40), left, spacing=12)
        right = ui.hbox(spacing=8, cls="k-head-right")
        right.set_hexpand(True)
        right.set_halign(Gtk.Align.END)
        if held:
            right.append(ui.chip(f"{held} held for you", "red"))
        if nxt:
            soon = datetime.fromisoformat(nxt["slot"]) - datetime.now() < timedelta(hours=24)
            right.append(ui.chip(f"next {_when(nxt['slot'])}", "yellow" if soon else "gray"))
        row.append(right)
        return row

    # ───────── Week
    def _week(self):
        posts = self.data["posts"]
        cal = ui.vbox(spacing=7, cls="k-cal")
        nav = ui.hbox(ui.button("‹", lambda: self._shift(-7)), spacing=6)
        lbl = ui.label(f"{self.week0.strftime('%-d %b')} – {(self.week0 + timedelta(days=13)).strftime('%-d %b')}",
                       "k-cal-title", hexpand=True)
        nav.append(lbl)
        nav.append(ui.button("›", lambda: self._shift(7)))
        cal.append(nav)
        s = self.data["settings"]
        cal.append(ui.hbox(ui.label("", "k-day", width_chars=7), ui.label(f"in · {s['slot.linkedin']}", "k-lanehd",
                                                                            hexpand=True),
                           ui.label(f"𝕏 · {s['slot.x']}", "k-lanehd", hexpand=True), spacing=6))
        days = [d.strip() for d in s["days"].split(",")]
        for i in range(14):
            d = self.week0 + timedelta(days=i)
            if slots.DAYS[d.weekday()] not in days:
                continue
            row = ui.hbox(ui.label(d.strftime("%a %-d"), "k-day", width_chars=7, xalign=0), spacing=6)
            lanes = ui.hbox(spacing=6)
            lanes.set_homogeneous(True)
            lanes.set_hexpand(True)
            row.append(lanes)
            for site in ("linkedin", "x"):
                here = [p for p in posts if p["site"] == site and p["state"] != "skipped"
                        and (p["slot"] or p["posted_at"] or "")[:10] == d.isoformat()]
                lanes.append(self._lane(here[0] if here else None, d))
            cal.append(row)
        waiting = self._waiting()
        if waiting:
            cal.append(ui.label(f"Waiting for you · {len(waiting)}", "k-cal-title", xalign=0))
            for q in waiting[:2]:
                cal.append(self._lane(q, None))
            if len(waiting) > 2:
                cal.append(ui.meta(f"and {len(waiting) - 2} more: j / k to reach them"))
        cal.append(ui.meta("j k pick · a approve · s skip · p post now · m next free slot"))
        cal.set_size_request(300, -1)
        cal_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        cal_scroll.set_child(cal)
        cal_scroll.set_propagate_natural_width(True)
        # The rounded glass is the scroll area itself, so its corners stay round while the days scroll.
        cal.remove_css_class("k-cal")
        cal.add_css_class("k-cal-in")
        cal_scroll.add_css_class("k-cal")
        cal_scroll.set_overflow(Gtk.Overflow.HIDDEN)

        p = self._picked_post()
        mid = self._previews(p) if p else ui.soft(ui.meta("Nothing scheduled in these two weeks. Ideas waiting: "
                                                          f"{len(self.data['ideas'])}."))
        mid.set_hexpand(True)
        side = self._checks(p) if p else ui.vbox()
        side.set_size_request(250, -1)
        return ui.hbox(cal_scroll, mid, side, spacing=12)

    def _lane(self, p, d):
        if p is None:
            b = ui.label("", "k-lane", "k-empty", hexpand=True)
            return b
        state = p["state"]
        cls = {"posted": "k-done", "failed": "k-bad", "held": "k-bad", "scheduled": "k-set", "posting": "k-soon"}
        slot = p["slot"] or p["posted_at"]
        soon = state == "scheduled" and slot and datetime.fromisoformat(slot) - datetime.now() < timedelta(hours=24)
        if slot:
            text = f"{'✓ ' if state == 'posted' else ''}{slot[11:16]} {p['tool'] or p['topic'][:14]}"
        else:
            text = f"{SITE[p['site']]} · {p['tool'] or p['topic'][:24]}"
        sub = {"posted": "posted", "failed": "failed", "held": "held", "draft": "draft: approve it"}.get(
            state, _soon(slot) if soon else "")
        btn = Gtk.Button()
        btn.add_css_class("k-lane")
        btn.add_css_class("k-soon" if soon else cls.get(state, "k-set"))
        if p["id"] == self.picked:
            btn.add_css_class("k-picked")
        btn.set_child(ui.vbox(ui.label(text, "k-lane-t", xalign=0, ellipsize=Pango.EllipsizeMode.END),
                              ui.label(sub, "k-lane-s", xalign=0), spacing=0))
        btn.set_hexpand(True)
        btn.connect("clicked", lambda *_: self._pick(p["id"]))
        return btn

    def _previews(self, p):
        twin = next((q for q in self.data["posts"] if q["topic"] == p["topic"] and q["site"] != p["site"]
                     and q["state"] not in ("skipped",)), None)
        pair = {p["site"]: p}
        if twin:
            pair[twin["site"]] = twin
        cols = ui.hbox(spacing=14)
        for site in ("linkedin", "x"):
            q = pair.get(site)
            if not q:
                continue
            limit = 3000 if site == "linkedin" else 280
            head = ui.hbox(ui.label(SITE[site], "k-site"),
                           ui.label("LinkedIn" if site == "linkedin" else "X", "k-colhd"),
                           ui.label(f"{len(q['text']):,}/{limit:,}", "k-count", hexpand=True, xalign=1), spacing=8)
            text = q["text"]
            if site == "linkedin" and len(text) > 210:
                text = text[:210].rsplit(" ", 1)[0] + "… see more"
            body = ui.label(text, "k-post", xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
            box = ui.vbox(head, body, spacing=10, cls="k-preview")
            if q["image"]:
                box.append(ui.picture(q["image"], height=170 if site == "linkedin" else 120))
            if q["reply"]:
                box.append(ui.meta(f"↳ reply: {q['reply']}"))
            box.set_hexpand(True)
            cols.append(box)
        scroll = Gtk.ScrolledWindow(vexpand=True, hexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.set_propagate_natural_width(False)   # the previews take what's left; they never widen the panel
        scroll.set_child(cols)
        return scroll

    def _checks(self, p):
        checks = ui.vbox(ui.label("Checks", "k-colhd", xalign=0), spacing=6, cls="k-side")
        for text, ok in self._check_list(p):
            checks.append(ui.hbox(ui.label("●", "k-dot", f"k-dot-{ok}"),
                                  ui.label(text, "k-check", xalign=0, wrap=True), spacing=8))
        src = json.loads(p["source"] or "{}")
        frm = ui.vbox(ui.label("From", "k-colhd", xalign=0),
                      ui.mono("\n".join(f"{k}: {v}" for k, v in src.items()) or p["kind"]), spacing=6, cls="k-side")
        st = ui.vbox(ui.hbox(ui.chip(p["state"], STATE_COLOR.get(p["state"], "gray")),
                             ui.label(f"{SITE[p['site']]} · {_when(p['slot'] or p['posted_at'])}", "k-meta"),
                             spacing=8), spacing=6)
        if p["held_reason"] or p["error"]:
            st.append(ui.notice(p["held_reason"] or "Couldn't post", p["error"], color="red"))
        acts = []
        if p["state"] in ("draft", "held") and not p["slot"]:
            acts = [("Approve", lambda: self._do("approve", p["id"]), "primary", "", "a"),
                    ("Skip", lambda: self._do("skip", p["id"]), "danger", "", "s")]
        elif p["state"] in ("scheduled", "held", "failed", "draft"):
            if p["scheduler"] in ("kirti", ""):
                acts = [("Post now", lambda: self._do("publish", p["id"], "--force"), "primary", "", "p"),
                        ("Move", lambda: self._do("move", p["id"], "--at", "next"), "", "", "m"),
                        ("Skip", lambda: self._do("skip", p["id"]), "danger", "", "s")]
            else:
                st.append(ui.meta("Scheduled outside Kīrti (LinkedIn's own scheduler, or by hand): "
                                  "change it there."))
        if p["url"]:
            acts.append(("Open", lambda: self._open(p["url"]), "", "", "o"))
        box = ui.vbox(st, checks, frm, spacing=12)
        if acts:
            row = ui.buttons(acts)
            if isinstance(row, Gtk.Box):   # stacked, so the column keeps its width
                row.set_orientation(Gtk.Orientation.VERTICAL)
            box.append(row)
        return box

    def _check_list(self, p):
        """What can be known locally; the writer's own checks (claims vs
        changelog, image looked over) arrive with drafts it writes."""
        out = []
        limit = 3000 if p["site"] == "linkedin" else 280
        out.append((f"Length {len(p['text']):,} of {limit:,}", "ok" if len(p["text"]) <= limit else "bad"))
        out.append(("Has an image" if p["image"] else "No image", "ok" if p["image"] else "warn"))
        if p["site"] == "x" and "http" in p["text"]:
            out.append(("The link goes in a reply", "ok"))
        lowered = p["text"].lower()
        if any(w in lowered for w in (" i approved", " i built", " i had ")):
            out.append(("A line about you: yours to confirm", "warn"))
        return out

    # ───────── Posted
    def _searchbar(self, tab, placeholder):
        e = Gtk.SearchEntry(placeholder_text=placeholder, hexpand=True)
        e.set_text(self.query[tab])
        e.connect("search-changed", lambda w: self._search(tab, w.get_text()))
        self._entry = e
        seg = ui.segmented(SORTS[tab], self.sort[tab], lambda k: self._sort(tab, k))
        return ui.hbox(e, seg, spacing=10)

    def _posted(self):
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
        lst = ui.vbox(spacing=6)
        for p in rows:
            m = json.loads(p["metrics"] or "{}")
            nums = " · ".join(f"{v} {k}" for k, v in m.items() if k != "at") or "numbers after the tracker runs"
            row = ui.hbox(ui.label(SITE[p["site"]], "k-site"),
                          ui.vbox(ui.label(p["topic"], "k-rowt", xalign=0, ellipsize=Pango.EllipsizeMode.END),
                                  ui.meta(f"{_when(p['posted_at'] or p['slot'])} · {nums}"), spacing=1),
                          spacing=10, cls="k-row")
            row.get_last_child().set_hexpand(True)
            if p["url"]:
                row.append(ui.button("Open", lambda u=p["url"]: self._open(u)))
            lst.append(row)
        if not rows:
            lst.append(ui.meta(f"No posts match “{q}”." if q else "Nothing posted yet."))
        total = sum(1 for p in self.data["posts"] if p["state"] == "posted")
        note = ui.meta(f"{len(rows)} of {total} · sorted {dict(SORTS['Posted'])[key].lower()}")
        return ui.vbox(self._searchbar("Posted", "Search posts: any words, any order"), note, self._scroll(lst),
                       spacing=10)

    # ───────── Network
    def _network(self):
        people = self.data["people"]
        s = self.data["sent_today"]
        stat = ui.hbox(spacing=12)
        for title, n, cap in (("LinkedIn today", s["linkedin"], 20), ("X today", s["x"], 25),
                              ("LinkedIn this week", self.data["sent_week"], 80)):
            stat.append(ui.soft(ui.ring(min(1, n / cap), "gray", size=58, child=ui.label(str(n), "k-ringn")),
                                ui.label(title, "k-rowt"), ui.meta(f"of {cap}"), spacing=4))
        funnel = {k: sum(1 for p in people if p["status"] in v) for k, v in
                  (("requested", ("sent", "accepted")), ("accepted", ("accepted",)), ("followed", ("followed",)))}
        rate = f"{funnel['accepted'] * 100 // funnel['requested']}%" if funnel["requested"] else "—"
        stat.append(ui.soft(ui.label(f"{funnel['requested']} requested · {funnel['accepted']} accepted · {rate}",
                                     "k-rowt"),
                            ui.meta(f"{funnel['followed']} followed on X · next run at 10:13"), spacing=4))
        q = self.query["Network"]
        rows = [p for p in people if p["action"] != "skip"
                and _words_match(f"{p['name']} {p['headline']} {p['company']} {p['why']}", q)]
        key = self.sort["Network"]
        hello = {"founder", "recruiter"}
        rows.sort(key=lambda p: (p["last_ts"], p["key"]), reverse=key == "newest")
        if key == "name":
            rows.sort(key=lambda p: (p["name"].lower(), p["key"]))
        elif key == "score":
            rows.sort(key=lambda p: (-p["score"], p["key"]))
        if key in ("newest", "score"):  # say hello first: accepted founders and recruiters
            rows.sort(key=lambda p: 0 if p["status"] == "accepted" and p["category"] in hello else 1)
        lst = ui.vbox(spacing=6)
        for p in rows[:200]:
            if p["status"] == "accepted" and p["category"] in hello:
                chip = ui.chip("accepted · say hello", "peach")
            else:
                chip = ui.chip(p["status"] or p["action"], {"accepted": "green", "sent": "gray",
                                                            "followed": "gray"}.get(p["status"], "gray"))
            row = ui.hbox(ui.label("in" if p["platform"] == "linkedin" else "𝕏", "k-site"),
                          ui.vbox(ui.label(p["name"] or p["key"], "k-rowt", xalign=0),
                                  ui.meta(p["headline"][:90] or p["why"][:90]), spacing=1),
                          chip, ui.button("Open", lambda u=p["profile"]: self._open(u)), spacing=10, cls="k-row")
            row.get_first_child().get_next_sibling().set_hexpand(True)
            lst.append(row)
        if not rows:
            lst.append(ui.meta(f"No one matches “{q}”." if q else "No one yet."))
        return ui.vbox(stat, self._searchbar("Network", "Search people or companies"), self._scroll(lst), spacing=12)

    # ───────── Ideas
    def _ideas(self):
        add = Gtk.Entry(placeholder_text="A lesson from work, a note, a link… (never a client or project name)",
                        hexpand=True)
        add.connect("activate", lambda w: self._add_idea(w.get_text()))
        top = ui.hbox(add, ui.chip("work", "blue"), ui.button("Add", lambda: self._add_idea(add.get_text()),
                                                            "primary"), spacing=10)
        q = self.query["Ideas"]
        rows = [i for i in self.data["ideas"] if _words_match(f"{i['title']} {i['detail']} {i['tool']}", q)]
        key = self.sort["Ideas"]
        if key == "score":
            rows.sort(key=lambda i: (-i["score"], -i["id"]))
        elif key == "newest":
            rows.sort(key=lambda i: (i["created"], i["id"]), reverse=True)
        else:
            rows.sort(key=lambda i: (i["title"].lower(), i["id"]))
        lst = ui.vbox(spacing=6)
        for i in rows:
            text = ui.vbox(ui.label(i["title"], "k-rowt", xalign=0), ui.meta(i["detail"][:120]), spacing=1)
            text.set_hexpand(True)
            row = ui.hbox(ui.chip(i["kind"], "blue" if i["kind"] == "work" else "gray"), text,
                          ui.label(str(i["score"]), "k-count"), spacing=10, cls="k-row")
            if i["kind"] != "work":   # the writer writes about tools; a work lesson is yours to write
                row.append(ui.button("Write", lambda iid=i["id"]: self._do("write", iid)))
            lst.append(row)
        if not rows:
            lst.append(ui.meta(f"No ideas match “{q}”." if q else
                               "No ideas yet. Add one above; Kīrti will also find them in Vayu's releases."))
        return ui.vbox(top, self._searchbar("Ideas", "Search ideas"), self._scroll(lst), spacing=12)

    def _add_idea(self, text):
        text = text.strip()
        if not text:
            return
        self.background(lambda: subprocess.run(_kirti("idea", text, "--kind", "work"), capture_output=True,
                                               text=True, check=False),
                        lambda _r: self.reload())

    # ───────── Settings
    def _settings(self):
        s = self.data["settings"]
        edit = ui.button("Done" if self.editing else "Edit", self._toggle_edit, "primary" if self.editing else "")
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
        left = ui.soft(ui.label("How automatic", "k-colhd", xalign=0), level, ui.meta(explain),
                       ui.label("Posts a week, per site", "k-colhd", xalign=0), per,
                       ui.meta("Privacy-flagged drafts are always held, whatever the level."), spacing=10)
        right = ui.soft(ui.label("Slots", "k-colhd", xalign=0),
                        ui.kv([("Days", s["days"]), ("LinkedIn", s["slot.linkedin"]), ("X", s["slot.x"]),
                               ("Notice before", f"{s['notice_hours']} h"),
                               ("Missed slot", f"moves if later than {s['late_grace_hours']} h"),
                               ("X handle", s.get("x_handle") or "unset")], wrap=False),
                        ui.meta("Change these with `kirti set <key> <value>`."), spacing=10)
        head = ui.hbox(ui.meta("Read-only until you press Edit, so stray typing changes nothing."), spacing=10)
        head.get_first_child().set_hexpand(True)
        head.append(edit)
        cols = ui.hbox(left, right, spacing=14)
        cols.set_homogeneous(True)
        return ui.vbox(head, cols, self._about(), spacing=12)

    def _about(self):
        """The tool's logo and its verse (Devanagari; from site.toml, so it's the one verified copy)."""
        try:
            info = tomllib.loads((ROOT / "site.toml").read_text())
        except (OSError, tomllib.TOMLDecodeError):
            return ui.vbox()
        verse = ui.label(info["shloka"], "k-verse", xalign=0, wrap=True)
        text = ui.vbox(verse, ui.meta(info["shloka_meaning"]), ui.label(info["shloka_source"], "k-count", xalign=0),
                       spacing=6)
        text.set_hexpand(True)
        return ui.hbox(_logo(72), text, spacing=18, cls="k-side")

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
        sc.set_child(child)
        return sc

    def _search(self, tab, text):
        self.query[tab] = text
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
        self._rebuild()

    def editables(self):
        return [self._entry] if self._entry and self.tab in ("Posted", "Network", "Ideas") else []

    def _picked_post(self):
        return next((p for p in self.data["posts"] if p["id"] == self.picked), None) if self.data else None

    def _pick(self, pid):
        self.picked = pid
        self._rebuild()

    def _shift(self, days):
        self.week0 += timedelta(days=days)
        self._rebuild()

    def _waiting(self):
        return [p for p in self.data["posts"] if p["state"] in ("draft", "held") and not p["slot"]]

    def _week_posts(self):
        lo, hi = self.week0.isoformat(), (self.week0 + timedelta(days=14)).isoformat()
        return [p for p in self.data["posts"] if p["state"] != "skipped"
                and lo <= (p["slot"] or p["posted_at"] or "")[:10] < hi] + self._waiting()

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

    def key(self, name, row, mods):
        if self.data is None or mods & {"ctrl", "alt"}:
            return False
        if self.panel and isinstance(self.panel.get_focus(), Gtk.Editable):
            return False        # typing in a search or the idea box
        p = self._picked_post()
        if self.tab == "Week" and name in ("j", "k"):
            ids = [q["id"] for q in self._week_posts()]
            if ids:
                i = ids.index(self.picked) if self.picked in ids else -1
                self._pick(ids[(i + (1 if name == "j" else -1)) % len(ids)])
            return True
        if self.tab == "Week" and p and name == "a":
            if p["state"] in ("draft", "held") and not p["slot"]:
                self._do("approve", p["id"])
            return True
        if self.tab == "Week" and p and name in ("s", "p", "m") and p["scheduler"] in ("kirti", ""):
            if p["state"] in ("posted", "posting", "skipped"):
                return True
            if name == "s":
                self.confirm(f"Skip “{p['topic']}” on {p['site']}?", lambda: self._do("skip", p["id"]))
            elif name == "p":
                self.confirm(f"Post “{p['topic']}” on {p['site']} now?", lambda: self._do("publish", p["id"], "--force"))
            else:
                self._do("move", p["id"], "--at", "next")
            return True
        if name == "o" and p and p["url"]:
            self._open(p["url"])
            return True
        if name == "r":
            self.reload()
            return True
        if name == "slash" and self._entry and self.tab in ("Posted", "Network", "Ideas"):
            self._entry.grab_focus()
            return True
        return False
