"""What a public post must never carry: the user's private words and secrets.

Two lists, read at run time so none of them is ever in this repo:
- ~/.config/kirti/private.txt: one word or phrase per line, matched literally;
- ~/.config/git/private-patterns: one extended regex per line (the same file
  `secret-scan` uses), matched as a regex, or literally when it doesn't compile.
Both ignore case, blank lines and `#` comments. Literal entries match as whole
words, even when they start or end with a non-word character (`@handle`).

On top of them, a fixed set of secret shapes (tokens, keys, e-mail addresses,
home-folder paths) is checked in every public text.

`matches()` returns labels ("private word 2 (private.txt)", "an e-mail
address"), never the private text itself: callers show labels and counts only.
"""
import re
from pathlib import Path

from . import paths

NO_PATTERNS = "no private patterns found: add some to ~/.config/kirti/private.txt"
GENERIC = ("client", "customer")   # only trouble in a work post ("MCP client" is fine in a tool's)

# ERE bracket classes grep -E knows and Python's re doesn't.
_POSIX = {"[:alpha:]": "a-zA-Z", "[:digit:]": "0-9", "[:alnum:]": "a-zA-Z0-9", "[:upper:]": "A-Z",
          "[:lower:]": "a-z", "[:space:]": r"\s", "[:blank:]": r" \t", "[:punct:]": r"!-/:-@\[-`{-~",
          "[:xdigit:]": "0-9A-Fa-f", "[:word:]": r"\w"}

SECRETS = [(label, re.compile(rx)) for label, rx in (
    ("a private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("a GitHub token", r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ("an AWS key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("a Slack token", r"\bxox[abposr]-[A-Za-z0-9-]{10,}"),
    ("an API key", r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    ("a Google API key", r"\bAIza[0-9A-Za-z_-]{35}"),
    ("a JSON web token", r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+"),
    ("a password or token", r"(?i)\b(?:api[_-]?key|secret|token|passw(?:or)?d)\s*[:=]\s*['\"]?[^\s'\"]{8,}"),
    ("an e-mail address", r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    ("a home-folder path", r"(?:/home/|/Users/)[A-Za-z0-9_][A-Za-z0-9_.-]*|\b[A-Z]:\\Users\\"),
)]

_cache = {"key": None, "list": []}


def sources():
    return [(paths.config_dir() / "private.txt", "private.txt", False),
            (Path.home() / ".config" / "git" / "private-patterns", "git private-patterns", True)]


def literal(word):
    """A whole-word match for a literal entry, also when it starts or ends with a symbol."""
    return re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.IGNORECASE)


def _ere(line):
    for k, v in _POSIX.items():
        line = line.replace(k, v)
    return line


def _load():
    out = []
    for f, name, regex in sources():
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        n = 0
        for line in lines:
            w = line.strip()
            if not w or w.startswith("#"):
                continue
            n += 1
            rx = None
            if regex:
                try:
                    rx = re.compile(_ere(w), re.IGNORECASE)
                except re.error:
                    rx = None
                if rx is not None and rx.search(""):
                    continue   # matches everything: a broken line, not a word
            out.append((f"private {'pattern' if regex else 'word'} {n} ({name})", rx or literal(w)))
    return out


def _entries():
    key = []
    for f, _, _ in sources():
        try:
            st = f.stat()
            key.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            key.append((str(f), None, None))
    key = tuple(key)
    if _cache["key"] != key:
        _cache["key"], _cache["list"] = key, _load()
    return _cache["list"]


def patterns():
    """The compiled private patterns (cached; re-read when a file changes)."""
    return [rx for _, rx in _entries()]


def count():
    return len(_entries())


def matches(text, generic=False, secrets=True):
    """Labels of what `text` names that it shouldn't ([] = clean). Never the private text itself.
    `generic` adds "client"/"customer" (work posts); `secrets` the token, key, e-mail and path shapes."""
    text = text or ""
    hits = [label for label, rx in _entries() if rx.search(text)]
    if generic:
        hits += [f"the word '{w}'" for w in GENERIC if literal(w).search(text)]
    if secrets:
        hits += [label for label, rx in SECRETS if rx.search(text)]
    return list(dict.fromkeys(hits))
