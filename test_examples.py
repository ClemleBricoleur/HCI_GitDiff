"""Checks on the exported examples/ folder.

The data must be valid and consistent, safe for HunkBrowser's arithmetic, keep what
examples/README.md promises, and be rebuildable with make_examples.py.

Run with:  python -m unittest -v
"""

import json
import math
import tempfile
import unittest
from pathlib import Path

import branch_pins as bp
import extraction_json as ej
import make_examples as mk

EXAMPLES = Path(__file__).resolve().parent / "examples"
IDS = [example_id for example_id, _ in mk.EXAMPLES]
ROLES = {"tip", "fork", "merge", "root", "boundary"}


def load(relative):
    return json.loads((EXAMPLES / relative).read_text(encoding="utf-8"))


class ExportedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = load("examples.json")
        cls.by_id = {ex["id"]: ex for ex in cls.bundle["examples"]}

    def test_the_older_sample_that_hunkbrowser_copies_is_still_there(self):
        self.assertTrue((EXAMPLES / "sample_diff.json").is_file())

    def test_bundle_holds_the_five_examples_equal_to_the_separate_files(self):
        self.assertEqual([ex["id"] for ex in self.bundle["examples"]], IDS)
        for ex in self.bundle["examples"]:
            for kind in ("diff", "branches", "pins"):
                with self.subTest(example=ex["id"], file=kind):
                    self.assertEqual(load(ex["files"][kind]), ex[kind])

    def test_no_machine_specific_text_leaks_into_the_files(self):
        for path in EXAMPLES.rglob("*.json"):
            text = path.read_text(encoding="utf-8")
            for marker in ("/Users/", "/private/", "/var/folders", "C:\\\\", "/home/", "/tmp/"):
                self.assertNotIn(marker, text, f"{path.name} contains {marker!r}")

    def test_readme_mentions_every_example(self):
        readme = (EXAMPLES / "README.md").read_text(encoding="utf-8")
        for example_id in IDS:
            self.assertIn(example_id, readme)


class DiffFiles(unittest.TestCase):
    def test_consistent_and_safe_for_hunkbrowser(self):
        for example_id in IDS:
            with self.subTest(example=example_id):
                diff = load(f"{example_id}/diff.json")
                self.assertEqual(diff["schema_version"], ej.SCHEMA_VERSION)
                files, ids = diff["files"], []
                for f in files:
                    self.assertIsInstance(f["path"], str)
                    self.assertTrue(f["total_lines"] is None or isinstance(f["total_lines"], int))
                    for h in f["hunks"]:
                        ids.append(h["id"])
                        total = f["total_lines"]
                        # HunkBrowser divides by total_lines and indexes the 40 pin rows:
                        # a hunk outside its file would crash or draw off the map.
                        self.assertTrue(total and 1 <= h["start_line"] <= h["end_line"] <= total, (f["path"], h))
                        rows = mk.pin_rows(h, total)
                        self.assertTrue(0 <= rows[0] <= rows[-1] < bp.HEIGHT, (f["path"], h))
                        self.assertEqual(h["lines_added"], sum(l["type"] == "addition" for l in h["lines"]))
                        self.assertEqual(h["lines_deleted"], sum(l["type"] == "deletion" for l in h["lines"]))
                        self.assertEqual(h["type"], "modification" if h["lines_added"] and h["lines_deleted"]
                                         else "addition" if h["lines_added"] else "deletion")
                        self.assertIsInstance(h["section"], str)
                        for l in h["lines"]:
                            self.assertIsInstance(l["text"], str)
                            self.assertNotIn("\r", l["text"])
                self.assertEqual(ids, list(range(len(ids))))
                self.assertEqual(diff["summary"]["hunks"], len(ids))
                self.assertEqual(diff["summary"]["files_changed"], len(files))
                self.assertEqual(diff["summary"]["lines_added"], sum(f["lines_added"] for f in files))

    def test_files_without_hunks_never_claim_a_length(self):
        for example_id in IDS:
            for f in load(f"{example_id}/diff.json")["files"]:
                if f["is_binary"] or f["status"] == "unmerged" or (f["status"] != "added" and not f["hunks"]):
                    self.assertIsNone(f["total_lines"], (example_id, f["path"]))


