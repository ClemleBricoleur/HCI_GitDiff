using System.Runtime.InteropServices;

namespace DotApi;

// Same names and same order as dotpadSDK/x64/DotSDKAPI.h (SDK 3.0.2). `--check` compares them.
public enum DotDataCode
{
    Connected, Disconnected, BoardInfo, BleMacAddress, DeviceName, DeviceFwVersion, DeviceHwVersion,
    ResponseDisplayLineAck, ResponseDisplayLineNonAck, ResponseDisplayLineComplete, CommandError, CommandNone,
}

public enum DotKeyCode
{
    Function1, Function2, Function3, Function4, Function12, Function13, Function14, Function23, Function24, Function34,
    Else, PanningAll, PanningLeft, PanningRight, Lpf1, Rpf4,
}

public enum DotPadKey { Function1, Function2, Function3, Function4, PanningLeft, PanningRight }

public enum DotPadLanguage
{
    None, Arabic, ChineseTraditional, ChineseSimplified, Dutch, English, French, German, Italian, Japanese, Korean,
    Russian, Spanish, Vietnamese, Bulgarian, Portuguese, Czech, Polish, Norwegian, Kazakh, Danish, Greek, Swedish,
    Finnish, Thai, Uzbek,
}

public static class DotPadSdk
{
    const string Dll = "DotPadSDK-3.0.2.dll";

    public delegate void NameCb([MarshalAs(UnmanagedType.LPWStr)] string name);
    public delegate void MessageCb(IntPtr dev, DotDataCode code, IntPtr message);
    public delegate void KeyCb(IntPtr dev, DotKeyCode key, IntPtr message);
    public delegate void SingleKeyCb(IntPtr dev, DotPadKey key, IntPtr dotKeyBinary);
    public delegate void DisplayCb(IntPtr dev);
    public delegate void DisplayedTextCb(IntPtr dev, IntPtr data, nuint size);
    public delegate void TranslatedCb(IntPtr data, nuint size);

    // Connection
    [DllImport(Dll, CharSet = CharSet.Unicode)] public static extern void DOT_PAD_CONNECT_BLE(string deviceName);
    [DllImport(Dll, CharSet = CharSet.Unicode)] public static extern void DOT_PAD_CONNECT_SERIAL(string portName);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_DISCONNECT(IntPtr dev);
    [DllImport(Dll)] public static extern int DOT_PAD_GET_CONNECTED_DEVICE_COUNT();
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_CONNECTED_DEVICE_HANDLE(int index, out IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_DEVICE_NAME(IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_FW_VERSION(IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_HW_VERSION(IntPtr dev);

    // Scan
    [DllImport(Dll)] public static extern void DOT_PAD_BLE_SCAN(NameCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_BLE_SCAN_STOP();
    [DllImport(Dll)] public static extern void DOT_PAD_USB_SCAN(NameCb cb);

    // Graphic area
    [DllImport(Dll, CharSet = CharSet.Ansi)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_DISPLAY_FILE(string displayFile, IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_DISPLAY_DATA(byte[] data, int len, IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_RESET_DISPLAY(IntPtr dev);

    // Braille line
    [DllImport(Dll, CharSet = CharSet.Unicode)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_BRAILLE_DISPLAY(string text, int language, int grade, int englishGradeIfKorean, IntPtr dev, DisplayedTextCb callback);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_BRAILLE_DISPLAY_DATA(byte[] data, nuint size, IntPtr dev);
    [DllImport(Dll, CharSet = CharSet.Ansi)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_BRAILLE_ASCII_DISPLAY(string brailleAscii, IntPtr dev);
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_RESET_BRAILLE_DISPLAY(IntPtr dev);

    // Translation, doesn't need a device
    [DllImport(Dll, CharSet = CharSet.Unicode)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_TRANSLATE_TEXT(string text, int cellCount, TranslatedCb callback);

    // Settings
    [DllImport(Dll)] public static extern void DOT_PAD_SET_LANGUAGE(int language, int grade);
    [DllImport(Dll)] public static extern void DOT_PAD_SET_ENGLISH_GRADE_IF_KOREAN(int grade);

    // Info
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_GET_DISPLAY_INFO(IntPtr dev, out int width, out int height, out int braille);

    // Callbacks
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_KEY_CALLBACK(KeyCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_MESSAGE_CALLBACK(MessageCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_DISPLAY_CALLBACK(DisplayCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_KEY_DOWN_CALLBACK(SingleKeyCb cb);
    [DllImport(Dll)] public static extern void DOT_PAD_REGISTER_KEY_UP_CALLBACK(SingleKeyCb cb);

    // Vibrator
    [DllImport(Dll)] [return: MarshalAs(UnmanagedType.I1)] public static extern bool DOT_PAD_REQUEST_VIBRATOR(IntPtr dev, int onMs, int offMs, int repeatCount);
}
