"""A timer's bare PATH still finds the user's own tools (sutradhar, claude live in ~/.local/bin)."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kirti import paths


class UserBin(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("PATH")

    def tearDown(self):
        os.environ["PATH"] = self.old

    def test_a_bare_path_gets_local_bin_last(self):
        os.environ["PATH"] = "/usr/bin:/bin"
        paths.user_bin_on_path()
        self.assertEqual(os.environ["PATH"], "/usr/bin:/bin:" + str(Path.home() / ".local" / "bin"))

    def test_a_path_that_has_it_is_left_alone(self):
        here = str(Path.home() / ".local" / "bin") + ":/usr/bin"
        os.environ["PATH"] = here
        paths.user_bin_on_path()
        self.assertEqual(os.environ["PATH"], here)


if __name__ == "__main__":
    unittest.main()
