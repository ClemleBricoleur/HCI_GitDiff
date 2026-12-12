import * as vscode from 'vscode';
import { DotPadKey, DotPadOutput } from '../dotpad/output';

/**
 * On-screen DotPad 320 emulator shown in a VS Code webview.
 * It receives the same 300-byte frames the real device would get and decodes them
 * itself, so what you see here is what the pins would show.
 */
export class EmulatorPanel implements DotPadOutput {
    private static current: EmulatorPanel | undefined;

    private readonly keyEmitter = new vscode.EventEmitter<DotPadKey>();
    readonly onKey = this.keyEmitter.event;

    private lastBytes: Uint8Array | undefined;
    private lastText = '';
    /**
     * Set when the user closes the panel. VS Code throws on any use of a closed webview, and the
     * emulator may still receive frames afterwards (e.g. next to the real Dot Pad in a MultiOutput),
     * so a closed emulator silently ignores them instead of breaking the other outputs.
     */
    private closed = false;

    static show(): EmulatorPanel {
        if (EmulatorPanel.current) {
            EmulatorPanel.current.panel.reveal(vscode.ViewColumn.Beside, true);
            return EmulatorPanel.current;
        }
        const panel = vscode.window.createWebviewPanel(
            'dotpadEmulator',
            'DotPad Emulator',
            { viewColumn: vscode.ViewColumn.Beside, preserveFocus: true },
            { enableScripts: true, retainContextWhenHidden: true },
        );
        EmulatorPanel.current = new EmulatorPanel(panel);
        return EmulatorPanel.current;
    }

    private constructor(private readonly panel: vscode.WebviewPanel) {
        panel.webview.html = getHtml(panel.webview);
        panel.webview.onDidReceiveMessage(msg => {
            if (msg.type === 'key') {
                this.keyEmitter.fire(msg.key as DotPadKey);
            } else if (msg.type === 'ready') {
                this.flush();
            }
        });
        panel.onDidDispose(() => {
            this.closed = true;
            EmulatorPanel.current = undefined;
            this.keyEmitter.dispose();
        });
    }

    displayGraphics(bytes: Uint8Array): void {
        if (this.closed) { return; }
        this.lastBytes = bytes;
        this.panel.webview.postMessage({ type: 'graphics', bytes: Array.from(bytes) });
    }

    displayText(text: string): void {
        if (this.closed) { return; }
        this.lastText = text;
        this.panel.webview.postMessage({ type: 'text', text });
    }

    private flush(): void {
        if (this.lastBytes) { this.displayGraphics(this.lastBytes); }
        this.displayText(this.lastText);
    }
}

