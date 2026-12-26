"""The agni-pariksha fixes to posting, the store, slots, settings, the tracker and the
importer: each test names the failure it guards against. Everything is faked
(tests/fake_sutradhar.py, fake systemctl and notify-send) in a throwaway HOME."""
import io
import json
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

from test_kirti import Env

from kirti import cli, db, importer, publish, settings, slots, sutra, tracker
from kirti.writer import WriteError

FAKES = ("FAKE_DIE", "FAKE_SLOW", "FAKE_STOP", "FAKE_AFTER_POST", "FAKE_POST_GATE", "FAKE_POST_FAILED", "FAKE_NOISE", "FAKE_NO_IMAGE")


# two days ahead at 10:00: far enough that the 12-hour notice is always still to come
LATER = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d 10:00")

class Hard(Env):
    def setUp(self):
        super().setUp()
        self.old.update({k: os.environ.get(k) for k in FAKES})
        for k in FAKES:
            os.environ.pop(k, None)

    def run2(self, *argv):
        """(stdout, stderr, exit code) of `kirti ARGV`."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        with redirect_stdout(out), redirect_stderr(err):
            try:
                cli.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else (1 if e.code else 0)
                if isinstance(e.code, str):
                    err.write(e.code)
        return out.getvalue(), err.getvalue(), code

    def post(self, pid=1):
        con = db.connect()
        try:
            return db.post(con, pid)
        finally:
            con.close()

    def scheduled(self, site="linkedin", text="One\nTwo", **kw):
        con = db.connect()
        slot = (datetime.now() + timedelta(days=2)).isoformat(timespec="minutes")
        pid = db.add_post(con, topic=kw.pop("topic", "t"), site=site, text=text, state="scheduled", slot=slot,
                          scheduler="kirti", **kw)
        con.close()
        return pid

    def clicks(self):
        return [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                if s["do"] == "click" and (s.get("ref") == "e6" or "tweetButton\"" in s.get("selector", ""))]


# ── 1 · 3 · 4: a post is never stuck in 'posting', never posted twice

class Posting(Hard):
    def test_sutradhar_dying_mid_post_marks_failed_at_once(self):
        os.environ["FAKE_DIE"] = "find"
        self.scheduled()
        t = time.monotonic()
        _out, _err, code = self.run2("publish", "1", "--force")
        self.assertLess(time.monotonic() - t, 20)        # not "didn't answer in 120s"
        self.assertEqual(code, 1)
        p = self.post()
        self.assertEqual(p["state"], "failed")
        self.assertIn("sutradhar exited", p["error"])
        self.assertIn("couldn't post", self.notes.read_text())

    def test_error_after_the_post_click_is_unsure_never_failed(self):
        os.environ["FAKE_AFTER_POST"] = "fail"
        self.scheduled()
        _, _, code = self.run2("publish", "1", "--force")
        self.assertEqual(code, 1)
        p = self.post()
        self.assertEqual(p["state"], "unsure")
        self.assertTrue(p["clicked_at"])
        self.assertIn("Kīrti may have posted #1: check your profile", self.notes.read_text())
        self.assertEqual(len(self.clicks()), 1)
        # a retry can't post it twice: publish and move refuse it, unless --again
        os.environ.pop("FAKE_AFTER_POST")
        _, err, code = self.run2("publish", "1", "--force")
        self.assertEqual(code, 1)
        self.assertIn("may already be posted", err)
        self.assertEqual(self.run2("move", "1", "--at", "next")[2], 1)
        self.assertEqual(len(self.clicks()), 1)
        _out, _, code = self.run2("publish", "1", "--force", "--again")
        self.assertEqual((code, self.post()["state"]), (0, "posted"))

    def test_a_click_reported_failed_after_it_went_out_is_never_tried_again(self):
        """sutradhar checks the page after a click; when that check breaks it says 'click: FAILED' though the post is out."""
        os.environ["FAKE_POST_FAILED"] = "1"
        os.environ["KIRTI_RETRIES"] = "3"
        self.addCleanup(os.environ.pop, "KIRTI_RETRIES", None)
        for pid, site in ((1, "linkedin"), (2, "x")):
            self.scheduled(site)
            _, _, code = self.run2("publish", str(pid), "--force")
            self.assertEqual((code, self.post(pid)["state"]), (1, "unsure"), site)
            self.assertEqual(self.run2("publish", str(pid), "--force")[2], 1)
        sent = [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                if s["do"] == "click" and (s.get("ref") == "e6" or "data-kirti-send" in s.get("selector", ""))]
        self.assertEqual(len(sent), 2)            # one per post
        self.assertTrue(all(s.get("once") for s in sent))

    def test_unsure_can_be_marked_posted(self):
        os.environ["FAKE_AFTER_POST"] = "die"
        self.scheduled()
        self.run2("publish", "1", "--force")
        self.assertEqual(self.post()["state"], "unsure")
        _out, _, code = self.run2("mark-posted", "1")
        self.assertEqual((code, self.post()["state"]), (0, "posted"))

    def test_status_names_unsure_posts(self):
        self.scheduled()
        con = db.connect()
        db.update_post(con, 1, state="unsure")
        con.close()
        self.assertIn("kirti mark-posted 1", self.run2("status")[0])

    def test_the_user_saying_no_to_the_post_click_is_held_not_unsure(self):
        os.environ["FAKE_POST_GATE"] = "denied"
        self.scheduled()
        _out, _err, code = self.run2("publish", "1", "--force")
        self.assertEqual(self.post()["state"], "held")
        self.assertEqual(code, 0)

    def test_sigterm_after_the_click_is_unsure_and_before_it_failed(self):
        real = publish.SITES["linkedin"]

        def killed_after(b, text, image="", dry_run=False, before_click=None):
            before_click()
            os.kill(os.getpid(), signal.SIGTERM)   # systemd's TimeoutStartSec
            time.sleep(5)

        def interrupted_before(b, text, image="", dry_run=False, before_click=None):
            raise KeyboardInterrupt

        try:
            publish.SITES["linkedin"] = killed_after
            self.scheduled()
            _, _, code = self.run2("publish", "1", "--force")
            self.assertEqual((code, self.post(1)["state"]), (143, "unsure"))
            publish.SITES["linkedin"] = interrupted_before
            self.scheduled()
            _, _err, code = self.run2("publish", "2", "--force")
            self.assertEqual((code, self.post(2)["state"]), (130, "failed"))
            self.assertIn("Ctrl-C", self.post(2)["error"])
        finally:
            publish.SITES["linkedin"] = real
        self.assertIs(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)

    def test_a_dead_runs_posting_row_is_recovered(self):
        dead = subprocess.Popen(["true"])
        dead.wait()
        for clicked in ("", db.now()):
            pid = self.scheduled()
            con = db.connect()
            con.execute("UPDATE posts SET state='posting', run_pid=?, clicked_at=? WHERE id=?",
                        (dead.pid, clicked, pid))
            con.commit()
            con.close()
        live = self.scheduled()   # a live run (this process), just started: left alone
        old = self.scheduled()    # no pid, older than any run may take
        con = db.connect()
        con.execute("UPDATE posts SET state='posting', run_pid=? WHERE id=?", (os.getpid(), live))
        con.execute("UPDATE posts SET state='posting', updated=? WHERE id=?",
                    ((datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"), old))
        con.commit()
        con.close()
        self.run2("status")
        self.assertEqual([self.post(i)["state"] for i in (1, 2, 3, 4)], ["failed", "unsure", "posting", "failed"])
        self.assertIn("may have posted #2", self.notes.read_text())

    def test_skip_and_move_take_a_stale_posting(self):
        self.scheduled()
        self.scheduled()
        con = db.connect()
        con.execute("UPDATE posts SET state='posting', run_pid=0, updated='2020-01-01T00:00:00'")
        con.commit()
        con.close()
        self.assertEqual(self.run2("skip", "1")[2], 0)
        self.assertEqual(self.post(1)["state"], "skipped")
        self.assertEqual(self.run2("move", "2", "--at", "next")[2], 0)
        self.assertEqual(self.post(2)["state"], "scheduled")

    def test_two_runs_never_both_post(self):
        """The claim is one conditional UPDATE: a run that read the post as 'scheduled' just before
        another claimed it backs off without touching the browser."""
        self.scheduled()
        con = db.connect()
        before = db.post(con, 1)
        con.execute("UPDATE posts SET state='posting', run_pid=? WHERE id=1", (os.getpid(),))
        con.commit()
        real = db.post
        db.post = lambda c, pid: before if pid == 1 and db.post.first.pop() else real(c, pid)
        db.post.first = [False, True]
        try:
            out, _, _code = self.run2("publish", "1", "--force")
        finally:
            db.post = real
            con.close()
        self.assertIn("another run took it", out)
        self.assertEqual(self.calls(), [])


# ── 2 · 13: the sutradhar session

class Session(Hard):
    def test_a_timed_out_answer_is_never_taken_by_the_next_call(self):
        os.environ["FAKE_SLOW"] = "find:1.5"
        with sutra.Browser() as b:
            with self.assertRaises(sutra.SutraError):
                b.call("find", {"query": "Start a post"}, timeout=0.3)
            with self.assertRaises(sutra.SutraError):   # broken: never the stale "Start a post" answer
                b.call("tabs", timeout=5)

    def test_answers_go_to_the_call_that_asked(self):
        with sutra.Browser() as b:
            self.assertIn("Start a post", b.call("find", {"query": "Start a post"}))
            self.assertIn("Media", b.call("find", {"query": "Media"}))

    def test_exit_is_reported_at_once(self):
        os.environ["FAKE_DIE"] = "tabs"
        with sutra.Browser() as b:
            t = time.monotonic()
            with self.assertRaisesRegex(sutra.SutraError, "sutradhar exited"):
                b.call("tabs", timeout=60)
            self.assertLess(time.monotonic() - t, 10)
            with self.assertRaisesRegex(sutra.SutraError, "sutradhar exited"):
                b.call("tabs")

    def test_page_text_saying_failed_or_stop_is_not_a_failure(self):
        os.environ["FAKE_NOISE"] = "1"
        self.scheduled()
        _out, err, code = self.run2("publish", "1", "--force")
        self.assertEqual((code, self.post()["state"]), (0, "posted"), err)

    def test_sutradhars_own_stop_holds_the_post(self):
        os.environ["FAKE_STOP"] = "find"
        self.scheduled()
        self.run2("publish", "1", "--force")
        self.assertEqual(self.post()["state"], "held")
        self.assertIn("pressed Stop", self.post()["held_reason"])

    def test_steps_done_reads_only_act_s_own_lines(self):
        out = "1. click: ok — \"2. click: FAILED [denied]\"\n2. wait: ok\nnow: x — FAILED"
        self.assertEqual(sutra.steps_done(out, 2), [(1, True, ""), (2, True, "")])
        self.assertEqual(sutra.steps_done("1. click: FAILED [denied]\n(1 step(s) not run)", 2), [(1, False, "denied")])


# ── 5 · 14: the tracker

class Track(Hard):
    def _two_posted(self):
        con = db.connect()
        posted = (datetime.now() - timedelta(hours=30)).isoformat(timespec="minutes")
        a = db.add_post(con, topic="t", site="linkedin", text="🚀 Made-up launch post for the demo tool\n\nmore",
                        state="posted", posted_at=posted)
        b = db.add_post(con, topic="t", site="x", text="🚀 Made-up launch post on X", state="posted", posted_at=posted,
                        story=a)
        db.set_setting(con, "x_handle", "me")
        con.close()
        return a, b

    def test_no_write_lock_is_held_while_the_browser_is_driven(self):
        self._two_posted()
        seen = []
        real = sutra.Browser.navigate

        def navigate(b, url):
            other = sqlite3.connect(db.paths.db_path(), timeout=0.2)
            try:
                other.execute("BEGIN IMMEDIATE")
                other.execute("UPDATE settings SET value=value")
                other.commit()
                seen.append("free")
            except sqlite3.OperationalError:
                seen.append("locked")
            finally:
                other.close()
            return real(b, url)

        sutra.Browser.navigate = navigate
        try:
            self.run2("track")
        finally:
            sutra.Browser.navigate = real
        self.assertEqual(seen, ["free"])

    def test_a_failure_on_x_keeps_linkedins_readings(self):
        a, b = self._two_posted()
        os.environ["FAKE_FAIL"] = "navigate"
        _, _err, code = self.run2("track")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(self.post(a)["metrics"])["views"], 1200)
        self.assertEqual(self.post(b)["metrics"], "{}")

    def test_matching_is_closest_once_each_and_never_on_a_short_opening(self):
        older = {"id": 1}
        newer = {"id": 2}
        other = {"id": 3}
        cands = [(tracker.key("Same opening line here\nnewer"), newer), (tracker.key("Same opening line here\nolder"),
                                                                         older),
                 (tracker.key("Something else entirely"), other)]
        used = set()
        self.assertIs(tracker._match(cands, "Same opening line here", used), newer)
        self.assertIs(tracker._match(cands, "Same opening line here", used), older)
        self.assertIsNone(tracker._match(cands, "Same opening line here", used))
        self.assertIsNone(tracker._match(cands, "Some", set()))          # too short to trust
        self.assertIs(tracker._match(cands, "Something else entirely!", set()), other)


# ── 6 · 7 · 9 · 15: settings, times, timers

class SettingsAndTimes(Hard):
    def test_bad_settings_are_refused(self):
        for key, value in (("days", ""), ("days", "foo"), ("per_week", "0"), ("per_week", "eight"),
                           ("slot.linkedin", "9"), ("slot.x", "24:00"), ("notice_hours", "banana"),
                           ("auto_level", "sometimes"), ("no_such_key", "1"), ("x_handle", "not a handle!")):
            _, err, code = self.run2("set", key, value)
            self.assertEqual(code, 1, (key, value))
            self.assertTrue(err.startswith("kirti: "), err)
        self.assertEqual(self.run2("set", "days", "Thu, tue")[0], "days = tue,thu\n")
        self.assertEqual(self.run2("set", "x_handle", "@made_up")[0], "x_handle = made_up\n")
        self.assertEqual(self.run2("set", "no_such_key")[2], 1)
        self.assertIn("slot.linkedin", self.run2("set", "--help")[0])

    def test_the_window_reads_the_same_table(self):
        self.assertEqual(settings.SETTINGS["per_week"].lo, 1)
        self.assertEqual(settings.SETTINGS["auto_level"].choices, ("off", "ask", "veto", "full"))

    def test_a_bad_stored_setting_falls_back_instead_of_crashing(self):
        con = db.connect()
        con.execute("INSERT INTO settings VALUES('days','foo'),('slot.linkedin','9'),('per_week','x')")
        con.commit()
        self.assertTrue(slots.free_slots(con, "linkedin"))
        con.close()
        self.assertEqual(self.run2("doctor")[2], 1)

    def test_no_free_slot_is_a_clear_error_with_no_orphan_row(self):
        real = slots.free_days
        slots.free_days = lambda *a, **k: []
        try:
            _, err, code = self.run2("add", "--topic", "t", "--text", "body")
        finally:
            slots.free_days = real
        self.assertEqual(code, 1)
        self.assertIn("no free LinkedIn slot", err)
        self.assertIsNone(self.post(1))

    def test_bad_times_are_refused_before_anything_is_stored(self):
        for at in ("2020-01-01 09:00", "tue 25:00", "tue 9:75", "someday"):
            _out, err, code = self.run2("add", "--topic", "t", "--text", "body", "--at", at)
            self.assertEqual(code, 1, at)
            self.assertTrue(err.startswith("kirti: "), err)
            self.assertNotIn("Traceback", err)
        self.assertIsNone(self.post(1))
        self.scheduled()
        self.assertEqual(self.run2("move", "1", "--at", "2020-01-01 09:00")[2], 1)
        self.assertEqual(self.run2("mark-posted", "1", "--at", "2999-01-01 09:00")[2], 1)

    def test_a_timer_that_wont_start_never_leaves_a_scheduled_post(self):
        (self.t / "systemctl").write_text(f"#!/bin/sh\necho \"$@\" >> {self.sysd}\n"
                                          "case \"$*\" in *enable*) echo nope >&2; exit 1;; esac\n")
        _, err, code = self.run2("add", "--site", "linkedin", "--topic", "t", "--text", "body")
        self.assertEqual(code, 1)
        self.assertIn("kept as a draft", err)
        self.assertEqual(self.post(1)["state"], "draft")
        self.assertIn("disable --now kirti-publish-1.timer", self.sysd.read_text())
        self.scheduled()
        _, err, code = self.run2("move", "2", "--at", "next")
        self.assertEqual((code, self.post(2)["state"]), (1, "held"))

    def test_systemctl_has_a_timeout(self):
        (self.t / "systemctl").write_text("#!/bin/sh\nexit 0\n")
        real = subprocess.run
        seen = {}

        def run(*a, **k):
            seen.update(k)
            return real(*a, **k)

        subprocess.run = run
        try:
            slots._systemctl("daemon-reload")
        finally:
            subprocess.run = real
        self.assertEqual(seen.get("timeout"), 60)


# ── 8: the daily run

class Auto(Hard):
    def setUp(self):
        super().setUp()
        self.tried, self.deadlines = [], []
        self.real = (cli.write_idea, cli.harvest.harvest)
        cli.harvest.harvest = lambda con, **k: []

        def write_idea(con, iid, at=None, deadline=None):
            self.tried.append(iid)
            self.deadlines.append(deadline)
            if iid in self.raises:
                raise self.raises[iid]
            if iid in self.broken:
                raise WriteError("no repo to read")
            con.execute("UPDATE ideas SET state='written' WHERE id=?", (iid,))
            db.event(con, "idea", iid, "written")
            con.commit()
            return []
        cli.write_idea = write_idea
        self.broken, self.raises = set(), {}

    def tearDown(self):
        cli.write_idea, cli.harvest.harvest = self.real
        super().tearDown()

    def idea(self, title, tool="demo", score=80, source="{}", created="2026-01-01T00:00:00"):
        con = db.connect()
        cur = con.execute("INSERT INTO ideas(title,kind,tool,score,state,source,created) VALUES(?,?,?,?,?,?,?)",
                          (title, "release", tool, score, "waiting", source, created))
        con.commit()
        con.close()
        return cur.lastrowid

    def test_a_failed_write_puts_the_idea_off_and_the_next_is_tried(self):
        a = self.idea("a", tool="one")
        b = self.idea("b", tool="two")
        self.broken = {a}
        _out, _err, code = self.run2("auto", "--no-track")
        self.assertEqual((self.tried, code), ([a, b], 0))
        left = self.deadlines[0] - time.monotonic()   # the writer is told how long the unit lets it run
        self.assertTrue(20 * 60 < left <= cli.AUTO_BUDGET, left)
        con = db.connect()
        self.assertTrue(con.execute("SELECT not_before FROM ideas WHERE id=?", (a,)).fetchone()[0])
        con.close()

    def test_tool_less_ideas_with_a_repo_and_ties_oldest_first(self):
        a = self.idea("newer", tool="", source=json.dumps({"repo": "/nowhere"}), created="2026-02-01T00:00:00")
        b = self.idea("older", tool="", source=json.dumps({"repo": "/nowhere"}), created="2026-01-01T00:00:00")
        self.idea("unwritable", tool="", score=99)     # no tool, no repo: never picked
        self.run2("auto", "--no-track")
        self.assertEqual(self.tried, [b])
        self.assertNotEqual(a, b)

    def test_later_is_left_alone_for_a_week(self):
        a = self.idea("a", score=90, tool="one")
        b = self.idea("b", score=70, tool="two")
        self.run2("later", str(a))
        self.run2("auto", "--no-track")
        self.assertEqual(self.tried, [b])

    def test_planned_this_week_counts_only_the_coming_week(self):
        con = db.connect()
        db.set_setting(con, "per_week", "1")
        far = (datetime.now() + timedelta(days=10)).isoformat(timespec="minutes")
        past = (datetime.now() - timedelta(days=3)).isoformat(timespec="minutes")
        db.add_post(con, topic="later", site="linkedin", text="t", state="scheduled", slot=far, scheduler="kirti")
        db.add_post(con, topic="stale", site="linkedin", text="t", state="draft", slot=past)
        con.close()
        a = self.idea("a", tool="one")
        self.run2("auto", "--no-track")
        self.assertEqual(self.tried, [a])


# ── 10 · 11 · 16 · 17 · 18 · 19 · 20 · 21 · 22

class Store(Hard):
    HEAD = "ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\n"

    def test_bad_ledger_rows_are_skipped_not_fatal(self):
        csvp = self.t / "contacted.csv"
        csvp.write_text(self.HEAD +
                        "2026-11-12T10:00,linkedin,linkedin:ann,https://example.org/in/ann,Ann Madeup,CTO,Co,founder,"
                        "n/a,connect,,sent,x\n"
                        ",linkedin,linkedin:bad,https://example.org/in/bad,Bad,,,,1,connect,,sent,x\n"
                        "2026-11-13T10:00,linkedin,,https://example.org/in/nokey,No Key,,,,1,connect,,sent,x\n"
                        "2026-11-14T10:00,linkedin,linkedin:bo,https://example.org/in/bo,Bo Madeup,Eng,Co,engineer,"
                        "72.5,connect,,sent,x\n")
        out, err, _code = self.run2("import", "--network", str(csvp))
        self.assertIn("2 new people, 2 actions", out)
        self.assertIn("2 row(s) skipped", err)
        con = db.connect()
        self.assertEqual(dict(con.execute("SELECT key, score FROM people").fetchall()),
                         {"linkedin:ann": 0, "linkedin:bo": 72})
        con.close()

    def test_ledger_dedupe_is_by_action_not_line(self):
        csvp = self.t / "contacted.csv"
        a = "2026-11-12T10:00,linkedin,linkedin:ann,https://example.org/in/ann,Ann,CTO,Co,founder,80,connect,,sent,x\n"
        b = "2026-12-02T10:00,linkedin,linkedin:ann,https://example.org/in/ann,Ann,CTO,Co,founder,80,connect,,accepted,x\n"
        csvp.write_text(self.HEAD + a)
        con = db.connect()
        self.assertEqual(importer.network(con, csvp), (1, 1))
        csvp.write_text(self.HEAD + b + a)     # a new row above the old one
        self.assertEqual(importer.network(con, csvp), (0, 1))
        r = con.execute("SELECT status, first_ts FROM people").fetchone()
        self.assertEqual((r["status"], r["first_ts"]), ("accepted", "2026-11-12T10:00"))
        con.close()

    def test_notice_skip_skips_its_story_only(self):
        self.run_cli("add", "--topic", "Same topic", "--text", "body", "--at", "next")
        self.run_cli("add", "--site", "x", "--topic", "Same topic", "--text", "other story", "--at", "next")
        os.environ["FAKE_CHOICE"] = "skip"
        self.run2("notice", "1")
        self.assertEqual([self.post(i)["state"] for i in (1, 2, 3)], ["skipped", "skipped", "scheduled"])
        line = self.notes.read_text().splitlines()[-1]
        self.assertLess(line.index("-A skip=Skip"), line.index("-A open=Look"))   # actions in order

    def test_the_store_is_private(self):
        con = db.connect()
        con.execute("INSERT INTO settings VALUES('k','v')")
        con.commit()
        d = db.paths.data_dir()
        self.assertEqual(stat.S_IMODE(d.stat().st_mode), 0o700)
        for f in d.glob("kirti.db*"):
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600, f)
        con.close()

    def test_unknown_ids_and_keys_are_errors_on_stderr(self):
        for argv in (("skip", "9999"), ("approve", "9999"), ("mark-posted", "9999"), ("drop", "9999"),
                     ("later", "9999"), ("hello", "linkedin:nobody"), ("show", "9999"), ("move", "9999"),
                     ("publish", "9999"), ("notice", "9999")):
            out, err, code = self.run2(*argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("kirti: ", err, argv)
            self.assertEqual(out, "", argv)

    def test_a_batch_does_the_good_ones_and_fails_for_the_bad(self):
        self.scheduled()
        _out, err, code = self.run2("skip", "1", "9999")
        self.assertEqual((code, self.post()["state"]), (1, "skipped"))
        self.assertIn("no post 9999", err)

    def test_approve_takes_a_failed_post_and_says_when_nothing_was_approved(self):
        self.scheduled()
        con = db.connect()
        db.update_post(con, 1, state="failed", error="x")
        con.close()
        self.assertEqual(self.run2("approve", "1")[2], 0)
        self.assertEqual(self.post()["state"], "scheduled")
        _, err, code = self.run2("approve", "1")
        self.assertEqual(code, 1)
        self.assertIn("only a draft, a held or a failed post", err)

    def test_mark_posted_logs_one_event(self):
        self.scheduled()
        self.run2("mark-posted", "1")
        con = db.connect()
        what = [r[0] for r in con.execute("SELECT what FROM events WHERE ref='1' AND what LIKE 'posted%'")]
        con.close()
        self.assertEqual(what, ["posted by hand"])

    def test_help_is_grouped_verb_first_and_every_flag_is_explained(self):
        out = self.run2("--help")[0]
        self.assertLess(out.index("Posts:"), out.index("Ideas:"))
        self.assertLess(out.index("Ideas:"), out.index("Network:"))
        self.assertLess(out.index("Network:"), out.index("Setup:"))
        self.assertIn("examples:", out)
        for name in ("list", "add", "move", "publish", "set"):
            sub = self.run2(name, "--help")[0]
            self.assertIn("examples:", sub, name)
            self.assertIn("Show this help and exit", sub)
        add = self.run2("add", "--help")[0]
        for flag in ("--topic", "--image", "--tool", "--x-text", "--at", "--kind"):
            self.assertRegex(add, rf"{flag}[^\n]*\n?\s+[A-Z]", flag)

    def test_main_closes_its_connections(self):
        opened = []
        real = db.connect

        def connect(*a, **k):
            con = real(*a, **k)
            opened.append(con)
            return con

        db.connect = connect
        try:
            self.run2("status")
            self.run2("skip", "9999")
        finally:
            db.connect = real
        self.assertTrue(opened)
        for con in opened:
            with self.assertRaises(sqlite3.ProgrammingError):
                con.execute("SELECT 1")
        self.assertEqual(cli._OPEN, [])


# ── round 2

class Round2(Hard):
    def set_post(self, pid, **cols):
        con = db.connect()
        con.execute(f"UPDATE posts SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), pid))
        con.commit()
        con.close()

    def test_again_posts_now_even_when_its_slot_passed_long_ago(self):
        self.scheduled()
        self.set_post(1, state="unsure", slot=(datetime.now() - timedelta(days=3)).isoformat(timespec="minutes"))
        out, err, code = self.run2("publish", "1", "--again")
        self.assertEqual((code, self.post()["state"]), (0, "posted"), err)
        self.assertEqual(len(self.clicks()), 1)
        self.assertNotIn("moved", out)

    def test_a_live_run_is_never_taken_for_dead_by_the_clock(self):
        """A run that sat out a suspend (its row is hours old) still holds the post: told by pid + start time."""
        live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "kirti"])
        time.sleep(0.3)
        try:
            self.scheduled()
            self.scheduled()
            old = (datetime.now() - timedelta(hours=3)).isoformat(timespec="seconds")
            self.set_post(1, state="posting", run_pid=live.pid, run_start=cli._pid_start(live.pid), updated=old)
            # the same pid with another start time: a reused pid, so that run is gone
            self.set_post(2, state="posting", run_pid=live.pid, run_start="1", updated=db.now())
            self.run2("status")
            self.assertEqual((self.post(1)["state"], self.post(2)["state"]), ("posting", "failed"))
            self.assertEqual(self.run2("publish", "1", "--force")[0], "#1: posting, nothing to do\n")
        finally:
            live.kill()
            live.wait()
        self.run2("status")
        self.assertEqual(self.post(1)["state"], "failed")
        self.assertEqual(self.calls(), [])

    def test_a_run_whose_claim_was_taken_never_clicks(self):
        real = publish.SITES["linkedin"]

        def taken_over(b, text, image="", dry_run=False, before_click=None):
            self.set_post(1, run_pid=12345, run_start="7")   # another run claimed it meanwhile
            before_click()
            raise AssertionError("clicked")

        publish.SITES["linkedin"] = taken_over
        try:
            self.scheduled()
            _, err, code = self.run2("publish", "1", "--force")
        finally:
            publish.SITES["linkedin"] = real
        self.assertEqual(code, 1)
        self.assertIn("not clicking Post", err)
        p = self.post()
        self.assertEqual((p["state"], p["clicked_at"]), ("posting", ""))   # the other run's, untouched

    def test_a_timer_runs_publish_timer_with_its_slot(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "body", "--at", "next")
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        self.assertIn("publish --timer %i", (units / "kirti-publish@.service").read_text())
        slot = datetime.fromisoformat(self.post()["slot"])
        self.assertIn(f"Unit=kirti-publish@1-{slot:%Y%m%d%H%M}.service", (units / "kirti-publish-1.timer").read_text())

    def test_a_timer_left_behind_never_posts(self):
        self.scheduled()
        stamp = datetime.fromisoformat(self.post()["slot"]).strftime("%Y%m%d%H%M")
        self.run2("move", "1", "--at", "draft")
        out, _, code = self.run2("publish", "--timer", f"1-{stamp}")
        self.assertEqual((code, self.post()["state"]), (0, "draft"))
        self.assertIn("nothing to do", out)
        self.scheduled()   # scheduled, but for another slot than this timer's
        self.run2("publish", "--timer", "2-202001010900")
        self.assertEqual(self.post(2)["state"], "scheduled")
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.run2("publish", "2-202001010900")[2], 1)   # a slot only with --timer

    def test_the_timer_for_its_slot_posts(self):
        con = db.connect()
        slot = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="minutes")
        db.add_post(con, topic="t", site="linkedin", text="A", state="scheduled", slot=slot, scheduler="kirti")
        con.close()
        _, err, code = self.run2("publish", "--timer", f"1-{datetime.fromisoformat(slot):%Y%m%d%H%M}")
        self.assertEqual((code, self.post()["state"]), (0, "posted"), err)

    def test_disarm_failure_is_said_and_the_draft_stays_safe(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "body", "--at", "next")
        stamp = datetime.fromisoformat(self.post()["slot"]).strftime("%Y%m%d%H%M")
        (self.t / "systemctl").write_text("#!/bin/sh\necho broken >&2\nexit 1\n")
        out, err, code = self.run2("move", "1", "--at", "draft")
        self.assertEqual(code, 1)
        self.assertIn("couldn't stop the timer", err)
        self.assertNotIn("no timer", out)
        self.assertEqual(self.post()["state"], "draft")
        self.run2("publish", "--timer", f"1-{stamp}")     # the timer that may still be alive
        self.assertEqual(self.post()["state"], "draft")
        self.assertEqual(self.calls(), [])

    def test_an_old_unit_is_rewritten_and_its_plain_publish_is_a_timer(self):
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        units.mkdir(parents=True)
        (units / "kirti-publish@.service").write_text("[Service]\nExecStart=kirti publish %i\n")
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="A", state="draft")
        con.close()
        real = Path.read_text   # this run is inside an old timer's unit (its cgroup says so)

        def read(path, *k, **kw):
            if str(path) == "/proc/self/cgroup":
                return "0::/user.slice/user@1000.service/app.slice/kirti-publish@1.service\n"
            return real(path, *k, **kw)
        Path.read_text = read
        try:
            out, _, _ = self.run2("publish", "1")          # what the old unit runs
        finally:
            Path.read_text = real
        self.assertEqual(self.post()["state"], "draft")
        self.assertIn("nothing to do", out)
        self.assertIn("publish --timer %i", (units / "kirti-publish@.service").read_text())
        self.assertIn("daemon-reload", self.sysd.read_text())
        self.assertEqual(self.calls(), [])

    def test_x_off_x_versions_are_posted_by_hand(self):
        os.environ["KIRTI_X_ENABLED"] = "0"
        self.run_cli("add", "--topic", "t", "--text", "body", "--at", LATER)   # "next" may be under 12 h away: no notice
        x = self.post(2)
        self.assertEqual((x["site"], x["state"], x["scheduler"]), ("x", "scheduled", "hand"))
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        self.assertFalse((units / "kirti-notice-2.timer").exists())    # no Veto notice for it
        self.assertTrue((units / "kirti-notice-1.timer").exists())
        stamp = datetime.fromisoformat(x["slot"]).strftime("%Y%m%d%H%M")
        _, _, code = self.run2("publish", "--timer", f"2-{stamp}")
        self.assertEqual((code, self.post(2)["state"]), (0, "scheduled"))
        note = self.notes.read_text().splitlines()[-1]
        self.assertIn("-u normal", note)
        self.assertIn("Time to post on X by hand", note)
        self.assertEqual(self.calls(), [])
        _, err, code = self.run2("publish", "2")
        self.assertEqual(code, 1)
        self.assertIn("post #2 on X by hand", err)
        self.assertIn("post on X by hand", self.run2("show", "2")[0])
        self.assertEqual(self.run2("mark-posted", "2")[2], 0)

    def test_two_processes_migrating_at_once_both_work(self):
        path = self.t / "race.db"
        con = sqlite3.connect(path)
        con.executescript(db.SCHEMA)   # a store from before every added column (user_version 0)
        con.execute("INSERT INTO posts(topic,site,state,text,created,updated) VALUES('a','x','posted','t','1','1')")
        con.commit()
        con.close()
        code = (f"import sys; sys.path.insert(0, {str(Path(cli.__file__).parent.parent)!r}); "
                f"from kirti import db; db.connect({str(path)!r}).close()")
        procs = [subprocess.Popen([sys.executable, "-c", code], stderr=subprocess.PIPE, text=True) for _ in range(6)]
        errs = [p.communicate()[1] for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 6, errs)
        con = db.connect(path)
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], db.VERSION)
        self.assertEqual(con.execute("SELECT story FROM posts").fetchone()[0], 1)
        con.close()

    def test_list_sorts_by_reach(self):
        con = db.connect()
        for topic, views in (("low", 5), ("high", 900), ("none", None)):
            pid = db.add_post(con, topic=topic, site="linkedin", text="t", state="posted", posted_at=db.now())
            if views is not None:
                db.update_post(con, pid, metrics=json.dumps({"views": views}))
        con.close()
        out = self.run2("list", "--sort", "reach")[0].splitlines()
        self.assertEqual([line.split()[-1] for line in out], ["high", "low", "none"])

    def test_list_search_matches_wildcards_as_themselves(self):
        con = db.connect()
        db.add_post(con, topic="100% done", site="x", text="t", state="draft")
        db.add_post(con, topic="1000 done", site="x", text="t", state="draft")
        db.add_post(con, topic="snake_case", site="x", text="t", state="draft")
        db.add_post(con, topic="snakeXcase", site="x", text="t", state="draft")
        con.close()
        self.assertEqual(len(self.run2("list", "100%")[0].splitlines()), 1)
        self.assertEqual(len(self.run2("list", "snake_")[0].splitlines()), 1)

    def test_more_errors_go_to_stderr(self):
        os.environ["KIRTI_NETWORK_TOML"] = str(self.t / "network.toml")
        self.old.setdefault("KIRTI_NETWORK_TOML", None)
        for argv in (("net-set", "nope", "1"), ("net-set", "linkedin_per_day", "lots"),
                     ("import", "--folder", str(self.t / "nowhere"), "--network", str(self.t / "n.csv"))):
            _, err, code = self.run2(*argv)
            self.assertEqual(code, 1, argv)
            self.assertTrue(err.startswith("kirti: "), (argv, err))


class Round3(Auto):
    """The daily run puts an idea off only for trouble of its own."""

    def put_off(self):
        con = db.connect()
        try:
            return [r[0] for r in con.execute("SELECT id FROM ideas WHERE not_before!='' ORDER BY id")]
        finally:
            con.close()

    def test_no_time_left_puts_nothing_off(self):
        a, b = self.idea("a", tool="one"), self.idea("b", tool="two")
        self.raises = {a: cli.NoTime("not enough time left in this run to write it")}
        out, err, code = self.run2("auto", "--no-track")
        self.assertEqual((self.tried, code, self.put_off()), ([a], 0, []))
        self.assertIn("wait for the next run", out)
        self.assertEqual(err, "")
        self.assertNotIn(b, self.tried)

    def test_claude_down_stops_after_one_and_puts_nothing_off(self):
        a, _b = self.idea("a", tool="one"), self.idea("b", tool="two")
        self.raises = {a: cli.ClaudeDown("claude couldn't start")}
        _, err, code = self.run2("auto", "--no-track")
        self.assertEqual((self.tried, code, self.put_off()), ([a], 1, []))
        self.assertIn("nothing was put off", err)

    def test_an_idea_another_run_is_writing_isnt_put_off(self):
        a, b = self.idea("a", tool="one"), self.idea("b", tool="two")
        con = db.connect()
        con.execute("UPDATE ideas SET state='writing' WHERE id=?", (a,))
        con.commit()
        con.close()
        self.raises = {a: WriteError(f"idea {a} is writing (another run is writing it)")}
        self.run2("auto", "--no-track")
        self.assertEqual((self.tried, self.put_off()), ([b], []))

    def test_the_ideas_own_trouble_still_puts_it_off(self):
        a, b = self.idea("a", tool="one"), self.idea("b", tool="two")
        self.broken = {a}
        self.run2("auto", "--no-track")
        self.assertEqual((self.tried, self.put_off()), ([a, b], [a]))

    def test_reach_reading_has_a_time_cap_inside_the_budget(self):
        seen = {}
        real = cli.tracker.track
        cli.tracker.track = lambda con, deadline=None, **k: seen.setdefault("cap", deadline) and {}
        try:
            self.run2("auto")
        finally:
            cli.tracker.track = real
        left = seen["cap"] - time.monotonic()
        self.assertTrue(cli.TRACK_BUDGET - 60 < left <= cli.TRACK_BUDGET, left)   # the time left, capped
        self.assertGreater(cli.AUTO_BUDGET, cli.writer.WORST_CASE + cli.TRACK_BUDGET)
        self.assertLess(cli.AUTO_BUDGET, cli.slots.AUTO_TIMEOUT_MIN * 60)

    def test_reach_is_read_after_writing_even_when_writing_fails(self):
        order = []
        real = cli.tracker.track
        cli.tracker.track = lambda con, deadline=None, **k: order.append("track") or {}
        a = self.idea("a", tool="one")
        self.raises = {a: cli.ClaudeDown("claude couldn't start")}
        try:
            _, _, code = self.run2("auto")
        finally:
            cli.tracker.track = real
        self.assertEqual((self.tried, order, code), ([a], ["track"], 1))

    def test_an_old_daily_unit_gets_the_longer_limit(self):
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        units.mkdir(parents=True)
        (units / "kirti-auto.service").write_text("[Service]\nExecStart=kirti auto\nTimeoutStartSec=30min\n")
        self.run2("status")
        self.assertIn(f"TimeoutStartSec={cli.slots.AUTO_TIMEOUT_MIN}min", (units / "kirti-auto.service").read_text())

    def test_a_browser_deadline_stops_calls(self):
        with sutra.Browser(deadline=time.monotonic() - 1) as b, \
                self.assertRaisesRegex(sutra.SutraError, "out of time"):
            b.call("tabs")


class Round3Units(Hard):
    def old_unit(self):
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        units.mkdir(parents=True, exist_ok=True)
        (units / "kirti-publish@.service").write_text("[Service]\nExecStart=kirti publish %i\n")
        return units

    def test_the_windows_publish_under_a_systemd_service_is_not_a_timer(self):
        self.old_unit()
        self.scheduled()
        self.scheduled()
        con = db.connect()
        db.update_post(con, 2, state="unsure")
        con.close()
        os.environ["INVOCATION_ID"] = "made-up"   # the Vyom daemon is a systemd user service
        self.old.setdefault("INVOCATION_ID", None)
        try:
            for argv, pid in ((("publish", "1", "--force"), 1), (("publish", "2", "--again"), 2)):
                self.old_unit()
                _, err, code = self.run2(*argv)
                self.assertEqual((code, self.post(pid)["state"]), (0, "posted"), err)
        finally:
            os.environ.pop("INVOCATION_ID")

    def test_only_a_bare_publish_in_a_publish_units_cgroup_is_a_legacy_timer(self):
        a = cli.argparse.Namespace(cmd="publish", id="7", force=False, dry_run=False, again=False, timer=False)
        real = Path.read_text

        def cgroup(text):
            def read(self, *k, **kw):
                return text if str(self) == "/proc/self/cgroup" else real(self, *k, **kw)
            return read
        try:
            Path.read_text = cgroup("0::/user.slice/user@1000.service/app.slice/kirti-publish@7.service\n")
            self.assertTrue(cli._legacy_publish_unit(a))
            Path.read_text = cgroup("0::/user.slice/user@1000.service/app.slice/vyom.service\n")
            self.assertFalse(cli._legacy_publish_unit(a))
            Path.read_text = cgroup("0::/user.slice/user@1000.service/app.slice/kirti-publish@7.service\n")
            self.assertFalse(cli._legacy_publish_unit(cli.argparse.Namespace(**{**vars(a), "force": True})))
        finally:
            Path.read_text = real

    def test_an_unwritable_units_folder_breaks_nothing_else(self):
        units = self.old_unit()
        units.chmod(0o500)
        try:
            _, err, code = self.run2("status")
            self.assertEqual((code, err), (0, ""))
            _, err, code = self.run2("add", "--site", "linkedin", "--topic", "t", "--text", "body")
            self.assertEqual(code, 1)
            self.assertIn("couldn't", err)
            self.assertNotIn("Traceback", err)
            self.assertEqual(self.post(1)["state"], "draft")
            self.assertIn("couldn't rewrite the timer units", self.run2("doctor")[0])
        finally:
            units.chmod(0o700)


# ── round 4

class Round4Outside(Hard):
    """A post scheduled outside Kīrti (LinkedIn's own scheduler) is never posted or moved by Kīrti."""

    def outside(self, scheduler="linkedin"):
        con = db.connect()
        slot = (datetime.now() + timedelta(days=3)).isoformat(timespec="minutes")
        pid = db.add_post(con, topic="ekatva-like", site="linkedin", text="One\nTwo", state="scheduled", slot=slot,
                          scheduler=scheduler)
        con.close()
        return pid

    def test_publish_and_move_refuse_it(self):
        self.outside()
        for argv in (("publish", "1", "--force"), ("publish", "1"), ("move", "1", "--at", "next"),
                     ("move", "1", "--at", "now"), ("move", "1", "--at", "draft")):
            _, err, code = self.run2(*argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("LinkedIn's own scheduler", err)
            self.assertIn("--take-over", err)
        p = self.post()
        self.assertEqual((p["state"], p["scheduler"]), ("scheduled", "linkedin"))
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.sysd.exists())

    def test_take_over_says_to_cancel_it_there_first(self):
        self.outside()
        _, err, code = self.run2("move", "1", "--at", "next", "--take-over")
        self.assertEqual(code, 0, err)
        self.assertIn("cancelled there", err)
        self.assertEqual(self.post()["scheduler"], "kirti")
        self.outside()
        _, err, code = self.run2("publish", "2", "--take-over", "--force")
        self.assertEqual((code, self.post(2)["state"]), (0, "posted"), err)
        self.assertIn("goes out twice", err)

    def test_skip_says_it_only_stops_tracking(self):
        self.outside()
        out, _, code = self.run2("skip", "1")
        self.assertEqual(code, 0)
        self.assertIn("still scheduled in LinkedIn's own scheduler: cancel it there", out)

    def test_mark_posted_takes_it(self):
        self.outside()
        self.assertEqual(self.run2("mark-posted", "1")[2], 0)
        self.assertEqual(self.post()["state"], "posted")

    def test_nothing_on_upgrade_or_a_timer_touches_it(self):
        self.outside()
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        units.mkdir(parents=True)
        (units / "kirti-publish@.service").write_text("[Service]\nExecStart=kirti publish %i\n")
        for argv in (("status",), ("auto", "--no-track"), ("publish", "--timer", "1"), ("list",)):
            self.run2(*argv)
        p = self.post()
        self.assertEqual((p["state"], p["scheduler"]), ("scheduled", "linkedin"))
        # The daily run may read LinkedIn's scheduled list (is it still there?), never presses or types anything.
        did = [s["do"] for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]]
        self.assertEqual([d for d in did if d not in ("wait", "scroll")], [])

    def test_the_window_offers_only_mark_posted(self):
        from kirti import model
        for sched in ("linkedin", "external"):
            v = {"state": "scheduled", "scheduler": sched, "site": "linkedin", "id": 1}
            self.assertEqual(model.version_actions(v), [("posted", "Mark posted", "Space m p", "primary")])
        x = {"state": "scheduled", "scheduler": "external", "site": "x", "id": 2}
        self.assertEqual([a[0] for a in model.story_actions([v, x])], ["posted"])


