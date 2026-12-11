import { GitGraph, GitCommit } from './graph';

/**
 * Turns raw history (commits with parents, plus branch tips) into the GitGraph the
 * renderer and navigator use. Pure function, no git involved, so it is easy to test.
 *
 * 1. Every commit gets ONE branch: each branch claims its tip and follows the first
 *    parents back until it reaches a commit another branch already claimed. The base
 *    branch (main/master) goes first, then the checked-out branch, then the newest tips.
 * 2. Commits no branch reaches (branches merged and then deleted, as after every pull
 *    request) become branches of their own, named from the merge commit's subject
 *    ("Merge pull request #6 from user/xiang/dotpad-output" -> "xiang/dotpad-output").
 * 3. Lanes are reused: a branch takes the topmost lane that is free from its fork point
 *    to its merge (or its tip), so a long history needs only a few rows on the pad.
 */
export interface RawCommit {
    id: string;
    /** First parent first, as git lists them. */
    parents: string[];
    subject: string;
}

export interface RawHistory {
    /** Newest first, every child before its parents (git log --date-order or --topo-order). */
    commits: RawCommit[];
    branches: { name: string; tip: string }[];
    /** Commit id of HEAD, selected first. */
    head?: string;
    /** Name of the checked-out branch, undefined when HEAD is detached. */
    headBranch?: string;
    /** Branch shown in the top lane; defaults to main / master / the checked-out branch. */
    base?: string;
}

const BASE_NAMES = ['main', 'master', 'trunk', 'develop'];

