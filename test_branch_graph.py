"""Tests for the branch graph: layout_graph and extract_branches.

Run with:  python -m unittest -v
"""

import contextlib
import io
import json
import random
import tempfile
import unittest

import extraction_json as ej
from test_extraction_json import GitRepoCase


def commit(cid, *parents):
    return {"id": cid, "parents": list(parents), "author": "T", "date": "d", "subject": cid}


def label(*names):
    return [{"name": n, "type": "branch", "is_head": False} for n in names]


class LayoutGraph(unittest.TestCase):
    """The layout is a pure function of the commit list: no git needed."""

    def layout(self, commits, refs=None, head=None, base=None, collapse=True):
        refs = {cid: label(*names) for cid, names in (refs or {}).items()}
        return ej.layout_graph(commits, refs, head, base, collapse)

    def test_plain_commits_are_folded_into_the_edge(self):
        commits = [commit("d", "c"), commit("c", "b"), commit("b", "a"), commit("a")]
        nodes, edges = self.layout(commits, {"d": ["main"]})
        self.assertEqual([n["full_id"] for n in nodes], ["d", "a"])
        self.assertEqual([n["roles"] for n in nodes], [["tip"], ["root"]])
        self.assertEqual([(e["from_row"], e["to_row"], e["hidden_commits"]) for e in edges],
                         [(0, 1, 2)])

    def test_base_branch_is_always_the_leftmost_lane(self):
        # The feature tip is the newest commit, yet main has to be lane 0.
        commits = [commit("x", "f"), commit("m", "f"), commit("f", "r"), commit("r")]
        nodes, edges = self.layout(commits, {"x": ["feature"], "m": ["main"]}, base="m")
        self.assertEqual({n["full_id"]: n["lane"] for n in nodes}, {"x": 1, "m": 0, "f": 0, "r": 0})
        track = {(e["from_row"], e["to_row"]): e["lane"] for e in edges}
        self.assertEqual(track[(0, 2)], 1)   # runs in lane 1 and bends into the fork at the end
        self.assertEqual(track[(1, 2)], 0)
        self.assertIn("fork", nodes[2]["roles"])

    def test_base_tip_with_a_branch_built_on_top_stays_in_lane_zero(self):
        # The most common pull request: main has not moved and the branch sits on its tip.
        # The line coming from the branch ends at that node, but the node is main's.
        commits = [commit("x", "m"), commit("m", "r"), commit("r")]
        nodes, edges = self.layout(commits, {"x": ["feature"], "m": ["main"]}, base="m")
        self.assertEqual({n["full_id"]: n["lane"] for n in nodes}, {"x": 1, "m": 0, "r": 0})
        self.assertEqual(edges[0]["lane"], 1)

    def test_merged_branch_with_folded_commits_keeps_a_lane_of_its_own(self):
        # m merges x, whose only commit is folded: both parents of m lead to f. The two
        # edges must not share a lane or the detour would be invisible.
        commits = [commit("m", "f", "x"), commit("x", "f"), commit("f", "r"), commit("r")]
        _, edges = self.layout(commits, {"m": ["main"]}, base="m")
        from_m = sorted((e["type"], e["lane"], e["hidden_commits"]) for e in edges if e["from_row"] == 0)
        self.assertEqual(from_m, [("first_parent", 0, 0), ("merge", 1, 1)])

    def test_octopus_merge_gets_a_lane_per_parent(self):
        commits = [commit("m", "a", "b", "c"), commit("a"), commit("b"), commit("c")]
        nodes, edges = self.layout(commits, {"m": ["main"]})
        self.assertEqual(sorted(e["lane"] for e in edges), [0, 1, 2])
        self.assertEqual((nodes[0]["parent_count"], "merge" in nodes[0]["roles"]), (3, True))
        self.assertEqual([n["lane"] for n in nodes], [0, 0, 1, 2])

    def test_history_cut_by_the_window_is_a_boundary(self):
        commits = [commit("c", "b"), commit("b", "a")]    # "a" is outside the window
        nodes, edges = self.layout(commits, {"c": ["main"]})
        self.assertEqual([n["full_id"] for n in nodes], ["c", "b"])
        self.assertEqual(nodes[1]["roles"], ["boundary"])
        self.assertEqual(len(edges), 1)                   # nothing points at "a"

    def test_without_collapse_every_commit_is_a_node(self):
        commits = [commit("d", "c"), commit("c", "b"), commit("b")]
        nodes, edges = self.layout(commits, {"d": ["main"]}, collapse=False)
        self.assertEqual(len(nodes), 3)
        self.assertEqual([e["hidden_commits"] for e in edges], [0, 0])
        self.assertEqual({n["lane"] for n in nodes}, {0})

    def test_head_is_never_folded(self):
        commits = [commit("d", "c"), commit("c", "b"), commit("b")]
        nodes, _ = self.layout(commits, {"d": ["main"]}, head="c")
        self.assertEqual([n["full_id"] for n in nodes], ["d", "c", "b"])
        self.assertEqual([n["is_head"] for n in nodes], [False, True, False])

    def test_invariants_hold_on_random_graphs(self):
        rng = random.Random(1234)
        for trial in range(300):
            n = rng.randint(1, 25)
            ids = [f"c{i:02d}" for i in range(n)]            # index 0 is the newest
            commits = []
            for i, cid in enumerate(ids):
                later = ids[i + 1:]
                parents = rng.sample(later, min(len(later), rng.choice([0, 1, 1, 1, 2, 3])))
                commits.append(commit(cid, *parents))
            tagged = [cid for cid in ids if rng.random() < 0.2]
            base = rng.choice(tagged) if tagged and rng.random() < 0.7 else None
            head = rng.choice(ids) if rng.random() < 0.5 else None
            collapse = rng.random() < 0.7
            nodes, edges = self.layout(commits, {cid: ["r"] for cid in tagged}, head, base, collapse)

            where = f"trial {trial}"
            self.assertEqual([x["row"] for x in nodes], list(range(len(nodes))), where)
            in_window = {c["id"]: c for c in commits}
            expected_edges = sum(1 for x in nodes for p in in_window[x["full_id"]]["parents"]
                                 if p in in_window)
            self.assertEqual(len(edges), expected_edges, where)
            for e in edges:
                self.assertLess(e["from_row"], e["to_row"], where)
                self.assertGreaterEqual(e["lane"], 0, where)
                # A line must never run through the marker of a node in between.
                for between in nodes[e["from_row"] + 1:e["to_row"]]:
                    self.assertNotEqual(between["lane"], e["lane"], f"{where} {e} {between}")
            if base and any(x["full_id"] == base for x in nodes):
                self.assertEqual(next(x for x in nodes if x["full_id"] == base)["lane"], 0, where)