class Round4Auto(Auto):
    def test_an_idea_that_times_out_twice_is_put_off(self):
        a, b = self.idea("a", tool="one"), self.idea("b", tool="two")
        e = cli.writer.ClaudeTimeout("claude took longer than 15 min")
        e.full = True                                       # it had its whole time: it counts
        self.raises = {a: e}
        _, _, code = self.run2("auto", "--no-track")
        self.assertEqual((self.tried, code), ([a], 1))      # once: the run's bad luck, nothing put off
        con = db.connect()
        self.assertEqual(con.execute("SELECT not_before FROM ideas WHERE id=?", (a,)).fetchone()[0], "")
        con.execute("UPDATE events SET ts='2026-01-01T10:00:00' WHERE what='claude timed out'")   # yesterday's run
        con.commit()
        con.close()
        self.tried.clear()
        _, err, code = self.run2("auto", "--no-track")
        self.assertEqual((self.tried, code), ([a, b], 0))   # twice: its own trouble, put off, the next written
        self.assertIn("timed out on it twice", err)

    def test_claude_can_t_start_is_still_the_runs_fault(self):
        self.assertFalse(issubclass(cli.writer.ClaudeDown, cli.writer.ClaudeTimeout))
        a = self.idea("a", tool="one")
        self.raises = {a: cli.writer.ClaudeDown("claude couldn't start")}
        for _ in range(3):
            self.run2("auto", "--no-track")
        con = db.connect()
        self.assertEqual(con.execute("SELECT not_before FROM ideas WHERE id=?", (a,)).fetchone()[0], "")
        con.close()

    def test_three_quiet_runs_in_a_row_are_told(self):
        a = self.idea("a", tool="one")
        self.raises = {a: cli.writer.ClaudeDown("not signed in")}
        for n in range(3):
            self.run2("auto", "--no-track")
            told = self.notes.exists() and "hasn't written a post in 3 daily runs" in self.notes.read_text()
            self.assertEqual(told, n == 2, n)
        line = self.notes.read_text().splitlines()[-1]
        self.assertIn("-u normal", line)

    # fixer B, tester round: timeouts count only with claude's whole time, once a day, reset by restore
    def test_a_timeout_with_leftover_time_or_twice_a_day_doesnt_count(self):
        a = self.idea("a", tool="one")
        short = cli.writer.ClaudeTimeout("claude took longer than 3 min")   # full stays False: the run's leftovers
        self.raises = {a: short}
        self.run2("auto", "--no-track")
        con = db.connect()
        self.assertEqual(cli._timeouts(con, a), 0)
        full = cli.writer.ClaudeTimeout("claude took longer than 12 min")
        full.full = True
        self.assertEqual(cli._count_timeout(con, a, full), 1)
        self.assertEqual(cli._count_timeout(con, a, full), 1)            # the same day: once
        con.execute("UPDATE events SET ts='2026-01-01T10:00:00' WHERE what='claude timed out'")
        con.commit()
        db.event(con, "idea", a, "restore")
        con.commit()
        self.assertEqual(cli._count_timeout(con, a, full), 1)            # restore started the count again
        db.event(con, "idea", a, "put off")
        con.commit()
        self.assertEqual(cli._timeouts(con, a), 0)                       # by id: the put-off's own second too
        con.close()

    def test_a_long_quiet_streak_is_counted_in_full(self):
        con = db.connect()
        for _ in range(31):
            db.event(con, "run", "auto", "auto wrote nothing")
        con.commit()
        cli._note_run(con, False)            # the 32nd: not a multiple of 3, so nothing is said
        self.assertFalse(self.notes.exists() and "hasn't written" in self.notes.read_text())
        cli._note_run(con, False)            # the 33rd
        self.assertIn("hasn't written a post in 33 daily runs", self.notes.read_text())
        con.close()


