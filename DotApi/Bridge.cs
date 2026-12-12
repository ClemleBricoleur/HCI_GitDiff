using System.Text;
using System.Text.Json;

namespace DotApi;

// Lets a program in another language use the Dot Pad, e.g. the VS Code extension (see src/dotpad/sdkOutput.ts).
// One JSON object per line:
//   stdin:  {"type":"graphics","data":"<300 bytes as 600 hex digits>"}  {"type":"text","text":"..."}  {"type":"quit"}
//   stdout: {"type":"ready","device":"COM5"}  {"type":"key","key":"F1"}  {"type":"disconnected"}  {"type":"error","message":"..."}
//   keys:   F1 to F4, PAN_LEFT, PAN_RIGHT, and the chords SCROLL_UP (F1+F2) and SCROLL_DOWN (F3+F4)
// With --dry-run there is no Dot Pad: the frames and the text are drawn on stderr instead.
public static class Bridge
{
    public abstract record Command;
    public sealed record Graphics(byte[] Data) : Command;
    public sealed record Text(string Value) : Command;
    public sealed record Quit : Command;
    public sealed record Invalid(string Reason) : Command;

    static readonly object outputLock = new(), gate = new();
    static readonly AutoResetEvent wake = new(false);
    static readonly ManualResetEventSlim displayed = new();
    static byte[]? nextGraphics;
    static string? nextText;
    static volatile bool quitting;

    public static int Run(bool ble, string? wanted, bool dryRun)
    {
        using var pad = new DotPad();
        string device = "dry-run";
        if (!dryRun)
        {
            var keys = new KeyFilter();
            pad.KeyDown += keys.Down;
            pad.KeyUp += key => { if (keys.Up(key) is string name) Send(new { type = "key", key = name }); };
            pad.KeyPressed += code =>
            {
                keys.AllReleased();
                if (KeyFilter.Chord(code) is string name) Send(new { type = "key", key = name });
            };
            pad.Message += (code, _) => { if (code == DotDataCode.Disconnected) Send(new { type = "disconnected" }); };
            pad.DisplayDone += displayed.Set;
            string? target = !ble && wanted != null ? wanted
                : DotPad.Scan(ble, ble ? 15 : 3).FirstOrDefault(name => wanted == null || name.Contains(wanted));
            if (target == null || !pad.Connect(ble, target, ble ? 30 : 15))
            {
                Send(new { type = "error", message = target == null ? "No Dot Pad found." : "Connection timed out." });
                return 1;
            }
            device = target;
        }

        var sender = new Thread(() => SendFrames(dryRun ? null : pad));
        sender.Start();
        Send(new { type = "ready", device });

        string? line;
        while (!quitting && (line = Console.In.ReadLine()) != null)
        {
            switch (Parse(line))
            {
                case Graphics g:
                    lock (gate) nextGraphics = g.Data;
                    wake.Set();
                    break;
                case Text t:
                    lock (gate) nextText = t.Value;
                    wake.Set();
                    break;
                case Quit:
                    quitting = true;
                    break;
                case Invalid bad:
                    Send(new { type = "error", message = bad.Reason });
                    break;
            }
        }
        // stdin closing (the extension stopped) counts as quit too
        quitting = true;
        wake.Set();
        sender.Join();
        return 0;
    }

