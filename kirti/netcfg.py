"""The network skill's network.toml, read one way everywhere (the CLI, `kirti doctor`, the window).

A missing file means the skill's defaults. A file that exists but can't be read or parsed is
never guessed around: falling back to the default data folder would point outreach at a ledger
the user didn't choose, so `load()` raises NetConfigError and `problem()` says why.
"""
import os
import sys
import tomllib
from pathlib import Path

DEFAULT_DATA = "~/Documents/network"


class NetConfigError(Exception):
    """network.toml exists but can't be used (unreadable, not TOML, a bad data_dir)."""


def toml_path():
    return Path(os.environ.get("KIRTI_NETWORK_TOML") or Path.home() / ".config" / "vishvakarma" / "network.toml")


def load():
    """network.toml as a dict ({} when there's none). Raises NetConfigError when it can't be used."""
    f = toml_path()
    try:
        cfg = tomllib.loads(f.read_text())
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise NetConfigError(f"can't read {f} ({e.strerror or type(e).__name__})") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise NetConfigError(f"{f} isn't valid TOML ({e})") from None
    if not isinstance(cfg.get("data_dir", DEFAULT_DATA), str) or not str(cfg.get("data_dir", DEFAULT_DATA)).strip():
        raise NetConfigError(f"{f}: data_dir must be a folder path in quotes")
    return cfg


def data_dir(say=True):
    """The network data folder (the ledger, profile, reports): $KIRTI_NETWORK_DIR, else network.toml's
    data_dir, else the network skill's own default (~/Documents/network), said on stderr when `say`.
    With KIRTI_NO_REAL_LEDGER=1 (tests, the UI walk, demo worlds) that default is refused, so a
    throwaway world can never read or write the user's real ledger. Raises NetConfigError."""
    if os.environ.get("KIRTI_NETWORK_DIR"):
        return Path(os.environ["KIRTI_NETWORK_DIR"]).expanduser()
    cfg = load()
    if "data_dir" in cfg:
        return Path(str(cfg["data_dir"])).expanduser()
    why = f"{toml_path()} {'has no data_dir' if toml_path().exists() else 'is missing'}"
    if os.environ.get("KIRTI_NO_REAL_LEDGER") == "1":
        raise NetConfigError(f"{why}, and KIRTI_NO_REAL_LEDGER=1 refuses the network skill's default ledger "
                             f"({DEFAULT_DATA}): set KIRTI_NETWORK_DIR or data_dir")
    if say:
        print(f"kirti: using the network skill's default ledger at {DEFAULT_DATA} ({why})", file=sys.stderr)
    return Path(DEFAULT_DATA).expanduser()


def from_toml():
    """True when network.toml itself names the data folder net.py will use (no override, no default)."""
    return not os.environ.get("KIRTI_NETWORK_DIR") and "data_dir" in load()


def problem():
    """'' when network.toml is fine (or absent with the default allowed), else what's wrong, for
    doctor and the window."""
    try:
        data_dir(say=False)
    except NetConfigError as e:
        return str(e)
    return ""


# The network skill's limits that `kirti net-set` (and the window's Settings) may change.
NET_KEYS = {"linkedin_per_day", "linkedin_per_week", "linkedin_per_run", "x_per_day", "x_per_week", "x_per_run",
            "notes_per_month", "hellos_per_day",
            "min_score", "categories"}
# (lowest, highest, the network skill's default). The target: ~100 new people a week on each site, 15 a day
# (LinkedIn restricts accounts well past ~100 requests a week).
NET_RANGES = {"linkedin_per_run": (0, 50, 15), "linkedin_per_day": (0, 50, 15), "linkedin_per_week": (0, 150, 100),
              "notes_per_month": (0, 50, 5), "x_per_run": (0, 100, 15), "x_per_day": (0, 100, 15),
              "x_per_week": (0, 400, 100), "hellos_per_day": (0, 30, 10),
              "min_score": (0, 100, 55)}
NET_ORDER = (("linkedin_per_run", "linkedin_per_day"), ("linkedin_per_day", "linkedin_per_week"),
             ("x_per_run", "x_per_day"), ("x_per_day", "x_per_week"))   # (smaller, larger): a run can't send more than its day, nor a day its week