class Round4Misc(Hard):
    def test_a_reading_cut_short_still_closes_its_tab(self):
        with sutra.Browser(deadline=time.monotonic() + 600) as b:
            b.open("https://example.org/")
            b.deadline = time.monotonic() + sutra.CLOSE_MARGIN - 1   # the cap is near
            with self.assertRaisesRegex(sutra.SutraError, "out of time"):
                b.call("tabs")
            b.deadline = time.monotonic() - 5                        # and passed
        self.assertEqual(self.calls()[-1]["tool"], "tab_close")

    def test_a_slow_call_cut_off_by_the_cap_still_closes_its_tab(self):   # fixer B, tester round
        os.environ["FAKE_SLOW"] = "find:2"
        with sutra.Browser(deadline=time.monotonic() + 600) as b:
            b.open("https://example.org/")
            b.deadline = time.monotonic() + sutra.CLOSE_MARGIN + 0.5      # the cap ends the find, not its timeout
            with self.assertRaisesRegex(sutra.SutraError, "out of time"):
                b.call("find", {"query": "Start a post"})
            self.assertFalse(b._broken)
        self.assertEqual(self.calls()[-1]["tool"], "tab_close")

    def test_an_unwritable_units_folder_fails_skip_cleanly(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "body", "--at", "next")
        self.run_cli("add", "--site", "x", "--topic", "u", "--text", "body", "--at", "next")
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        units.chmod(0o500)
        try:
            _, err, code = self.run2("skip", "1")
            self.assertEqual(code, 1)
            self.assertIn("couldn't remove the timer", err)
            self.assertNotIn("Traceback", err)
            self.assertEqual(self.post()["state"], "skipped")
            _, err, code = self.run2("move", "2", "--at", "draft")
            self.assertEqual(code, 1)
            self.assertNotIn("Traceback", err)
        finally:
            units.chmod(0o700)


