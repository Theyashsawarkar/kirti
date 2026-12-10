"""Kīrti's keys, as data (Vayu's Space-leader grammar, Vyom ADR 0008).

NORMAL mode: h j k l move the cursor (Home's tiles, the covers, the board's
people, Settings' fields), gg / G jump to the ends, Enter opens or acts on
it, / searches the list. Space is the leader: p the picked post or idea
(this tool's noun), m mark, and the shared groups: a add, o open, y copy,
g go to, e edit. Tab / Shift+Tab switch the tabs (and Ctrl+1..5); H / L step
through the page's own sections, the row under the tabs (Posts: All, Needs you,
Coming up, Posted, Skipped; Ideas: its filters; Network: kinds; Home: months;
Settings: sections; an open post: LinkedIn / X).

An action "verb:arg" runs Plugin.v_<verb>(count, arg) in kirti/panel.py.
SHEET lists the keys kirti/panel.py's Plugin.key() takes itself (Tab in a
post, Esc, the add box's Enter): they get `# keybind:` lines too, but aren't
given to Vyom as binds. `python3 scripts/keybinds.py` writes the lines below
from this file (tests check they match).
"""
from vyom.keys import Bind

B = Bind
GROUPS = {" p": "the post or idea", " m": "mark", " a": "add", " o": "open", " y": "copy", " g": "go to", " e": "edit"}

# KEYBINDS (generated from kirti/vim.py by scripts/keybinds.py; don't edit by hand)
# keybind-group: Vyom/kirti | Space p | The post or idea
# keybind-group: Vyom/kirti | Space m | Mark
# keybind-group: Vyom/kirti | Space a | Add
# keybind-group: Vyom/kirti | Space o | Open
# keybind-group: Vyom/kirti | Space y | Copy
# keybind-group: Vyom/kirti | Space g | Go to
# keybind-group: Vyom/kirti | Space e | Edit
# keybind: Vyom/kirti cursor:normal | j | Move down (tiles, covers, people, fields)
# keybind: Vyom/kirti cursor:normal | k | Move up
# keybind: Vyom/kirti cursor:normal | l | Move right (editing: change the value)
# keybind: Vyom/kirti cursor:normal | h | Move left (editing: change the value)
# keybind: Vyom/kirti cursor:normal | g g | Jump to the first
# keybind: Vyom/kirti cursor:normal | G | Jump to the last
# keybind: Vyom/kirti cursor:normal | Ctrl+d | Move two rows down
# keybind: Vyom/kirti cursor:normal | Ctrl+u | Move two rows up
# keybind: Vyom/kirti cursor:normal | <C-f> | Show the next page (Posts, Network, Ideas)
# keybind: Vyom/kirti cursor:normal | <C-b> | Show the previous page
# keybind: Vyom/kirti cursor:normal | Enter | Open the picked one (Settings: edit)
# keybind: Vyom/kirti cursor:normal | o | Open the post's link or the profile
# keybind: Vyom/kirti page:normal | Tab | Switch to the next tab (Home, Posts, Network, Ideas, Settings)
# keybind: Vyom/kirti page:normal | Shift+Tab | Switch to the previous tab
# keybind: Vyom/kirti page:normal | H | Show the previous section (Posts: All, Needs you…; Home: month; a post: LinkedIn / X)
# keybind: Vyom/kirti page:normal | L | Show the next section
# keybind: Vyom/kirti page:normal | / | Search this page anew (any words, any order)
# keybind: Vyom/kirti page:normal | t | Show the next kind (Network, Ideas)
# keybind: Vyom/kirti page:normal | v | Switch LinkedIn / X (a post, Network)
# keybind: Vyom/kirti page:normal | b | Toggle this version / both (a post)
# keybind: Vyom/kirti page:normal | s | Sort by the next order
# keybind: Vyom/kirti page:normal | R | Update the reach now (asks first)
# keybind: Vyom/kirti page:normal | Ctrl+s | Save the settings (while editing)
# keybind: Vyom/kirti leader:normal | Space p a | Approve the post (failed: try again)
# keybind: Vyom/kirti leader:normal | Space p n | Post it now (asks first)
# keybind: Vyom/kirti leader:normal | Space p m | Move it to the next free slot
# keybind: Vyom/kirti leader:normal | Space p s | Skip it (asks first)
# keybind: Vyom/kirti leader:normal | Space p e | Edit its text (an editor; Ctrl+S saves)
# keybind: Vyom/kirti leader:normal | Space p r | Restore the post or idea
# keybind: Vyom/kirti leader:normal | Space p w | Write the idea's posts (Ideas)
# keybind: Vyom/kirti leader:normal | Space p d | Drop the idea (Ideas)
# keybind: Vyom/kirti leader:normal | Space p l | Move the idea down a week (Ideas)
# keybind: Vyom/kirti leader:normal | Space m p | Mark the post as posted (by hand)
# keybind: Vyom/kirti leader:normal | Space m h | Mark that you said hello (Network)
# keybind: Vyom/kirti leader:normal | Space a i | Add an idea
# keybind: Vyom/kirti leader:normal | Space r | Run today's outreach (asks first)
# keybind: Vyom/kirti leader:normal | Space o o | Open the post's link or the profile
# keybind: Vyom/kirti leader:normal | Space y t | Copy the post's text
# keybind: Vyom/kirti leader:normal | Space y l | Copy the post's link
# keybind: Vyom/kirti leader:normal | Space g h | Go to Home
# keybind: Vyom/kirti leader:normal | Space g p | Go to Posts
# keybind: Vyom/kirti leader:normal | Space g n | Go to Network
# keybind: Vyom/kirti leader:normal | Space g i | Go to Ideas
# keybind: Vyom/kirti leader:normal | Space , | Go to Settings
# keybind: Vyom/kirti leader:normal | Space e e | Edit the settings (again: save)
# keybind: Vyom/kirti sheet:normal | Esc | Go back a step (close the sheet; leave what Home opened), else close the panel
# keybind: Vyom/kirti typing:insert | Enter | Add the idea, or keep the X handle (typing)
# keybind: Vyom/kirti typing:insert | Shift+Enter | Add a new line (in the add box)
# keybind: Vyom/kirti typing:insert | Ctrl+u | Clear the search (while typing)
# keybind: Vyom/kirti typing:insert | Ctrl+s | Save the edited text (editor, typing)
# END KEYBINDS

