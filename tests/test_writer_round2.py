"""A written story goes in whole or held, killed writers' claims come back, net-run's
fence, privacy at add and publish time, redaction, pattern guards, harvest's short
transactions. Fakes only, made-up words, a throwaway HOME."""
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_kirti import Env, WriterEnv

from kirti import cli, db, harvest, netcfg, privacy, slots, writer

KIRTI = [sys.executable, str(HERE.parent / "bin" / "kirti")]


def units():
    return sorted(p.name for p in Path(os.environ["XDG_CONFIG_HOME"], "systemd", "user").glob("kirti-*-*.timer"))


class Story(WriterEnv):
    def harvested(self):
        self.run_cli("harvest")
        return db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]

    def fail_second_timer(self):
        (self.t / "systemctl").write_text(
            f"#!/bin/sh\necho \"$@\" >> {self.sysd}\n"
            "case \"$*\" in *enable*kirti-publish-2.timer*) echo 'made-up failure' >&2; exit 1;; esac\n")

    def assert_held_pair(self, iid):
        con = db.connect()
        posts = con.execute("SELECT * FROM posts ORDER BY id").fetchall()
        self.assertEqual([p["state"] for p in posts], ["held", "held"])
        self.assertTrue(all(p["text"] and "not scheduled" in p["held_reason"] for p in posts))   # text kept
        self.assertEqual(con.execute("SELECT state FROM ideas WHERE id=?", (iid,)).fetchone()[0], "written")
        self.assertEqual(units(), [])                       # the first version's timer was taken down
        self.assertIn("EXIT", self.run_cli("write", str(iid)))   # never a second copy
        self.assertEqual(con.execute("SELECT COUNT(*) FROM posts").fetchone()[0], 2)

    def test_a_timer_failing_for_the_second_version_holds_both(self):
        iid = self.harvested()
        self.fail_second_timer()
        out = self.run_cli("write", str(iid))
        self.assertNotIn("Traceback", out)
        self.assert_held_pair(iid)

    def test_auto_too(self):
        self.fail_second_timer()
        self.run_cli("auto", "--no-track")
        iid = db.connect().execute("SELECT id FROM ideas WHERE state='written'").fetchone()[0]
        self.assert_held_pair(iid)

    def no_x_slot(self):
        real = slots.next_slot

        def fake(con, site, **kw):
            if site == "x":
                raise slots.NoSlot("no free X slot (made up)")
            return real(con, site, **kw)
        return mock.patch.object(slots, "next_slot", side_effect=fake)

    def test_no_slot_for_the_second_version_holds_both_before_any_timer(self):
        iid = self.harvested()
        with self.no_x_slot():
            self.run_cli("write", str(iid))
        self.assertFalse(self.sysd.exists())                # nothing was armed at all
        self.assert_held_pair(iid)

    def test_no_slot_in_auto(self):
        with self.no_x_slot():
            out = self.run_cli("auto", "--no-track")
        self.assertNotIn("EXIT", out)
        iid = db.connect().execute("SELECT id FROM ideas WHERE state='written'").fetchone()[0]
        self.assert_held_pair(iid)

    def test_schedule_error_is_a_write_error(self):
        self.assertTrue(issubclass(cli.ScheduleError, writer.WriteError))


