using System.Collections.Concurrent;
using System.Text;

Console.OutputEncoding = Encoding.UTF8;
string json = Path.GetFullPath(args.FirstOrDefault(a => a.EndsWith(".json")) ?? Path.Combine(AppContext.BaseDirectory, "sample_diff.json"));
Environment.CurrentDirectory = AppContext.BaseDirectory;
string? usb = Option("--usb"), ble = Option("--ble");
bool test = args.Contains("--test"), braille = args.Contains("-b"), graph = args.Contains("--graph");

if (args.Contains("--scan"))
{
    Console.WriteLine("USB scan (3 s)...");
    DotPadDevice.Scan(false, _ => false, 3);
    Console.WriteLine("BLE scan (10 s)...");
    DotPadDevice.Scan(true, _ => false, 10);
    return 0;
}

IView view = graph ? new Graph(json) : new Browser(json);
if (view.Count == 0 && !test)
{
    Console.WriteLine($"No {(graph ? "commits" : "hunks")} in {json}");
    return 1;
}

var queue = new BlockingCollection<Action>();
bool running = true;
dynamic? voice = Type.GetTypeFromProgID("SAPI.SpVoice") is Type sapi ? Activator.CreateInstance(sapi) : null;
DotPadDevice? pad = null;

if (usb != null || ble != null)
{
    bool isBle = ble != null;
    string wanted = (isBle ? ble : usb)!;
    pad = new DotPadDevice(queue, Handle);
    string? target = !isBle && wanted != "" ? wanted : DotPadDevice.Scan(isBle, n => n.Contains(wanted), isBle ? 15 : 3);
    if (target == null)
    {
        Console.WriteLine("No Dot Pad found.");
        return 1;
    }
    if (!pad.Connect(isBle, target, isBle ? 30 : 15))
    {
        Console.WriteLine("Connection timed out.");
        DotPadDevice.Close();
        return 1;
    }
}

new Thread(() =>
{
    Key? k;
    do
    {
        k = ReadKey();
        if (k is Key key) queue.Add(() => Handle(key));
    } while (k != Key.Quit);
}) { IsBackground = true }.Start();

Draw();
while (running) queue.Take()();
if (pad != null) DotPadDevice.Close();
return 0;

string? Option(string name)
{
    int i = Array.IndexOf(args, name);
    if (i < 0) return null;
    return i + 1 < args.Length && !args[i + 1].StartsWith('-') && !args[i + 1].EndsWith(".json") ? args[i + 1] : "";
}

void Handle(Key k)
{
    Console.WriteLine($"key {k}");
    if (k != Key.F4) voice?.Speak("", 3);
    if (k == Key.Quit) running = false;
    else if (test) return;
    else if (k == Key.F4) Speak(view.Speech);
    else if (view.Press(k)) Draw();
    else
    {
        Console.WriteLine("[edge]");
        if (pad != null) pad.Vibrate(); else Console.Beep();
    }
}

void Speak(string s)
{
    Console.WriteLine($"[speak] {s}");
    voice?.Speak(s, 3);
}

void Draw()
{
    var pins = test ? TestPins() : view.Pins(braille);
    string line = test ? "HunkBrowser test" : view.Line;
    var text = DotPadDevice.TextCells(line);
    var sb = new StringBuilder($"--- {(test ? "test pattern" : view.Status)}\n");
    for (int cy = 0; cy < 10; cy++)
    {
        sb.Append('|');
        for (int cx = 0; cx < 30; cx++)
        {
            int dots = 0;
            for (int r = 0; r < 4; r++)
                for (int c = 0; c < 2; c++)
                    if (pins[cy * 4 + r, cx * 2 + c]) dots |= 1 << (r < 3 ? r + 3 * c : 6 + c);
            sb.Append((char)(0x2800 + dots));
        }
        sb.Append('|').Append(test ? "" : "  " + view.Note(cy)).Append('\n');
    }
    sb.Append('|').Append(string.Concat(text.Select(b => (char)(0x2800 + b)))).Append("|  ").Append(line);
    Console.WriteLine(sb);
    pad?.Show(DotPadDevice.PackGraphic(pins), text);
}

static bool[,] TestPins()
{
    var p = new bool[40, 60];
    for (int x = 0; x < 60; x++) p[0, x] = p[39, x] = true;
    for (int y = 0; y < 40; y++) p[y, 0] = p[y, 59] = p[y, y] = true;
    return p;
}

static Key? ReadKey()
{
    if (Console.IsInputRedirected)
    {
        int c = Console.Read();
        int i = c < 0 ? (int)Key.Quit : "1234<>q".IndexOf((char)c);
        return i < 0 ? null : (Key)i;
    }
    return Console.ReadKey(true).Key switch
    {
        >= ConsoleKey.D1 and <= ConsoleKey.D4 and var d => (Key)(d - ConsoleKey.D1),
        >= ConsoleKey.NumPad1 and <= ConsoleKey.NumPad4 and var n => (Key)(n - ConsoleKey.NumPad1),
        >= ConsoleKey.F1 and <= ConsoleKey.F4 and var f => (Key)(f - ConsoleKey.F1),
        ConsoleKey.LeftArrow => Key.Prev,
        ConsoleKey.RightArrow => Key.Next,
        ConsoleKey.Q or ConsoleKey.Escape => Key.Quit,
        _ => null,
    };
}