CURSOR = [
    B("j", "pick:+1", "Move down (tiles, covers, people, fields)"),
    B("k", "pick:-1", "Move up"),
    B("l", "pick:+r", "Move right (editing: change the value)"),
    B("h", "pick:-r", "Move left (editing: change the value)"),
    B("<Down>", "pick:+1", "", hidden=True),
    B("<Up>", "pick:-1", "", hidden=True),
    B("<Right>", "pick:+r", "", hidden=True),
    B("<Left>", "pick:-r", "", hidden=True),
    B("gg", "pick:first", "Jump to the first"),
    B("G", "pick:last", "Jump to the last"),
    B("<C-d>", "pick:+5", "Move two rows down"),
    B("<C-u>", "pick:-5", "Move two rows up"),
    B("<C-f>", "page:+1", "Show the next page (Posts, Network, Ideas)"),
    B("<C-b>", "page:-1", "Show the previous page"),
    B("<PgDn>", "page:+1", "", hidden=True),
    B("<PgUp>", "page:-1", "", hidden=True),
    B("<CR>", "enter", "Open the picked one (Settings: edit)"),
    B("o", "open", "Open the post's link or the profile"),
]
PAGE = [
    B("<Tab>", "tab:+1", "Switch to the next tab (Home, Posts, Network, Ideas, Settings)"),
    B("<S-Tab>", "tab:-1", "Switch to the previous tab"),
    B("H", "section:-1", "Show the previous section (Posts: All, Needs you…; Home: month; a post: LinkedIn / X)"),
    B("L", "section:+1", "Show the next section"),
    B("/", "find", "Search this page anew (any words, any order)"),
    B("t", "kind", "Show the next kind (Network, Ideas)"),
    B("v", "version", "Switch LinkedIn / X (a post, Network)"),
    B("f", "filter", "", hidden=True),          # the old keys for what H / L do now
    B("[", "month:-1", "", hidden=True),
    B("]", "month:+1", "", hidden=True),
    B("b", "scope", "Toggle this version / both (a post)"),
    B("s", "sort", "Sort by the next order"),
    B("R", "track", "Update the reach now (asks first)"),
    B("<C-s>", "save", "Save the settings (while editing)"),
]
LEADER = [
    B(" pa", "post:approve", "Approve the post (failed: try again)"),
    B(" pn", "post:now", "Post it now (asks first)"),
    B(" pm", "post:move", "Move it to the next free slot"),
    B(" ps", "post:skip", "Skip it (asks first)"),
    B(" pe", "post:edit", "Edit its text (an editor; Ctrl+S saves)"),
    B(" pr", "post:restore", "Restore the post or idea"),
    B(" pw", "write", "Write the idea's posts (Ideas)"),
    B(" pd", "idea:drop", "Drop the idea (Ideas)"),
    B(" pl", "idea:later", "Move the idea down a week (Ideas)"),
    B(" mp", "mark:posted", "Mark the post as posted (by hand)"),
    B(" mh", "mark:hello", "Mark that you said hello (Network)"),
    B(" ai", "add_idea", "Add an idea"),
    B(" r", "outreach", "Run today's outreach (asks first)"),
    B(" oo", "open", "Open the post's link or the profile"),
    B(" yt", "copy:text", "Copy the post's text"),
    B(" yl", "copy:link", "Copy the post's link"),
    B(" gh", "go:Home", "Go to Home"),
    B(" gp", "go:Posts", "Go to Posts"),
    B(" gn", "go:Network", "Go to Network"),
    B(" gi", "go:Ideas", "Go to Ideas"),
    B(" ,", "go:Settings", "Go to Settings"),
    B(" ee", "edit", "Edit the settings (again: save)"),
]
# Taken by Plugin.key() before Vyom's binds: documented, never bound.
SHEET = [
    B("<Esc>", None, "Go back a step (close the sheet; leave what Home opened), else close the panel"),
    B("<CR>", None, "Add the idea, or keep the X handle (typing)", mode="insert"),
    B("<S-CR>", None, "Add a new line (in the add box)", mode="insert"),
    B("<C-u>", None, "Clear the search (while typing)", mode="insert"),
    B("<C-s>", None, "Save the edited text (editor, typing)", mode="insert"),
]

SECTIONS = [("kirti cursor", "normal", "Move and open", CURSOR), ("kirti page", "normal", "This page", PAGE),
            ("kirti leader", "normal", "Leader (Space)", LEADER), ("kirti sheet", "normal", "In a sheet", SHEET[:1]),
            ("kirti typing", "insert", "While typing", SHEET[1:])]


def keys(_tab):
    return CURSOR + PAGE + LEADER
