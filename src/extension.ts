import * as vscode from 'vscode';
import * as fs from 'fs';
import * as path from 'path';
import { GitGraph, loadGraph } from './model/graph';
import { commitsPerScreen, renderGraph } from './render/graphRenderer';
import { DotPadKey, DotPadOutput } from './dotpad/output';
import { MultiOutput } from './dotpad/multiOutput';
import { SdkOutput } from './dotpad/sdkOutput';
import { EmulatorPanel } from './emulator/emulatorPanel';
import { GraphNavigator } from './navigation/graphNavigator';

/**
 * Holds the graph being shown plus the navigation state and re-renders on every key press.
 *
 * Key mapping (prototype). The four function keys sit in a row on the DotPad:
 *   F1 : previous commit on the current branch; double press = jump to branch origin
 *   F2 : switch to the branch above (only where a line connects to it)
 *   F3 : switch to the branch below (only where a line connects to it)
 *   F4 : next commit on the current branch; at its end, into the merge commit
 *   Pan left / right : scroll the timeline (does not move the selection)
 */
class GraphSession implements vscode.Disposable {
    private viewStart: number | undefined;   // undefined = show newest commits
    private lastF1 = 0;
    private selBeforeF1: number | undefined;
    private nav: GraphNavigator;
    private keySub: vscode.Disposable;

    constructor(private graph: GitGraph, private readonly out: DotPadOutput) {
        this.nav = new GraphNavigator(graph);
        this.keySub = out.onKey(k => this.onKey(k));
        this.render();
    }

    private onKey(key: DotPadKey): void {
        const n = this.graph.commits.length;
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
            default: return;
        }
        this.render(message);
    }

    private scrollToSelected(): void {
        const sel = this.nav.selected;
        if (sel === undefined) { return; }
        const per = commitsPerScreen();
        const start = this.viewStart ?? Math.max(0, this.graph.commits.length - per);
        if (sel < start) { this.viewStart = sel; }
        else if (sel >= start + per) { this.viewStart = sel - per + 1; }
    }

    private render(message?: string): void {
        const r = renderGraph(this.graph, {
            viewStart: this.viewStart,
            selectedIndex: this.nav.selected,
            message,
        });
        this.viewStart = r.viewStart;
        this.out.displayGraphics(r.canvas.toDisplayBytes());
        this.out.displayText(r.text);
    }

    dispose(): void { this.keySub.dispose(); }
}

/** Two F1 presses within this time count as a double press. Tune in user tests. */
const DOUBLE_PRESS_MS = 400;

let session: GraphSession | undefined;
let currentGraph: GitGraph | undefined;
let dotPad: SdkOutput | undefined;     // the real Dot Pad, once connected
let both: MultiOutput | undefined;

function showGraph(graph: GitGraph): void {
    session?.dispose();
    both?.dispose();
    currentGraph = graph;
    // With the real Dot Pad the emulator stays on screen too, so others can follow.
    both = dotPad ? new MultiOutput([EmulatorPanel.show(), dotPad]) : undefined;
    session = new GraphSession(graph, both ?? EmulatorPanel.show());
}

function disconnectDotPad(): void {
    const pad = dotPad;
    dotPad = undefined;
    pad?.dispose();
    if (currentGraph) { showGraph(currentGraph); }
}

const CONNECTIONS = [
    { label: 'USB', args: ['--usb'] },
    { label: 'Bluetooth', args: ['--ble'] },
    { label: 'No Dot Pad (dry run, frames go to the DotPad log)', args: ['--dry-run'] },
];

const LAST_DIR_KEY = 'dotpadgit.lastGraphDir';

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
            const exe = vscode.workspace.getConfiguration('dotpadgit').get<string>('dotApiPath')
                || path.join(context.extensionPath, 'DotApi', 'bin', 'Debug', 'net10.0-windows', 'DotApi.exe');
            if (!fs.existsSync(exe)) {
                vscode.window.showErrorMessage(`DotApi.exe not found at ${exe}. Build it first: cd DotApi, then dotnet build.`);
                return;
            }
            disconnectDotPad();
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
            if (currentGraph) { showGraph(currentGraph); }
        }),

        vscode.commands.registerCommand('dotpadgit.disconnectDotPad', () => disconnectDotPad()),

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
                both?.dispose();
                dotPad?.dispose();
                dotPad = undefined;
            },
        },
    );
}

export function deactivate() {}
