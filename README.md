# HCI_GitDiff
Joshua Hernandez
A git commit graph on the DotPad tactile display, as a VS Code extension.

## DotPad Git Graph extension (prototype)

VS Code extension that draws a git commit graph on a DotPad 320 (60x40 pins + 20-cell braille line).
It shows the repository open in VS Code, the demo file `examples/demo_graph.json`, or a
`branches.json` from `extraction_json.py --branches` (e.g. `examples/04_parallel_branches/branches.json`).

### Install it (.vsix)
The extension can be installed in any VS Code on **Windows x64**, without this repository.

On the PC that will use it:
- **Git** on the PATH (the extension runs it to read the repository).
- For the real Dot Pad: the **Visual C++ Redistributable x64** (<https://aka.ms/vs/17/release/vc_redist.x64.exe>),
  and for USB the FTDI driver (see `dotpadSDK/README.md`). .NET is not needed: the `.vsix` contains it.

Install: in VS Code, Extensions view → `...` → **Install from VSIX...** and pick the file, or
`code --install-extension dotpadgitextension-win32-x64-0.0.1.vsix`. Then use the commands below
(`Ctrl+Shift+P` → "DotPad").

Build the `.vsix` (needs Node.js and the .NET 10 SDK): `npm install`, then `npm run package`. It publishes
`DotApi.exe` with the Dot Pad SDK into `dist/dotapi` (`npm run build:dotapi`), compiles the TypeScript and
writes `dotpadgitextension-win32-x64-0.0.1.vsix` in this folder.

### Run it from the source
1. `npm install`
2. Open this folder in VS Code and press **F5** (opens an "Extension Development Host" window).
3. In that window: `Ctrl+Shift+P` → **DotPad: Show Demo Git Graph**. The DotPad Emulator panel opens.
   - F1 / F4 (or ← / →): previous / next commit **along the current branch's line**. At the end of a branch, F4 follows the line into the commit it was merged into; at the start, F1 follows it back to the commit it was forked from
   - F1 double press (within 400 ms): jump to the branch's origin (the commit it was forked from; for main, the first commit)
   - F2 / F3 (or ↑ / ↓): switch to the branch above / below, only at a commit where a line connects to it (fork or merge)
   - ◀ / ▶ pan buttons (or PageUp / PageDown): scroll the timeline (7 commit columns fit on the pad; the demo has 22 commits)
   - F1+F2 / F3+F4 pressed together on the Dot Pad (emulator: the ▲ / ▼ scroll buttons, or Shift+↑ / Shift+↓): scroll
     the branches up / down when there are more than 6 rows. The braille line says which rows are shown ("rows 4-9 of 12")
   - The view follows the cursor: when a move takes it off screen, the view scrolls left, right, up or down to show it.
     Lines to branches scrolled out of view end in a short stub at the top or bottom edge
   - The braille line shows the name of the branch the cursor is on, or a hint like "merged into main" / "no branch below" right after a move
4. **DotPad: Show Git Graph of This Repository** shows the real history of the open folder (the newest 200
   commits, setting `dotpadgit.maxCommits`; local branches and HEAD). The cursor starts on the checked-out
   commit, and the view scrolls to it if it is not among the newest commits.
   It reloads by itself after a commit, checkout, merge or branch change. A cursor on the checked-out commit moves
   with it; anywhere else, the selection stays on the same commit.
   Branches deleted after a merge get their name back from the merge message ("Merge pull request #6 from user/x" → x).
   Rows are reused once a branch is merged; a branch that was never merged keeps its row to the right edge.

Quick check without VS Code: `npm run preview` prints the pin image and the 300-byte frame in the terminal.

### Use the real Dot Pad
1. Only when running from the source: build the Dot API once, `cd DotApi`, then `dotnet build` (needs the .NET 10 SDK,
   see `DotApi/README.md`). The installed `.vsix` already contains it.
2. `Ctrl+Shift+P` → **DotPad: Connect Real Dot Pad...** and pick USB or Bluetooth. "No Dot Pad (dry run)" works without the device.
3. Show a graph as usual. The emulator keeps showing the same thing, and keys work from both.
4. **DotPad: Disconnect Real Dot Pad** goes back to the emulator only. The bridge's log is in the Output panel under "DotPad".

### Code layout
- `src/model/graph.ts`: graph format (branches with their lane + commits, oldest first)
- `src/model/buildGraph.ts`: raw history → graph (which commit belongs to which branch, lane reuse); also reads `branches.json`
- `src/git/gitRepository.ts`: runs git on the open repository
- `src/render/graphRenderer.ts`: graph → 60x40 pins (layout constants to tune in user tests)
- `src/dotpad/pinCanvas.ts`: pin bitmap → 300-byte frame for `DOT_PAD_DISPLAY_DATA`
- `src/dotpad/output.ts`: output interface (emulator or real Dot Pad)
- `src/dotpad/sdkOutput.ts`: real Dot Pad, through `DotApi.exe --bridge` (see `DotApi/README.md`)
- `src/dotpad/multiOutput.ts`: same frames on the emulator and the Dot Pad
- `src/emulator/emulatorPanel.ts`: on-screen DotPad emulator (webview)

The DotPad SDK (`dotpadSDK/`) contains no emulator, so `src/emulator` is our own.
