"""Kīrti (कीर्ति): your posts and network, on time, on their own.

The package is both the `kirti` command (kirti.cli) and a Vyom tool: Vyom
imports this package and takes `Plugin`, which needs Vyom and GTK, so it is
only defined when Vyom is the one loading it.
"""
__version__ = "0.10.4"

try:  # Vyom is loading us
    import vyom as _vyom
except ImportError:  # the command line: no GTK needed
    _vyom = None

if _vyom is not None:
    from .panel import Plugin  # noqa: F401
