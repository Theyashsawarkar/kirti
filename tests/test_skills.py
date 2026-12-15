"""Kīrti finds the skills it uses in vishvakarma, the one place they live, and never copies them."""
import os
import tempfile
import unittest
from pathlib import Path

from test_kirti import SKILLS

from kirti import skills


def _clear():
    skills.path.cache_clear()
    skills.module.cache_clear()


class Find(unittest.TestCase):
    def setUp(self):
        self.old = {k: os.environ.get(k) for k in ("KIRTI_SKILLS", "KIRTI_SKILL_AKARSHAN", "PATH", "HOME")}
        self.t = Path(tempfile.mkdtemp())
        os.environ["HOME"] = str(self.t)
        os.environ["PATH"] = str(self.t)           # no vishvakarma on PATH: only what the test sets
        _clear()

    def tearDown(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _clear()

    @unittest.skipUnless(SKILLS, "vishvakarma's skills aren't here")
    def test_the_store_is_used_as_it_is(self):
        os.environ["KIRTI_SKILLS"] = SKILLS
        self.assertEqual(skills.path("akarshan"), (Path(SKILLS) / "akarshan").resolve())
        mod = skills.module("akarshan")
        self.assertTrue(callable(mod.check) and callable(mod.render))
        self.assertIn("Percentages up front", skills.text("akarshan"))
        self.assertTrue(all(ok for _, ok, _ in skills.doctor()))

    def test_a_missing_skill_says_how_to_get_it(self):
        os.environ.pop("KIRTI_SKILLS", None)
        with self.assertRaisesRegex(skills.SkillError, "comes with vishvakarma"):
            skills.path("akarshan")
        self.assertFalse(any(ok for _, ok, _ in skills.doctor()))            # every skill missing, each named

    def test_an_older_skill_is_named_not_used(self):
        old = self.t / "akarshan"
        (old / "scripts").mkdir(parents=True)
        (old / "SKILL.md").write_text("---\nname: akarshan\n---\nOld.\n")
        (old / "scripts" / "hooks.py").write_text("def check(spec, facts):\n    return [], []\n")
        os.environ["KIRTI_SKILL_AKARSHAN"] = str(old)
        with self.assertRaisesRegex(skills.SkillError, "older than Kīrti needs .*render"):
            skills.module("akarshan")