    public static Command Parse(string line)
    {
        try
        {
            using var json = JsonDocument.Parse(line);
            var root = json.RootElement;
            if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("type", out var type))
                return new Invalid("expected an object with a type");
            switch (type.GetString())
            {
                case "graphics":
                    byte[] data = Convert.FromHexString(root.GetProperty("data").GetString() ?? "");
                    return data.Length == DotPad.GraphicBytes ? new Graphics(data)
                        : new Invalid($"a frame is {DotPad.GraphicBytes} bytes, got {data.Length}");
                case "text":
                    return new Text(root.GetProperty("text").GetString() ?? "");
                case "quit":
                    return new Quit();
                default:
                    return new Invalid($"unknown type {type}");
            }
        }
        catch (Exception e) when (e is JsonException or FormatException or KeyNotFoundException or InvalidOperationException)
        {
            return new Invalid(e.Message);
        }
    }

    // Same names as DotPadKey in the extension's src/dotpad/output.ts.
    public static string KeyName(DotPadKey key) => key switch
    {
        DotPadKey.PanningLeft => "PAN_LEFT",
        DotPadKey.PanningRight => "PAN_RIGHT",
        _ => "F" + ((int)key + 1),
    };

    // Only the newest frame and text are kept. The pins take a second or two to move, so frames
    // sent in between are skipped instead of piling up.
    static void SendFrames(DotPad? pad)
    {
        while (true)
        {
            wake.WaitOne();
            byte[]? graphics;
            string? text;
            bool last;
            lock (gate)
            {
                (graphics, text) = (nextGraphics, nextText);
                (nextGraphics, nextText) = (null, null);
                last = quitting;
            }
            if (graphics != null) ShowGraphic(pad, graphics);
            if (text != null) ShowText(pad, text);
            if (last) return;
        }
    }

    static void ShowGraphic(DotPad? pad, byte[] data)
    {
        if (pad == null)
        {
            Console.Error.Write(Draw(data));
            return;
        }
        displayed.Reset();
        if (pad.ShowGraphic(data)) displayed.Wait(TimeSpan.FromSeconds(3));
        else Send(new { type = "error", message = "Could not send the frame." });
    }

    static void ShowText(DotPad? pad, string text)
    {
        byte[]? cells = text.Length == 0 ? [] : DotPad.Translate(text, DotPad.BrailleCells, DotPadLanguage.English, 1);
        if (cells == null)
        {
            Send(new { type = "error", message = $"Could not translate \"{text}\" to braille." });
            return;
        }
        cells = [.. cells.Take(DotPad.BrailleCells)];
        if (pad == null)
        {
            Console.Error.WriteLine($"text: {text}\n{string.Concat(cells.Select(c => (char)(0x2800 + c)))}");
            return;
        }
        displayed.Reset();
        bool sent = cells.Length == 0 ? pad.ClearText() : pad.ShowCells(cells);
        if (sent) displayed.Wait(TimeSpan.FromSeconds(3));
        else Send(new { type = "error", message = "Could not send the text." });
    }

    // The frame as Unicode braille, 30 x 10 characters, one per cell.
    static string Draw(byte[] data)
    {
        var sb = new StringBuilder();
        for (int row = 0; row < 10; row++)
        {
            for (int col = 0; col < 30; col++)
            {
                int cell = data[row * 30 + col], dots = 0;
                for (int bit = 0; bit < 8; bit++)
                {
                    if ((cell >> bit & 1) == 0) continue;
                    int x = bit / 4, y = bit % 4;   // same layout as PackPins
                    dots |= 1 << (y < 3 ? y + 3 * x : 6 + x);
                }
                sb.Append((char)(0x2800 + dots));
            }
            sb.Append('\n');
        }
        return sb.ToString();
    }

    static void Send(object message)
    {
        lock (outputLock) Console.Out.WriteLine(JsonSerializer.Serialize(message));
    }
}

// Decides which key presses the bridge sends. Single keys come from the key up callback, as before.
// Chords (two keys pressed together) are only reported by the key callback (DOT_KEY_CODE), which
// fires once all keys are released: F1+F2 = SCROLL_UP, F3+F4 = SCROLL_DOWN, other chords are ignored.
//
// The header says the key down/up callbacks only detect single keys, but not what they do during a
// chord. Both cases are covered, untested on a real Dot Pad:
//  - they report each key of the chord: a key that went down while another one was held is part of a
//    chord, so its key up is not sent as a single key as well (unless it comes much later);
//  - they stop reporting: a key whose key up never comes is forgotten once the key callback says
//    everything was released, so it can't turn every later key into a "chord".
public sealed class KeyFilter(Func<long>? clock = null)
{
    // A key up this long after its chord formed is a new press, not the end of the chord.
    public const long ChordMs = 2000;

    readonly Func<long> now = clock ?? (() => Environment.TickCount64);
    readonly object gate = new();
    readonly HashSet<DotPadKey> held = [];
    readonly Dictionary<DotPadKey, long> chorded = [];

    public void Down(DotPadKey key)
    {
        lock (gate)
        {
            if (held.Count > 0)
            {
                foreach (var k in held.Append(key)) chorded[k] = now();
            }
            held.Add(key);
        }
    }

    // The name to send for a released key, or null when it was part of a chord.
    public string? Up(DotPadKey key)
    {
        lock (gate)
        {
            held.Remove(key);
            bool inChord = chorded.Remove(key, out long since) && now() - since < ChordMs;
            return inChord ? null : Bridge.KeyName(key);
        }
    }

    // The key callback fired: no key is held anymore.
    public void AllReleased()
    {
        lock (gate) held.Clear();
    }

    // The name to send for a key code from the key callback: only chords, single keys come through Up.
    public static string? Chord(DotKeyCode code) => code switch
    {
        DotKeyCode.Function12 => "SCROLL_UP",
        DotKeyCode.Function34 => "SCROLL_DOWN",
        _ => null,
    };
}
