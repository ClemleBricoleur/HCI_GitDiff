import * as vscode from 'vscode';
import * as fs from 'fs';
import * as path from 'path';
import { GitGraph, columnCount, columnOf, laneCount, laneOfCommit, loadGraph } from './model/graph';
import { commitsPerScreen, lanesPerScreen, renderGraph } from './render/graphRenderer';
import { DotPadKey, DotPadOutput } from './dotpad/output';
import { MultiOutput } from './dotpad/multiOutput';
import { SdkOutput } from './dotpad/sdkOutput';
import { EmulatorPanel } from './emulator/emulatorPanel';
import { GraphNavigator } from './navigation/graphNavigator';
import { readRepository } from './git/gitRepository';

/**
 * Holds the graph being shown plus the navigation state and re-renders on every key press.
 *
 * Key mapping (prototype). The four function keys sit in a row on the DotPad:
 *   F1 : previous commit on the current branch; double press = jump to branch origin
 *   F2 : switch to the branch above (only where a line connects to it)
 *   F3 : switch to the branch below (only where a line connects to it)
 *   F4 : next commit on the current branch; at its end, into the merge commit
 *   Pan left / right : scroll the timeline (does not move the selection)
 *   F1+F2 / F3+F4 (pressed together) : scroll the branches up / down, when there are more
 *                    than fit (does not move the selection)
 *
 * The view follows the selection: when a move takes it off screen, the view scrolls left,
 * right, up or down (with many branches only lanesPerScreen() lanes fit) to bring it back.
 */
class GraphSession implements vscode.Disposable {
    private viewStart: number | undefined;   // undefined = show newest commits
    private viewTop = 0;                     // first lane on screen
    private lastF1 = 0;
    private selBeforeF1: number | undefined;
    private nav: GraphNavigator;
    private keySub: vscode.Disposable;

    constructor(private graph: GitGraph, private out: DotPadOutput) {
        // The cursor starts on the checked-out commit, visible from the first frame.
        this.nav = new GraphNavigator(graph);
        this.nav.selectStart();
        this.revealSelected();
        this.keySub = out.onKey(k => this.onKey(k));
        this.render();
    }

    /** Same picture on another output (Dot Pad connected or disconnected), position kept. */
    setOutput(out: DotPadOutput): void {
        this.keySub.dispose();
        this.out = out;
        this.keySub = out.onKey(k => this.onKey(k));
        this.render();
    }

    /**
     * New version of the same history (a commit, checkout or merge happened). A cursor that was
     * on the checked-out commit moves with it to the new one; any other selected commit and the
     * left edge of the view stay on the same commits, found by id, and a view that showed the
     * newest commits keeps following them. The top lane stays the same unless the selection
     * would be off screen.
     */
    setGraph(graph: GitGraph, message?: string): void {
        const old = this.graph.commits;
        const wasOnHead = this.nav.selected !== undefined && this.nav.selected === this.nav.head;
        const selectedId = this.nav.selected !== undefined ? old[this.nav.selected]?.id : undefined;
        const per = commitsPerScreen();
        const followNewest = this.viewStart === undefined || this.viewStart >= columnCount(this.graph) - per;
        const leftIndex = followNewest ? -1 : old.findIndex((_, i) => columnOf(this.graph, i) === this.viewStart);
        const leftId = leftIndex >= 0 ? old[leftIndex].id : undefined;
        this.graph = graph;
        this.nav = new GraphNavigator(graph);
        const indexOf = (id?: string) => id === undefined ? -1 : graph.commits.findIndex(c => c.id === id);
        if (wasOnHead && this.nav.head !== undefined) { this.nav.selected = this.nav.head; }
        else if (indexOf(selectedId) >= 0) { this.nav.selected = indexOf(selectedId); }
        else { this.nav.selectStart(); }   // the selected commit is gone (e.g. after a reset)
        this.viewStart = indexOf(leftId) >= 0 ? columnOf(graph, indexOf(leftId)) : undefined;
        this.revealSelected();
        this.lastF1 = 0;
        this.render(message);
    }

