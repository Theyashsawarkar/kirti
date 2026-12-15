"""The window's logic without GTK (kirti/model.py): stories and their states, the
lists' filter + search + sort, Home's numbers, the reach series, Home's keyboard,
the Settings fields, the post checks, which links may open. Made-up data only."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from kirti import infographic, writer
from kirti import model as M

NOW = datetime(2026, 12, 3, 12, 0)


def post(pid, site="linkedin", state="draft", story=None, topic="A made-up post", text="Made-up words.", slot="",
         posted_at="", views=None, tool="vyom", image="", reply="", url="", curve=None):
    m = {} if views is None else {"views": views, "likes": 1, "comments": 0, "reposts": 0, **({"curve": curve} if curve else {})}
    return {"id": pid, "site": site, "state": state, "story": story or pid, "topic": topic, "text": text, "slot": slot,
            "posted_at": posted_at, "metrics": json.dumps(m), "tool": tool, "kind": "release", "image": image, "reply": reply,
            "url": url, "source": "{}", "held_reason": "", "error": "", "scheduler": "kirti"}


def person(key, status="sent", category="founder", site="linkedin", name="", first_ts="2026-12-01T10:00:00", score=60):
    return {"key": key, "platform": site, "profile": "", "name": name or key.split(":")[-1], "headline": "CTO · a made-up startup",
            "company": "Nowhere", "category": category, "score": score, "why": "made up",
            "action": "follow" if site == "x" else "connect", "status": status, "note": "", "first_ts": first_ts,
            "last_ts": first_ts}


def idea(iid, title, state="waiting", kind="release", score=70, created="2026-12-01T10:00:00", tool="vyom", detail=""):
    return {"id": iid, "title": title, "detail": detail, "kind": kind, "tool": tool, "score": score, "state": state,
            "created": created, "source": "{}"}


class Stories(unittest.TestCase):
    def test_a_story_is_its_worst_state_and_unsure_needs_you(self):
        s = M.stories([post(1, state="posted", posted_at="2026-12-01T09:00"), post(2, "x", "unsure", story=1)])[0]
        self.assertEqual(s.state(), "unsure")
        self.assertTrue(s.needs_you())
        s = M.stories([post(3, state="scheduled", slot="2026-12-20T09:00"), post(4, "x", "failed", story=3)])[0]
        self.assertEqual(s.state(), "failed")

    def test_subtitle_leaves_out_empty_and_repeated_parts(self):
        s = M.stories([{**post(1, tool=""), "kind": "work"}])[0]
        self.assertEqual(s.subtitle(), "work")
        s = M.stories([{**post(2), "source": json.dumps({"tag": "v1.2.0"})}])[0]
        self.assertEqual(s.subtitle(), "vyom · v1.2.0")

    def test_post_list_filters_searches_and_sorts(self):
        posts = [post(1, topic="Bravo panels", state="draft"),
                 post(2, topic="alpha keys", state="posted", posted_at="2026-11-20T09:00", views=900),
                 post(3, topic="Charlie phone", state="scheduled", slot="2026-12-28T09:00"),
                 post(4, topic="Delta skipped", state="skipped")]
        st = M.stories(posts)
        self.assertEqual([s.id for s in M.post_list(st, "all", "", "name")], [2, 1, 3])
        self.assertEqual([s.id for s in M.post_list(st, "all", "", "name-desc")], [3, 1, 2])
        self.assertEqual(M.post_list(st, "all", "", "smart")[0].id, 1)    # what needs you first
        self.assertEqual([s.id for s in M.post_list(st, "need")], [1])
        self.assertEqual([s.id for s in M.post_list(st, "skipped")], [4])
        self.assertEqual([s.id for s in M.post_list(st, "all", "KEYS alpha")], [2])      # any order, any case
        self.assertEqual([s.id for s in M.post_list(st, "posted", "panels")], [])      # search and filter combine
        self.assertEqual(M.post_list(st, "all", "", "reach")[0].id, 2)

    def test_checks_use_the_writers_limits_and_x_weight(self):
        link = "https://example.org/" + "a" * 100
        x = post(1, "x", text="Short words " + link)
        first = M.checks(x)[0]
        self.assertTrue(first[0])
        self.assertIn(f"{writer.x_weight(x['text'])} of {writer.X_LIMIT}", first[1])
        long_li = post(2, text="word " * 700)
        self.assertFalse(M.checks(long_li)[0][0])
        self.assertIsNone(M.checks(post(3))[1][0])     # no image: worth a look, not an error


class Round2(unittest.TestCase):
    def test_a_card_names_each_version_when_they_differ_and_unsure_comes_first(self):
        s = M.stories([post(1, state="unsure"), post(2, "x", "failed", story=1)])[0]
        self.assertEqual(s.state(), "unsure")
        self.assertEqual(s.needs_line(), ("unsure", "LinkedIn: check it · X: failed"))
        s = M.stories([post(3, state="draft"), post(4, "x", "draft", story=3)])[0]
        self.assertEqual(s.needs_line(), ("draft", "waiting for your OK"))
        self.assertIsNone(M.stories([post(5, state="posted", posted_at="2026-12-01T09:00")])[0].needs_line())

    def test_short_drops_harvest_boilerplate_and_keeps_tool_names(self):
        self.assertEqual(M.short("kendra v1.6.0 (and 2 releases before it)"), "Release: kendra v1.6.0")
        self.assertEqual(M.short("kendra v1.6.0 (and 1 release before it)"), "Release: kendra v1.6.0")
        self.assertEqual(M.short("kendra v1.6.0 (and 3 release(s) before it)"), "Release: kendra v1.6.0")
        self.assertEqual(M.short("vyom v0.13.1: panels keep the keyboard"), "Panels keep the keyboard")
        self.assertEqual(M.short("What's new in sangam"), "What's new in sangam")

    def test_no_match_names_the_search_and_the_filter(self):
        self.assertEqual(M.no_match("posts", "zzqx", "Coming up"),
                         "No Coming up posts match “zzqx”: / starts a new search, f changes the filter.")
        self.assertEqual(M.no_match("posts", "zzqx"), "No posts match “zzqx”: / starts a new search.")
        self.assertIn("✕ on a pill", M.no_match("posts", "", "", ["on X"]))

    def test_by_hand_and_time_choices(self):
        os.environ["KIRTI_X_ENABLED"] = "0"   # X posted by hand (turned off)
        self.addCleanup(os.environ.pop, "KIRTI_X_ENABLED")
        x = {**post(1, "x", "scheduled", slot="2026-12-30T20:00"), "scheduler": "hand"}
        self.assertTrue(M.by_hand(x))
        self.assertEqual(M.vword(x), "Post by hand")
        self.assertFalse(M.by_hand(post(2, state="scheduled", slot="2026-12-30T09:00")))
        os.environ.pop("KIRTI_X_ENABLED")
        self.assertFalse(M.by_hand(x))   # X posting on (the default): it goes out on its own
        os.environ["KIRTI_X_ENABLED"] = "0"
        self.assertEqual(M.choices(M.LI_SLOTS, "07:30")[0], "07:30")
        self.assertEqual(M.choices(M.LI_SLOTS, "09:00"), M.LI_SLOTS)
        f = {key: args for key, _kind, args in M.fields(1, val=lambda key: "07:30" if key == "slot.x" else "")}
        self.assertIn("07:30", f["slot.x"])

    def test_doctor_problems_are_plain_and_the_handle_is_checked(self):
        lines = M.doctor_lines("✗ x_handle unset: `kirti set x_handle <handle>`\n✗ per_week takes 1–7 (got 'nine'): "
                               "`kirti set per_week <value>`\n✓ sutradhar: drives the browser")
        self.assertEqual(M.doctor_problems(lines), ["per_week takes 1–7 (got 'nine')"])
        self.assertIsNone(M.handle_problem("my_handle"))
        self.assertIsNotNone(M.handle_problem("not a handle!"))
        self.assertEqual([k for k, _, _ in M.fields(5)], ["x_handle"])
        self.assertEqual(M.fields(6), [])

    def test_ideas_sort_like_the_daily_run(self):
        ideas = [idea(1, "B", score=80, created="2026-12-02"), idea(2, "A", score=80, created="2026-12-01"), idea(3, "C", score=90)]
        self.assertEqual([i["id"] for i in M.idea_list(ideas)], [3, 2, 1])

    def test_mask_hides_secrets_too(self):
        self.assertNotIn("ghp_", M.mask_idea(idea(9, "token ghp_" + "a" * 30, state="held"))[0])
        self.assertNotIn("client", M.mask_idea(idea(9, "a lesson", state="held", kind="work", detail="for a client"))[1])


class Round3(unittest.TestCase):
    def test_both_versions_offer_only_what_both_can_do_and_each_key_once(self):
        os.environ["KIRTI_X_ENABLED"] = "0"   # X posted by hand (turned off): the X version offers Post by hand
        self.addCleanup(os.environ.pop, "KIRTI_X_ENABLED")
        li = {**post(1, state="unsure"), "scheduler": "kirti"}
        x = {**post(2, "x", "failed", story=1), "scheduler": "kirti"}
        # only what both can do: mark them posted (Post again and Post by hand differ: Tab picks one)
        self.assertEqual([a[:3] for a in M.story_actions([li, x])], [("posted", "Mark both posted", "Space m p")])
        self.assertEqual(M.story_actions([li, post(5, "x", "draft", story=1)]), [])
        for acts in (M.version_actions(li), M.version_actions(x), M.story_actions([li, x])):
            keys = [a[2] for a in acts]
            self.assertEqual(len(keys), len(set(keys)))
        d1, d2 = post(3, state="draft"), post(4, "x", "draft", story=3)
        self.assertEqual([a[1] for a in M.story_actions([d1, d2])], ["Approve both", "Edit both", "Skip both"])
        self.assertEqual(M.story_actions([li])[0][:3], ("posted", "It went out", "Space m p"))


class Home(unittest.TestCase):
    def test_stats_rates_are_dashes_without_requests(self):
        st = M.stats([], [], [], {}, now=NOW)
        self.assertEqual(st["rate"], "—")
        self.assertEqual(st["change"], "")
        self.assertEqual(M.pct(0, 0), "—")
        people = [person("linkedin:a", "accepted"), person("linkedin:b"), person("linkedin:c", "hello", "recruiter")]
        st = M.stats([], people, [], {"linkedin_per_week": "bad"}, now=NOW)
        self.assertEqual(st["rate"], "67%")
        self.assertEqual(st["cap"]["linkedin_per_week"], 100)
        self.assertEqual([p["key"] for p in st["hello"]], ["linkedin:a"])

    def test_reach_series_spreads_readings_over_days(self):
        today = date(2026, 12, 3)
        p = post(1, state="posted", posted_at="2026-12-01T09:00:00", views=1000, curve=[[24, 600], [48, 1000]])
        days, series, marks = M.reach_series([p], today)
        self.assertEqual(len(days), 30)
        self.assertEqual(round(sum(series["linkedin"])), 1000)
        self.assertEqual(marks, [(days.index(date(2026, 12, 1)), "linkedin")])
        self.assertEqual(M.scale_top([0, 1300]), 2000)
        self.assertEqual(M.scale_top([]), 1)

    def test_home_move_keeps_to_the_tiles(self):
        doors = [(0, c) for c in range(6)] + [(1, 0), (1, 1)] + [(2, c) for c in range(3)]
        self.assertEqual(M.home_move(doors, (0, 0), "+r"), (0, 1))
        self.assertEqual(M.home_move(doors, (0, 5), "+r"), (0, 5))
        self.assertEqual(M.home_move(doors, (0, 5), "+1"), (1, 1))
        self.assertEqual(M.home_move(doors, (1, 1), "+1"), (2, 2))
        self.assertEqual(M.home_move(doors, (2, 2), "first"), (0, 0))
        self.assertEqual(M.home_move(doors, (0, 0), "last"), (2, 0))
        self.assertEqual(M.home_move([], (0, 0), "+1"), (0, 0))


    def test_spatial_move_walks_what_the_eye_sees(self):
        # Home's shape: six KPIs; the chart and the calendar; then three cards side by side:
        # three funnel stages, four bars stacked, three best posts stacked
        r = {(0, c): (c * 200, 0, 190, 80) for c in range(6)}
        r[(1, 0)], r[(1, 1)] = (0, 100, 760, 300), (770, 100, 430, 300)
        r.update({(2, c): (c * 130, 440, 120, 70) for c in range(3)})
        r.update({(2, 3 + i): (410, 440 + i * 40, 380, 34) for i in range(4)})
        r.update({(2, 7 + i): (810, 440 + i * 60, 390, 54) for i in range(3)})
        mv = M.spatial_move
        self.assertEqual(mv(r, (2, 3), "+r"), (2, 7))      # l from the first bar: the first best post
        self.assertEqual(mv(r, (2, 3), "+1"), (2, 4))      # j walks the bars
        self.assertEqual(mv(r, (2, 4), "+r"), (2, 7))      # l from the second bar: the nearest best post
        self.assertEqual(mv(r, (2, 5), "+r"), (2, 8))
        self.assertEqual(mv(r, (1, 1), "+1"), (2, 7))      # j from the calendar: the first best post, not the last
        self.assertEqual(mv(r, (2, 7), "+1"), (2, 8))
        self.assertEqual(mv(r, (2, 7), "+1", 5), (2, 9))   # stops at the bottom
        self.assertEqual(mv(r, (2, 9), "-1"), (2, 8))
        self.assertEqual(mv(r, (2, 7), "-1"), (1, 1))
        self.assertEqual(mv(r, (2, 8), "-r"), (2, 5))      # h back to the bar beside it
        self.assertEqual(mv(r, (2, 3), "-r"), (2, 2))      # h from the bars: the funnel
        self.assertEqual(mv(r, (2, 0), "-1"), (1, 0))
        self.assertEqual(mv(r, (0, 5), "+r"), (0, 5))      # nothing further right: stay
        self.assertEqual(mv(r, (0, 0), "+r", 3), (0, 3))
        self.assertEqual(mv(r, (2, 9), "first"), (0, 0))
        self.assertIsNone(mv({}, (0, 0), "+1"))

class Network(unittest.TestCase):
    def test_board_columns_kind_search_and_sort(self):
        people = [person("linkedin:zed", name="Zed Madeup"), person("linkedin:amy", "accepted", "engineer", name="Amy Sample"),
                  person("linkedin:bo", "accepted", "founder", name="Bo Example"), person("linkedin:cy", "hello", name="Cy Test"),
                  person("x:dee", "followed", site="x"), person("linkedin:old", "withdrawn")]
        lst = M.net_people(people, "linkedin", sort="name")
        self.assertEqual([p["key"] for p in lst], ["linkedin:amy", "linkedin:bo", "linkedin:cy", "linkedin:zed"])
        self.assertEqual(M.net_people(people, sort="name-desc")[0]["key"], "linkedin:zed")
        cols = M.columns(lst)
        self.assertEqual([[p["key"] for p in c] for c in cols],
                         [["linkedin:zed"], ["linkedin:amy", "linkedin:bo"], ["linkedin:cy"]])
        self.assertEqual([p["key"] for p in M.net_people(people, kind="engineer")], ["linkedin:amy"])
        self.assertEqual([p["key"] for p in M.net_people(people, query="example BO")], ["linkedin:bo"])
        self.assertEqual(len(M.columns(M.net_people(people, "x"), "x")), 1)


class Ideas(unittest.TestCase):
    def test_filters_include_writing_and_held_and_sort_by_name(self):
        ideas = [idea(1, "vyom v1.0.0: Bravo"), idea(2, "Alpha", state="writing"), idea(3, "Charlie", state="held", kind="work"),
                 idea(4, "Delta", state="dropped")]
        self.assertEqual([i["id"] for i in M.idea_list(ideas, "waiting", sort="name")], [2, 1])
        self.assertEqual([i["id"] for i in M.idea_list(ideas, "held")], [3])
        self.assertEqual([i["id"] for i in M.idea_list(ideas, "held", kind="release")], [])
        self.assertEqual([i["id"] for i in M.idea_list(ideas, "waiting", query="bravo")], [1])
        self.assertEqual(M.short("vyom v1.0.0: bravo things"), "Bravo things")
        self.assertEqual(M.short("Lesson from ekatva: keep one owner"), "Keep one owner")

    def test_a_held_idea_is_shown_without_its_private_words(self):
        with tempfile.TemporaryDirectory() as t:
            old = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "HOME")}
            os.environ.update({"XDG_CONFIG_HOME": t, "HOME": t})
            try:
                (Path(t) / "kirti").mkdir()
                (Path(t) / "kirti" / "private.txt").write_text("Fooblecorp\n")
                masked = M.mask_idea(idea(9, "A lesson from fooblecorp's export", state="held", kind="work"))[0]
                self.assertNotIn("fooblecorp", masked.lower())
                self.assertIn("•••", masked)
                self.assertGreaterEqual(M.private_count(), 1)
            finally:
                for k, v in old.items():
                    os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


class Settings(unittest.TestCase):
    def test_fields_take_their_ranges_from_the_settings_table(self):
        f = {key: (kind, args) for key, kind, args in M.fields(0)}
        self.assertEqual(f["notice_hours"][0], "step")
        _step, lo, hi = f["notice_hours"][1]
        from kirti.settings import SETTINGS
        self.assertEqual((lo, hi), (SETTINGS["notice_hours"].lo, SETTINGS["notice_hours"].hi))
        self.assertEqual(M.step_range("net.min_score"), (5, 0, 100))     # network limits keep the window's own
        self.assertEqual([k for k, _, _ in M.fields(2, ["vyom"])][-1], "tools_off")
        self.assertEqual(M.toggle_in("mon,wed", "tue", M.DAYS), "mon,tue,wed")
        self.assertEqual(M.toggle_in("mon,wed", "mon", M.DAYS), "wed")

    def test_doctor_lines_and_account_state(self):
        lines = M.doctor_lines("✓ sutradhar: drives the browser\n✗ x_handle unset: kirti set x_handle\nplain line")
        self.assertEqual(len(lines), 2)
        self.assertTrue(M.account_state(lines, "sutradhar"))
        self.assertFalse(M.account_state(lines, "x", "x_handle"))
        self.assertIsNone(M.account_state(lines, "linkedin"))

    def test_tilde(self):
        self.assertEqual(M.tilde(Path.home() / ".local/share/kirti/kirti.db"), "~/.local/share/kirti/kirti.db")
        self.assertEqual(M.tilde("/srv/x"), "/srv/x")


class Links(unittest.TestCase):
    def test_only_linkedin_and_x_pages_open(self):
        for ok in ("https://www.linkedin.com/in/zara-madeup-000/", "https://linkedin.com/feed/update/urn:li:activity:1/",
                   "https://x.com/madeup/status/1", "https://twitter.com/madeup"):
            self.assertTrue(M.safe_link(ok), ok)
        for bad in ("http://www.linkedin.com/in/a", "https://example.org/in/zara", "file:///etc/passwd",
                    "https://linkedin.com.evil.example/in/a", "https://x.com/a b", "", None, "javascript:alert(1)"):
            self.assertFalse(M.safe_link(bad), bad)

    def test_network_toml_is_read_at_call_time(self):
        old = os.environ.get("KIRTI_NETWORK_TOML")
        try:
            os.environ["KIRTI_NETWORK_TOML"] = "/nowhere/made-up.toml"
            self.assertEqual(str(M.network_toml()), "/nowhere/made-up.toml")
            self.assertEqual(M.read_net(), {})
        finally:
            os.environ.pop("KIRTI_NETWORK_TOML", None) if old is None else os.environ.__setitem__("KIRTI_NETWORK_TOML", old)


if __name__ == "__main__":
    unittest.main()


class Icons(unittest.TestCase):
    def test_every_post_state_has_an_icon_and_an_unknown_one_never_breaks_the_page(self):
        from kirti import icons
        for st in ("draft", "held", "scheduled", "posting", "posted", "failed", "skipped", "unsure"):
            self.assertIn(st, icons.P, st)
        self.assertIn("<circle", icons._file("some-new-state", "text").read_text())


class When(unittest.TestCase):
    def test_a_slot_said_as_a_person_says_it(self):
        now = datetime(2026, 12, 10, 16, 0)   # a Thursday
        cases = {datetime(2026, 12, 10, 20, 0): "today, in 4 h",
                 datetime(2026, 12, 11, 9, 0): "tomorrow",
                 datetime(2026, 12, 13, 9, 0): "in 3 days, this week",
                 datetime(2026, 12, 15, 9, 0): "in 5 days, next week",
                 datetime(2026, 12, 23, 9, 0): "in 13 days",
                 datetime(2027, 1, 5, 9, 0): "next month, in 26 days",
                 datetime(2026, 12, 9, 9, 0): ""}
        for d, want in cases.items():
            self.assertEqual(M.when_words(d, now), want, d)
        self.assertEqual(M.when_line(datetime(2026, 12, 15, 9, 0), now), "in 5 days, next week · Tue 15 Dec")
        self.assertEqual(M.slot_short(datetime(2026, 12, 15, 9, 0)), "Tue 15 Dec 09:00")


class HomeTiles(unittest.TestCase):
    """Home's six tiles: LinkedIn and X side by side, a verdict each, the one that needs you first."""

    def tiles(self, posts, people=(), stories=None, today=date(2026, 12, 3)):
        stories = stories if stories is not None else M.stories(posts)
        st = M.stats(posts, list(people), stories, {}, now=datetime.combine(today, datetime.min.time()).replace(hour=12))
        return {t["key"]: t for t in M.home_tiles(st, list(people), stories, today=today)}, \
            [t["key"] for t in M.home_tiles(st, list(people), stories, today=today)]

    def test_both_sites_side_by_side_with_their_own_numbers(self):
        posts = [post(1, "linkedin", "posted", story=1, posted_at="2026-12-01T09:00:00", views=200),
                 post(2, "x", "posted", story=1, posted_at="2026-12-01T20:00:00", views=40)]
        t, _ = self.tiles(posts)
        self.assertEqual((t["reach"]["li"], t["reach"]["x"]), ("200", "40"))
        self.assertEqual(len(t["reach"]["series"]["linkedin"]), 30)
        self.assertEqual(sum(t["reach"]["series"]["x"]), 40)
        self.assertEqual(t["engage"]["li"], "0.5%")   # 1 like for 200 who saw it
        self.assertIsNone(t["hello"]["x"], "hellos are LinkedIn only")

    def test_what_needs_you_comes_first(self):
        posts = [post(1, "linkedin", "posted", posted_at="2026-12-01T09:00:00", views=200)]   # 0.5% engagement: under 2%
        people = [person("linkedin:a", "accepted", first_ts="2026-12-02T10:00:00")]
        t, order = self.tiles(posts, people)
        self.assertEqual(t["engage"]["state"], "watch")
        self.assertEqual(t["hello"]["state"], "watch")
        self.assertEqual(t["posting"]["state"], "watch", "nothing scheduled in the next 3 days")
        self.assertEqual(set(order[:3]), {"engage", "hello", "posting"})
        self.assertEqual(t["reach"]["state"], "good")

    def test_a_scheduled_story_soon_is_good_and_named(self):
        posts = [post(1, "linkedin", "scheduled", slot="2026-12-04T09:00", topic="A made-up story")]
        t, _ = self.tiles(posts)
        self.assertEqual(t["posting"]["state"], "good")
        self.assertIn("A made-up story", t["posting"]["say"])

    def test_reach_falling_a_lot_is_watch(self):
        posts = [post(1, "linkedin", "posted", posted_at="2026-10-20T09:00:00", views=500),
                 post(2, "linkedin", "posted", posted_at="2026-12-01T09:00:00", views=100)]
        t, _ = self.tiles(posts)
        self.assertEqual(t["reach"]["state"], "watch")
        self.assertIn("▼ 80%", t["reach"]["delta"])


