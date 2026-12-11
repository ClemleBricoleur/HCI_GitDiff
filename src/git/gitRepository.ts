import { execFile } from 'child_process';
import { GitGraph } from '../model/graph';
import { buildGraph, RawCommit } from '../model/buildGraph';

/**
 * Reads the history of a real repository by running git (the same git VS Code uses),
 * and turns it into a GitGraph with buildGraph. Local branches and HEAD only.
 */
export interface Repository {
    /** Top folder of the working tree. */
    root: string;
    /** The .git folder (in a worktree, its own one), watched for new commits and checkouts. */
    gitDir: string;
    graph: GitGraph;
}

const FIELD = '\x1f';
const RECORD = '\x1e';

function git(cwd: string, args: string[]): Promise<string> {
    return new Promise((resolve, reject) => {
        execFile('git', ['-c', 'i18n.logOutputEncoding=UTF-8', ...args],
            { cwd, encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, windowsHide: true },
            (err, stdout, stderr) => {
                if (err) {
                    const missing = (err as NodeJS.ErrnoException).code === 'ENOENT';
                    reject(new Error(missing ? 'git was not found. Install Git and make sure it is on the PATH.'
                        : (stderr || err.message).trim()));
                } else {
                    resolve(stdout);
                }
            });
    });
}

/** Undefined instead of an error, for questions git answers with a non-zero exit. */
async function gitMaybe(cwd: string, args: string[]): Promise<string | undefined> {
    try { return (await git(cwd, args)).trim() || undefined; } catch { return undefined; }
}

export async function readRepository(folder: string, maxCommits: number): Promise<Repository> {
    const root = await gitMaybe(folder, ['rev-parse', '--show-toplevel']);
    if (!root) { throw new Error(`${folder} is not inside a git repository.`); }
    const gitDir = (await git(root, ['rev-parse', '--absolute-git-dir'])).trim();
    const head = await gitMaybe(root, ['rev-parse', '-q', '--verify', 'HEAD']);
    if (!head) { throw new Error('The repository has no commits yet.'); }
    const headBranch = await gitMaybe(root, ['symbolic-ref', '--short', '-q', 'HEAD']);

    const branches = (await git(root, ['for-each-ref', `--format=%(refname:short)${FIELD}%(objectname)`, 'refs/heads']))
        .split('\n').filter(Boolean)
        .map(line => { const [name, tip] = line.split(FIELD); return { name, tip }; });

    // --date-order: the x axis follows time, but never puts a parent before its child.
    const log = await git(root, ['log', '--date-order', `--max-count=${maxCommits}`,
        `--format=%H${FIELD}%P${FIELD}%s${RECORD}`, '--branches', 'HEAD', '--']);
    const commits: RawCommit[] = log.split(RECORD)
        .map(r => r.replace(/^\s+/, ''))
        .filter(Boolean)
        .map(r => {
            const [id, parents, subject] = r.split(FIELD);
            return { id, parents: parents ? parents.split(' ') : [], subject: subject ?? '' };
        });

    return { root, gitDir, graph: buildGraph({ commits, branches, head, headBranch }) };
}
