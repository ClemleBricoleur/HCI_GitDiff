import { GitGraph, columnCount, columnOf, laneCount, laneMap } from '../model/graph';
import { PAD_HEIGHT, PAD_WIDTH, PinCanvas } from '../dotpad/pinCanvas';

/**
 * Layout: each branch is a horizontal lane, and a commit sits one column right of its
 * newest parent (see buildGraph.ts). Commits are 3x3 pin blocks with a 1 pin gap around
 * them, so a finger feels "line, gap, block, gap, line" instead of a thicker line. Branch
 * lines are 1 pin wide. Forks and merges are vertical lines between the lanes (see drawEdge).
 *
 * The selection is found like a crosshair:
 *  - a cursor arrow in the top rows (which the lanes never use) marks the selected commit's
 *    column (from the highlight study in docs/highlight);
 *  - a row marker at the left and right edge marks the selected branch's row (the graph
 *    keeps EDGE pin columns free on both sides for it);
 *  - the selected commit itself is a 5x5 diamond inside a ring of lowered pins, so its
 *    shape differs from the 3x3 squares of the other commits.
 *
 * When there are more lanes than fit, the view scrolls up and down like it pans left and
 * right: lanes above the view are cut off below the cursor rows and lanes below it at the
 * bottom edge, so a line to such a lane leaves a short stub at the top or bottom edge.
 *
 * These constants are the knobs to tune in user tests.
 */
export const LAYOUT = {
    commitSpacing: 8,  // pins from commit to commit: 5 flat pins between two 3x3 blocks
    laneSpacing: 8,    // same between lanes; shrinks when many lanes have to fit ...
    minLaneSpacing: 6, // ... but not below this: with more lanes the view scrolls up and down
    marginX: 5,        // centre of the first column (leaves the edge free, see EDGE)
    nodeRadius: 1,     // 1 => 3x3 block
    selectedRadius: 2, // 2 => 5x5 diamond
    cursorRows: 3,     // pin rows 0-2 are kept free for the cursor arrow
    edge: 3,           // pin columns kept free on each side: 2 for the row marker, 1 gap
    markerWidth: 2,    // row marker: 2 pins wide ...
    markerHeight: 3,   // ... and 3 high, centred on the branch's row
};

/** Highest and lowest lane centre, so the 5x5 selected block always fits below the cursor. */
const LANE_MIN_Y = LAYOUT.cursorRows + 1 + LAYOUT.selectedRadius;   // one flat row under the arrow
const LANE_MAX_Y = PAD_HEIGHT - 1 - LAYOUT.selectedRadius;

export interface RenderOptions {
    /** First column shown on the left edge (for panning). */
    viewStart?: number;
    /** First lane shown at the top (for scrolling up and down). Default 0, the base branch. */
    viewTop?: number;
    /** Commit drawn with a special "selected" marker. */
    selectedIndex?: number;
    /** Overrides the braille-line text (e.g. "end of main" after a blocked move). */
    message?: string;
}

export interface RenderResult {
    canvas: PinCanvas;
    /** Text for the 20-cell braille line under the graphic area. */
    text: string;
    viewStart: number;
    visibleCommits: number;
    viewTop: number;
    visibleLanes: number;
}

export function commitsPerScreen(): number {
    return Math.floor((PAD_WIDTH - 2 * LAYOUT.marginX) / LAYOUT.commitSpacing) + 1;
}

/** Most lanes on screen at once; a graph with more scrolls up and down. */
export function lanesPerScreen(): number {
    return Math.floor((LANE_MAX_Y - LANE_MIN_Y) / LAYOUT.minLaneSpacing) + 1;
}

