"""kirti/akarshan.py is vishvakarma's akarshan skill script, copied (scripts/vendor-akarshan.sh)."""
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent.parent / "vishvakarma" / "skills" / "akarshan" / "scripts" / "hooks.py"


class Vendored(unittest.TestCase):
    @unittest.skipUnless(SKILL.is_file(), "vishvakarma isn't checked out beside Kīrti")
    def test_the_copy_matches_the_skill(self):
        mine = (HERE.parent / "kirti" / "akarshan.py").read_text().split("\n", 1)[1]
        theirs = SKILL.read_text()
        theirs = theirs.split("\n", 1)[1] if theirs.startswith("#!") else theirs
        self.assertEqual(mine, theirs, "run scripts/vendor-akarshan.sh")

    def test_its_fonts_are_kirtis(self):
        from kirti import akarshan
        self.assertTrue((akarshan.FONTS / "caveat-latin.woff2").is_file())
