import * as fs from 'fs';
import { fromBranchGraphJson } from './buildGraph';

/**
 * The format the renderer and navigator consume. It comes from a demo file, from
 * Joshua's branches.json, or from a real repository (see buildGraph.ts).
 */
export interface GitGraph {
    /** lane = row on the pad, 0 at the top. Without it, a branch's position in this list is its lane. */
    branches: { name: string; lane?: number }[];
    /** Commits ordered oldest first. */
    commits: GitCommit[];
    /** Id of the checked-out commit, selected first. */
    head?: string;
}

export interface GitCommit {
    id: string;
    branch: string;
    /** First parent = the branch it continues; further parents = merged branches. */
    parents: string[];
    message: string;
    /** x position on the pad, in commit columns. Without it, the commit's position in the list. */
    column?: number;
}

export function loadGraph(filePath: string): GitGraph {
    const raw = JSON.parse(fs.readFileSync(filePath, 'utf8'));
    return validateGraph(raw?.kind === 'branch_graph' ? fromBranchGraphJson(raw) : raw);
}

export function validateGraph(raw: any): GitGraph {
    if (!raw || !Array.isArray(raw.branches) || !Array.isArray(raw.commits)) {
        throw new Error('Graph JSON needs "branches" and "commits" arrays.');
    }
    const branchNames = new Set<string>(raw.branches.map((b: any) => b.name));
    const seen = new Set<string>();
    for (const c of raw.commits) {
        if (!c.id || !c.branch || !Array.isArray(c.parents)) {
            throw new Error(`Commit ${JSON.stringify(c)} needs "id", "branch" and "parents".`);
        }
        if (!branchNames.has(c.branch)) {
            throw new Error(`Commit ${c.id} uses unknown branch "${c.branch}".`);
        }
        for (const p of c.parents) {
            if (!seen.has(p)) {
                throw new Error(`Commit ${c.id} has parent ${p}, which must appear earlier in the list.`);
            }
        }
        seen.add(c.id);
    }
    return raw as GitGraph;
}

/** Column (x position, in commits) of commit i. Several commits can share a column. */
export function columnOf(graph: GitGraph, i: number): number {
    return graph.commits[i].column ?? i;
}

/** Number of columns the whole graph needs. */
export function columnCount(graph: GitGraph): number {
    return graph.commits.reduce((n, c, i) => Math.max(n, (c.column ?? i) + 1), 0);
}

/** Lane (pad row index, 0 = top) of every branch. */
export function laneMap(graph: GitGraph): Map<string, number> {
    return new Map(graph.branches.map((b, i) => [b.name, b.lane ?? i]));
}

/** Number of lanes the whole graph needs. */
export function laneCount(graph: GitGraph): number {
    return Math.max(-1, ...laneMap(graph).values()) + 1;
}

/** Lane of commit i. */
export function laneOfCommit(graph: GitGraph, i: number): number {
    return laneMap(graph).get(graph.commits[i].branch) ?? 0;
}
