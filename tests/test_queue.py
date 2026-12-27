"""Kīrti behind sutradhar's queue (the `queue` setting): what `kirti publish` leaves and answers for every way
it can end, what the timers queue, the safety net, and that with the switch off nothing changed. The real
publish() against the fakes; the queue is tests/fake_sutradhar.py's `job`."""
import io
import json
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_hardening_a import Hard

from kirti import blog, cli, db, publish, slots
from kirti.sutra import Stopped, SutraError

FAKES = ("FAKE_QUEUE", "FAKE_FAIL", "FAKE_AFTER_POST", "FAKE_LI_SILENT", "FAKE_LI_ACTIVITY", "FAKE_X_STUCK")


class Queue(Hard):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in FAKES])
        self.units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"

    def on(self):
        self.assertEqual(self.run2("set", "queue", "on"), ("queue = on\n", "", 0))

    def due(self, ago=5, site="linkedin", text="One\nTwo", **kw):
        """A post of Kīrti's whose slot was `ago` minutes ago: (id, its reference ID-SLOT)."""
        con = db.connect()
        slot = (datetime.now() - timedelta(minutes=ago)).replace(second=0, microsecond=0)
        pid = db.add_post(con, topic="made up", site=site, text=text, state=kw.pop("state", "scheduled"),
                          slot=slot.isoformat(timespec="minutes"), scheduler=kw.pop("scheduler", "kirti"))
        if kw:
            self.set(pid, **kw)
        return pid, f"{pid}-{slots.stamp(slot)}"

    def set(self, pid, **cols):
        con = db.connect()
        con.execute(f"UPDATE posts SET {', '.join(k + '=?' for k in cols)} WHERE id=?", (*cols.values(), pid))
        con.commit()

    def setting(self, key, value):
        db.set_setting(db.connect(), key, value)

    def jobs(self):
        f = Path(f"{self.log}.jobs")
        return json.loads(f.read_text()) if f.exists() else {}

    def job_state(self, jid, state):
        jobs = self.jobs()
        jobs[jid]["state"] = state
        Path(f"{self.log}.jobs").write_text(json.dumps(jobs))

    def told(self):
        return self.notes.read_text() if self.notes.exists() else ""

    def publish(self, ref):
        """What the job runs; its exit code."""
        return self.run2("publish", "--timer", ref)[2]

    def job_process(self, ref, **env):
        """The job as its own process, as the queue runs it."""
        return subprocess.Popen([sys.executable, str(Path(cli.__file__).parent.parent / "bin" / "kirti"), "publish", "--timer", ref],
                                env={**os.environ, **env}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait_for(self, pid, tool):
        for _ in range(200):
            if self.post(pid)["state"] == "posting" and any(c["tool"] == tool for c in self.calls()):
                return
            cli.time.sleep(0.05)
        self.fail(f"the job never got to {tool}")

    def is_as_it_was(self, pid, slot, state="scheduled"):
        p = self.post(pid)
        self.assertEqual((p["state"], p["slot"], p["scheduler"], p["clicked_at"]), (state, slot, "kirti", ""))

    def clicks(self):
        return [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                if s["do"] == "click" and (s.get("ref") == "e6" or "data-kirti-send" in s.get("selector", ""))]


class Table(Queue):
    """Every row of the plan's table: how it ends, what the post becomes, the exit code."""

    def setUp(self):
        super().setUp()
        self.on()

    def test_posted_is_0_and_again_is_nothing_to_do(self):
        for site in ("linkedin", "x"):
            pid, ref = self.due(site=site)
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))
        self.assertEqual(len(self.clicks()), 2)

    def test_nothing_to_do_is_0_and_changes_nothing(self):
        for cols in ({"state": "skipped"}, {"state": "held"}, {"state": "draft"}, {"state": "unsure"},
                     {"slot": "2030-01-01T10:00"}, {"scheduler": "linkedin"}, {"scheduler": "external"}):
            pid, ref = self.due()
            self.set(pid, **cols)
            before = dict(self.post(pid))
            self.assertEqual(self.publish(ref), 0, cols)
            self.assertEqual(dict(self.post(pid)), before)
        self.assertEqual(self.calls(), [])

    def test_a_stale_disarm_after_posting_is_still_0(self):
        pid, ref = self.due()
        with mock.patch.object(cli, "_disarm", return_value=False):
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))

    def test_x_by_hand_is_told_and_0(self):
        os.environ["KIRTI_X_ENABLED"] = "0"
        pid, ref = self.due(site="x")
        self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "scheduled"))
        self.assertIn("Time to post on X by hand", self.told())

    def test_another_run_has_it_is_75_and_untouched(self):
        pid, ref = self.due()
        self.set(pid, state="posting", run_pid=os.getpid(), run_start=cli._pid_start(os.getpid()))
        before = dict(self.post(pid))
        with mock.patch.object(cli, "_run_alive", return_value=True):
            self.assertEqual(self.publish(ref), 75)
        self.assertEqual((dict(self.post(pid)), self.calls()), (before, []))

    def test_another_run_takes_it_first_is_75(self):
        pid, ref = self.due()

        def meanwhile(con, story):
            self.set(pid, state="posting", run_pid=12345, run_start="7")
        with mock.patch.object(cli.blog, "ensure_live", meanwhile):
            self.assertEqual(self.publish(ref), 75)
        self.assertEqual((self.post(pid)["run_pid"], self.calls()), (12345, []))

    def test_a_claim_lost_before_the_click_is_75_and_the_other_runs(self):
        pid, ref = self.due()

        def taken_over(b, text, image="", dry_run=False, before_click=None):
            self.set(pid, run_pid=12345, run_start="7")
            before_click()
        with mock.patch.dict(publish.SITES, linkedin=taken_over):
            self.assertEqual(self.publish(ref), 75)
        p = self.post(pid)
        self.assertEqual((p["state"], p["run_pid"], p["clicked_at"]), ("posting", 12345, ""))

    def test_a_claim_lost_and_then_an_error_leaves_the_other_runs_click_alone(self):
        pid, ref = self.due()

        def taken_over(b, text, image="", dry_run=False, before_click=None):
            self.set(pid, run_pid=12345, run_start="7", clicked_at=db.now())   # the other one clicked already
            raise SutraError("a slow page")
        with mock.patch.dict(publish.SITES, linkedin=taken_over):
            self.assertEqual(self.publish(ref), 75)
        p = self.post(pid)
        self.assertEqual((p["state"], p["run_pid"], bool(p["clicked_at"])), ("posting", 12345, True))

    def test_any_end_before_the_click_leaves_it_as_it_was_and_75(self):
        def ends(e):
            def site(b, text, **kw):
                raise e
            return mock.patch.dict(publish.SITES, linkedin=site)
        for name, end in {
            "no browser": mock.patch("kirti.sutra.ensure_browser", side_effect=SutraError("no browser connected")),
            "slow page": ends(SutraError("sutradhar didn't answer")),
            "the page changed": ends(publish.PublishError("no Post button")),
            "Stop before the click": ends(Stopped("the user pressed Stop in sutradhar")),
            "SIGTERM": ends(cli.Terminated()),
            "an unexpected error": ends(ValueError("a bug")),
            "store busy at the click": ends(sqlite3.OperationalError("database is locked")),
            "blog not live": mock.patch.object(cli.blog, "ensure_live", side_effect=blog.BlogError("it didn't answer")),
            "an error before the claim": mock.patch.object(cli.blog, "ensure_live", side_effect=ValueError("a bug")),
        }.items():
            with self.subTest(name):
                pid, ref = self.due()
                slot = self.post(pid)["slot"]
                with end:
                    self.assertEqual(self.publish(ref), 75)
                self.is_as_it_was(pid, slot)
                self.assertEqual(self.told(), "")          # the queue tries again: nothing to tell yet
                self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))
        self.assertNotIn("enable --now kirti-publish", self.sysd.read_text())   # Kīrti's own retries stay out of it
        # No mark either: with the switch off again, sweep_missed would hold a post the queue is still trying.
        self.assertFalse(cli._timers_dir().exists())

    def test_a_busy_store_is_75_and_said_to_nobody(self):
        os.environ["KIRTI_BUSY_SECONDS"] = "0.1"
        self.addCleanup(os.environ.pop, "KIRTI_BUSY_SECONDS", None)
        pid, ref = self.due()
        slot = self.post(pid)["slot"]
        other = sqlite3.connect(cli.paths.db_path())
        self.addCleanup(other.close)
        other.execute("BEGIN IMMEDIATE")          # another program writes to it, for real
        with mock.patch.object(cli.time, "sleep"):
            self.assertEqual(self.publish(ref), 75)
        other.rollback()
        self.is_as_it_was(pid, slot)
        self.assertEqual((self.told(), self.calls()), ("", []))
        self.assertEqual(self.publish(ref), 0)

    def test_a_real_sigterm_before_the_click_gives_it_back_and_a_kill_is_recovered(self):
        for sig, code in ((signal.SIGTERM, 75), (signal.SIGKILL, -signal.SIGKILL)):
            pid, ref = self.due()
            slot = self.post(pid)["slot"]
            p = self.job_process(ref, FAKE_SLOW="find:4")
            self.wait_for(pid, "find")
            p.send_signal(sig)
            self.assertEqual(p.wait(20), code)
            if sig == signal.SIGKILL:
                self.assertEqual(self.post(pid)["state"], "posting")
            self.assertEqual((self.publish(ref), self.post(pid)["state"], self.post(pid)["slot"]), (0, "posted", slot))
            self.log.unlink()
        self.assertEqual(self.told(), "")

    def test_a_run_that_died_gives_back_what_it_had(self):
        for had, state, clicked in (("scheduled", "scheduled", ""), ("", "scheduled", ""), ("failed", "failed", ""),
                                    ("unsure 2026-12-20T10:00:00", "unsure", "2026-12-20T10:00:00")):
            pid, _ = self.due(state="posting", run_pid=1, run_start="1", had=had)
            slot = self.post(pid)["slot"]
            self.run2("status")
            p = self.post(pid)
            self.assertEqual((p["state"], p["clicked_at"], p["slot"]), (state, clicked, slot), had)
        pid, ref = self.due(state="posting", run_pid=1, run_start="1", had="scheduled", clicked_at=db.now())
        self.assertEqual((self.publish(ref), self.post(pid)["state"], self.calls()), (0, "unsure", []))
        self.assertIn("may have posted", self.told())

    def test_the_claim_stores_what_the_post_was(self):
        self.setting("queue", "off")
        pid, _ = self.due(state="unsure", clicked_at="2026-12-20T10:00:00")
        seen = []

        def look(b, text, **kw):
            seen.append((self.post(pid)["had"], self.post(pid)["clicked_at"]))
            raise SutraError("x")
        with mock.patch.dict(publish.SITES, linkedin=look):
            self.run2("publish", str(pid), "--again")
        self.assertEqual(seen, [("unsure 2026-12-20T10:00:00", "")])

    def test_any_error_after_the_click_is_unsure_told_0_and_never_clicked_again(self):
        def ends(e):
            def site(b, text, image="", dry_run=False, before_click=None):
                before_click()
                raise e
            return mock.patch.dict(publish.SITES, linkedin=site)
        for name, end in {"an answer lost": mock.patch.dict(os.environ, FAKE_AFTER_POST="fail"),
                          "sutradhar died": mock.patch.dict(os.environ, FAKE_AFTER_POST="die"),
                          "click: FAILED": mock.patch.dict(os.environ, FAKE_POST_FAILED="1"),
                          "no proof": mock.patch.dict(os.environ, FAKE_LI_SILENT="1"),
                          "SIGTERM": ends(cli.Terminated()), "a bug": ends(ValueError("a bug"))}.items():
            with self.subTest(name):
                pid, ref = self.due()
                with end:
                    self.assertEqual(self.publish(ref), 0)
                self.assertEqual(self.post(pid)["state"], "unsure")
                self.assertIn(f"may have posted #{pid}", self.told())
                n = len(self.clicks())
                self.assertEqual((self.publish(ref), self.run2("enqueue", "--due")[2]), (0, 0))
                self.assertEqual((len(self.clicks()), self.post(pid)["state"], self.jobs()), (n, "unsure", {}))

    def test_an_end_that_cant_be_stored_is_75_then_found_and_told(self):
        pid, ref = self.due()
        with mock.patch.dict(os.environ, FAKE_AFTER_POST="fail"), \
                mock.patch.object(cli.db, "update_post", side_effect=sqlite3.OperationalError("disk full")):
            self.assertEqual(self.publish(ref), 75)
        with mock.patch.object(cli, "_run_alive", return_value=False):   # that run is gone (here it was this process)
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "unsure"))
        self.assertEqual(len(self.clicks()), 1)
        self.assertIn("may have posted", self.told())

    def test_the_click_refused_is_held_and_told(self):
        for site in ("linkedin", "x"):
            for gate in ("denied", "stopped", "handoff-declined", "timeout"):   # denied: also a site rule's answer
                pid, ref = self.due(site=site)
                with mock.patch.dict(os.environ, FAKE_POST_GATE=gate):
                    self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "held"), gate)
                self.assertIn(f"didn't post #{pid}", self.told())
                self.assertEqual(self.publish(ref), 0)

    def test_private_words_hold_it_and_tell(self):
        pid, ref = self.due(text="For Nowhere Widgets Ltd")
        self.assertEqual((self.publish(ref), self.post(pid)["state"], self.calls()), (0, "held", []))
        self.assertIn("Kīrti held a post", self.told())
        pid, ref = self.due()
        with mock.patch.object(cli.blog, "ensure_live", side_effect=blog.BlogPrivate("it names something private")):
            self.assertEqual((self.publish(ref), self.post(pid)["state"], self.calls()), (0, "held", []))
        self.assertIn(f"didn't post #{pid}", self.told())

    def test_a_private_blog_post_is_told_apart_from_one_that_isnt_live(self):
        con = db.connect()
        pid, ref = self.due()
        repo = self.t / "blog"
        (repo / "scripts").mkdir(parents=True)
        (repo / "scripts" / "build.py").write_text("")
        (repo / "blog.toml").write_text('domain = "blogs.example.dev"\n[categories.linux]\ntitle = "Linux"\n')
        con.execute("INSERT INTO blogs(story,slug,title,summary,category,body,created,updated) VALUES(?,?,?,?,?,?,?,?)",
                    (pid, "s", "T", "S", "linux", "Nowhere Widgets Ltd did it", db.now(), db.now()))
        con.commit()
        with mock.patch.dict(os.environ, KIRTI_BLOG_REPO=str(repo), KIRTI_BLOG_LIVE="0", KIRTI_BLOG_WAIT="0"):
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "held"))
        self.assertIn("something private", self.post(pid)["held_reason"])

    def test_off_holds_it_and_tells(self):
        pid, ref = self.due()
        self.setting("auto_level", "off")
        self.assertEqual((self.publish(ref), self.post(pid)["state"], self.calls()), (0, "held", []))
        self.assertIn("Kīrti is off", self.told())

    def test_edited_too_often_holds_it_and_tells(self):
        pid, ref = self.due()
        n = []

        def edited(con, story):
            n.append(1)
            self.set(pid, text=f"again {len(n)}")
        with mock.patch.object(cli.blog, "ensure_live", edited):
            self.assertEqual((self.publish(ref), self.post(pid)["state"], self.calls()), (0, "held", []))
        self.assertIn("edited too often", self.told())

    def test_moved_or_unscheduled_while_its_blog_post_went_up_isnt_posted(self):
        for cols in ({"slot": "2030-01-01T10:00"}, {"state": "draft"}, {"state": "skipped"}):
            pid, ref = self.due()
            with mock.patch.object(cli.blog, "ensure_live", lambda con, story, pid=pid, cols=cols: self.set(pid, **cols)):
                self.assertEqual(self.publish(ref), 0)
            for k, v in cols.items():
                self.assertEqual(self.post(pid)[k], v)
        self.assertEqual(self.calls(), [])

    def test_three_hours_late_moves_it_twice_with_the_reason_then_fails(self):
        pid, ref = self.due(ago=200, error="no browser connected")
        for move in (1, 2):
            self.assertEqual(self.publish(ref), 0)
            p = self.post(pid)
            self.assertEqual(p["state"], "scheduled")
            self.assertGreater(datetime.fromisoformat(p["slot"]).date(), date.today() - timedelta(days=1))
            self.assertGreater(datetime.fromisoformat(p["slot"]), datetime.now())
            self.assertEqual(self.told().count("Kīrti moved a post"), move)
            self.assertIn("no browser connected", self.told())
            slot = datetime.now() - timedelta(hours=4)
            self.set(pid, slot=slot.isoformat(timespec="minutes"), error="no browser connected")
            ref = f"{pid}-{slots.stamp(slot)}"
        self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "failed"))
        self.assertIn("couldn't post", self.told())
        self.assertIn("missed its slot 3 times", self.told())
        self.assertEqual(self.calls(), [])
        self.run2("approve", str(pid))          # the user's new slot starts the count again
        slot = datetime.now() - timedelta(hours=4)
        self.set(pid, slot=slot.isoformat(timespec="minutes"))
        self.publish(f"{pid}-{slots.stamp(slot)}")
        self.assertEqual(self.post(pid)["state"], "scheduled")

    def test_late_with_no_free_slot_is_held_and_told(self):
        pid, ref = self.due(ago=200)
        with mock.patch.object(slots, "next_slot", side_effect=slots.NoSlot("none free")):
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "held"))
        self.assertIn("couldn't move a post", self.told())

    def test_a_store_that_cant_be_read_is_told_and_75(self):
        _, ref = self.due()
        with mock.patch.object(cli.db, "connect", side_effect=sqlite3.DatabaseError("file is not a database")):
            self.assertEqual(self.publish(ref), 75)
        self.assertIn("its store is damaged", self.told())


