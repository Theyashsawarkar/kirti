#!/usr/bin/env python3
"""Writes the `# keybind:` block in kirti/vim.py from its binds (Vayu's keybinding search reads it).
--check exits 1 when the block is stale."""
import importlib.util
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VIM = ROOT / "kirti" / "vim.py"
NAMES = {"<CR>": "Enter", "<C-d>": "Ctrl+d", "<C-u>": "Ctrl+u", "<C-s>": "Ctrl+s", "<Down>": "Down", "<Up>": "Up",
         "<Tab>": "Tab", "<S-Tab>": "Shift+Tab", "<Esc>": "Esc", "<S-CR>": "Shift+Enter"}


def spell(seq):
    if seq in NAMES:
        return NAMES[seq]
    if seq.startswith(" "):
        return "Space " + " ".join(seq[1:])
    return " ".join(seq) if seq.islower() and len(seq) > 1 else seq


def block():
    # vim.py imports vyom.keys.Bind: give it a stand-in, so this runs without Vyom installed.
    vyom = types.ModuleType("vyom")
    keys = types.ModuleType("vyom.keys")

    class Bind:
        def __init__(self, seq, action, desc="", group=None, mode="normal", when=None, hidden=False):
            self.seq, self.desc, self.hidden = seq, desc, hidden
    keys.Bind = Bind
    sys.modules.setdefault("vyom", vyom)
    sys.modules.setdefault("vyom.keys", keys)
    spec = importlib.util.spec_from_file_location("kirti_vim", VIM)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ns = vars(mod)
    out = ["# KEYBINDS (generated from kirti/vim.py by scripts/keybinds.py; don't edit by hand)"]
    out += [f"# keybind-group: Vyom/kirti | {spell(k)} | {v[0].upper()}{v[1:]}" for k, v in ns["GROUPS"].items()]
    for scope, mode, _title, binds in ns["SECTIONS"]:
        out += [f"# keybind: Vyom/{scope}:{mode} | {spell(b.seq)} | {b.desc}"
                for b in binds if not b.hidden]
    out.append("# END KEYBINDS")
    return "\n".join(out)


def main():
    text = VIM.read_text()
    new = re.sub(r"# KEYBINDS.*?# END KEYBINDS", lambda _m: block(), text, flags=re.DOTALL)
    if "--check" in sys.argv:
        sys.exit(0 if new == text else "kirti/vim.py: the # keybind: block is stale; run scripts/keybinds.py")
    VIM.write_text(new)


if __name__ == "__main__":
    main()
