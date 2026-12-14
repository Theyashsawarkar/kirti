"""Briefs (a work story told from files, not a tool repo) and wins (private achievement notes).
Made-up words only; the blog is test_blog's made-up repo with a bare remote."""
import json
from pathlib import Path

from test_blog import BODY, BlogEnv

from kirti import blog, brief, db, paths, wins

LINK = "https://blogs.example.dev/p/SLUG/"
WORK_BODY = BODY.replace("More at https://demo.example.dev/ and https://github.com/Theyashsawarkar/demo.\n", "")
WORK = {"topic": "CI got five times faster",
        "linkedin": "🚀 Our CI took 40 minutes from merge to live. Now it takes 8.\n\nWhat was wrong:\n" + LINK + "\n\n#DevOps",
        "x": "🚀 Merge to live: 40 min → 8.\n\n" + LINK,
        "card": {"title": "CI: 40 min to 8", "points": ["One database per worker", "Two shards", "Tested images only"]},
        "cover": {"big": "40 → 8", "sub": "minutes from merge to live", "title": "Our CI took 40 minutes. Now it takes 8.", "mood": "green",
                  "fix": "", "chart": {"type": "bars", "title": "Merge to live", "rows": [{"label": "CI", "before": 40, "before_text": "40 min", "after": 8, "after_text": "8 min"}]}},
        "image": "card", "facts": ["40 -> 8 min, report.txt"], "guesses": [],
        "blog": {"title": "How our CI got five times faster", "summary": "A made-up pipeline, told in full.",
                 "category": "ai", "body": WORK_BODY},
        "achievements": [{"title": "Made a made-up CI five times faster", "detail": "Found the test database leak.",
                          "metrics": ["merge to live 40 -> 8 min"], "tags": ["CI/CD", "Testing"]},
                         "not an object is still noted", {"title": ""}, 7]}
REPORT = """<html><head><style>body{color:red}</style><script>alert(1)</script></head>
<body><h1>CI before vs now</h1><table><tr><th>Before</th><th>Now</th></tr><tr><td>40 min</td><td>8 min</td></tr></table>
<p>Made-up Corp's pipeline &amp; more</p></body></html>"""


class Briefs(BlogEnv):
    def setUp(self):
        super().setUp()
        self.drafts.write_text(json.dumps([WORK]))
        self.report = self.t / "report.html"
        self.report.write_text(REPORT)
        self.png = self.t / "chart.png"
        self.png.write_bytes(b"\x89PNG\r\n\x1a\nmade-up")

    def brief_idea(self, *more):
        out = self.run_cli("idea", "CI five times faster\nmerge to live 40 -> 8 min", "--file", str(self.report), *more)
        self.assertIn("with a brief", out)
        return db.connect().execute("SELECT * FROM ideas ORDER BY id DESC").fetchone()

    def test_html_becomes_readable_text(self):
        t = brief.text_of_html(REPORT)
        self.assertNotIn("alert", t)
        self.assertNotIn("color:red", t)
        self.assertIn("40 min | 8 min", t)
        self.assertIn("Made-up Corp's pipeline & more", t)

    def test_a_brief_is_copied_private_with_a_text_copy(self):
        idea = self.brief_idea("--image", str(self.png))
        folder = brief.folder_of(idea)
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(sorted(brief.readable(folder)), ["report.txt"])   # the .txt, not the markup or site.toml
        self.assertEqual(brief.image_of(idea).name, "image.png")
        self.assertEqual(idea["state"], "waiting")

    def test_a_missing_or_binary_file_is_refused(self):
        self.assertIn("no file", self.run_cli("idea", "x", "--file", str(self.t / "nope.html")))
        self.assertIn("takes text files", self.run_cli("idea", "x", "--file", str(self.png)))
        self.assertEqual(db.connect().execute("SELECT COUNT(*) FROM ideas").fetchone()[0], 0)

    def test_a_work_idea_without_a_brief_still_isnt_written(self):
        self.run_cli("idea", "Lesson from work")
        self.assertIn("needs a brief", self.run_cli("write", "1", "--at", "draft"))

    def test_a_brief_is_written_into_a_blog_first_story_with_wins(self):
        idea = self.brief_idea("--image", str(self.png))
        out = self.run_cli("write", str(idea["id"]), "--at", "draft")
        self.assertIn("2 win(s) noted", out)
        call = json.loads(self.clog.read_text().splitlines()[0])
        self.assertEqual(call["cwd"], str(brief.folder_of(idea)))       # it reads the brief's folder only
        self.assertIn("report.txt", call["prompt"])
        self.assertIn("Never name the employer", call["prompt"])
        self.assertIn('"achievements"', call["prompt"])
        con = db.connect()
        b = blog.get(con, 1)
        self.assertEqual((b["state"], b["tool"]), ("draft", ""))
        self.assertTrue(b["cover"].endswith("cover.png"))               # its hook cover
        self.assertIn("40 → 8", (Path(b["cover"]).parent / "cover.html").read_text())
        for p in con.execute("SELECT * FROM posts").fetchall():
            self.assertNotEqual(p["state"], "held", p["held_reason"])
            self.assertIn("/p/how-our-ci-got-five-times-faster/", p["text"])
        ws = wins.rows(con)
        self.assertEqual(sorted(w["title"] for w in ws), ["Made a made-up CI five times faster",
                                                         "not an object is still noted"])
        self.assertEqual({w["story"] for w in ws}, {1})
        self.assertIn("merge to live 40 -> 8 min", ws[-1]["metrics"] + ws[0]["metrics"])

    def test_a_brief_post_naming_something_private_is_held(self):
        paths.config_dir().mkdir(parents=True, exist_ok=True)
        with open(paths.config_dir() / "private.txt", "a") as f:
            f.write("Made-up Corp\n")
        leak = dict(WORK, x="🚀 Made-up Corp's CI: 40 → 8 min.\n\n" + LINK)
        self.drafts.write_text(json.dumps([leak, leak]))
        idea = self.brief_idea()
        self.run_cli("write", str(idea["id"]), "--at", "draft")
        states = {r["state"] for r in db.connect().execute("SELECT state FROM posts")}
        self.assertEqual(states, {"held"})

    def test_the_blog_post_goes_live_on_its_own(self):
        idea = self.brief_idea()
        self.run_cli("write", str(idea["id"]), "--at", "draft")
        out = self.run_cli("blog", "1", "--live")
        self.assertIn("live at https://blogs.example.dev/p/how-our-ci-got-five-times-faster/", out)
        self.assertIn("Post: How our CI got five times faster", self.remote_log())
        con = db.connect()
        self.assertEqual(blog.get(con, 1)["state"], "live")
        self.assertEqual({r["state"] for r in con.execute("SELECT state FROM posts")}, {"draft"})   # posts wait

    def test_the_daily_run_picks_a_brief(self):
        self.brief_idea()
        con = db.connect()
        row = con.execute("SELECT * FROM ideas WHERE state='waiting' AND score>=60 "
                          "AND json_extract(source,'$.brief') IS NOT NULL").fetchone()
        self.assertIsNotNone(row)


