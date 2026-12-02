using System.Runtime.InteropServices;

namespace DotApi;

// One Dot Pad. The SDK keeps only one callback of each kind, so make one of these per program.
// All the events fire on an SDK thread, not on the caller's thread.
public sealed class DotPad : IDisposable
{
    public const int PinWidth = 60, PinHeight = 40, BrailleCells = 20, GraphicBytes = 300;
    const int CellsWide = 30;

    // The SDK only holds raw pointers to callbacks, so the GC must not collect them.
    static readonly List<Delegate> alive = [];
    static readonly DotPadSdk.DisplayedTextCb ignoreText = (_, _, _) => { };
    static readonly ManualResetEventSlim translateDone = new();
    static readonly object translateLock = new();
    static byte[]? translated;
    static readonly DotPadSdk.TranslatedCb onTranslated = (data, size) =>
    {
        var cells = new byte[(int)size];
        Marshal.Copy(data, cells, 0, cells.Length);
        translated = cells;
        translateDone.Set();
    };

    readonly ManualResetEventSlim connected = new();
    IntPtr handle;

    public event Action<DotDataCode, string>? Message;
    public event Action<DotKeyCode>? KeyPressed;   // on release, also reports combinations
    public event Action<DotPadKey>? KeyDown;       // single keys only
    public event Action<DotPadKey>? KeyUp;         // single keys only
    public event Action? DisplayDone;

    public DotPad()
    {
        DotPadSdk.DOT_PAD_REGISTER_MESSAGE_CALLBACK(Keep<DotPadSdk.MessageCb>((_, code, message) =>
        {
            if (code == DotDataCode.Connected) connected.Set();
            if (code == DotDataCode.Disconnected)
            {
                connected.Reset();
                handle = IntPtr.Zero;
            }
            Message?.Invoke(code, Marshal.PtrToStringUTF8(message) ?? "");
        }));
        DotPadSdk.DOT_PAD_REGISTER_KEY_CALLBACK(Keep<DotPadSdk.KeyCb>((_, key, _) => KeyPressed?.Invoke(key)));
        DotPadSdk.DOT_PAD_REGISTER_KEY_DOWN_CALLBACK(Keep<DotPadSdk.SingleKeyCb>((_, key, _) => KeyDown?.Invoke(key)));
        DotPadSdk.DOT_PAD_REGISTER_KEY_UP_CALLBACK(Keep<DotPadSdk.SingleKeyCb>((_, key, _) => KeyUp?.Invoke(key)));
        DotPadSdk.DOT_PAD_REGISTER_DISPLAY_CALLBACK(Keep<DotPadSdk.DisplayCb>(_ => DisplayDone?.Invoke()));
    }

    public bool IsConnected => handle != IntPtr.Zero;

    // Names of the Dot Pads found: COM ports for USB, DotPad320... for Bluetooth.
    public static List<string> Scan(bool ble, int seconds)
    {
        var found = new List<string>();
        var callback = Keep<DotPadSdk.NameCb>(name =>
        {
            lock (found)
                if (!found.Contains(name)) found.Add(name);
        });
        if (ble) DotPadSdk.DOT_PAD_BLE_SCAN(callback);
        else DotPadSdk.DOT_PAD_USB_SCAN(callback);
        Thread.Sleep(seconds * 1000);
        if (ble) DotPadSdk.DOT_PAD_BLE_SCAN_STOP();
        lock (found) return [.. found];
    }

    // The connect functions return nothing, it's only connected once the CONNECTED message arrives.
    public bool Connect(bool ble, string target, int seconds)
    {
        if (ble) DotPadSdk.DOT_PAD_CONNECT_BLE(target);
        else DotPadSdk.DOT_PAD_CONNECT_SERIAL(target);
        if (!connected.Wait(TimeSpan.FromSeconds(seconds))) return false;
        return DotPadSdk.DOT_PAD_GET_CONNECTED_DEVICE_HANDLE(0, out handle);
    }