class Unsure(Queue):
    def test_kirti_never_schedules_an_unsure_post_itself(self):
        self.on()
        old = (datetime.now() - timedelta(hours=3)).isoformat(timespec="seconds")
        pid, _ = self.due(ago=180, state="unsure", clicked_at=old)
        os.environ.update(FAKE_LI_SILENT="1", FAKE_LI_ACTIVITY="Feed post\n1h •\nA\nFeed post\n2d •\nB\nFeed post\n1w •\nC")
        for _ in range(3):   # found missing again and again
            self.run2("check")
            con = db.connect()
            con.execute("UPDATE events SET ts=? WHERE what='missing'",
                        ((datetime.now() - timedelta(minutes=40)).isoformat(timespec="seconds"),))
            con.commit()
            self.assertEqual(self.post(pid)["state"], "unsure")
        self.assertIn(f"#{pid} never came out", self.told())


class Enqueue(Queue):
    def test_a_timer_adds_its_post_as_a_job_and_runs_nothing(self):
        self.on()
        for site, host in (("linkedin", "linkedin.com"), ("x", "x.com")):
            pid, ref = self.due(site=site)
            self.assertEqual(self.run2("enqueue", ref)[2], 0)
            job = self.jobs()[f"kirti-post-{ref}"]
            self.assertEqual((job["cmd"][-3:], job["sites"]), (["publish", "--timer", ref], [host]))
            self.assertEqual({k: job["opts"].get(k) for k in ("timed", "limit", "tries", "owner", "kind")},
                             {"timed": True, "limit": "30", "tries": "12", "owner": "kirti", "kind": None})
            self.assertEqual(datetime.fromtimestamp(int(job["opts"]["at"])), datetime.fromisoformat(self.post(pid)["slot"]))
            self.assertEqual(self.post(pid)["state"], "scheduled")
        self.assertEqual(self.calls(), [])
        self.assertFalse(cli._timers_dir().exists())     # no mark: sweep_missed has no say here

    def test_a_timer_left_behind_adds_nothing(self):
        self.on()
        for cols in ({"state": "skipped"}, {"slot": "2030-01-01T10:00"}, {"scheduler": "x"}):
            pid, ref = self.due()
            self.set(pid, **cols)
            self.assertEqual(self.run2("enqueue", ref)[2], 0)
        self.assertEqual(self.jobs(), {})

    def test_a_timer_without_its_slot_takes_the_posts(self):
        self.on()
        pid, ref = self.due()
        self.run2("enqueue", str(pid))
        self.assertEqual(list(self.jobs()), [f"kirti-post-{ref}"])

    def test_a_failed_add_fails_the_unit_is_told_once_and_ends_up_queued(self):
        self.on()
        pid, ref = self.due()
        os.environ["FAKE_QUEUE"] = "broken"
        self.assertEqual([self.run2("enqueue", ref)[2] for _ in range(3)], [1, 1, 1])
        self.assertEqual(self.told().count(f"couldn't queue #{pid}"), 1)
        os.environ["FAKE_QUEUE"] = "nodaemon"     # adding needs no daemon
        self.assertEqual(self.run2("enqueue", ref)[2], 0)
        self.assertEqual(list(self.jobs()), [f"kirti-post-{ref}"])
        unit = (self.units / "kirti-publish@.service")
        slots.refresh_templates()
        for line in ("Restart=on-failure", "RestartSec=30", "StartLimitIntervalSec=0"):
            self.assertIn(line + "\n", unit.read_text())

    def test_a_store_that_cant_be_read_queues_it_for_both_sites(self):
        self.on()
        _, ref = self.due()
        with mock.patch.object(cli.db, "connect", side_effect=sqlite3.DatabaseError("file is not a database")):
            self.assertEqual(self.run2("enqueue", ref)[2], 0)
        self.assertEqual(self.jobs()[f"kirti-post-{ref}"]["sites"], ["linkedin.com", "x.com"])

    def test_two_days_of_the_daily_runs_make_two_jobs_each(self):
        self.on()
        for day in (date(2026, 12, 28), date(2026, 12, 28), date(2026, 12, 29)):
            with mock.patch.object(cli, "date") as d:
                d.today.return_value = day
                self.run2("enqueue", "auto")
                self.run2("enqueue", "outreach")
        jobs = self.jobs()
        self.assertEqual(sorted(jobs), [f"kirti-{w}-2026-12-{d}" for w in ("auto", "outreach") for d in (28, 29)])
        for what, limit in (("auto", "40"), ("outreach", "200")):
            job = jobs[f"kirti-{what}-2026-12-28"]
            self.assertEqual((job["cmd"][-1], job["opts"]["kind"], job["opts"]["limit"], job["opts"]["tries"], job["opts"].get("timed")),
                             (what, f"kirti-{what}", limit, "1", None))
            self.assertEqual(job["sites"], ["linkedin.com", "x.com"])
            self.assertNotIn("reopen", job["opts"])

    def test_a_daily_run_that_cant_be_queued_is_told(self):
        self.on()
        os.environ["FAKE_QUEUE"] = "broken"
        self.assertEqual(self.run2("enqueue", "outreach")[2], 1)
        self.assertIn("couldn't queue today's outreach", self.told())

    def test_outreach_waits_for_the_posts_of_the_next_three_hours(self):
        self.on()
        self.run2("enqueue", "outreach")
        jid = f"kirti-outreach-{date.today().isoformat()}"
        self.assertNotIn("at", self.jobs()[jid]["opts"])
        Path(f"{self.log}.jobs").unlink()
        self.due(ago=-60)
        last, _ = self.due(ago=-170)
        self.due(ago=-200)                          # too far off to wait for
        self.due(ago=-175, scheduler="linkedin")    # LinkedIn posts that one
        self.run2("enqueue", "outreach")
        at = datetime.fromtimestamp(int(self.jobs()[jid]["opts"]["at"]))
        self.assertEqual(at, datetime.fromisoformat(self.post(last)["slot"]) + timedelta(minutes=5))

    def test_the_daily_run_that_can_write_nothing_is_0_under_the_queue_only(self):
        con = db.connect()
        con.execute("INSERT INTO ideas(title,kind,tool,score,state,created) VALUES('a','release','demo',90,'waiting','2026-01-01')")
        con.commit()
        with mock.patch.object(cli.harvest, "harvest", return_value=[]), \
                mock.patch.object(cli, "write_idea", side_effect=cli.WriteError("no repo")):
            self.assertEqual(self.run2("auto", "--no-track")[2], 1)       # off: as it was
            con.execute("UPDATE ideas SET not_before=''")
            con.commit()
            self.on()
            self.assertEqual(self.run2("auto", "--no-track")[2], 0)

    def test_what_isnt_a_job_is_refused(self):
        for bad in ("", "learn", "12-1", "x; rm"):
            self.assertEqual(self.run2("enqueue", *([bad] if bad else []))[2], 1, bad)


