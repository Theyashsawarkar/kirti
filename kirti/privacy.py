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
    # +country code, then 9 to 12 more digits (spaces, dots or dashes between): years and versions never start with +
    ("a phone number", r"(?<![\w+])\+\d{1,3}(?:[ .-]?\(?\d\)?){9,12}(?![\w.]?\d)"),
)]
# A group with a quantifier inside, quantified again ((a+)+, (a*)*, (a{2,})+): catastrophic backtracking.
NESTED = re.compile(r"[+*}]\)*\)[+*{?]")

_cache = {"key": None, "list": [], "problems": [], "unreadable": []}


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


def _tilde(f):
    home = str(Path.home())
    return "~" + str(f)[len(home):] if str(f).startswith(home + "/") else str(f)


def _load():
    """[(label, compiled)], the lines that couldn't be used as regexes (said by `kirti doctor`),
    and the lists that exist but can't be read (every text is held then: fail closed)."""
    out, problems, unreadable = [], [], []
    for f, name, regex in sources():
        try:
            lines = f.read_text(errors="replace").splitlines()
        except FileNotFoundError:
            continue
        except OSError as e:
            unreadable.append(f"can't read {_tilde(f)} ({e.strerror or type(e).__name__})")
            continue
        n = 0
        for line in lines:
            w = line.strip()
            if not w or w.startswith("#"):
                continue
            n += 1
            rx = None
            label = f"private {'pattern' if regex else 'word'} {n} ({name})"
            if regex and NESTED.search(w):
                problems.append(f"{label} nests quantifiers (like (a+)+), which can hang: matched as plain text")
            elif regex:
                try:
                    rx = re.compile(_ere(w), re.IGNORECASE)
                except (re.error, OverflowError, RecursionError, ValueError):
                    problems.append(f"{label} isn't a regex Python can use: matched as plain text")
                if rx is not None and rx.search(""):
                    problems.append(f"{label} matches any text: left out")
                    continue
            out.append((label, rx or literal(w)))
    return out, problems, unreadable


def _entries():
    key = []
    for f, _, _ in sources():
        try:
            st = f.stat()
            key.append((str(f), st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_mode))   # ctime/mode: a chmod
        except OSError:
            key.append((str(f), None, None, None, None))
    key = tuple(key)
    if _cache["key"] != key:
        _cache["key"] = key
        _cache["list"], _cache["problems"], _cache["unreadable"] = _load()
    return _cache["list"]


def unreadable():
    """'can't read …' for each private list that exists but can't be read (it holds every text)."""
    _entries()
    return list(_cache["unreadable"])


def problems():
    """Pattern lines that couldn't be used as regexes (labels only), for `kirti doctor`."""
    _entries()
    return list(_cache["problems"])


def patterns():
    """The compiled private patterns (cached; re-read when a file changes)."""
    return [rx for _, rx in _entries()]


def count():
    return len(_entries())


def matches(text, generic=False, secrets=True):
    """Labels of what `text` names that it shouldn't ([] = clean). Never the private text itself.
    `generic` adds "client"/"customer" (work posts); `secrets` the token, key, e-mail and path shapes."""
    text = text or ""
    hits = [label for label, rx in _entries() if rx.search(text)] + unreadable()   # unreadable: fail closed
    if generic:
        hits += [f"the word '{w}'" for w in GENERIC if literal(w).search(text)]
    if secrets:
        hits += [label for label, rx in SECRETS if rx.search(text)]
    return list(dict.fromkeys(hits))


HIDDEN = "Names something private: your private list can't be read"


def redact(text, generic=False):
    """`text` with every private match and secret shape replaced by •••, for showing a held item.
    While a private list can't be read, nothing of it can be shown safely: the whole text is HIDDEN."""
    text = text or ""
    if unreadable():
        return HIDDEN if text else ""
    rxs = [rx for _, rx in _entries()] + [rx for _, rx in SECRETS]
    if generic:
        rxs += [literal(w) for w in GENERIC]
    for rx in rxs:
        text = rx.sub("•••", text)
    return text


def redact_idea(idea):
    """An idea's (title, detail) with what's private or secret hidden; a work idea's generic
    words ("client", "customer") too. For showing a held idea, in the CLI and the window alike."""
    generic = idea["kind"] == "work"
    if unreadable():
        return HIDDEN, ""
    return redact(idea["title"], generic=generic), redact(idea["detail"] or "", generic=generic)