    public (int Width, int Height, int Braille)? DisplayInfo() =>
        IsConnected && DotPadSdk.DOT_PAD_GET_DISPLAY_INFO(handle, out int w, out int h, out int b) ? (w, h, b) : null;

    // The answers come back through the Message event.
    public bool AskDeviceInfo() => IsConnected
        && DotPadSdk.DOT_PAD_GET_DEVICE_NAME(handle)
        && DotPadSdk.DOT_PAD_GET_FW_VERSION(handle)
        && DotPadSdk.DOT_PAD_GET_HW_VERSION(handle);

    public bool ShowPins(bool[,] pins) => ShowGraphic(PackPins(pins));

    // 300 bytes in the format PackPins makes, e.g. a frame from the VS Code extension.
    public bool ShowGraphic(byte[] data)
    {
        if (data.Length != GraphicBytes) throw new ArgumentException($"a frame is {GraphicBytes} bytes", nameof(data));
        return IsConnected && DotPadSdk.DOT_PAD_DISPLAY_DATA(data, data.Length, handle);
    }

    public bool ClearPins() => IsConnected && DotPadSdk.DOT_PAD_RESET_DISPLAY(handle);

    // Translates the text with the SDK. Longer than 20 cells gets cut, use Translate to page through it.
    public bool ShowText(string text, DotPadLanguage language, int grade) =>
        IsConnected && DotPadSdk.DOT_PAD_BRAILLE_DISPLAY(text, (int)language, grade, grade, handle, ignoreText);

    public bool ShowCells(byte[] cells) =>
        IsConnected && DotPadSdk.DOT_PAD_BRAILLE_DISPLAY_DATA(cells, (nuint)cells.Length, handle);

    public bool ClearText() => IsConnected && DotPadSdk.DOT_PAD_RESET_BRAILLE_DISPLAY(handle);

    public bool Vibrate(int onMs, int offMs, int pulses)
    {
        ArgumentOutOfRangeException.ThrowIfLessThan(pulses, 1);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(pulses, 5);
        return IsConnected && DotPadSdk.DOT_PAD_REQUEST_VIBRATOR(handle, onMs, offMs, pulses);
    }

    public void Dispose()
    {
        if (IsConnected) DotPadSdk.DOT_PAD_DISCONNECT(handle);
        handle = IntPtr.Zero;
    }

    // Each byte is one cell of 2 x 4 pins. The guide doesn't describe the bit order, this one still has to be
    // confirmed on a real Dot Pad: `--probe` draws a pattern for that.
    public static byte[] PackPins(bool[,] pins)
    {
        if (pins.GetLength(0) != PinHeight || pins.GetLength(1) != PinWidth)
            throw new ArgumentException($"pins must be {PinHeight} rows by {PinWidth} columns", nameof(pins));
        var data = new byte[GraphicBytes];
        for (int y = 0; y < PinHeight; y++)
            for (int x = 0; x < PinWidth; x++)
                if (pins[y, x]) data[y / 4 * CellsWide + x / 2] |= (byte)(1 << (x % 2 * 4 + y % 4));
        return data;
    }

    // Text to braille cells, no device needed. Padded with zeros to a multiple of cellCount. Null if it failed.
    public static byte[]? Translate(string text, int cellCount, DotPadLanguage language, int grade)
    {
        lock (translateLock)
        {
            DotPadSdk.DOT_PAD_SET_LANGUAGE((int)language, grade);
            translated = null;
            translateDone.Reset();
            if (!DotPadSdk.DOT_PAD_TRANSLATE_TEXT(text, cellCount, onTranslated)) return null;
            translateDone.Wait(TimeSpan.FromSeconds(5));
            return translated;
        }
    }

    static T Keep<T>(T callback) where T : Delegate
    {
        lock (alive) alive.Add(callback);
        return callback;
    }
}
