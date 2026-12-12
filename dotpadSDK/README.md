# Dot Pad SDK: installation

This folder has the Dot Pad Windows SDK 3.0.2 (64-bit), used by the Dot API in
[`../DotApi`](../DotApi). This page covers what to install, how to build, how to
test without a Dot Pad, and what to check on the first day with a real one.

Pipeline:

```
VS Code extension (src/) → DotApi.exe --bridge → DotPadSDK-3.0.2.dll → USB / Bluetooth → Dot Pad
```

The Dot Pad only displays pins and reports key presses. All the logic runs in the
extension: on every key it rebuilds the full picture and sends it again.

## What is in this folder

| File | Role |
|---|---|
| `x64/DotPadSDK-3.0.2.dll` | The SDK. C functions, called from C# with `[DllImport]`. The code uses this exact file name, so **don't rename it**. |
| `x64/DotSDKAPI.h` | C header listing every function, enum and callback. Its comments are in Korean. Reference only, not compiled. |
| `x64/liblouis.dll`, `x64/TTBEngine.dll`, `x64/tables/tables/*` | Text-to-braille translation, used for the 20-cell braille line. |
| `x64/MeCab.dll`, `x64/mecabrc` | Japanese text analysis. `TTBEngine.dll` needs `MeCab.dll` to load. The Japanese dictionary (`ipadic/`) was removed on purpose; only Japanese translation is lost. |

Only the x64 build is here, so the Dot API is built as x64 too.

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
   Without it, the Dot API fails with `DllNotFoundException: DotPadSDK-3.0.2.dll`
   even though the file is there.
3. **USB**: the FTDI driver (next section).
4. **Bluetooth**: just turn it on.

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

## Build and run

```powershell
cd HCI_GitDiff\DotApi
dotnet build
```

`DotApi\bin\Debug\net10.0-windows\` then holds `DotApi.exe`, the four SDK DLLs,
`mecabrc` and `tables\` (433 files). The project file (`DotApi.csproj`) copies them
from this folder, so nothing is copied by hand. This is the path the extension uses
by default.

How to try the Dot API on its own (`--check`, `--scan`, `--probe`, `--bridge`) is in
[`../DotApi/README.md`](../DotApi/README.md). How to use the Dot Pad from VS Code is
in "Use the real Dot Pad" in the [main README](../README.md).

## Testing without a Dot Pad

**Emulator (works now).** The extension's DotPad Emulator panel decodes the same
300-byte frames the device gets. `DotApi.exe --bridge --dry-run` also draws every
frame and the braille line on stderr (the "DotPad" output channel in VS Code).

**iPad Dot Pad simulator.** I found no documentation for an iPad simulator. The
Windows SDK only talks to a Dot Pad over USB or Bluetooth LE, and its scan only
lists names starting with `DotPad320`. The iPad can only stand in for the device if
it advertises itself over Bluetooth with such a name:

1. Open the simulator on the iPad, with Bluetooth on for both the iPad and the PC.
2. Run `dotnet run -- --scan` in `DotApi`. If a Bluetooth name starting with
   `DotPad320` appears, run `dotnet run -- --probe --ble <that name>`.
3. If nothing appears, the simulator only works with Dot's own apps. In that case
   use the emulator until the real device is available.

## Checklist for the first session with a Dot Pad

These steps check each untested assumption in order (from the `DotApi` folder):

1. Plug in USB. Device Manager should list a COM port (FTDI driver).
2. `dotnet run -- --scan` should list that COM port.
3. `dotnet run -- --probe --usb` should print `message Connected`, then the display
   info. Then check:
   - **Pins**: a frame around the whole area and a diagonal from the top-left
     corner. If the diagonal is jagged or starts elsewhere, the bit order is wrong:
     fix `PackPins` in `DotApi/DotPad.cs` and `toDisplayBytes` in
     `src/dotpad/pinCanvas.ts` (and the emulator's copy of it) together.
   - **Text line**: it should read "Dot API test".
   - **Keys**: each key should print `key up Function1` … `key up PanningRight`.
   - **Chords**: press F1+F2, then F3+F4, together. They should print `key pressed Function12`
     and `key pressed Function34`. Write down which `key down` / `key up` lines come with them:
     `KeyFilter` in `DotApi/Bridge.cs` is written for both possible answers, but only this shows
     which one is true.
   - **Refresh time**: write down the `display done after N ms` values. Nobody knows
     this number yet.
4. In VS Code, **DotPad: Connect Real Dot Pad...** → USB, then show a graph and move
   around with the keys on the device.
5. Do the same with Bluetooth.

Keep the console output and the "DotPad" output channel; they hold everything needed
to fix a problem.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `DllNotFoundException: DotPadSDK-3.0.2.dll` | Visual C++ x64 Redistributable missing, or the DLLs are missing next to the exe (rebuild). |
| `BadImageFormatException` | Process is not 64-bit. Keep `<PlatformTarget>x64</PlatformTarget>`. |
| `No Dot Pad found.` with `--usb` | Driver missing (check Device Manager), bad cable, or device off. Try `--usb COMx` for each port listed. |
| `Connection timed out.` | Another program holds the Dot Pad, or (Bluetooth) it is too far away or needs pairing. |
| `Still scanning...` printed many times | The SDK's own log during a Bluetooth scan. Normal. |
| `warning: lou_setDataPath is deprecated.` | liblouis log. Harmless. |
| Pins lag behind the keys | The bridge keeps only the newest frame while the pins move. If the SDK never reports "display done", it sends anyway after 3 s. |

## Sources

- SDK guide: <https://github.com/dotincorp/dotpad-sdk-guide/tree/main/Windows>
- Developer site: <https://developer.dotincorp.com/en> (Windows SDK 3.0.2, Windows 10 or later)
