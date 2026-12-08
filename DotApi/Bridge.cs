using System.Text;
using System.Text.Json;

namespace DotApi;

// Lets a program in another language use the Dot Pad, e.g. Aaron's VS Code extension (see vscode/sdkOutput.ts).
// One JSON object per line:
//   stdin:  {"type":"graphics","data":"<300 bytes as 600 hex digits>"}  {"type":"text","text":"..."}  {"type":"quit"}
//   stdout: {"type":"ready","device":"COM5"}  {"type":"key","key":"F1"}  {"type":"disconnected"}  {"type":"error","message":"..."}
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
            pad.KeyUp += key => Send(new { type = "key", key = KeyName(key) });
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
