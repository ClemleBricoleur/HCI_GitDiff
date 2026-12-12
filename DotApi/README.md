# Dot API

C# wrapper for the Dot Pad Windows SDK 3.0.2 in `../dotpadSDK/x64`, plus a small tool to try
it. `DotPadSdk.cs` has all 28 functions from `DotSDKAPI.h`. `DotPad.cs` is the easier version
to use from other code.

Needs Windows 64-bit, the .NET 10 SDK and the Visual C++ x64 Redistributable.

## Run

From this folder:

```powershell
dotnet run -- --check                 # everything that works without a Dot Pad
dotnet run -- --scan                  # list the Dot Pads it can find
dotnet run -- --probe --usb           # try each function on a real Dot Pad
dotnet run -- --probe --usb COM5      # same, on that port
dotnet run -- --probe --ble           # same over Bluetooth
```

`--probe` prints the device info, draws a frame and a diagonal, writes "Dot API test" on the
braille line, vibrates, and then prints every key you press. It also prints how long each
display update took.

## Use it from the VS Code extension

The extension is TypeScript, so it can't call this C# code directly. `--bridge` runs this
program as a helper: the extension starts it and they talk through stdin/stdout, one JSON
object per line.

```powershell
dotnet run -- --bridge --usb          # or --usb COM5, --ble, --ble 1A2B
dotnet run -- --bridge --dry-run      # no Dot Pad, frames and text are drawn on stderr
```

| Direction | Line |
| --- | --- |
| extension to bridge | `{"type":"graphics","data":"<600 hex digits>"}` (the 300 bytes from `toDisplayBytes()`) |
| extension to bridge | `{"type":"text","text":"main: fix login"}` (translated to braille, first 20 cells) |
| extension to bridge | `{"type":"quit"}` |
| bridge to extension | `{"type":"ready","device":"COM5"}`, `{"type":"key","key":"F1"}`, `{"type":"disconnected"}`, `{"type":"error","message":"..."}` |

Key names are the same as `DotPadKey` in the extension: `F1` to `F4`, `PAN_LEFT`, `PAN_RIGHT`, and
two chords (keys pressed together): `SCROLL_UP` for F1+F2 and `SCROLL_DOWN` for F3+F4. Single keys come
from the key up callback, chords from the key callback, and `KeyFilter` (in `Bridge.cs`) keeps a chord
from also being sent as its two single keys. If frames come faster than the pins can move, only the
newest one is sent.

The extension side is `src/dotpad/sdkOutput.ts`. It implements the same `DotPadOutput`
interface as the emulator. In VS Code, **DotPad: Connect Real Dot Pad...** starts the bridge,
see "Use the real Dot Pad" in the main README.

For the `.vsix`, `npm run build:dotapi` (from the repository root) publishes this program as one
self-contained `DotApi.exe` (.NET included, compressed) with the SDK files next to it, in
`dist/dotapi`. The extension uses that copy first, then `bin/Debug/net10.0-windows/DotApi.exe`.

## Use it from code

```csharp
using var pad = new DotPad();
pad.KeyUp += key => Console.WriteLine(key);

string port = DotPad.Scan(false, 3)[0];
if (pad.Connect(false, port, 15))
{
    pad.ShowPins(new bool[DotPad.PinHeight, DotPad.PinWidth]);
    pad.ShowText("hello", DotPadLanguage.English, 1);
    pad.Vibrate(100, 100, 1);
}
```

## Notes on the API

The newest guide is [3.0.2](https://github.com/dotincorp/dotpad-sdk-guide/tree/main/Windows/3.0.2).
The 3.0.0 PDF in the sample code repo doesn't have the key down/up callbacks, the vibrator or
`DOT_PAD_TRANSLATE_TEXT`.

- **Connecting:** the guide says the connect functions return a handle, but in the 3.0.2 header
  they return `void`. It's connected once the `CONNECTED` message arrives, then you get the
  handle with `DOT_PAD_GET_CONNECTED_DEVICE_HANDLE`.
- **Keys:** `DOT_PAD_REGISTER_KEY_CALLBACK` fires on release and also reports combinations.
  The key down/up callbacks fire right away but only for single keys.
- **Graphic data:** 300 bytes, one per cell of 2 x 4 pins. The guide doesn't say which bit is
  which pin. `PackPins` uses the same order as `PinCanvas.toDisplayBytes` in the extension
  (`src/dotpad/pinCanvas.ts`). `--probe` draws a diagonal to check it.
- **Braille line:** `DOT_PAD_TRANSLATE_TEXT` doesn't need a device. English grade 1 "abc" gives
  `01 03 09` (bit 0 = dot 1), zero padded to a multiple of the cell count.
- **Vibrator:** 1 to 5 pulses.
- **Japanese:** the only language that needs internet for translation.
- **Callbacks:** they run on an SDK thread (the comment in the sample code says this), so don't
  touch UI from them directly. Keep a reference to the delegates, the SDK only stores the pointer.

## Not tested yet

None of this has run on a real Dot Pad. `--check` only proves the functions exist in the DLL,
the names and enums match the header, translation works, and the bridge works in `--dry-run`.
Connecting, pins, keys, vibration and the refresh time still need `--probe` with the device.

I also ran `sdkOutput.ts` with the extension's own renderer and the demo graph against
`--bridge --dry-run`: the frame the bridge drew matched the extension's canvas pin for pin.
In VS Code, connect (dry run), disconnect, and a failed connection to a missing COM port all
start and stop the bridge as they should. Keys can only be tried on the device.
