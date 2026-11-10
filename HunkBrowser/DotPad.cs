using System.Collections.Concurrent;
using System.Runtime.InteropServices;

static class Sdk
{
    const string Dll = "DotPadSDK-3.0.2.dll";

    public delegate void NameCb([MarshalAs(UnmanagedType.LPWStr)] string name);
    public delegate void MessageCb(IntPtr dev, int code, IntPtr message);
    public delegate void DisplayCb(IntPtr dev);
    public delegate void KeyCb(IntPtr dev, int key, IntPtr detail);

    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_MESSAGE_CALLBACK(MessageCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_DISPLAY_CALLBACK(DisplayCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_KEY_UP_CALLBACK(KeyCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_KEY_CALLBACK(KeyCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_USB_SCAN(NameCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_BLE_SCAN(NameCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_BLE_SCAN_STOP();
    [DllImport(Dll, CharSet = CharSet.Unicode)] public static extern void DOT_PAD_CONNECT_SERIAL(string port);
    [DllImport(Dll, CharSet = CharSet.Unicode)] public static extern void DOT_PAD_CONNECT_BLE(string name);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_DISCONNECT(IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_CONNECTED_DEVICE_HANDLE(int index, out IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_DISPLAY_INFO(IntPtr dev, out int width, out int height, out int braille);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_DISPLAY_DATA(byte[] data, int len, IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_BRAILLE_DISPLAY_DATA(byte[] data, nuint size, IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_REQUEST_VIBRATOR(IntPtr dev, int onMs, int offMs, int repeat);
}

sealed class DotPadDevice
{
    static readonly string[] Codes = ["CONNECTED", "DISCONNECTED", "BOARD_INFO", "BLE_MAC_ADDRESS", "DEVICE_NAME", "FW_VERSION", "HW_VERSION",
        "LINE_ACK", "LINE_NON_ACK", "LINE_COMPLETE", "COMMAND_ERROR", "COMMAND_NONE"];
    const string BrailleAscii = " A1B'K2L@CIF/MSP\"E3H9O6R^DJG>NTQ,*5<-U8V.%[$+X!&;:4\\0Z7(_?W]#Y)=";
    static readonly List<Delegate> alive = [];

    readonly BlockingCollection<Action> queue;
    readonly ManualResetEventSlim connected = new();
    readonly System.Threading.Timer timeout;
    IntPtr handle;
    bool busy;
    byte[]? graphic, text, sentGraphic = [], sentText = [];
    DateTime sentAt;

    public DotPadDevice(BlockingCollection<Action> queue, Action<Key> onKey)
    {
        this.queue = queue;
        timeout = new(_ => queue.Add(Done));
        Sdk.DOT_PAD_REGISTER_MESSAGE_CALLBACK(Keep<Sdk.MessageCb>((dev, code, msg) =>
        {
            Log($"message {(code < Codes.Length ? Codes[code] : code)} {Marshal.PtrToStringUTF8(msg)}");
            if (code == 0) connected.Set();
        }));
        Sdk.DOT_PAD_REGISTER_DISPLAY_CALLBACK(Keep<Sdk.DisplayCb>(dev =>
        {
            Log($"display done after {(DateTime.Now - sentAt).TotalMilliseconds:0} ms");
            queue.Add(Done);
        }));
        Sdk.DOT_PAD_REGISTER_KEY_UP_CALLBACK(Keep<Sdk.KeyCb>((dev, key, bits) =>
        {
            if (key is >= 0 and <= (int)Key.Next) queue.Add(() => onKey((Key)key));
            else Log($"unknown key-up code {key}");
        }));
        Sdk.DOT_PAD_REGISTER_KEY_CALLBACK(Keep<Sdk.KeyCb>((dev, code, msg) => Log($"legacy key code {code} {Marshal.PtrToStringUTF8(msg)}")));
    }

    static T Keep<T>(T d) where T : Delegate { alive.Add(d); return d; }

    static void Log(string s) => Console.WriteLine($"[dotpad] {s}");

    public static string? Scan(bool ble, Func<string, bool> accept, int seconds)
    {
        var found = new BlockingCollection<string>();
        var cb = Keep<Sdk.NameCb>(name => { Log($"found {name}"); found.Add(name); });
        if (ble) Sdk.DOT_PAD_BLE_SCAN(cb); else Sdk.DOT_PAD_USB_SCAN(cb);
        var end = DateTime.Now.AddSeconds(seconds);
        string? result = null;
        while (result == null && found.TryTake(out var name, Math.Max(0, (int)(end - DateTime.Now).TotalMilliseconds)))
            if (accept(name)) result = name;
        if (ble) Sdk.DOT_PAD_BLE_SCAN_STOP();
        return result;
    }

    public bool Connect(bool ble, string target, int seconds)
    {
        Log($"connecting to {target}");
        if (ble) Sdk.DOT_PAD_CONNECT_BLE(target); else Sdk.DOT_PAD_CONNECT_SERIAL(target);
        if (!connected.Wait(TimeSpan.FromSeconds(seconds)) || !Sdk.DOT_PAD_GET_CONNECTED_DEVICE_HANDLE(0, out handle)) return false;
        Sdk.DOT_PAD_GET_DISPLAY_INFO(handle, out int w, out int h, out int b);
        Log($"connected, display info: width {w}, height {h}, braille {b}");
        return true;
    }

    public void Show(byte[] graphicData, byte[] textCells)
    {
        (graphic, text) = (graphicData, textCells);
        if (!busy) Flush();
    }

    void Done()
    {
        timeout.Change(Timeout.Infinite, Timeout.Infinite);
        busy = false;
        Flush();
    }

    void Flush()
    {
        bool t = text != null && !text.SequenceEqual(sentText!), g = graphic != null && !graphic.SequenceEqual(sentGraphic!);
        if (t && !Sdk.DOT_PAD_BRAILLE_DISPLAY_DATA(text!, (nuint)text!.Length, handle)) Log("BRAILLE_DISPLAY_DATA returned false");
        if (g && !Sdk.DOT_PAD_DISPLAY_DATA(graphic!, graphic!.Length, handle)) Log("DISPLAY_DATA returned false");
        if (t) sentText = text;
        if (g) sentGraphic = graphic;
        graphic = text = null;
        if (!t && !g) return;
        busy = true;
        sentAt = DateTime.Now;
        timeout.Change(3000, Timeout.Infinite);
    }

    public void Vibrate()
    {
        if (!Sdk.DOT_PAD_REQUEST_VIBRATOR(handle, 100, 100, 1)) Log("REQUEST_VIBRATOR returned false");
    }

    public static void Close() => Sdk.DOT_PAD_DISCONNECT(IntPtr.Zero);

    public static byte[] PackGraphic(bool[,] pins)
    {
        var data = new byte[300];
        for (int y = 0; y < 40; y++)
            for (int x = 0; x < 60; x++)
                if (pins[y, x]) data[y / 4 * 30 + x / 2] |= (byte)(1 << (x % 2 * 4 + y % 4));
        return data;
    }

    public static byte Cell(char c)
    {
        int dots = BrailleAscii.IndexOf(c is >= '`' and <= '~' ? (char)(c - 32) : c);
        return (byte)(dots < 0 ? BrailleAscii.IndexOf('?') : dots | (c is >= '@' and <= '_' ? 0x40 : 0));
    }

    public static byte[] TextCells(string s) => [.. s.PadRight(20)[..20].Select(Cell)];

    // 3x6 glyphs, one octal digit per pin row, 4 = left pin
    const string FontChars = "0123456789-+, ";
    static readonly string[] Font = ["755557", "262227", "711747", "713117", "555711", "747117", "747557", "711222",
        "757557", "755717", "000700", "002720", "000024", "000000"];

    public static void Write(bool[,] pins, string s, int x, int y, int width, bool braille)
    {
        for (int k = 0; k < Math.Min(s.Length, braille ? width / 2 : (width + 1) / 4); k++)
        {
            int g = FontChars.IndexOf(s[k]);
            if (braille)
                for (int b = 0; b < 8; b++)
                    pins[y + (b < 6 ? b % 3 : 3), x + 2 * k + (b < 6 ? b / 3 : b - 6)] = ((Cell(s[k]) >> b) & 1) == 1;
            else if (g >= 0)
                for (int b = 0; b < 18; b++)
                    pins[y + b / 3, x + 4 * k + b % 3] = (((Font[g][b / 3] - '0') >> (2 - b % 3)) & 1) == 1;
        }
    }
}
