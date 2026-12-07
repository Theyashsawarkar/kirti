"""The tester's round-3 findings (agni-pariksha): each test fails now, for the reason named.
Made-up data only; the same stand-ins as test_kirti.py (no browser, timers or screen)."""
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_kirti import Env

from kirti import cli, db, slots


class TesterRound3(Env):
    def _missed(self, hours_ago):
        """Two LinkedIn posts whose slots passed `hours_ago` hours ago while the laptop slept
        (their timers haven't run yet: on resume systemd fires both at once)."""
        con = db.connect()
        slot = (datetime.now() - timedelta(hours=hours_ago)).replace(second=0, microsecond=0)
        ids = []
        for n in (1, 2):
            when = slot - timedelta(days=n - 1)
            ids.append(db.add_post(con, topic=f"made-up {n}", site="linkedin", text=f"A made-up post {n}.",
                                   state="scheduled", slot=when.isoformat(timespec="minutes"), scheduler="kirti"))
        con.close()
        return ids, slot

    def test_resume_inside_the_grace_doesnt_hold_the_other_post_about_to_go_out(self):
        # Suspended over a slot, resumed 2.5 h later (inside late_grace_hours = 3): its timer posts it
        # now. /proc/uptime counts the suspend (CLOCK_BOOTTIME), so the 30-minute guard doesn't apply,
        # and any kirti run that sweeps first (another post's timer, the daily run, `kirti status`)
        # holds it at 2 h: a post about to go out is held instead.
        (a, _b), slot = self._missed(2.5)
        with mock.patch.object(cli, "_uptime", return_value=6 * 3600.0):
            self.run_cli("status")   # anything that runs on resume before its own timer
            self.assertEqual(db.post(db.connect(), a)["state"], "scheduled",
                             "a post inside late_grace_hours was held before its own timer could post it")
            self.run_cli("publish", "--timer", f"{a}-{slots.stamp(slot)}")
        self.assertEqual(db.post(db.connect(), a)["state"], "posted")

    def test_a_slot_slept_through_moves_on_even_when_another_run_sweeps_first(self):
        # README: "A slot the laptop slept through isn't posted late at night: Kīrti moves it to the next
        # free slot and tells you." After a long suspend both posts' timers fire at resume; the first
        # run's sweep holds the other one (exclude= only spares its own post), so it's held for the
        # user to approve instead of moved.
        (a, b), slot = self._missed(8)
        b_slot = db.post(db.connect(), b)["slot"]
        with mock.patch.object(cli, "_uptime", return_value=3 * 86400.0):
            self.run_cli("publish", "--timer", f"{a}-{slots.stamp(slot)}")
            self.run_cli("publish", "--timer", f"{b}-{slots.stamp(datetime.fromisoformat(b_slot))}")
        con = db.connect()
        self.assertEqual([con.execute("SELECT state FROM posts WHERE id=?", (i,)).fetchone()[0] for i in (a, b)],
                         ["scheduled", "scheduled"], "both slept-through posts should move to their next slots")