class GraphFiles(unittest.TestCase):
    def test_graph_is_consistent(self):
        for example_id in IDS:
            with self.subTest(example=example_id):
                g = load(f"{example_id}/branches.json")
                self.assertEqual((g["kind"], g["schema_version"]), ("branch_graph", ej.BRANCH_SCHEMA_VERSION))
                nodes, edges = g["nodes"], g["edges"]
                self.assertEqual([n["row"] for n in nodes], list(range(len(nodes))))
                lanes = [n["lane"] for n in nodes] + [e["lane"] for e in edges]
                self.assertEqual(g["summary"]["lanes"], max(lanes) + 1)
                for n in nodes:
                    self.assertTrue(set(n["roles"]) <= ROLES, n)
                for e in edges:
                    self.assertLess(e["from_row"], e["to_row"])
                    self.assertLess(e["to_row"], len(nodes))
                    for between in nodes[e["from_row"] + 1:e["to_row"]]:
                        self.assertNotEqual(between["lane"], e["lane"])
                self.assertEqual(sum(b["is_base"] for b in g["branches"]), 1)
                self.assertEqual(g["base"], "main")
                for b in g["branches"]:
                    self.assertTrue(b["row"] is None or nodes[b["row"]]["lane"] == b["lane"])

    def test_pins_are_the_rendering_of_the_graph(self):
        for example_id in IDS:
            with self.subTest(example=example_id):
                g, pins = load(f"{example_id}/branches.json"), load(f"{example_id}/pins.json")
                self.assertEqual(pins, bp.pages_document(g))
                self.assertEqual(len(pins["pages"]), max(1, math.ceil(len(g["nodes"]) / bp.NODES_PER_PAGE)))
                for page in pins["pages"]:
                    self.assertFalse(page["overflow"])
                    self.assertEqual({len(row) for row in page["pins"]}, {bp.WIDTH})
                    self.assertEqual(len(page["pins"]), bp.HEIGHT)


