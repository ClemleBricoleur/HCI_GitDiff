# Selected commit: highlight options

Feedback from the mentoring session (Nov. 2026): with a bare finger, the selected commit
(a 5 x 5 block with the centre pin lowered) is hard to tell from the other commits. The
mentors suggested a pointer in the empty space next to the graph, a mark for the selected
branch, and emphasising the line the branch came from.

> **Status (Dec. 2026):** the VS Code extension's renderer (`src/render/graphRenderer.ts`)
> now marks the selection like a crosshair: the `marker` arrow above the commit (4 pins wide,
> 2 pin stem), a row marker at the left and right edge on the selected branch's row (instead
> of the lane tick), and the selected commit as a 5 x 5 diamond instead of a square. Thicker
> lines and bigger commits (4 x 4, hollow 6 x 6) were tried and dropped: too busy, too wide.
> `branch_pins.py`, which made these pictures, was removed; it is still in the git history
> (commit `5aa9630`) if the pictures need to be rebuilt.

`branch_pins.py` drew the graph horizontally (oldest commit on the left, one row
per branch, 45 degree bends, as in the team's emulator) and could highlight a selected
commit with any combination of these cues:

| Cue | What is raised |
|---|---|
| `marker` | a down arrow in the empty top rows, above the selected commit, and a 2-pin tick on the left edge, on the row of its branch |
| `big` | the selected commit is a filled 5 x 5 block with a ring of flat pins around it |
| `lineage` | the line the commit came from (its first parents) is 2 pins wide, kept 1 pin away from every commit |
| `cross` | the selected commit is a 5 x 5 "X" (for comparison) |
| `hollow` | 5 x 5 block with the centre lowered: the earlier design (for comparison) |

The default is `marker,big`.

## Pictures

Example `04_parallel_branches`, selected commit: the tip of `hotfix/typo` (row 2, second
branch row). Raised pins are the large light dots.

| File | Cues |
|---|---|
| `0_no_selection.png` | none |
| `1_hollow_before.png` | `hollow` (earlier design) |
| `2_cross.png` | `cross` |
| `3_big.png` | `big` |
| `4_marker_big.png` | `marker,big` (default) |
| `5_marker_big_lineage.png` | `marker,big,lineage` |
| `6_vertical_marker_big.png` | `marker,big` in the vertical layout of `HunkBrowser/Graph.cs` |

They were made with, for example (at commit `5aa9630`):

```bash
python branch_pins.py examples/04_parallel_branches/branches.json --horizontal --select 2 --highlight marker,big --png docs/highlight/4_marker_big.png
```

## Not verified

These are pictures of the pins, not photos of a Dot Pad. Nobody has touched these
variants yet: which one is found fastest by touch is what the next test on the device
should measure (for example: time to find the selected commit, and errors, per variant).
Blindfolded sighted teammates can give a first impression, but that does not stand in
for blind developers.

`HunkBrowser/Graph.cs` was not changed. Its own cursor (a 2 x 3 block at pin
columns 54-55) is separate from these cues.
