"""Kīrti's keys, as data (Vayu's Space-leader grammar, Vyom ADR 0008).

NORMAL mode: j / k move the cursor (the picked post on Week, the row on the
lists), gg / G jump to the ends, Enter opens or acts on it, / searches the
list, i types in the tab's box. Space is the leader: p the picked post
(this tool's noun), and the shared groups: a add, o open, y copy, s sort,
g go to, e edit. Tabs are Vyom's own (H / L, Tab, Ctrl+1..5).

An action "verb:arg" runs Plugin.v_<verb>(count, arg) in kirti/panel.py.
`python3 scripts/keybinds.py` writes the `# keybind:` lines below from this
file (tests check they match).
"""
from vyom.keys import Bind

B = Bind
LISTS = {"Posted", "Network", "Ideas"}
GROUPS = {" p": "the picked post", " a": "add", " o": "open", " y": "copy", " s": "sort", " g": "go to", " e": "edit"}

# KEYBINDS (generated from kirti/vim.py by scripts/keybinds.py; don't edit by hand)
# keybind-group: Vyom/kirti | Space p | The picked post
# keybind-group: Vyom/kirti | Space a | Add
# keybind-group: Vyom/kirti | Space o | Open
# keybind-group: Vyom/kirti | Space y | Copy
# keybind-group: Vyom/kirti | Space s | Sort
# keybind-group: Vyom/kirti | Space g | Go to
# keybind-group: Vyom/kirti | Space e | Edit
# keybind: Vyom/kirti cursor:normal | j | Move to the next post or row
# keybind: Vyom/kirti cursor:normal | k | Move to the previous post or row
# keybind: Vyom/kirti cursor:normal | g g | Jump to the first post or row
# keybind: Vyom/kirti cursor:normal | G | Jump to the last post or row
# keybind: Vyom/kirti cursor:normal | Ctrl+d | Move 5 down
# keybind: Vyom/kirti cursor:normal | Ctrl+u | Move 5 up
# keybind: Vyom/kirti cursor:normal | Enter | Open the picked post's link, the person's profile, or write the idea
# keybind: Vyom/kirti cursor:normal | o | Open the picked post's link or the person's profile
# keybind: Vyom/kirti week:normal | v | Switch to the same post on the other site (LinkedIn / X)
# keybind: Vyom/kirti week:normal | [ | Show the two weeks before
# keybind: Vyom/kirti week:normal | ] | Show the two weeks after
# keybind: Vyom/kirti lists:normal | / | Search this list (any words, any order)
# keybind: Vyom/kirti leader:normal | Space p a | Approve the picked draft (it gets the next free slot)
# keybind: Vyom/kirti leader:normal | Space p m | Move the picked post to the next free slot
# keybind: Vyom/kirti leader:normal | Space p n | Post the picked post now (asks first)
# keybind: Vyom/kirti leader:normal | Space p s | Skip the picked post (asks first; it won't go out)
# keybind: Vyom/kirti leader:normal | Space p w | Write the picked idea's posts (Ideas)
# keybind: Vyom/kirti leader:normal | Space a i | Add an idea (types in the idea box)
# keybind: Vyom/kirti leader:normal | Space o o | Open the picked post's link or the person's profile
# keybind: Vyom/kirti leader:normal | Space y t | Copy the picked post's text
# keybind: Vyom/kirti leader:normal | Space y l | Copy the picked post's link
# keybind: Vyom/kirti leader:normal | Space s n | Sort the list newest first
# keybind: Vyom/kirti leader:normal | Space s o | Sort the list oldest first
# keybind: Vyom/kirti leader:normal | Space s a | Sort the list by name, A to Z
# keybind: Vyom/kirti leader:normal | Space s z | Sort the list by name, Z to A
# keybind: Vyom/kirti leader:normal | Space s b | Sort the list best first (score)
# keybind: Vyom/kirti leader:normal | Space g w | Go to the week
# keybind: Vyom/kirti leader:normal | Space g p | Go to what was posted
# keybind: Vyom/kirti leader:normal | Space g n | Go to the network
# keybind: Vyom/kirti leader:normal | Space g i | Go to the ideas
# keybind: Vyom/kirti leader:normal | Space , | Go to the settings
# keybind: Vyom/kirti leader:normal | Space e e | Edit the settings (they open read-only; again to finish)
# END KEYBINDS

CURSOR = [
    B("j", "pick:+1", "Move to the next post or row"),
    B("k", "pick:-1", "Move to the previous post or row"),
    B("<Down>", "pick:+1", "", hidden=True),
    B("<Up>", "pick:-1", "", hidden=True),
    B("gg", "pick:first", "Jump to the first post or row"),
    B("G", "pick:last", "Jump to the last post or row"),
    B("<C-d>", "pick:+5", "Move 5 down"),
    B("<C-u>", "pick:-5", "Move 5 up"),
    B("<CR>", "enter", "Open the picked post's link, the person's profile, or write the idea"),
    B("o", "open", "Open the picked post's link or the person's profile"),
]
WEEK = [
    B("v", "twin", "Switch to the same post on the other site (LinkedIn / X)", when="Week"),
    B("[", "weeks:-1", "Show the two weeks before", when="Week"),
    B("]", "weeks:+1", "Show the two weeks after", when="Week"),
]
LIST = [
    B("/", "find", "Search this list (any words, any order)", when=LISTS),
]
LEADER = [
    B(" pa", "post:approve", "Approve the picked draft (it gets the next free slot)"),
    B(" pm", "post:move", "Move the picked post to the next free slot"),
    B(" pn", "post:now", "Post the picked post now (asks first)"),
    B(" ps", "post:skip", "Skip the picked post (asks first; it won't go out)"),
    B(" pw", "write", "Write the picked idea's posts (Ideas)"),
    B(" ai", "add_idea", "Add an idea (types in the idea box)"),
    B(" oo", "open", "Open the picked post's link or the person's profile"),
    B(" yt", "copy:text", "Copy the picked post's text"),
    B(" yl", "copy:link", "Copy the picked post's link"),
    B(" sn", "sort:newest", "Sort the list newest first"),
    B(" so", "sort:oldest", "Sort the list oldest first"),
    B(" sa", "sort:name", "Sort the list by name, A to Z"),
    B(" sz", "sort:name-desc", "Sort the list by name, Z to A"),
    B(" sb", "sort:score", "Sort the list best first (score)"),
    B(" gw", "go:Week", "Go to the week"),
    B(" gp", "go:Posted", "Go to what was posted"),
    B(" gn", "go:Network", "Go to the network"),
    B(" gi", "go:Ideas", "Go to the ideas"),
    B(" ,", "go:Settings", "Go to the settings"),
    B(" ee", "edit", "Edit the settings (they open read-only; again to finish)"),
]

SECTIONS = [("kirti cursor", "normal", "Move and open", CURSOR), ("kirti week", "normal", "Week", WEEK),
            ("kirti lists", "normal", "Lists", LIST), ("kirti leader", "normal", "Leader (Space)", LEADER)]


def keys(_tab):
    return CURSOR + WEEK + LIST + LEADER
