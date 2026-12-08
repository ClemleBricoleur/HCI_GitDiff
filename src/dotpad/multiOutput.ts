import * as vscode from 'vscode';
import { DotPadKey, DotPadOutput } from './output';

/**
 * Shows the same frames on several outputs and takes keys from all of them. Used to keep the
 * emulator on screen while the real Dot Pad is connected, so others can follow what is on the pad.
 */
export class MultiOutput implements DotPadOutput, vscode.Disposable {
    private readonly keyEmitter = new vscode.EventEmitter<DotPadKey>();
    readonly onKey = this.keyEmitter.event;
    private readonly keySubs: vscode.Disposable[];

    constructor(private readonly outputs: DotPadOutput[]) {
        this.keySubs = outputs.map(o => o.onKey(k => this.keyEmitter.fire(k)));
    }

    displayGraphics(bytes: Uint8Array): void {
        this.outputs.forEach(o => o.displayGraphics(bytes));
    }

    displayText(text: string): void {
        this.outputs.forEach(o => o.displayText(text));
    }

    /** Only stops listening, the outputs themselves stay open. */
    dispose(): void {
        this.keySubs.forEach(s => s.dispose());
        this.keyEmitter.dispose();
    }
}
