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

The console always prints what is on the pins (the 30×10-cell graphic area and the
20-cell text line, drawn as Unicode braille), every key and every SDK message. It
does this even when a Dot Pad is connected.

### Keys

| Dot Pad | Keyboard | Action |
|---|---|---|
| Prev (left panning key) | ← | previous hunk |
| Next (right panning key) | → | next hunk |
| F1 | `1` | previous row (the first row is the hunk header) |
| F2 | `2` | next row |
| F3 | `3` | switch between the old side (removed lines) and the new side (added lines) |
| F4 | `4` | speak the current row on the PC (Windows voice); the pins don't change |
| | `Q` / `Esc` | quit |

At the end of a list the Dot Pad vibrates; the simulator beeps instead. In the
VS Code terminal, use the number keys: F1 opens the command palette there.

### What the pins show

- **Graphic area**: a map of the current file, line 1 at the top and the last line
  at the bottom. Removed lines are on the left half, added lines on the right half.
  The current hunk is solid and the file's other hunks are dotted. One pin on the
  far left (old side) or far right (new side) marks the current row.
- **Text line**: the header row shows `3/7 main.py` (hunk number, file). A code row
  shows `+16 if item < 0:` (side, line number, code). The text is 8-dot computer
  braille (NABCC): one cell per character and capitals get dot 7, so code keeps its
  exact spelling. It is cut at 20 cells; F4 reads the whole line aloud.

These keys and this layout are a first version without the spec. They live in
`HunkBrowser/Browser.cs` (layout) and `Program.cs` (keys).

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
