"""The skills Kīrti uses, from vishvakarma: the one place every skill lives (the user's rule, 2026-12-15).

Kīrti never copies a skill. It finds the installed one and uses it as it is: its SKILL.md (what a model is told)
and its scripts (imported as modules). A skill that's missing, or older than Kīrti needs, is a clear error
(`kirti doctor` says which), never a silent fallback.

Where a skill is found, first match wins:
  $KIRTI_SKILL_<NAME>     one skill's folder (tests, or a skill being worked on)
  $KIRTI_SKILLS           a folder of skills (tests point it at a vishvakarma checkout)
  `vishvakarma path NAME` the installed store
  ~/.claude/skills/NAME   where vishvakarma syncs skills for Claude Code
"""
import importlib.util
import os
import re
import subprocess
import sys
from functools import cache
from pathlib import Path


class SkillError(RuntimeError):
    """A skill Kīrti needs isn't installed, or lacks what Kīrti calls."""


# What Kīrti calls in each skill's script: a skill without these is too old (update vishvakarma).
NEEDS = {
    "akarshan": ("hooks", ("check", "render", "derived", "page", "PLATFORMS", "_texts", "scale_numbers")),
    "tattvabodha": ("facts", ("check", "shares", "allowed_numbers", "measured")),
    "maryada": ("guard", ("check",)),
    "kathashilpa": ("blog", ("check",)),
    "sukti": ("posts", ("check",)),
    "anvikshiki": ("learn", ("eligible", "draw", "fit")),
    "sahaja": ("pace", ("post_time", "day_volume", "gaps")),
}
# Skills only told to the model (no script Kīrti calls).
TEXT_ONLY = ("vagmita",)


def _env_name(name):
    return "KIRTI_SKILL_" + re.sub(r"\W", "_", name).upper()


@cache
def path(name):
    """The skill's folder."""
    one = os.environ.get(_env_name(name))
    if one:
        p = Path(one).expanduser()
        if (p / "SKILL.md").is_file():
            return p.resolve()
        raise SkillError(f"{_env_name(name)}={one} has no SKILL.md")
    many = os.environ.get("KIRTI_SKILLS")
    if many and (Path(many).expanduser() / name / "SKILL.md").is_file():
        return (Path(many).expanduser() / name).resolve()
    try:
        r = subprocess.run(["vishvakarma", "path", name], capture_output=True, text=True, timeout=20, check=False)
        if r.returncode == 0 and r.stdout.strip() and (Path(r.stdout.strip()) / "SKILL.md").is_file():
            return Path(r.stdout.strip()).resolve()
    except (OSError, subprocess.TimeoutExpired):
        pass
    p = Path.home() / ".claude" / "skills" / name
    if (p / "SKILL.md").is_file():
        return p.resolve()
    raise SkillError(f"the {name} skill isn't installed (it comes with vishvakarma: `kosha install vishvakarma`)")


def text(name):
    """The skill's SKILL.md, without its front matter: what a model is told."""
    t = (path(name) / "SKILL.md").read_text()
    m = re.match(r"^---\n.*?\n---\n", t, re.DOTALL)
    return t[m.end():] if m else t


def reference(name, file):
    return (path(name) / "references" / file).read_text()


@cache
def module(name):
    """The skill's script as a module, checked to have what Kīrti calls."""
    script, attrs = NEEDS[name]
    f = path(name) / "scripts" / f"{script}.py"
    if not f.is_file():
        raise SkillError(f"the {name} skill has no scripts/{script}.py ({path(name)})")
    spec = importlib.util.spec_from_file_location(f"skill_{name}_{script}", f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    missing = [a for a in attrs if not hasattr(mod, a)]
    if missing:
        raise SkillError(f"the {name} skill is older than Kīrti needs (no {', '.join(missing)}): `kosha update vishvakarma`")
    return mod


def doctor():
    """(name, ok, what) for each skill Kīrti uses."""
    out = []
    for name in TEXT_ONLY:
        try:
            out.append((name, True, str(path(name))))
        except SkillError as e:
            out.append((name, False, str(e)))
    for name in NEEDS:
        try:
            module(name)
            out.append((name, True, str(path(name))))
        except SkillError as e:
            out.append((name, False, str(e)))
    return out
