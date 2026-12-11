import { GitGraph } from '../model/graph';
import { PAD_HEIGHT, PAD_WIDTH, PinCanvas } from '../dotpad/pinCanvas';

/**
 * Layout: time runs left -> right (oldest commit on the left), each branch is a
 * horizontal lane. Commits are 3x3 pin blocks, branch lines are 1 pin wide.
 * Forks and merges are drawn as 45° diagonals where there is room, because those
 * are the easiest to follow with a finger.
 *
 * The selected commit (design from the highlight study in docs/highlight) is a solid
 * 5x5 block inside a ring of lowered pins, with a cursor arrow straight above it in
 * the top rows, which the lanes never use.
 *
 * These constants are the knobs to tune in user tests.
 */
export const LAYOUT = {
    commitSpacing: 6,  // horizontal pins between commits
    laneSpacing: 6,    // vertical pins between branch lanes
    marginX: 3,
    nodeRadius: 1,     // 1 => 3x3 block
    selectedRadius: 2, // 2 => 5x5 block
    cursorRows: 3,     // pin rows 0-2 are kept free for the cursor arrow
};

/** Highest and lowest lane centre, so the 5x5 selected block always fits below the cursor. */
const LANE_MIN_Y = LAYOUT.cursorRows + 1 + LAYOUT.selectedRadius;   // one flat row under the arrow
const LANE_MAX_Y = PAD_HEIGHT - 1 - LAYOUT.selectedRadius;

export interface RenderOptions {
    /** Index of the first commit shown on the left edge (for panning). */
    viewStart?: number;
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
}

export function commitsPerScreen(): number {
    return Math.floor((PAD_WIDTH - 2 * LAYOUT.marginX) / LAYOUT.commitSpacing) + 1;
}

export function renderGraph(graph: GitGraph, opts: RenderOptions = {}): RenderResult {
    const canvas = new PinCanvas();
    const perScreen = commitsPerScreen();
    const maxStart = Math.max(0, graph.commits.length - perScreen);
    const viewStart = Math.min(Math.max(opts.viewStart ?? maxStart, 0), maxStart);

    const laneOf = new Map(graph.branches.map((b, i) => [b.name, i]));
    const laneCount = graph.branches.length;
    const laneSpacing = laneCount > 1
        ? Math.min(LAYOUT.laneSpacing, Math.floor((LANE_MAX_Y - LANE_MIN_Y) / (laneCount - 1)))
        : 0;
    // Centred vertically, but never up into the cursor rows.
    const top = Math.max(LANE_MIN_Y, Math.floor((PAD_HEIGHT - (laneCount - 1) * laneSpacing) / 2));

    const indexOf = new Map(graph.commits.map((c, i) => [c.id, i]));
    const pos = (i: number) => {
        const c = graph.commits[i];
        return {
            x: LAYOUT.marginX + (i - viewStart) * LAYOUT.commitSpacing,
            y: top + laneOf.get(c.branch)! * laneSpacing,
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

    // 2) Commit nodes.
    graph.commits.forEach((_, i) => {
        if (i !== opts.selectedIndex) {
            const p = pos(i);
            canvas.block(p.x, p.y, LAYOUT.nodeRadius);
        }
    });

    // 3) The selected commit last, so its ring of lowered pins is not covered by anything.
    //    When it is scrolled off screen, both the block and the arrow are clipped away.
    if (opts.selectedIndex !== undefined) {
        const p = pos(opts.selectedIndex);
        canvas.clearBlock(p.x, p.y, LAYOUT.selectedRadius + 1);   // ring: lines stop one pin short
        canvas.block(p.x, p.y, LAYOUT.selectedRadius);
        canvas.line(p.x - 1, 0, p.x + 1, 0);                      // cursor arrow pointing down
        canvas.line(p.x, 1, p.x, LAYOUT.cursorRows - 1);
    }

    const sel = opts.selectedIndex !== undefined ? graph.commits[opts.selectedIndex] : undefined;
    const text = opts.message ?? (sel
        ? `${sel.branch}: ${sel.message}`
        : `${laneCount} branches ${graph.commits.length} commits`);

    return { canvas, text, viewStart, visibleCommits: Math.min(perScreen, graph.commits.length) };
}

type Pt = { x: number; y: number };

/**
 * firstParent = true  -> the child continues/starts its lane from this parent (a fork):
 *                        bend right after the parent.
 * firstParent = false -> another branch is merged into the child: bend right before the child.
 */
function drawEdge(c: PinCanvas, from: Pt, to: Pt, firstParent: boolean): void {
    const dx = to.x - from.x;
    const d = Math.abs(to.y - from.y);
    if (d === 0) {
        c.line(from.x, from.y, to.x, to.y);
    } else if (d <= dx && firstParent) {
        c.line(from.x, from.y, from.x + d, to.y);
        c.line(from.x + d, to.y, to.x, to.y);
    } else if (d <= dx) {
        c.line(from.x, from.y, to.x - d, from.y);
        c.line(to.x - d, from.y, to.x, to.y);
    } else {
        c.line(from.x, from.y, to.x, to.y); // not enough room for 45°: straight line
    }
}
