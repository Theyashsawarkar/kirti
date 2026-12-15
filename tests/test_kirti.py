"""Kīrti's core, against stand-ins: a fake sutradhar (no browser), a fake
systemctl and a fake notify-send, in a throwaway HOME. Never the user's."""
import gc
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.parse
import warnings
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import subprocess

from kirti import cli, db, importer, paths, publish, slots, tracker, writer


def _skills_dir():
    """vishvakarma's skills, where every skill lives: a checkout beside Kīrti, else the installed store."""
    import subprocess
    beside = Path(__file__).resolve().parent.parent.parent / "vishvakarma" / "skills"
    if beside.is_dir():
        return str(beside)
    try:
        r = subprocess.run(["vishvakarma", "path", "akarshan"], capture_output=True, text=True, timeout=20, check=False)
        return str(Path(r.stdout.strip()).parent) if r.returncode == 0 else ""
    except OSError:
        return ""


SKILLS = os.environ.get("KIRTI_TEST_SKILLS") or _skills_dir()

class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.log = t / "sutra.log"
        self.sysd = t / "systemctl.log"
        self.notes = t / "notify.log"
        (t / "systemctl").write_text(f"#!/bin/sh\necho \"$@\" >> {self.sysd}\n")
        (t / "notify").write_text(f"#!/bin/sh\necho \"$@\" >> {self.notes}\necho \"${{FAKE_CHOICE:-}}\"\n")
        for f in ("systemctl", "notify"):
            (t / f).chmod(0o755)
        self.env = {
            "HOME": str(t / "home"), "XDG_DATA_HOME": str(t / "data"), "XDG_CONFIG_HOME": str(t / "config"),
            "KIRTI_SUTRADHAR": f"{sys.executable} {HERE / 'fake_sutradhar.py'}", "FAKE_LOG": str(self.log),
            "KIRTI_SYSTEMCTL": str(t / "systemctl"), "KIRTI_X_ENABLED": "1", "KIRTI_RETRIES": "0", "KIRTI_SITE_REPO": "", "KIRTI_NO_WAIT": "1", "KIRTI_NO_REAL_LEDGER": "1", "KIRTI_NOTIFY": str(t / "notify"),
            "KIRTI_SKILLS": SKILLS, "KIRTI_VARY_TIME": "off",   # exact times in tests (sahaja's are tested on their own)
        }
        self.old = {k: os.environ.get(k) for k in [*self.env, "FAKE_GARBLE", "FAKE_FAIL", "FAKE_CHOICE"]}
        os.environ.update(self.env)
        for k in ("FAKE_GARBLE", "FAKE_FAIL", "FAKE_CHOICE"):
            os.environ.pop(k, None)
        self.t = t
        # A made-up private list: with none at all, every draft is held (kirti/privacy.py).
        (t / "config" / "kirti").mkdir(parents=True)
        (t / "config" / "kirti" / "private.txt").write_text("# made up\nNowhere Widgets Ltd\n")
        # Every store connection a test opens (often inline: db.post(db.connect(), 1)) is kept and
        # closed at the end, so none is left for the garbage collector to warn about.
        self._cons, self._connect = [], db.connect

        def connect(*a, **k):
            con = self._connect(*a, **k)
            self._cons.append(con)
            return con
        db.connect = connect

    def tearDown(self):
        db.connect = self._connect
        for con in self._cons:
            con.close()
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_cli(self, *argv):
        """Runs `kirti ARGV`; returns stdout and stderr together (errors go to stderr)."""
        gc.collect()   # a test's own unclosed connections warn now, not inside the captured output
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)
            try:
                cli.main(list(argv))
            except SystemExit as e:
                if e.code not in (0, None):
                    out.write(f"\nEXIT {e.code}")
        return out.getvalue()

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]


class Slots(Env):
    def test_free_slots_follow_days_and_weekly_cap(self):
        con = db.connect()
        db.set_setting(con, "days", "tue,wed,thu")
        db.set_setting(con, "per_week", "3")
        wed = datetime(2026, 12, 2, 16, 0)  # a Wednesday afternoon
        free = slots.free_slots(con, "linkedin", after=wed, n=4)
        self.assertEqual([f.strftime("%a %d %H:%M") for f in free],
                         ["Thu 03 10:00", "Tue 08 10:00", "Thu 10 10:00", "Wed 09 10:00"])

    def test_taken_days_and_full_weeks_are_skipped(self):
        con = db.connect()
        db.set_setting(con, "per_week", "1")
        db.add_post(con, topic="a", site="x", text="t", state="scheduled", slot="2026-12-03T20:00", scheduler="kirti")
        free = slots.free_slots(con, "x", after=datetime(2026, 12, 2, 21, 0), n=2)
        self.assertEqual([f.date().isoformat() for f in free], ["2026-12-07", "2026-12-14"])

    def test_every_day_spread_with_a_gap_first_then_filled_then_next_week(self):
        con = db.connect()
        mon = datetime(2026, 12, 14, 8, 0)   # a Monday before the 09:00 slot
        free = slots.free_slots(con, "linkedin", after=mon, n=9)
        self.assertEqual([f.strftime("%a %d") for f in free],
                         ["Mon 14", "Wed 16", "Fri 18", "Sun 20", "Tue 15", "Thu 17", "Sat 19", "Tue 22", "Thu 24"])

    def test_a_week_with_posts_spreads_around_them(self):
        con = db.connect()
        db.add_post(con, topic="a", site="linkedin", text="t", state="scheduled", slot="2026-12-16T09:00", scheduler="kirti")
        free = slots.free_slots(con, "linkedin", after=datetime(2026, 12, 14, 8, 0), n=3)
        self.assertEqual([f.strftime("%a %d") for f in free], ["Mon 14", "Fri 18", "Sun 20"])

    def test_a_post_sent_early_holds_the_day_it_went_out(self):
        con = db.connect()
        pid = db.add_post(con, topic="a", site="x", text="t", state="scheduled", slot="2026-12-18T20:00", scheduler="kirti")
        db.update_post(con, pid, state="posted", posted_at="2026-12-14T11:00:00")
        free = slots.free_slots(con, "x", after=datetime(2026, 12, 14, 12, 0), n=3)
        self.assertEqual([f.strftime("%a %d") for f in free], ["Wed 16", "Fri 18", "Sun 20"])

    def test_parse_when(self):
        now = datetime(2026, 12, 2, 16, 0)
        self.assertEqual(slots.parse_when("tue 9:00", now), datetime(2026, 12, 8, 9, 0))
        self.assertEqual(slots.parse_when("wed 9:00", now), datetime(2026, 12, 9, 9, 0))  # today's passed
        self.assertEqual(slots.parse_when("tomorrow 20:00", now), datetime(2026, 12, 3, 20, 0))
        self.assertEqual(slots.parse_when("2026-12-10 08:30", now), datetime(2026, 12, 10, 8, 30))
        self.assertEqual(slots.parse_when("next", now), "next")
        with self.assertRaises(ValueError):
            slots.parse_when("someday", now)


