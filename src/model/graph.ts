import * as fs from 'fs';

/**
 * The JSON format the renderer consumes. For now it comes from a demo file;
 * later the git logic will produce the same structure from a real repo.
 */
export interface GitGraph {
    branches: { name: string }[];
    /** Commits ordered oldest first. */
    commits: GitCommit[];
}

export interface GitCommit {
    id: string;
    branch: string;
    /** First parent = the branch it continues; further parents = merged branches. */
    parents: string[];
    message: string;
}

export function loadGraph(filePath: string): GitGraph {
    const raw = JSON.parse(fs.readFileSync(filePath, 'utf8'));
    return validateGraph(raw);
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