    private onKey(key: DotPadKey): void {
        const n = columnCount(this.graph);
        const per = commitsPerScreen();
        const step = Math.max(1, Math.floor(per / 2));
        const start = this.viewStart ?? Math.max(0, n - per);
        let message: string | undefined;
        if (key !== 'F1') { this.lastF1 = 0; }
        switch (key) {
            case 'PAN_LEFT':
                if (start === 0) { message = 'start of timeline'; }
                this.viewStart = start - step;
                break;
            case 'PAN_RIGHT':
                if (start + per >= n) { message = 'end of timeline'; }
                this.viewStart = start + step;
                break;
            case 'F1': {
                // Double press = jump to the branch's origin. The first press already
                // moved one commit back (possibly off the branch onto its fork point),
                // so undo it first and take the origin of the branch we started on.
                const now = Date.now();
                const isDouble = now - this.lastF1 < DOUBLE_PRESS_MS;
                this.lastF1 = isDouble ? 0 : now;   // a triple press is not a second double
                if (isDouble) {
                    this.nav.selected = this.selBeforeF1;
                    message = this.nav.origin();
                } else {
                    this.selBeforeF1 = this.nav.selected;
                    message = this.nav.prev();
                }
                this.scrollToSelected();
                break;
            }
            case 'F2': message = this.nav.up(); this.scrollToSelected(); break;
            case 'F3': message = this.nav.down(); this.scrollToSelected(); break;
            case 'F4': message = this.nav.next(); this.scrollToSelected(); break;
            case 'SCROLL_UP': message = this.scrollLanes(-1); break;
            case 'SCROLL_DOWN': message = this.scrollLanes(+1); break;
            default: return;
        }
        this.render(message);
    }

    /**
     * Half a screen of lanes up or down, the way the pan keys move the timeline. The braille
     * line says which rows are on screen, since nothing else on the pad shows it.
     */
    private scrollLanes(dir: -1 | 1): string {
        const lanes = laneCount(this.graph);
        const per = lanesPerScreen();
        if (lanes <= per) { return 'all branches shown'; }
        const maxTop = lanes - per;
        if (dir < 0 && this.viewTop <= 0) { return 'top of graph'; }
        if (dir > 0 && this.viewTop >= maxTop) { return 'bottom of graph'; }
        const step = Math.max(1, Math.floor(per / 2));
        this.viewTop = Math.min(Math.max(this.viewTop + dir * step, 0), maxTop);
        return `rows ${this.viewTop + 1}-${this.viewTop + per} of ${lanes}`;
    }

    /** After a move: scrolls just enough to bring the selected commit back on screen. */
    private scrollToSelected(): void {
        if (this.nav.selected === undefined) { return; }
        const sel = columnOf(this.graph, this.nav.selected);
        const per = commitsPerScreen();
        const start = this.viewStart ?? Math.max(0, columnCount(this.graph) - per);
        if (sel < start) { this.viewStart = sel; }
        else if (sel >= start + per) { this.viewStart = sel - per + 1; }

        const lane = laneOfCommit(this.graph, this.nav.selected);
        const lanes = lanesPerScreen();
        if (lane < this.viewTop) { this.viewTop = lane; }
        else if (lane >= this.viewTop + lanes) { this.viewTop = lane - lanes + 1; }
    }

    /**
     * When the selected commit is off screen (e.g. a checked-out branch older than the newest
     * commits, or far down among many branches), scrolls so it is in the middle of the pad.
     * A view that already shows it is left alone, so the newest commits and the top lanes
     * stay on screen whenever possible.
     */
    private revealSelected(): void {
        if (this.nav.selected === undefined) { return; }
        const sel = columnOf(this.graph, this.nav.selected);
        const per = commitsPerScreen();
        const start = this.viewStart ?? Math.max(0, columnCount(this.graph) - per);
        if (sel < start || sel >= start + per) {
            this.viewStart = Math.max(0, sel - Math.floor(per / 2));
        }

        const lane = laneOfCommit(this.graph, this.nav.selected);
        const lanes = lanesPerScreen();
        if (lane < this.viewTop || lane >= this.viewTop + lanes) {
            this.viewTop = Math.max(0, lane - Math.floor(lanes / 2));
        }
    }

    private render(message?: string): void {
        const r = renderGraph(this.graph, {
            viewStart: this.viewStart,
            viewTop: this.viewTop,
            selectedIndex: this.nav.selected,
            message,
        });
        this.viewStart = r.viewStart;
        this.viewTop = r.viewTop;
        this.out.displayGraphics(r.canvas.toDisplayBytes());
        this.out.displayText(r.text);
    }

