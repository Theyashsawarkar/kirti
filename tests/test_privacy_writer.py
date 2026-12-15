"""Privacy, the writer's and outreach's tool limits, the writing claim, harvest
edge cases. Fakes only (gh, claude, chromium, sutradhar), made-up words and
patterns, in a throwaway HOME."""
import fcntl
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from test_kirti import GOOD, Env, WriterEnv

from kirti import cli, db, harvest, paths, privacy, slots, writer

FILE_TOOLS = ("Read", "Write", "Edit", "Glob", "Grep", "MultiEdit", "NotebookEdit")


def bare_file_rules(allowed):
    """File-tool allow rules without a folder (they'd reach any file the session can)."""
    return [a for a in allowed if a.split("(")[0] in FILE_TOOLS and not a.endswith("/**)")]


def git(repo, *a, env=None):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout


class Privacy(Env):
    def setUp(self):
        super().setUp()
        self.priv = Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt"
        self.gitpat = Path(self.env["HOME"]) / ".config" / "git" / "private-patterns"
        self.gitpat.parent.mkdir(parents=True)

    def test_git_patterns_are_regexes_and_private_txt_is_literal(self):
        self.gitpat.write_text("# made up\nzork-[0-9]{3}\nplugh[[:digit:]]+\nbroken(paren\n\n")
        self.priv.write_text("a.b\n")
        self.assertEqual(privacy.count(), 4)
        self.assertTrue(privacy.matches("ticket ZORK-123 is done", secrets=False))
        self.assertTrue(privacy.matches("plugh42", secrets=False))
        self.assertTrue(privacy.matches("a (broken(paren) case", secrets=False))   # literal fallback
        self.assertTrue(privacy.matches("see a.b today", secrets=False))
        self.assertFalse(privacy.matches("axb", secrets=False))                    # private.txt is literal
        self.assertFalse(privacy.matches("zork-12 and plugh", secrets=False))

    def test_labels_never_carry_the_private_text(self):
        self.priv.write_text("Nowhere Widgets Ltd\n")
        labels = privacy.matches("I built it at nowhere widgets ltd")
        self.assertEqual(len(labels), 1)
        self.assertNotIn("Nowhere", " ".join(labels))
        self.assertNotIn("nowhere", " ".join(labels).lower())

    def test_symbols_at_the_edges_still_match_whole_words(self):
        self.priv.write_text("@madeuphandle\nc++ shop\n")
        self.assertTrue(privacy.matches("thanks @madeuphandle!", secrets=False))
        self.assertFalse(privacy.matches("thanks @madeuphandles", secrets=False))
        self.assertTrue(privacy.matches("at the c++ shop.", secrets=False))

    def test_secret_shapes(self):
        for text in ("mail me at someone@example.org", "token ghp_" + "a" * 36, "path /home/madeup/x",
                     "AKIA" + "A" * 16, "-----BEGIN OPENSSH PRIVATE KEY-----", "api_key" + " = " + "abcdefgh12345"):
            self.assertTrue(privacy.matches(text), text)
        self.assertEqual(privacy.matches("🧪 demo 0.2: https://demo.example.dev/ #OpenSource @demo"), [])

    def test_the_list_is_re_read_when_it_changes(self):
        self.priv.write_text("one\n")
        self.assertEqual(privacy.count(), 1)
        time.sleep(0.01)
        self.priv.write_text("one\ntwo words\n")
        self.assertEqual(privacy.count(), 2)

    def test_restore_rechecks_a_held_idea(self):
        self.priv.write_text("Nowhere Widgets Ltd\n")
        self.assertIn("held", self.run_cli("idea", "Lesson: caching at Nowhere Widgets Ltd"))
        out = self.run_cli("ideas", "--state", "held")
        self.assertIn("Lesson: caching", out)
        self.assertIn("No ideas waiting.", self.run_cli("ideas"))
        out = self.run_cli("restore", "1")
        self.assertIn("still held", out)
        self.assertNotIn("Nowhere", out)
        self.assertEqual(db.connect().execute("SELECT state FROM ideas").fetchone()[0], "held")
        self.priv.write_text("Somewhere Else\n")
        self.assertIn("back in the list", self.run_cli("restore", "1"))
        self.assertIn("Lesson: caching", self.run_cli("ideas"))

    def test_ideas_search_sort_and_states(self):
        con = db.connect()
        for title, state, score in (("Beta lesson", "waiting", 70), ("alpha release", "waiting", 85),
                                    ("Gamma note", "dropped", 60)):
            con.execute("INSERT INTO ideas(title,kind,score,state,created) VALUES(?,?,?,?,?)",
                        (title, "lesson", score, state, db.now()))
        con.commit()
        self.assertEqual(self.run_cli("ideas").splitlines()[0].split()[-2:], ["alpha", "release"])
        self.assertEqual(self.run_cli("ideas", "--sort", "name-desc").splitlines()[0].split()[-2:], ["Beta", "lesson"])
        self.assertIn("No ideas waiting match 'gamma'", self.run_cli("ideas", "gamma"))
        out = self.run_cli("ideas", "NOTE gamma", "--state", "all")
        self.assertIn("dropped", out)
        self.assertEqual(out.count("\n"), 1)


