#!/usr/bin/env python3
"""branch_pins: draw the branch graph as Dot Pad pins (reference renderer).

This file is NOT part of the extraction contract. ``extraction_json.extract_branches``
already gives every node a row and a lane; this module is one way of turning that
into the 60 x 40 pins of the graphic area, so the data can be looked at (terminal
preview) and so a renderer written elsewhere (HunkBrowser, C#) has something to be
compared with. It only needs the JSON produced by ``extract_branches``.

Conventions, the same as ``HunkBrowser/Browser.cs``: ``pins[y][x]``, y grows
downwards, 40 rows by 60 columns, 30 x 10 cells of 2 x 4 pins.

Drawing rules (my proposal, NOT yet tried on a real Dot Pad)::

    lane          one vertical line per column, 6 pins apart (up to 9 lanes)
    node          3 x 3 square; merge commits are a "+" instead
    edge          1 pin wide line; it bends next to the child or next to the parent
    edge with     dotted line (every other pin): "commits were folded here"
      hidden commits
    boundary      short dotted stub below the node: "history continues, not read"
    up/down arrow top-right / bottom-right corner: more rows exist on another page

One page shows 7 nodes. ``render_pages`` returns every page; the navigation between
pages is a user-interface decision that belongs to whoever builds the navigation.

Usage::

    python extraction_json.py --branches -o graph.json
    python branch_pins.py graph.json              # braille preview of page 1
    python branch_pins.py graph.json --page 2 --ascii
    python branch_pins.py --repo ../some/repo     # extract and preview in one go
    python branch_pins.py graph.json -o pins.json # all pages as JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Optional, Sequence

SCHEMA_VERSION = "1.0"
WIDTH, HEIGHT = 60, 40

TOP = 1             # first pin row of the first node's marker
ROW_PITCH = 6       # pin rows between two consecutive nodes
LEFT = 2            # pin column of the centre of lane 0
LANE_PITCH = 6      # pin columns between two lanes
MARKER = 3          # nodes are MARKER x MARKER pins
MAX_LANES = 9       # a 10th lane would run into the page arrows
NODES_PER_PAGE = (HEIGHT - TOP - MARKER) // ROW_PITCH + 1

# Braille dot bit for [row][column] inside a 2 x 4 cell (same as the C# simulator).
_CELL_BIT = ((0, 3), (1, 4), (2, 5), (6, 7))


class _Canvas:
    def __init__(self) -> None:
        self.grid = [[False] * WIDTH for _ in range(HEIGHT)]

    def dot(self, x: int, y: int) -> None:
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:   # lines may run off the page: clip
            self.grid[y][x] = True

    def line(self, x0: int, y0: int, x1: int, y1: int, dotted: bool = False) -> None:
        """A horizontal or vertical run of pins. Dotted: every other pin, ends kept."""
        n = max(abs(x1 - x0), abs(y1 - y0))
        sx, sy = (x1 > x0) - (x1 < x0), (y1 > y0) - (y1 < y0)
        for i in range(n + 1):
            if not (dotted and i % 2 == 1 and i != n):
                self.dot(x0 + sx * i, y0 + sy * i)

    def rows(self) -> list[str]:
        return ["".join("#" if pin else "." for pin in row) for row in self.grid]


def _x(lane: int) -> int:
    return LEFT + LANE_PITCH * lane


def _y(row: int, first_row: int) -> int:
    return TOP + ROW_PITCH * (row - first_row)


def render_page(graph: dict, first_row: int = 0) -> dict:
    """Draw the ``NODES_PER_PAGE`` nodes starting at ``first_row``.

    Returns ``first_row``, ``last_row``, ``has_more_above``, ``has_more_below``,
    ``overflow`` (some lane did not fit, so it was left out) and ``pins``: 40 strings
    of 60 characters, ``#`` for a raised pin and ``.`` for a flat one.
    """
    nodes, edges = graph["nodes"], graph["edges"]
    last_row = min(first_row + NODES_PER_PAGE, len(nodes)) - 1
    canvas = _Canvas()
    overflow = False

    # Lines first and markers after, so a marker is never cut by a line ending in it.
    for e in edges:
        a, b = e["from_row"], e["to_row"]
        if b < first_row or a > last_row:
            continue                          # entirely above or below this page
        lane_a, lane_b = nodes[a]["lane"], nodes[b]["lane"]
        if max(lane_a, e["lane"], lane_b) >= MAX_LANES:
            overflow = True
            continue
        xa, xt, xb = _x(lane_a), _x(e["lane"]), _x(lane_b)
        ya = _y(a, first_row) + MARKER        # first pin under the child's marker
        yb = _y(b, first_row) - 1             # pin right above the parent's marker
        dotted = e["hidden_commits"] > 0
        if xt != xa:
            canvas.line(xa, ya, xt, ya, dotted)   # bend next to the child
        canvas.line(xt, ya, xt, yb, dotted)
        if xt != xb:
            canvas.line(xt, yb, xb, yb, dotted)   # bend next to the parent

    for node in nodes[first_row:last_row + 1]:
        if node["lane"] >= MAX_LANES:
            overflow = True
            continue
        cx, top = _x(node["lane"]), _y(node["row"], first_row)
        cy = top + 1
        if "merge" in node["roles"]:
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                canvas.dot(cx + dx, cy + dy)
        else:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    canvas.dot(cx + dx, cy + dy)
        if "boundary" in node["roles"]:
            canvas.line(cx, top + MARKER, cx, top + MARKER + 2, dotted=True)

    has_above, has_below = first_row > 0, last_row < len(nodes) - 1
    if has_above:
        for x, y in ((58, 0), (57, 1), (58, 1), (59, 1)):
            canvas.dot(x, y)
    if has_below:
        for x, y in ((57, 38), (58, 38), (59, 38), (58, 39)):
            canvas.dot(x, y)

    return {"first_row": first_row, "last_row": last_row, "has_more_above": has_above,
            "has_more_below": has_below, "overflow": overflow, "pins": canvas.rows()}


def render_pages(graph: dict) -> list[dict]:
    """Every page of the graph, top to bottom (one blank page for an empty graph)."""
    starts = range(0, max(len(graph["nodes"]), 1), NODES_PER_PAGE)
    return [{"page": i, **render_page(graph, first)} for i, first in enumerate(starts)]


def pages_document(graph: dict) -> dict:
    """The JSON document written next to a graph: all pages plus how to read them."""
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "branch_pins",
        "width": WIDTH,
        "height": HEIGHT,
        "legend": {"#": "raised pin", ".": "flat pin"},
        "nodes_per_page": NODES_PER_PAGE,
        "pages": render_pages(graph),
    }


def to_braille(pins: Sequence[str]) -> list[str]:
    """Preview of the pins as Unicode braille: 10 lines of 30 characters, one per cell."""
    lines = []
    for cell_y in range(HEIGHT // 4):
        chars = []
        for cell_x in range(WIDTH // 2):
            bits = 0
            for r in range(4):
                for c in range(2):
                    if pins[cell_y * 4 + r][cell_x * 2 + c] == "#":
                        bits |= 1 << _CELL_BIT[r][c]
            chars.append(chr(0x2800 + bits))
        lines.append("".join(chars))
    return lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preview the branch graph as Dot Pad pins (reference renderer).")
    parser.add_argument("graph", nargs="?",
                        help="JSON from `extraction_json.py --branches`, or - for stdin")
    parser.add_argument("--repo", help="extract the graph from this repository instead")
    parser.add_argument("--base", help="with --repo: reference branch")
    parser.add_argument("--page", type=int, default=1, help="page to show (default: 1)")
    parser.add_argument("--ascii", action="store_true",
                        help="print the 40 x 60 pins ('#' raised) instead of the braille preview")
    parser.add_argument("-o", "--output", help="write all pages as JSON to this file")
    args = parser.parse_args(argv)
    if bool(args.graph) == bool(args.repo):
        parser.error("give either a graph JSON file (or -) or --repo")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # braille needs UTF-8 on Windows consoles

    if args.repo:
        import extraction_json
        try:
            graph = extraction_json.extract_branches(repo=args.repo, base=args.base)
        except extraction_json.ExtractionError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    else:
        if args.graph == "-":
            text = sys.stdin.read()
        else:
            with open(args.graph, encoding="utf-8") as fh:
                text = fh.read()
        graph = json.loads(text)
        if graph.get("kind") != "branch_graph":
            print("error: not a branch graph (expected kind = 'branch_graph')", file=sys.stderr)
            return 1

    document = pages_document(graph)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
    pages = document["pages"]
    if not 1 <= args.page <= len(pages):
        print(f"error: --page must be between 1 and {len(pages)}", file=sys.stderr)
        return 1
    page = pages[args.page - 1]
    notes = [f"rows {page['first_row']}-{page['last_row']} of {len(graph['nodes'])}"]
    notes += ["more above"] * page["has_more_above"] + ["more below"] * page["has_more_below"]
    notes += ["LANES DID NOT FIT"] * page["overflow"]
    print(f"page {args.page}/{len(pages)} ({', '.join(notes)})")
    if args.ascii:
        print("\n".join(page["pins"]))
    else:
        print("\n".join("|" + line + "|" for line in to_braille(page["pins"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
