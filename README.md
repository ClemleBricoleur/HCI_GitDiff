# HCI_GitDiff
Joshua Hernandez
Connection between git diff and json

## DotPad Git Graph extension (prototype)

VS Code extension that draws a git commit graph on a DotPad 320 (60x40 pins + 20-cell braille line).
Until the git logic exists, it reads a demo JSON file: `examples/demo_graph.json`.

### Run it
1. `npm install`
2. Open this folder in VS Code and press **F5** (opens an "Extension Development Host" window).
3. In that window: `Ctrl+Shift+P` → **DotPad: Show Demo Git Graph**. The DotPad Emulator panel opens.
   - F1 / F4 (or ← / →): previous / next commit **along the current branch's line**. At the end of a branch, F4 follows the line into the commit it was merged into; at the start, F1 follows it back to the commit it was forked from
   - F1 double press (within 400 ms): jump to the branch's origin (the commit it was forked from; for main, the first commit)
   - F2 / F3 (or ↑ / ↓): switch to the branch above / below, only at a commit where a line connects to it (fork or merge)
   - ◀ / ▶ pan buttons (or PageUp / PageDown): scroll the timeline (10 commits fit on the pad; the demo has 22)
   - The braille line shows "branch: message", or a hint like "end, merged to main" / "no branch below"

Quick check without VS Code: `npm run preview` prints the pin image and the 300-byte frame in the terminal.

### Code layout
- `src/model/graph.ts`: JSON format (branches + commits, oldest first)
- `src/render/graphRenderer.ts`: graph → 60x40 pins (layout constants to tune in user tests)
- `src/dotpad/pinCanvas.ts`: pin bitmap → 300-byte frame for `DOT_PAD_DISPLAY_DATA`
- `src/dotpad/output.ts`: output interface (emulator now, SDK DLL later)
- `src/emulator/emulatorPanel.ts`: on-screen DotPad emulator (webview)

The DotPad SDK (`dotpadSDK/`) contains no emulator, so `src/emulator` is our own.