class Add(Env):
    def test_add_both_schedules_and_arms_timers(self):
        out = self.run_cli("add", "--topic", "Vyom 0.13", "--text", "Hello\n\nhttps://example.org/", "--at", "next")
        self.assertIn("linkedin: scheduled", out)
        self.assertIn("x: scheduled", out)
        units = Path(self.env["XDG_CONFIG_HOME"]) / "systemd" / "user"
        self.assertTrue((units / "kirti-publish@.service").exists())
        self.assertTrue((units / "kirti-publish-1.timer").exists())
        self.assertIn("OnCalendar=", (units / "kirti-publish-1.timer").read_text())
        self.assertIn("enable --now kirti-publish-1.timer", self.sysd.read_text())
        self.assertEqual(self.calls(), [])  # nothing touched the browser

    def test_skip_disarms(self):
        self.run_cli("add", "--site", "x", "--topic", "t", "--text", "body", "--at", "next")
        out = self.run_cli("skip", "1")
        self.assertIn("skipped", out)
        self.assertIn("disable --now kirti-publish-1.timer", self.sysd.read_text())
        self.assertEqual(db.post(db.connect(), 1)["state"], "skipped")

    def test_draft_has_no_slot_or_timer(self):
        out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "body", "--at", "draft")
        self.assertIn("draft (no slot, no timer)", out)
        self.assertFalse(self.sysd.exists())  # systemctl never ran
        p = db.post(db.connect(), 1)
        self.assertEqual((p["state"], p["slot"] or ""), ("draft", ""))
        self.run_cli("move", "1", "--at", "next")
        self.assertEqual(db.post(db.connect(), 1)["state"], "scheduled")
        self.assertIn("back to a draft", self.run_cli("move", "1", "--at", "draft"))
        self.assertIn("disable --now kirti-publish-1.timer", self.sysd.read_text())
        self.assertEqual(self.calls(), [])


class Publish(Env):
    def test_split_link(self):
        self.assertEqual(publish.split_link("a\n\nb\nhttps://x.y/z\n"), ("a\n\nb", "https://x.y/z"))
        self.assertEqual(publish.split_link("see https://x.y inline"), ("see https://x.y inline", ""))

    def test_linkedin_image_falls_back_to_the_hidden_input(self):
        img = self.t / "card.png"
        img.write_bytes(b"png")
        self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "One\nTwo", "--image", str(img),
                     "--at", "now")
        ups = [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"] if s["do"] == "upload"]
        self.assertEqual([("ref" in u, u.get("selector")) for u in ups], [(True, None), (False, publish.LI_FILE)])
        self.assertEqual(db.post(db.connect(), 1)["state"], "posted")

    def test_linkedin_image_that_never_attaches_fails_before_typing(self):
        img = self.t / "card.png"
        img.write_bytes(b"png")
        os.environ["FAKE_NO_IMAGE"] = "1"
        try:
            out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "One", "--image", str(img),
                               "--at", "now")
        finally:
            del os.environ["FAKE_NO_IMAGE"]
        self.assertIn("didn't attach", out)
        self.assertEqual(db.post(db.connect(), 1)["state"], "failed")
        self.assertFalse(any(s["do"] == "type" for c in self.calls() if c["tool"] == "act"
                             for s in c["args"]["steps"]))

    def test_linkedin_garbled_text_is_discarded_not_posted(self):
        os.environ["FAKE_GARBLE"] = "1"
        out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "One\nTwo #tags", "--at", "now")
        self.assertIn("differ", out)
        self.assertEqual(db.post(db.connect(), 1)["state"], "failed")
        clicked = [s.get("ref") for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                   if s["do"] == "click"]
        self.assertNotIn("e6", clicked)  # never Post
        self.assertIn("e7", clicked)     # Discard

    def test_linkedin_now(self):
        img = self.t / "card.png"
        img.write_bytes(b"png")
        out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "First line\nLast line #tag",
                           "--image", str(img), "--at", "now")
        self.assertIn("posted https://www.linkedin.com/feed/update/urn:li:activity:1/", out)
        tools = [c["tool"] for c in self.calls()]
        self.assertEqual(tools[0], "tab_open")
        up = [c for c in self.calls() if c["tool"] == "act" and c["args"]["steps"][0]["do"] == "upload"]
        self.assertEqual(up[0]["args"]["steps"][0]["paths"], [str(img)])
        post_click = [c for c in self.calls() if c["tool"] == "act" and c["args"]["steps"][0].get("ref") == "e6"]
        self.assertTrue(post_click, "clicked the button named exactly Post, not 'Post settings'")
        self.assertEqual(tools[-1], "tab_close")
        p = db.post(db.connect(), 1)
        self.assertEqual(p["state"], "posted")

    def test_x_fills_the_text_by_share_link_and_replies_with_link(self):
        db.set_setting(db.connect(), "x_handle", "me")
        out = self.run_cli("add", "--site", "x", "--topic", "t", "--text", "🔐 One\n\nTwo\nhttps://ekatva.example/",
                           "--at", "now")
        self.assertIn("posted https://x.com/me/status/7", out)
        acts = [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]]
        self.assertFalse([s for s in acts if s["do"] in ("type", "press")])   # nothing is typed into X's editor
        urls = [urllib.parse.parse_qs(urllib.parse.urlsplit(c["args"]["url"]).query)
                for c in self.calls() if c["tool"] in ("tab_open", "navigate") and "/intent/post" in c["args"].get("url", "")]
        self.assertEqual(urls[0]["text"], ["🔐 One\n\nTwo"])
        self.assertEqual((urls[-1]["text"], urls[-1]["in_reply_to"]), (["https://ekatva.example/"], ["7"]))
        p = db.post(db.connect(), 1)
        self.assertEqual((p["state"], p["reply"]), ("posted", "https://ekatva.example/"))

    def test_x_garbled_text_fails_without_posting(self):
        os.environ["FAKE_GARBLE"] = "1"
        out = self.run_cli("add", "--site", "x", "--topic", "t", "--text", "Hello", "--at", "now")
        self.assertIn("failed", out)
        self.assertFalse(any(c["tool"] == "act" and "tweetButton" in json.dumps(c["args"]) for c in self.calls()))
        self.assertEqual(db.post(db.connect(), 1)["state"], "failed")
        self.assertIn("couldn't post", self.notes.read_text())

    def test_dry_run_never_clicks_post(self):
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="A\nB", state="scheduled", slot="2026-12-08T09:00",
                    scheduler="kirti")
        out = self.run_cli("publish", "1", "--dry-run")
        self.assertIn("nothing was posted", out)
        self.assertFalse(any(c["args"].get("steps", [{}])[0].get("ref") == "e6" for c in self.calls()
                             if c["tool"] == "act"))
        self.assertEqual(db.post(db.connect(), 1)["state"], "scheduled")

    def test_late_slot_moves_instead_of_posting(self):
        con = db.connect()
        old = (datetime.now() - timedelta(hours=10)).isoformat(timespec="minutes")
        db.add_post(con, topic="t", site="linkedin", text="A", state="scheduled", slot=old, scheduler="kirti")
        out = self.run_cli("publish", "1")
        self.assertIn("missed its slot, moved", out)
        self.assertEqual(self.calls(), [])
        p = db.post(db.connect(), 1)
        self.assertEqual(p["state"], "scheduled")
        self.assertGreater(datetime.fromisoformat(p["slot"]), datetime.now())

    def test_sutradhar_failure_marks_failed(self):
        os.environ["FAKE_FAIL"] = "tab_open"
        out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "A", "--at", "now")
        self.assertIn("failed", out)
        self.assertEqual(db.post(db.connect(), 1)["state"], "failed")