class Wins(BlogEnv):
    def test_add_search_sort_export_drop(self):
        self.run_cli("win", "Cut CI from 41 to 8 min", "--metric", "41 -> 8 min", "--tag", "CI/CD", "--day", "2026-12-10")
        self.run_cli("win", "Moved production to ARM", "--metric", "cost -77%", "--tag", "AWS", "--day", "2026-11-20")
        self.run_cli("win", "cut ci from 41 to 8 min", "--day", "2026-12-10")   # same day, same title: once
        out = self.run_cli("wins")
        self.assertIn("2 win(s), newest first", out)
        self.assertLess(out.index("Cut CI"), out.index("Moved production"))
        out = self.run_cli("wins", "--sort", "oldest")
        self.assertLess(out.index("Moved production"), out.index("Cut CI"))
        self.assertIn("Moved production", self.run_cli("wins", "--search", "ARM moved"))
        self.assertNotIn("Moved production", self.run_cli("wins", "--search", "ci 8"))
        self.assertIn("cost -77%", self.run_cli("wins", "--tag", "aws"))
        self.assertIn("No wins with “nothing here”", self.run_cli("wins", "--search", "nothing here"))
        md = self.run_cli("wins", "--export", "md")
        self.assertIn("## Cut CI from 41 to 8 min", md)
        self.assertIn("- 41 -> 8 min", md)
        self.assertEqual(len(json.loads(self.run_cli("wins", "--export", "json"))), 2)
        self.run_cli("win-drop", "1")
        self.assertNotIn("Cut CI", self.run_cli("wins"))

    def test_a_bad_day_or_title_is_refused(self):
        self.assertIn("EXIT", self.run_cli("win", "x", "--day", "yesterday"))
        self.assertIn("needs a title", self.run_cli("win", "   "))
        self.assertIn("No wins yet", self.run_cli("wins"))


class OldStore(BlogEnv):
    def test_a_store_from_before_wins_gets_the_table(self):
        con = db.connect()
        con.execute("DROP TABLE wins")
        con.execute("PRAGMA user_version=3")
        con.commit()
        con.close()
        self.run_cli("win", "Made-up win")
        self.assertIn("Made-up win", self.run_cli("wins"))