class Due(Queue):
    def test_what_is_past_and_still_scheduled_is_queued_and_nothing_else(self):
        _, late = self.due(ago=60)
        os.environ["KIRTI_X_ENABLED"] = "1"
        for kw in ({"ago": -60}, {"scheduler": "linkedin"}, {"scheduler": "x"}, {"scheduler": "hand"}, {"state": "held"},
                   {"state": "unsure"}, {"state": "posted"}, {"state": "draft"}):
            self.due(**{"ago": 60, **kw})
        self.assertEqual(self.run2("enqueue", "--due")[2], 0)
        self.assertEqual(self.jobs(), {})            # off: it does nothing
        self.on()
        self.assertEqual(self.run2("enqueue", "--due")[2], 0)
        self.assertEqual(list(self.jobs()), [f"kirti-post-{late}"])

    def test_a_done_job_whose_post_isnt_settled_is_reopened(self):
        self.on()
        pid, ref = self.due()
        self.run2("enqueue", ref)
        jid = f"kirti-post-{ref}"
        for state, after in (("done", "waiting"), ("waiting", "waiting"), ("running", "running")):
            self.job_state(jid, state)
            self.assertEqual(self.run2("enqueue", "--due")[2], 0)
            self.assertEqual((self.jobs()[jid]["state"], self.post(pid)["state"]), (after, "scheduled"))
        self.job_state(jid, "done")
        os.environ["FAKE_QUEUE"] = "nodaemon"      # reopening is the daemon's: the unit tries again
        self.assertEqual(self.run2("enqueue", "--due")[2], 1)

    def test_a_dropped_job_skips_the_post(self):
        self.on()
        pid, ref = self.due()
        self.run2("enqueue", ref)
        self.job_state(f"kirti-post-{ref}", "dropped")
        self.run2("enqueue", "--due")
        self.assertEqual((self.post(pid)["state"], self.jobs()[f"kirti-post-{ref}"]["state"]), ("skipped", "dropped"))

    def test_a_failed_job_is_closed_then_the_post_is_held_and_told(self):
        self.on()
        pid, ref = self.due()
        self.run2("enqueue", ref)
        jid = f"kirti-post-{ref}"
        self.job_state(jid, "failed")
        os.environ["FAKE_QUEUE"] = "nodaemon"      # not closed: the post stays, so its Retry still works
        self.assertEqual((self.run2("enqueue", "--due")[2], self.post(pid)["state"]), (1, "scheduled"))
        os.environ.pop("FAKE_QUEUE")
        real = cli.ask_queue
        with mock.patch.object(cli, "ask_queue", lambda *a: self.job_state(jid, "waiting") or real(*a)):   # Retry, just before
            self.run2("enqueue", "--due")
        self.assertEqual(self.post(pid)["state"], "scheduled")
        self.job_state(jid, "failed")
        self.assertEqual(self.run2("enqueue", "--due")[2], 0)
        self.assertEqual((self.post(pid)["state"], self.jobs()[jid]["state"]), ("held", "done"))
        self.assertIn(f"didn't post #{pid}", self.told())
        self.assertIn("kirti approve", self.told())

    def test_a_run_that_died_is_queued_again(self):
        self.on()
        _, ref = self.due(state="posting", run_pid=1, run_start="1", had="scheduled")
        self.run2("enqueue", "--due")
        self.assertEqual(list(self.jobs()), [f"kirti-post-{ref}"])

    def test_the_daily_run_looks_too_and_sweep_missed_doesnt(self):
        self.on()
        pid, ref = self.due(ago=60)
        cli.mark_timer_ran(pid, ref.partition("-")[2])     # left from when the switch was off
        mark = cli._timers_dir() / ref
        os.utime(mark, (1, 1))
        self.run2("status")
        self.assertEqual((self.post(pid)["state"], self.jobs()), ("scheduled", {}))
        with mock.patch.object(cli.harvest, "harvest", return_value=[]):
            self.run2("auto", "--no-track")
        self.assertEqual((self.post(pid)["state"], list(self.jobs())), ("scheduled", [f"kirti-post-{ref}"]))


