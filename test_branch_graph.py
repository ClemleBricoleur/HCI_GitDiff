"""Tests for the branch graph: layout_graph, extract_branches and the pins renderer.

Run with:  python -m unittest -v
"""

import contextlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path

import branch_pins as bp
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


def graph_dict(commits, refs=None, base=None, head=None, collapse=True):
    refs = {cid: label(*names) for cid, names in (refs or {}).items()}
    nodes, edges = ej.layout_graph(commits, refs, head, base, collapse)
    return {"kind": "branch_graph", "nodes": nodes, "edges": edges}


def raised(page):
    """The set of (x, y) pins that are up."""
    return {(x, y) for y, row in enumerate(page["pins"]) for x, ch in enumerate(row) if ch == "#"}


class BranchPins(unittest.TestCase):
    def test_a_blank_graph_is_one_blank_page(self):
        pages = bp.render_pages({"nodes": [], "edges": []})
        self.assertEqual(len(pages), 1)
        self.assertEqual(raised(pages[0]), set())
        self.assertEqual((len(pages[0]["pins"]), {len(r) for r in pages[0]["pins"]}), (40, {60}))

    def test_a_plain_node_is_a_filled_3_by_3_square(self):
        page = bp.render_page(graph_dict([commit("a")], {"a": ["main"]}))
        self.assertEqual(raised(page), {(x, y) for x in (1, 2, 3) for y in (1, 2, 3)})

    def test_a_merge_node_is_a_plus(self):
        page = bp.render_page(graph_dict([commit("m", "a", "b"), commit("a"), commit("b")],
                                         {"m": ["main"]}))
        top = {p for p in raised(page) if p[1] <= 3}
        self.assertEqual(top, {(2, 1), (1, 2), (2, 2), (3, 2), (2, 3)})

    def test_an_edge_with_hidden_commits_is_dotted_and_a_plain_edge_is_solid(self):
        def line(commits):
            page = bp.render_page(graph_dict(commits, {commits[0]["id"]: ["main"]}))
            return sorted(y for x, y in raised(page) if x == 2 and 4 <= y <= 6)
        self.assertEqual(line([commit("b", "a"), commit("a")]), [4, 5, 6])                  # adjacent
        self.assertEqual(line([commit("c", "b"), commit("b", "a"), commit("a")]), [4, 6])   # one folded

    def test_a_branch_bends_into_the_fork_next_to_the_parent(self):
        graph = graph_dict([commit("x", "f"), commit("m", "f"), commit("f")],
                           {"x": ["feature"], "m": ["main"]}, base="m")
        pins = raised(bp.render_page(graph))
        # x sits in lane 1 (column 8); its line comes down and bends left, just above f.
        bend_row = bp._y(2, 0) - 1
        self.assertTrue(all((x, bend_row) in pins for x in range(2, 9)))
        self.assertTrue(all((8, y) in pins for y in range(4, bend_row + 1)))

    def test_a_merge_edge_bends_next_to_the_child(self):
        graph = {"nodes": [{"row": 0, "lane": 0, "roles": ["merge"]}, {"row": 1, "lane": 1, "roles": []}],
                 "edges": [{"from_row": 0, "to_row": 1, "lane": 1, "type": "merge", "hidden_commits": 0}]}
        pins = raised(bp.render_page(graph))
        ya = bp._y(0, 0) + bp.MARKER
        self.assertTrue(all((x, ya) in pins for x in range(2, 9)))   # leaves lane 0 at once
        self.assertTrue(all((8, y) in pins for y in range(ya, bp._y(1, 0))))

    def test_pages_and_arrows(self):
        ids = [f"c{i:02d}" for i in range(15)]
        commits = [commit(c, ids[i + 1]) if i < 14 else commit(c) for i, c in enumerate(ids)]
        pages = bp.render_pages(graph_dict(commits, collapse=False))
        self.assertEqual([(p["first_row"], p["last_row"]) for p in pages], [(0, 6), (7, 13), (14, 14)])
        self.assertEqual([(p["has_more_above"], p["has_more_below"]) for p in pages],
                         [(False, True), (True, True), (True, False)])
        up, down = (58, 0), (58, 39)
        self.assertEqual([(up in raised(p), down in raised(p)) for p in pages],
                         [(False, True), (True, True), (True, False)])
        for page in pages:                       # the arrows stay clear of the graph itself
            self.assertTrue(all(x < 57 for x, y in raised(page) if 2 <= y <= 36))

    def test_lanes_that_do_not_fit_are_reported(self):
        graph = {"nodes": [{"row": 0, "lane": bp.MAX_LANES, "roles": []}], "edges": []}
        page = bp.render_page(graph)
        self.assertTrue(page["overflow"])
        self.assertEqual(raised(page), set())

    def test_braille_uses_the_cell_layout_of_the_simulator(self):
        def one(x, y):
            pins = ["." * 60 for _ in range(40)]
            pins[y] = pins[y][:x] + "#" + pins[y][x + 1:]
            return bp.to_braille(pins)[0][0]
        # (column, row) inside a 2 x 4 cell -> braille dot, as in HunkBrowser's Draw().
        self.assertEqual([one(0, 0), one(0, 1), one(0, 2), one(1, 0), one(1, 1), one(1, 2),
                          one(0, 3), one(1, 3)],
                         [chr(0x2800 + (1 << bit)) for bit in range(8)])
        lines = bp.to_braille(["#" * 60] * 40)
        self.assertEqual((len(lines), {len(line) for line in lines}, lines[0][0]), (10, {30}, "⣿"))

    def test_document_describes_how_to_read_the_pins(self):
        doc = bp.pages_document(graph_dict([commit("a")], {"a": ["main"]}))
        self.assertEqual((doc["kind"], doc["width"], doc["height"], doc["nodes_per_page"]),
                         ("branch_pins", 60, 40, 7))
        self.assertEqual(doc["legend"], {"#": "raised pin", ".": "flat pin"})

    def test_command_line(self):
        graph = graph_dict([commit("b", "a"), commit("a")], {"b": ["main"]})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.json"
            path.write_text(json.dumps(graph), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(bp.main([str(path)]), 0)
                self.assertEqual(bp.main([str(path), "--ascii"]), 0)
            text = out.getvalue()
            self.assertIn("page 1/1", text)
            # The braille preview. The square at x=1..3, y=1..3 gives, by hand: the cell
            # with its right pins on rows 1-3 is U+28B0, the next one U+28F6.
            self.assertIn("⢰⣶", text)
            self.assertEqual(text.count("#"), 2 * 9 + 3)   # two 3x3 nodes and a 3-pin line
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bp.main([str(path), "--page", "3"]), 1)
                path.write_text('{"kind": "diff"}', encoding="utf-8")
                self.assertEqual(bp.main([str(path)]), 1)



