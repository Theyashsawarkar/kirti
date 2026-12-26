"""A post is "posted" only with proof, and one that never came out goes out by itself, once."""
import os
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kirti import cli, db  # noqa: E402
from test_kirti import Env  # noqa: E402

OLDER = "Feed post\n1h •\nSomething else\nFeed post\n2d •\nAnother one\nFeed post\n1w •\nAn old one"


class ReallyOut(Env):
    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("FAKE_LI_SILENT", "FAKE_LI_ACTIVITY", "FAKE_X_FEED")])

    def post(self, pid=1):
        return db.post(db.connect(), pid)

    def aged(self, pid=1, hours=3):
        """The click was hours ago; earlier looks too."""
        con = db.connect()
        old = (datetime.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
        con.execute("UPDATE posts SET clicked_at=CASE WHEN clicked_at='' THEN '' ELSE ? END WHERE id=?", (old, pid))
        con.commit()

    def look_was_earlier(self):
        con = db.connect()
        con.execute("UPDATE events SET ts=? WHERE what='missing'",
                    ((datetime.now() - timedelta(minutes=40)).isoformat(timespec="seconds"),))
        con.commit()

    def lost(self):
        os.environ["FAKE_LI_SILENT"] = "1"
        try:
            self.run_cli("add", "--site", "linkedin", "--topic", "t", "--text", "Lost words here", "--at", "now")
        except SystemExit:
            pass

    def test_linkedin_without_proof_is_unsure_not_posted(self):
        self.lost()
        self.assertEqual(self.post()["state"], "unsure")
        self.assertIn("isn't on your activity page", self.post()["error"])

    def test_it_goes_out_again_only_after_two_looks_that_prove_it_missing(self):
        self.lost()
        self.aged()
        os.environ["FAKE_LI_ACTIVITY"] = OLDER
        self.assertEqual(cli.finish_posted(db.connect()), 0)      # the first look
        self.assertEqual(self.post()["state"], "unsure")
        self.assertEqual(cli.finish_posted(db.connect()), 0)      # too soon after it
        self.look_was_earlier()
        self.assertEqual(cli.finish_posted(db.connect()), 1)
        p = self.post()
        self.assertEqual((p["state"], p["clicked_at"], p["scheduler"]), ("scheduled", "", "kirti"))
        self.assertLess(datetime.fromisoformat(p["slot"]) - datetime.now(), timedelta(hours=12))
        self.assertEqual(cli.finish_posted(db.connect()), 0)      # scheduled once, not again

    def test_no_proof_no_second_post(self):
        self.lost()
        self.aged()
        for page, why in (("", "an empty page"), ("Sign in to LinkedIn", "signed out"),
                          ("Feed post\n5m •\nx\nFeed post\n1h •\ny\nFeed post\n2h •\nz", "a list that ends too soon"),
                          ("Feed post\n1w •\nx", "hardly a list"), (OLDER + "\nLost words  here", "it's there after all")):
            os.environ["FAKE_LI_ACTIVITY"] = page
            for _ in range(2):
                self.assertEqual(cli.finish_posted(db.connect()), 0, why)
                self.look_was_earlier()
            self.assertEqual(self.post()["state"], "unsure", why)

    def test_a_post_just_clicked_is_left_alone(self):
        self.lost()
        os.environ["FAKE_LI_ACTIVITY"] = OLDER
        self.assertEqual(cli.finish_posted(db.connect()), 0)
        self.assertEqual(db.connect().execute("SELECT COUNT(*) FROM events WHERE what='missing'").fetchone()[0], 0)

    def test_posted_without_its_link_long_ago_is_looked_at_too(self):
        con = db.connect()
        when = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
        db.add_post(con, topic="t", site="linkedin", text="Never seen", state="posted", scheduler="kirti", posted_at=when)
        os.environ.update(FAKE_LI_SILENT="1", FAKE_LI_ACTIVITY=OLDER)
        cli.finish_posted(db.connect())
        self.look_was_earlier()
        self.assertEqual(cli.finish_posted(db.connect()), 1)
        self.assertEqual(self.post()["state"], "scheduled")


class LinkReply(Env):
    def replies(self):
        """How often a composer holding only the link was sent."""
        nav, n = "", 0
        for c in self.calls():
            nav = c["args"].get("url", nav) if c["tool"] in ("tab_open", "navigate") else nav
            n += c["tool"] == "act" and "in_reply_to" in nav and any("data-kirti-send" in s.get("selector", "") for s in c["args"]["steps"])
        return n

    def test_a_reply_whose_click_isn_t_confirmed_is_looked_for_never_sent_again(self):
        db.set_setting(db.connect(), "x_handle", "me")
        con = db.connect()
        pid = db.add_post(con, topic="t", site="x", text="Body line\nhttps://demo.example/p/a-page-with-a-long-name/", state="posted",
                          scheduler="kirti", posted_at=db.now(), url="https://x.com/me/status/7")
        os.environ["FAKE_X_STUCK"] = "1"      # Reply is pressed, the composer never closes
        self.addCleanup(os.environ.pop, "FAKE_X_STUCK", None)
        cli.finish_posted(db.connect())
        self.assertEqual((self.replies(), db.post(db.connect(), pid)["reply"]), (1, ""))
        os.environ.pop("FAKE_X_STUCK")
        cli.finish_posted(db.connect())       # not under the post: said, not sent again
        self.assertEqual((self.replies(), db.post(db.connect(), pid)["reply"]), (1, ""))
        os.environ["FAKE_X_PAGE"] = "Body line demo.example/p/a-page-with-a-long-name"
        self.addCleanup(os.environ.pop, "FAKE_X_PAGE", None)
        cli.finish_posted(db.connect())
        self.assertEqual((self.replies(), db.post(db.connect(), pid)["reply"]), (1, "https://demo.example/p/a-page-with-a-long-name/"))

    def test_the_button_is_found_by_any_of_its_names(self):
        from kirti import publish
        self.assertIn("(Post|Schedule|Reply)", publish._X_MARK)


class HandAhead(Env):
    def ahead(self, level="veto", left=3600, fail=None):
        import time
        from unittest import mock
        with mock.patch.object(cli, "cmd_sync", side_effect=fail) as m:
            cli._hand_ahead(db.connect(), level, time.monotonic() + left)
        return m.call_args.args[0].ids if m.called else None

    def test_the_coming_week_nearest_first_and_nothing_else(self):
        from kirti.sutra import SutraError
        con = db.connect()
        now = datetime.now()
        for story, days, sched, state in ((1, 3, "kirti", "scheduled"), (2, 1, "kirti", "scheduled"), (3, 2, "linkedin", "scheduled"),
                                          (4, 9, "kirti", "scheduled"), (5, 0.01, "kirti", "scheduled"), (6, 2, "kirti", "held"),
                                          (7, 2, "hand", "scheduled")):
            pid = db.add_post(con, topic="t", site="linkedin", text="x", state=state, scheduler=sched,
                              slot=(now + timedelta(days=days)).isoformat(timespec="minutes"))
            db.update_post(con, pid, story=story)
        con.commit()
        self.assertEqual(self.ahead(), [2, 1])
        self.assertIsNone(self.ahead(level="off"))
        self.assertIsNone(self.ahead(left=60))
        self.ahead(fail=SystemExit(1))            # some not taken, or no browser: the run goes on
        self.ahead(fail=SutraError("no browser"))


class HandedOver(Env):
    def setUp(self):
        super().setUp()
        self.addCleanup(os.environ.pop, "FAKE_LI_LIST", None)
        self.now = datetime.now()
        con = db.connect()
        for text in ("First one, here", "Never arrived there"):
            db.add_post(con, topic="t", site="linkedin", text=text, state="scheduled", scheduler="linkedin",
                        slot=(self.now + timedelta(days=2)).isoformat(timespec="minutes"))

    def page(self, *posts):
        return "Scheduled (0)\n" + "\n".join(f"Posting {self.now + timedelta(days=d):%a, %b %-d, %Y at %-I:%M %p}\nFeed post\n{t}"
                                             for d, t in posts)

    def look(self, page):
        os.environ["FAKE_LI_LIST"] = page
        n = cli._check_handed_over(db.connect())
        return n, [db.post(db.connect(), i)["scheduler"] for i in (1, 2)]

    def test_one_linkedin_doesn_t_have_goes_back_on_the_timer(self):
        self.assertEqual(self.look(self.page((1, "First one, here"), (4, "Something later"))), (1, ["linkedin", "kirti"]))
        self.assertIn("kirti-publish-2.timer", self.sysd.read_text())
        self.assertNotIn("kirti-publish-1.timer", self.sysd.read_text())

    def test_no_sure_list_changes_nothing(self):
        both = (0, ["linkedin", "linkedin"])
        for page, why in (("", "nothing"), ("Sign in", "signed out"), ("Scheduled (0)", "no posts shown yet"),
                          (self.page((1, "First one, here"), (4, "Later")) + "\nMORE", "more to load"),
                          (self.page((1, "First one, here")), "it ends before our post's day")):
            self.assertEqual(self.look(page), both, why)


if __name__ == "__main__":
    unittest.main()
