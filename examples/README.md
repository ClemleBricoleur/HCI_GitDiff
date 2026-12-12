# Examples

Five reproducible git scenarios to test the pipeline end to end. Each one was built as
a real repository with fixed authors and dates and then run through the real tools, so
the JSON here is exactly what `extraction_json.py` produces for it.

The diff side (`diff.json`, and `sample_diff.json` next to this file) comes from the
earlier git diff browser, which has been removed. Nothing in the extension reads it,
but it is kept because `make_examples.py` builds both documents together and the tests
check them together. `demo_graph.json` is the extension's demo graph
(**DotPad: Show Demo Git Graph**).

| Folder | Scenario | What it is good for |
|---|---|---|
| `01_simple_feature` | Feature branch of 3 commits, `main` has not moved | The baseline. 3 files, 3 hunks, the simplest graph. |
| `02_large_pr` | 12 commits, 7 files, an 800-line source file | Scale: 21 hunks, 9 of them packed into 3 pin rows. A deleted file, new files, `main` moved on (ahead 12, behind 2). |
| `03_refactor_renames` | Flat project turned into a package | Statuses `renamed` (x2), `deleted`, `added`, an empty file, a binary file, a mode-only change, three pure deletions, an annotated tag. |
| `04_parallel_branches` | 5 branches, 2 merge commits, tag + release branch | The graph: 8 nodes on 3 lanes. Also three dots vs two dots. |
| `05_conflict_and_unicode` | Merge stopped on a conflict + awkward text | `unmerged` file, Korean text and file name, tabs, CRLF, a line of over 300 characters, no final newline. |

Every folder holds two files:

| File | Produced by | For |
|---|---|---|
| `diff.json` | `extraction_json.extract_diff` | nothing anymore (see above) |
| `branches.json` | `extraction_json.extract_branches` | the extension (**DotPad: Show Git Graph from JSON File...**) |

`examples.json` holds all five examples, with both documents inline, in one file.
Each entry also has `title`, `description`, `git_command` and `notes` (what to look for,
with the numbers computed from the data).

## Try them

In the extension, **DotPad: Show Git Graph from JSON File...** opens any
`branches.json`, e.g. `examples/04_parallel_branches/branches.json`. Without VS Code:

```bash
npm run preview -- examples/04_parallel_branches/branches.json
```

## Run the live pipeline on the same repositories

`make_examples.py` can keep the five repositories (the folder is git-ignored):

```bash
python make_examples.py --repos-dir demo_repos
python extraction_json.py --repo demo_repos/02_large_pr -o diff.json main...feature/engine-rewrite
python extraction_json.py --branches --repo demo_repos/04_parallel_branches -o graph.json
```

The extension can also show one of these repositories live: open the folder in VS Code
and run **DotPad: Show Git Graph of This Repository**.

## What is and is not verified

- **Verified** (`python -m unittest`): the JSON is valid and consistent, every hunk lies
  inside its file, the five examples can be rebuilt, and the bundle equals the separate files.
- **Not verified**: the graph has not been shown on a Dot Pad yet. Whether the drawing
  (see `src/render/graphRenderer.ts`) can be read by touch has to be tried on the device.

## Rebuild

```bash
python make_examples.py            # rewrites this folder; same output on every machine
```
