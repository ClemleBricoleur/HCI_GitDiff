# Dot Pad SDK: installation

This folder has the Dot Pad Windows SDK 3.0.2 (64-bit), used by the hunk browser
in [`../HunkBrowser`](../HunkBrowser). This page covers what to install, how to
build, how to test without a Dot Pad, and what to check on the first day with a
real one.

Pipeline:

```
git diff → extraction_json.py → diff.json → HunkBrowser (PC) → USB / Bluetooth → Dot Pad
```

The Dot Pad only displays pins and reports key presses. All the logic runs on the
PC: on every key the app rebuilds the full picture and sends it again.

## What is in this folder

| File | Role |
|---|---|
| `x64/DotPadSDK-3.0.2.dll` | The SDK. C functions, called from C# with `[DllImport]`. The code uses this exact file name, so **don't rename it**. |
| `x64/DotSDKAPI.h` | C header listing every function, enum and callback. Its comments are in Korean. Reference only, not compiled. |
| `x64/liblouis.dll`, `x64/TTBEngine.dll`, `x64/tables/tables/*` | Text-to-braille translation. The hunk browser makes its own braille, but the SDK loads liblouis at startup, so keep them. |
| `x64/MeCab.dll`, `x64/mecabrc` | Japanese text analysis. `TTBEngine.dll` needs `MeCab.dll` to load. The Japanese dictionary (`ipadic/`) was removed on purpose; only Japanese translation is lost. |

Only the x64 build is here, so the app is built as x64 too.