class Draft(WriterEnv):
    def harvested(self, kind="release"):
        self.run_cli("harvest")
        return db.connect().execute("SELECT id FROM ideas WHERE kind=?", (kind,)).fetchone()[0]

    def state(self, iid):
        return db.connect().execute("SELECT state FROM ideas WHERE id=?", (iid,)).fetchone()[0]

    def test_writer_has_no_bash_and_reads_only_the_repo(self):
        iid = self.harvested("lesson")
        self.run_cli("write", str(iid))
        call = json.loads(self.clog.read_text().splitlines()[0])
        argv = call["argv"]
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        self.assertFalse([a for a in argv if "Bash" in a or "Write" in a or "Edit" in a])
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--permission-mode")]
        self.assertEqual(allowed, [f"Read(/{self.repo.resolve()}/**)"])
        self.assertEqual(bare_file_rules(allowed), [])
        for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertNotIn("--mcp-config", argv)
        self.assertIn("<commits>", call["prompt"])        # Kīrti read the commits itself
        block = call["prompt"].split("<commits>")[1].split("</commits>")[0]
        self.assertIn("Lesson: measure before caching", block)

    def test_no_private_list_holds_every_draft(self):
        (Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt").unlink()
        out = self.run_cli("write", str(self.harvested()))
        self.assertIn(privacy.NO_PATTERNS, out)
        con = db.connect()
        self.assertEqual({r[0] for r in con.execute("SELECT state FROM posts")}, {"held"})
        self.assertFalse(self.sysd.exists())

    def test_a_private_word_on_the_card_holds_the_draft(self):
        bad = dict(GOOD, card={"title": "demo 0.2", "points": ["Built for Nowhere Widgets Ltd"]})
        self.drafts.write_text(json.dumps([bad, bad]))
        out = self.run_cli("write", str(self.harvested()))
        self.assertIn("held", out)
        self.assertIn("card point", out)
        self.assertNotIn("Nowhere", out)
        second = json.loads(self.clog.read_text().splitlines()[1])["prompt"]
        self.assertIn("private or secret", second)
        self.assertNotIn("Nowhere Widgets Ltd", second.split("Your last answer")[1])
        self.assertFalse(self.sysd.exists())

    def test_secrets_in_any_public_text_hold_the_draft(self):
        for field, value in (("x", "🧪 demo: ghp_" + "b" * 36 + "\nhttps://demo.example.dev/"),
                             ("topic", "demo from /home/madeup/src"),
                             ("card", {"title": "write to madeup@example.org", "points": []})):
            with self.subTest(field=field):
                bad = dict(GOOD, **{field: value})
                self.assertTrue(writer.check(bad, "https://demo.example.dev/"))
        self.assertEqual(writer.check(GOOD, "https://demo.example.dev/"), [])

    def test_junk_types_raise_a_write_error_never_a_crash(self):
        junk = dict(GOOD, linkedin=5, x=["a"])
        self.drafts.write_text(json.dumps([junk, junk]))
        iid = self.harvested()
        out = self.run_cli("write", str(iid))
        self.assertIn("EXIT 1", out)
        self.assertEqual(self.state(iid), "waiting")
        ev = db.connect().execute("SELECT data FROM events WHERE what='write failed'").fetchone()
        self.assertIn("malformed", json.loads(ev[0])["error"])
        self.assertEqual(db.connect().execute("SELECT COUNT(*) FROM posts").fetchone()[0], 0)
        with self.assertRaises(writer.WriteError):
            cli.write_idea(db.connect(), iid)

    def test_no_json_gets_one_more_try(self):
        self.drafts.write_text(json.dumps(["I can't do that today.", GOOD]))
        self.assertIn("scheduled", self.run_cli("write", str(self.harvested())))
        self.assertIn("one JSON object", json.loads(self.clog.read_text().splitlines()[1])["prompt"])

    def test_claude_failing_puts_the_idea_back(self):
        os.environ["FAKE_CLAUDE_EXIT"] = "3"
        self.old.setdefault("FAKE_CLAUDE_EXIT", None)
        iid = self.harvested()
        self.assertIn("EXIT 1", self.run_cli("write", str(iid)))
        self.assertEqual(self.state(iid), "waiting")

    def test_two_runs_never_write_one_idea_twice(self):
        iid = self.harvested()
        env = {**os.environ, "FAKE_CLAUDE_SLEEP": "1.5"}
        kirti = [sys.executable, str(HERE.parent / "bin" / "kirti"), "write", str(iid)]
        a = subprocess.Popen(kirti, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.6)
        b = subprocess.run(kirti, check=False, env=env, capture_output=True, text=True, timeout=60)
        out_a = a.communicate(timeout=60)
        self.assertEqual(a.returncode, 0, out_a)
        self.assertEqual(b.returncode, 1)
        self.assertIn("another run is writing it", b.stderr)
        self.assertEqual(len(self.clog.read_text().splitlines()), 1)
        self.assertEqual(db.connect().execute("SELECT COUNT(*) FROM posts").fetchone()[0], 2)
        self.assertEqual(self.state(iid), "written")

    def test_a_repo_gone_private_is_caught_right_before_writing(self):
        iid = self.harvested()
        os.environ["FAKE_VIS"] = "PRIVATE"
        self.assertIn("EXIT 1", self.run_cli("write", str(iid)))
        self.assertFalse(self.clog.exists())
        self.assertEqual(self.state(iid), "waiting")

    def test_two_ideas_one_tool_one_day_get_their_own_images(self):
        self.run_cli("harvest")
        ids = [r[0] for r in db.connect().execute("SELECT id FROM ideas WHERE state='waiting' ORDER BY id")][:2]
        for iid in ids:
            self.run_cli("write", str(iid), "--at", "draft")
        imgs = {r[0] for r in db.connect().execute("SELECT image FROM posts")}
        self.assertEqual(len(imgs), 4)                     # two stories, each LinkedIn and X its own
        self.assertTrue(all(Path(i).exists() for i in imgs))

    def test_the_logo_is_an_image_never_inline_svg(self):
        (self.repo / "assets").mkdir()
        (self.repo / "assets" / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>x()</script></svg>')
        self.run_cli("write", str(self.harvested()))
        page = (Path(db.post(db.connect(), 1)["image"]).parent / "linkedin.html").read_text()
        self.assertIn('src="data:image/svg+xml;base64,', page)
        self.assertNotIn("x()", page)        # the tool's own logo is never inlined (Kīrti's own charts are)
        self.assertNotIn("<script>x()", page)  # the logo's own script never gets in


class Harvest(WriterEnv):
    def test_dotted_repo_names_are_kept_and_the_answer_expires(self):
        calls = self.t / "gh.calls"
        gh = Path(os.environ["KIRTI_GH"])
        gh.write_text(f"#!/bin/sh\necho \"$@\" >> {calls}\ncase \"$1\" in auth) echo tok;; *) echo PUBLIC;; esac\n")
        git(self.repo, "remote", "set-url", "origin", "https://github.com/Theyashsawarkar/demo.js.git")
        con = db.connect()
        self.assertTrue(harvest.is_public(con, self.repo))
        self.assertIn("repo view Theyashsawarkar/demo.js ", calls.read_text())
        self.assertTrue(harvest.is_public(con, self.repo))
        self.assertEqual(calls.read_text().count("repo view"), 1)       # remembered
        old = (datetime.now() - timedelta(days=harvest.PUBLIC_DAYS + 1)).isoformat(timespec="seconds")
        db.set_setting(con, "public.theyashsawarkar/demo.js", f"yes {old}")
        self.assertTrue(harvest.is_public(con, self.repo))
        self.assertEqual(calls.read_text().count("repo view"), 2)       # expired: asked again
        self.assertTrue(harvest.is_public(con, self.repo, fresh=True))
        self.assertEqual(calls.read_text().count("repo view"), 3)

    def test_gh_hanging_counts_as_unknown_and_isnt_remembered(self):
        gh = Path(os.environ["KIRTI_GH"])
        gh.write_text("#!/bin/sh\nexec sleep 30\n")
        old, harvest.TIMEOUT = harvest.TIMEOUT, 0.3
        try:
            con = db.connect()
            self.assertFalse(harvest.is_public(con, self.repo))
            self.assertFalse([k for (k,) in con.execute("SELECT key FROM settings") if k.startswith("public.")])
        finally:
            harvest.TIMEOUT = old

    def test_one_more_release_reads_as_singular(self):
        git(self.repo, "tag", "v0.2.1")
        self.assertIn("demo v0.2.1 (and 1 release before it)", self.run_cli("harvest"))

    def test_tag_dates_compare_in_local_time(self):
        old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "Asia/Kolkata"
        time.tzset()
        try:
            git(self.repo, "tag", "-d", "v0.2.0")
            # 10:00 UTC is 15:30 in Kolkata: after a 12:00 local "last look", so it's new.
            when = "2026-12-01T10:00:00+00:00"
            git(self.repo, "tag", "-a", "v0.3.0", "-m", "0.3", env={"GIT_COMMITTER_DATE": when})
            con = db.connect()
            db.set_setting(con, "seen.demo", "2026-12-01T12:00:00")
            made = harvest.harvest(con, now=datetime(2026, 12, 2, 9, 0))
            self.assertIn("demo v0.3.0", [t for _, _, t in made])
        finally:
            if old_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old_tz
            time.tzset()

    def test_harvest_holds_ideas_naming_a_handle(self):
        (Path(self.env["XDG_CONFIG_HOME"]) / "kirti" / "private.txt").write_text("@madeuphandle\n")
        git(self.repo, "commit", "--allow-empty", "-m", "Tidy\n\nLesson: ask @madeuphandle first.")
        out = self.run_cli("harvest")
        self.assertIn("held (names something private): Lesson from demo", out)
        self.assertNotIn("madeuphandle", out)


class Outreach(Env):
    def setUp(self):
        super().setUp()
        self.net = self.t / "net"
        self.net.mkdir()
        self.skill = self.t / "skill"
        (self.skill / "scripts").mkdir(parents=True)
        toml = self.t / "network.toml"
        toml.write_text(f'data_dir = "{self.net}"\n')
        self.args = self.t / "claude.argv"
        fake = self.t / "claude"
        fake.write_text(f"""#!{sys.executable}
import json, os, sys
json.dump({{"argv": sys.argv[1:], "cwd": os.getcwd()}}, open({str(self.args)!r}, "w"))
open({str(self.net / 'contacted.csv')!r}, "w").write(
    "ts,platform,key,profile,name,headline,company,category,score,action,note,status,why\\n"
    "2026-12-03T10:00:00,linkedin,linkedin:zed-madeup,https://example.org/in/zed,Zed Madeup,CTO,Nowhere,founder,80,"
    "connect,,sent,made up\\n")
if os.environ.get("FAKE_CLAUDE_EXIT"):
    print("made-up failure", file=sys.stderr)
    sys.exit(2)
print(json.dumps({{"result": "Sent 1 request."}}))
""")
        fake.chmod(0o755)
        more = {"KIRTI_NETWORK_TOML": str(toml), "KIRTI_CLAUDE": str(fake), "KIRTI_NETWORK_SKILL": str(self.skill)}
        self.old.update({k: os.environ.get(k) for k in [*more, "FAKE_CLAUDE_EXIT"]})
        os.environ.update(more)

    def test_outreach_gets_only_what_the_skill_needs(self):
        self.assertIn("Sent 1 request", self.run_cli("outreach"))
        got = json.loads(self.args.read_text())
        argv, net, skill = got["argv"], self.net.resolve(), self.skill.resolve()
        self.assertEqual(Path(got["cwd"]).resolve(), net)
        for flag in ("--restricted", "--strict-mcp-config", "--disable-slash-commands"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertNotIn("Edit", argv[argv.index("--tools") + 1])
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertIn(f"Write(/{net}/**)", allowed)
        self.assertIn(f"Edit(/{net}/**)", allowed)   # Claude Code checks Write against Edit rules
        self.assertIn(f"Read(/{skill}/**)", allowed)
        self.assertEqual([a for a in allowed if a.startswith("Bash(")], [f"Bash({slots.kirti_cmd()} net-run:*)"])
        self.assertFalse({"Read", "Write", "Edit", "Glob", "Grep", "Skill", "mcp__sutradhar"} & set(allowed))
        self.assertEqual(bare_file_rules(allowed), [])
        self.assertIn(f"Read(/{net}/**)", allowed)
        mcp_tools = {a.removeprefix("mcp__sutradhar__") for a in allowed if a.startswith("mcp__")}
        self.assertEqual(mcp_tools, set(cli.OUTREACH_TOOLS))
        for never in ("eval_js", "cookies", "clipboard", "os_input", "history", "bookmarks", "downloads"):
            self.assertNotIn(never, mcp_tools)
        self.assertIn(f"Write(/{skill}/**)", argv[argv.index("--disallowedTools") + 1:])
        mcp = json.loads(argv[argv.index("--mcp-config") + 1])
        self.assertEqual(list(mcp["mcpServers"]), ["sutradhar"])
        self.assertFalse((paths.data_dir() / "outreach.lock").exists())

    def test_a_second_run_is_refused_while_one_holds_the_lock(self):
        lock = paths.data_dir() / "outreach.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write("4242 09:15")
            f.flush()
            out = self.run_cli("outreach")
        self.assertIn("EXIT", out)
        self.assertFalse(self.args.exists())

    def test_a_stale_lock_file_doesnt_block(self):
        lock = paths.data_dir() / "outreach.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("4242 09:15")   # left by a run that was killed: nobody holds it
        self.assertIn("Sent 1 request", self.run_cli("outreach"))

    def test_the_ledger_is_read_even_when_claude_fails(self):
        os.environ["FAKE_CLAUDE_EXIT"] = "1"
        import io
        from contextlib import redirect_stderr, redirect_stdout
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit):
            cli.main(["outreach"])
        self.assertIn("outreach stopped", err.getvalue())   # said on stderr, not stdout
        self.assertNotIn("outreach stopped", out.getvalue())
        names = [r["name"] for r in db.connect().execute("SELECT name FROM people")]
        self.assertEqual(names, ["Zed Madeup"])
        self.assertIn("Outreach stopped", self.notes.read_text())


if __name__ == "__main__":
    unittest.main()