class PostNow(Queue):
    def setUp(self):
        super().setUp()
        self.on()

    def the_job(self):
        (jid, job), = self.jobs().items()
        return jid, job["cmd"][-1]

    def test_the_press_queues_it_for_this_minute_and_the_job_posts_it(self):
        for args in (("publish", "1", "--force"), ("move", "1", "--at", "now")):
            pid, old = self.due(ago=-3000)
            args = (args[0], str(pid), *args[2:])
            self.assertEqual(self.run2(*args), (f"#{pid}: queued to go out now (after the job that's running, if one is)\n", "", 0))
            self.assertEqual((self.post(pid)["state"], self.calls()), ("scheduled", []))
            _, ref = self.the_job()
            self.assertLess(abs((datetime.fromisoformat(self.post(pid)["slot"]) - datetime.now()).total_seconds()), 70)
            self.assertEqual(self.publish(old), 0)        # its old timer: nothing to do
            self.assertEqual(self.post(pid)["state"], "scheduled")
            self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))
            Path(f"{self.log}.jobs").unlink()
            self.log.unlink()

    def test_add_now_queues_each_version(self):
        self.run2("add", "--topic", "t", "--text", "body", "--at", "now")
        self.assertEqual(sorted(j["sites"][0] for j in self.jobs().values()), ["linkedin.com", "x.com"])
        self.assertEqual(self.calls(), [])

    def test_posting_and_posted_are_refused(self):
        for state in ("posted", "posting"):
            pid, _ = self.due(state=state, run_pid=os.getpid(), run_start=cli._pid_start(os.getpid()))
            before = dict(self.post(pid))
            with mock.patch.object(cli, "_run_alive", return_value=True):
                self.run2("publish", str(pid), "--again")
            self.assertEqual(dict(self.post(pid)), before)
        pid, _ = self.due(state="failed")
        p = self.post(pid)
        self.set(pid, state="posted")               # it got there between the look and the press
        cli._press_now(db.connect(), p, cli.READY)
        self.assertEqual((self.post(pid)["state"], self.jobs()), ("posted", {}))

    def test_an_unsure_post_needs_the_users_word(self):
        pid, _ = self.due(state="unsure", clicked_at=db.now())
        self.assertEqual((self.run2("publish", str(pid), "--force")[2], self.post(pid)["state"], self.jobs()), (1, "unsure", {}))
        self.assertEqual((self.run2("publish", str(pid), "--again")[2], self.post(pid)["state"]), (0, "scheduled"))
        self.assertEqual((self.publish(self.the_job()[1]), self.post(pid)["state"]), (0, "posted"))

    def test_the_press_counts_while_kirti_is_off_for_that_slot_only(self):
        pid, _ = self.due(state="draft")
        self.setting("auto_level", "off")
        self.run2("publish", str(pid), "--force")
        _, ref = self.the_job()
        os.environ["FAKE_FAIL"] = "find"
        self.assertEqual(self.publish(ref), 75)
        os.environ.pop("FAKE_FAIL")
        slot = datetime.now() - timedelta(minutes=30)
        self.set(pid, slot=slot.isoformat(timespec="minutes"))
        self.assertEqual((self.publish(f"{pid}-{slots.stamp(slot)}"), self.post(pid)["state"]), (0, "held"))
        pid, _ = self.due(state="draft")
        self.run2("publish", str(pid), "--force")
        ref = next(j["cmd"][-1] for i, j in self.jobs().items() if f"-{pid}-" in i)
        self.assertEqual((self.publish(ref), self.post(pid)["state"]), (0, "posted"))

    def test_the_same_minute_again_is_queued_again(self):
        pid, _ = self.due(state="draft")
        now = datetime.now().replace(second=5)
        for state in ("done", "failed", "dropped"):
            with mock.patch.object(cli, "datetime", wraps=datetime) as d:
                d.now.return_value = now
                self.run2("publish", str(pid), "--force")
                jid, _ = self.the_job()
                self.job_state(jid, state)
                self.run2("publish", str(pid), "--force")
            self.assertEqual(self.the_job()[0], jid)
            self.assertEqual(self.jobs()[jid]["state"], "waiting", state)

    def test_a_press_that_isnt_queued_says_so_and_isnt_lost(self):
        pid, _ = self.due(state="draft")
        os.environ["FAKE_QUEUE"] = "broken"
        _, err, code = self.run2("publish", str(pid), "--force")
        self.assertEqual(code, 1)
        self.assertIn("isn't queued", err)
        os.environ.pop("FAKE_QUEUE")
        self.run2("enqueue", "--due")
        self.assertEqual(len(self.jobs()), 1)

    def test_a_direct_press_racing_the_job_posts_once(self):
        pid, ref = self.due()
        self.run2("enqueue", ref)
        p = self.job_process(ref, FAKE_SLOW="tab_open:2")
        self.wait_for(pid, "tab_open")
        self.assertEqual(self.run2("publish", str(pid), "--force")[0], f"#{pid}: posting, nothing to do\n")
        self.assertEqual(self.publish(ref), 75)
        self.assertEqual((p.wait(30), self.post(pid)["state"], len(self.clicks()), len(self.jobs())), (0, "posted", 1, 1))
        self.assertEqual(self.publish(ref), 0)

    def test_a_dry_run_queues_nothing(self):
        pid, _ = self.due()
        self.assertEqual(self.run2("publish", str(pid), "--dry-run")[2], 0)
        self.assertEqual((self.post(pid)["state"], self.jobs(), self.clicks()), ("scheduled", {}, []))