class Promises(unittest.TestCase):
    """What examples/README.md says about each example, checked against the data."""

    @classmethod
    def setUpClass(cls):
        cls.ex = {ex["id"]: ex for ex in load("examples.json")["examples"]}

    def files(self, example_id):
        return {f["path"]: f for f in self.ex[example_id]["diff"]["files"]}

    def test_01_simple_feature(self):
        ex = self.ex["01_simple_feature"]
        self.assertEqual((ex["facts"]["files"], ex["facts"]["hunks"]), (3, 3))
        self.assertEqual((ex["facts"]["graph_nodes"], ex["facts"]["graph_lanes"]), (3, 2))
        self.assertEqual(ex["git_command"], "git diff main...feature/search")

    def test_02_large_pr(self):
        ex = self.ex["02_large_pr"]
        files = self.files("02_large_pr")
        self.assertEqual((ex["facts"]["files"], ex["facts"]["hunks"]), (7, 21))
        engine = files["src/engine.py"]
        self.assertEqual(len(engine["hunks"]), 14)
        cluster = [h for h in engine["hunks"] if 290 <= h["start_line"] <= 360]
        rows = {y for h in cluster for y in mk.pin_rows(h, engine["total_lines"])}
        self.assertEqual((len(cluster), len(rows)), (9, 3))
        self.assertEqual(engine["hunks"][-1]["end_line"], engine["total_lines"])   # the extreme
        self.assertEqual(files["src/legacy_utils.py"]["status"], "deleted")
        self.assertEqual(files["tests/test_engine.py"]["status"], "added")
        feature = next(b for b in ex["branches"]["branches"] if b["name"] == "feature/engine-rewrite")
        self.assertEqual((feature["ahead"], feature["behind"]), (12, 2))

    def test_03_refactor_renames(self):
        files = self.files("03_refactor_renames")
        renamed = {p: f["old_path"] for p, f in files.items() if f["status"] == "renamed"}
        self.assertEqual(renamed, {"weather/cli.py": "main.py", "weather/helpers.py": "utils.py"})
        self.assertEqual(files["legacy.py"]["status"], "deleted")
        self.assertEqual((files["weather/__init__.py"]["status"], files["weather/__init__.py"]["total_lines"]),
                         ("added", 0))
        self.assertTrue(files["logo.png"]["is_binary"])
        self.assertEqual((files["run.sh"]["hunks"], files["run.sh"]["total_lines"]), ([], None))
        config = files["config.py"]
        self.assertEqual([h["type"] for h in config["hunks"]], ["deletion"] * 3)
        self.assertTrue(all(1 <= h["start_line"] <= config["total_lines"] for h in config["hunks"]))
        tags = [r["name"] for n in self.ex["03_refactor_renames"]["branches"]["nodes"]
                for r in n["refs"] if r["type"] == "tag"]
        self.assertEqual(tags, ["v0.1"])

    def test_04_parallel_branches(self):
        ex = self.ex["04_parallel_branches"]
        g = ex["branches"]
        self.assertEqual((ex["facts"]["graph_nodes"], ex["facts"]["graph_lanes"], ex["facts"]["pin_pages"]), (8, 3, 2))
        self.assertEqual(sum("merge" in n["roles"] for n in g["nodes"]), 2)
        release = next(n for n in g["nodes"] if any(r["name"] == "v1.0" for r in n["refs"]))
        self.assertEqual({r["name"] for r in release["refs"]}, {"v1.0", "release/1.0"})
        merged = {b["name"]: b["merged_into_base"] for b in g["branches"] if not b["is_base"]}
        self.assertEqual(merged, {"feature/login": True, "hotfix/typo": True, "release/1.0": True,
                                  "feature/payments": False})
        self.assertEqual(g["head"], "feature/payments")
        self.assertTrue(any("three dots list 3 files" in n and "would list 6 files" in n for n in ex["notes"]))

    def test_05_conflict_and_unicode(self):
        files = self.files("05_conflict_and_unicode")
        self.assertEqual((files["notes.txt"]["status"], files["notes.txt"]["hunks"],
                          files["notes.txt"]["total_lines"]), ("unmerged", [], None))
        self.assertIn("한글.md", files)
        self.assertIn("메모", files["한글.md"]["hunks"][0]["lines"][1]["text"])
        crlf = [l["text"] for l in files["crlf.txt"]["hunks"][0]["lines"]]
        self.assertEqual(crlf, ["two", "TWO"])
        long_line = max((l["text"] for l in files["long_lines.txt"]["hunks"][0]["lines"]), key=len)
        self.assertGreater(len(long_line), 300)
        self.assertEqual(files["no_newline.txt"]["total_lines"], 2)
        translate = next(b for b in self.ex["05_conflict_and_unicode"]["branches"]["branches"]
                         if b["name"] == "feature/translate")
        self.assertEqual((translate["ahead"], translate["behind"]), (1, 1))


class Rebuild(unittest.TestCase):
    def test_the_examples_can_be_rebuilt_and_match_what_is_exported(self):
        committed = {ex["id"]: ex for ex in load("examples.json")["examples"]}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            rebuilt = mk.build_all(Path(tmp))
        self.assertEqual([ex["id"] for ex in rebuilt], IDS)
        for ex in rebuilt:
            with self.subTest(example=ex["id"]):
                old = committed[ex["id"]]
                self.assertEqual(ex["facts"], old["facts"])
                # Commit ids depend only on content, dates and authors: the same everywhere.
                self.assertEqual([n["full_id"] for n in ex["branches"]["nodes"]],
                                 [n["full_id"] for n in old["branches"]["nodes"]])
                self.assertEqual(ex["branches"]["edges"], old["branches"]["edges"])


if __name__ == "__main__":
    unittest.main()