class Claims(WriterEnv):
    def idea(self):
        self.run_cli("harvest")
        return db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]

    def claim(self, iid, pid, start=None):
        con = db.connect()
        con.execute("UPDATE ideas SET state='writing' WHERE id=?", (iid,))
        db.set_setting(con, f"writing.{iid}", json.dumps(
            {"pid": pid, "start": cli._pid_start(pid) if start is None else start, "at": db.now()}))

    def state(self, iid):
        return db.connect().execute("SELECT state FROM ideas WHERE id=?", (iid,)).fetchone()[0]

    def test_a_dead_runs_claim_comes_back(self):
        iid = self.idea()
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.claim(iid, dead.pid, start="1")
        self.assertIn("Lesson", self.run_cli("ideas", "--state", "all"))
        self.assertEqual(self.state(iid), "waiting")
        self.assertEqual(db.connect().execute("SELECT what FROM events WHERE what='write interrupted'").fetchone()[0],
                         "write interrupted")

    def test_a_reused_pid_isnt_the_claimer(self):
        iid = self.idea()
        live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "kirti"])   # looks like a run
        try:
            self.claim(iid, live.pid, start="12345")          # same pid, another process
            self.run_cli("restore", str(iid))
            self.assertEqual(self.state(iid), "waiting")
            self.claim(iid, live.pid)                         # the real one: still writing
            self.assertIn("EXIT", self.run_cli("write", str(iid)))
            self.assertEqual(self.state(iid), "writing")
        finally:
            live.kill()
            live.wait()

    def test_a_process_that_isnt_kirti_isnt_the_claimer(self):
        iid = self.idea()
        other = subprocess.Popen(["sleep", "30"])
        try:
            self.claim(iid, other.pid)                        # right pid and start time, but not a Kīrti run
            self.run_cli("ideas")
            self.assertEqual(self.state(iid), "waiting")
        finally:
            other.kill()
            other.wait()

    def start_writing(self, iid, sleep="3"):
        env = {**os.environ, "FAKE_CLAUDE_SLEEP": sleep}
        p = subprocess.Popen([*KIRTI, "write", str(iid)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
        for _ in range(200):
            if self.clog.exists():
                break
            time.sleep(0.05)
        return p

    def test_a_suspended_write_isnt_taken_for_dead(self):
        iid = self.idea()
        first = self.start_writing(iid)
        con = db.connect()
        c = json.loads(db.setting(con, f"writing.{iid}"))
        c["at"] = "2026-01-01T00:00:00"                        # the clock jumped: a two-day suspend
        db.set_setting(con, f"writing.{iid}", json.dumps(c))
        self.assertIn("another run is writing it", str(self._write_error(iid)))
        _, err = first.communicate(timeout=60)
        self.assertEqual(first.returncode, 0, err)
        con = db.connect()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM posts").fetchone()[0], 2)   # one story
        self.assertEqual(self.state(iid), "written")
        self.assertEqual(db.setting(con, f"writing.{iid}"), "")

    def _write_error(self, iid):
        try:
            cli.write_idea(db.connect(), iid)
        except writer.WriteError as e:
            return e
        return ""

    def test_a_run_whose_claim_was_taken_over_holds_its_story(self):
        iid = self.idea()
        first = self.start_writing(iid)
        other = json.dumps({"pid": 999999, "start": "1", "at": db.now()})
        db.set_setting(db.connect(), f"writing.{iid}", other)   # as if a second run took it over meanwhile
        _, err = first.communicate(timeout=60)
        self.assertIn("another run took this idea over", err)
        con = db.connect()
        self.assertEqual({r[0] for r in con.execute("SELECT state FROM posts")}, {"held"})
        self.assertEqual(self.state(iid), "writing")            # left to the run that holds it
        self.assertEqual(db.setting(con, f"writing.{iid}"), other)   # its key isn't ours to delete
        self.assertFalse(self.sysd.exists())

    def test_leftover_claim_keys_are_cleared(self):
        iid = self.idea()
        db.set_setting(db.connect(), f"writing.{iid}", json.dumps({"pid": 1, "start": "1", "at": db.now()}))
        self.run_cli("ideas")
        self.assertEqual(db.setting(db.connect(), f"writing.{iid}"), "")

    def test_sigterm_while_writing_puts_the_idea_back(self):
        iid = self.idea()
        env = {**os.environ, "FAKE_CLAUDE_SLEEP": "4"}
        p = subprocess.Popen([*KIRTI, "write", str(iid)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(100):
            if self.state(iid) == "writing" and self.clog.exists():
                break
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=30)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.state(iid), "waiting")
        con = db.connect()
        self.assertEqual(db.setting(con, f"writing.{iid}"), "")
        self.assertTrue(con.execute("SELECT 1 FROM events WHERE what='write failed'").fetchone())

    def test_a_short_deadline_refuses_before_claiming(self):
        iid = self.idea()
        with self.assertRaises(writer.NoTime):
            cli.write_idea(db.connect(), iid, deadline=time.monotonic() + 60)
        self.assertEqual(self.state(iid), "waiting")
        self.assertLess(writer.WORST_CASE, 1800 - 300)       # well inside the window's and auto's 30 minutes

    def test_claude_failing_is_claude_down_and_junk_is_not(self):
        iid = self.idea()
        os.environ["FAKE_CLAUDE_EXIT"] = "1"
        self.old.setdefault("FAKE_CLAUDE_EXIT", None)
        with self.assertRaises(writer.ClaudeDown):
            cli.write_idea(db.connect(), iid)
        os.environ.pop("FAKE_CLAUDE_EXIT")
        (self.t / "drafts.json").write_text(json.dumps(["no json here", "still none"]))
        with self.assertRaises(writer.WriteError) as cm:
            cli.write_idea(db.connect(), iid)
        self.assertNotIsInstance(cm.exception, writer.ClaudeDown)

    def test_the_writer_skips_the_retry_when_time_is_short(self):
        bad = {"topic": "t", "linkedin": "x" * 4000, "x": "short", "card": {"title": "t", "points": []}}
        (self.t / "drafts.json").write_text(json.dumps([bad, bad]))
        _draft, errs = writer.write({"id": 1, "kind": "release", "title": "t", "detail": "", "source": "{}"},
                                    self.repo, budget=writer.RETRY_MIN - 1)
        self.assertTrue(errs)
        self.assertEqual(len(self.clog.read_text().splitlines()), 1)


class NetRun(Env):
    def setUp(self):
        super().setUp()
        self.net = self.t / "net"
        self.net.mkdir()
        self.skill = self.t / "skill"
        (self.skill / "scripts").mkdir(parents=True)
        self.got = self.t / "net.argv"
        (self.skill / "scripts" / "net.py").write_text(
            f"import json, os, sys\njson.dump({{'argv': sys.argv[1:], 'cwd': os.getcwd()}}, open({str(self.got)!r}, 'w'))\n")
        self.toml = self.t / "network.toml"
        self.toml.write_text(f'data_dir = "{self.net}"\n')
        more = {"KIRTI_NETWORK_TOML": str(self.toml), "KIRTI_NETWORK_SKILL": str(self.skill)}
        self.old.update({k: os.environ.get(k) for k in more})
        os.environ.update(more)

    def ran(self, *args):
        self.got.unlink(missing_ok=True)
        out = self.run_cli("net-run", *args)
        return out, (json.loads(self.got.read_text()) if self.got.exists() else None)

    def test_kirtis_config_and_the_data_folder_only(self):
        _, got = self.ran("status")
        self.assertEqual(got["argv"], ["--config", str(self.toml), "status"])
        self.assertEqual(Path(got["cwd"]).resolve(), self.net.resolve())
        _, got = self.ran("filter", "people.json")
        self.assertEqual(got["argv"][-1], str((self.net / "people.json").resolve()))
        _, got = self.ran("report", "--since", "2026-12-03T10:00", "--eng=engage.json")
        self.assertIn(str((self.net / "engage.json").resolve()), got["argv"])

    def test_tricks_are_refused(self):
        for args in (["--config", "/tmp/evil.toml", "status"], ["status", "--config=evil.toml"],
                     ["status", "--conf", "evil.toml"], ["filter", "/etc/passwd"], ["filter", "../outside.json"],
                     ["report", "--since", "x", "--engage", "/tmp/elsewhere.json"],
                     ["report", "--since", "x", "--e", "../x.json"], ["rm"], []):
            with self.subTest(args=args):
                out, got = self.ran(*args)
                self.assertIn("EXIT", out)
                self.assertIsNone(got)


class AddAndPublish(Env):
    def test_add_holds_a_secret_unless_forced(self):
        out = self.run_cli("add", "--topic", "demo", "--text", "write to madeup@example.org", "--site", "linkedin")
        self.assertIn("EXIT 1", out)
        self.assertNotIn("madeup@example.org", out)
        p = db.post(db.connect(), 1)
        self.assertEqual(p["state"], "held")
        self.assertIn("an e-mail address", p["held_reason"])
        self.assertFalse(self.sysd.exists())
        self.run_cli("add", "--topic", "demo", "--text", "write to madeup@example.org", "--site", "linkedin", "--force")
        self.assertEqual(db.post(db.connect(), 2)["state"], "scheduled")

    def test_publish_checks_again_before_the_browser(self):
        self.run_cli("add", "--topic", "demo", "--text", "made with Quokka Labs", "--site", "linkedin")
        (Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt").write_text("quokka labs\n")
        out = self.run_cli("publish", "1", "--force")
        self.assertIn("EXIT", out)
        self.assertEqual(db.post(db.connect(), 1)["state"], "held")
        self.assertEqual(self.calls(), [])                 # the browser never opened
        self.run_cli("approve", "1")                       # the user looked: this text may go
        self.assertEqual(cli._privacy_hits(db.post(db.connect(), 1)), [])


class Redact(Env):
    def test_held_ideas_never_show_what_they_hide(self):
        (Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt").write_text("Nowhere Widgets Ltd\n")
        self.run_cli("idea", "Lesson: caching at Nowhere Widgets Ltd with ghp_" + "c" * 36)
        out = self.run_cli("ideas", "--state", "held")
        self.assertIn("Lesson: caching at •••", out)
        self.assertNotIn("Nowhere", out)
        self.assertNotIn("ghp_", out)
        self.assertEqual(privacy.redact("mail madeup@example.org"), "mail •••")


class Patterns(Env):
    def setUp(self):
        super().setUp()
        self.gitpat = Path(self.env["HOME"]) / ".config" / "git" / "private-patterns"
        self.gitpat.parent.mkdir(parents=True)

    def test_bad_and_slow_patterns_are_plain_text(self):
        self.gitpat.write_text("a{99999999999}\n(a+)+$\n(x*)*y\nzork[0-9]+\n")
        start = time.monotonic()
        self.assertEqual(privacy.matches("a" * 40 + "!", secrets=False), [])
        self.assertLess(time.monotonic() - start, 1)
        self.assertTrue(privacy.matches("see (a+)+$ here", secrets=False))   # kept, literally
        self.assertTrue(privacy.matches("zork42", secrets=False))
        problems = privacy.problems()
        self.assertEqual(len(problems), 3)
        self.assertNotIn("zork", " ".join(problems))
        self.assertIn("nests quantifiers", self.run_cli("doctor"))

    def test_phone_numbers(self):
        for text in ("call +91 98765 43210", "+1-555-123-4567", "+44 20 7946 0958"):
            self.assertIn("a phone number", privacy.matches(text), text)
        for text in ("v1.2.3", "in 2026", "+100 points", "build 20261203", "+1 more"):
            self.assertNotIn("a phone number", privacy.matches(text), text)


class HarvestTransactions(WriterEnv):
    def test_git_never_runs_inside_a_write_transaction(self):
        con = db.connect()
        real, seen = harvest.git, []

        def git(*a):
            seen.append(con.in_transaction)
            return real(*a)
        with mock.patch.object(harvest, "git", side_effect=git):
            self.assertTrue(harvest.harvest(con))
        self.assertTrue(seen)
        self.assertFalse(any(seen))


if __name__ == "__main__":
    unittest.main()


class TesterRound(Env):
    """Fixer B, the tester's round: net-set's ranges, unreadable private lists, a broken network.toml."""

    def toml(self, text):
        f = self.t / "network.toml"
        f.write_text(text)
        self.old.setdefault("KIRTI_NETWORK_TOML", os.environ.get("KIRTI_NETWORK_TOML"))
        os.environ["KIRTI_NETWORK_TOML"] = str(f)
        return f

    def test_net_set_ranges_and_order(self):
        f = self.toml('data_dir = "/nowhere"\nlinkedin_per_week = 40\n')
        for key, value in (("min_score", "101"), ("linkedin_per_week", "500"), ("x_per_day", "9" * 20),
                           ("linkedin_per_day", "45"), ("notes_per_month", "-1")):
            with self.subTest(key=key, value=value):
                self.assertIn("EXIT 1", self.run_cli("net-set", key, value))
        self.assertIn("min_score = 100", self.run_cli("net-set", "min_score", "100"))
        self.assertIn("linkedin_per_day = 40", self.run_cli("net-set", "linkedin_per_day", "40"))
        self.assertIn("EXIT 1", self.run_cli("net-set", "linkedin_per_run", "41"))   # more than its day
        self.assertNotIn("linkedin_per_run", f.read_text())

    def test_a_broken_network_toml_stops_and_says_why(self):
        f = self.toml('data_dir = "/nowhere\nlinkedin_per_day = 20\n')    # an unclosed quote
        before = f.read_text()
        for argv in (("outreach",), ("net-run", "status"), ("net-set", "min_score", "60")):
            with self.subTest(argv=argv):
                out = self.run_cli(*argv)
                self.assertIn("EXIT 1", out)
        self.assertEqual(f.read_text(), before)                          # never rewritten
        self.assertIn("isn't valid TOML", netcfg.problem())
        self.assertFalse((Path(self.env["HOME"]) / "Documents" / "network").exists())   # no fallback ledger
        self.toml('data_dir = 5\n')
        self.assertIn("data_dir", netcfg.problem())

    def test_an_unreadable_private_list_holds_everything(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        priv = Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt"
        priv.chmod(0)
        try:
            self.assertTrue(any("can't read" in h for h in privacy.matches("a plain made-up sentence")))
            self.assertIn("held", self.run_cli("idea", "Lesson: a plain made-up sentence", "--kind", "lesson"))
            self.assertIn("EXIT 1", self.run_cli("add", "--topic", "t", "--text", "plain", "--site", "linkedin"))
            self.assertEqual(db.post(db.connect(), 1)["state"], "held")
            self.assertIn("can't read", self.run_cli("doctor"))
        finally:
            priv.chmod(0o600)
        self.assertEqual(privacy.matches("a plain made-up sentence", secrets=False), [])   # re-read after the chmod

    def test_an_unreadable_git_patterns_file_too(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        pats = Path(self.env["HOME"]) / ".config" / "git" / "private-patterns"
        pats.parent.mkdir(parents=True)
        pats.write_text("zork\n")
        pats.chmod(0)
        try:
            self.assertTrue(privacy.unreadable())
        finally:
            pats.chmod(0o600)

    def test_import_of_an_empty_folder_says_why(self):
        ledger = self.t / "contacted.csv"
        ledger.write_text("ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\n")
        empty = self.t / "empty"
        empty.mkdir()
        out = self.run_cli("import", "--network", str(ledger), "--folder", str(empty), "--x", "posted@2026-12-01T09:00")
        self.assertIn("posts: 0 imported", out)
        self.assertIn("no linkedin.txt / x.txt", out)


class Round6(Env):
    """Fixer B, round 6: held ideas while the list can't be read, outreach's leftovers, the real ledger."""

    def test_held_ideas_are_hidden_whole_while_the_list_cant_be_read(self):
        if os.geteuid() == 0:
            self.skipTest("root reads any file")
        priv = Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt"
        priv.write_text("Nowhere Widgets Ltd\n")
        self.run_cli("idea", "Lesson: caching at Nowhere Widgets Ltd\nmore about Nowhere Widgets Ltd")
        priv.chmod(0)
        try:
            out = self.run_cli("ideas", "--state", "held")
            self.assertIn(privacy.HIDDEN, out)
            self.assertNotIn("Nowhere", out)
            row = db.connect().execute("SELECT * FROM ideas").fetchone()
            self.assertEqual(privacy.redact_idea(row), (privacy.HIDDEN, ""))
            self.assertEqual(privacy.redact("at Nowhere Widgets Ltd"), privacy.HIDDEN)
        finally:
            priv.chmod(0o600)
        self.assertIn("Lesson: caching at •••", self.run_cli("ideas", "--state", "held"))

    def test_outreach_doesnt_wait_on_what_claude_left_behind(self):
        net = self.t / "net"
        net.mkdir()
        toml = self.t / "network.toml"
        toml.write_text(f'data_dir = "{net}"\n')
        mark = self.t / "leftover.pid"
        fake = self.t / "claude"
        fake.write_text(f"#!/bin/sh\nsleep 30 &\necho $! > {mark}\necho '{{\"result\": \"Sent 0 requests.\"}}'\n")
        fake.chmod(0o755)
        more = {"KIRTI_NETWORK_TOML": str(toml), "KIRTI_CLAUDE": str(fake), "KIRTI_NETWORK_SKILL": str(self.t)}
        self.old.update({k: os.environ.get(k) for k in more})
        os.environ.update(more)
        start = time.monotonic()
        self.assertIn("Sent 0 requests", self.run_cli("outreach"))
        self.assertLess(time.monotonic() - start, 10)
        left = int(mark.read_text())
        for _ in range(50):
            if not Path(f"/proc/{left}").exists() or "Z" in Path(f"/proc/{left}/stat").read_text().split()[2]:
                break
            time.sleep(0.1)
        alive = Path(f"/proc/{left}").exists() and "Z" not in Path(f"/proc/{left}/stat").read_text().split()[2]
        if alive:
            os.kill(left, signal.SIGKILL)
        self.assertFalse(alive, "claude's leftover kept running")

    def test_no_silent_fallback_to_the_real_ledger(self):
        missing = self.t / "no-network.toml"
        self.old.setdefault("KIRTI_NETWORK_TOML", os.environ.get("KIRTI_NETWORK_TOML"))
        os.environ["KIRTI_NETWORK_TOML"] = str(missing)
        for argv in (("import",), ("net-run", "status"), ("outreach",)):
            with self.subTest(argv=argv):
                out = self.run_cli(*argv)
                self.assertIn("KIRTI_NO_REAL_LEDGER", out)
                self.assertIn("EXIT 1", out)
        self.assertIn("KIRTI_NO_REAL_LEDGER", netcfg.problem())
        os.environ.pop("KIRTI_NO_REAL_LEDGER")
        try:
            with mock.patch("sys.stderr", new_callable=lambda: __import__("io").StringIO()) as err:
                self.assertEqual(netcfg.data_dir(), Path(netcfg.DEFAULT_DATA).expanduser())
            self.assertIn("using the network skill's default ledger", err.getvalue())
        finally:
            os.environ["KIRTI_NO_REAL_LEDGER"] = "1"

    def test_kirti_network_dir_wins_and_net_py_uses_it(self):
        here = self.t / "elsewhere"
        skill = self.t / "skill"
        (skill / "scripts").mkdir(parents=True)
        got = self.t / "cfg.txt"
        (skill / "scripts" / "net.py").write_text(
            f"import sys\nopen({str(got)!r}, 'w').write(open(sys.argv[2]).read())\n")
        more = {"KIRTI_NETWORK_DIR": str(here), "KIRTI_NETWORK_SKILL": str(skill),
                "KIRTI_NETWORK_TOML": str(self.t / "none.toml")}
        self.old.update({k: os.environ.get(k) for k in more})
        os.environ.update(more)
        self.assertEqual(netcfg.data_dir(), here)
        self.run_cli("net-run", "status")
        self.assertIn(json.dumps(str(here.resolve())), got.read_text())   # net.py was told the same folder