# ── tester round

class TesterRound(Hard):
    def add(self, at="next", site="linkedin", text="A made-up post."):
        self.run_cli("add", "--site", site, "--topic", "made-up", "--text", text, "--at", at)

    def test_edit_keeps_the_slot_and_logs_it(self):
        self.add()
        slot = self.post()["slot"]
        sysd = self.sysd.read_text()
        _, err, code = self.run2("edit", "1", "--text", "A better made-up post.", "--topic", "made-up 2")
        self.assertEqual(code, 0, err)
        p = self.post()
        self.assertEqual((p["text"], p["topic"], p["state"], p["slot"]), ("A better made-up post.", "made-up 2",
                                                                          "scheduled", slot))
        self.assertEqual(self.sysd.read_text(), sysd)       # its timer is untouched
        con = db.connect()
        self.assertTrue(con.execute("SELECT 1 FROM events WHERE ref='1' AND what='edited'").fetchone())
        con.close()

    def test_edit_reads_stdin_and_edits_both(self):
        self.run_cli("add", "--topic", "made-up", "--text", "Long made-up.", "--x-text", "Short made-up.", "--at", "draft")
        real = sys.stdin
        sys.stdin = io.StringIO("Same made-up text.\n")
        try:
            _, err, code = self.run2("edit", "1", "--text", "-", "--both")
        finally:
            sys.stdin = real
        self.assertEqual(code, 0, err)
        self.assertEqual([self.post(i)["text"] for i in (1, 2)], ["Same made-up text."] * 2)

    def test_edit_holds_a_private_word_unless_forced(self):
        self.add()
        _, err, code = self.run2("edit", "1", "--text", "We built it at Nowhere Widgets Ltd.")
        self.assertEqual((code, self.post()["state"]), (1, "held"))
        self.assertNotIn("Nowhere", err)
        self.assertIn("disable --now kirti-publish-1.timer", self.sysd.read_text())
        _, err, code = self.run2("edit", "1", "--text", "We built it at Nowhere Widgets Ltd.", "--force")
        self.assertEqual(code, 0, err)

    def test_edit_refuses_what_it_cant_change(self):
        self.add()
        self.run2("mark-posted", "1")
        self.assertIn("already posted", self.run2("edit", "1", "--text", "x")[1])
        self.add()
        self.assertIn("--text", self.run2("edit", "2")[1])
        self.assertEqual(self.run2("edit", "2", "--text", "  ")[2], 1)
        self.assertEqual(self.run2("edit", "9", "--text", "x")[2], 1)
        self.add(site="x")
        self.assertIn("the limit is 280", self.run2("edit", "3", "--text", "x " * 200)[1])
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="t", state="scheduled", slot="2026-12-30T09:00",
                    scheduler="linkedin")
        con.close()
        self.assertIn("edit it there", self.run2("edit", "4", "--text", "x")[1])

    def test_off_holds_and_says_how_many_are_paused(self):
        self.add()
        out, _, _ = self.run2("set", "auto_level", "off")
        self.assertIn("1 scheduled post(s) paused", out)
        stamp = datetime.fromisoformat(self.post()["slot"]).strftime("%Y%m%d%H%M")
        out, _, code = self.run2("publish", "--timer", f"1-{stamp}")
        self.assertEqual((code, self.post()["state"]), (0, "held"))
        self.assertIn("Kīrti is off: #1 wasn't posted", self.notes.read_text())
        self.assertIn("-u normal", self.notes.read_text().splitlines()[-1])

    def test_leaving_veto_takes_the_notices_down(self):
        self.add(LATER)
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        self.assertTrue((units / "kirti-notice-1.timer").exists())
        self.run2("set", "auto_level", "full")
        self.assertFalse((units / "kirti-notice-1.timer").exists())
        self.assertTrue((units / "kirti-publish-1.timer").exists())
        self.run2("set", "auto_level", "veto")
        self.assertTrue((units / "kirti-notice-1.timer").exists())

    def test_set_with_no_key_lists_them_all(self):
        out = self.run2("set")[0]
        self.assertIn("auto_level", out)
        self.assertIn("slot.linkedin", out)
        self.assertIn("10:00", out)

    def test_track_says_x_needs_a_handle(self):
        con = db.connect()
        db.add_post(con, topic="t", site="x", text="Made-up words no page shows", state="posted", posted_at=db.now())
        con.close()
        out = self.run2("track")[0]
        self.assertIn("no x_handle", out)
        self.assertIn("Looked for 1 posted version", out)

    def test_a_damaged_store_is_said_not_a_traceback(self):
        path = db.paths.db_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not a database, made up" * 100)
        _, err, code = self.run2("status")
        self.assertEqual(code, 1)
        self.assertIn("is damaged", err)

    def test_list_marks_posts_in_linkedins_scheduler(self):
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="t", state="scheduled", slot="2026-12-30T09:00",
                    scheduler="linkedin")
        con.close()
        self.assertIn("(in LinkedIn's scheduler)", self.run2("list")[0])
        _, err, _ = self.run2("publish", "1", "--dry-run")
        self.assertIn("LinkedIn's own scheduler", err)


