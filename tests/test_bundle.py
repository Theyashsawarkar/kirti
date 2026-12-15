"""A story's bundle: artefacts with hashes and provenance, staleness down the line, and parallel stages."""
import json
import tempfile
import threading
import unittest
from pathlib import Path

from kirti import bundle


class Bundles(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.b = bundle.Bundle(7, root=self.root)

    def facts(self, text="Merge to live 39 -> 7.9 min"):
        f = self.b.write_file("story.json", json.dumps({"facts": [text]}))
        return self.b.commit("facts", [f], skill="tattvabodha", skill_ver="v1")

    def test_an_artefact_records_what_made_it_and_from_what(self):
        facts = self.facts()
        blog = self.b.commit("blog", [self.b.write_file("blog.md", "# x")], skill="kathashilpa", inputs=["facts"])
        self.assertEqual(blog["inputs"], {"facts": facts["hash"]})
        self.assertEqual(blog["skill"], "kathashilpa")
        self.assertIn("39", self.b.read("facts").read_text())
        self.assertEqual(self.b.verify(), [])

    def test_a_stage_needs_its_inputs_first(self):
        with self.assertRaisesRegex(bundle.BundleError, "needs facts first"):
            self.b.commit("blog", [self.b.write_file("blog.md", "# x")], inputs=["facts"])

    def test_changing_an_input_makes_what_came_from_it_stale_and_only_that(self):
        self.facts()
        self.b.commit("blog", [self.b.write_file("blog.md", "# x")], inputs=["facts"])
        self.b.commit("posts", [self.b.write_file("posts.json", "{}")], inputs=["blog"])
        self.b.commit("hooks", [self.b.write_file("hooks.json", "{}")], inputs=["blog", "facts"])
        self.b.commit("other", [self.b.write_file("other.txt", "x")])
        self.assertEqual(self.b.stale(), [])
        self.b.commit("blog", [self.b.write_file("blog.md", "# revised")], inputs=["facts"])   # you revised the post
        self.assertEqual(self.b.stale(), ["hooks", "posts"])

    def test_a_file_changed_behind_the_manifest_is_caught(self):
        self.facts()
        f = self.b.read("facts")
        f.write_text('{"facts": ["Merge to live 39 -> 2 min"]}')        # a made-up number slipped in
        self.assertEqual(len(self.b.verify()), 1)
        with self.assertRaisesRegex(bundle.BundleError, "changed behind"):
            self.b.read("facts")

    def test_files_are_named_by_their_content_so_nothing_is_overwritten(self):
        a = self.b.write_file("blog.md", "one")
        b = self.b.write_file("blog.md", "two")
        self.assertNotEqual(a, b)
        self.assertEqual((self.root / "7" / a).read_text(), "one")

    def test_parallel_stages_both_land(self):
        self.facts()
        self.b.commit("blog", [self.b.write_file("blog.md", "# x")], inputs=["facts"])
        errs = []

        def stage(name):
            try:
                f = self.b.write_file(f"{name}.json", json.dumps({"by": name}))
                bundle.Bundle(7, root=self.root).commit(name, [f], inputs=["blog", "facts"])
            except Exception as e:   # noqa: BLE001 (the test reports it)
                errs.append(e)

        ts = [threading.Thread(target=stage, args=(n,)) for n in ("hooks", "posts")]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(errs, [])
        self.assertEqual(sorted(self.b.manifest()["artefacts"]), ["blog", "facts", "hooks", "posts"])
        self.assertEqual(self.b.verify(), [])

    def test_a_skill_version_changes_with_its_text(self):
        d = self.root / "skill"
        d.mkdir()
        (d / "SKILL.md").write_text("one")
        v1 = bundle.skill_version(d)
        (d / "SKILL.md").write_text("two")
        self.assertNotEqual(v1, bundle.skill_version(d))
