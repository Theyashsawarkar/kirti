"""Writing a story in stages (kirti/stages.py): each stage by its skill, checked, in the story's bundle."""
import json
import os

from test_blog import LINK, BlogEnv

from kirti import bundle, db, settings

FILLER = " ".join(["The made-up pipeline did a made-up thing, and here is why it mattered to the made-up team."] * 32)
STORY = {
    "kind": "speed", "about": "demo's made-up pipeline waits ~80% less", "audience": ["backend engineers"],
    "facts": [{"id": "f1", "claim": "Merge to live took 39–42 min before and 7.9 min after", "source": "CHANGELOG.md"},
              {"id": "f2", "claim": "The setup made about 236 databases a run", "source": "CHANGELOG.md"}],
    "measurements": [{"id": "m1", "what": "merge to live", "before": [39, 42], "after": [7.9], "unit": "min",
                      "better": "lower", "metric": "time", "fact": "f1", "how": "made-up runs"}],
    "counts": [{"what": "databases a run", "value": 236, "fact": "f2"}],
    "hook_assets": {"lesson": "one database per worker"}, "strength": {"novelty": 3, "stakes": 3, "proof": 4, "breadth": 3},
    "guesses": [], "private": []}
BLOG = {"title": "~80% less waiting on every merge", "summary": "A made-up pipeline, told in full.", "category": "linux",
        "series": "", "body": f"Every merge now waits ~80% less.\n\n## What broke\n\n{FILLER}\n\n## The fix\n\n{FILLER}\n\n"
                              f"It went from 39–42 min to 7.9 min on made-up runs.\n"}
HOOKS = {"kind": "speed", "heat": 1, "metric": "time",
         "titles": {"search": "A made-up CI, ~80% less waiting", "description": "A made-up pipeline, told in full.",
                    "og": "~80% less waiting on every merge"},
         "cover": {"mood": "green", "number": "~80%", "says": "less waiting", "headline": "One line, ~80% less waiting",
                   "chip": "one database per worker",
                   "visual": {"type": "bars", "items": [{"label": "before", "value": 39, "mood": "red"},
                                                        {"label": "now", "value": 7.9, "mood": "green", "text": "−80%"}]}}}
POSTS = {"linkedin": "Every merge now waits ~80% less. One line in a made-up setup made a database for each test file, "
                     "and none were dropped.\n\nThe tests weren't slow; their database was. It took 39–42 min; now 7.9.\n\n" + LINK,
         "x": "One line made ~236 databases a run. Merges now wait ~80% less.\n\n" + LINK}
STAGED = {"stages": {"facts": STORY, "blog": BLOG, "hooks": HOOKS, "posts": POSTS}}


class Staged(BlogEnv):
    def setUp(self):
        super().setUp()
        self.drafts.write_text(json.dumps([STAGED]))
        self.old.setdefault("KIRTI_DRAW_FIX", os.environ.get("KIRTI_DRAW_FIX"))
        os.environ["KIRTI_DRAW_FIX"] = json.dumps({"visual": "bars", "heat": 1})
        con = db.connect()
        db.set_setting(con, "writer", "staged")

    def write(self):
        self.run_cli("harvest")
        iid = db.connect().execute("SELECT id FROM ideas WHERE kind='release'").fetchone()[0]
        return iid, self.run_cli("write", str(iid), "--at", "draft")

    def test_a_story_is_written_stage_by_stage_into_its_bundle(self):
        iid, out = self.write()
        con = db.connect()
        posts = con.execute("SELECT * FROM posts ORDER BY id").fetchall()
        self.assertEqual(len(posts), 2, out)
        for p in posts:
            self.assertNotEqual(p["state"], "held", p["held_reason"])
        prompts = [json.loads(line)["prompt"] for line in self.clog.read_text().splitlines()]
        stages = sorted(p.split("\n", 1)[0] for p in prompts)
        self.assertEqual(stages, ["STAGE: blog", "STAGE: facts", "STAGE: hooks", "STAGE: posts"])
        facts_prompt = next(p for p in prompts if p.startswith("STAGE: facts"))
        self.assertIn("=== skill: tattvabodha ===", facts_prompt)
        self.assertIn("=== skill: maryada ===", facts_prompt)
        self.assertNotIn("=== skill: sukti ===", facts_prompt)         # each stage is told only its skills
        b = bundle.Bundle(f"idea-{iid}")
        self.assertEqual(sorted(b.manifest()["artefacts"]), ["blog", "draw", "facts", "hooks", "posts"])
        self.assertEqual(b.verify(), [])
        self.assertEqual(b.stale(), [])
        self.assertEqual(b.get("posts")["skill"], "sukti")
        src = json.loads(posts[0]["source"])
        self.assertEqual(src["bundle"], f"idea-{iid}")
        self.assertEqual(src["hooks"]["draw"]["visual"], {"value": "bars", "p": 1.0})   # the draw is logged

    def test_a_stage_that_breaks_the_rules_is_retried_then_held(self):
        bad = json.loads(json.dumps(STAGED))
        bad["stages"]["posts"]["linkedin"] = "It took 39 minutes, now 7.9. Follow for more!\n\n" + LINK
        self.drafts.write_text(json.dumps([bad]))
        self.write()
        p = db.connect().execute("SELECT * FROM posts ORDER BY id").fetchone()
        self.assertEqual(p["state"], "held")
        self.assertIn("posts:", p["held_reason"])
        tries = [line for line in self.clog.read_text().splitlines() if '"prompt": "STAGE: posts' in line]
        self.assertEqual(len(tries), 2)                                  # one more try, told the reasons
        self.assertIn("your last answer was refused", json.loads(tries[1])["prompt"])

    def test_the_setting_takes_only_its_choices(self):
        with self.assertRaises(ValueError):
            settings.SETTINGS["writer"].check("fast")


