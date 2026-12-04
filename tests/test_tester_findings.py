"""The tester's findings (agni-pariksha): each test fails now, for the reason named.
Made-up data only; the same stand-ins as test_kirti.py (no browser, timers or screen)."""
import os
import re
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_kirti import Env, WriterEnv

from kirti import db

KIRTI = HERE.parent / "bin" / "kirti"


class TesterCli(Env):
    def _crash(self, *argv):
        """Runs `kirti ARGV`; a Python exception (not a 'kirti: …' exit) fails the test."""
        try:
            return self.run_cli(*argv)
        except SystemExit:
            raise
        except Exception as e:  # noqa: BLE001
            self.fail(f"kirti {' '.join(argv)} crashed with {type(e).__name__}: {e}")

    def test_empty_text_is_refused_not_a_traceback(self):
        # `--text ""` is Path("") == "." (the cwd, a folder): read_text raises IsADirectoryError.
        out = self._crash("add", "--topic", "made-up", "--text", "", "--at", "draft")
        self.assertIn("kirti:", out)
        self.assertIn("EXIT 1", out)

    def test_text_naming_a_folder_is_refused_not_a_traceback(self):
        out = self._crash("add", "--topic", "made-up", "--text", str(self.t), "--at", "draft")
        self.assertIn("kirti:", out)
        self.assertIn("EXIT 1", out)

    def test_list_takes_several_words_without_quotes(self):
        # README: `kirti list [words]`, help: "words in any order"; argparse takes one (nargs='?').
        self.run_cli("add", "--topic", "Root and secrets from the phone", "--text", "A made-up post.", "--at", "draft")
        out = self.run_cli("list", "phone", "root")
        self.assertNotIn("EXIT", out)
        self.assertIn("Root and secrets", out)

    def test_ideas_take_several_words_without_quotes(self):
        self.run_cli("idea", "Lesson: a made-up socket story", "--kind", "lesson", "--tool", "demo")
        out = self.run_cli("ideas", "socket", "lesson")
        self.assertNotIn("EXIT", out)
        self.assertIn("made-up socket", out)

    def test_track_that_finds_nothing_doesnt_say_nothing_was_posted(self):
        # A version posted today whose page post isn't found: "Nothing posted lately" is untrue.
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text",
                     "Words the fake page never shows, made up for this test.", "--at", "draft")
        self.run_cli("mark-posted", "1")
        out = self.run_cli("track")
        self.assertTrue(self.calls(), "the pages were read")
        self.assertNotIn("Nothing posted lately", out)

    def test_a_posts_text_can_be_changed(self):
        # README: Space p e "edit (this version or both)"; the window says "Edit it in a terminal:
        # kirti show ID", but no command changes a post's text (show only prints it).
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "Old made-up text.", "--at", "draft")
        out = self.run_cli("edit", "1", "--text", "New made-up text.")
        self.assertNotIn("invalid choice", out)
        self.assertEqual(db.post(db.connect(), 1)["text"], "New made-up text.")

    def test_net_set_keeps_scores_in_range(self):
        # min_score is a 0-100 fit score; 500 means outreach never finds anyone, silently.
        self.env["KIRTI_NETWORK_TOML"] = str(self.t / "network.toml")
        os.environ["KIRTI_NETWORK_TOML"] = self.env["KIRTI_NETWORK_TOML"]
        try:
            out = self.run_cli("net-set", "min_score", "500")
        finally:
            os.environ.pop("KIRTI_NETWORK_TOML", None)
        self.assertIn("EXIT 1", out)


    def test_off_means_nothing_is_posted(self):
        # README and Settings: "off: Nothing is posted" / "Nothing is written or posted". A post
        # scheduled before the switch still goes out when its timer fires.
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "A made-up post.", "--at", "next")
        slot = db.post(db.connect(), 1)["slot"]
        self.run_cli("set", "auto_level", "off")
        self.run_cli("publish", "--timer", "1-" + re.sub(r"\D", "", slot))
        self.assertEqual(self.calls(), [], "the browser was driven while Kīrti was off")
        self.assertNotEqual(db.post(db.connect(), 1)["state"], "posted")

    def test_notice_names_the_versions_in_time_order(self):
        # The LinkedIn version's notice says "then X today 20:00" for an X version that goes days earlier.
        os.environ["FAKE_CHOICE"] = ""
        con = db.connect()
        a = db.add_post(con, topic="made-up", site="linkedin", text="t", state="scheduled", slot="2026-12-15T09:00",
                        scheduler="kirti")
        db.add_post(con, topic="made-up", site="x", text="t", state="scheduled", slot="2026-12-10T20:00",
                    scheduler="kirti", story=a)
        self.run_cli("notice", str(a))
        self.assertNotIn("then X", self.notes.read_text())


    def test_auto_install_with_an_unwritable_units_folder_is_said(self):
        units = self.t / "units"
        units.mkdir()
        units.chmod(0o500)
        os.environ["KIRTI_UNITS"] = str(units)
        try:
            out = self._crash("auto", "--install")
        finally:
            os.environ.pop("KIRTI_UNITS", None)
            units.chmod(0o700)
        self.assertIn("kirti:", out)

    def test_a_failed_move_says_the_post_is_now_held(self):
        # "#N wasn't moved" reads as "still at its old slot", but the post is now held (no timer).
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "A made-up post.", "--at", "next")
        units = self.t / "units"
        units.mkdir()
        units.chmod(0o500)
        os.environ["KIRTI_UNITS"] = str(units)
        try:
            out = self.run_cli("move", "1")
        finally:
            os.environ.pop("KIRTI_UNITS", None)
            units.chmod(0o700)
        self.assertEqual(db.post(db.connect(), 1)["state"], "held")
        self.assertIn("held", out)


