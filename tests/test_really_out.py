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


if __name__ == "__main__":
    unittest.main()