def chain(n):
    """n commits in one line, newest first, the newest one on main."""
    ids = [f"c{i:02d}" for i in range(n)]
    return graph_dict([commit(c, ids[i + 1]) if i < n - 1 else commit(c) for i, c in enumerate(ids)],
                      {ids[0]: ["main"]}, collapse=False)


def block(cx, cy, r):
    return {(x, y) for x in range(cx - r, cx + r + 1) for y in range(cy - r, cy + r + 1)}


class HorizontalAndSelection(unittest.TestCase):
    """The horizontal layout and the selected-commit cues (after the Nov. 2026 mentoring)."""

    def fork(self):
        # f is the fork; x (feature, lane 1) and m (main, lane 0) both start from it.
        return graph_dict([commit("x", "f"), commit("m", "f"), commit("f", "r"), commit("r")],
                          {"x": ["feature"], "m": ["main"]}, base="m")

    def test_horizontal_puts_the_oldest_commit_on_the_left(self):
        page = bp.render_page(chain(2), orientation="horizontal")
        self.assertEqual(raised(page) & block(4, 5, 1), block(4, 5, 1))     # oldest, x = 4
        self.assertEqual(raised(page) & block(10, 5, 1), block(10, 5, 1))   # newest, x = 10
        self.assertTrue(all((x, 5) in raised(page) for x in range(4, 11)))  # the line between

    def test_horizontal_pages_and_arrows(self):
        pages = bp.render_pages(chain(25), orientation="horizontal")
        self.assertEqual([(p["first_row"], p["last_row"]) for p in pages], [(0, 9), (10, 19), (20, 24)])
        newer, older = (59, 38), (0, 38)
        self.assertEqual([(newer in raised(p), older in raised(p)) for p in pages],
                         [(False, True), (True, True), (True, False)])
        self.assertEqual(bp.page_of(12, "horizontal"), 1)

    def test_lanes_become_rows_and_bends_are_45_degrees(self):
        pins = raised(bp.render_page(self.fork(), orientation="horizontal"))
        # x (newest, lane 1 = pin row 11) joins the fork f (lane 0 = row 5) with a diagonal.
        x_centre = (4 + 6 * 3, 11)            # 4 nodes on the page: x is the 4th from the left
        self.assertEqual(pins & block(*x_centre, 1), block(*x_centre, 1))
        self.assertTrue({(13, 8), (12, 7)} <= pins)

    def test_default_selection_is_a_pointer_a_lane_tick_and_a_big_block(self):
        graph = self.fork()
        page = bp.render_page(graph, orientation="horizontal", selected=0)
        pins, cx, cy = raised(page), 4 + 6 * 3, 11
        self.assertTrue({(cx - 1, 0), (cx, 0), (cx + 1, 0), (cx, 1), (cx, 2)} <= pins)   # pointer
        self.assertTrue({(0, cy), (1, cy)} <= pins)                                       # lane tick
        self.assertEqual(pins & block(cx, cy, 3), block(cx, cy, 2))                      # 5x5 + flat ring

    def test_cross_and_hollow_variants(self):
        graph, cx, cy = self.fork(), 4 + 6 * 3, 11
        cross = raised(bp.render_page(graph, orientation="horizontal", selected=0, highlight=["cross"]))
        self.assertEqual(cross & block(cx, cy, 2), {(cx + d, cy + d) for d in range(-2, 3)}
                         | {(cx + d, cy - d) for d in range(-2, 3)})
        hollow = raised(bp.render_page(graph, orientation="horizontal", selected=0, highlight=["hollow"]))
        self.assertEqual(hollow & block(cx, cy, 2), block(cx, cy, 2) - {(cx, cy)})
        for pins in (cross, hollow):                       # no pointer unless "marker" is asked
            self.assertNotIn((cx, 0), pins)

    def test_lineage_is_two_pins_wide_only_on_the_selected_line(self):
        graph = chain(4)
        plain = raised(bp.render_page(graph, orientation="horizontal"))
        thick = raised(bp.render_page(graph, orientation="horizontal", selected=0, highlight=["lineage"]))
        added = thick - plain
        self.assertTrue(added)
        self.assertTrue(all(y == 6 for _, y in added))     # one row under the line (row 5)
        for row in range(4):                                # never touching a node
            cx = 4 + 6 * (3 - row)
            self.assertFalse(added & block(cx, 5, 2))
        other = raised(bp.render_page(graph, orientation="horizontal", selected=3, highlight=["lineage"]))
        self.assertEqual(other, plain)                      # the oldest commit has no line behind it

    def test_selection_off_the_page_changes_nothing(self):
        graph = chain(12)
        self.assertEqual(bp.render_page(graph, orientation="horizontal", selected=11),
                         bp.render_page(graph, orientation="horizontal"))
        # Vertically the top pin row is empty, so a leaked lane tick would show there.
        self.assertEqual(bp.render_page(graph, selected=10), bp.render_page(graph))

    def test_vertical_selection_points_from_the_right_edge(self):
        pins = raised(bp.render_page(chain(2), selected=1))
        cy = bp._y(1, 0) + 1
        self.assertTrue({(54, cy), (55, cy), (56, cy - 1), (56, cy), (56, cy + 1)} <= pins)

    def test_bad_arguments(self):
        with self.assertRaises(ValueError):
            bp.render_page(chain(2), orientation="diagonal")
        with self.assertRaises(ValueError):
            bp.render_page(chain(2), selected=0, highlight=["sparkle"])

    def test_png_is_a_valid_picture_of_the_pins(self):
        import struct
        import zlib
        page = bp.render_page(chain(2), orientation="horizontal")
        data = bp.to_png(page["pins"], scale=12)
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (720, 480))
        start = data.index(b"IDAT") + 4
        length = struct.unpack(">I", data[start - 8:start - 4])[0]
        raw = zlib.decompress(data[start:start + length])
        self.assertEqual(len(raw), 480 * (1 + 720 * 3))
        def pixel(px, py):
            i = py * (1 + 720 * 3) + 1 + px * 3
            return raw[i:i + 3]
        self.assertEqual(pixel(4 * 12 + 6, 5 * 12 + 6), bytes((238, 242, 243)))   # raised pin centre
        self.assertEqual(pixel(30 * 12 + 6, 30 * 12 + 6), bytes((52, 61, 67)))     # flat pin centre

    def test_command_line_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, png = Path(tmp) / "graph.json", Path(tmp) / "sel.png"
            path.write_text(json.dumps(self.fork()), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(bp.main([str(path), "--horizontal", "--select", "0",
                                          "--highlight", "marker,lineage", "--png", str(png)]), 0)
            self.assertEqual(png.read_bytes()[:4], b"\x89PNG")
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(bp.main([str(path), "--select", "9"]), 1)
                self.assertEqual(bp.main([str(path), "--select", "0", "--highlight", "sparkle"]), 1)


if __name__ == "__main__":
    unittest.main()