class ExtractBranches(GitRepoCase):
    def graph(self, **kwargs):
        return ej.extract_branches(repo=str(self.repo), **kwargs)

    def make(self, count, prefix="c"):
        for i in range(count):
            self.write("f.txt", f"{prefix}{i}\n")
            self.commit(f"{prefix}{i}")

    def sha(self, rev):
        return self.git("rev-parse", rev).stdout.strip()

    def test_empty_repository(self):
        g = self.graph()
        self.assertEqual((g["nodes"], g["edges"], g["branches"]), ([], [], []))
        self.assertEqual((g["head"], g["base"], g["detached"], g["truncated"]), ("main", None, False, False))
        self.assertEqual(g["summary"]["lanes"], 0)

    def test_linear_history_with_light_and_annotated_tags(self):
        self.make(4)
        self.git("tag", "v1")
        self.git("tag", "-a", "release", "-m", "annotated")
        g = self.graph()
        tip, root = g["nodes"]
        self.assertEqual([(r["name"], r["type"]) for r in tip["refs"]],
                         [("main", "branch"), ("release", "tag"), ("v1", "tag")])
        self.assertEqual((tip["roles"], root["roles"]), (["tip"], ["root"]))
        self.assertTrue(tip["is_head"] and tip["refs"][0]["is_head"])
        self.assertEqual(g["edges"][0]["hidden_commits"], 2)
        self.assertEqual((g["summary"]["tags"], g["head"], g["base"]), (2, "main", "main"))

    def test_fork_reports_ahead_behind_and_fork_point(self):
        self.make(2)
        fork = self.sha("HEAD")
        self.git("checkout", "-q", "-b", "feature")
        self.make(3, "f")
        self.git("checkout", "-q", "main")
        self.make(1, "m")
        g = self.graph()
        by_name = {b["name"]: b for b in g["branches"]}
        self.assertEqual([b["name"] for b in g["branches"]], ["main", "feature"])   # base first
        main, feature = by_name["main"], by_name["feature"]
        self.assertEqual((main["is_base"], main["lane"], main["ahead"], main["behind"]), (True, 0, 0, 0))
        self.assertEqual((feature["ahead"], feature["behind"], feature["merged_into_base"]), (3, 1, False))
        self.assertEqual(feature["fork_point"], fork[:7])
        self.assertEqual(feature["lane"], 1)
        self.assertEqual(g["head"], "main")

    def test_merged_and_deleted_branch_leaves_a_dotted_detour(self):
        self.make(1)
        self.git("checkout", "-q", "-b", "side")
        self.make(2, "s")
        self.git("checkout", "-q", "main")
        self.git("merge", "--no-ff", "-q", "-m", "merge side", "side")
        self.git("branch", "-D", "side")
        g = self.graph()
        merge, fork = g["nodes"]
        self.assertIn("merge", merge["roles"])
        self.assertTrue({"fork", "root"} <= set(fork["roles"]))
        edges = sorted((e["type"], e["lane"], e["hidden_commits"]) for e in g["edges"])
        self.assertEqual(edges, [("first_parent", 0, 0), ("merge", 1, 2)])

    def test_merged_branch_that_still_exists_is_reported_as_merged(self):
        self.make(1)
        self.git("checkout", "-q", "-b", "side")
        self.make(1, "s")
        self.git("checkout", "-q", "main")
        self.git("merge", "--no-ff", "-q", "-m", "merge side", "side")
        side = next(b for b in self.graph()["branches"] if b["name"] == "side")
        self.assertEqual((side["ahead"], side["behind"], side["merged_into_base"]), (0, 1, True))

    def test_detached_head(self):
        self.make(3)
        self.git("checkout", "-q", "--detach", "HEAD~1")
        g = self.graph()
        self.assertEqual((g["head"], g["detached"]), (None, True))
        self.assertEqual([n["is_head"] for n in g["nodes"]], [False, True, False])

    def test_truncated_history(self):
        self.make(6)
        g = self.graph(max_commits=3)
        self.assertTrue(g["truncated"])
        self.assertEqual(g["summary"]["commits_scanned"], 3)
        self.assertIn("boundary", g["nodes"][-1]["roles"])
        self.assertFalse(self.graph(max_commits=6)["truncated"])

    def test_no_collapse_gives_one_node_per_commit(self):
        self.make(4)
        g = self.graph(collapse=False)
        self.assertEqual(len(g["nodes"]), 4)
        self.assertEqual({e["hidden_commits"] for e in g["edges"]}, {0})
        self.assertFalse(g["collapsed"])

    def test_only_branches_and_unknown_names(self):
        self.make(2)
        for name in ("a", "b"):
            self.git("checkout", "-q", "-b", name, "main")
            self.make(1, name)
        self.git("checkout", "-q", "main")
        g = self.graph(only_branches=["a"])
        self.assertEqual(sorted(b["name"] for b in g["branches"]), ["a", "main"])   # base added
        self.assertEqual({r["name"] for n in g["nodes"] for r in n["refs"]}, {"a", "main"})
        with self.assertRaises(ej.ExtractionError):
            self.graph(only_branches=["nope"])
        with self.assertRaises(ej.ExtractionError):
            self.graph(base="nope")

    def test_base_defaults_to_main_then_master_then_nothing(self):
        self.make(2)
        self.git("branch", "-m", "main", "master")
        self.assertEqual(self.graph()["base"], "master")
        self.git("branch", "-m", "master", "trunk")
        g = self.graph()
        self.assertIsNone(g["base"])
        self.assertEqual((g["branches"][0]["ahead"], g["branches"][0]["merged_into_base"]), (None, None))

    def test_unicode_and_comma_in_branch_names(self):
        self.make(1)
        self.git("branch", "feature/한글")
        self.git("branch", "x,y")
        names = {b["name"] for b in self.graph()["branches"]}
        self.assertEqual(names, {"main", "feature/한글", "x,y"})

    def test_remote_branches_only_when_asked(self):
        self.make(2)
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        plain = {(r["name"], r["type"]) for n in self.graph()["nodes"] for r in n["refs"]}
        withr = {(r["name"], r["type"]) for n in self.graph(include_remotes=True)["nodes"] for r in n["refs"]}
        self.assertEqual(plain, {("main", "branch")})
        self.assertEqual(withr, {("main", "branch"), ("origin/main", "remote")})   # origin/HEAD skipped

    def test_unrelated_histories_have_no_fork_point(self):
        self.make(2)
        self.git("checkout", "-q", "--orphan", "other")
        self.git("rm", "-rf", "-q", ".")
        self.write("z.txt", "z\n")
        self.commit("unrelated root")
        other = next(b for b in self.graph()["branches"] if b["name"] == "other")
        self.assertEqual((other["fork_point"], other["ahead"], other["behind"]), (None, 1, 2))

    def test_result_is_json_serialisable_and_has_the_documented_keys(self):
        self.make(3)
        g = json.loads(json.dumps(self.graph()))
        self.assertEqual(g["kind"], "branch_graph")
        self.assertEqual(g["schema_version"], ej.BRANCH_SCHEMA_VERSION)
        self.assertEqual(set(g["nodes"][0]), {"row", "lane", "id", "full_id", "roles", "refs",
                                              "is_head", "parent_count", "subject", "author", "date"})
        self.assertEqual(set(g["edges"][0]), {"from_row", "to_row", "lane", "type", "hidden_commits"})

    def test_not_a_repository(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(ej.ExtractionError):
                ej.extract_branches(repo=empty)

    def test_command_line(self):
        self.make(2)
        out = self.repo.parent / (self.repo.name + "-graph.json")
        self.addCleanup(lambda: out.unlink(missing_ok=True))
        self.assertEqual(ej.main(["--branches", "--repo", str(self.repo), "-o", str(out), "main"]), 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["kind"], "branch_graph")
        self.assertEqual(ej.main(["--branches", "--repo", str(self.repo), "nope"]), 1)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ej.main(["--repo", str(self.repo), "--base", "main"])   # needs --branches


if __name__ == "__main__":
    unittest.main()
