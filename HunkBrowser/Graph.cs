using System.Text.Json;

record Ref(string Name, string Type);
record Node(int Row, int Lane, string Id, List<string> Roles, List<Ref> Refs, bool IsHead, string Subject);
record Edge(int FromRow, int ToRow, int Lane, int HiddenCommits);
record Branch(string Name, bool IsBase, int? Ahead, int? Behind);
record BranchGraph(string? Base, List<Node> Nodes, List<Edge> Edges, List<Branch> Branches);

sealed class Graph : IView
{
    const int PerPage = 7, MaxLanes = 9;
    static readonly Dictionary<string, string> RoleText = new()
    {
        ["merge"] = "Merge commit", ["fork"] = "Branches split here", ["root"] = "First commit", ["boundary"] = "Older history not loaded",
    };
    readonly BranchGraph g;
    int first, row;

    public Graph(string jsonPath)
    {
        var options = new JsonSerializerOptions { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };
        g = JsonSerializer.Deserialize<BranchGraph>(File.ReadAllText(jsonPath), options)!;
    }

    public int Count => g.Nodes.Count;
    int Last => Math.Min(first + PerPage, Count) - 1;
    Node Cur => g.Nodes[first + row];
    static int X(int lane) => 2 + 6 * lane;
    int Y(int r) => 1 + 6 * (r - first);

    static string Label(Node n) => (n.IsHead ? "*" : "") + (n.Refs.Count > 0 ? string.Join(" ", n.Refs.Select(r => r.Name)) : $"{n.Id} {n.Subject}");

    public bool Press(Key k)
    {
        int n = Last - first + 1;
        switch (k)
        {
            case Key.Prev or Key.Next:
                int f = first + (k == Key.Next ? PerPage : -PerPage);
                if (f < 0 || f >= Count) return false;
                first = f;
                row = Math.Min(row, Last - first);
                return true;
            case Key.F1:
                row = (row + 1) % n;
                return true;
            case Key.F2:
                row = (row + n - 1) % n;
                return true;
            case Key.F3:
                int h = g.Nodes.FindIndex(x => x.IsHead);
                if (h < 0) return false;
                (first, row) = (h / PerPage * PerPage, h % PerPage);
                return true;
        }
        return true;
    }

    public string Line => Label(Cur);

    public string Speech
    {
        get
        {
            var parts = new List<string> { $"Commit {Cur.Row + 1} of {Count}, {Cur.Id}" };
            foreach (var r in Cur.Refs)
            {
                var b = g.Branches.FirstOrDefault(b => r.Type == "branch" && b.Name == r.Name && !b.IsBase && b.Ahead != null);
                parts.Add($"{char.ToUpper(r.Type[0])}{r.Type[1..]} {r.Name}" +
                    (b == null ? "" : b.Ahead == 0 ? $", merged into {g.Base}" : $", {b.Ahead} ahead and {b.Behind} behind {g.Base}"));
            }
            if (Cur.IsHead) parts.Add("Checked out");
            parts.Add(Cur.Subject);
            parts.AddRange(Cur.Roles.Where(RoleText.ContainsKey).Select(r => RoleText[r]));
            int hidden = g.Edges.Where(e => e.FromRow == Cur.Row).Sum(e => e.HiddenCommits);
            if (hidden > 0) parts.Add($"{hidden} commit{(hidden == 1 ? "" : "s")} folded below");
            return string.Join(". ", parts) + ".";
        }
    }

    public string Status => $"commits {first + 1}-{Last + 1} of {Count}, page {first / PerPage + 1}/{(Count + PerPage - 1) / PerPage} | cursor on {Cur.Id}";

    public string Note(int cellRow) =>
        Enumerable.Range(first, Last - first + 1).Where(r => (Y(r) + 1) / 4 == cellRow).Select(r => Label(g.Nodes[r])).FirstOrDefault() ?? "";

    public bool[,] Pins(bool braille)
    {
        var p = new bool[40, 60];
        void Dot(int x, int y)
        {
            if (x is >= 0 and < 60 && y is >= 0 and < 40) p[y, x] = true;
        }
        void Line(int x0, int y0, int x1, int y1, bool dotted)
        {
            int n = Math.Max(Math.Abs(x1 - x0), Math.Abs(y1 - y0));
            for (int i = 0; i <= n; i++)
                if (!dotted || i % 2 == 0 || i == n) Dot(x0 + Math.Sign(x1 - x0) * i, y0 + Math.Sign(y1 - y0) * i);
        }

        foreach (var e in g.Edges.Where(e => e.ToRow >= first && e.FromRow <= Last))
        {
            int la = g.Nodes[e.FromRow].Lane, lb = g.Nodes[e.ToRow].Lane;
            if (Math.Max(e.Lane, Math.Max(la, lb)) >= MaxLanes) continue;
            int xa = X(la), xt = X(e.Lane), xb = X(lb), ya = Y(e.FromRow) + 3, yb = Y(e.ToRow) - 1;
            bool dotted = e.HiddenCommits > 0;
            if (xt != xa) Line(xa, ya, xt, ya, dotted);
            Line(xt, ya, xt, yb, dotted);
            if (xt != xb) Line(xt, yb, xb, yb, dotted);
        }
        for (int r = first; r <= Last; r++)
        {
            var n = g.Nodes[r];
            int cx = X(n.Lane), cy = Y(r) + 1;
            if (n.Lane >= MaxLanes) continue;
            for (int d = 0; d < 9; d++)
                if (!n.Roles.Contains("merge") || d % 2 == 1 || d == 4) Dot(cx + d % 3 - 1, cy + d / 3 - 1);
            if (n.Roles.Contains("boundary")) Line(cx, cy + 2, cx, cy + 4, true);
            if (r - first == row)
                for (int d = 0; d < 6; d++) Dot(54 + d % 2, cy + d / 2 - 1);
        }
        if (first > 0) foreach (var (x, y) in new[] { (58, 0), (57, 1), (58, 1), (59, 1) }) Dot(x, y);
        if (Last < Count - 1) foreach (var (x, y) in new[] { (57, 38), (58, 38), (59, 38), (58, 39) }) Dot(x, y);
        return p;
    }
}
