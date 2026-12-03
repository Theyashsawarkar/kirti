#!/usr/bin/env python3
"""Press every button in Kīrti's window, on every page, section and sheet, and
report what each one did (status line, store change, errors).

Runs the real panel code inside a GTK window with a stand-in for Vyom's panel,
on a made-up store, with every outside effect faked: the browser (sutradhar),
systemctl, notices, Claude, Chromium and xdg-open. Run it on a private
headless screen, never the live desktop:

    scripts/ui_walk.sh            # makes the store, starts a headless sway, runs this
"""
import sys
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


def note(*a):
    LOG.append(" ".join(str(x) for x in a))


class FakeVim:
    mode = "normal"

    def confirm(self, q, action):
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
            before, fp.status = snapshot_store(), ""
            try:
                press(k2, w2)
            except Exception:  # noqa: BLE001
                ERRORS.append(f"{name} / {l2}: {traceback.format_exc()}")
                note(f"  ✗ {kind} {l2!r}: EXCEPTION")
                continue
            ch = diff(before, snapshot_store())
            after = (f"sheet={p.sheet} tab={p.tab} site={p.site} scope={p.scope} home={p.pext or p.next_ or ''} col={p.ncol} sort={p.sorts.get(p.tab, '')} filt={p.filt.get(p.tab, '')}"
                     f" kind={p.kindf.get(p.tab, '')} editing={p.editing} draft={p.draft or ''}")
            note(f"  · {kind} {str(l2)!r} → status={fp.status!r} {after} {'; '.join(ch)}")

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

    print("\n".join(LOG))
    print(f"\nopened: {len(opened)}")
    print(f"\nERRORS: {len(ERRORS)}")
    for e in ERRORS:
        print(e)
    GLib.idle_add(lambda: app_win.close())


if __name__ == "__main__":
    main()
