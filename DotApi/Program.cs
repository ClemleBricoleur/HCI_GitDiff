using System.Diagnostics;
using System.Text;
using DotApi;

Console.OutputEncoding = Encoding.UTF8;
// The SDK looks for tables\ and mecabrc in the current folder.
Environment.CurrentDirectory = AppContext.BaseDirectory;

if (args.Contains("--check"))
{
    int failed = Check.Run();
    Console.WriteLine(failed == 0 ? "all ok" : $"{failed} failed");
    return failed == 0 ? 0 : 1;
}
if (args.Contains("--scan"))
{
    Console.WriteLine("USB (3 s): " + string.Join(", ", DotPad.Scan(false, 3)));
    Console.WriteLine("Bluetooth (10 s): " + string.Join(", ", DotPad.Scan(true, 10)));
    return 0;
}
if (args.Contains("--bridge"))
    return Bridge.Run(args.Contains("--ble"), Option(args.Contains("--ble") ? "--ble" : "--usb"), args.Contains("--dry-run"));
if (args.Contains("--probe") && (args.Contains("--usb") || args.Contains("--ble")))
    return Probe(args.Contains("--ble"), Option(args.Contains("--ble") ? "--ble" : "--usb"));

Console.WriteLine("""
    dotnet run -- --check                 everything that works without a Dot Pad
    dotnet run -- --scan                  list the Dot Pads it can find
    dotnet run -- --probe --usb [COM5]    try each API function on a real Dot Pad
    dotnet run -- --probe --ble [1A2B]    same over Bluetooth
    dotnet run -- --bridge --usb [COM5]   let another program use the Dot Pad (JSON lines on stdin/stdout)
    dotnet run -- --bridge --dry-run      same without a Dot Pad, draws on stderr
    """);
return 1;

string? Option(string name)
{
    int i = Array.IndexOf(args, name);
    return i + 1 < args.Length && !args[i + 1].StartsWith("--") ? args[i + 1] : null;
}

// Prints what each call really does, so the output answers what the guide doesn't say.
static int Probe(bool ble, string? wanted)
{
    using var pad = new DotPad();
    using var displayed = new ManualResetEventSlim();
    pad.Message += (code, text) => Console.WriteLine($"message {code} {text}");
    pad.KeyPressed += key => Console.WriteLine($"key pressed {key}");
    pad.KeyDown += key => Console.WriteLine($"key down {key}");
    pad.KeyUp += key => Console.WriteLine($"key up {key}");
    pad.DisplayDone += displayed.Set;

    string? target = !ble && wanted != null ? wanted
        : DotPad.Scan(ble, ble ? 15 : 3).FirstOrDefault(name => wanted == null || name.Contains(wanted));
    if (target == null)
    {
        Console.WriteLine("No Dot Pad found.");
        return 1;
    }
    Console.WriteLine($"connecting to {target}");
    if (!pad.Connect(ble, target, ble ? 30 : 15))
    {
        Console.WriteLine("Connection timed out.");
        return 1;
    }

    Console.WriteLine($"display info: {pad.DisplayInfo()}");
    Console.WriteLine($"ask device info: {pad.AskDeviceInfo()}");
    Timed("pins (frame and a diagonal from the top left)", () => pad.ShowPins(TestPins()));
    Timed("text \"Dot API test\"", () => pad.ShowText("Dot API test", DotPadLanguage.English, 1));
    Console.WriteLine($"vibrate: {pad.Vibrate(200, 100, 2)}");

    Console.WriteLine("Press the keys on the Dot Pad. In this window: c = clear, q = quit.");
    while (true)
    {
        var key = Console.ReadKey(true).Key;
        if (key == ConsoleKey.Q) return 0;
        if (key == ConsoleKey.C)
        {
            Timed("clear pins", pad.ClearPins);
            Timed("clear text", pad.ClearText);
        }
    }

    void Timed(string what, Func<bool> send)
    {
        displayed.Reset();
        var watch = Stopwatch.StartNew();
        bool sent = send();
        bool done = sent && displayed.Wait(TimeSpan.FromSeconds(15));
        Console.WriteLine($"{what}: sent {sent}, " + (done ? $"display done after {watch.ElapsedMilliseconds} ms" : "no display done callback"));
    }
}

static bool[,] TestPins()
{
    var pins = new bool[DotPad.PinHeight, DotPad.PinWidth];
    for (int x = 0; x < DotPad.PinWidth; x++) pins[0, x] = pins[DotPad.PinHeight - 1, x] = true;
    for (int y = 0; y < DotPad.PinHeight; y++) pins[y, 0] = pins[y, DotPad.PinWidth - 1] = pins[y, y] = true;
    return pins;
}
