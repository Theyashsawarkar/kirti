"""A story's bundle: every stage's output, with where it came from, so parallel stages can't trip over each other.

A story is made in stages, each by one skill (facts, then the blog post, then the titles and covers beside the
posts). Each stage's output is an artefact: files in the story's folder plus a manifest entry with

  - the files' SHA-256 (what exactly was made),
  - the skill and its version (what made it: a hash of the skill's SKILL.md and scripts),
  - the hashes of the artefacts it was made from (its inputs).

The rules:
  - Artefacts are never edited in place: a stage writes new files (a temporary name, then an atomic rename) and
    the manifest is switched to them in one write, under the story's lock. Only the orchestrator writes it.
  - Stages that run at the same time only read their inputs (frozen) and write their own files.
  - An artefact is stale when an input it was made from has changed since: `stale()` names it, and only it and
    what was made from it run again.
  - `verify()` re-hashes every file: anything changed behind the manifest's back is caught before it's used.
"""
import fcntl
import hashlib
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from . import paths

MANIFEST = "manifest.json"


class BundleError(RuntimeError):
    """A story's bundle is inconsistent: a file changed behind its manifest, or a stage's inputs are missing."""


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def file_sha(f):
    h = hashlib.sha256()
    with open(f, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def skill_version(folder):
    """A skill's version: the hash of its SKILL.md, references and scripts (what a stage was really made with)."""
    folder = Path(folder)
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                    and p.suffix in (".md", ".py", ".json", ".toml", ".txt")):
        h.update(str(f.relative_to(folder)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


class Bundle:
    def __init__(self, story, root=None):
        self.story = str(story)              # a story's id, or "idea-<id>" while it's being written
        self.dir = Path(root or paths.data_dir() / "stories") / str(self.story)
        self.dir.mkdir(parents=True, exist_ok=True)

    # ---- the manifest (read by anyone, written only under the lock)
    def manifest(self):
        f = self.dir / MANIFEST
        if not f.exists():
            return {"story": self.story, "artefacts": {}}
        return json.loads(f.read_text())

    def _write_manifest(self, m):
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".manifest.")
        with os.fdopen(fd, "w") as fh:
            json.dump(m, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.dir / MANIFEST)

    @contextmanager
    def lock(self):
        with open(self.dir / ".lock", "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)

    # ---- artefacts
    def write_file(self, name, data):
        """A new file for an artefact, written atomically under a fresh name; returns its name in the folder."""
        raw = data if isinstance(data, bytes) else data.encode()
        stem, dot, ext = name.rpartition(".")
        final = f"{stem or name}.{sha(raw)[:12]}{dot}{ext if dot else ''}"
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".tmp.")
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.dir / final)
        return final

    def add_file(self, src, name=None):
        """Copies a file made elsewhere (a rendered cover) into the bundle under its content name."""
        return self.write_file(name or Path(src).name, Path(src).read_bytes())

    def commit(self, stage, files, skill="", skill_ver="", inputs=(), meta=None):
        """Records a stage's artefact: its files (names in the folder), what made it and from what. Inputs are
        stage names; their current hashes are recorded, so a later change upstream makes this one stale."""
        with self.lock():
            m = self.manifest()
            arts = m["artefacts"]
            missing = [i for i in inputs if i not in arts]
            if missing:
                raise BundleError(f"story {self.story}: {stage} needs {', '.join(missing)} first")
            hashes = {}
            for name in files:
                f = self.dir / name
                if not f.is_file():
                    raise BundleError(f"story {self.story}: {stage}'s file {name} isn't in the bundle")
                hashes[name] = file_sha(f)
            arts[stage] = {"files": hashes, "skill": skill, "skill_version": skill_ver,
                           "inputs": {i: arts[i]["hash"] for i in inputs},
                           "hash": sha(json.dumps(sorted(hashes.items()))), "made": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "meta": meta or {}}
            self._write_manifest(m)
            return arts[stage]

    def get(self, stage):
        a = self.manifest()["artefacts"].get(stage)
        if not a:
            raise BundleError(f"story {self.story} has no {stage} yet")
        return a

    def read(self, stage, name=None):
        """An artefact's file (the only one, or the one whose name starts with `name`), checked against its hash."""
        a = self.get(stage)
        files = [f for f in a["files"] if name is None or f.startswith(name)]
        if len(files) != 1:
            raise BundleError(f"story {self.story}: {stage} has {len(files)} files matching {name!r}")
        f = self.dir / files[0]
        if file_sha(f) != a["files"][files[0]]:
            raise BundleError(f"story {self.story}: {f.name} changed behind the manifest's back")
        return f

    def stale(self):
        """Stages whose inputs changed since they were made (and so, in turn, what was made from them)."""
        arts = self.manifest()["artefacts"]
        out = set()
        changed = True
        while changed:
            changed = False
            for stage, a in arts.items():
                if stage in out:
                    continue
                for i, h in a["inputs"].items():
                    if i in out or i not in arts or arts[i]["hash"] != h:
                        out.add(stage)
                        changed = True
                        break
        return sorted(out)

    def verify(self):
        """Every file of every artefact, re-hashed: [] when the bundle is as its manifest says."""
        bad = []
        for stage, a in self.manifest()["artefacts"].items():
            for name, h in a["files"].items():
                f = self.dir / name
                if not f.is_file():
                    bad.append(f"{stage}: {name} is missing")
                elif file_sha(f) != h:
                    bad.append(f"{stage}: {name} changed")
        return bad