function getHtml(webview: vscode.Webview): string {
    const nonce = Math.random().toString(36).slice(2) + Date.now().toString(36);
    return /* html */ `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<style>
  body { font-family: var(--vscode-font-family); color: var(--vscode-foreground); padding: 12px; }
  .device { display: inline-block; background: #2b2b2b; border-radius: 16px; padding: 18px 22px; box-shadow: 0 4px 16px #0006; }
  .row { display: flex; align-items: center; gap: 10px; }
  canvas { background: #f2efe8; border-radius: 6px; display: block; }
  button { background: #444; color: #eee; border: 1px solid #666; border-radius: 6px; padding: 6px 12px; cursor: pointer; font-size: 13px; }
  button:hover { background: #555; }
  .pan { height: 120px; width: 34px; padding: 0; }
  .fkeys { display: flex; justify-content: center; gap: 14px; margin-top: 12px; }
  .info { margin-top: 10px; font-size: 12px; opacity: .8; min-height: 1.4em; }
  .text { margin-top: 6px; font-family: var(--vscode-editor-font-family); }
</style>
</head>
<body>
  <div class="device">
    <div class="row">
      <button class="pan" data-key="PAN_LEFT" title="Pan timeline left (PageUp)">◀</button>
      <div>
        <canvas id="pins"></canvas>
        <canvas id="braille" style="margin-top:10px"></canvas>
      </div>
      <button class="pan" data-key="PAN_RIGHT" title="Pan timeline right (PageDown)">▶</button>
    </div>
    <div class="fkeys">
      <button data-key="F1" title="Previous commit on this branch (Left arrow / 1). Double press: jump to branch origin">F1<br><small>◀ prev</small></button>
      <button data-key="F2" title="Switch to branch above (Up arrow / 2)">F2<br><small>▲ branch</small></button>
      <button data-key="F3" title="Switch to branch below (Down arrow / 3)">F3<br><small>▼ branch</small></button>
      <button data-key="F4" title="Next commit on this branch; at its end, into the merge commit (Right arrow / 4)">F4<br><small>next ▶</small></button>
    </div>
    <div class="fkeys">
      <button data-key="SCROLL_UP" title="Scroll the branches up when they do not all fit (F1+F2 pressed together on the Dot Pad; Shift+Up arrow)">F1+F2<br><small>▲ scroll</small></button>
      <button data-key="SCROLL_DOWN" title="Scroll the branches down when they do not all fit (F3+F4 pressed together on the Dot Pad; Shift+Down arrow)">F3+F4<br><small>▼ scroll</small></button>
    </div>
  </div>
  <div class="text" id="text"></div>
  <div class="info" id="info">Hover over a pin to see its coordinates. Keyboard: ←/→ prev/next commit, ↑/↓ switch branch, PageUp/PageDown pan timeline, Shift+↑/↓ scroll branches.</div>

<script nonce="${nonce}">
  const vscode = acquireVsCodeApi();
  const W = 60, H = 40, CW = 2, CH = 4, CELLS_X = 30;
  const P = 11;            // pixel pitch of one pin
  const CELL_GAP = 3;      // extra gap between 2x4 cells, like on the device
  const pinX = x => 8 + x * P + Math.floor(x / CW) * CELL_GAP;
  const pinY = y => 8 + y * P + Math.floor(y / CH) * CELL_GAP;

  const pinsCanvas = document.getElementById('pins');
  pinsCanvas.width = pinX(W) + 8; pinsCanvas.height = pinY(H) + 8;
  const ctx = pinsCanvas.getContext('2d');
  let pins = new Array(W * H).fill(false);

  // Same bit layout as PinCanvas.toDisplayBytes in the extension.
  function decode(bytes) {
    const out = new Array(W * H).fill(false);
    bytes.forEach((b, i) => {
      const cx = i % CELLS_X, cy = Math.floor(i / CELLS_X);
      for (let bit = 0; bit < 8; bit++) {
        if (b & (1 << bit)) {
          const x = cx * CW + Math.floor(bit / CH), y = cy * CH + (bit % CH);
          out[y * W + x] = true;
        }
      }
    });
    return out;
  }

  function dot(c, x, y, up) {
    c.beginPath();
    c.arc(x, y, up ? 4.2 : 1.8, 0, Math.PI * 2);
    c.fillStyle = up ? '#1d1d1d' : '#c9c4b8';
    c.fill();
  }

  function drawPins() {
    ctx.clearRect(0, 0, pinsCanvas.width, pinsCanvas.height);
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) dot(ctx, pinX(x) + P / 2, pinY(y) + P / 2, pins[y * W + x]);
  }

  // ---- Braille line (20 cells). Minimal English grade-1 table, preview only;
  // on the real device the SDK translates text (DOT_PAD_BRAILLE_DISPLAY).
  const BR = {a:'1',b:'12',c:'14',d:'145',e:'15',f:'124',g:'1245',h:'125',i:'24',j:'245',
    k:'13',l:'123',m:'134',n:'1345',o:'135',p:'1234',q:'12345',r:'1235',s:'234',t:'2345',
    u:'136',v:'1236',w:'2456',x:'1346',y:'13456',z:'1356',' ':'',':':'25','/':'34','.':'256',
    ',':'2','-':'36','!':'235','?':'236','#':'3456'};
  const DIG = '0123456789', DIGL = 'jabcdefghi';
  function toCells(text) {
    const cells = []; let num = false;
    for (const ch of text.toLowerCase()) {
      if (DIG.includes(ch)) { if (!num) { cells.push(BR['#']); num = true; } cells.push(BR[DIGL[DIG.indexOf(ch)]]); continue; }
      num = false;
      cells.push(ch in BR ? BR[ch] : '123456');
    }
    return cells.slice(0, 20);
  }
  const bc = document.getElementById('braille');
  const BP = 9, BCELL = 3 * BP;
  bc.width = pinsCanvas.width; bc.height = 4 * BP + 10;
  const bctx = bc.getContext('2d');
  function drawBraille(text) {
    bctx.clearRect(0, 0, bc.width, bc.height);
    const cells = toCells(text);
    const startX = (bc.width - 20 * BCELL) / 2;
    for (let i = 0; i < 20; i++) {
      const dots = cells[i] || '';
      for (let d = 1; d <= 8; d++) {
        const col = (d <= 3 || d === 7) ? 0 : 1;
        const row = d <= 3 ? d - 1 : d <= 6 ? d - 4 : 3;
        dot(bctx, startX + i * BCELL + col * BP + BP, 5 + row * BP + BP / 2, dots.includes(String(d)));
      }
    }
  }

  window.addEventListener('message', e => {
    const m = e.data;
    if (m.type === 'graphics') { pins = decode(m.bytes); drawPins(); }
    if (m.type === 'text') { drawBraille(m.text); document.getElementById('text').textContent = 'Braille line: ' + m.text; }
  });

  document.querySelectorAll('button[data-key]').forEach(b =>
    b.addEventListener('click', () => vscode.postMessage({ type: 'key', key: b.dataset.key })));
  window.addEventListener('keydown', e => {
    const map = { ArrowLeft: 'F1', ArrowUp: 'F2', ArrowDown: 'F3', ArrowRight: 'F4', PageUp: 'PAN_LEFT', PageDown: 'PAN_RIGHT', '1': 'F1', '2': 'F2', '3': 'F3', '4': 'F4' };
    const shifted = { ArrowUp: 'SCROLL_UP', ArrowDown: 'SCROLL_DOWN' };
    const key = (e.shiftKey && shifted[e.key]) || map[e.key];
    if (key) e.preventDefault();
    if (key) vscode.postMessage({ type: 'key', key });
  });

  pinsCanvas.addEventListener('mousemove', e => {
    const r = pinsCanvas.getBoundingClientRect();
    const mx = e.clientX - r.left, my = e.clientY - r.top;
    let x = -1, y = -1;
    for (let i = 0; i < W; i++) if (mx >= pinX(i) && mx < pinX(i) + P) x = i;
    for (let j = 0; j < H; j++) if (my >= pinY(j) && my < pinY(j) + P) y = j;
    if (x >= 0 && y >= 0) {
      const cell = Math.floor(y / CH) * CELLS_X + Math.floor(x / CW);
      document.getElementById('info').textContent =
        'Pin (' + x + ', ' + y + ') — cell ' + cell + ' — ' + (pins[y * W + x] ? 'raised' : 'lowered');
    }
  });

  drawPins(); drawBraille('');
  vscode.postMessage({ type: 'ready' });
</script>
</body>
</html>`;
}
