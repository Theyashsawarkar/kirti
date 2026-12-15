"""Blog first: a story's blog post is written with it and goes live before its LinkedIn and X posts.
A made-up blog repo (its own fake builder) with a bare remote; nothing reaches the network."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from test_kirti import GOOD, WriterEnv

from kirti import blog, db, writer

BODY = "## What broke\n\n" + " ".join(["The made-up tool did a made-up thing, and here is why it matters."] * 40) + \
       "\n\n```sh\ndemo --switch\n```\n\nMore at https://demo.example.dev/ and https://github.com/Theyashsawarkar/demo.\n"
LINK = "https://blogs.example.dev/p/SLUG/"
BLOGGED = dict(GOOD, linkedin="🧪 demo 0.2 stops a made-up thing from breaking.\n\nWhy, and the code:\n" + LINK + "\n\n#OpenSource",
               x="🧪 demo 0.2: the made-up thing no longer breaks.\n\n" + LINK,
               blog={"title": "How demo stopped breaking", "summary": "A made-up fix, told in full.",
                     "category": "linux", "body": BODY})
BUILD = '''import argparse, pathlib, sys
ap = argparse.ArgumentParser(); ap.add_argument("--posts", default="posts"); ap.add_argument("--out", default="docs")
a = ap.parse_args()
names = []
for f in sorted(pathlib.Path(a.posts).glob("*.md")):
    if "BREAK" in f.read_text():
        sys.exit(f"error: {f.name}: made-up builder refuses it")
    names.append(f.stem)
out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
(out / "index.html").write_text("\\n".join(names))
'''


class BlogEnv(WriterEnv):
    """A made-up blog repo with a bare remote, and the writer answering with a blog post (no tests here)."""

    def setUp(self):
        super().setUp()
        self.blog = self.t / "blog"
        (self.blog / "scripts").mkdir(parents=True)
        (self.blog / "posts").mkdir()
        (self.blog / "posts" / "old.md").write_text("+++\ntitle = \"Old\"\n+++\nx\n")
        (self.blog / "blog.toml").write_text('domain = "blogs.example.dev"\n[categories.linux]\ntitle = "Linux desktop"\n'
                                             '[categories.ai]\ntitle = "AI agents"\n')
        (self.blog / "scripts" / "build.py").write_text(BUILD)
        self.remote = self.t / "blog.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        g = lambda *a: subprocess.run(["git", "-C", str(self.blog), *a], check=True, capture_output=True)
        g("init", "-q", "-b", "main")
        for k, v in (("user.email", "demo@example.org"), ("user.name", "Demo"), ("commit.gpgsign", "false"),
                     ("core.hooksPath", "/dev/null")):
            g("config", k, v)
        g("remote", "add", "origin", str(self.remote))
        g("add", "-A")
        g("commit", "-qm", "start")
        g("push", "-q", "origin", "main")
        g("branch", "--set-upstream-to=origin/main")
        self.drafts.write_text(json.dumps([BLOGGED]))
        more = {"KIRTI_BLOG_REPO": str(self.blog), "KIRTI_BLOG_LIVE": "1", "KIRTI_BLOG_WAIT": "0.01",
                "KIRTI_SITE_REPO": "Demo/demo-site"}
        self.old.update({k: os.environ.get(k) for k in more})
        os.environ.update(more)

    def remote_log(self):
        return subprocess.run(["git", "-C", str(self.remote), "log", "--format=%s", "main"], capture_output=True,
                              text=True, check=True).stdout


class Blog(BlogEnv):
    def write(self):
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        return self.run_cli("write", str(iid), "--at", "draft")

    def test_the_story_gets_a_blog_post_and_its_posts_link_it(self):
        self.write()
        con = db.connect()
        b = blog.get(con, 1)
        self.assertEqual((b["slug"], b["state"], b["category"]), ("how-demo-stopped-breaking", "draft", "linux"))
        url = "https://blogs.example.dev/p/how-demo-stopped-breaking/"
        for p in con.execute("SELECT * FROM posts").fetchall():
            self.assertIn(url, p["text"])
            self.assertNotIn("SLUG", p["text"])
            self.assertNotEqual(p["state"], "held", p["held_reason"])
        prompt = json.loads(self.clog.read_text().splitlines()[0])["prompt"]
        self.assertIn(LINK, prompt)
        self.assertIn('"blog"', prompt)
        self.assertIn("linux, ai", prompt)
        self.assertIn("kirti blog 1", self.run_cli("show", "1"))
        self.assertIn('title = "How demo stopped breaking"', self.run_cli("blog", "1"))

    def test_a_story_is_filed_into_a_series_and_its_post_out_is_pushed_again(self):
        (self.blog / "blog.toml").write_text('domain = "blogs.example.dev"\n[categories.linux]\ntitle = "Linux desktop"\n'
                                             '[categories.cloud]\ntitle = "Cloud & DevOps"\n'
                                             '[series.aws]\ntitle = "Shipping on AWS"\nblurb = "Made up."\ncategory = "cloud"\n')
        self.write()
        self.assertIn("aws = Shipping on AWS: Made up.", json.loads(self.clog.read_text().splitlines()[0])["prompt"])
        self.assertIn("the blog series must be empty or one of: aws", self.run_cli("blog", "1", "--series", "nope"))
        self.assertEqual(blog.get(db.connect(), 1)["series"], "")
        self.run_cli("blog", "1", "--live")
        out = self.run_cli("blog", "1", "--category", "cloud", "--series", "aws")
        self.assertIn("filed under cloud, series aws", out)
        self.assertIn("blog post updated at https://blogs.example.dev/p/how-demo-stopped-breaking/", out)
        md = (self.blog / "posts" / "how-demo-stopped-breaking.md").read_text()
        self.assertIn('category = "cloud"', md)
        self.assertIn('series = "aws"', md)
        self.assertEqual(blog.get(db.connect(), 1)["state"], "live")
        self.run_cli("blog", "1", "--series", "")          # taken out again
        self.assertNotIn("series =", (self.blog / "posts" / "how-demo-stopped-breaking.md").read_text())

    def test_publishing_puts_the_blog_post_live_first_once(self):
        ghlog = self.t / "gh.log"
        gh = self.t / "gh-site"
        gh.write_text(f"#!/bin/sh\necho \"$@\" >> {ghlog}\ncase \"$1\" in auth) echo tok;; *) echo PUBLIC;; esac\n")
        gh.chmod(0o755)
        os.environ["KIRTI_GH"] = str(gh)
        self.write()
        out = self.run_cli("publish", "1")
        self.assertIn("blog: live at https://blogs.example.dev/p/how-demo-stopped-breaking/", out)
        self.assertIn("posted", out)
        self.assertEqual(self.remote_log().splitlines()[0], "Post: How demo stopped breaking")
        md = (self.blog / "posts" / "how-demo-stopped-breaking.md").read_text()
        self.assertIn('category = "linux"', md)
        self.assertIn("cover = \"how-demo-stopped-breaking.png\"", md)
        self.assertTrue((self.blog / "posts" / "media" / "how-demo-stopped-breaking.png").exists())
        self.assertIn("how-demo-stopped-breaking", (self.blog / "docs" / "index.html").read_text())
        self.assertEqual(blog.get(db.connect(), 1)["state"], "live")
        self.assertIn("workflow run site-aws.yml -R Demo/demo-site", ghlog.read_text())   # the website rebuilds
        self.run_cli("publish", "2")   # the X version: the post is already live, nothing pushed again
        self.assertEqual(self.remote_log().count("Post:"), 1)
        self.assertEqual(ghlog.read_text().count("workflow run"), 1)

    def test_a_blog_post_that_wont_go_live_holds_the_version_and_clicks_nothing(self):
        self.write()
        os.environ["KIRTI_BLOG_LIVE"] = "0"
        out = self.run_cli("publish", "1")
        self.assertIn("didn't go live", out)
        p = db.post(db.connect(), 1)
        self.assertEqual(p["state"], "held")
        self.assertFalse(any(c["tool"] == "act" for c in self.calls()))
        self.assertIn("didn't go live", self.notes.read_text())
        os.environ["KIRTI_BLOG_LIVE"] = "1"   # the deploy caught up: pushed once, never twice
        self.run_cli("approve", "1")
        self.run_cli("publish", "1", "--force")
        self.assertEqual(self.remote_log().count("Post:"), 1)
        self.assertEqual(db.post(db.connect(), 1)["state"], "posted")

    def test_x_by_hand_sent_now_puts_the_blog_post_live_first(self):
        self.write()
        os.environ["KIRTI_X_ENABLED"] = "0"
        try:
            out = self.run_cli("publish", "2")   # the X version, by hand: the blog post goes live, then the hint
        finally:
            os.environ["KIRTI_X_ENABLED"] = "1"
        self.assertIn("blog: live at", out)
        self.assertEqual(self.remote_log().count("Post:"), 1)
        self.assertNotEqual(db.post(db.connect(), 2)["state"], "posted")   # it waits for mark-posted

    def test_a_dry_run_pushes_nothing(self):
        self.write()
        out = self.run_cli("publish", "1", "--dry-run")
        self.assertIn("would go live first", out)
        self.assertEqual(self.remote_log().count("Post:"), 0)

    def test_a_short_blog_post_or_a_long_linkedin_one_is_rewritten(self):
        short = dict(BLOGGED, blog=dict(BLOGGED["blog"], body="Too short."))
        long = dict(BLOGGED, linkedin="🧪 " + "word " * 300 + LINK)
        info = {"link": LINK, "base": "https://blogs.example.dev", "tool_link": "https://demo.example.dev/",
                "cats": {"linux": "Linux desktop"}}
        self.assertTrue(any("words" in e for e in writer.check(short, LINK, blog=info)))
        self.assertTrue(any("detail goes in the blog" in e for e in writer.check(long, LINK, blog=info)))
        stray = dict(BLOGGED, blog=dict(BLOGGED["blog"], body=BODY + "\nSee https://elsewhere.example.com/x\n"))
        self.assertTrue(any("elsewhere.example.com" in e for e in writer.check(stray, LINK, blog=info)))
        nolink = dict(BLOGGED, x="🧪 demo 0.2, no link")
        self.assertTrue(any("must end with the blog link" in e for e in writer.check(nolink, LINK, blog=info)))
        self.assertEqual(writer.check(BLOGGED, LINK, blog=info), [])

    def test_a_blog_post_the_builder_refuses_is_held_at_writing(self):
        self.drafts.write_text(json.dumps([dict(BLOGGED, blog=dict(BLOGGED["blog"], body=BODY + "\nBREAK\n"))]))
        self.write()
        self.assertIn("doesn't build", db.post(db.connect(), 1)["held_reason"])

    def test_slugs_never_collide(self):
        (self.blog / "posts" / "how-demo-stopped-breaking.md").write_text("taken")
        self.write()
        self.assertEqual(blog.get(db.connect(), 1)["slug"], "how-demo-stopped-breaking-2")

    def test_without_a_blog_repo_the_posts_link_the_tool(self):
        os.environ["KIRTI_BLOG_REPO"] = ""
        self.drafts.write_text(json.dumps([GOOD]))
        self.write()
        self.assertIsNone(blog.get(db.connect(), 1))
        self.assertIn("https://demo.example.dev/", db.post(db.connect(), 1)["text"])


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    unittest.main()
