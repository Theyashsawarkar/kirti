"""One Kīrti run in the browser at a time, however many are due the same minute."""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from kirti import sutra  # noqa: E402


class Turns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {"XDG_DATA_HOME": self.tmp.name, "KIRTI_DATA": self.tmp.name, "FAKE_LOG": f"{self.tmp.name}/log",
               "KIRTI_SUTRADHAR": f"{sys.executable} {HERE / 'fake_sutradhar.py'}"}
        old = {k: os.environ.get(k) for k in (*env, "FAKE_DIE")}
        os.environ.update(env)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])

    def test_two_runs_take_turns(self):
        inside, most, order = [], [], []

        def run(name):
            with sutra.Browser() as b:
                inside.append(name)
                most.append(len(inside))
                b.open("https://example.org/")
                time.sleep(0.3)
                order.append(name)
                inside.remove(name)
        ts = [threading.Thread(target=run, args=(n,)) for n in "abc"]
        for t in ts:
            t.start()
        for t in ts:
            t.join(30)
        self.assertEqual((max(most), sorted(order)), (1, ["a", "b", "c"]))

    def test_a_run_that_fails_gives_its_turn_back(self):
        os.environ["FAKE_DIE"] = "tab_open"
        with self.assertRaises(sutra.SutraError):
            with sutra.Browser() as b:
                b.open("https://example.org/")
        os.environ.pop("FAKE_DIE")
        os.environ["KIRTI_SUTRADHAR"] = "/nonexistent"
        with self.assertRaises(sutra.SutraError):
            sutra.Browser().start()
        os.close(sutra._take_turn(0))     # free at once

    def test_waiting_ends_with_the_run_s_own_deadline(self):
        held = sutra._take_turn(0)
        self.addCleanup(os.close, held)
        t = time.monotonic()
        with self.assertRaisesRegex(sutra.SutraError, "another Kīrti run"):
            sutra.Browser(deadline=time.monotonic() + sutra.CLOSE_MARGIN + 1).start()
        self.assertLess(time.monotonic() - t, 4)


if __name__ == "__main__":
    unittest.main()
