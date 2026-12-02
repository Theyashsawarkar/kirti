"""Kīrti's core, against stand-ins: a fake sutradhar (no browser), a fake
systemctl and a fake notify-send, in a throwaway HOME. Never the user's."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from kirti import cli, db, importer, publish, slots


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
            "KIRTI_SYSTEMCTL": str(t / "systemctl"), "KIRTI_NO_WAIT": "1", "KIRTI_NOTIFY": str(t / "notify"),
        }
        self.old = {k: os.environ.get(k) for k in [*self.env, "FAKE_GARBLE", "FAKE_FAIL", "FAKE_CHOICE"]}
        os.environ.update(self.env)
        for k in ("FAKE_GARBLE", "FAKE_FAIL", "FAKE_CHOICE"):
            os.environ.pop(k, None)
        self.t = t

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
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
        wed = datetime(2026, 12, 2, 16, 0)  # a Wednesday afternoon
        free = slots.free_slots(con, "linkedin", after=wed, n=4)
        self.assertEqual([f.strftime("%a %d %H:%M") for f in free],
                         ["Thu 03 09:00", "Tue 08 09:00", "Wed 09 09:00", "Thu 10 09:00"])

    def test_taken_days_and_full_weeks_are_skipped(self):
        con = db.connect()
        db.set_setting(con, "per_week", "1")
        db.add_post(con, topic="a", site="x", text="t", state="scheduled", slot="2026-12-03T20:00", scheduler="kirti")
        free = slots.free_slots(con, "x", after=datetime(2026, 12, 2, 21, 0), n=2)
        self.assertEqual([f.date().isoformat() for f in free], ["2026-12-08", "2026-12-15"])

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

    def test_x_types_lines_and_replies_with_link(self):
        db.set_setting(db.connect(), "x_handle", "me")
        out = self.run_cli("add", "--site", "x", "--topic", "t", "--text", "🔐 One\n\nTwo\nhttps://ekatva.example/",
                           "--at", "now")
        self.assertIn("posted https://x.com/me/status/7", out)
        typed = [s["value"] for c in self.calls() if c["tool"] == "act" for s in c["args"]["steps"]
                 if s["do"] == "type" and s["value"] != "x"]
        self.assertEqual(typed[:2], ["🔐 One", "Two"])
        self.assertIn("https://ekatva.example/", typed)  # the reply
        p = db.post(db.connect(), 1)
        self.assertEqual(p["reply"], "https://ekatva.example/")
        self.assertTrue(all(s.get("trusted") for c in self.calls() if c["tool"] == "act"
                            for s in c["args"]["steps"] if s["do"] == "type"))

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
        cfg.mkdir(parents=True)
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
        f = self.t / "home" / "Pictures" / "posts" / "ekatva-2026-12-02"
        f.mkdir(parents=True)
        (f / "linkedin.txt").write_text("L")
        (f / "x.txt").write_text("X")
        (f / "ekatva-approvals.png").write_bytes(b"png")
        out = self.run_cli("import", "--history", "--network", str(self.t / "none.csv"))
        self.assertIn("posts: 2 imported", out)
        self.assertIn("posts: 0 imported", self.run_cli("import", "--history", "--network", str(self.t / "n.csv")))
        con = db.connect()
        self.assertEqual({r["scheduler"] for r in con.execute("SELECT scheduler FROM posts")}, {"linkedin", "external"})
        self.assertFalse(self.sysd.exists())


if __name__ == "__main__":
    unittest.main()
