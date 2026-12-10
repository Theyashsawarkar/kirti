"""Each tool's look on a cover: its colour (site.toml `color`, a theme name)
and its logo (assets/logo.svg), read from its repo. Work and unknown tools get
a neutral graphite cover."""
import tomllib
from functools import lru_cache
from pathlib import Path

# The theme's colour names (Catppuccin Mocha, what varna's default uses).
HEX = {"rosewater": "#f5e0dc", "flamingo": "#f2cdcd", "pink": "#f5c2e7", "mauve": "#cba6f7", "red": "#f38ba8",
       "maroon": "#eba0ac", "peach": "#fab387", "yellow": "#f9e2af", "green": "#a6e3a1", "teal": "#94e2d5",
       "sky": "#89dceb", "sapphire": "#74c7ec", "blue": "#89b4fa", "lavender": "#b4befe"}
NEUTRAL = "#8a8790"


def repo_for(tool, hint=""):
    for p in (Path(hint) if hint else None, Path.home() / "personal" / tool, Path.home() / "dotfiles" if tool == "vayu" else None):
        if p and ((p / "site.toml").exists() or (p / "assets" / "logo.svg").exists()):
            return p
    return None


@lru_cache(maxsize=128)
def look(tool, hint=""):
    """(colour hex, logo path or None)."""
    repo = repo_for(tool, hint)
    if not repo:
        return NEUTRAL, None
    try:
        info = tomllib.loads((repo / "site.toml").read_text()) if (repo / "site.toml").exists() else {}
    except (OSError, tomllib.TOMLDecodeError):
        info = {}
    logo = repo / info.get("logo", "assets/logo.svg")
    return HEX.get(info.get("color", ""), NEUTRAL), (logo if logo.exists() else None)


def css_for(tools):
    """One stylesheet with a cover class per tool: its colour glowing from the corner over graphite."""
    out = []
    for t in sorted(set(tools)):
        c, _ = look(t)
        out.append(f".tc-{cls(t)} {{ background-image: radial-gradient(circle at 0% 0%, alpha({c}, 0.55), transparent 70%),"
                   f" linear-gradient(160deg, alpha({c}, 0.16), #0c0c10); }}")
    out.append(".k-cover.pic { background-image: none; background-color: #0c0c10; }")   # a whole picture sits on graphite
    return "\n".join(out)


def cls(tool):
    return "".join(ch if ch.isalnum() else "-" for ch in (tool or "work").lower())