class Retry(Env):
    def setUp(self):
        super().setUp()
        os.environ["KIRTI_RETRIES"] = "3"

    def tearDown(self):
        os.environ["KIRTI_RETRIES"] = "0"
        super().tearDown()

    def test_a_failure_before_the_click_tries_again_then_fails_and_says_so(self):
        os.environ["FAKE_FAIL"] = "tab_open"
        try:
            out = self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "A", "--at", "now")
            self.assertIn("trying again", out)
            p = db.post(db.connect(), 1)
            self.assertEqual(p["state"], "scheduled")
            self.assertGreater(datetime.fromisoformat(p["slot"]), datetime.now() + timedelta(minutes=15))
            for _ in range(3):
                self.run_cli("publish", "1", "--force")
            self.assertEqual(db.post(db.connect(), 1)["state"], "failed")
            self.assertIn("couldn't post", self.notes.read_text())
        finally:
            del os.environ["FAKE_FAIL"]
        retries = db.connect().execute("SELECT COUNT(*) FROM events WHERE what='retry'").fetchone()[0]
        self.assertEqual(retries, 3)

    def test_a_retry_that_works_posts_it(self):
        os.environ["FAKE_FAIL"] = "tab_open"
        try:
            self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "A", "--at", "now")
        finally:
            del os.environ["FAKE_FAIL"]
        self.assertIn("posted", self.run_cli("publish", "1", "--force"))
        self.assertEqual(db.post(db.connect(), 1)["state"], "posted")


class XStuck(Env):
    def test_x_post_that_never_closes_is_unsure_never_posted_twice(self):
        db.set_setting(db.connect(), "x_handle", "me")
        os.environ["FAKE_X_STUCK"] = "1"
        try:
            out = self.run_cli("add", "--site", "x", "--topic", "t", "--text", "Body", "--at", "now")
        finally:
            del os.environ["FAKE_X_STUCK"]
        self.assertIn("may already be posted", out)
        self.assertEqual(db.post(db.connect(), 1)["state"], "unsure")
        clicks = [s for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                  if s["do"] == "click" and "data-kirti-send" in s.get("selector", "")]
        self.assertEqual(len(clicks), 1)

    def test_an_unsure_post_found_on_the_profile_is_posted_and_gets_its_reply(self):
        db.set_setting(db.connect(), "x_handle", "me")
        os.environ["FAKE_X_STUCK"] = "1"
        try:
            self.run_cli("add", "--site", "x", "--topic", "t", "--text", "Body words\nhttps://demo.example/", "--at", "now")
        finally:
            del os.environ["FAKE_X_STUCK"]
        self.assertEqual(cli.finish_posted(db.connect()), 0)   # a new session: the profile doesn't list it
        os.environ["FAKE_X_FEED"] = "Body words"
        try:
            self.assertEqual(cli.finish_posted(db.connect()), 1)
        finally:
            del os.environ["FAKE_X_FEED"]
        p = db.post(db.connect(), 1)
        self.assertEqual((p["state"], p["url"], p["reply"]), ("posted", "https://x.com/me/status/7", "https://demo.example/"))


class LooseEnds(Env):
    def test_an_x_link_reply_that_failed_is_sent_by_the_next_daily_run(self):
        db.set_setting(db.connect(), "x_handle", "me")
        os.environ["FAKE_NO_REPLY"] = "1"
        try:
            out = self.run_cli("add", "--site", "x", "--topic", "t", "--text", "Body line\nhttps://demo.example/",
                               "--at", "now")
        finally:
            del os.environ["FAKE_NO_REPLY"]
        self.assertIn("the daily run tries it again", out)
        p = db.post(db.connect(), 1)
        self.assertEqual((p["state"], p["reply"]), ("posted", ""))
        self.assertIn("link reply", p["error"])
        self.assertEqual(cli.finish_posted(db.connect()), 1)
        p = db.post(db.connect(), 1)
        self.assertEqual((p["reply"], p["error"]), ("https://demo.example/", ""))
        self.assertEqual(cli.finish_posted(db.connect()), 0)   # done: nothing opens the browser again

    def test_a_linkedin_post_without_its_link_gets_it(self):
        con = db.connect()
        db.add_post(con, topic="t", site="linkedin", text="Made-up words", state="posted", scheduler="kirti",
                    posted_at=db.now())
        self.assertEqual(cli.finish_posted(con), 0)   # the page doesn't list it yet: it waits
        os.environ["FAKE_LI_FEED"] = "Made-up words, as LinkedIn shows them"
        try:
            self.assertEqual(cli.finish_posted(con), 1)
        finally:
            del os.environ["FAKE_LI_FEED"]
        self.assertEqual(db.post(db.connect(), 1)["url"], "https://www.linkedin.com/feed/update/urn:li:activity:1/")