class NetworkWeeks(unittest.TestCase):
    def test_requests_and_yeses_land_in_their_own_week(self):
        people = [person("linkedin:a", "accepted", first_ts="2026-11-24T10:00:00"),
                  person("linkedin:b", "sent", first_ts="2026-12-01T10:00:00")]
        people[0]["last_ts"] = "2026-12-02T10:00:00"
        st = M.stats([], people, [], {}, now=NOW)
        weeks = M.network_weeks(st, people, today=date(2026, 12, 3), n=3)
        self.assertEqual([w[0] for w in weeks], ["16 Nov", "23 Nov", "this week"])
        self.assertEqual([(s, a) for _, s, a in weeks], [(0, 0), (1, 0), (1, 1)])


class SiteScheduling(unittest.TestCase):
    """The sites' own schedulers: what Kīrti looks for in their pickers (no browser here)."""

    def test_x_day_names_match_the_calendar_buttons(self):
        from kirti import publish
        self.assertEqual(publish._x_day_name(datetime(2026, 12, 15, 10, 0)), "Tuesday, December 15, 2026")

    def test_x_takes_quarter_hours_only(self):
        from kirti import publish
        with self.assertRaises(publish.PublishError):
            publish.schedule_x(None, "text", datetime(2026, 12, 15, 10, 2))


