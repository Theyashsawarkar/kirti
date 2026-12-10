"""Line icons (24-grid, 2px strokes), drawn as vectors at their size in any
colour. Each icon+colour is written once to ~/.cache/kirti/icons as an SVG
and shown with Gtk.Image, so it stays sharp at any scale (never a bitmap)."""
import hashlib
from pathlib import Path

from gi.repository import Gio, Gtk

from . import paths

# Colours by meaning (Spatial: colour only where it means something).
C = {"green": "#a6e3a1", "red": "#f38ba8", "yellow": "#f9e2af", "peach": "#fab387", "blue": "#89b4fa",
     "mauve": "#cba6f7", "text": "#eeeae4", "sub": "#a9a39b", "mute": "#77726b", "ink": "#1b1c1f",
     "set": "#cfcac3", "li": "#4f93f2", "x": "#d9804a"}

P = {
    # post states
    "posted": '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.6 2.6L16 9.6"/>',
    "scheduled": '<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M8 3v4M16 3v4M4 10h16"/>',
    "soon": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5V12l3 2"/>',
    "draft": '<path d="M14.5 5.5 18.5 9.5"/><path d="M5 19l1-4.2L15.8 5a1.8 1.8 0 0 1 2.6 0l.6.6a1.8 1.8 0 0 1 0 2.6L9.2 18 5 19z"/>',
    "held": '<circle cx="12" cy="12" r="9"/><path d="M10 9v6M14 9v6"/>',
    "skipped": '<circle cx="12" cy="12" r="9"/><path d="M6 6l12 12"/>',
    "failed": '<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5v.5"/>',
    "unsure": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17v.5"/>',
    # actions
    "approve": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "now": '<path d="M7 17 17 7M9 7h8v8"/>',
    "move": '<path d="M5 12h13M13 6l6 6-6 6"/>',
    "edit": '<path d="M5 19l1-4.2L15.8 5a1.8 1.8 0 0 1 2.6 0l.6.6a1.8 1.8 0 0 1 0 2.6L9.2 18 5 19z"/>',
    "open": '<path d="M14 5h5v5M19 5l-8 8M18 14v4a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h4"/>',
    "copy": '<rect x="8" y="8" width="11" height="11" rx="2"/><path d="M5 15V6a1 1 0 0 1 1-1h9"/>',
    "restore": '<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5M4 4v4.5h4.5"/>',
    "drop": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3"/>',
    "later": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 1.5M5 3 2 6M19 3l3 3"/>',
    "write": '<path d="M5 19l1-4.2L15.8 5a1.8 1.8 0 0 1 2.6 0l.6.6a1.8 1.8 0 0 1 0 2.6L9.2 18 5 19z"/><path d="M14.5 5.5l4 4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',
    "source": '<path d="M6 3v12M18 9v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM6 15c0-6 12-3 12-6"/>',
    "eye": '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "star": '<path d="m12 3 2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
    "bell": '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.6 2.6L16 9.6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
    "play": '<path d="M7 5v14l11-7z"/>',
    "reply": '<path d="M10 8 4 13l6 5"/><path d="M4 13h10a6 6 0 0 1 6 6"/>',
    # idea kinds
    "release": '<path d="M3 12V5a2 2 0 0 1 2-2h7l9 9-9 9-9-9z"/><circle cx="8" cy="8" r="1.6"/>',
    "feature": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/>',
    "lesson": '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2V16h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z"/>',
    "work": '<rect x="3" y="7" width="18" height="13" rx="2.5"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>',
    # people
    "sent": '<path d="M21 3 10 14"/><path d="M21 3l-7 18-4-7-7-4 18-7z"/>',
    "accepted": '<circle cx="9" cy="8" r="4"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="m16 11 2 2 4-4"/>',
    "followed": '<circle cx="9" cy="8" r="4"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="M19 8v6M16 11h6"/>',
    "hello": '<path d="M5 18l-1 3 4-2h9a3 3 0 0 0 3-3V8a3 3 0 0 0-3-3H7a3 3 0 0 0-3 3v7a3 3 0 0 0 1 3z"/><path d="M9 11h6"/>',
    "withdrawn": '<path d="M4 12a8 8 0 1 0 2.4-5.7L4 8.5M4 4v4.5h4.5"/>',
    "posting": '<path d="M21 12a9 9 0 1 1-3-6.7"/><path d="M21 4v5h-5"/>',
    "dot": '<circle cx="12" cy="12" r="3"/>',
    "founder": '<path d="M12 3c3 2 5 6 5 10l-2 3H9l-2-3c0-4 2-8 5-10z"/><circle cx="12" cy="10" r="1.6"/>',
    "recruiter": '<rect x="3" y="7" width="18" height="13" rx="2.5"/><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18"/>',
    "engineer": '<path d="m8 8-5 4 5 4M16 8l5 4-5 4M14 5l-4 14"/>',
    "community": '<circle cx="8" cy="9" r="3"/><circle cx="17" cy="10" r="2.5"/><path d="M3 19c0-2.8 2.2-5 5-5s5 2.2 5 5M14 19c0-2 1.3-3.5 3-3.5s3 1.5 3 3.5"/>',
    # settings sections
    "auto": '<circle cx="12" cy="12" r="3.5"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
    "calendar": '<rect x="4" y="5" width="16" height="15" rx="3"/><path d="M8 3v4M16 3v4M4 10h16"/>',
    "network": '<circle cx="9" cy="8" r="4"/><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6"/><path d="M19 8v6M16 11h6"/>',
    "key": '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M16 7l3 3M14 9l2 2"/>',
    "off": '<circle cx="12" cy="12" r="9"/><path d="M8 12h8"/>',
    "ask": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17v.5"/>',
    "veto": '<path d="M12 3l7 3v6c0 4-3 7.5-7 9-4-1.5-7-5-7-9V6z"/><path d="m9 12 2 2 4-4"/>',
    "full": '<path d="M13 3 5 14h6l-1 7 8-11h-6z"/>',
}