export function buildGraph(history: RawHistory): GitGraph {
    const inWindow = new Set(history.commits.map(c => c.id));
    // Oldest first, and parents outside the window (beyond --max-count) are dropped.
    const commits = [...history.commits].reverse()
        .map(c => ({ ...c, parents: c.parents.filter(p => inWindow.has(p)) }));
    const index = new Map(commits.map((c, i) => [c.id, i]));
    const children: number[][] = commits.map(() => []);
    commits.forEach((c, i) => c.parents.forEach(p => children[index.get(p)!].push(i)));

    const owner = new Map<string, string>();
    const used = new Set<string>();
    const claimed: { name: string; tip: number }[] = [];
    const claim = (name: string, tipId: string) => {
        if (!inWindow.has(tipId) || owner.has(tipId)) { return; }
        let unique = name;
        for (let n = 2; used.has(unique); n++) { unique = `${name} (${n})`; }
        used.add(unique);
        claimed.push({ name: unique, tip: index.get(tipId)! });
        for (let id: string | undefined = tipId; id !== undefined && !owner.has(id); id = commits[index.get(id)!].parents[0]) {
            owner.set(id, unique);
        }
    };

    // 1) Named branches: base, checked-out branch, then by newest tip.
    const names = new Set(history.branches.map(b => b.name));
    const base = history.base ?? BASE_NAMES.find(n => names.has(n)) ?? history.headBranch;
    const rank = (b: { name: string; tip: string }) =>
        b.name === base ? Infinity : b.name === history.headBranch ? commits.length : index.get(b.tip) ?? -1;
    [...history.branches].sort((a, b) => rank(b) - rank(a)).forEach(b => claim(b.name, b.tip));
    if (history.head) { claim('HEAD', history.head); }   // detached HEAD on its own line

    // 2) Everything else, newest first, so a deleted branch is claimed from its tip.
    for (let i = commits.length - 1; i >= 0; i--) {
        const c = commits[i];
        if (owner.has(c.id)) { continue; }
        const merge = children[i].find(j => commits[j].parents.indexOf(c.id) > 0);
        const name = (merge !== undefined && mergedBranchName(commits[merge].subject)) || `branch ${c.id.slice(0, 7)}`;
        claim(name, c.id);
    }

    // 3) Columns and lanes.
    //    Column: a commit sits one column right of its newest parent, so every branch starts
    //    straight after the commit it was forked from, however much later it was made.
    //    Lane: a branch occupies its lane from its fork point to its merge. A branch that was
    //    never merged is still open, so it keeps its lane to the right edge.
    //    D: the renderer draws a fork's vertical line just right of the fork commit and a
    //    merge's just left of the merge commit (see drawEdge), i.e. between columns. Two such
    //    lines from different commits in the same gap would merge into one, so the later
    //    commit is moved a column to the right and everything is laid out again.
    const D = 0.3;
    const firstOf = new Map<string, number>();
    commits.forEach((c, i) => { if (!firstOf.has(owner.get(c.id)!)) { firstOf.set(owner.get(c.id)!, i); } });
    const minColumn = commits.map(() => 0);
    let column: number[] = [];
    let laneOf = new Map<string, number>();
    let spans: Span[] = [];

    for (let round = 0; round < 30; round++) {
        column = [];
        commits.forEach((c, i) => {
            column[i] = Math.max(minColumn[i], ...c.parents.map(p => column[index.get(p)!] + 1));
        });
        const lastColumn = Math.max(0, ...column);

        spans = claimed.map(b => {
            const oldest = firstOf.get(b.name)!;
            const fork = commits[oldest].parents[0];
            const forkIndex = fork !== undefined ? index.get(fork)! : undefined;
            const mergedInto = children[b.tip].filter(j => commits[j].parents[0] !== commits[b.tip].id);
            const mergeColumn = mergedInto.length ? Math.min(...mergedInto.map(j => column[j])) : undefined;
            const start = forkIndex !== undefined ? column[forkIndex] : column[oldest];
            return {
                name: b.name, start, isBase: b.name === base,
                end: mergeColumn !== undefined ? Math.max(column[b.tip], mergeColumn) : lastColumn,
                // Where its horizontal line is actually drawn.
                lineFrom: forkIndex !== undefined ? start + D : column[oldest],
                lineTo: mergeColumn !== undefined ? mergeColumn - D : column[b.tip],
            };
        });
        spans.sort((x, y) => Number(y.isBase) - Number(x.isBase) || x.start - y.start);
        if (spans.length && !spans[0].isBase) { spans[0].isBase = true; }   // no main/master: oldest line on top

        // Every line that changes lanes: forks (first parent on another branch) and merges.
        // `at` is the commit the line belongs to: the fork commit, or the merge commit.
        const verticals: (Vertical & { at: number })[] = [];
        commits.forEach((c, i) => c.parents.forEach((parent, k) => {
            const from = owner.get(parent)!, to = owner.get(c.id)!;
            const pi = index.get(parent)!;
            if (from !== to) {
                verticals.push(k === 0 ? { x: column[pi] + D, a: from, b: to, at: pi }
                                       : { x: column[i] - D, a: from, b: to, at: i });
            }
        }));
        laneOf = assignLanes(spans, verticals);

        // Lines of different commits in the same gap that touch or overlap.
        const range = (v: Vertical) => {
            const la = laneOf.get(v.a)!, lb = laneOf.get(v.b)!;
            return [Math.min(la, lb), Math.max(la, lb)];
        };
        const moved = new Set<number>();
        for (const v of verticals) {
            for (const w of verticals) {
                if (v.at >= w.at || v.x !== w.x) { continue; }
                const [vl, vh] = range(v), [wl, wh] = range(w);
                if (vl <= wh && wl <= vh) { moved.add(w.at); }
            }
        }
        if (!moved.size) { break; }
        moved.forEach(i => { minColumn[i] = column[i] + 1; });
    }

    const branches = spans
        .map(sp => ({ name: sp.name, lane: laneOf.get(sp.name)! }))
        .sort((x, y) => x.lane - y.lane);
    const graphCommits: GitCommit[] = commits.map((c, i) => ({
        id: c.id, branch: owner.get(c.id)!, parents: c.parents, message: c.subject, column: column[i],
    }));
    return { branches, commits: graphCommits, head: history.head };
}