class Covers(unittest.TestCase):
    """The cover's front: the blog post's most telling code block (no browser here)."""

    def test_a_whole_short_block_is_picked_over_a_one_liner(self):
        from kirti import cover
        body = "Intro.\n```sh\necho one\n```\nMore.\n```python\na = 1\nb = 2\nprint(a + b)\n```\n"
        self.assertEqual(cover.code_block(body), ("python", "a = 1\nb = 2\nprint(a + b)"))
        self.assertIsNone(cover.code_block("No code here."))

    def test_long_blocks_are_cut_with_an_ellipsis_and_words_are_never_split(self):
        from kirti import cover
        _lang, text = cover.code_block("```\n" + "\n".join(f"line {i}" for i in range(30)) + "\n```")
        self.assertEqual(text.splitlines()[-1], "…")
        self.assertEqual(cover.clip("Builds moved off the server, into GitHub Actions", 30), "Builds moved off the server…")


class Hooks(unittest.TestCase):
    """A cover's hook and chart: every number must be the story's own."""

    def test_a_share_or_ratio_the_facts_prove_is_allowed_read_modestly(self):
        facts = "Merge to live 39–42 min -> 7.9 min (5x faster)\nServer $96 → ~$22 a month\nTests 2 of 4 runs failed"
        d = infographic.derived(facts)
        for ok in ("80", "79", "75", "4.9", "5", "31", "77", "888", "880"):
            self.assertIn(ok, d, ok)
        for bad in ("81", "85", "90", "890"):   # the slow end of a range, or rounded up past the unit
            self.assertNotIn(bad, d, bad)
        self.assertNotIn("87", infographic.derived("39 min, and 5x faster"))   # a ratio isn't a measurement
        self.assertNotIn("80", infographic.derived("39 min\n7.9 min"))       # only from one fact line
        cover = {**self.GOOD, "big": "80%", "sub": "less waiting on every merge"}
        self.assertEqual(infographic.problems(cover, facts + "\n128 test files failed after minute 12, 81 min"), [])

    GOOD = {  # noqa: RUF012 (read only)
            "big": "128", "sub": "test files failed after minute 12", "title": "Our test database died at minute 12",
            "mood": "red", "fix": "Fixed: 7.9 min",
            "chart": {"type": "cascade", "end": 81, "break_at": 12, "break_label": "mongod killed"}}
    FACTS = "128 files failed after mongod was killed at minute 12; worst run 81 min; now 7.9 min."

    def test_a_cover_with_the_storys_own_numbers_passes(self):
        from kirti import infographic
        self.assertEqual(infographic.problems(self.GOOD, self.FACTS), [])

    def test_a_number_the_facts_dont_have_is_caught_wherever_it_is(self):
        from kirti import infographic
        bad = {**self.GOOD, "chart": {**self.GOOD["chart"], "end": 95}, "fix": "Fixed: 3x faster"}
        got = infographic.problems(bad, self.FACTS)
        self.assertTrue(any("95" in p for p in got) and any("3" in p for p in got), got)

    def test_an_unknown_mood_or_chart_is_refused_and_every_chart_draws(self):
        from kirti import infographic
        self.assertTrue(infographic.problems({**self.GOOD, "mood": "blue", "chart": {"type": "pie"}}, self.FACTS))
        for t in infographic.TYPES:   # even an empty chart of each type draws without failing
            self.assertIn("<svg", infographic.svg({"mood": "green", "chart": {"type": t}}))