class TesterProcesses(Env):
    def _env(self):
        return {**os.environ, "PYTHONPATH": str(HERE.parent)}

    def test_list_into_head_has_no_traceback(self):
        con = db.connect()
        for n in range(4000):   # more than a pipe holds, so `head` closes it while kirti still writes
            db.add_post(con, topic=f"made-up {n}", site="linkedin", text=f"Made-up text {n}.", state="draft",
                        commit=False)
        con.commit()
        con.close()
        p = subprocess.Popen([sys.executable, str(KIRTI), "list"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=self._env(), bufsize=0)
        p.stdout.read(10)
        p.stdout.close()
        err = p.stderr.read().decode()
        p.wait(timeout=20)
        self.assertNotIn("Traceback", err)

    def test_outreach_stopped_takes_its_claude_with_it(self):
        # SIGTERM to `kirti outreach` frees the lock but leaves `claude -p` driving the browser,
        # so a second outreach can run beside it.
        t = self.t
        toml = t / "network.toml"
        toml.write_text(f'data_dir = "{t}/network"\n')
        log = t / "claude.log"
        drafts = t / "drafts.json"
        drafts.write_text('["Made-up answer."]')
        env = {**self._env(), "KIRTI_NETWORK_TOML": str(toml), "FAKE_CLAUDE_LOG": str(log), "FAKE_DRAFT": str(drafts),
               "KIRTI_CLAUDE": f"{sys.executable} {HERE / 'fake_claude.py'}", "FAKE_CLAUDE_SLEEP": "30",
               "KIRTI_NETWORK_SKILL": str(t / "skill")}
        p = subprocess.Popen([sys.executable, str(KIRTI), "outreach"], env=env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if log.exists():
                    break
                time.sleep(0.1)
            self.assertTrue(log.exists(), "the fake claude started")
            p.send_signal(signal.SIGTERM)
            p.wait(timeout=10)
            time.sleep(0.5)
            left = subprocess.run(["pgrep", "-f", "fake_claude.py"], capture_output=True, text=True,
                                  check=False).stdout.split()
            mine = [pid for pid in left if str(log) in Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace")]
        finally:
            for pid in subprocess.run(["pgrep", "-f", "fake_claude.py"], capture_output=True, text=True,
                                      check=False).stdout.split():
                try:
                    if str(log) in Path(f"/proc/{pid}/environ").read_bytes().decode(errors="replace"):
                        os.kill(int(pid), signal.SIGKILL)
                except OSError:
                    pass
        self.assertEqual(mine, [], "claude kept running after its outreach run was stopped")


class TesterWriter(WriterEnv):
    def test_a_bad_at_is_refused_before_claude_runs(self):
        # `kirti write ID --at garbage` (or a past time) runs claude for minutes, then holds both
        # versions with "can't read" / "has already passed".
        self.run_cli("harvest")
        out = self.run_cli("write", "1", "--at", "garbage")
        self.assertIn("EXIT 1", out)
        self.assertFalse(self.clog.exists() and self.clog.read_text().strip(), "claude ran for a write that can't be scheduled")


class TesterWindow(unittest.TestCase):
    def test_home_row_two_is_walked_in_screen_order(self):
        # _door() numbers a row's doors in the order they're made; _home() makes the calendar
        # (on the right) before the reach chart (on the left), so `j` from the first tile lands on
        # the calendar and `l` then moves left to the chart.
        src = (HERE.parent / "kirti" / "panel.py").read_text()
        home = src[src.index("    def _home(self):"):src.index("    def _calendar(self):")]
        cal = home.index("self._calendar()")
        reach = re.search(r"self\._reach_card\(", home).start()
        self.assertLess(reach, cal, "the reach chart (left) must be registered before the calendar (right)")


if __name__ == "__main__":
    unittest.main()
