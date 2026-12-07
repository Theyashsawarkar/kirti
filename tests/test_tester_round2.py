"""The tester's round-2 findings (agni-pariksha): each test fails now, for the reason named.
Made-up data only; the same stand-ins as test_kirti.py (no browser, timers or screen)."""
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_kirti import Env

from kirti import db, model

KIRTI = HERE.parent / "bin" / "kirti"


def _mine(marker):
    """pids of fake claudes whose environment carries `marker`."""
    out = []
    for pid in subprocess.run(["pgrep", "-f", "fake_claude.py"], capture_output=True, text=True,
                              check=False).stdout.split():
        try:
            if marker in Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace"):
                out.append(int(pid))
        except OSError:
            pass
    return out


class TesterRound2(Env):
    def test_outreach_killed_hard_doesnt_let_a_second_run_start_beside_its_claude(self):
        # SIGKILL (kill -9, the OOM killer) can't be caught: the flock dies with kirti, claude -p keeps
        # driving the browser, and a second `kirti outreach` starts beside it. Passing the lock fd to
        # claude (pass_fds) would keep the run locked while its claude lives.
        t = self.t
        toml = t / "network.toml"
        toml.write_text(f'data_dir = "{t}/network"\n')
        log = t / "claude.log"
        (t / "drafts.json").write_text('["Made-up answer."]')
        env = {**os.environ, "PYTHONPATH": str(HERE.parent), "KIRTI_NETWORK_TOML": str(toml),
               "FAKE_CLAUDE_LOG": str(log), "FAKE_DRAFT": str(t / "drafts.json"),
               "KIRTI_CLAUDE": f"{sys.executable} {HERE / 'fake_claude.py'}", "FAKE_CLAUDE_SLEEP": "30",
               "KIRTI_NETWORK_SKILL": str(t / "skill"), "KIRTI_NO_REAL_LEDGER": "1"}
        p = subprocess.Popen([sys.executable, str(KIRTI), "outreach"], env=env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if log.exists():
                    break
                time.sleep(0.1)
            self.assertTrue(log.exists(), "the fake claude started")
            p.kill()
            p.wait(timeout=10)
            time.sleep(0.3)
            if not _mine(str(log)):
                return   # claude went with it: nothing runs beside a new run
            second = subprocess.run([sys.executable, str(KIRTI), "outreach"], env={**env, "FAKE_CLAUDE_SLEEP": "0"},
                                    capture_output=True, text=True, timeout=60, check=False)
        finally:
            for pid in _mine(str(log)):
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        self.assertNotEqual(second.returncode, 0, "a second outreach ran while the first one's claude still ran")
        self.assertIn("already going", second.stderr)

    def test_a_timer_that_cant_open_the_store_tells_the_user(self):
        # A post's timer fires while the store is busy (or damaged): `kirti publish --timer` says
        # "store is busy" on stderr, which nobody reads under systemd. The post stays 'scheduled' with
        # its slot passed and its timer spent: it silently never goes out.
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "A made-up post.", "--at", "next")
        slot = db.post(db.connect(), 1)["slot"]
        hold = sqlite3.connect(Path(self.env["XDG_DATA_HOME"]) / "kirti" / "kirti.db")
        hold.execute("BEGIN EXCLUSIVE")
        try:
            r = subprocess.run([sys.executable, str(KIRTI), "publish", "--timer", "1-" + re.sub(r"\D", "", slot)],
                               env={**os.environ, "PYTHONPATH": str(HERE.parent), "KIRTI_BUSY_SECONDS": "1"},
                               capture_output=True, text=True, timeout=60, check=False)
        finally:
            hold.rollback()
            hold.close()
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue(self.notes.exists() and "critical" in self.notes.read_text(),
                        f"no urgent notice for a post whose timer couldn't run: {r.stderr.strip()}")


class TesterRound2Model(unittest.TestCase):
    def test_ideas_are_found_by_the_words_their_cards_show(self):
        # Ideas show a release as "Release: narada v0.15.0"; searching "release narada" finds nothing.
        idea = {"id": 1, "title": "narada v0.15.0", "detail": "", "tool": "narada", "kind": "release",
                "state": "waiting", "score": 86, "created": "2026-12-01T10:00:00", "source": "{}", "not_before": ""}
        self.assertEqual(model.short(idea["title"]), "Release: narada v0.15.0")
        self.assertEqual([i["id"] for i in model.idea_list([idea], query="release narada")], [1])


if __name__ == "__main__":
    unittest.main()