/** The branch a merge commit brought in, read from git's and GitHub's default subjects. */
export function mergedBranchName(subject: string): string | undefined {
    const pr = /^Merge pull request #\d+ from [^/\s]+\/(\S+)/.exec(subject);
    if (pr) { return pr[1]; }
    const branch = /^Merge (?:remote-tracking )?branch '([^']+)'/.exec(subject);
    if (branch) { return branch[1].replace(/^origin\//, ''); }
    return undefined;
}

/**
 * Joshua's branch graph (extraction_json.py --branches, see examples/<id>/branches.json):
 * rows newest first, parents given by the edges.
 */
export function fromBranchGraphJson(raw: any): GitGraph {
    const nodes: any[] = raw.nodes;
    const parents: string[][] = nodes.map(() => []);
    const ordered = [...raw.edges].sort((a: any, b: any) =>
        Number(a.type !== 'first_parent') - Number(b.type !== 'first_parent'));
    for (const e of ordered) { parents[e.from_row].push(nodes[e.to_row].full_id); }
    return buildGraph({
        commits: nodes.map((n, r) => ({ id: n.full_id, parents: parents[r], subject: n.subject })),
        branches: (raw.branches ?? [])
            .filter((b: any) => b.row !== null && b.row !== undefined)
            .map((b: any) => ({ name: b.name, tip: nodes[b.row].full_id })),
        head: nodes.find(n => n.is_head)?.full_id,
        headBranch: raw.detached ? undefined : raw.head ?? undefined,
        base: raw.base ?? undefined,
    });
}

interface Span {
    name: string;
    /** Fork point (or first commit) to merge commit (or the right edge while still open). */
    start: number;
    end: number;
    isBase: boolean;
    lineFrom: number;
    lineTo: number;
}

/** A line between two branches' lanes at column x (fractional: between commits). */
interface Vertical { x: number; a: string; b: string }

/** Two branches may share a lane only with a gap: the later one forks after the earlier one ended. */
function fits(s: Span, others: Span[]): boolean {
    return others.every(o => o === s || s.start > o.end || s.end < o.start);
}

/**
 * Lanes for all branches. The base branch is lane 0. The others start from the fewest
 * lanes (greedy by fork point), then lanes are swapped and branches moved between lanes
 * as long as that lowers the cost:
 *   1. lines crossing another branch's line (a "+" is hard to read by touch),
 *   2. the length of the vertical lines, so a branch sits close to where it came from,
 *   3. the number of lanes.
 */
function assignLanes(spans: Span[], verticals: Vertical[]): Map<string, number> {
    const laneOf = new Map<string, number>();
    const lanes: Span[][] = [];
    for (const s of spans) {
        let lane = s.isBase ? 0 : lanes.findIndex((busy, l) => l > 0 && fits(s, busy));
        if (lane < 0) { lane = Math.max(1, lanes.length); }
        (lanes[lane] ??= []).push(s);
        laneOf.set(s.name, lane);
    }

    const cost = () => {
        let crossings = 0, length = 0;
        for (const v of verticals) {
            const la = laneOf.get(v.a)!, lb = laneOf.get(v.b)!;
            const lo = Math.min(la, lb), hi = Math.max(la, lb);
            length += hi - lo;
            for (const o of spans) {
                const l = laneOf.get(o.name)!;
                if (l > lo && l < hi && o.lineFrom < v.x && v.x < o.lineTo) { crossings++; }
            }
        }
        const used = new Set(laneOf.values()).size;
        return crossings * 10000 + length * 10 + used;
    };

    // Local search; skipped for very large histories, where it would get slow.
    if (spans.length <= 80) {
        let best = cost();
        for (let round = 0, improved = true; improved && round < 50; round++) {
            improved = false;
            const laneCount = Math.max(...laneOf.values()) + 1;
            // Swap two whole lanes (keeps every lane valid).
            for (let a = 1; a < laneCount; a++) {
                for (let b = a + 1; b < laneCount; b++) {
                    const swap = () => spans.forEach(s => {
                        const l = laneOf.get(s.name);
                        if (l === a) { laneOf.set(s.name, b); } else if (l === b) { laneOf.set(s.name, a); }
                    });
                    swap();
                    const c = cost();
                    if (c < best) { best = c; improved = true; } else { swap(); }
                }
            }
            // Move one branch to another lane where it fits (or to a new lane at the bottom).
            for (const s of spans) {
                if (s.isBase) { continue; }
                const from = laneOf.get(s.name)!;
                for (let l = 1; l <= laneCount; l++) {
                    if (l === from || !fits(s, spans.filter(o => laneOf.get(o.name) === l))) { continue; }
                    laneOf.set(s.name, l);
                    const c = cost();
                    if (c < best) { best = c; improved = true; break; }
                    laneOf.set(s.name, from);
                }
            }
        }
    }

    // Close the gaps that moves may have left, keeping the order.
    const order = [...new Set(laneOf.values())].sort((a, b) => a - b);
    spans.forEach(s => laneOf.set(s.name, order.indexOf(laneOf.get(s.name)!)));
    return laneOf;
}
