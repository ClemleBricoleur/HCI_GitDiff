# Examples

Five reproducible git scenarios to test the pipeline end to end. Each one was built as
a real repository with fixed authors and dates and then run through the real tools, so
the JSON here is exactly what `extraction_json.py` produces for it.

`sample_diff.json` (next to this file) is the older single example that
`HunkBrowser.csproj` copies to its output folder. It is left untouched.

| Folder | Scenario | What it is good for |
|---|---|---|
| `01_simple_feature` | Feature branch of 3 commits, `main` has not moved | The baseline. 3 files, 3 hunks, the simplest graph. |
| `02_large_pr` | 12 commits, 7 files, an 800-line source file | Scale: 21 hunks, 9 of them packed into 3 pin rows. A deleted file, new files, `main` moved on (ahead 12, behind 2). |
| `03_refactor_renames` | Flat project turned into a package | Statuses `renamed` (x2), `deleted`, `added`, an empty file, a binary file, a mode-only change, three pure deletions, an annotated tag. |
| `04_parallel_branches` | 5 branches, 2 merge commits, tag + release branch | The graph: 8 nodes on 3 lanes, so **2 pages**. Also three dots vs two dots. |
| `05_conflict_and_unicode` | Merge stopped on a conflict + awkward text | `unmerged` file, Korean text and file name, tabs, CRLF, a line of over 300 characters, no final newline. |

Every folder holds three files:

| File | Produced by | For |
|---|---|---|
| `diff.json` | `extraction_json.extract_diff` | HunkBrowser, the FastAPI backend |
| `branches.json` | `extraction_json.extract_branches` | any renderer of the branch map |
| `pins.json` | `branch_pins.py` | a ready-made 60 x 40 picture of `branches.json` |

`examples.json` holds all five examples, with the three documents inline, in one file.
Each entry also has `title`, `description`, `git_command` and `notes` (what to look for,
with the numbers computed from the data).

## Try them

HunkBrowser reads `diff.json` directly (Windows, from the `HunkBrowser` folder):

```powershell
dotnet run -- ..\examples\01_simple_feature\diff.json            # console simulator
dotnet run -- ..\examples\01_simple_feature\diff.json --usb      # real Dot Pad
dotnet run -- ..\examples\04_parallel_branches\branches.json --graph --usb   # branch graph
```

Look at the branch map as braille in a terminal (any OS, Python only):

```bash
python branch_pins.py examples/04_parallel_branches/branches.json --page 1
python branch_pins.py examples/04_parallel_branches/branches.json --page 2 --ascii
```

## Run the live pipeline on the same repositories

`make_examples.py` can keep the five repositories (the folder is git-ignored):

```bash
python make_examples.py --repos-dir demo_repos
python extraction_json.py --repo demo_repos/02_large_pr -o diff.json main...feature/engine-rewrite
python extraction_json.py --branches --repo demo_repos/04_parallel_branches -o graph.json
```

For the FastAPI backend set `HCI_REPO_PATH=demo_repos/<folder>` before starting it.
Mind the diff semantics: its `compare` mode runs `git diff <base> <head>` (two dots).
That equals the examples for `01` and `03`, where `main` has not moved, but not for
`02` and `04`, where two dots list extra files (see `notes` in `examples.json`).
Example `05` is `mode=unstaged`.

## The pins format

`pins.json` is `{"kind": "branch_pins", "width": 60, "height": 40, "pages": [...]}`.
Each page has `first_row`, `last_row`, `has_more_above`, `has_more_below`, `overflow`
and `pins`: 40 strings of 60 characters, `#` for a raised pin and `.` for a flat one,
indexed `pins[y][x]` as in `HunkBrowser/Browser.cs`.

An untested sketch to feed a page to the existing code (same JSON options as
`Browser.cs`, `SnakeCaseLower`):

```csharp
record PinsPage(int FirstRow, int LastRow, bool HasMoreAbove, bool HasMoreBelow, bool Overflow, List<string> Pins);
record PinsFile(List<PinsPage> Pages);

static bool[,] ToPins(PinsPage page)
{
    var p = new bool[40, 60];
    for (int y = 0; y < 40; y++)
        for (int x = 0; x < 60; x++)
            p[y, x] = page.Pins[y][x] == '#';
    return p;
}
// pad?.Show(DotPadDevice.PackGraphic(ToPins(page)), DotPadDevice.TextCells("..."));
```

## What is and is not verified

- **Verified** (`python -m unittest`): the JSON is valid and consistent, every hunk lies
  inside its file (HunkBrowser's map arithmetic cannot go out of range), the five
  examples can be rebuilt, and the bundle equals the separate files.
- **Loaded by HunkBrowser**: every `diff.json`, and every `branches.json` with `--graph`.
  The graph pins it draws are identical to `pins.json` on all five examples.
- **Not verified**: the graph view has not been shown on a Dot Pad yet. The branch-map drawing rules
  (square, plus sign for merges, dotted line for folded commits, 7 nodes per page) are a
  proposal; whether they can be told apart by touch has to be tried on the device.
- The graph is a **branch map**, not a diff view. It does not replace the minimap of the
  changes; it is context for it.

## Rebuild

```bash
python make_examples.py            # rewrites this folder; same output on every machine
```
