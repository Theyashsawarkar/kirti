"""Where Kīrti keeps things (XDG, overridable for tests)."""
import os
from pathlib import Path


def _xdg(var, default):
    v = os.environ.get(var)
    return Path(v) if v else Path.home() / default


def data_dir():
    return Path(os.environ.get("KIRTI_DATA") or _xdg("XDG_DATA_HOME", ".local/share") / "kirti")


def config_dir():
    return Path(os.environ.get("KIRTI_CONFIG") or _xdg("XDG_CONFIG_HOME", ".config") / "kirti")


def db_path():
    return data_dir() / "kirti.db"


def images_dir():
    """Post images live outside any repo, where they outlast the post."""
    return Path(os.environ.get("KIRTI_IMAGES") or Path.home() / "Pictures" / "posts")


def units_dir():
    return Path(os.environ.get("KIRTI_UNITS") or _xdg("XDG_CONFIG_HOME", ".config") / "systemd" / "user")


def cache_dir():
    return Path(os.environ.get("KIRTI_CACHE") or _xdg("XDG_CACHE_HOME", ".cache") / "kirti")