    dispose(): void { this.keySub.dispose(); }
}

/** Two F1 presses within this time count as a double press. Tune in user tests. */
const DOUBLE_PRESS_MS = 400;

let session: GraphSession | undefined;
let dotPad: SdkOutput | undefined;     // the real Dot Pad, once connected
let both: MultiOutput | undefined;
let repoWatch: vscode.Disposable | undefined;   // reloads the shown repository when it changes

/** Where frames go: the emulator, and the real Dot Pad too when it is connected. */
function currentOutput(): DotPadOutput {
    both?.dispose();
    // With the real Dot Pad the emulator stays on screen too, so others can follow.
    both = dotPad ? new MultiOutput([EmulatorPanel.show(), dotPad]) : undefined;
    return both ?? EmulatorPanel.show();
}

function showGraph(graph: GitGraph): void {
    repoWatch?.dispose();
    repoWatch = undefined;
    session?.dispose();
    session = new GraphSession(graph, currentOutput());
}

/** The Dot Pad was connected or disconnected: same graph, same position, new outputs. */
function outputsChanged(): void {
    session?.setOutput(currentOutput());
}

function disconnectDotPad(): void {
    const pad = dotPad;
    dotPad = undefined;
    pad?.dispose();
    outputsChanged();
}

/** The workspace folder to show: the one of the open file, the only one, or the user's pick. */
async function pickFolder(): Promise<string | undefined> {
    const editorUri = vscode.window.activeTextEditor?.document.uri;
    const fromEditor = editorUri && vscode.workspace.getWorkspaceFolder(editorUri);
    if (fromEditor) { return fromEditor.uri.fsPath; }
    const folders = vscode.workspace.workspaceFolders ?? [];
    if (folders.length === 1) { return folders[0].uri.fsPath; }
    if (folders.length > 1) {
        return (await vscode.window.showWorkspaceFolderPick({ placeHolder: 'Which repository?' }))?.uri.fsPath;
    }
    const picked = await vscode.window.showOpenDialog({ canSelectFolders: true, canSelectFiles: false, openLabel: 'Show on Dot Pad' });
    return picked?.[0]?.fsPath;
}

async function showRepository(folder: string, log: vscode.OutputChannel): Promise<void> {
    const maxCommits = vscode.workspace.getConfiguration('dotpadgit').get<number>('maxCommits') ?? 200;
    const repo = await readRepository(folder, maxCommits);
    log.appendLine(`Repository ${repo.root}: ${repo.graph.commits.length} commits, ${repo.graph.branches.length} branches.`);
    showGraph(repo.graph);
    const shown = session;

    // Reload after commits, checkouts, merges and branch changes (in VS Code or a terminal).
    // git writes several files per operation, so wait until it has finished.
    const watcher = vscode.workspace.createFileSystemWatcher(
        new vscode.RelativePattern(vscode.Uri.file(repo.gitDir), '{HEAD,packed-refs,refs/heads/**}'));
    let timer: NodeJS.Timeout | undefined;
    const reload = () => {
        clearTimeout(timer);
        timer = setTimeout(async () => {
            try {
                const again = await readRepository(repo.root, maxCommits);
                if (shown && session === shown) { shown.setGraph(again.graph, 'repository updated'); }
            } catch (e: any) {
                log.appendLine(`Reload failed: ${e.message}`);
            }
        }, 500);
    };
    watcher.onDidChange(reload);
    watcher.onDidCreate(reload);
    watcher.onDidDelete(reload);
    repoWatch = { dispose: () => { clearTimeout(timer); watcher.dispose(); } };
}

const CONNECTIONS = [
    { label: 'USB', args: ['--usb'] },
    { label: 'Bluetooth', args: ['--ble'] },
    { label: 'No Dot Pad (dry run, frames go to the DotPad log)', args: ['--dry-run'] },
];

const LAST_DIR_KEY = 'dotpadgit.lastGraphDir';

/**
 * Where DotApi.exe is: the dotpadgit.dotApiPath setting, else the copy bundled in the installed
 * extension (dist/dotapi, made by `npm run build:dotapi`), else the debug build of a checkout.
 */