**Tables:** `tables.zip` was extracted one level too deep (`tables/tables/*.ctb`).
The SDK looks for `<exe folder>\tables\*.ctb`, so the build copies
`x64/tables/tables/*` to `bin\...\tables\` flat. Nothing needs to be moved.

## Status of the development PC (checked 2026-10-28)

| Requirement | Status |
|---|---|
| Windows 10 or later, 64-bit | ✅ Windows 11 Pro x64 |
| .NET SDK 10 | ✅ 10.0.401 |
| Visual C++ 2015–2022 Redistributable x64 | ✅ 14.51 |
| Python 3 and git (for `extraction_json.py`) | ✅ Python 3.12, git 2.45 |
| Bluetooth adapter | ✅ present |
| FTDI USB-serial driver (USB only) | ❌ not installed yet, see below |

## Installing on another computer (teammates)

1. **.NET 10 SDK, x64**: <https://dotnet.microsoft.com/download/dotnet/10.0>. Check
   with `dotnet --list-sdks`.
2. **Visual C++ Redistributable x64**: <https://aka.ms/vs/17/release/vc_redist.x64.exe>.
   Without it, the app fails with `DllNotFoundException: DotPadSDK-3.0.2.dll`
   even though the file is there.
3. **Python 3.10+ and git**, for `extraction_json.py`.
4. **USB**: the FTDI driver (next section).
5. **Bluetooth**: just turn it on.

No license key or account is needed. The SDK only uses the network for Japanese
translation.

## Before the session with the Dot Pad

**USB driver (FTDI).** The Dot Pad's USB port is an FTDI chip (VID `0403`,
PID `6010`; the SDK looks for these IDs). Windows Update usually installs the
driver the first time you plug it in. To check: Device Manager → *Ports (COM &
LPT)* → "USB Serial Port (COMx)". If it shows up under *Other devices* with a
yellow mark instead, install the "setup executable" VCP driver from
<https://ftdichip.com/drivers/vcp-drivers/>, then unplug and replug. This chip has
two channels, so you may see two COM ports.

**Bluetooth.** The SDK scans and connects by itself through the Windows Bluetooth
LE API. It only reports devices whose name starts with `DotPad320`. Don't pair the
Dot Pad in Windows Settings first. Try pairing only if the connection times out;
the SDK documentation says nothing either way.

Close any other program connected to the Dot Pad (Dot Canvas, Dot's DemoApp, a
phone) before connecting.

## Build

```powershell
cd HCI_GitDiff\HunkBrowser
dotnet build
```

`HunkBrowser\bin\Debug\net10.0-windows\` then holds `HunkBrowser.exe`, the four
SDK DLLs, `mecabrc`, `tables\` (433 files) and `sample_diff.json`. The project file
(`HunkBrowser.csproj`) copies them from this folder, so nothing is copied by hand.

## Run

Make a diff JSON from any repository, then open it:

```powershell
python extraction_json.py --repo C:\path\to\repo -o diff.json main feature-branch
cd HunkBrowser
dotnet run -- ..\diff.json            # console simulator
dotnet run -- ..\diff.json --usb      # real Dot Pad over USB
```

You can also run `bin\Debug\net10.0-windows\HunkBrowser.exe` with the same
arguments.

| Arguments | What it does |
|---|---|
| *(none)* | Console simulator with `sample_diff.json` |
| `diff.json` | Console simulator with your diff |
| `diff.json --usb` | Scans USB, connects to the first Dot Pad found |
| `diff.json --usb COM5` | Connects to that port, no scan |
| `diff.json --ble` | Scans Bluetooth (15 s), connects to the first `DotPad320…` |
| `diff.json --ble 1A2B` | Connects to the Bluetooth device whose name contains `1A2B` |
| `--scan` | Lists USB Dot Pads (3 s) and Bluetooth Dot Pads (10 s), then exits |
| `--test --usb` (or `--ble`) | Shows a test pattern instead of the diff and logs keys |
| `-b` (with any of the above) | Draws the hunk list in braille. Without it the list uses Latin digits, so sighted teammates can check the screen |
| `branches.json --graph` | Shows the branch graph instead of the hunks (see below); `--usb` / `--ble` work the same |

The console always prints what is on the pins (the 30×10-cell graphic area and the
20-cell text line, drawn as Unicode braille, with the same text in plain characters
next to each row), every key and every SDK message. It does this even when a Dot Pad
is connected.

### Keys

| Dot Pad | Keyboard | Action |
|---|---|---|
| Prev (left panning key) | ← | scroll up 5 hunks |
| Next (right panning key) | → | scroll down 5 hunks |
| F1 | `1` | cursor down, wraps to the top of the same half |
| F2 | `2` | cursor up, wraps to the bottom of the same half |
| F3 | `3` | cursor to the same row in the other half (last filled row if that one is empty) |
| F4 | `4` | speak the hunk under the cursor on the PC (Windows voice); press again to repeat. The pins don't change |
| | `Q` / `Esc` | quit |

Any key other than F4 stops the speech first. When Prev/Next cannot scroll, or F3
has no other half, the Dot Pad vibrates; the simulator beeps instead. In the VS Code
terminal, use the number keys: F1 opens the command palette there.

### What the pins show

- **Graphic area**: the hunk headers of the whole diff, numbered across all files, in
  two halves of 15 cells with 5 hunks each (10 on screen). Each hunk gets a band of 8
  pin rows. In a band, cell 1 is the cursor (pins up when the cursor is there), cells
  2–14 hold the short header and cell 15 is a gap. The short header is git's header
  without the `@@` marks, `-10,6 +12,8`. A count of 1 is left out, as git does (`-2 +2`).
  - With `-b`: 8-dot computer braille (NABCC), one cell per character, on cell rows
    1, 3, 5, 7 and 9. The even rows stay empty. 13 characters fit.
  - Without `-b`: Latin digits 3 pins wide and 6 tall, with one empty pin row above
    and below. Only 6 characters fit in cells 2–14 (`-10,6 `), so headers are cut
    much earlier than in braille.
- **Text line**: the full header of the hunk under the cursor (`@@ -10,6 +12,8 @@`),
  in braille in both modes. If it is longer than 20 cells, the `@@` marks are dropped.
- **Speech (F4)**: "Hunk 7 of 23. File src slash app dot cs. Old lines 1 to 2, new
  lines 1 to 4. 2 lines added. In function void Init()."

The headers match `git diff -U0` exactly. For a pure addition the JSON stores
`old_start: null`, so the app recovers git's old line (`-14,0 +16,2`) from the
file's earlier hunks.

These keys and this layout follow the behavior spec (Oct 14, 2026). They live in
`HunkBrowser/Browser.cs` (state, keys, layout), `DotPad.cs` (braille and digit font)
and `Program.cs` (key mapping, console).

### Branch graph (`--graph`)

```powershell
python extraction_json.py --branches -o branches.json            # or use examples\*\branches.json
cd HunkBrowser
dotnet run -- ..\examples\04_parallel_branches\branches.json --graph
```

- **Graphic area**: the same picture as `branch_pins.py` / `pins.json` (identical on
  all five examples). One column per lane, a 3×3 square per commit, a plus sign for
  merges, a dotted line where plain commits were folded, and an arrow in the top or
  bottom right corner when another page exists. 7 commits per page. The cursor is a
  2×3 block at the right edge (pin columns 54–55) on the row of the selected commit.
- **Text line**: the branch and tag names of the selected commit (`*` = checked out),
  or its id and subject when it has none.

| Dot Pad | Keyboard | Action |
|---|---|---|
| Prev / Next | ← / → | previous / next page |
| F1 / F2 | `1` / `2` | cursor down / up, wraps within the page |
| F3 | `3` | jump to the checked-out commit (HEAD) |
| F4 | `4` | speak the commit: position, branches and tags (with ahead/behind the base branch), subject, merge or fork, folded commits |

The graph view lives in `HunkBrowser/Graph.cs`.

## Testing without a Dot Pad

**Console simulator (works now).** Run without `--usb`/`--ble`. It uses the same
code that builds the pins; only the sending step is skipped.

**iPad Dot Pad simulator.** I found no documentation for an iPad simulator. The
Windows SDK only talks to a Dot Pad over USB or Bluetooth LE, and its scan only
lists names starting with `DotPad320`. The iPad can only stand in for the device if
it advertises itself over Bluetooth with such a name:

1. Open the simulator on the iPad, with Bluetooth on for both the iPad and the PC.
2. Run `HunkBrowser.exe --scan`. If a line `[dotpad] found DotPad320…` appears, run
   `HunkBrowser.exe diff.json --ble <that name>`.
3. If nothing appears, the simulator only works with Dot's own apps. In that case
   use the console simulator until the real device is available.

## Checklist for the first session with a Dot Pad

The code has never run on a device. These steps check each untested assumption in
order:

1. Plug in USB. Device Manager should list a COM port (FTDI driver).
2. `HunkBrowser.exe --scan` should print `[dotpad] found COMx`.
3. `HunkBrowser.exe --test --usb` should print `message CONNECTED`, then
   `connected, display info: ...`. Then check:
   - **Pins**: a frame around the whole area and a diagonal from the top-left
     corner. If the diagonal is jagged or starts elsewhere, the bit order in
     `PackGraphic` (`DotPad.cs`) is wrong.
   - **Text line**: it should read "HunkBrowser test".
   - **Keys**: each key should print `key F1` … `key F4`, `key Prev`, `key Next`.
     If you only see `legacy key code ...` lines, the key-up callback doesn't work on
     this firmware.
   - **Refresh time**: write down the `display done after N ms` values. Nobody knows
     this number yet.
4. `HunkBrowser.exe diff.json --usb`: browse to the last hunk and press Next. The
   Dot Pad should vibrate.
5. Do the same with `--ble`.

Keep the console output; it holds everything needed to fix a problem.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `DllNotFoundException: DotPadSDK-3.0.2.dll` | Visual C++ x64 Redistributable missing, or the DLLs are missing next to the exe (rebuild). |
| `BadImageFormatException` | Process is not 64-bit. Keep `<PlatformTarget>x64</PlatformTarget>`. |
| `No Dot Pad found.` with `--usb` | Driver missing (check Device Manager), bad cable, or device off. Try `--usb COMx` for each port listed. |
| `Connection timed out.` | Another program holds the Dot Pad, or (Bluetooth) it is too far away or needs pairing. |
| `Still scanning...` printed many times | The SDK's own log during a Bluetooth scan. Normal. |
| `warning: lou_setDataPath is deprecated.` | liblouis log. Harmless. |
| Pins lag behind the keys | The app keeps only the newest frame while the pins move. If the SDK never reports "display done", it sends anyway after 3 s. Check the `display done` lines. |
| `REQUEST_VIBRATOR returned false` | That firmware doesn't support vibration. |

## Sources

- SDK guide: <https://github.com/dotincorp/dotpad-sdk-guide/tree/main/Windows>
- Developer site: <https://developer.dotincorp.com/en> (Windows SDK 3.0.2, Windows 10 or later)