class Browser(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.flag = self.t / "up"
        status = self.t / "status"
        status.write_text(f"#!/bin/sh\necho 'daemon: running'\necho 'browsers: '\n"
                          f"[ -e {self.flag} ] && echo '  zen: Zen, extension 0.1'\necho 'agents: '\n")
        launch = self.t / "launch"
        launch.write_text(f"#!/bin/sh\ntouch {self.flag}\n")
        status.chmod(0o755)
        launch.chmod(0o755)
        self.old = {k: os.environ.get(k) for k in ("KIRTI_SUTRADHAR_STATUS", "KIRTI_BROWSER_LAUNCH", "KIRTI_NO_WAIT")}
        os.environ.update(KIRTI_SUTRADHAR_STATUS=str(status), KIRTI_BROWSER_LAUNCH=str(launch), KIRTI_NO_WAIT="1")

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_no_browser_opens_the_default_one_and_waits_for_it(self):
        from kirti import sutra
        self.assertFalse(sutra.browser_connected())
        import time as _t
        sutra._launch_browser()
        for _ in range(50):
            if self.flag.exists():
                break
            _t.sleep(0.05)
        self.assertTrue(sutra.browser_connected())

    def test_a_browser_that_never_comes_is_an_error_to_retry(self):
        from kirti import sutra
        os.environ["KIRTI_BROWSER_LAUNCH"] = "true"
        with self.assertRaises(sutra.SutraError):
            sutra.ensure_browser(wait=0)


class Notice(Env):
    def test_skip_from_notice_skips_both_sites(self):
        self.run_cli("add", "--topic", "Same topic", "--text", "body", "--at", "next")
        os.environ["FAKE_CHOICE"] = "skip"
        self.run_cli("notice", "1")
        con = db.connect()
        self.assertEqual([db.post(con, i)["state"] for i in (1, 2)], ["skipped", "skipped"])
        self.assertIn("Do nothing and it goes", self.notes.read_text())

    def test_silence_keeps_it(self):
        self.run_cli("add", "--site", "x", "--topic", "t", "--text", "body", "--at", "next")
        self.run_cli("notice", "1")
        self.assertEqual(db.post(db.connect(), 1)["state"], "scheduled")


class Ideas(Env):
    def test_work_idea_naming_something_private_is_held_and_not_echoed(self):
        cfg = Path(self.env["XDG_CONFIG_HOME"]) / "kirti"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "private.txt").write_text("# words\nAcme Retail\n")
        out = self.run_cli("idea", "Lesson: cursor pagination at Acme Retail")
        self.assertIn("held", out)
        self.assertNotIn("Acme", out)
        out = self.run_cli("idea", "Lesson: cursor pagination beats offsets")
        self.assertIn("added", out)
        self.assertEqual(self.run_cli("ideas").count("\n"), 1)  # the held one isn't waiting


class ListAndImport(Env):
    def test_search_sort_and_empty_state(self):
        con = db.connect()
        db.add_post(con, topic="ekatva phone", site="x", text="root", state="posted", posted_at="2026-12-01T09:00")
        db.add_post(con, topic="Vyom panels", site="linkedin", text="glass", state="posted",
                    posted_at="2026-12-02T09:00")
        db.add_post(con, topic="Kendra network", site="x", text="phone square", state="posted",
                    posted_at="2026-11-30T09:00")
        out = self.run_cli("list", "PHONE")
        self.assertIn("ekatva phone", out)
        self.assertIn("Kendra network", out)
        self.assertNotIn("Vyom", out)
        out = self.run_cli("list", "phone ekatva")  # any order
        self.assertEqual(out.count("\n"), 1)
        names = [line.split()[-2] for line in self.run_cli("list", "--sort", "name").splitlines()]
        self.assertEqual(names, ["ekatva", "Kendra", "Vyom"])
        newest = self.run_cli("list", "--sort", "newest").splitlines()[0]
        self.assertIn("Vyom", newest)
        self.assertIn("No posts match 'nothing here'", self.run_cli("list", "nothing here"))
        out = self.run_cli("list", "phone", "--site", "x", "--sort", "oldest")
        self.assertTrue(out.splitlines()[0].endswith("Kendra network"))

    def test_network_import_is_idempotent(self):
        csvp = self.t / "contacted.csv"
        csvp.write_text(
            "ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\n"
            "2026-11-12T10:00,linkedin,linkedin:ann,https://www.linkedin.com/in/ann/,Ann,CTO,Co,founder,80,connect,,sent,x\n"
            "2026-12-02T10:00,linkedin,linkedin:ann,https://www.linkedin.com/in/ann/,Ann,CTO,Co,founder,80,connect,,accepted,x\n")
        con = db.connect()
        self.assertEqual(importer.network(con, csvp), (1, 2))
        self.assertEqual(importer.network(con, csvp), (0, 0))
        r = con.execute("SELECT * FROM people").fetchone()
        self.assertEqual((r["status"], r["first_ts"]), ("accepted", "2026-11-12T10:00"))

    def test_history_import_never_arms_or_posts(self):
        f = self.t / "home" / "Pictures" / "posts" / "demo-2026-12-02"
        f.mkdir(parents=True)
        (f / "linkedin.txt").write_text("L")
        (f / "x.txt").write_text("X")
        (f / "demo-shot.png").write_bytes(b"png")
        args = ["import", "--folder", str(f), "--topic", "demo 1.0: a made-up release", "--tool", "demo",
                "--linkedin", "scheduled@2026-12-03T09:00", "--x", "posted@2026-12-02T20:02"]
        ledger = self.t / "contacted.csv"
        ledger.write_text("ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\n")
        out = self.run_cli(*args, "--network", str(ledger))
        self.assertIn("posts: 2 imported", out)
        self.assertIn("posts: 0 imported", self.run_cli(*args, "--network", str(ledger)))
        self.assertIn("EXIT", self.run_cli("import", "--network", str(ledger), "--folder", str(f), "--x", "soon@tomorrow"))
        con = db.connect()
        self.assertEqual({r["scheduler"] for r in con.execute("SELECT scheduler FROM posts")}, {"linkedin", "external"})
        self.assertFalse(self.sysd.exists())


