import * as vscode from 'vscode';

/**
 * Keys of the DotPad 320 that we use: the single keys (mirrors DOT_PAD_KEY in DotSDKAPI.h) and
 * two chords, F1+F2 = SCROLL_UP and F3+F4 = SCROLL_DOWN (DOT_KEY_CODE_FUNCTION12 / _34).
 */
export type DotPadKey = 'F1' | 'F2' | 'F3' | 'F4' | 'PAN_LEFT' | 'PAN_RIGHT' | 'SCROLL_UP' | 'SCROLL_DOWN';

/**
 * Where rendered frames go. Today there is one implementation: the on-screen
 * emulator. A second one wrapping the SDK DLL (DOT_PAD_DISPLAY_DATA,
 * DOT_PAD_BRAILLE_DISPLAY, DOT_PAD_REGISTER_KEY_CALLBACK) can be added later
 * without touching the renderer.
 */
export interface DotPadOutput {
    /** 300 bytes in DotPad cell format (see PinCanvas.toDisplayBytes). */
    displayGraphics(bytes: Uint8Array): void;
    /** Plain text for the 20-cell braille line. */
    displayText(text: string): void;
    onKey: vscode.Event<DotPadKey>;
}
