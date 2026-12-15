"""Posting times vary day to day (sahaja), inside the window, the same for both sites on a story's day."""
import os
from datetime import datetime

from test_kirti import Env

from kirti import db, slots


class VaryTime(Env):
    def setUp(self):
        super().setUp()
        os.environ["KIRTI_VARY_TIME"] = "on"

    def test_times_vary_inside_the_window_and_both_sites_match(self):
        con = db.connect()
        after = datetime(2026, 12, 1, 6, 0)
        li = slots.free_slots(con, "linkedin", after=after, n=12)
        x = slots.free_slots(con, "x", after=after, n=12)
        self.assertEqual(li, x)                                          # one story, one time, both sites
        times = {s.strftime("%H:%M") for s in li}
        self.assertGreaterEqual(len(times), 4)                           # not the same minute every day
        for s in li:
            self.assertTrue((9, 15) <= (s.hour, s.minute) <= (11, 15), s)
            self.assertEqual(s.minute % 15, 0)                           # X's picker: quarter hours

    def test_off_keeps_the_set_minute(self):
        os.environ["KIRTI_VARY_TIME"] = "off"
        con = db.connect()
        li = slots.free_slots(con, "linkedin", after=datetime(2026, 12, 1, 6, 0), n=5)
        self.assertEqual({s.strftime("%H:%M") for s in li}, {"10:00"})

    def test_a_set_time_off_the_quarter_still_gives_quarter_hours(self):
        con = db.connect()
        db.set_setting(con, "slot.x", "10:05")
        db.set_setting(con, "slot.linkedin", "10:05")
        for s in slots.free_slots(con, "x", after=datetime(2026, 12, 1, 6, 0), n=10):
            self.assertEqual(s.minute % 15, 0, s)
