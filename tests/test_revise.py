"""kirti revise: the user vetoes or asks for a change in words; Kīrti changes only that and schedules it again.
Made-up words only; the blog is test_blog's made-up repo with a bare remote."""
import json

from test_blog import BLOGGED, BODY, BlogEnv

from kirti import blog, db

URL = "https://blogs.example.dev/p/how-demo-stopped-breaking/"


class Revise(BlogEnv):
    def write(self):
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        return self.run_cli("write", str(iid), "--at", "draft")

    def story(self):
        self.write()
        self.calls_before = len(self.clog.read_text().splitlines())

    def answer(self, **change):
        d = {"linkedin": BLOGGED["linkedin"].replace("SLUG", "how-demo-stopped-breaking"),
             "x": BLOGGED["x"].replace("SLUG", "how-demo-stopped-breaking"), "changed": "the first line"}
        d.update(change)
        old = json.loads(self.drafts.read_text())
        self.drafts.write_text(json.dumps(old[:1] * self.calls_before + [d, d]))

    def last_prompt(self):
        return json.loads(self.clog.read_text().splitlines()[-1])["prompt"]

    def test_a_skipped_post_is_changed_and_scheduled_again(self):
        self.story()
        self.run_cli("skip", "1", "2")
        li = "🧪 demo 0.2 no longer breaks a made-up thing.\n\nWhy, and the code:\n" + URL + "\n\n#OpenSource"
        self.answer(linkedin=li)
        out = self.run_cli("revise", "1", "make the first line plainer")
        self.assertIn("changed: the first line", out)
        self.assertIn("make the first line plainer", self.last_prompt())
        self.assertIn("leave it as it is", self.last_prompt())      # the blog isn't the writer's this time
        con = db.connect()
        p1, p2 = db.post(con, 1), db.post(con, 2)
        self.assertEqual(p1["text"], li)
        self.assertEqual((p1["state"], p2["state"]), ("scheduled", "scheduled"))

    def test_a_scheduled_post_keeps_its_slot(self):
        self.story()
        self.run_cli("approve", "1", "2")
        slot = db.post(db.connect(), 1)["slot"]
        self.answer(x="🧪 demo 0.2: fixed.\n\n" + URL)
        out = self.run_cli("revise", "2", "shorter")
        self.assertIn("still scheduled", out)
        p = db.post(db.connect(), 1)
        self.assertEqual(p["slot"], slot)
        self.assertEqual(db.post(db.connect(), 2)["text"], "🧪 demo 0.2: fixed.\n\n" + URL)

    def test_keep_leaves_a_draft_a_draft(self):
        self.story()
        self.answer()
        self.run_cli("revise", "1", "nothing really", "--keep")
        self.assertEqual(db.post(db.connect(), 1)["state"], "draft")

    def test_a_change_that_breaks_the_rules_changes_nothing(self):
        self.story()
        self.answer(x="🧪 no link at all")
        out = self.run_cli("revise", "2", "drop the link")
        self.assertIn("wasn't changed", out)
        self.assertIn("EXIT", out)
        self.assertNotEqual(db.post(db.connect(), 2)["text"], "🧪 no link at all")

    def test_a_posted_story_cant_be_revised(self):
        self.story()
        con = db.connect()
        con.execute("UPDATE posts SET state='posted'")
        con.commit()
        self.assertIn("already out", self.run_cli("revise", "1", "anything"))

    def test_the_blog_post_out_is_updated_with_its_first_date(self):
        self.story()
        self.run_cli("blog", "1", "--live")
        con = db.connect()
        con.execute("UPDATE blogs SET published_at='2026-01-02T09:00:00'")
        con.commit()
        body = BLOGGED["blog"]["body"].replace("## What broke", "## What really broke")
        self.answer(blog={**BLOGGED["blog"], "body": body})
        out = self.run_cli("revise", "1", "say what really broke", "--blog")
        self.assertIn("blog post updated at " + URL, out)
        self.assertIn("you may change it", self.last_prompt())
        self.assertIn("Update: How demo stopped breaking", self.remote_log())
        b = blog.get(db.connect(), 1)
        self.assertEqual((b["state"], b["slug"]), ("live", "how-demo-stopped-breaking"))
        self.assertIn("What really broke", b["body"])
        text = (self.blog / "posts" / "how-demo-stopped-breaking.md").read_text()
        self.assertIn("date = 2026-01-02", text)


class TitleLine(BlogEnv):
    def test_a_comment_in_a_code_block_isnt_a_title(self):
        ok = BODY + "\n```sh\n# start the socket\ndemo --switch\n```\n"
        self.assertEqual(blog.problems({"title": "T", "summary": "S", "category": "linux", "body": ok},
                                       {"linux": ""}), [])
        bad = "# A title\n\n" + BODY
        self.assertTrue(any("title line" in e for e in blog.problems(
            {"title": "T", "summary": "S", "category": "linux", "body": bad}, {"linux": ""})))