GOOD = {"topic": "demo 0.2: a made-up release", "linkedin": "🧪 demo 0.2 is out.\n\n✨ It does a thing.\n\n"
        "https://demo.example.dev/\n\n#OpenSource", "x": "🧪 demo 0.2: it does a thing.\n\nhttps://demo.example.dev/",
        "card": {"title": "demo 0.2", "points": ["It does a thing"]}, "facts": ["CHANGELOG 0.2"], "guesses": [],
        "hooks": {"kind": "launch", "heat": 1,
                  "titles": {"search": "demo 0.2: it does a thing", "description": "A made-up release of demo.",
                             "og": "demo does a thing now"},
                  "cover": {"mood": "blue", "number": "0.2", "says": "demo's new version", "headline": "demo does a thing now",
                            "chip": "out now", "visual": {"type": "split", "left_tag": "before", "left": "It didn't",
                                                          "right_tag": "now", "right": "It does a thing"}}}}


class WriterEnv(Env):
    """A made-up public repo with fake gh, claude and chromium (no tests of its own)."""

    def setUp(self):
        super().setUp()
        home = self.t / "repos"
        self.repo = home / "personal" / "demo"
        self.repo.mkdir(parents=True)
        g = ["git", "-C", str(self.repo)]
        run = lambda *a: subprocess.run([*g, *a], check=True, capture_output=True)
        run("init", "-q")
        run("config", "user.email", "demo@example.org")
        run("config", "user.name", "Demo")
        run("config", "commit.gpgsign", "false")
        run("config", "core.hooksPath", "/dev/null")
        run("remote", "add", "origin", "git@github.com:Theyashsawarkar/demo.git")
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "CNAME").write_text("demo.example.dev\n")
        (self.repo / "site.toml").write_text('name = "demo"\nkind = "a made-up tool"\n')
        (self.repo / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n\n- A new switch.\n\n"
                                                "## 0.2.0 (2026-12-01)\n\n- It does a thing.\n")
        run("add", "-A")
        run("commit", "-qm", "Fix the thing\n\nWhy: the socket was shared with a helper.")
        run("tag", "v0.2.0")
        run("commit", "-q", "--allow-empty", "-m", "Tidy\n\nLesson: measure before caching.")
        gh = self.t / "gh"
        gh.write_text("#!/bin/sh\ncase \"$1\" in auth) echo tok;; *) echo ${FAKE_VIS:-PUBLIC};; esac\n")
        gh.chmod(0o755)
        self.drafts = self.t / "drafts.json"
        self.drafts.write_text(json.dumps([GOOD]))
        self.clog = self.t / "claude.log"
        more = {"KIRTI_REPOS_HOME": str(home), "KIRTI_GH": str(gh), "FAKE_DRAFT": str(self.drafts),
                "FAKE_CLAUDE_LOG": str(self.clog), "KIRTI_CLAUDE": f"{sys.executable} {HERE / 'fake_claude.py'}",
                "KIRTI_CHROMIUM": f"{sys.executable} {HERE / 'fake_chromium.py'}",
                "KIRTI_IMAGES": str(self.t / "images")}
        self.old.update({k: os.environ.get(k) for k in [*more, "FAKE_VIS"]})
        os.environ.update(more)
        os.environ.pop("FAKE_VIS", None)


