import { GitGraph, laneMap } from '../model/graph';

/**
 * Commit cursor that follows the way a finger traces the pad:
 *  - prev / next follow the drawn line of the CURRENT branch (first-parent edges, never
 *    "whatever is next in the same row"). At the end of a branch, next follows the line
 *    into the commit it was merged into; at the start, prev follows it back to the fork point.
 *  - origin jumps back to the commit the branch was forked from.
 *  - up / down switch to another branch, but only where a line connects to it
 *    (a fork point or a merge). The cursor jumps to the connected commit on the
 *    nearest branch above / below, and prev / next then continue in that branch.
 *
 * Every move returns a short message for the 20-cell braille line, or undefined
 * when the normal text (the name of the cursor's branch) should be shown.
 */
export class GraphNavigator {
    private _selected: number | undefined;
    private readonly indexOf: Map<string, number>;
    private readonly laneOf: Map<string, number>;
    private readonly children: number[][];

    constructor(private readonly graph: GitGraph) {
        this.indexOf = new Map(graph.commits.map((c, i) => [c.id, i]));
        this.laneOf = laneMap(graph);
        this.children = graph.commits.map(() => []);
        graph.commits.forEach((c, i) =>
            c.parents.forEach(p => this.children[this.indexOf.get(p)!].push(i)));
    }

    get selected(): number | undefined { return this._selected; }
    set selected(i: number | undefined) { this._selected = i; }

    /** Index of the checked-out commit, undefined when the graph has none (e.g. the demo file). */
    get head(): number | undefined {
        return this.graph.head !== undefined ? this.indexOf.get(this.graph.head) : undefined;
    }

    /**
     * Where the cursor starts: the checked-out commit, else the newest commit of the top branch.
     * Called as soon as a graph is shown, so the pad never opens without a cursor.
     */
    selectStart(): void {
        if (this.head !== undefined) { this._selected = this.head; return; }
        const commits = this.graph.commits;
        if (!commits.length) { return; }
        const top = this.graph.branches[0]?.name;
        let i = commits.length - 1;
        while (i > 0 && commits[i].branch !== top) { i--; }
        this._selected = commits[i]?.branch === top ? i : commits.length - 1;
    }

    /** Safety net for a cursor that was never placed: place it, and let the key do nothing else. */
    private ensureSelected(): boolean {
        if (this._selected !== undefined) { return false; }
        this.selectStart();
        return true;   // also with an empty graph: nothing to move
    }

    private branchOf(i: number): string { return this.graph.commits[i].branch; }

    private firstParent(i: number): number | undefined {
        const p = this.graph.commits[i].parents[0];
        return p === undefined ? undefined : this.indexOf.get(p);
    }

    /**
     * Previous commit along the drawn line: the first parent, if it is on the same branch.
     * (Commits are linked by edges, not by sharing a row: two separate branches that
     * happen to use the same name/row are never joined.)
     */
    private prevOnLine(i: number): number | undefined {
        const p = this.firstParent(i);
        return p !== undefined && this.branchOf(p) === this.branchOf(i) ? p : undefined;
    }

    /** Next commit along the drawn line: a same-branch child that continues from i. */
    private nextOnLine(i: number): number | undefined {
        return this.children[i].find(j => this.firstParent(j) === i && this.branchOf(j) === this.branchOf(i));
    }

    /** First commit of the branch segment i belongs to. */
    private segmentStart(i: number): number {
        let s = i;
        for (let p = this.prevOnLine(s); p !== undefined; p = this.prevOnLine(s)) { s = p; }
        return s;
    }
    private lane(i: number): number { return this.laneOf.get(this.branchOf(i))!; }

    /**
     * Commits on other branches that are connected to commit i by a line: its parents and
     * children, plus its siblings where lines share a vertical:
     *  - at the first commit of a branch, the first commits of the other branches forked
     *    from the same commit (so F3, F3, ... walks down through all of them),
     *  - at the tip of a merged branch, the tips of the other branches merged into the same commit.
     */
    private crossLinks(i: number): number[] {
        const parents = this.graph.commits[i].parents.map(p => this.indexOf.get(p)!);
        const links = [...parents, ...this.children[i]];
        const fork = this.firstParent(i);
        if (fork !== undefined && this.branchOf(fork) !== this.branchOf(i)) {
            links.push(...this.children[fork].filter(j => this.firstParent(j) === fork && this.branchOf(j) !== this.branchOf(fork)));
        }
        for (const m of this.children[i]) {
            const merged = this.graph.commits[m].parents.slice(1).map(p => this.indexOf.get(p)!);
            if (merged.includes(i)) { links.push(...merged); }
        }
        return [...new Set(links)].filter(j => j !== i && this.branchOf(j) !== this.branchOf(i));
    }

    prev(): string | undefined {
        if (this.ensureSelected()) { return undefined; }
        const i = this._selected!;
        const p = this.prevOnLine(i);
        if (p !== undefined) { this._selected = p; return undefined; }
        // Start of the branch: follow the line back to the commit it was forked from.
        const from = this.firstParent(i);
        if (from !== undefined) {
            this._selected = from;
            return `forked from ${this.branchOf(from)}`;
        }
        return 'start of history';
    }

    /** Along the branch; at its end, follow the line into the commit it was merged into. */
    next(): string | undefined {
        if (this.ensureSelected()) { return undefined; }
        const i = this._selected!;
        const n = this.nextOnLine(i);
        if (n !== undefined) { this._selected = n; return undefined; }
        const mergedInto = this.children[i].find(j => this.firstParent(j) !== i);
        if (mergedInto !== undefined) {
            this._selected = mergedInto;
            return `merged into ${this.branchOf(mergedInto)}`;
        }
        return `end of ${this.branchOf(i)}`;
    }

    /**
     * Jump to where the current branch came from: the commit it was forked from,
     * or the very first commit if the branch has no fork point (e.g. main).
     */
    origin(): string | undefined {
        if (this.ensureSelected()) { return undefined; }
        const start = this.segmentStart(this._selected!);
        const forkPoint = this.firstParent(start);
        this._selected = forkPoint ?? start;
        return forkPoint !== undefined
            ? `origin, on ${this.branchOf(forkPoint)}`
            : `origin of ${this.branchOf(start)}`;
    }

    up(): string | undefined { return this.switchBranch(-1); }
    down(): string | undefined { return this.switchBranch(+1); }

    private switchBranch(dir: -1 | 1): string | undefined {
        if (this.ensureSelected()) { return undefined; }
        const i = this._selected!;
        const myLane = this.lane(i);
        const candidates = this.crossLinks(i).filter(j => Math.sign(this.lane(j) - myLane) === dir);
        if (!candidates.length) {
            return dir < 0 ? 'no branch above' : 'no branch below';
        }
        // Nearest lane first, then nearest in time.
        candidates.sort((a, b) =>
            Math.abs(this.lane(a) - myLane) - Math.abs(this.lane(b) - myLane) ||
            Math.abs(a - i) - Math.abs(b - i));
        this._selected = candidates[0];
        return undefined;
    }
}
