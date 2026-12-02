#!/usr/bin/env python3
"""A stand-in for headless Chromium: writes a tiny file where --screenshot says."""
import sys

for a in sys.argv[1:]:
    if a.startswith("--screenshot="):
        with open(a.split("=", 1)[1], "wb") as f:
            f.write(b"\x89PNG fake")