function findDotApi(extensionPath: string): { exe: string; found: boolean } {
    const setting = vscode.workspace.getConfiguration('dotpadgit').get<string>('dotApiPath');
    const candidates = setting ? [setting] : [
        path.join(extensionPath, 'dist', 'dotapi', 'DotApi.exe'),
        path.join(extensionPath, 'DotApi', 'bin', 'Debug', 'net10.0-windows', 'DotApi.exe'),
    ];
    const exe = candidates.find(c => fs.existsSync(c));
    return exe ? { exe, found: true } : { exe: candidates.join(' or '), found: false };
}

export function activate(context: vscode.ExtensionContext) {
    const examplesDir = path.join(context.extensionPath, 'examples');
    const log = vscode.window.createOutputChannel('DotPad');

    context.subscriptions.push(
        log,

        // Starts DotApi.exe --bridge (see DotApi/README.md). Can also be given the arguments directly,
        // e.g. '--usb COM5', for a keybinding.
        vscode.commands.registerCommand('dotpadgit.connectDotPad', async (connection?: string) => {
            const args = connection?.split(' ')
                ?? (await vscode.window.showQuickPick(CONNECTIONS, { placeHolder: 'How is the Dot Pad connected?' }))?.args;
            if (!args) { return; }
            const { exe, found } = findDotApi(context.extensionPath);
            if (!found) {
                vscode.window.showErrorMessage(`DotApi.exe not found at ${exe}. `
                    + 'In a checkout of the repository, build it first: cd DotApi, then dotnet build.');
                return;
            }
            disconnectDotPad();
            log.appendLine(`Starting ${exe} --bridge ${args.join(' ')}`);
            const pad = new SdkOutput(exe, args, line => log.appendLine(line));
            pad.onStatus(s => {
                if (s.type === 'ready') {
                    vscode.window.showInformationMessage(`Dot Pad connected (${s.device}).`);
                } else if (s.type === 'disconnected') {
                    vscode.window.showWarningMessage('Dot Pad disconnected.');
                } else if (s.type === 'error') {
                    vscode.window.showErrorMessage(`Dot Pad: ${s.message}`);
                } else if (s.type === 'stopped' && dotPad === pad) {
                    disconnectDotPad();   // the bridge ended on its own, back to the emulator only
                }
            });
            dotPad = pad;
            outputsChanged();
        }),

        vscode.commands.registerCommand('dotpadgit.disconnectDotPad', () => disconnectDotPad()),

        // The git history of the open folder, live: it reloads when the repository changes.
        vscode.commands.registerCommand('dotpadgit.showRepository', async (folder?: string) => {
            const target = folder ?? await pickFolder();
            if (!target) { return; }
            try {
                await showRepository(target, log);
            } catch (e: any) {
                vscode.window.showErrorMessage(`Could not read the repository: ${e.message}`);
            }
        }),

        vscode.commands.registerCommand('dotpadgit.openEmulator', () => {
            EmulatorPanel.show();
        }),

        // Loads the bundled demo directly, no file dialog.
        vscode.commands.registerCommand('dotpadgit.showDemoGraph', () => {
            try {
                showGraph(loadGraph(path.join(examplesDir, 'demo_graph.json')));
            } catch (e: any) {
                vscode.window.showErrorMessage(`Could not load demo graph: ${e.message}`);
            }
        }),

        // File dialog starts in the last used folder, else the open workspace, else examples/.
        vscode.commands.registerCommand('dotpadgit.openGraphFile', async () => {
            const lastDir = context.globalState.get<string>(LAST_DIR_KEY);
            const startDir = lastDir
                ?? vscode.workspace.workspaceFolders?.[0]?.uri.fsPath
                ?? examplesDir;
            const picked = await vscode.window.showOpenDialog({
                canSelectMany: false,
                defaultUri: vscode.Uri.file(startDir),
                filters: { 'Git graph JSON': ['json'] },
            });
            if (!picked?.length) { return; }
            await context.globalState.update(LAST_DIR_KEY, path.dirname(picked[0].fsPath));
            try {
                showGraph(loadGraph(picked[0].fsPath));
            } catch (e: any) {
                vscode.window.showErrorMessage(`Could not load graph: ${e.message}`);
            }
        }),

        {
            dispose: () => {
                session?.dispose();
                session = undefined;
                repoWatch?.dispose();
                both?.dispose();
                dotPad?.dispose();
                dotPad = undefined;
            },
        },
    );
}

export function deactivate() {}
