import * as vscode from 'vscode';
import * as path from 'path';
import * as readline from 'readline';
import { spawn, ChildProcessWithoutNullStreams } from 'child_process';
import { DotPadKey, DotPadOutput } from './output';

/** What the bridge reports besides keys. 'stopped' means the bridge process has ended. */
export interface BridgeStatus {
    type: 'ready' | 'disconnected' | 'error' | 'stopped';
    device?: string;
    message?: string;
}

/**
 * Sends the frames to a real Dot Pad through `DotApi.exe --bridge` (the C# Dot API in DotApi/).
 *
 * connection: ['--usb'], ['--usb', 'COM5'], ['--ble'], ['--ble', '1A2B'], or ['--dry-run'] to try it
 * without a Dot Pad (the frames are then drawn in the log).
 */
export class SdkOutput implements DotPadOutput, vscode.Disposable {
    private readonly keyEmitter = new vscode.EventEmitter<DotPadKey>();
    private readonly statusEmitter = new vscode.EventEmitter<BridgeStatus>();
    readonly onKey = this.keyEmitter.event;
    readonly onStatus = this.statusEmitter.event;
    private readonly bridge: ChildProcessWithoutNullStreams;

    constructor(exePath: string, connection: string[] = ['--usb'], private readonly log: (line: string) => void = () => {}) {
        this.bridge = spawn(exePath, ['--bridge', ...connection], { cwd: path.dirname(exePath) });
        readline.createInterface({ input: this.bridge.stdout }).on('line', line => this.onLine(line));
        readline.createInterface({ input: this.bridge.stderr }).on('line', line => this.log(line));
        this.bridge.stdin.on('error', e => this.log(`bridge input: ${e.message}`));
        this.bridge.on('error', e => this.statusEmitter.fire({ type: 'error', message: `bridge could not start: ${e.message}` }));
        this.bridge.on('exit', code => {
            this.log(`bridge stopped (exit code ${code})`);
            this.statusEmitter.fire({ type: 'stopped', message: `exit code ${code}` });
        });
    }

    displayGraphics(bytes: Uint8Array): void {
        this.send({ type: 'graphics', data: Buffer.from(bytes).toString('hex') });
    }

    displayText(text: string): void {
        this.send({ type: 'text', text });
    }

    dispose(): void {
        this.send({ type: 'quit' });
        this.bridge.stdin.end();
        this.keyEmitter.dispose();
        this.statusEmitter.dispose();
    }

    private onLine(line: string): void {
        this.log(line);
        let message: { type?: string; key?: DotPadKey; device?: string; message?: string };
        try {
            message = JSON.parse(line);
        } catch {
            return;   // not one of ours, e.g. the SDK's own log
        }
        if (message.type === 'key' && message.key) {
            this.keyEmitter.fire(message.key);
        } else if (message.type === 'ready' || message.type === 'disconnected' || message.type === 'error') {
            this.statusEmitter.fire(message as BridgeStatus);
        }
    }

    private send(message: object): void {
        if (this.bridge.stdin.writable) {
            this.bridge.stdin.write(JSON.stringify(message) + '\n');
        }
    }
}