# ── round 6

class Round6(Hard):
    def add(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "Old made-up text.", "--at", "next")

    def units(self):
        return Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"

    def test_a_failing_notice_rearm_never_takes_the_publish_timer(self):
        self.add()
        (self.t / "systemctl").write_text(f"#!/bin/sh\necho \"$@\" >> {self.sysd}\n"
                                          "case \"$*\" in *enable*) echo nope >&2; exit 1;; esac\n")
        before = self.sysd.read_text()
        _, err, code = self.run2("set", "notice_hours", "6")
        self.assertEqual(code, 1)
        self.assertIn("still goes out at its slot", err)
        self.assertEqual(self.post()["state"], "scheduled")
        self.assertTrue((self.units() / "kirti-publish-1.timer").exists())
        self.assertNotIn("kirti-publish-1.timer", self.sysd.read_text()[len(before):])

    def test_a_post_whose_timer_is_gone_is_held_on_rearm(self):
        self.add()
        (self.units() / "kirti-publish-1.timer").unlink()
        _, err, code = self.run2("set", "auto_level", "full")
        self.assertEqual((code, self.post()["state"]), (1, "held"))
        self.assertIn("publish timer is gone", err)

    def test_an_edit_during_a_slow_publish_posts_the_new_text(self):
        self.add()
        env = {**os.environ, "PYTHONPATH": str(Path(cli.__file__).parent.parent)}
        real, edited = cli._privacy_hits, []

        def slow(p):   # another process edits the post after this run read it, before it claims it
            if not edited:
                edited.append(subprocess.run([sys.executable, str(Path(cli.__file__).parent.parent / "bin" / "kirti"),
                                              "edit", "1", "--text", "New made-up text."], env=env,
                                             capture_output=True, text=True, check=False))
            return real(p)
        cli._privacy_hits = slow
        try:
            out, err, code = self.run2("publish", "1", "--force")
        finally:
            cli._privacy_hits = real
        self.assertEqual(edited[0].returncode, 0, edited[0].stderr)
        self.assertEqual(code, 0, err)
        self.assertIn("reading it again", out)
        typed = [s["value"] for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"] if s["do"] == "type"]
        self.assertEqual(typed, ["New made-up text."])
        p = self.post()
        self.assertEqual((p["state"], p["text"]), ("posted", "New made-up text."))

    def test_an_edit_never_lands_under_a_claimed_post(self):
        self.add()
        real = cli.writer.privacy_problems

        def claimed_meanwhile(draft, generic=False):   # a publish run claims it while the edit is checked
            other = sqlite3.connect(db.paths.db_path())
            other.execute("UPDATE posts SET state='posting' WHERE id=1")
            other.commit()
            other.close()
            return []
        cli.writer.privacy_problems = claimed_meanwhile
        try:
            _, err, code = self.run2("edit", "1", "--text", "New made-up text.")
        finally:
            cli.writer.privacy_problems = real
        self.assertEqual(code, 1)
        self.assertIn("became posting meanwhile", err)
        self.assertEqual(self.post()["text"], "Old made-up text.")

    def test_edit_from_a_closed_or_bad_stdin_is_said(self):
        self.add()
        real = sys.stdin
        try:
            for stdin, says in ((None, "couldn't read the text from stdin"),
                                (io.TextIOWrapper(io.BytesIO(b"\xff\xfe made up"), encoding="utf-8"), "isn't UTF-8")):
                sys.stdin = stdin
                _, err, code = self.run2("edit", "1", "--text", "-")
                self.assertEqual(code, 1)
                self.assertIn(says, err)
                self.assertNotIn("Traceback", err)
        finally:
            sys.stdin = real

    def test_an_unreadable_private_list_says_so(self):
        con = db.connect()
        db.add_post(con, topic="made-up", site="linkedin", text="A made-up post.", state="scheduled",
                    slot=(datetime.now() + timedelta(days=2)).isoformat(timespec="minutes"), scheduler="kirti")
        con.close()
        priv = self.t / "config" / "kirti" / "private.txt"
        priv.chmod(0)
        try:
            _, _, code = self.run2("publish", "1", "--force")
        finally:
            priv.chmod(0o600)
        self.assertEqual((code, self.post()["state"]), (1, "held"))
        self.assertIn("Kīrti can't read your private list: #1 held", self.notes.read_text())
        self.assertNotIn("names something private", self.notes.read_text())


# ── round 7

class Round7(Hard):
    def test_an_edit_storm_holds_the_post_instead_of_skipping_it(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "made-up", "--text", "Made-up text 0.", "--at", "next")
        real, n = cli._privacy_hits, [0]

        def storm(p):   # every read is followed by another edit, before the claim
            n[0] += 1
            other = sqlite3.connect(db.paths.db_path())
            other.execute("UPDATE posts SET text=? WHERE id=1", (f"Made-up text {n[0]}.",))
            other.commit()
            other.close()
            return real(p)
        cli._privacy_hits = storm
        try:
            _, err, code = self.run2("publish", "1", "--force")
        finally:
            cli._privacy_hits = real
        self.assertEqual(code, 1)
        self.assertIn("edited too often", err)
        p = self.post()
        self.assertEqual(p["state"], "held")
        self.assertIn("kirti approve", p["held_reason"])
        self.assertIn("Kīrti didn't post #1", self.notes.read_text())
        self.assertEqual(self.calls(), [])

    def test_net_run_stopped_leaves_no_config_copy(self):
        tmp = self.t / "tmp"
        tmp.mkdir()
        skill = self.t / "skill"
        (skill / "scripts").mkdir(parents=True)
        seen = self.t / "seen"
        (skill / "scripts" / "net.py").write_text(
            f"import sys, time\nopen({str(seen)!r}, 'w').write(sys.argv[2])\ntime.sleep(30)\n")
        env = {**os.environ, "PYTHONPATH": str(Path(cli.__file__).parent.parent), "TMPDIR": str(tmp),
               "KIRTI_NETWORK_DIR": str(self.t / "net"), "KIRTI_NETWORK_SKILL": str(skill),
               "KIRTI_NETWORK_TOML": str(self.t / "none.toml"), "KIRTI_NO_REAL_LEDGER": "1"}
        p = subprocess.Popen([sys.executable, str(Path(cli.__file__).parent.parent / "bin" / "kirti"), "net-run",
                              "status"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if seen.exists() and seen.read_text():
                    break
                time.sleep(0.1)
            copy = Path(seen.read_text())
            self.assertTrue(copy.exists())
            p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(timeout=10), 143)
        finally:
            p.kill()
        self.assertFalse(copy.exists())
        self.assertEqual(list(tmp.iterdir()), [])

    def test_a_reused_pid_is_never_signalled(self):
        other = subprocess.Popen(["sleep", "30"], start_new_session=True)   # someone else's group

        class Reaped:   # claude, reaped, its pid now the other group's leader
            pid = other.pid

            def poll(self):
                return 0
        try:
            cli._kill_group(Reaped())
            time.sleep(0.2)
            self.assertIsNone(other.poll(), "an unrelated process group was signalled")
        finally:
            other.kill()
            other.wait()

    def test_what_claude_left_behind_is_still_stopped(self):
        p = subprocess.Popen(["sh", "-c", "sleep 30 & exit 0"], start_new_session=True)
        p.wait()
        cli._kill_group(p)
        with self.assertRaises(ProcessLookupError):
            for _ in range(50):
                os.killpg(p.pid, 0)
                time.sleep(0.1)


# ── tester round 2

class TesterRound2A(Hard):
    def test_a_timer_that_ran_but_couldnt_post_is_held_later(self):
        con = db.connect()
        past = (datetime.now() - timedelta(hours=5)).replace(second=0, microsecond=0)
        a = db.add_post(con, topic="made-up", site="linkedin", text="t", state="scheduled",
                        slot=past.isoformat(timespec="minutes"), scheduler="kirti")
        b = db.add_post(con, topic="slept through", site="linkedin", text="t", state="scheduled",
                        slot=past.isoformat(timespec="minutes"), scheduler="kirti")
        con.close()
        real, sleep = cli.publish, time.sleep

        def busy(*x, **k):
            raise sqlite3.OperationalError("database is locked")
        cli.publish = busy
        cli.time.sleep = lambda s: None
        try:
            self.run2("publish", "--timer", f"{a}-{slots.stamp(past)}")   # a's timer ran; the store was busy
        finally:
            cli.publish, cli.time.sleep = real, sleep
        self.run2("status")                       # its run may still be going: nothing held yet
        self.assertEqual(self.post(a)["state"], "scheduled")
        mark = cli._timers_dir() / f"{a}-{slots.stamp(past)}"
        old = time.time() - 600
        os.utime(mark, (old, old))
        self.run2("status")
        self.assertEqual((self.post(a)["state"], self.post(b)["state"]), ("held", "scheduled"))
        self.assertIn(f"Kīrti didn't post #{a}", self.notes.read_text())
        self.assertIn("critical", self.notes.read_text())
        self.assertFalse(mark.exists())

    def test_a_timer_retries_a_busy_store_before_it_gives_up(self):
        tries = []
        real, sleep = cli.publish, time.sleep

        def busy(*a, **k):
            tries.append(1)
            raise sqlite3.OperationalError("database is locked")
        cli.publish = busy
        cli.time.sleep = lambda s: None
        try:
            _, _, code = self.run2("publish", "--timer", "1-202612300900")
        finally:
            cli.publish, cli.time.sleep = real, sleep
        self.assertEqual((len(tries), code), (cli.TIMER_TRIES, 1))
        self.assertIn("Kīrti couldn't post #1: its store is busy", self.notes.read_text())

    def test_outreach_hands_claude_the_lock_and_its_end(self):
        seen = {}
        real = subprocess.Popen

        class Done:
            pid, returncode = 999999, 0

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

        def popen(cmd, **k):
            seen.update(k)
            return Done()
        cli.subprocess.Popen = popen
        try:
            cli._run_outreach_claude(["claude"], str(self.t), lock_fd=7)
        finally:
            cli.subprocess.Popen = real
        self.assertEqual(seen["pass_fds"], (7,))
        self.assertTrue(callable(seen["preexec_fn"]))

    def test_ideas_are_found_by_what_their_cards_show(self):
        con = db.connect()
        con.execute("INSERT INTO ideas(title,kind,tool,score,state,created) VALUES('narada v0.15.0','release',"
                    "'narada',86,'waiting','2026-12-01T10:00:00')")
        con.commit()
        con.close()
        self.assertIn("narada v0.15.0", self.run2("ideas", "release", "narada")[0])

    def test_a_topic_is_the_whole_storys(self):
        self.run_cli("add", "--topic", "made-up", "--text", "Long made-up.", "--x-text", "Short made-up.", "--at", "draft")
        self.run2("mark-posted", "2")
        out, err, code = self.run2("edit", "1", "--topic", "made-up, renamed")
        self.assertEqual(code, 0, err)
        self.assertIn("whole story", out)
        self.assertEqual({self.post(i)["topic"] for i in (1, 2)}, {"made-up, renamed"})
        self.assertEqual(self.post(2)["state"], "posted")

    def test_off_names_posts_in_linkedins_scheduler(self):
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="t", state="scheduled", slot="2026-12-30T09:00",
                    scheduler="linkedin")
        con.close()
        self.assertIn("1 post(s) in LinkedIn's own scheduler still go out there", self.run2("set", "auto_level", "off")[0])

    def test_doctor_says_an_unreadable_list_once(self):
        priv = self.t / "config" / "kirti" / "private.txt"
        priv.chmod(0)
        try:
            out = self.run2("doctor")[0]
        finally:
            priv.chmod(0o600)
        self.assertIn("can't read", out)
        self.assertNotIn("no private patterns found", out)


# ── round 10

class Round10(Hard):
    def test_a_lock_held_by_a_leftover_names_it(self):
        lock = db.paths.data_dir() / "outreach.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("12345 10:30")
        code = (f"import fcntl, time; f = open({str(lock)!r}, 'a'); fcntl.flock(f, fcntl.LOCK_EX); "
                "print('ok', flush=True); time.sleep(30)")
        left = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
        try:
            left.stdout.readline()
            _, err, rc = self.run2("outreach")
        finally:
            left.kill()
            left.wait()
        self.assertEqual(rc, 1)
        self.assertIn("already going (started 10:30)", err)
        self.assertIn(f"held by pid {left.pid}", err)

    def test_model_and_cli_import_each_other_cleanly(self):
        r = subprocess.run([sys.executable, "-c", "import kirti.model, kirti.cli; print(kirti.cli.short('narada v0.15.0'))"],
                           cwd=str(Path(cli.__file__).parent.parent), capture_output=True, text=True, check=False)
        self.assertEqual(r.stdout.strip(), "Release: narada v0.15.0", r.stderr)

    def test_busy_seconds_come_from_the_environment(self):
        os.environ["KIRTI_BUSY_SECONDS"] = "0.5"
        self.old.setdefault("KIRTI_BUSY_SECONDS", None)
        self.assertEqual(db.busy_seconds(), 0.5)
        os.environ["KIRTI_BUSY_SECONDS"] = "nonsense"
        self.assertEqual(db.busy_seconds(), 10.0)


if __name__ == "__main__":
    import unittest
    unittest.main()