# What each state means, in words: the icon's tooltip and the sheet's text.
WORD = {"posted": "Posted", "scheduled": "Scheduled", "soon": "Goes out within a day", "draft": "Draft: waits for your OK",
        "held": "Held: look at it first", "skipped": "Skipped", "failed": "Failed", "posting": "Posting now",
        "unsure": "May have gone out: check",
        "sent": "Request sent", "accepted": "Accepted", "followed": "Following", "hello": "You said hello",
        "withdrawn": "Withdrawn", "release": "Release", "feature": "New features", "lesson": "Lesson", "work": "Work lesson",
        "founder": "Founder", "recruiter": "Recruiter", "engineer": "Engineer", "community": "Builder"}
STATE_COLOR = {"posted": "green", "scheduled": "set", "soon": "yellow", "draft": "blue", "held": "yellow", "skipped": "mute",
               "failed": "red", "unsure": "yellow", "posting": "yellow", "sent": "set", "accepted": "green", "followed": "li", "hello": "peach",
               "withdrawn": "mute", "release": "peach", "feature": "mauve", "lesson": "yellow", "work": "blue",
               "founder": "peach", "recruiter": "blue", "engineer": "mauve", "community": "yellow"}


def _file(name, color):
    if name not in P:   # a state with no icon of its own (a new one) never blanks the page: a plain dot
        name = "dot"
    hexc = C.get(color, color)
    d = paths.cache_dir() / "icons"
    f = d / f"{name}-{hashlib.md5(hexc.encode()).hexdigest()[:6]}.svg"
    if not f.exists():
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" '
                     f'stroke="{hexc}" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">{P[name]}</svg>')
    return f


def icon(name, size=16, color=None, tip=True):
    """A Gtk.Image of the icon, in its meaning colour unless one is given."""
    img = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(_file(name, color or STATE_COLOR.get(name, "text"))))))
    img.set_pixel_size(size)
    img.add_css_class("k-ic")
    if tip and name in WORD:
        img.set_tooltip_text(WORD[name])
    return img


def logo(path: Path, size):
    img = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(str(path))))
    img.set_pixel_size(size)
    return img
