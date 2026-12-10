#!/usr/bin/env python3
"""Press every button in Kīrti's window, on every page, section and sheet, and
report what each one did (status line, store change, errors).

Runs the real panel code inside a GTK window with a stand-in for Vyom's panel,
on a made-up store, with every outside effect faked: the browser (sutradhar),
systemctl, notices, Claude, Chromium and xdg-open. Run it on a private
headless screen, never the live desktop:

    scripts/ui_walk.sh            # makes the store, starts a headless sway, runs this
"""
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path.home() / "personal/vyom"))

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk

from kirti import db, panel

LOG = []
ERRORS = []
# What the window rightly says in red in this made-up world: kirti refuses to write about a
# repo it can't see is public (gh is faked as failing), and the add box is empty.
EXPECTED = ("isn't a public repo", "Type the idea first")


def note(*a):
    LOG.append(" ".join(str(x) for x in a))


class FakeVim:
    mode = "normal"

    def confirm(self, q, action, **_kw):   # Vyom 0.14's dialog: detail, yes, danger
        note("    confirm:", q, "→ yes")
        action()

    def set_mode(self, m):
        self.mode = m


class FakePanel:
    """Just enough of Vyom's panel: rebuild, background (run now), status, tabs."""

    def __init__(self, plugin, win):
        self.p, self.win, self.vim, self.modal = plugin, win, FakeVim(), None
        self.status = ""

    def rebuild_card(self):
        self.win.set_child(self.p.build_card())

    def background(self, work, then=None):
        try:
            r = work()
        except Exception as e:  # noqa: BLE001
            r = e
        if then:
            then(r)

    def set_status(self, text, kind=None, clear_after=None):
        self.status = f"{kind or ''}:{text}"

    def select_tab(self, t):
        self.p.tab = t
        self.p.tab_changed(t)

    def get_focus(self):
        return None

    def set_focus(self, _w):
        pass

    def refresh_hints(self):
        pass


def walk(w):
    yield w
    c = w.get_first_child()
    while c is not None:
        yield from walk(c)
        c = c.get_next_sibling()


def text_of(w):
    return " ".join(x.get_label() for x in walk(w) if isinstance(x, Gtk.Label) and x.get_label()).strip()[:60]


def targets(root):
    """(kind, label, widget) for each thing a person can press."""
    out = []
    for w in walk(root):
        if isinstance(w, Gtk.Button):
            out.append(("button", text_of(w) or w.get_tooltip_text() or "?", w))
        elif isinstance(w, Gtk.Switch):
            out.append(("switch", "switch", w))
        else:
            ctl = w.observe_controllers()
            for i in range(ctl.get_n_items()):
                if isinstance(ctl.get_item(i), Gtk.GestureClick):
                    out.append(("click", text_of(w) or w.get_css_classes() and ".".join(w.get_css_classes()), w))
                    break
    return out


def press(kind, w):
    if kind == "button":
        w.emit("clicked")
    elif kind == "switch":
        w.set_active(not w.get_active())
    else:
        ctl = w.observe_controllers()
        for i in range(ctl.get_n_items()):
            g = ctl.get_item(i)
            if isinstance(g, Gtk.GestureClick):
                g.emit("released", 1, 1.0, 1.0)


def snapshot_store():
    con = db.connect()
    try:
        posts = {r["id"]: (r["state"], r["slot"]) for r in con.execute("SELECT id,state,slot FROM posts")}
        ideas = {r["id"]: r["state"] for r in con.execute("SELECT id,state FROM ideas")}
        sets = {r[0]: r[1] for r in con.execute("SELECT key,value FROM settings")}
    finally:
        con.close()
    return posts, ideas, sets


def diff(a, b):
    out = []
    for name, x, y in zip(("post", "idea", "setting"), a, b):
        for key in sorted(set(x) | set(y), key=str):
            if x.get(key) != y.get(key):
                out.append(f"{name} {key}: {x.get(key)} → {y.get(key)}")
    return out


