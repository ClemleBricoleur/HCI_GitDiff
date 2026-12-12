using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace DotApi;

// Everything that can be checked without a Dot Pad. Uses the real DLL and header.
static class Check
{
    static int failures;

    public static int Run()
    {
        string header = File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "DotSDKAPI.h"));

        var imports = typeof(DotPadSdk).GetMethods(BindingFlags.Public | BindingFlags.Static)
            .Where(m => m.GetCustomAttribute<DllImportAttribute>() != null).ToList();
        var inHeader = Regex.Matches(header, @"DOTPADSDK_API\s+\w+\s+(DOT_PAD_\w+)\(").Select(m => m.Groups[1].Value).ToHashSet();
        var declared = imports.Select(m => m.Name).ToHashSet();
        That("every function in the header is declared", inHeader.SetEquals(declared),
            string.Join(" ", inHeader.Except(declared).Concat(declared.Except(inHeader))));

        var missing = new List<string>();
        foreach (var method in imports)
        {
            try { Marshal.Prelink(method); }
            catch (Exception e) when (e is EntryPointNotFoundException or DllNotFoundException) { missing.Add(method.Name); }
        }
        That($"all {imports.Count} functions exist in the DLL", imports.Count > 0 && missing.Count == 0, string.Join(" ", missing));

        EnumMatches<DotDataCode>(header, "DOT_DATA_CODE_");
        EnumMatches<DotKeyCode>(header, "DOT_KEY_CODE_");
        EnumMatches<DotPadKey>(header, "DOT_PAD_KEY_");
        EnumMatches<DotPadLanguage>(header, "DOT_PAD_LANGUAGE_");

        Pin(0, 0, 0, 0x01);        // left column, top to bottom = bits 0 to 3
        Pin(3, 0, 0, 0x08);
        Pin(0, 1, 0, 0x10);        // right column = bits 4 to 7
        Pin(3, 1, 0, 0x80);
        Pin(0, 2, 1, 0x01);        // next cell on the right
        Pin(4, 0, 30, 0x01);       // next row of cells
        Pin(39, 59, 299, 0x80);    // last pin

        That("wrong pin array size is rejected", Throws<ArgumentException>(() => DotPad.PackPins(new bool[10, 10])));

        // a = dot 1, b = dots 1 2, c = dots 1 4, padded with zeros up to 20 cells
        byte[]? cells = DotPad.Translate("abc", DotPad.BrailleCells, DotPadLanguage.English, 1);
        That("translate works without a device", cells != null && cells.Length == 20
            && cells[0] == 0x01 && cells[1] == 0x03 && cells[2] == 0x09 && cells.Skip(3).All(b => b == 0),
            cells == null ? "null" : Convert.ToHexString(cells));

        That("no device is connected", DotPadSdk.DOT_PAD_GET_CONNECTED_DEVICE_COUNT() == 0);

        using var pad = new DotPad();
        That("sending without a connection returns false", !pad.IsConnected
            && !pad.ShowPins(new bool[DotPad.PinHeight, DotPad.PinWidth]) && !pad.ShowCells(new byte[20])
            && !pad.ShowText("x", DotPadLanguage.English, 1) && !pad.ClearPins() && !pad.ClearText() && !pad.Vibrate(100, 100, 1));
        That("vibrate only takes 1 to 5 pulses", Throws<ArgumentOutOfRangeException>(() => pad.Vibrate(100, 100, 0))
            && Throws<ArgumentOutOfRangeException>(() => pad.Vibrate(100, 100, 6)));
        That("a frame must be 300 bytes", !pad.ShowGraphic(new byte[300]) && Throws<ArgumentException>(() => pad.ShowGraphic(new byte[299])));

        BridgeMessages();
        KeyChords();
        BridgeRunsWithoutDevice();
        return failures;
    }

    static void KeyChords()
    {
        long time = 0;
        var keys = new KeyFilter(() => time);
        string? Press(DotPadKey key) { keys.Down(key); return keys.Up(key); }

        That("a single key is sent on key up", Press(DotPadKey.Function1) == "F1");
        That("a key up without key down is still sent", keys.Up(DotPadKey.Function2) == "F2");

        keys.Down(DotPadKey.Function1);
        keys.Down(DotPadKey.Function2);
        That("the keys of a chord are not sent one by one",
            keys.Up(DotPadKey.Function2) == null && keys.Up(DotPadKey.Function1) == null);
        That("after a chord, single keys work again", Press(DotPadKey.Function1) == "F1");

        keys.Down(DotPadKey.Function3);
        keys.Down(DotPadKey.Function4);
        keys.AllReleased();   // the key callback can come before the key ups
        That("a chord's key ups after the key callback are not sent either",
            keys.Up(DotPadKey.Function3) == null && keys.Up(DotPadKey.Function4) == null);

        keys.Down(DotPadKey.Function1);   // its key up never comes
        keys.AllReleased();
        That("a key without key up doesn't block the next keys", Press(DotPadKey.Function3) == "F3");

        keys.Down(DotPadKey.Function1);
        keys.Down(DotPadKey.Function2);
        time += KeyFilter.ChordMs;        // their key ups never came
        keys.AllReleased();
        That("a chord is forgotten after a while", Press(DotPadKey.Function1) == "F1" && Press(DotPadKey.Function2) == "F2");

        That("F1+F2 and F3+F4 scroll, other chords and single keys are ignored",
            KeyFilter.Chord(DotKeyCode.Function12) == "SCROLL_UP" && KeyFilter.Chord(DotKeyCode.Function34) == "SCROLL_DOWN"
            && KeyFilter.Chord(DotKeyCode.Function23) == null && KeyFilter.Chord(DotKeyCode.Function1) == null
            && KeyFilter.Chord(DotKeyCode.PanningLeft) == null);
    }

    static void BridgeMessages()
    {
        string frame = new string('0', 598) + "fF";
        That("bridge reads a frame", Bridge.Parse($$"""{"type":"graphics","data":"{{frame}}"}""") is Bridge.Graphics g
            && g.Data.Length == 300 && g.Data[299] == 0xFF && g.Data.Take(299).All(b => b == 0));
        That("bridge reads text", Bridge.Parse("""{"type":"text","text":"main: fix"}""") is Bridge.Text { Value: "main: fix" });
        That("bridge reads quit", Bridge.Parse("""{"type":"quit"}""") is Bridge.Quit);
        string[] bad =
        [
            "not json", "[]", """{"text":"no type"}""", """{"type":"dance"}""", """{"type":"text"}""",
            """{"type":"graphics","data":"00"}""", $$"""{"type":"graphics","data":"{{new string('Z', 600)}}"}""",
        ];
        That("bridge rejects bad lines", bad.All(line => Bridge.Parse(line) is Bridge.Invalid));
        That("key names match the VS Code extension", string.Join(" ", Enum.GetValues<DotPadKey>().Select(Bridge.KeyName))
            == "F1 F2 F3 F4 PAN_LEFT PAN_RIGHT");
    }

    // Starts this program as a bridge without a Dot Pad and talks to it through stdin/stdout, like the extension does.
    static void BridgeRunsWithoutDevice()
    {
        var start = new System.Diagnostics.ProcessStartInfo(Environment.ProcessPath!, "--bridge --dry-run")
        {
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
        };
        using var bridge = System.Diagnostics.Process.Start(start)!;
        var stderr = bridge.StandardError.ReadToEndAsync();
        string? ready = bridge.StandardOutput.ReadLine();
        bridge.StandardInput.WriteLine($$"""{"type":"graphics","data":"01{{new string('0', 598)}}"}""");
        bridge.StandardInput.WriteLine("""{"type":"text","text":"abc"}""");
        bridge.StandardInput.WriteLine("oops");
        bridge.StandardInput.WriteLine("""{"type":"quit"}""");
        string? error = bridge.StandardOutput.ReadLine();
        bool exited = bridge.WaitForExit(10_000);
        string drawn = exited ? stderr.Result : "";

        That("bridge says ready first", ready == """{"type":"ready","device":"dry-run"}""", ready ?? "nothing");
        That("bridge answers a bad line with an error", error?.StartsWith("""{"type":"error","message":""") == true, error ?? "nothing");
        That("bridge stops on quit", exited && bridge.ExitCode == 0);
        // The frame has only the top left pin up, the text is "abc" in braille.
        That("bridge draws the frame and the text", drawn.Contains('⠁') && drawn.Contains("abc") && drawn.Contains("⠁⠃⠉"));
    }

    static void Pin(int row, int column, int index, byte expected)
    {
        var pins = new bool[DotPad.PinHeight, DotPad.PinWidth];
        pins[row, column] = true;
        byte[] data = DotPad.PackPins(pins);
        bool ok = data.Length == 300 && data[index] == expected && data.Where((_, i) => i != index).All(b => b == 0);
        That($"pin row {row} column {column} is byte {index} = 0x{expected:X2}", ok);
    }

    // The values come from the order in the header, so a wrong order would give the wrong key or message.
    static void EnumMatches<T>(string header, string prefix) where T : struct, Enum
    {
        var inHeader = Regex.Matches(header, prefix + @"(\w+)").Select(m => m.Groups[1].Value.Replace("_", "").ToUpperInvariant()).Distinct();
        var inCode = Enum.GetNames<T>().Select(n => n.ToUpperInvariant());
        That($"{typeof(T).Name} has the same order as the header", inHeader.SequenceEqual(inCode));
    }

    static bool Throws<T>(Action action) where T : Exception
    {
        try { action(); return false; }
        catch (T) { return true; }
    }

    static void That(string name, bool ok, string detail = "")
    {
        Console.WriteLine($"{(ok ? "ok  " : "FAIL")} {name} {detail}");
        if (!ok) failures++;
    }
}
