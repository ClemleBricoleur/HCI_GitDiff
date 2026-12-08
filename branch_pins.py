#!/usr/bin/env python3
"""branch_pins: draw the branch graph as Dot Pad pins (reference renderer).

This file is NOT part of the extraction contract. ``extraction_json.extract_branches``
already gives every node a row and a lane; this module is one way of turning that
into the 60 x 40 pins of the graphic area, so the data can be looked at (terminal
preview, PNG) and so renderers written elsewhere (HunkBrowser's Graph.cs, the VS Code
emulator) have something to be compared with. It only needs the JSON produced by
``extract_branches``.

Conventions, the same as ``HunkBrowser/Browser.cs``: ``pins[y][x]``, y grows
downwards, 40 rows by 60 columns, 30 x 10 cells of 2 x 4 pins.

Two orientations::

    vertical    (default) newest commit at the top, one column per lane, 7 commits
                per page. HunkBrowser's Graph.cs draws exactly this.
    horizontal  oldest commit on the left, one row per lane, 10 commits per page,
                45 degree bends where there is room: the layout the team presented.

Drawing rules (a proposal, NOT yet validated by touch on a real Dot Pad)::

    node          3 x 3 square; merge commits are a "+" instead
    edge          1 pin wide line
    edge with     dotted line (every other pin): "commits were folded here"
      hidden commits
    boundary      short dotted stub: "history continues, not read"
    page arrows   more commits exist on another page

Selected commit (``selected=<row>``). After the mentoring session the selection has
to be found by touch quickly, so it can combine several cues (``highlight=``)::

    marker   a pointer in the empty margin, in line with the selected commit (top
             edge in horizontal, right edge in vertical), plus a short tick on the
             edge for the selected lane (left edge in horizontal, top in vertical)
    big      the selected node is a filled 5 x 5 block with a clear ring around it
    lineage  the line the selected commit came from (its first parents) is 2 pins wide
    cross    the selected node is a 5 x 5 "X"            (for comparison)
    hollow   5 x 5 block with the centre pin lowered      (the earlier design, to compare)

The default is ``("marker", "big")``. Which cue works best is a question for a test on
the device.

Usage::

    python extraction_json.py --branches -o graph.json
    python branch_pins.py graph.json                        # braille preview of page 1
    python branch_pins.py graph.json --horizontal --select 2
    python branch_pins.py graph.json --horizontal --select 2 --highlight marker,lineage --png sel.png
    python branch_pins.py --repo ../some/repo               # extract and preview in one go
    python branch_pins.py graph.json -o pins.json           # all pages as JSON
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
import zlib
from typing import Optional, Sequence

SCHEMA_VERSION = "1.0"
WIDTH, HEIGHT = 60, 40

# Vertical layout (HunkBrowser/Graph.cs mirrors these numbers: keep them in sync).
TOP = 1             # first pin row of the first node's marker
ROW_PITCH = 6       # pin rows between two consecutive nodes
LEFT = 2            # pin column of the centre of lane 0
LANE_PITCH = 6      # pin columns between two lanes
MARKER = 3          # nodes are MARKER x MARKER pins
MAX_LANES = 9       # a 10th lane would run into the page arrows
NODES_PER_PAGE = (HEIGHT - TOP - MARKER) // ROW_PITCH + 1   # 7

# Horizontal layout. Rows 0-2 are kept free for the selection pointer and columns
# 0-1 for the lane tick, so both always land on empty space.
H_LEFT = 4          # pin column of the centre of the oldest commit on the page
H_PITCH = 6         # pin columns between two consecutive commits
H_TOP = 5           # pin row of the centre of lane 0
H_LANE_PITCH = 6    # pin rows between two lanes
H_MAX_LANES = 6
H_NODES_PER_PAGE = (WIDTH - 1 - H_LEFT - 1) // H_PITCH + 1   # 10

HIGHLIGHTS = ("marker", "big", "lineage", "cross", "hollow")
DEFAULT_HIGHLIGHT = ("marker", "big")

# Braille dot bit for [row][column] inside a 2 x 4 cell (same as the C# simulator).
_CELL_BIT = ((0, 3), (1, 4), (2, 5), (6, 7))


class _Canvas:
    def __init__(self) -> None:
        self.grid = [[False] * WIDTH for _ in range(HEIGHT)]

    def dot(self, x: int, y: int, on: bool = True) -> None:
        if 0 <= x < WIDTH and 0 <= y < HEIGHT:   # lines may run off the page: clip
            self.grid[y][x] = on

    def line(self, x0: int, y0: int, x1: int, y1: int, dotted: bool = False) -> None:
        """A horizontal, vertical or 45 degree run. Dotted: every other pin, ends kept."""
        n = max(abs(x1 - x0), abs(y1 - y0))
        sx, sy = (x1 > x0) - (x1 < x0), (y1 > y0) - (y1 < y0)
        for i in range(n + 1):
            if not (dotted and i % 2 == 1 and i != n):
                self.dot(x0 + sx * i, y0 + sy * i)

    def any_line(self, x0: int, y0: int, x1: int, y1: int, dotted: bool = False) -> None:
        """Any slope (Bresenham), for the rare bend that has no room for 45 degrees."""
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err, i = dx + dy, 0
        while True:
            if not (dotted and i % 2 == 1) or (x0, y0) == (x1, y1):
                self.dot(x0, y0)
            if (x0, y0) == (x1, y1):
                return
            e2, i = 2 * err, i + 1
            if e2 >= dy:
                err, x0 = err + dy, x0 + sx
            if e2 <= dx:
                err, y0 = err + dx, y0 + sy

    def rows(self) -> list[str]:
        return ["".join("#" if pin else "." for pin in row) for row in self.grid]


def _x(lane: int) -> int:
    return LEFT + LANE_PITCH * lane


def _y(row: int, first_row: int) -> int:
    return TOP + ROW_PITCH * (row - first_row)


def nodes_per_page(orientation: str = "vertical") -> int:
    return H_NODES_PER_PAGE if orientation == "horizontal" else NODES_PER_PAGE


def page_of(row: int, orientation: str = "vertical") -> int:
    """Index of the page (as returned by render_pages) that shows ``row``."""
    return row // nodes_per_page(orientation)


def _lineage(edges: Sequence[dict], selected: int) -> set[int]:
    """Indexes of the edges on the first-parent line the selected commit came from."""
    by_child = {e["from_row"]: i for i, e in enumerate(edges) if e["type"] == "first_parent"}
    chain, row = set(), selected
    while row in by_child:
        i = by_child[row]
        chain.add(i)
        row = edges[i]["to_row"]
    return chain


def render_page(graph: dict, first_row: int = 0, orientation: str = "vertical",
                selected: Optional[int] = None,
                highlight: Sequence[str] = DEFAULT_HIGHLIGHT) -> dict:
    """Draw the page of nodes starting at ``first_row``.

    Returns ``first_row``, ``last_row``, ``has_more_above``, ``has_more_below``,
    ``overflow`` (some lane did not fit, so it was left out) and ``pins``: 40 strings
    of 60 characters, ``#`` for a raised pin and ``.`` for a flat one. "Above" means
    newer commits: in horizontal mode they are on the right.

    ``selected`` is a row to highlight (ignored when it is not on this page) with the
    cues named in ``highlight`` (see the module docstring).
    """
    if orientation not in ("vertical", "horizontal"):
        raise ValueError(f"orientation must be 'vertical' or 'horizontal', not {orientation!r}")
    unknown = set(highlight) - set(HIGHLIGHTS)
    if unknown:
        raise ValueError(f"unknown highlight {sorted(unknown)}; choose from {HIGHLIGHTS}")
    horizontal = orientation == "horizontal"
    nodes, edges = graph["nodes"], graph["edges"]
    last_row = min(first_row + nodes_per_page(orientation), len(nodes)) - 1
    max_lanes = H_MAX_LANES if horizontal else MAX_LANES
    on_page = selected is not None and first_row <= selected <= last_row
    cues = set(highlight) if on_page else set()
    thick = _lineage(edges, selected) if "lineage" in cues else set()
    canvas = _Canvas()
    overflow = False

    def centre(row: int, lane: int) -> tuple[int, int]:
        if horizontal:
            return H_LEFT + H_PITCH * (last_row - row), H_TOP + H_LANE_PITCH * lane
        return _x(lane), _y(row, first_row) + 1

    def draw_edge(e: dict, canvas: _Canvas, shift: int = 0) -> None:
        a, b = e["from_row"], e["to_row"]
        dotted = e["hidden_commits"] > 0
        if not horizontal:
            # Exactly the original vertical drawing (Graph.cs relies on it).
            xa, xt, xb = _x(nodes[a]["lane"]) + shift, _x(e["lane"]) + shift, _x(nodes[b]["lane"]) + shift
            ya = _y(a, first_row) + MARKER
            yb = _y(b, first_row) - 1
            if xt != xa:
                canvas.line(xa, ya, xt, ya, dotted)    # bend next to the child
            canvas.line(xt, ya, xt, yb, dotted)
            if xt != xb:
                canvas.line(xt, yb, xb, yb, dotted)    # bend next to the parent
            return
        # Horizontal: from the child (right) to the parent (left), centre to centre;
        # the markers drawn afterwards cover the ends. Bends are 45 degrees when the
        # gap allows it, which is easier to follow with a finger than a jagged slope.
        (xc, yc), (xp, yp) = centre(a, nodes[a]["lane"]), centre(b, nodes[b]["lane"])
        yt = H_TOP + H_LANE_PITCH * e["lane"]
        yc, yp, yt = yc + shift, yp + shift, yt + shift
        d1, d2 = abs(yt - yc), abs(yt - yp)
        if d1 + d2 <= xc - xp:
            canvas.line(xc, yc, xc - d1, yt, dotted)
            canvas.line(xc - d1, yt, xp + d2, yt, dotted)
            canvas.line(xp + d2, yt, xp, yp, dotted)
        else:
            canvas.any_line(xc, yc, xp, yp, dotted)

    # Lines first and markers after, so a marker is never cut by a line ending in it.
    extra = _Canvas()                         # the second line of the thick lineage
    for i, e in enumerate(edges):
        a, b = e["from_row"], e["to_row"]
        if b < first_row or a > last_row:
            continue                          # entirely before or after this page
        if max(nodes[a]["lane"], e["lane"], nodes[b]["lane"]) >= max_lanes:
            overflow = True
            continue
        draw_edge(e, canvas)
        if i in thick:
            draw_edge(e, extra, shift=1)      # a second, parallel line: 2 pins wide
    # The thick line keeps one flat pin away from every node, or the nodes along it
    # would merge into one bar and could no longer be counted by touch.
    centres = [centre(n["row"], n["lane"]) for n in nodes[first_row:last_row + 1]]
    for y, row in enumerate(extra.grid):
        for x, up in enumerate(row):
            if up and all(max(abs(x - cx), abs(y - cy)) > 2 for cx, cy in centres):
                canvas.dot(x, y)

    for node in nodes[first_row:last_row + 1]:
        if node["lane"] >= max_lanes:
            overflow = True
            continue
        cx, cy = centre(node["row"], node["lane"])
        if node["row"] == selected and cues & {"big", "cross", "hollow"}:
            for dx in range(-3, 4):             # a flat ring makes the block stand out
                for dy in range(-3, 4):
                    canvas.dot(cx + dx, cy + dy, False)
            for dx in range(-2, 3):
                for dy in range(-2, 3):
                    if "cross" in cues:
                        if abs(dx) == abs(dy):
                            canvas.dot(cx + dx, cy + dy)
                    elif not ("hollow" in cues and dx == dy == 0):
                        canvas.dot(cx + dx, cy + dy)
        elif "merge" in node["roles"]:
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                canvas.dot(cx + dx, cy + dy)
        else:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    canvas.dot(cx + dx, cy + dy)
        if "boundary" in node["roles"]:
            if horizontal:
                canvas.line(cx - 2, cy, cx - 4, cy, dotted=True)
            else:
                canvas.line(cx, cy + 2, cx, cy + 4, dotted=True)

    if "marker" in cues:
        cx, cy = centre(selected, nodes[selected]["lane"])
        if horizontal:
            for x, y in ((cx - 1, 0), (cx, 0), (cx + 1, 0), (cx, 1), (cx, 2)):   # down arrow
                canvas.dot(x, y)
            canvas.line(0, cy, 1, cy)                                           # lane tick
        else:
            for x, y in ((56, cy - 1), (56, cy), (56, cy + 1), (55, cy), (54, cy)):  # left arrow
                canvas.dot(x, y)
            canvas.line(cx - 1, 0, cx + 1, 0)                                   # lane tick

    has_above, has_below = first_row > 0, last_row < len(nodes) - 1
    if horizontal:
        newer, older = ((58, 37), (58, 38), (59, 38), (58, 39)), ((1, 37), (0, 38), (1, 38), (1, 39))
        for present, arrow in ((has_above, newer), (has_below, older)):
            if present:
                for x, y in arrow:
                    canvas.dot(x, y)
    else:
        if has_above:
            for x, y in ((58, 0), (57, 1), (58, 1), (59, 1)):
                canvas.dot(x, y)
        if has_below:
            for x, y in ((57, 38), (58, 38), (59, 38), (58, 39)):
                canvas.dot(x, y)

    return {"first_row": first_row, "last_row": last_row, "has_more_above": has_above,
            "has_more_below": has_below, "overflow": overflow, "pins": canvas.rows()}


def render_pages(graph: dict, orientation: str = "vertical", selected: Optional[int] = None,
                 highlight: Sequence[str] = DEFAULT_HIGHLIGHT) -> list[dict]:
    """Every page of the graph, newest first (one blank page for an empty graph)."""
    starts = range(0, max(len(graph["nodes"]), 1), nodes_per_page(orientation))
    return [{"page": i, **render_page(graph, first, orientation, selected, highlight)}
            for i, first in enumerate(starts)]


def pages_document(graph: dict, orientation: str = "vertical") -> dict:
    """The JSON document written next to a graph: all pages plus how to read them."""
    doc = {
        "schema_version": SCHEMA_VERSION,
        "kind": "branch_pins",
        "width": WIDTH,
        "height": HEIGHT,
        "legend": {"#": "raised pin", ".": "flat pin"},
        "nodes_per_page": nodes_per_page(orientation),
        "pages": render_pages(graph, orientation),
    }
    if orientation != "vertical":
        doc["orientation"] = orientation      # absent = vertical, as in the older files
    return doc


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


def to_png(pins: Sequence[str], scale: int = 12) -> bytes:
    """A picture of the pins (raised = large light dot, flat = small dark dot) as PNG bytes.

    Standard library only. Like the device it is two-state: no colour marks anything.
    """
    background, flat, raised = (28, 34, 38), (52, 61, 67), (238, 242, 243)

    def stamp(radius: float) -> list[list[bool]]:
        c = (scale - 1) / 2
        return [[(x - c) ** 2 + (y - c) ** 2 <= radius ** 2 for x in range(scale)]
                for y in range(scale)]

    big, small = stamp(scale * 0.40), stamp(scale * 0.15)
    rows = []
    for py in range(HEIGHT * scale):
        y, sy = divmod(py, scale)
        row = bytearray()
        for x in range(WIDTH):
            up = pins[y][x] == "#"
            mask = (big if up else small)[sy]
            colour = bytes(raised if up else flat)
            bg = bytes(background)
            row += b"".join(colour if m else bg for m in mask)
        rows.append(b"\x00" + bytes(row))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", WIDTH * scale, HEIGHT * scale, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preview the branch graph as Dot Pad pins (reference renderer).")
    parser.add_argument("graph", nargs="?",
                        help="JSON from `extraction_json.py --branches`, or - for stdin")
    parser.add_argument("--repo", help="extract the graph from this repository instead")
    parser.add_argument("--base", help="with --repo: reference branch")
    parser.add_argument("--horizontal", action="store_true",
                        help="oldest commit on the left, one row per lane")
    parser.add_argument("--select", type=int, metavar="ROW",
                        help="highlight this node (its row in the graph JSON)")
    parser.add_argument("--highlight", default=",".join(DEFAULT_HIGHLIGHT),
                        help=f"comma-separated cues for --select, from: {', '.join(HIGHLIGHTS)}")
    parser.add_argument("--page", type=int,
                        help="page to show (default: 1, or the page of --select)")
    parser.add_argument("--ascii", action="store_true",
                        help="print the 40 x 60 pins ('#' raised) instead of the braille preview")
    parser.add_argument("--png", help="also save the shown page as a PNG picture")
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

    orientation = "horizontal" if args.horizontal else "vertical"
    highlight = [h for h in args.highlight.split(",") if h]
    if args.select is not None and not 0 <= args.select < len(graph["nodes"]):
        print(f"error: --select must be a row between 0 and {len(graph['nodes']) - 1}", file=sys.stderr)
        return 1
    try:
        pages = render_pages(graph, orientation, args.select, highlight)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(pages_document(graph, orientation), ensure_ascii=False, indent=2) + "\n")
    number = args.page or (page_of(args.select, orientation) + 1 if args.select is not None else 1)
    if not 1 <= number <= len(pages):
        print(f"error: --page must be between 1 and {len(pages)}", file=sys.stderr)
        return 1
    page = pages[number - 1]
    if args.png:
        with open(args.png, "wb") as fh:
            fh.write(to_png(page["pins"]))
    more = ("newer", "older") if args.horizontal else ("more above", "more below")
    notes = [f"rows {page['first_row']}-{page['last_row']} of {len(graph['nodes'])}"]
    notes += [more[0]] * page["has_more_above"] + [more[1]] * page["has_more_below"]
    notes += ["LANES DID NOT FIT"] * page["overflow"]
    print(f"page {number}/{len(pages)} ({', '.join(notes)})")
    if args.ascii:
        print("\n".join(page["pins"]))
    else:
        print("\n".join("|" + line + "|" for line in to_braille(page["pins"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
