using System.Text.Json;

record Hunk(string Section, int? OldStart, int? NewStart, int LinesAdded, int LinesDeleted);
record FileDiff(string Path, List<Hunk> Hunks);
record Diff(List<FileDiff> Files);
record Header(string Path, string Section, int A, int B, int C, int D);

enum Key { F1, F2, F3, F4, Prev, Next, Quit }

interface IView
{
    int Count { get; }
    string Line { get; }
    string Speech { get; }
    string Status { get; }
    bool Press(Key k);
    bool[,] Pins(bool braille);
    string Note(int cellRow);
}

sealed class Browser : IView
{
    readonly List<Header> hunks = [];
    int top, side, row;

    public Browser(string jsonPath)
    {
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
        foreach (var f in JsonSerializer.Deserialize<Diff>(File.ReadAllText(jsonPath), options)!.Files)
        {
            int delta = 0;
            foreach (var h in f.Hunks)
            {
                hunks.Add(new(f.Path, h.Section, h.OldStart ?? h.NewStart!.Value - 1 - delta, h.LinesDeleted,
                    h.NewStart ?? h.OldStart!.Value - 1 + delta, h.LinesAdded));
                delta += h.LinesAdded - h.LinesDeleted;
            }
        }
    }

    public int Count => hunks.Count;
    int Index => top + 5 * side + row;
    Header Cur => hunks[Index];
    int Filled(int s) => Math.Clamp(hunks.Count - top - 5 * s, 0, 5);
    string Entry(int s, int r) => r < Filled(s) ? Short(hunks[top + 5 * s + r]) : "";

    static string Range(int start, int n) => n == 1 ? $"{start}" : $"{start},{n}";
    static string Short(Header h) => $"-{Range(h.A, h.B)} +{Range(h.C, h.D)}";
    static string Said(string name, int start, int n) => n switch
    {
        0 => $"{name} side empty",
        1 => $"{name} line {start}",
        _ => $"{name} lines {start} to {start + n - 1}",
    };

    public bool Press(Key k)
    {
        int n = Filled(side);
        switch (k)
        {
            case Key.Prev or Key.Next:
                if (k == Key.Prev ? top == 0 : top + 10 >= hunks.Count) return false;
                top += k == Key.Next ? 5 : -5;
                row = Math.Min(row, Filled(side) - 1);
                return true;
            case Key.F1:
                row = (row + 1) % n;
                return true;
            case Key.F2:
                row = (row + n - 1) % n;
                return true;
            case Key.F3:
                if (Filled(1 - side) == 0) return false;
                side = 1 - side;
                row = Math.Min(row, Filled(side) - 1);
                return true;
        }
        return true;
    }

    public string Line => Short(Cur) is var s && s.Length <= 14 ? $"@@ {s} @@" : s;

    public string Speech
    {
        get
        {
            int net = Cur.D - Cur.B;
            return $"Hunk {Index + 1} of {Count}. File {Cur.Path.Replace("/", " slash ").Replace(".", " dot ")}. " +
                $"{Said("Old", Cur.A, Cur.B)}, {Said("new", Cur.C, Cur.D)}. " +
                (net == 0 ? "No net change." : $"{Math.Abs(net)} line{(Math.Abs(net) == 1 ? "" : "s")} {(net > 0 ? "added" : "removed")}.") +
                (Cur.Section == "" ? "" : $" In function {Cur.Section}.");
        }
    }

    public string Status => $"hunks {top + 1}-{top + Filled(0) + Filled(1)} of {Count} | cursor on hunk {Index + 1} ({Cur.Path})";

    public string Note(int cellRow) => cellRow % 2 == 1 ? "" : $"{Entry(0, cellRow / 2),-13}  {Entry(1, cellRow / 2)}";

    public bool[,] Pins(bool braille)
    {
        var p = new bool[40, 60];
        for (int s = 0; s < 2; s++)
            for (int r = 0; r < Filled(s); r++)
            {
                int x = 30 * s, y = 8 * r + (braille ? 0 : 1);
                if (s == side && r == row)
                    for (int dy = 0; dy < (braille ? 4 : 6); dy++) p[y + dy, x] = p[y + dy, x + 1] = true;
                DotPadDevice.Write(p, Short(hunks[top + 5 * s + r]), x + 2, y, 26, braille);
            }
        return p;
    }
}
