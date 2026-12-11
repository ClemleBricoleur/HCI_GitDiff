/**
 * A 60 x 40 pin bitmap matching the DotPad 320 graphic area.
 *
 * The device groups pins into 2 x 4 "cells" (30 cells wide, 10 rows tall = 300 cells).
 * Each cell is one byte. toDisplayBytes() produces exactly the buffer that the SDK's
 * DOT_PAD_DISPLAY_DATA(data, len=300, handle) expects, so the emulator and the real
 * device consume the same data.
 */
export const PAD_WIDTH = 60;
export const PAD_HEIGHT = 40;
export const CELL_W = 2;
export const CELL_H = 4;
export const CELLS_X = PAD_WIDTH / CELL_W;   // 30
export const CELLS_Y = PAD_HEIGHT / CELL_H;  // 10
export const DISPLAY_BYTES = CELLS_X * CELLS_Y; // 300

export class PinCanvas {
    readonly pins: boolean[][];

    constructor(public readonly width = PAD_WIDTH, public readonly height = PAD_HEIGHT) {
        this.pins = Array.from({ length: height }, () => new Array<boolean>(width).fill(false));
    }

    set(x: number, y: number, on = true): void {
        x = Math.round(x);
        y = Math.round(y);
        if (x >= 0 && x < this.width && y >= 0 && y < this.height) {
            this.pins[y][x] = on;
        }
    }

    get(x: number, y: number): boolean {
        return x >= 0 && x < this.width && y >= 0 && y < this.height && this.pins[y][x];
    }

    /** Bresenham line, inclusive of both ends. */
    line(x0: number, y0: number, x1: number, y1: number): void {
        x0 = Math.round(x0); y0 = Math.round(y0); x1 = Math.round(x1); y1 = Math.round(y1);
        const dx = Math.abs(x1 - x0), sx = x0 < x1 ? 1 : -1;
        const dy = -Math.abs(y1 - y0), sy = y0 < y1 ? 1 : -1;
        let err = dx + dy;
        for (;;) {
            this.set(x0, y0);
            if (x0 === x1 && y0 === y1) { break; }
            const e2 = 2 * err;
            if (e2 >= dy) { err += dy; x0 += sx; }
            if (e2 <= dx) { err += dx; y0 += sy; }
        }
    }

    /** Filled square of side (2*r+1) centred on (cx, cy). */
    block(cx: number, cy: number, r = 1): void {
        for (let y = cy - r; y <= cy + r; y++) {
            for (let x = cx - r; x <= cx + r; x++) {
                this.set(x, y);
            }
        }
    }

    /** Raise (or with on = false, lower) a w x h rectangle whose top left pin is (x0, y0). */
    rect(x0: number, y0: number, w: number, h: number, on = true): void {
        for (let y = y0; y < y0 + h; y++) {
            for (let x = x0; x < x0 + w; x++) {
                this.set(x, y, on);
            }
        }
    }

    /** Filled diamond: every pin at most r steps (up/down plus left/right) from (cx, cy). on = false lowers them. */
    diamond(cx: number, cy: number, r = 2, on = true): void {
        for (let dy = -r; dy <= r; dy++) {
            for (let dx = -(r - Math.abs(dy)); dx <= r - Math.abs(dy); dx++) {
                this.set(cx + dx, cy + dy, on);
            }
        }
    }

    /** Lower pins in a square (used to cut a gap around nodes so they stand out). */
    clearBlock(cx: number, cy: number, r = 1): void {
        for (let y = cy - r; y <= cy + r; y++) {
            for (let x = cx - r; x <= cx + r; x++) {
                this.set(x, y, false);
            }
        }
    }

    /**
     * Packs the bitmap into the DotPad cell format: 300 bytes, cells row-major
     * (left to right, top to bottom). Inside a byte:
     *   bit 0..3 = left column, top to bottom
     *   bit 4..7 = right column, top to bottom
     * NOTE: verify this bit order once we have the real device; if it is off, only
     * this function (and decodeDisplayBytes) needs to change.
     */
    toDisplayBytes(): Uint8Array {
        const out = new Uint8Array(DISPLAY_BYTES);
        for (let cy = 0; cy < CELLS_Y; cy++) {
            for (let cx = 0; cx < CELLS_X; cx++) {
                let byte = 0;
                for (let col = 0; col < CELL_W; col++) {
                    for (let row = 0; row < CELL_H; row++) {
                        if (this.pins[cy * CELL_H + row][cx * CELL_W + col]) {
                            byte |= 1 << (col * CELL_H + row);
                        }
                    }
                }
                out[cy * CELLS_X + cx] = byte;
            }
        }
        return out;
    }

    toAscii(): string {
        return this.pins.map(row => row.map(p => (p ? '●' : '·')).join('')).join('\n');
    }
}

/** Inverse of toDisplayBytes (the emulator webview has its own copy of this logic). */
export function decodeDisplayBytes(bytes: Uint8Array): PinCanvas {
    const c = new PinCanvas();
    for (let i = 0; i < DISPLAY_BYTES; i++) {
        const cx = i % CELLS_X, cy = Math.floor(i / CELLS_X);
        for (let bit = 0; bit < 8; bit++) {
            if (bytes[i] & (1 << bit)) {
                c.set(cx * CELL_W + Math.floor(bit / CELL_H), cy * CELL_H + (bit % CELL_H));
            }
        }
    }
    return c;
}

export function toHex(bytes: Uint8Array): string {
    return Array.from(bytes, b => b.toString(16).padStart(2, '0').toUpperCase()).join('');
}
