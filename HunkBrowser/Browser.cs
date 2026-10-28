using System.Text.Json;

record Line(string Type, int? OldLine, int? NewLine, string Text);
record Hunk(int Id, string Type, string Section, int StartLine, int EndLine, int LinesAdded, int LinesDeleted, List<Line>? Lines);
record FileDiff(string Path, int? TotalLines, List<Hunk> Hunks);
record Diff(List<FileDiff> Files);

enum Key { F1, F2, F3, F4, Prev, Next, Quit }

sealed class Browser
{
    const int W = 60, H = 40;
    readonly List<(FileDiff File, Hunk Hunk)> hunks;
    int hunk, row;
    bool old;

    public Browser(string jsonPath)
    {
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
        var diff = JsonSerializer.Deserialize<Diff>(File.ReadAllText(jsonPath), options)!;
        hunks = [.. diff.Files.SelectMany(f => f.Hunks.Select(h => (f, h)))];
        if (hunks.Count > 0) Enter(0);
    }

    public int Count => hunks.Count;
    FileDiff CurFile => hunks[hunk].File;
    Hunk Cur => hunks[hunk].Hunk;
    List<Line> Side(bool deleted) => [.. (Cur.Lines ?? []).Where(l => (l.Type == "deletion") == deleted)];
    List<Line> Rows => Side(old);

    void Enter(int i)
    {
        hunk = i;
        old = Side(false).Count == 0;
        row = -1;
    }

    public bool Press(Key k)
    {
        switch (k)
        {
            case Key.Prev or Key.Next:
                int i = hunk + (k == Key.Next ? 1 : -1);
                if (i < 0 || i >= hunks.Count) return false;
                Enter(i);
                return true;
            case Key.F1 or Key.F2:
                int r = row + (k == Key.F2 ? 1 : -1);
                if (r < -1 || r >= Rows.Count) return false;
                row = r;
                return true;
            case Key.F3:
                if (Side(!old).Count == 0) return false;
                old = !old;
                row = Math.Min(row, Rows.Count - 1);
                return true;
        }
        return true;
    }

    string Number(Line l) => $"{l.OldLine ?? l.NewLine}";

    public string Text => row < 0
        ? $"{hunk + 1}/{hunks.Count} {Path.GetFileName(CurFile.Path)}"
        : $"{(old ? '-' : '+')}{Number(Rows[row])} {Rows[row].Text.Trim().Replace('\t', ' ')}";

    public string Speech => row < 0
        ? $"{CurFile.Path}, hunk {hunk + 1} of {hunks.Count}, {Cur.Type}{(Cur.Section == "" ? "" : " in " + Cur.Section)}, " +
          $"{Cur.LinesDeleted} removed, {Cur.LinesAdded} added"
        : $"{(old ? "Removed" : "Added")} line {Number(Rows[row])}: {Rows[row].Text.Trim()}";

    public string Status => $"hunk {hunk + 1}/{hunks.Count} {CurFile.Path} ({Cur.Type}) | {(old ? "old" : "new")} side | " +
        (row < 0 ? "header" : $"row {row + 1}/{Rows.Count}");

    public bool[,] Pins()
    {
        var p = new bool[H, W];
        int total = Math.Max(CurFile.TotalLines ?? 1, 1);
        foreach (var h in CurFile.Hunks)
        {
            int y0 = (h.StartLine - 1) * H / total, y1 = Math.Max(y0, (h.EndLine * H + total - 1) / total - 1);
            bool cur = h.Id == Cur.Id;
            for (int y = y0; y <= y1; y++)
                for (int x = 2; x < W - 2; x++)
                    if ((x < 29 ? h.LinesDeleted > 0 : x > 30 && h.LinesAdded > 0) && (cur || (x + y) % 2 == 0)) p[y, x] = true;
            if (cur && row >= 0) p[y0 + row * (y1 - y0 + 1) / Rows.Count, old ? 0 : W - 1] = true;
        }
        return p;
    }
}