class Switch(Queue):
    def test_off_is_the_default_and_on_needs_its_units_and_the_queue(self):
        self.assertEqual(self.run2("set", "queue")[0], "off\n")
        self.units.mkdir(parents=True)
        (self.units / "kirti-auto.service").write_text("[Service]\nExecStart=kirti auto\n")
        (self.units / "kirti-outreach.service").write_text("[Service]\nExecStart=kirti outreach\n")
        os.environ["FAKE_QUEUE"] = "broken"
        self.assertEqual((self.run2("set", "queue", "on")[2], self.run2("set", "queue")[0]), (1, "off\n"))
        os.environ.pop("FAKE_QUEUE")
        good = (self.t / "systemctl").read_text()
        for fails in ("daemon-reload", "enable"):
            (self.t / "systemctl").write_text(f'#!/bin/sh\ncase "$*" in *{fails}*) echo no >&2; exit 1;; esac\n')
            _, err, code = self.run2("set", "queue", "on")
            self.assertEqual((code, self.run2("set", "queue")[0], slots.due_timer_on()), (1, "off\n", False))
            self.assertIn("queue stays off", err)
        (self.t / "systemctl").write_text(good)
        self.on()
        for name, run in (("kirti-publish@", "enqueue %i"), ("kirti-auto", "enqueue auto"), ("kirti-outreach", "enqueue outreach"),
                          ("kirti-due", "enqueue --due")):
            self.assertRegex((self.units / f"{name}.service").read_text(), rf"(?m)^ExecStart=.* {run}$")
        self.assertIn("enable kirti-due.timer", self.sysd.read_text())
        for name, limit in (("kirti-auto", 40), ("kirti-outreach", 200)):      # a restart would run outreach twice
            body = (self.units / f"{name}.service").read_text()
            self.assertIn(f"TimeoutStartSec={limit}min", body)
            self.assertNotIn("Restart=", body)
        self.run2("set", "queue", "off")
        self.assertFalse(slots.due_timer_on())

    def test_any_unit_from_before_is_rewritten(self):
        self.units.mkdir(parents=True)
        for name in ("kirti-publish@", "kirti-auto", "kirti-outreach"):
            f = self.units / f"{name}.service"
            f.write_text("[Service]\nExecStart=kirti publish --timer %i\n")
            self.assertTrue(slots.templates_stale(), name)
            self.run2("status")
            self.assertFalse(slots.templates_stale())
            self.assertIn(" enqueue ", f.read_text())
        self.assertIn("daemon-reload", self.sysd.read_text())

    @unittest.skipUnless(shutil.which("systemd-analyze"), "no systemd here")
    def test_systemd_takes_the_units(self):
        self.on()
        slots.auto_timer()
        slots.outreach_timer()
        with tempfile.TemporaryDirectory() as d:
            for f in self.units.iterdir():
                (Path(d) / f.name).write_text(f.read_text())
            exe = Path(d) / "kirti"      # the units name the installed command, which may not exist here
            exe.write_text("#!/bin/sh\n")
            exe.chmod(0o755)
            for f in Path(d).glob("*.service"):
                f.write_text(f.read_text().replace(slots.kirti_cmd(), str(exe)))
            r = subprocess.run(["systemd-analyze", "--user", "verify", *(str(Path(d) / n) for n in (
                "kirti-publish@7-202612301000.service", "kirti-auto.service", "kirti-outreach.service", "kirti-due.service", "kirti-due.timer"))],
                capture_output=True, text=True, env={**os.environ, "XDG_RUNTIME_DIR": d}, check=False)
        self.assertEqual([line for line in r.stderr.splitlines() if "kirti" in line], [])