class Rewrite(Staged):
    def test_a_story_is_written_again_keeping_its_day_and_address(self):
        _iid, _ = self.write()
        con = db.connect()
        before = {p["id"]: dict(p) for p in con.execute("SELECT * FROM posts")}
        slug = con.execute("SELECT slug FROM blogs").fetchone()[0]
        url = "https://blogs.example.dev/p/" + slug + "/"
        again = json.loads(json.dumps(STAGED).replace(LINK, url))
        again["stages"]["posts"]["linkedin"] = again["stages"]["posts"]["linkedin"].replace("Every merge", "Each merge")
        self.drafts.write_text(json.dumps([again]))
        out = self.run_cli("rewrite", "1")
        self.assertIn("rewritten", out)
        con = db.connect()
        for p in con.execute("SELECT * FROM posts"):
            self.assertEqual(p["slot"], before[p["id"]]["slot"])                       # its day is kept
            self.assertTrue(p["image"].endswith(f"{p['site']}.png"), p["image"])
        li = con.execute("SELECT text FROM posts WHERE site='linkedin'").fetchone()[0]
        self.assertTrue(li.startswith("Each merge"))
        b = con.execute("SELECT * FROM blogs").fetchone()
        self.assertEqual(b["slug"], slug)                                              # its address is kept
        self.assertTrue(b["og"].endswith("og.png"))
        self.assertEqual(b["seo_title"], "A made-up CI, ~80% less waiting")

    def test_a_rewrite_keeps_its_category_whatever_the_model_answers(self):
        self.write()
        con = db.connect()
        slug, cat = con.execute("SELECT slug, category FROM blogs").fetchone()
        url = "https://blogs.example.dev/p/" + slug + "/"
        again = json.loads(json.dumps(STAGED).replace(LINK, url))
        again["stages"]["blog"]["category"] = "not-a-category"
        self.drafts.write_text(json.dumps([again]))
        self.assertIn("rewritten", self.run_cli("rewrite", "1"))
        self.assertEqual(db.connect().execute("SELECT category FROM blogs").fetchone()[0], cat)


class Hardening(Staged):
    def test_a_rewrite_that_fails_puts_the_story_back_exactly(self):
        self.write()
        con = db.connect()
        before = {p["id"]: (p["state"], p["scheduler"], p["text"]) for p in con.execute("SELECT * FROM posts")}
        bad = json.loads(json.dumps(STAGED))
        bad["stages"]["posts"]["x"] = "It took 39 minutes, now 7.9. Follow for more!"   # refused at every try
        self.drafts.write_text(json.dumps([bad]))
        out = self.run_cli("rewrite", "1")
        self.assertIn("wasn't changed", out)
        after = {p["id"]: (p["state"], p["scheduler"], p["text"]) for p in db.connect().execute("SELECT * FROM posts")}
        self.assertEqual(after, before)

    def test_a_story_partly_out_or_due_soon_isnt_rewritten(self):
        self.write()
        con = db.connect()
        con.execute("UPDATE posts SET state='posted' WHERE id=2")
        con.commit()
        self.assertIn("already (partly) out", self.run_cli("rewrite", "1"))
        con.execute("UPDATE posts SET state='scheduled', slot=? WHERE story=1",
                    ((__import__("datetime").datetime.now() + __import__("datetime").timedelta(minutes=10)).isoformat(timespec="minutes"),))
        con.commit()
        self.assertIn("too soon", self.run_cli("rewrite", "1"))

    def test_a_private_word_on_any_platforms_cover_is_held(self):
        priv = self.t / "config" / "kirti"
        priv.mkdir(parents=True, exist_ok=True)
        (priv / "private.txt").write_text("Made-up Corp\n")
        leak = json.loads(json.dumps(STAGED))
        leak["stages"]["hooks"]["platforms"] = {"linkedin": {"headline": "Made-up Corp waits less"}}
        self.drafts.write_text(json.dumps([leak]))
        self.write()
        p = db.connect().execute("SELECT * FROM posts ORDER BY id").fetchone()
        self.assertEqual(p["state"], "held")

    def test_a_malformed_answer_is_retried_not_a_crash(self):
        bad = json.loads(json.dumps(STAGED))
        bad["stages"]["hooks"] = {"cover": "oops"}
        self.drafts.write_text(json.dumps([bad]))
        _, out = self.write()
        self.assertNotIn("Traceback", out)
        p = db.connect().execute("SELECT * FROM posts ORDER BY id").fetchone()
        self.assertEqual(p["state"], "held")

    def test_a_rewrite_whose_run_died_is_put_back(self):
        self.write()
        con = db.connect()
        before = {p["id"]: (p["state"], p["scheduler"]) for p in con.execute("SELECT * FROM posts")}
        reason = "being written again (kirti rewrite) [run 999999]"
        con.execute("UPDATE posts SET state='held', held_reason=?", (reason,))
        con.commit()
        self.assertIn("being written again", self.run_cli("approve", "1"))      # refused while held by a rewrite
        d = self.t / "data" / "kirti" / "rewriting"
        d.mkdir(parents=True, exist_ok=True)
        (d / "1.json").write_text(json.dumps({"pid": 999999, "start": "1", "reason": reason,
                                              "snap": {str(k): [s, sc, ""] for k, (s, sc) in before.items()}}))
        from kirti import cli
        cli.recover_stale(db.connect())
        after = {p["id"]: (p["state"], p["scheduler"]) for p in db.connect().execute("SELECT * FROM posts")}
        self.assertEqual(after, before)
        self.assertFalse((d / "1.json").exists())
