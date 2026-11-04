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
  which pin. `PackPins` uses the same order as HunkBrowser. `--probe` draws a diagonal to check it.
- **Braille line:** `DOT_PAD_TRANSLATE_TEXT` doesn't need a device. English grade 1 "abc" gives
  `01 03 09` (bit 0 = dot 1), zero padded to a multiple of the cell count.
- **Vibrator:** 1 to 5 pulses.
- **Japanese:** the only language that needs internet for translation.
- **Callbacks:** they run on an SDK thread (the comment in the sample code says this), so don't
  touch UI from them directly. Keep a reference to the delegates, the SDK only stores the pointer.

## Not tested yet

None of this has run on a real Dot Pad. `--check` only proves the functions exist in the DLL,
the names and enums match the header, and translation works. Connecting, pins, keys, vibration
and the refresh time still need `--probe` with the device.
