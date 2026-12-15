"""ānvīkṣikī's loops in Kīrti: readings kept as snapshots, the weekly fit, the monthly research register."""

from test_kirti import Env

from kirti import db, learning, research, tracker


class Learning(Env):
    def post(self, con, site, day, draw):
        pid = db.add_post(con, topic="t", site=site, text="x", state="posted",
                          source={"hooks": {"draw": {k: {"value": v, "p": 0.25} for k, v in draw.items()}}})
        con.execute("UPDATE posts SET posted_at=? WHERE id=?", (f"{day}T10:00:00", pid))
        con.commit()
        return pid

    def test_every_reading_is_kept_and_the_fit_uses_the_72_hour_one(self):
        con = db.connect()
        pid = self.post(con, "linkedin", "2026-12-01", {"frame": "share", "heat": 1})
        p = db.post(con, pid)
        for hours, views in ((24, 50), (70, 120), (160, 200)):
            con.execute("UPDATE posts SET posted_at=? WHERE id=?",
                        ((__import__("datetime").datetime.now() - __import__("datetime").timedelta(hours=hours)).isoformat(timespec="seconds"), pid))
            tracker.record(con, db.post(con, pid), {"views": views, "likes": 3, "comments": 1, "reposts": 0})
        con.commit()
        rows = con.execute("SELECT hours, views FROM outcomes WHERE post=? ORDER BY hours", (pid,)).fetchall()
        self.assertEqual([r[1] for r in rows], [50, 120, 200])          # never overwritten
        out = learning.outcomes(con)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["metric"], (3 + 3) / 120 * 1000)    # the reading nearest 72 h
        self.assertEqual(out[0]["choices"], {"frame": "share", "heat": 1})
        state = learning.learn(con)
        self.assertEqual(state["linkedin"]["posts"], 1)
        self.assertTrue((self.t / "data" / "kirti" / "anvikshiki-state.json").exists())
        self.assertIsNotNone(p)


class Research(Env):
    def test_findings_are_graded_kept_once_and_never_touch_a_skill(self):
        good = {"claim": "A made-up randomised finding", "source": "https://example.org/paper", "published": "2026",
                "design": "randomised", "directness": "LinkedIn, developers", "n": "12000", "replicated": "no",
                "grade": "moderate", "skills": ["akarshan"], "proposal": "Test a made-up frame", "contradicts": ""}
        junk = {"claim": "no source", "grade": "high"}
        calls = []

        def ask(cmd):
            calls.append(cmd)
            return {"findings": [good, junk, dict(good)]}

        new, out = research.run(ask)
        self.assertEqual(len(new), 1)                                    # the junk and the duplicate are dropped
        self.assertIn("Test a made-up frame", out.read_text())
        cmd = calls[0]
        self.assertIn("WebSearch", cmd)
        self.assertFalse(any(a.startswith(("Write", "Edit", "Bash")) for a in cmd))   # it can't write anything
        new2, _ = research.run(ask)
        self.assertEqual(new2, [])                                       # known sources aren't added twice
        reg = research.load_register()
        self.assertEqual(len(reg["findings"]), 1)
        self.assertEqual(len(reg["runs"]), 2)


class Readings(Env):
    def test_readings_without_views_or_too_late_are_never_used(self):
        con = db.connect()
        pid = db.add_post(con, topic="t", site="x", text="x", state="posted",
                          source={"draw": {"x": {"frame": {"value": "share", "p": 0.25}}}})
        con.execute("UPDATE posts SET posted_at='2026-12-01T10:00:00' WHERE id=?", (pid,))
        for hours, views in ((72, 0), (400, 900)):
            con.execute("INSERT INTO outcomes(post,site,hours,views,likes,comments,reposts,taken) VALUES(?,?,?,?,?,?,?,?)",
                        (pid, "x", hours, views, 3, 0, 0, "2026-12-04T10:00:00"))
        con.commit()
        self.assertEqual(learning.outcomes(con), [])
        con.execute("INSERT INTO outcomes(post,site,hours,views,likes,comments,reposts,taken) VALUES(?,?,?,?,?,?,?,?)",
                    (pid, "x", 70, 300, 3, 0, 0, "2026-12-04T08:00:00"))
        con.commit()
        out = learning.outcomes(con)
        self.assertEqual(out[0]["choices"], {"frame": "share"})                # the draw saved with the version
