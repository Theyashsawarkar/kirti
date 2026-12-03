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
GROUPS = {" p": "the post or idea", " a": "add", " o": "open", " y": "copy", " g": "go to", " e": "edit"}

# KEYBINDS (generated from kirti/vim.py by scripts/keybinds.py; don't edit by hand)
# keybind-group: Vyom/kirti | Space p | The post or idea
# keybind-group: Vyom/kirti | Space a | Add
# keybind-group: Vyom/kirti | Space o | Open
# keybind-group: Vyom/kirti | Space y | Copy
# keybind-group: Vyom/kirti | Space g | Go to
# keybind-group: Vyom/kirti | Space e | Edit
# keybind: Vyom/kirti cursor:normal | j | Move down (the next row of tiles or covers, the next person, the next section or field)
# keybind: Vyom/kirti cursor:normal | k | Move up
# keybind: Vyom/kirti cursor:normal | l | Move right (the next tile or cover, the next column; while editing: change the value)
# keybind: Vyom/kirti cursor:normal | h | Move left
# keybind: Vyom/kirti cursor:normal | g g | Jump to the first
# keybind: Vyom/kirti cursor:normal | G | Jump to the last
# keybind: Vyom/kirti cursor:normal | Ctrl+d | Move two rows down
# keybind: Vyom/kirti cursor:normal | Ctrl+u | Move two rows up
# keybind: Vyom/kirti cursor:normal | Enter | Open the picked tile, post, person or idea (Settings: edit, then toggle)
# keybind: Vyom/kirti cursor:normal | o | Open the post's link or the person's profile
# keybind: Vyom/kirti page:normal | / | Search this page (any words, any order)
# keybind: Vyom/kirti page:normal | f | Show the next filter (All, Needs you, Coming up…)
# keybind: Vyom/kirti page:normal | [ | Show the month before (Home), the section before (Settings)
# keybind: Vyom/kirti page:normal | ] | Show the month after (Home), the section after (Settings)
# keybind: Vyom/kirti page:normal | b | Act on this version or both (in a post)
# keybind: Vyom/kirti page:normal | s | Sort the list by the next order (Posts, Network, Ideas)
# keybind: Vyom/kirti leader:normal | Space p a | Approve the post (this version or both)
# keybind: Vyom/kirti leader:normal | Space p n | Post it now (asks first)
# keybind: Vyom/kirti leader:normal | Space p m | Move it to the next free slot
# keybind: Vyom/kirti leader:normal | Space p s | Skip it (asks first; it won't go out)
# keybind: Vyom/kirti leader:normal | Space p e | Edit its text
# keybind: Vyom/kirti leader:normal | Space p w | Write the idea's posts, both versions (Ideas)
# keybind: Vyom/kirti leader:normal | Space p d | Drop the idea (Ideas)
# keybind: Vyom/kirti leader:normal | Space p l | Push the idea down the list for a week (Ideas)
# keybind: Vyom/kirti leader:normal | Space a i | Add an idea
# keybind: Vyom/kirti leader:normal | Space r | Run today's outreach within your limits (asks first)
# keybind: Vyom/kirti leader:normal | Space o o | Open the post's link or the person's profile
# keybind: Vyom/kirti leader:normal | Space y t | Copy the post's text
# keybind: Vyom/kirti leader:normal | Space y l | Copy the post's link
# keybind: Vyom/kirti leader:normal | Space g h | Go to Home (calendar and reach)
# keybind: Vyom/kirti leader:normal | Space g p | Go to Posts
# keybind: Vyom/kirti leader:normal | Space g n | Go to Network
# keybind: Vyom/kirti leader:normal | Space g i | Go to Ideas
# keybind: Vyom/kirti leader:normal | Space , | Go to Settings
# keybind: Vyom/kirti leader:normal | Space e e | Edit the settings (again: save)
# END KEYBINDS

CURSOR = [
    B("j", "pick:+1", "Move down (the next row of tiles or covers, the next person, the next section or field)"),
    B("k", "pick:-1", "Move up"),
    B("l", "pick:+r", "Move right (the next tile or cover, the next column; while editing: change the value)"),
    B("h", "pick:-r", "Move left"),
    B("<Down>", "pick:+1", "", hidden=True),
    B("<Up>", "pick:-1", "", hidden=True),
    B("<Right>", "pick:+r", "", hidden=True),
    B("<Left>", "pick:-r", "", hidden=True),
    B("gg", "pick:first", "Jump to the first"),
    B("G", "pick:last", "Jump to the last"),
    B("<C-d>", "pick:+5", "Move two rows down"),
    B("<C-u>", "pick:-5", "Move two rows up"),
    B("<CR>", "enter", "Open the picked tile, post, person or idea (Settings: edit, then toggle)"),
    B("o", "open", "Open the post's link or the person's profile"),
]
PAGE = [
    B("/", "find", "Search this page (any words, any order)"),
    B("f", "filter", "Show the next filter (All, Needs you, Coming up…)"),
    B("[", "month:-1", "Show the month before (Home), the section before (Settings)"),
    B("]", "month:+1", "Show the month after (Home), the section after (Settings)"),
    B("b", "scope", "Act on this version or both (in a post)"),
    B("s", "sort", "Sort the list by the next order (Posts, Network, Ideas)"),
]
LEADER = [
    B(" pa", "post:approve", "Approve the post (this version or both)"),
    B(" pn", "post:now", "Post it now (asks first)"),
    B(" pm", "post:move", "Move it to the next free slot"),
    B(" ps", "post:skip", "Skip it (asks first; it won't go out)"),
    B(" pe", "post:edit", "Edit its text"),
    B(" pw", "write", "Write the idea's posts, both versions (Ideas)"),
    B(" pd", "idea:drop", "Drop the idea (Ideas)"),
    B(" pl", "idea:later", "Push the idea down the list for a week (Ideas)"),
    B(" ai", "add_idea", "Add an idea"),
    B(" r", "outreach", "Run today's outreach within your limits (asks first)"),
    B(" oo", "open", "Open the post's link or the person's profile"),
    B(" yt", "copy:text", "Copy the post's text"),
    B(" yl", "copy:link", "Copy the post's link"),
    B(" gh", "go:Home", "Go to Home (calendar and reach)"),
    B(" gp", "go:Posts", "Go to Posts"),
    B(" gn", "go:Network", "Go to Network"),
    B(" gi", "go:Ideas", "Go to Ideas"),
    B(" ,", "go:Settings", "Go to Settings"),
    B(" ee", "edit", "Edit the settings (again: save)"),
]

SECTIONS = [("kirti cursor", "normal", "Move and open", CURSOR), ("kirti page", "normal", "This page", PAGE),
            ("kirti leader", "normal", "Leader (Space)", LEADER)]


def keys(_tab):
    return CURSOR + PAGE + LEADER