def main():
    app_win = Gtk.Window(default_width=1200, default_height=760)
    vy = type("V", (), {"conf": {"vyom": {"width": 900, "height": 520, "scale": 1.25}}})()
    p = panel.Plugin(vy, {})
    fp = FakePanel(p, app_win)
    p.panel = fp
    opened = []
    p._open = lambda url: opened.append(url) or note("    opens:", url)
    app_win.present()
    p.data = p._load()
    p._style(p.data)

    def fresh(tab, setup=None):
        p.data = p._load()
        p.tab, p.sheet, p.editing, p.draft = tab, None, False, {}
        p.pext, p.next_, p.nfrom, p.nsite, p.ncol, p.hcur = {}, {}, False, "linkedin", 0, (0, 0)
        p._back = []
        p.sorts = {"Posts": "smart", "Network": "newest", "Ideas": "score"}
        p.filt = {"Posts": "all", "Network": "all", "Ideas": "waiting"}
        p.kindf = {"Network": "all", "Ideas": "all"}
        p.query = {"Posts": "", "Network": "", "Ideas": ""}
        p.site, p.scope = "linkedin", "this"
        p.cur.update({"Posts": 0, "Network": 0, "Ideas": 0})
        if setup:
            setup()
        fp.rebuild_card()
        return app_win.get_child()

    def run_page(name, tab, setup=None, limit=60):
        root = fresh(tab, setup)
        ts = targets(root)
        note(f"\n## {name}: {len(ts)} pressable")
        seen = set()
        for n, (kind, label, _w) in enumerate(ts[:limit]):
            label = str(label)
            if (kind, label) in seen or label in ('horizontal', 'vertical'):
                continue
            seen.add((kind, label))
            root = fresh(tab, setup)
            cur = targets(root)
            if n >= len(cur):
                note(f"  ! {label}: widget gone on rebuild")
                continue
            k2, l2, w2 = cur[n]
            before, fp.status, p._note = snapshot_store(), "", None
            try:
                press(k2, w2)
            except Exception:  # noqa: BLE001
                ERRORS.append(f"{name} / {l2}: {traceback.format_exc()}")
                note(f"  ✗ {kind} {l2!r}: EXCEPTION")
                continue
            ch = diff(before, snapshot_store())
            after = (f"sheet={p.sheet} tab={p.tab} site={p.site} scope={p.scope} home={p.pext or p.next_ or ''} col={p.ncol} sort={p.sorts.get(p.tab, '')} filt={p.filt.get(p.tab, '')}"
                     f" kind={p.kindf.get(p.tab, '')} editing={p.editing} draft={p.draft or ''}")
            said = f"{p._note[1]}:{p._note[0]}" if p._note else fp.status
            if p._note and p._note[1] == "bad" and not any(x in p._note[0] for x in EXPECTED):
                ERRORS.append(f"{name} / {l2}: said {p._note[0]!r}")
            note(f"  · {kind} {str(l2)!r} → status={said!r} {after} {'; '.join(ch)}")

    run_page("Home", "Home")
    run_page("Posts", "Posts")
    for st in p.data["stories"]:
        for site in st.v:
            run_page(f"Story sheet {st.topic[:30]} ({site})", "Posts",
                     lambda st=st, site=site: (setattr(p, "sheet", ("story", st.id)), setattr(p, "site", site)))
    run_page("Network", "Network")
    run_page("Network on X", "Network", lambda: setattr(p, "nsite", "x"))
    for person in p.data["people"][:2]:
        run_page(f"Person sheet {person['name']}", "Network", lambda k=person["key"]: setattr(p, "sheet", ("person", k)))
    run_page("Ideas", "Ideas")
    for idea in p.data["ideas"][:3]:
        run_page(f"Idea sheet {idea['title'][:30]}", "Ideas", lambda i=idea["id"]: setattr(p, "sheet", ("idea", i)))
    run_page("Add idea", "Ideas", lambda: setattr(p, "sheet", ("add", None)))
    for n, (sec, _ic) in enumerate(p.SECTIONS):
        run_page(f"Settings {sec} (read-only)", "Settings", lambda n=n: p.cur.__setitem__("Settings", n))
        run_page(f"Settings {sec} (editing)", "Settings",
                 lambda n=n: (p.cur.__setitem__("Settings", n), setattr(p, "editing", True)))

    # A failed version and one that may have gone out (unsure): Try again, It went out, Post again.
    con = db.connect()
    rows = con.execute("SELECT id FROM posts WHERE site='linkedin' ORDER BY id DESC LIMIT 2").fetchall()
    for (pid,), st in zip(rows, ("failed", "unsure")):
        con.execute("UPDATE posts SET state=?, error=? WHERE id=?", (st, "made-up: the browser stopped", pid))
    con.commit()
    con.close()
    p.data = p._load()
    for st in p.data["stories"]:
        if st.state() in ("failed", "unsure"):
            run_page(f"Story sheet {st.state()} {st.topic[:30]}", "Posts",
                     lambda st=st: (setattr(p, "sheet", ("story", st.id)), setattr(p, "site", "linkedin")))
    con = db.connect()
    pid = con.execute("SELECT id FROM posts WHERE site='linkedin' AND state!='unsure' ORDER BY id LIMIT 1").fetchone()[0]
    con.execute("UPDATE posts SET state='unsure' WHERE id=?", (pid,))
    con.commit()
    con.close()
    st = next(x for x in p._load()["stories"] if pid in [v["id"] for v in x.v.values()])
    fresh("Posts", lambda: (setattr(p, "sheet", ("story", st.id)), setattr(p, "site", "linkedin")))
    before = snapshot_store()
    p.v_post(1, "now")    # Space p n on an unsure one: Post again (asks first)
    note("  Post again (unsure):", p._note, "; ".join(diff(before, snapshot_store())))
    # Every story state, on both versions, alone and mixed: each sheet must fit the panel.
    note("\n## Story sheets in every state")
    limit = int(900 * 1.25)
    con = db.connect()
    sid, li, xx = con.execute("SELECT a.story, a.id, b.id FROM posts a JOIN posts b ON a.story=b.story AND a.site='linkedin' "
                              "AND b.site='x' ORDER BY a.id LIMIT 1").fetchone()
    con.close()
    soon = "2026-12-30T09:00"
    states = ["draft", "held", "scheduled", "failed", "unsure", "posted", "skipped"]
    combos = [(a, a) for a in states] + [("unsure", "failed"), ("failed", "scheduled"), ("posted", "failed"),
                                          ("draft", "scheduled"), ("scheduled", "unsure")]
    for a, b in combos:
        con = db.connect()
        for pid, st in ((li, a), (xx, b)):
            con.execute("UPDATE posts SET state=?, slot=?, error=?, scheduler='kirti' WHERE id=?",
                        (st, soon if st == "scheduled" else "", "made-up: it stopped" if st in ("failed", "unsure") else "", pid))
        con.commit()
        con.close()
        for site in ("linkedin", "x"):
            for scope in ("this", "both"):
                root = fresh("Posts", lambda site=site, scope=scope: (setattr(p, "sheet", ("story", sid)), setattr(p, "site", site),
                                                                      setattr(p, "scope", scope)))
                sheet = next((w for w in walk(root) if "k-sheet" in w.get_css_classes()), None)
                nat = sheet.measure(Gtk.Orientation.HORIZONTAL, -1)[1] if sheet else 0
                tall = sheet.measure(Gtk.Orientation.VERTICAL, nat)[0] if sheet else 0
                room = int(520 * 1.25) - 104 - p.NOTE_H - 14
                if tall > room:
                    ERRORS.append(f"story sheet LinkedIn {a} / X {b} on {site} ({scope}) needs {tall} px of height, more than {room}")
                btns = [text_of(w) for w in walk(sheet) if isinstance(w, Gtk.Button)] if sheet else []
                caps = [c.get_label() for w in (walk(sheet) if sheet else ()) if isinstance(w, Gtk.Button)
                        for c in walk(w) if isinstance(c, Gtk.Label) and "keycap" in c.get_css_classes()]
                if len(caps) != len(set(caps)):
                    ERRORS.append(f"story sheet LinkedIn {a} / X {b} on {site} ({scope}): one key on two buttons {caps}")
                st = next(x for x in p.data["stories"] if x.id == sid)
                note(f"  LinkedIn {a} · X {b} · {site} · {scope}: {nat} x {tall} px · card: {st.needs_line()} · {btns}")
                if nat > limit:
                    ERRORS.append(f"story sheet LinkedIn {a} / X {b} on {site} ({scope}) is {nat} px, more than {limit}")

    # Scheduled outside Kīrti (LinkedIn's own scheduler): only Mark posted, never Post now / Next slot.
    note("\n## Scheduled outside Kīrti")
    for sched_li, state_x in (("linkedin", "posted"), ("linkedin", "scheduled")):
        con = db.connect()
        con.execute("UPDATE posts SET state='scheduled', slot=?, error='', scheduler=? WHERE id=?", (soon, sched_li, li))
        con.execute("UPDATE posts SET state=?, slot=?, error='', scheduler='kirti' WHERE id=?", (state_x, soon, xx))
        con.commit()
        con.close()
        root = fresh("Posts", lambda: (setattr(p, "sheet", ("story", sid)), setattr(p, "site", "linkedin"),
                                       setattr(p, "scope", "this")))
        sheet = next((w for w in walk(root) if "k-sheet" in w.get_css_classes()), None)
        btns = [text_of(w) for w in walk(sheet) if isinstance(w, Gtk.Button)] if sheet else []
        tall = sheet.measure(Gtk.Orientation.VERTICAL, -1)[0] if sheet else 0
        note(f"  LinkedIn in LinkedIn's scheduler · X {state_x}: {tall} px tall · {btns}")
        if any(b and ("Post now" in b or "Next slot" in b or "Skip" in b) for b in btns):
            ERRORS.append(f"a post in LinkedIn's own scheduler offers {btns}")
        if not any(b and "Mark posted" in b for b in btns):
            ERRORS.append(f"a post in LinkedIn's own scheduler has no Mark posted: {btns}")
        if tall > int(520 * 1.25) - 104 - p.NOTE_H - 14:
            ERRORS.append(f"the sheet of a post in LinkedIn's own scheduler needs {tall} px of height")
        before = snapshot_store()
        p.v_post(1, "now")    # Space p n: nothing to do here
        note("  Space p n:", p._note, "; ".join(diff(before, snapshot_store())) or "store unchanged")
        if diff(before, snapshot_store()):
            ERRORS.append("Space p n changed a post in LinkedIn's own scheduler")

    # Mark both posted when one may not be out: it asks first, naming each version's state.
    con = db.connect()
    con.execute("UPDATE posts SET state='unsure', scheduler='kirti', error='made-up' WHERE id=?", (li,))
    con.execute("UPDATE posts SET state='failed', scheduler='kirti', error='made-up' WHERE id=?", (xx,))
    con.commit()
    con.close()
    os.environ["KIRTI_X_ENABLED"] = "0"   # X by hand: a failed X version offers Mark posted too
    fresh("Posts", lambda: (setattr(p, "sheet", ("story", sid)), setattr(p, "site", "linkedin"), setattr(p, "scope", "both")))
    n = len(LOG)
    p.v_mark(1, "posted")
    asked = [line for line in LOG[n:] if "confirm:" in line]
    os.environ.pop("KIRTI_X_ENABLED")
    note("  Mark both posted (unsure + failed):", asked)
    if not asked or "failed" not in asked[0] or "may be posted" not in asked[0]:
        ERRORS.append(f"Mark both posted on a failed and an unsure version didn't ask first: {asked}")

    # A dropped idea's sheet says what Restore does, not "you'll write it".
    con = db.connect()
    did = con.execute("SELECT id FROM ideas WHERE state='dropped' ORDER BY id LIMIT 1").fetchone()
    con.close()
    if did:
        root = fresh("Ideas", lambda: setattr(p, "sheet", ("idea", did[0])))
        labels = [w.get_label() for w in walk(root) if isinstance(w, Gtk.Label)]
        note("  dropped idea sheet:", [x for x in labels if x and x.isupper()])
        if "IF YOU RESTORE IT" not in labels:
            ERRORS.append(f"a dropped idea's sheet doesn't say what Restore does: {labels[:12]}")

    # The editor: Space p e on a draft opens its text; typed changes save through `kirti edit ID --text -`.
    note("\n## The editor")
    con = db.connect()
    pid = con.execute("SELECT id FROM posts WHERE state NOT IN ('posted','posting') AND site='linkedin' ORDER BY id LIMIT 1").fetchone()[0]
    con.execute("UPDATE posts SET state='draft', scheduler='kirti' WHERE id=?", (pid,))
    con.commit()
    con.close()
    st = next(x for x in p._load()["stories"] if pid in [v["id"] for v in x.v.values()])
    fresh("Posts", lambda: (setattr(p, "sheet", ("story", st.id)), setattr(p, "site", "linkedin")))
    p.v_post(1, "edit")
    note("  Space p e →", p.sheet, "editors:", list(p._editors), "hints:", [h.keys for h in p.tab_hints()])
    if p.sheet != ("edit", st.id) or pid not in p._editors:
        ERRORS.append(f"the editor didn't open for #{pid}")
    else:
        p._editors[pid].get_buffer().set_text("Made-up words, edited in the window.")
        p._edit_save()
        con = db.connect()
        text = con.execute("SELECT text FROM posts WHERE id=?", (pid,)).fetchone()[0]
        con.close()
        note("  saved:", repr(text), "status:", p._note, "back to:", p.sheet, p.site, p.scope)
        if p.sheet != ("story", st.id):
            ERRORS.append(f"the editor closed to {p.sheet}, not back to the story {st.id} it was opened from")
        if text != "Made-up words, edited in the window.":
            ERRORS.append(f"the editor's Ctrl+S didn't save #{pid}: {text!r}")

    note("\n## Keys with no button here")
    fresh("Home")
    p._note = None
    p.v_track(1, "")
    note("  R (read reach):", p._note)
    fresh("Network")
    p.v_version(1, "")
    note("  v on Network → site", p.nsite)
    fresh("Ideas")
    p.v_kind(1, "")
    note("  t on Ideas → kind", p.kindf["Ideas"])
    p.v_filter(1, "")
    p.v_filter(1, "")
    note("  f f on Ideas → filter", p.filt["Ideas"], [i["title"] for i in p._idea_list()])
    p._open_link("https://example.org/not-linkedin")
    note("  a non-LinkedIn link:", p._note)

    # Settings: a real edit, saved, read back.
    note("\n## Settings round trip")
    fresh("Settings", lambda: p.cur.__setitem__("Settings", 1))
    p._edit()
    p._put("per_week", 2)
    p._toggle_set("days", "mon")
    p._put("slot.x", "18:00")
    before = snapshot_store()
    p._save()
    note("  saved:", fp.status, "; ".join(diff(before, snapshot_store())))
    note("  reads back:", {key: p.data["settings"].get(key) for key in ("per_week", "days", "slot.x")})

    # Home by keyboard: walk every tile and open it.
    note("\n## Home by keyboard")
    fresh("Home")
    rows = {}
    for r, c, _fn in p._doors:
        rows[r] = rows.get(r, 0) + 1
    for r, n in sorted(rows.items()):
        for c in range(n):
            fresh("Home")
            p.hcur = (r, c)
            fp.rebuild_card()
            p.v_enter(1, "")
            note(f"  tile {r},{c} → tab={p.tab} filt={p.filt.get(p.tab)} posts={p.pext} net={p.next_} col={p.ncol} "
                 f"kind={p.kindf.get('Network')} sort={p.sorts.get(p.tab)} sheet={p.sheet}")
            back = p.escape()      # Esc: one step back, to Home on the same tile
            if not back or p.tab != "Home" or p.hcur != (r, c) or p.sheet or p.pext or p.nfrom:
                ERRORS.append(f"Esc after tile {r},{c} left tab={p.tab} tile={p.hcur} sheet={p.sheet} (took it: {back})")
            elif p.escape():
                ERRORS.append(f"a second Esc after tile {r},{c} didn't leave the panel to close")
    fresh("Network")
    p.v_pick(1, "+r")
    p.v_pick(1, "+1")
    p.v_sort(1, "")
    p.v_filter(1, "")
    note("  network keys: col", p.ncol, "row", p.cur["Network"], "sort", p.sorts["Network"], "kind", p.kindf["Network"])

    # Settings by keyboard only, the way Vyom calls it: Enter edits, j/k field, h/l change, Enter toggles.
    note("\n## Settings by keyboard")
    fresh("Settings", lambda: p.cur.__setitem__("Settings", 3))
    p.v_enter(1, "")                      # edit
    p.v_pick(1, "+r")                     # linkedin_per_day +1
    p.v_pick(1, "+1")                     # → per week
    p.v_pick(1, "-r")                     # −5
    p.v_pick(1, "last")                   # → categories
    p.v_pick(1, "+r")                     # → recruiter
    p.v_enter(1, "")                      # recruiter off
    note("  draft:", p.draft, "field", p.fcur, "sub", p.fsub, "hints:", [h.keys for h in p.tab_hints()])
    p.key("bracketleft", 0, set())        # [ : the section before (keeps the draft)
    note("  [ → section", p.cur["Settings"], "draft kept:", bool(p.draft))
    p.v_pick(1, "first")
    p.v_enter(1, "")                      # nothing on Writer's first field (a stepper)
    p.key("s", 0, {"ctrl"})               # save
    note("  saved:", fp.status, "net:", {k: p.data["net"].get(k) for k in ("linkedin_per_day", "linkedin_per_week", "categories")})
    note("  people from the ledger:", [x["name"] for x in p.data["people"] if x["name"] == "Zara Madeup"])
    fresh("Settings", lambda: p.cur.__setitem__("Settings", 0))
    p.v_enter(1, "")
    p.v_pick(1, "+1")                     # daily run
    p.v_enter(1, "")                      # on (a draft until saved)
    note("  daily run draft:", p.draft, "timer on before save:", p._load()["auto_on"])
    p.key("Escape", 0, set())
    note("  after Esc:", fp.status, "editing", p.editing, "timer on:", p._load()["auto_on"])

    # Every page's natural width must fit the panel, or the panel grows past the screen:
    # the demo store, then an empty one (the first run), where long empty-state texts live.
    limit = int(900 * 1.25)

    def widths(label):
        note(f"\n## Widths ({label}, panel {limit})")
        for tab in ("Home", "Posts", "Network", "Ideas", "Settings"):
            setups = [("", None)]
            if tab == "Settings":
                setups = [(f" {sec}", lambda n=n: p.cur.__setitem__("Settings", n)) for n, (sec, _ic) in enumerate(p.SECTIONS)]
                setups += [(f" {sec} editing", lambda n=n: (p.cur.__setitem__("Settings", n), setattr(p, "editing", True)))
                           for n, (sec, _ic) in enumerate(p.SECTIONS)]
            if tab == "Ideas":
                setups += [(f" {f}", lambda f=f: p.filt.__setitem__("Ideas", f)) for f, _n in p.IDEA_FILTERS]
                setups.append((" add", lambda: setattr(p, "sheet", ("add", None))))
            if tab == "Posts":
                setups += [(f" {f}", lambda f=f: p.filt.__setitem__("Posts", f)) for f, _n in p.POST_FILTERS]
                setups += [(f" sheet {st.id}", lambda st=st: setattr(p, "sheet", ("story", st.id))) for st in p.data["stories"]]
            if tab == "Network":
                setups.append((" on X", lambda: setattr(p, "nsite", "x")))
                setups += [(f" sheet {x['key']}", lambda x=x: setattr(p, "sheet", ("person", x["key"]))) for x in p.data["people"][:3]]
            for what, setup in setups:
                root = fresh(tab, setup)
                nat = root.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
                sheet = root.get_last_child()   # an overlay doesn't measure its sheet: measure it too
                while sheet is not None and "k-sheet" not in sheet.get_css_classes():
                    sheet = sheet.get_prev_sibling()
                if sheet is not None:
                    nat = max(nat, sheet.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
                    tall, room = sheet.measure(Gtk.Orientation.VERTICAL, nat)[0], int(520 * 1.25) - 104 - p.NOTE_H - 14
                    if tall > room:
                        ERRORS.append(f"{label}: {tab}{what}'s sheet needs {tall} px of height, more than {room}")
                note(f"  {tab}{what}: {nat}")
                if nat > limit:
                    ERRORS.append(f"{label}: {tab}{what} is {nat} px wide, more than the panel's {limit}")

    widths("demo store")
    empty = tempfile.mkdtemp()
    os.environ["KIRTI_DATA"] = empty
    p.data = p._load()
    note("  empty store:", len(p.data["posts"]), "posts,", len(p.data["people"]), "people,", len(p.data["ideas"]), "ideas")
    widths("empty store")
    os.environ.pop("KIRTI_DATA")

    # A year-sized made-up store (3000 stories, 5000 people, 5000 ideas): the desktop must feel fast.
    # Budgets: a page builds (and lays out) in 500 ms, a cursor move in 50 ms, a search in 150 ms.
    note("\n## Timing on a big store")
    big = tempfile.mkdtemp()
    os.environ["KIRTI_DATA"] = big
    subprocess.run([sys.executable, str(ROOT / "scripts" / "demo.py"), "--big"], check=True, capture_output=True)
    budget = {"build": 500, "move": 50, "search": 150}

    def timed(what, label, fn):
        t0 = time.monotonic()
        fn()
        root = app_win.get_child()
        root.measure(Gtk.Orientation.HORIZONTAL, -1)
        root.measure(Gtk.Orientation.VERTICAL, 1100)
        ms = (time.monotonic() - t0) * 1000
        note(f"  {label}: {ms:.0f} ms (budget {budget[what]})")
        if ms > budget[what]:
            ERRORS.append(f"big store: {label} took {ms:.0f} ms, over its {budget[what]} ms budget")

    for tab in ("Home", "Posts", "Network", "Ideas"):
        fresh(tab)   # loads the store (not timed: it runs in a thread in the window)
        p._memos = {}   # the first build after a load works its lists out: time that one
        timed("build", f"{tab}: build the page", fp.rebuild_card)
        for arg in ("+1", "+r", "+1", "-1", "-r", "last", "-1", "first", "+5", "+5", "-5", "last", "-5", "first"):
            timed("move", f"{tab}: cursor {arg} ({ {'last': 'G', 'first': 'gg', '+5': 'Ctrl+d', '-5': 'Ctrl+u'}.get(arg, arg)})",
                  lambda arg=arg: p.v_pick(1, arg))
            if p._cursor_key() not in p._cards:   # the card the cursor is on must be built (and highlighted)
                ERRORS.append(f"big store: {tab}: after {arg} the cursor's card {p._cursor_key()} isn't on the page")
        if tab in p.query:
            def search(tab=tab):
                p.query[tab] = "made 1"
                p.shown[tab] = p.PAGES[tab]
                fp.rebuild_card()   # the new search's list is worked out here: it's in the time
            timed("search", f"{tab}: a search key (the rebuild after typing)", search)
            p.query[tab] = ""
    # G, Enter, Esc on a long list: the picked card is back in view once the sheet closes.
    note("\n## Big store: the picked card after a sheet closes")

    def settle(ms=400):
        end = time.monotonic() + ms / 1000
        ctx = GLib.MainContext.default()
        while time.monotonic() < end:
            ctx.iteration(False)
            time.sleep(0.005)

    for tab in ("Posts", "Network", "Ideas"):
        fresh(tab)
        settle()
        p.v_pick(1, "last")
        settle()
        picked = p._cursor_key()
        note(f"  {tab}: {len(p._items())} items, G picked {picked}")
        p.v_enter(1, "")
        settle()
        opened_sheet = p.sheet
        p._close_sheet()
        settle(600)
        if p._cursor_key() != picked or not opened_sheet:
            ERRORS.append(f"big store: {tab}: G, Enter, Esc left the cursor on {p._cursor_key()}, not the picked {picked} "
                          f"(sheet {opened_sheet})")
        w = p._cursor_w
        sc = w.get_ancestor(Gtk.ScrolledWindow) if w is not None else None
        ok, b = w.compute_bounds(sc) if sc is not None else (False, None)
        inside = ok and b.get_y() >= -1 and b.get_y() + b.get_height() <= sc.get_height() + 1
        note(f"  {tab}: card {p._cursor_key()} at y={b.get_y() if ok else '?'}…{b.get_y() + b.get_height() if ok else '?'} "
             f"in a {sc.get_height() if sc else '?'} px scroller: {'in view' if inside else 'OUT OF VIEW'}")
        if not inside:
            ERRORS.append(f"big store: {tab}: after G, Enter, Esc the picked card isn't in view")
    os.environ.pop("KIRTI_DATA")

    print("\n".join(LOG))
    print(f"\nopened: {len(opened)}")
    print(f"\nERRORS: {len(ERRORS)}")
    for e in ERRORS:
        print(e)
    GLib.idle_add(lambda: app_win.close())


if __name__ == "__main__":
    main()
