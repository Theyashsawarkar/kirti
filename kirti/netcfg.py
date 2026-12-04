"""The network skill's network.toml, read one way everywhere (the CLI, `kirti doctor`, the window).

A missing file means the skill's defaults. A file that exists but can't be read or parsed is
never guessed around: falling back to the default data folder would point outreach at a ledger
the user didn't choose, so `load()` raises NetConfigError and `problem()` says why.
"""
import os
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


def data_dir():
    """The network data folder (the ledger, profile, reports). Raises NetConfigError."""
    return Path(str(load().get("data_dir", DEFAULT_DATA))).expanduser()


def problem():
    """'' when network.toml is fine (or absent), else what's wrong with it, for doctor and the window."""
    try:
        load()
    except NetConfigError as e:
        return str(e)
    return ""