export function renderGraph(graph: GitGraph, opts: RenderOptions = {}): RenderResult {
    const canvas = new PinCanvas();
    const perScreen = commitsPerScreen();
    const columns = columnCount(graph);
    const maxStart = Math.max(0, columns - perScreen);
    const viewStart = Math.min(Math.max(opts.viewStart ?? maxStart, 0), maxStart);

    const laneOf = laneMap(graph);
    const lanes = laneCount(graph);
    const perLanes = lanesPerScreen();
    const maxTop = Math.max(0, lanes - perLanes);
    const viewTop = Math.min(Math.max(opts.viewTop ?? 0, 0), maxTop);
    const shownLanes = Math.max(1, Math.min(lanes, perLanes));
    // The lanes on screen as far apart as fits (at most laneSpacing, never below minLaneSpacing,
    // see lanesPerScreen), centred vertically, but never up into the cursor rows.
    const laneSpacing = shownLanes > 1
        ? Math.min(LAYOUT.laneSpacing, Math.floor((LANE_MAX_Y - LANE_MIN_Y) / (shownLanes - 1)))
        : 0;
    const top = Math.max(LANE_MIN_Y, Math.floor((PAD_HEIGHT - (shownLanes - 1) * laneSpacing) / 2));
    const laneVisible = (lane: number) => lane >= viewTop && lane < viewTop + shownLanes;

    const indexOf = new Map(graph.commits.map((c, i) => [c.id, i]));
    const pos = (i: number) => {
        const c = graph.commits[i];
        return {
            x: LAYOUT.marginX + (columnOf(graph, i) - viewStart) * LAYOUT.commitSpacing,
            y: top + (laneOf.get(c.branch)! - viewTop) * laneSpacing,
        };
    };

    // 1) Edges (drawn first, nodes go on top). Off-screen parts are clipped by the canvas.
    graph.commits.forEach((c, i) => {
        const to = pos(i);
        c.parents.forEach((parentId, k) => {
            const from = pos(indexOf.get(parentId)!);
            drawEdge(canvas, from, to, k === 0);
        });
    });

    // 2) Commit nodes, each in a gap of lowered pins (first all gaps, then all blocks).
    const nodes = graph.commits.map((_, i) => i).filter(i => i !== opts.selectedIndex).map(pos);
    nodes.forEach(p => canvas.clearBlock(p.x, p.y, LAYOUT.nodeRadius + 1));
    nodes.forEach(p => canvas.block(p.x, p.y, LAYOUT.nodeRadius));

    // 3) The selected commit last, so its ring of lowered pins is not covered by anything.
    if (opts.selectedIndex !== undefined) {
        const p = pos(opts.selectedIndex);
        canvas.diamond(p.x, p.y, LAYOUT.selectedRadius + 1, false); // diamond-shaped gap: lines stop one pin
                                                                   // short, fork lines stay attached
        canvas.diamond(p.x, p.y, LAYOUT.selectedRadius);
    }

    // 4) The cursor rows and the flat row under them belong to the arrow alone. Lanes scrolled
    //    up out of the view would reach into them, so they are cut off here.
    canvas.rect(0, 0, PAD_WIDTH, LAYOUT.cursorRows + 1, false);

    // 5) The cursor arrow above the selected commit. When the commit is scrolled off screen
    //    left or right, both the block and the arrow are clipped away.
    if (opts.selectedIndex !== undefined) {
        const p = pos(opts.selectedIndex);
        canvas.rect(p.x - 1, 0, 4, 1);                            // cursor arrow pointing down:
        canvas.rect(p.x, 1, 2, LAYOUT.cursorRows - 1);            // 4 pins wide, 2 pin stem
    }

    // 6) Free edges, and the row marker of the selected branch in them. The marker stays
    //    while the selected commit is scrolled off screen left or right, since its branch row
    //    is still there, but not when that row is scrolled off screen up or down.
    canvas.rect(0, 0, LAYOUT.edge, PAD_HEIGHT, false);
    canvas.rect(PAD_WIDTH - LAYOUT.edge, 0, LAYOUT.edge, PAD_HEIGHT, false);
    if (opts.selectedIndex !== undefined && laneVisible(laneOf.get(graph.commits[opts.selectedIndex].branch)!)) {
        const y = pos(opts.selectedIndex).y - Math.floor(LAYOUT.markerHeight / 2);
        canvas.rect(0, y, LAYOUT.markerWidth, LAYOUT.markerHeight);
        canvas.rect(PAD_WIDTH - LAYOUT.markerWidth, y, LAYOUT.markerWidth, LAYOUT.markerHeight);
    }

    // The braille line names the branch the cursor is on. Only 20 cells fit, so the commit
    // message is left out: with it, most branch names left too little room to read anything.
    const sel = opts.selectedIndex !== undefined ? graph.commits[opts.selectedIndex] : undefined;
    const text = opts.message ?? (sel
        ? sel.branch
        : `${graph.branches.length} branches ${graph.commits.length} commits`);

    return {
        canvas, text,
        viewStart, visibleCommits: Math.min(perScreen, columns),
        viewTop, visibleLanes: Math.min(lanes, perLanes),
    };
}

type Pt = { x: number; y: number };

/**
 * Lines only run horizontally (along a lane) or vertically (between lanes), so a finger can
 * follow them and every junction is a clear T.
 *   firstParent = true  -> a fork: the line drops from the parent's lane straight after the
 *                          parent (FORK_OFFSET pins right of it) and turns into the child's lane.
 *                          All branches forked from one commit share that vertical line.
 *   firstParent = false -> a merge: the merged branch's lane runs on until just before the
 *                          merge commit (MERGE_OFFSET pins left of it) and rises/drops into it.
 * Both lie outside the gap around the commits (2 pins from their centre), so the corner where
 * a vertical line leaves a lane is never cut off. With commits 8 pins apart they get the pins
 * 3 right of one commit and 3 left of the next, with a flat pin between them.
 * Lanes are ordered so that these vertical lines cross as few other lanes as possible
 * (see assignLanes in buildGraph.ts).
 */
const FORK_OFFSET = 3;
const MERGE_OFFSET = 3;

function drawEdge(c: PinCanvas, from: Pt, to: Pt, firstParent: boolean): void {
    if (from.y === to.y) {
        c.line(from.x, from.y, to.x, to.y);
        return;
    }
    const x = firstParent ? from.x + FORK_OFFSET : to.x - MERGE_OFFSET;
    c.line(from.x, from.y, x, from.y);
    c.line(x, from.y, x, to.y);
    c.line(x, to.y, to.x, to.y);
}