class Writer(WriterEnv):
    """The harvester and writer, on a made-up repo with fake gh, claude and chromium."""

    def test_harvest_finds_release_features_and_lessons_once(self):
        out = self.run_cli("harvest")
        self.assertIn("demo v0.2.0", out)
        self.assertIn("What's new in demo", out)
        self.assertEqual(out.count("Lesson from demo"), 2)  # the Why: fix and the Lesson: line
        rel = db.connect().execute("SELECT detail FROM ideas WHERE kind='release'").fetchone()[0]
        self.assertIn("It does a thing", rel)
        self.assertIn("Nothing new", self.run_cli("harvest"))

    def test_many_tags_make_one_release_idea(self):
        g = ["git", "-C", str(self.repo)]
        for v in ("v0.2.1", "v0.2.2"):
            subprocess.run([*g, "tag", v], check=True)
        out = self.run_cli("harvest")
        self.assertIn("demo v0.2.2 (and 2 releases before it)", out)
        con = db.connect()
        rows = con.execute("SELECT score, detail FROM ideas WHERE kind='release'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["score"], 85)  # 0.2.0 is among them
        self.assertIn("It does a thing", rows[0]["detail"])

    def test_private_repos_are_never_read(self):
        os.environ["FAKE_VIS"] = "PRIVATE"
        self.assertIn("Nothing new", self.run_cli("harvest"))

    def test_write_schedules_after_the_notice_and_uses_a_card(self):
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        out = self.run_cli("write", str(iid))
        self.assertIn("linkedin: scheduled", out)
        self.assertIn("x: scheduled", out)
        con = db.connect()
        posts = con.execute("SELECT * FROM posts ORDER BY id").fetchall()
        self.assertEqual([p["state"] for p in posts], ["scheduled", "scheduled"])
        earliest = datetime.now() + timedelta(hours=12)
        self.assertTrue(all(datetime.fromisoformat(p["slot"]) > earliest for p in posts))
        self.assertEqual([Path(p["image"]).name for p in posts], ["linkedin.png", "x.png"])   # each its own cover
        self.assertTrue((Path(posts[0]["image"]).parent / "linkedin.html").exists())
        self.assertEqual(con.execute("SELECT state FROM ideas WHERE id=?", (iid,)).fetchone()[0], "written")
        call = json.loads(self.clog.read_text().splitlines()[0])
        self.assertEqual(Path(call["cwd"]).resolve(), self.repo.resolve())
        self.assertIn("https://demo.example.dev/", call["prompt"])
        self.assertNotIn("Write", call["argv"])  # read-only tools
        self.assertEqual(self.calls(), [])        # the writer never touches the browser

    def test_a_picked_screenshot_is_used_and_a_made_up_one_is_not(self):
        shots = self.repo / "assets" / "screenshots"
        shots.mkdir(parents=True)
        (shots / "main.png").write_bytes(b"png")
        self.drafts.write_text(json.dumps([dict(GOOD, image="assets/screenshots/main.png")]))
        self.run_cli("harvest")
        self.run_cli("write", "1", "--at", "draft")
        img = Path(db.post(db.connect(), 1)["image"])
        self.assertTrue(img.name == "linkedin.png")                 # the drawn cover, never the raw shot
        self.assertIn('class="hero"', (img.parent / "linkedin.html").read_text())
        self.assertIn("main.png", json.loads(self.clog.read_text().splitlines()[0])["prompt"])
        self.assertTrue(writer.screenshot_for(self.repo, {"image": "../../etc/passwd"}) is None)

    def test_bad_draft_gets_a_second_try_then_is_held(self):
        long = dict(GOOD, x="🧪 " * 200, linkedin=GOOD["linkedin"] + "\nhttps://elsewhere.example.com/")
        self.drafts.write_text(json.dumps([long, long]))
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        out = self.run_cli("write", str(iid))
        self.assertIn("held", out)
        self.assertEqual(len(self.clog.read_text().splitlines()), 2)
        second = json.loads(self.clog.read_text().splitlines()[1])["prompt"]
        self.assertIn("the X post weighs", second)
        self.assertIn("use only https://demo.example.dev/", second)
        self.assertFalse(self.sysd.exists())  # nothing armed

    def test_guesses_hold_the_draft(self):
        self.drafts.write_text(json.dumps([dict(GOOD, guesses=["I use it every day"])]))
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        self.assertIn("guesses at your own experience", self.run_cli("write", str(iid)))

    def test_ask_level_keeps_drafts_until_approved(self):
        self.run_cli("set", "auto_level", "ask")
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        self.assertIn("waiting for you", self.run_cli("write", str(iid)))
        self.assertFalse(self.sysd.exists())
        self.assertIn("scheduled", self.run_cli("approve", "1"))

    def test_auto_writes_one_a_day_at_most(self):
        out = self.run_cli("auto")
        self.assertIn("scheduled", out)
        self.assertIn("already", self.run_cli("auto"))
        self.assertEqual(len(self.clog.read_text().splitlines()), 1)

    def test_auto_skips_a_tool_posted_about_lately(self):
        db.add_post(db.connect(), topic="demo before", site="linkedin", text="t", tool="demo", state="posted")
        db.connect().commit()
        self.assertIn("no idea scores high enough", self.run_cli("auto"))

    def test_x_weight(self):
        self.assertEqual(writer.x_weight("ab"), 2)
        self.assertEqual(writer.x_weight("🧪"), 2)
        self.assertEqual(writer.x_weight("see https://a.example.org/very/long/path"), 4 + 23)

    def test_tool_posts_may_say_client(self):
        self.assertEqual(writer.check(dict(GOOD, x="🔌 an MCP client\nhttps://demo.example.dev/"),
                                      "https://demo.example.dev/"), [])


class Stories(Env):
    def test_add_pairs_both_versions_in_one_story(self):
        self.run_cli("add", "--topic", "t", "--text", "Long version", "--x-text", "Short", "--at", "draft")
        con = db.connect()
        rows = con.execute("SELECT id, site, story FROM posts ORDER BY id").fetchall()
        self.assertEqual([(r["site"], r["story"]) for r in rows], [("linkedin", 1), ("x", 1)])
        self.assertEqual(len(db.story_posts(con, 1)), 2)

    def test_old_rows_are_paired_by_topic(self):
        con = db.connect()
        for site in ("linkedin", "x"):
            con.execute("INSERT INTO posts(topic,site,state,text,created,updated,story) VALUES('same','" + site +
                        "','posted','x','2026-01-01','2026-01-01',0)")
        con.commit()
        con.close()
        con = db.connect()   # the migration runs on connect
        self.assertEqual({r["story"] for r in con.execute("SELECT story FROM posts")}, {1})

    def test_approve_several_and_skip_both(self):
        self.run_cli("add", "--topic", "t", "--text", "Long", "--x-text", "Short", "--at", "draft")
        out = self.run_cli("approve", "1", "2")
        self.assertEqual(out.count("scheduled for"), 2)
        self.run_cli("skip", "1", "2")
        self.assertEqual({r["state"] for r in db.connect().execute("SELECT state FROM posts")}, {"skipped"})


class Tracker(Env):
    def test_numbers_and_keys(self):
        self.assertEqual((tracker.num("1.2K"), tracker.num("1,234"), tracker.num("")), (1200, 1234, 0))
        self.assertEqual(tracker.x_label("3 replies, 1 like, 44 views"),
                         {"views": 44, "likes": 1, "comments": 3, "reposts": 0})
        self.assertEqual(tracker.key("🪡 Made-up launch post https://e.org/x"), tracker.key("Made-up launch post"))

    def test_track_reads_both_sites_and_keeps_a_curve(self):
        con = db.connect()
        posted = (datetime.now() - timedelta(hours=30)).isoformat(timespec="minutes")
        a = db.add_post(con, topic="t", site="linkedin", text="🚀 Made-up launch post for the demo tool\n\nmore",
                        state="posted", posted_at=posted)
        b = db.add_post(con, topic="t", site="x", text="🚀 Made-up launch post on X", state="posted", posted_at=posted,
                        story=a)
        db.set_setting(con, "x_handle", "me")
        out = self.run_cli("track")
        self.assertIn(f"#{a} linkedin: 1200 reach", out)
        self.assertIn(f"#{b} x: 1234 reach", out)
        m = json.loads(db.post(db.connect(), b)["metrics"])
        self.assertEqual((m["likes"], m["comments"], m["reposts"]), (30, 2, 5))
        self.assertEqual(len(m["curve"]), 1)
        self.assertEqual(db.post(db.connect(), b)["url"], "https://x.com/me/status/9")
        self.assertFalse(any(s.get("do") == "click" for c in self.calls() if c["tool"] == "act"
                             for s in c["args"]["steps"]))   # read-only


class IdeasAndPeople(Env):
    def test_drop_later_restore(self):
        con = db.connect()
        con.execute("INSERT INTO ideas(title,kind,score,state,created) VALUES('a','release',80,'waiting','2026-01-01')")
        con.commit()
        self.run_cli("later", "1")   # put off for a week: the daily run leaves it alone, its score stays
        r = db.connect().execute("SELECT score, not_before FROM ideas").fetchone()
        self.assertEqual(r[0], 80)
        self.assertGreater(datetime.fromisoformat(r[1]), datetime.now() + timedelta(days=6))
        self.run_cli("drop", "1")
        self.assertEqual(db.connect().execute("SELECT state FROM ideas").fetchone()[0], "dropped")
        self.run_cli("restore", "1")
        self.assertEqual(db.connect().execute("SELECT state FROM ideas").fetchone()[0], "waiting")

    def test_hello_marks_only_accepted_people(self):
        con = db.connect()
        con.execute("INSERT INTO people VALUES('linkedin:a','linkedin','u','Made Up','','','founder',80,'','connect',"
                    "'accepted','','2026-01-01','2026-01-01')")
        con.commit()
        self.assertIn("said hello", self.run_cli("hello", "linkedin:a"))
        self.assertIn("already marked", self.run_cli("hello", "linkedin:a"))
        self.assertIn("EXIT 1", self.run_cli("hello", "linkedin:nobody"))


class WindowCommands(Env):
    """What the window's buttons run: outreach, network limits, posting X by hand, the next slot."""

    def test_net_set_changes_only_that_line(self):
        toml = self.t / "network.toml"
        toml.write_text('data_dir = "/nowhere"\nlinkedin_per_day = 20\ncategories = ["founder", "recruiter"]\n')
        os.environ["KIRTI_NETWORK_TOML"] = str(toml)
        try:
            self.assertIn("linkedin_per_day = 12", self.run_cli("net-set", "linkedin_per_day", "12"))
            self.run_cli("net-set", "categories", "engineer,founder")
            self.run_cli("net-set", "min_score", "60")
            self.assertIn("EXIT", self.run_cli("net-set", "linkedin_per_day", "lots"))
            self.assertIn("EXIT", self.run_cli("net-set", "data_dir", "/etc"))
            self.assertEqual(toml.read_text(), 'data_dir = "/nowhere"\nlinkedin_per_day = 12\n'
                                               'categories = ["engineer", "founder"]\nmin_score = 60\n')
        finally:
            os.environ.pop("KIRTI_NETWORK_TOML", None)

    def test_mark_posted_disarms_and_counts(self):
        self.run_cli("add", "--site", "x", "--topic", "t", "--text", "body", "--at", "next")
        self.assertIn("marked posted", self.run_cli("mark-posted", "1", "--url", "https://example.org/1"))
        p = db.post(db.connect(), 1)
        self.assertEqual((p["state"], p["url"]), ("posted", "https://example.org/1"))
        self.assertIn("disable --now kirti-publish-1.timer", self.sysd.read_text())
        self.assertEqual(self.calls(), [])

    def test_spread_moves_bunched_posts_onto_free_days_in_their_order(self):
        base = (datetime.now() + timedelta(days=14)).date()
        monday = base - timedelta(days=base.weekday())
        for i, d in enumerate((0, 7, 8, 9), 1):   # one post this week, three bunched the week after
            when = datetime.combine(monday + timedelta(days=d), datetime.min.time()).replace(hour=9)
            self.run_cli("add", "--site", "linkedin", "--topic", f"t{i}", "--text", f"body {i}", "--at", when.strftime("%Y-%m-%d %H:%M"))
        out = self.run_cli("spread", "--dry-run")
        self.assertIn("would move", out)
        self.assertEqual(db.post(db.connect(), 2)["slot"][:10], (monday + timedelta(days=7)).isoformat(), "a dry run changes nothing")
        self.run_cli("spread")
        days = [datetime.fromisoformat(db.post(db.connect(), i)["slot"]) for i in (1, 2, 3, 4)]
        self.assertEqual(days, sorted(days), "the posts keep their order")
        self.assertEqual(len({d.date() for d in days}), 4)
        self.assertTrue(all(b - a >= timedelta(days=1) for a, b in pairwise(days)))
        self.assertLess(days[-1].date(), monday + timedelta(days=9), "they moved earlier, onto the free days")
        self.assertIn("already spread out", self.run_cli("spread"))

    def test_ai_sounding_words_send_the_draft_back(self):
        self.assertEqual(writer.slop("I fixed the first popup. It was slow."), [])
        self.assertEqual(writer.slop("Moreover, a crucial way to streamline it."), ["moreover", "crucial", "streamline"])
        self.assertEqual(writer.slop("Let's delve into a seamless, robust fix \u2014 a game-changer. Thoughts?"),
                         ["delve", "seamless", "robust", "game-changer", "thoughts?", "em dashes (\u2014)"])
        link = "https://example.org/p/x"
        draft = {"topic": "t", "linkedin": f"🧪 This will unlock speed.\n{link}", "x": f"Short.\n{link}", "card": {"title": "t", "points": []},
                 "facts": [], "guesses": [], "screenshot": ""}
        errs = writer.check(draft, link)
        self.assertTrue(any("sounds like AI" in e and "unlock" in e for e in errs), errs)

    def test_a_story_goes_out_on_one_day(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "one", "--text", "body one", "--at", "next")
        self.run_cli("add", "--topic", "two", "--text", "body two", "--x-text", "short two", "--at", "next")
        con = db.connect()
        rows = con.execute("SELECT story, slot FROM posts ORDER BY id").fetchall()
        two = [datetime.fromisoformat(r["slot"]) for r in rows if r["story"] == rows[1]["story"]]
        self.assertEqual(len(two), 2)
        self.assertEqual(two[0].date(), two[1].date(), "both versions of a story on one day")
        self.assertNotEqual(two[0].date(), datetime.fromisoformat(rows[0]["slot"]).date(), "another story's day is taken")

    def test_spread_puts_a_storys_versions_together(self):
        base = (datetime.now() + timedelta(days=14)).date()
        monday = base - timedelta(days=base.weekday())
        at = lambda d, h: datetime.combine(monday + timedelta(days=d), datetime.min.time()).replace(hour=h).strftime("%Y-%m-%d %H:%M")
        self.run_cli("add", "--topic", "s", "--text", "long", "--x-text", "short", "--at", "draft")
        self.run_cli("move", "1", "--at", at(0, 9))
        self.run_cli("move", "2", "--at", at(3, 20))
        self.run_cli("spread")
        p1, p2 = (datetime.fromisoformat(db.post(db.connect(), i)["slot"]) for i in (1, 2))
        self.assertEqual(p1.date(), p2.date())
        self.assertEqual(((p1.hour, p1.minute), (p2.hour, p2.minute)), ((10, 0), (10, 0)), "both at the same minute")

    def test_a_story_without_its_blog_post_gets_no_slot(self):
        repo = self.t / "blog"
        (repo / "scripts").mkdir(parents=True)
        (repo / "blog.toml").write_text("")
        (repo / "scripts" / "build.py").write_text("")
        os.environ["KIRTI_BLOG_REPO"] = str(repo)
        try:
            out = self.run_cli("add", "--topic", "t", "--text", "body", "--x-text", "short", "--at", "next")
        finally:
            del os.environ["KIRTI_BLOG_REPO"]
        self.assertIn("no blog post", out)
        self.assertTrue(all(db.post(db.connect(), i)["state"] != "scheduled" for i in (1, 2)))

    def test_moving_one_version_moves_its_story(self):
        self.run_cli("add", "--topic", "s", "--text", "long", "--x-text", "short", "--at", "next")
        day = (datetime.now() + timedelta(days=20)).date()
        self.run_cli("move", "1", "--at", f"{day.isoformat()} 10:00")
        x = datetime.fromisoformat(db.post(db.connect(), 2)["slot"])
        self.assertEqual((x.date(), x.hour, x.minute), (day, 10, 0))

    def test_a_moved_version_takes_the_other_to_the_same_minute_even_with_varied_times(self):
        self.run_cli("add", "--topic", "s", "--text", "long", "--x-text", "short", "--at", "next")
        old = os.environ.get("KIRTI_VARY_TIME")
        os.environ["KIRTI_VARY_TIME"] = "on"
        try:
            for k in range(20, 26):                     # several days: a varied time would split one of them
                day = (datetime.now() + timedelta(days=k)).date()
                self.run_cli("move", "1", "--at", f"{day.isoformat()} 10:00")
                con = db.connect()
                self.assertEqual(db.post(con, 2)["slot"], db.post(con, 1)["slot"], day)
        finally:
            if old is None:
                os.environ.pop("KIRTI_VARY_TIME", None)
            else:
                os.environ["KIRTI_VARY_TIME"] = old

    def test_the_blog_post_goes_live_a_minute_before_the_first_post(self):
        from kirti import blog, paths
        self.run_cli("add", "--topic", "s", "--text", "long", "--x-text", "short", "--at", "draft")
        con = db.connect()
        blog.save(con, 1, "a-made-up-post", {"title": "A made-up post", "summary": "s", "category": "devlog", "body": "b"})
        day = (datetime.now() + timedelta(days=20)).date()
        self.run_cli("move", "2", "--at", f"{day.isoformat()} 09:01")
        timer = (paths.units_dir() / "kirti-blog-2.timer").read_text()
        self.assertIn(f"OnCalendar={day.isoformat()} 09:00:00", timer)
        self.run_cli("move", "2", "--at", "draft")
        self.assertFalse((paths.units_dir() / "kirti-blog-2.timer").exists(), "a draft has no blog timer")

    def test_next_slot_never_moves_a_post_earlier(self):
        self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "body", "--at", "next")
        later = (datetime.now() + timedelta(days=21)).replace(hour=9, minute=0).strftime("%Y-%m-%d %H:%M")
        self.run_cli("move", "1", "--at", later)
        before = db.post(db.connect(), 1)["slot"]
        self.run_cli("move", "1", "--at", "next")
        self.assertGreater(db.post(db.connect(), 1)["slot"], before)

    def test_outreach_runs_claude_once_and_reads_the_ledger(self):
        net = self.t / "net"
        net.mkdir()
        toml = self.t / "network.toml"
        toml.write_text(f'data_dir = "{net}"\n')
        fake = self.t / "claude"
        fake.write_text(f"""#!/bin/sh
echo "$@" > {self.t}/claude.args
printf 'ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\\n2026-12-03T10:00:00,linkedin,linkedin:zara-madeup,https://example.org/in/zara,Zara Madeup,CTO,Nowhere,founder,80,connect,,sent,made up\\n' > {net}/contacted.csv
echo '{{"result": "Sent 1 request. Best: Zara Madeup."}}'
""")
        fake.chmod(0o755)
        os.environ.update({"KIRTI_NETWORK_TOML": str(toml), "KIRTI_CLAUDE": str(fake)})
        try:
            out = self.run_cli("outreach")
        finally:
            for k in ("KIRTI_NETWORK_TOML", "KIRTI_CLAUDE"):
                os.environ.pop(k, None)
        self.assertIn("Sent 1 request", out)
        args = (self.t / "claude.args").read_text()
        self.assertIn("mcp__sutradhar", args)
        self.assertIn("Never message anyone", args)
        self.assertNotIn("Bash(*", args)
        names = [r["name"] for r in db.connect().execute("SELECT name FROM people")]
        self.assertEqual(names, ["Zara Madeup"])
        self.assertFalse((paths.data_dir() / "outreach.lock").exists())
        self.assertIn("Outreach done", self.notes.read_text())


class Keys(unittest.TestCase):
    def test_keybind_lines_match_the_binds(self):
        r = subprocess.run([sys.executable, str(HERE.parent / "scripts" / "keybinds.py"), "--check"],
                           check=False, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_x_is_off_when_turned_off(self):
        old = os.environ.get("KIRTI_X_ENABLED")
        os.environ["KIRTI_X_ENABLED"] = "0"
        try:
            with self.assertRaises(publish.PublishError):
                publish.x(None, "hello")
        finally:
            if old is None:
                os.environ.pop("KIRTI_X_ENABLED")
            else:
                os.environ["KIRTI_X_ENABLED"] = old


if __name__ == "__main__":
    unittest.main()