class Off(Queue):
    """The switch off: `kirti enqueue` is what the timers ran before it, whole."""

    def ends(self, *args, env, **post):
        """One post, one way to end: everything that is left behind, and the exit code."""
        for f in (self.log, self.notes, self.sysd):
            f.unlink(missing_ok=True)
        shutil.rmtree(cli.paths.data_dir(), ignore_errors=True)
        shutil.rmtree(self.units, ignore_errors=True)
        _, ref = self.due(**post)
        with mock.patch.dict(os.environ, {"KIRTI_RETRIES": "1", **env}), redirect_stderr(io.StringIO()):
            code = self.run2(*args, ref)[2]
        con = db.connect()
        left = [dict(r) for r in con.execute("SELECT * FROM posts")], [tuple(r) for r in con.execute("SELECT kind,ref,what,data FROM events")]
        for p in left[0]:
            self.assertNotEqual(p["state"], "posting")
            for k in ("run_start", "updated", "created", "posted_at", "clicked_at"):   # the clock's
                p[k] = bool(p[k])
        return code, left, self.told(), self.sysd.read_text() if self.sysd.exists() else "", self.calls(), \
            sorted(f.name for f in cli._timers_dir().iterdir())

    def test_every_end_is_the_old_paths_and_the_queue_never_hears_of_it(self):
        now = datetime.now().replace(second=0, microsecond=0)
        with mock.patch.object(cli, "datetime", wraps=datetime) as d:      # both halves in the same minute
            d.now.return_value = now
            for name, state, env, post in (
                    ("posted", "posted", {}, {}), ("posted on X", "posted", {}, {"site": "x"}),
                    ("fails, tried again by Kīrti", "scheduled", {"FAKE_FAIL": "find"}, {}),
                    ("fails for good", "failed", {"FAKE_FAIL": "find", "KIRTI_RETRIES": "0"}, {}),
                    ("unsure", "unsure", {"FAKE_AFTER_POST": "fail"}, {}),
                    ("said no", "held", {"FAKE_POST_GATE": "denied"}, {}),
                    ("Stop", "held", {"FAKE_STOP": "find"}, {}),
                    ("late", "scheduled", {}, {"ago": 300}),
                    ("private", "held", {}, {"text": "Nowhere Widgets Ltd"}),
                    ("skipped", "skipped", {}, {"state": "skipped"})):
                with self.subTest(name):
                    old = self.ends("publish", "--timer", env=env, **post)
                    new = self.ends("enqueue", env=env, **post)
                    self.assertEqual(old[1][0][0]["state"], state)
                    self.assertEqual(new[1:], old[1:])
                    self.assertEqual(new[0], 0)          # nothing for systemd to restart
        self.assertEqual(self.jobs(), {})

    def test_an_unexpected_error_is_0_too(self):
        _, ref = self.due()
        with mock.patch.object(cli.blog, "ensure_live", side_effect=ValueError("a bug")):
            self.assertEqual(self.run2("enqueue", ref)[2], 0)

    def test_a_damaged_store_is_told_and_never_queued(self):
        _, ref = self.due()
        with mock.patch.object(cli.db, "connect", side_effect=sqlite3.DatabaseError("file is not a database")):
            self.assertEqual(self.run2("enqueue", ref)[2], 0)
        self.assertIn("its store is damaged", self.told())
        self.assertEqual(self.jobs(), {})

    def test_the_daily_runs_run_at_once_and_keep_their_exit_code(self):
        for what in ("auto", "outreach"):
            with mock.patch.object(cli, f"cmd_{what}", side_effect=SystemExit(1)) as run:
                self.assertEqual(self.run2("enqueue", what)[2], 1)
            run.assert_called_once()
        self.assertEqual(self.jobs(), {})


if __name__ == "__main__":
    unittest.main()
