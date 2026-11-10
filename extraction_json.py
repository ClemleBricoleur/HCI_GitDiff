#!/usr/bin/env python3
"""extraction_json: turn the output of ``git diff`` into JSON for the Dot Pad pipeline.

Pipeline position::

    git diff  ->  extraction_json (this module)  ->  JSON  ->  tactile mapping / FastAPI

Only the Python standard library and the ``git`` CLI are required.

Usage (command line)::

    python extraction_json.py main feature-branch        # git diff main feature-branch
    python extraction_json.py                            # unstaged changes
    python extraction_json.py --staged                   # staged changes
    python extraction_json.py --repo ../other-repo HEAD~3 -o diff.json
    python extraction_json.py --no-content main feature  # without the changed lines' text
    python extraction_json.py main...feature             # what a GitHub pull request shows

Use three dots (``base...head``) to review a branch like GitHub does: it diffs
against the point where the branch forked. With two dots (``base head``), anything
that landed on ``base`` since the fork shows up as if the branch had undone it.

Usage (from Python, e.g. a FastAPI endpoint)::

    from extraction_json import extract_diff
    data = extract_diff(["main", "feature-branch"], repo="/path/to/repo")

The second document this module can produce is the branch graph, see the last
section of this docstring (``--branches`` / ``extract_branches``).

JSON format (``schema_version`` "1.0")
--------------------------------------
::

    {
      "schema_version": "1.0",
      "git_args": ["main", "feature-branch"],
      "summary": {"files_changed": 2, "hunks": 3, "lines_added": 11, "lines_deleted": 4},
      "files": [
        {
          "path": "src/main.py",          # path in the new version
          "old_path": null,               # only set when the file was renamed
          "status": "modified",           # added | deleted | modified | renamed | unmerged
          "is_binary": false,
          "total_lines": 250,             # see "Line coordinates" below; null if unknown
          "lines_added": 8,
          "lines_deleted": 6,
          "hunks": [
            {
              "id": 0,                    # global, 0-based, in navigation order
              "type": "modification",     # addition | deletion | modification
              "section": "def main():",   # enclosing function/class reported by git ("" if none)
              "start_line": 25,           # minimap position (see below)
              "end_line": 32,
              "old_start": 25, "old_end": 30,   # null when nothing was deleted
              "new_start": 25, "new_end": 32,   # null when nothing was added
              "lines_added": 8,
              "lines_deleted": 6,
              "lines": [                  # omitted with include_content=False
                {"type": "deletion", "old_line": 25, "new_line": null, "text": "..."},
                {"type": "addition", "old_line": null, "new_line": 25, "text": "..."}
              ]
            }
          ]
        }
      ]
    }

Line coordinates
----------------
* A *hunk* here is a maximal run of consecutive changed lines (``git diff -U0``).
  It is NOT the same as a GitHub hunk, which also contains 3 lines of context.
* ``old_*`` / ``new_*`` are exact 1-based, inclusive line numbers in the old / new
  version of the file.
* ``start_line`` / ``end_line`` / ``total_lines`` share one coordinate system so the
  tactile mapper does not need to care about old vs new: it is the *new* version of
  the file, or the *old* version when the new one has no lines (deleted/emptied file).
  A pure deletion has no lines in the new file, so it is anchored (start == end) at
  the line that now sits where the deleted text used to be, clamped to the file.
* ``total_lines`` is ``null`` when git shows no hunk for the file (binary files,
  pure renames, mode-only changes) and for ``unmerged`` files (merge conflicts are
  reported but not parsed: ``hunks`` is empty).

Branch graph (``extract_branches`` / ``--branches``)
----------------------------------------------------
A separate document, for a "branch map" view. It describes how the branches relate
and comes already laid out in rows and lanes, so a renderer only has to scale it::

    python extraction_json.py --branches                       # every local branch
    python extraction_json.py --branches main feature/search   # only these branches
    python extraction_json.py --branches --base main --max-commits 100 -o graph.json

::

    {
      "schema_version": "1.0",
      "kind": "branch_graph",
      "base": "main",               # reference branch for ahead/behind (null if none)
      "head": "feature/search",     # checked-out branch (null if detached)
      "detached": false,
      "collapsed": true,            # runs of plain commits are folded into one edge
      "truncated": false,           # true when history was cut at max_commits
      "summary": {"branches": 2, "tags": 1, "commits_scanned": 6, "nodes": 3, "lanes": 2},
      "nodes": [                    # newest first; the list index is the row
        {
          "row": 0, "lane": 1,      # layout: line (top to bottom) and column (left to right)
          "id": "5f3a9c1", "full_id": "5f3a9c1...",
          "roles": ["tip"],         # any of: tip fork merge root boundary
          "refs": [{"name": "feature/search", "type": "branch", "is_head": true}],
          "is_head": true,          # HEAD points at this commit
          "parent_count": 1,
          "subject": "Add search", "author": "Demo Dev",
          "date": "2026-10-05T12:00:00+09:00"
        }
      ],
      "edges": [                    # child -> parent, in node order
        {"from_row": 0, "to_row": 1, "lane": 1, "type": "first_parent", "hidden_commits": 2}
      ],
      "branches": [                 # local branches
        {"name": "main", "tip": "c3d4e5f", "row": 1, "lane": 0, "is_base": true,
         "is_head": false, "ahead": 0, "behind": 0, "merged_into_base": null,
         "fork_point": null}
      ]
    }

* Only *interesting* commits become nodes: those with a branch or tag, HEAD, branch
  tips, forks (2+ children), merges (2+ parents), roots and the cut-off point of a
  truncated history. The plain commits in between are folded into the edge, whose
  ``hidden_commits`` says how many there were (always 0 with ``collapse=False``).
* ``lane`` of a node is its column. ``lane`` of an edge is the column its line runs
  in between its two rows; it may differ from the lanes of both ends (the line then
  bends next to the child, or next to the parent). The base branch gets lane 0.
* ``roles``: ``tip`` no children in view; ``fork`` 2+ children; ``merge`` 2+
  parents; ``root`` no parents; ``boundary`` some parent is outside the scanned
  window (history continues past ``max_commits``).
* ``ahead`` / ``behind`` are commits only on the branch / only on ``base``;
  ``merged_into_base`` is true when ``ahead`` is 0. ``row`` is null if the tip is
  outside the scanned window.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

SCHEMA_VERSION = "1.0"

# Second `git diff` pass uses a context so large that every file becomes ONE hunk
# whose header (`@@ -1,N +1,M @@`) gives the exact total line count of both versions.
# This works for any combination of revisions / index / working tree without having
# to resolve blobs ourselves. 10**8 stays far from int overflow inside git's xdiff.
_FULL_CONTEXT = 10**8

# Flags that make the output independent of the user's git configuration
# (colors, external diff tools, textconv filters, diff.noprefix, diff.mnemonicPrefix).
_FORMAT_FLAGS = [
    "--no-color",
    "--no-ext-diff",
    "--no-textconv",
    "--src-prefix=a/",
    "--dst-prefix=b/",
    "-M",  # detect renames
]

# "@@ -old_start[,old_count] +new_start[,new_count] @@ optional section heading"
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)$")

# Lines that start the entry of a file with a merge conflict.
_UNMERGED_PREFIXES = ("diff --cc ", "diff --combined ", "* Unmerged path ")


class ExtractionError(Exception):
    """Raised when git fails or its output cannot be interpreted."""


# --------------------------------------------------------------------------- #
# 1. Running git
# --------------------------------------------------------------------------- #
def _git(args: Sequence[str], repo: Optional[str] = None, input_text: Optional[str] = None,
         ok: Sequence[int] = (0,)) -> subprocess.CompletedProcess:
    """Run ``git <args>`` (always read-only here) and return the finished process.

    Raises ``ExtractionError`` if git is missing or exits with a code not in ``ok``.
    Output stays as bytes: callers decode it.
    """
    if repo is not None and not Path(repo).is_dir():
        raise ExtractionError(f"repository path does not exist: {repo}")
    # core.quotepath=false keeps non-ASCII file names readable. GIT_OPTIONAL_LOCKS=0
    # stops git from opportunistically rewriting .git/index: this tool never writes.
    cmd = ["git", "-c", "core.quotepath=false", *args]
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    # input= and stdin= are mutually exclusive in subprocess.run.
    stdin = ({"input": input_text.encode("utf-8")} if input_text is not None
             else {"stdin": subprocess.DEVNULL})
    try:
        proc = subprocess.run(cmd, cwd=repo, env=env, capture_output=True, **stdin)
    except FileNotFoundError as exc:
        raise ExtractionError("the `git` executable was not found in PATH") from exc
    if proc.returncode not in ok:
        message = proc.stderr.decode("utf-8", errors="replace").strip() or "no error message"
        raise ExtractionError(f"git {args[0]} failed (exit {proc.returncode}): {message}")
    return proc


def run_git_diff(git_args: Sequence[str], context: int, repo: Optional[str] = None) -> str:
    """Run ``git diff <git_args>`` with a fixed output format and return its text.

    ``git_args`` are exactly what you would type after ``git diff``. Our format flags
    are placed after the revisions (so they win) but before a ``--`` path separator
    (after which git would read them as file names).
    """
    args = list(git_args)
    if "--" in args:
        i = args.index("--")
        head, tail = args[:i], args[i:]
    else:
        head, tail = args, []

    # Exit code 1 + output is how `--exit-code` says "there are differences".
    proc = _git(["diff", *head, *_FORMAT_FLAGS, f"--unified={context}", *tail],
                repo, ok=(0, 1))
    if proc.returncode == 1 and not proc.stdout:
        raise ExtractionError("git diff failed (exit 1): no output (are you passing --quiet?)")
    return proc.stdout.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- #
# 2. Parsing unified-diff text
# --------------------------------------------------------------------------- #
def _new_file(path: str) -> dict:
    return {
        "path": path,
        "old_path": path,
        "status": "modified",
        "is_binary": False,
        "old_span": 0,   # sum of old-side line counts in hunk headers
        "new_span": 0,   # same for the new side (== file length with full context)
        "blocks": [],    # runs of +/- lines, see parse_unified_diff
    }


def _header_path(body: str) -> str:
    """Path from ``a/<p> b/<p>`` (the text after ``diff --git ``).

    Used for files that have no ``---``/``+++`` lines (binary, empty, mode-only).
    Paths may contain spaces, so look for the split point where both sides agree.
    Renames also have ``rename from/to`` lines that override this.
    """
    for m in re.finditer(r" b/", body):
        left, right = body[: m.start()], body[m.start() + 1:]
        if left.startswith("a/") and left[2:] == right[2:]:
            return left[2:]
    return body


def _side_path(token: str, prefix: str) -> Optional[str]:
    """Path from a ``--- a/x`` / ``+++ b/x`` line; None for /dev/null."""
    token = token.rstrip("\t")  # git appends a TAB when the path contains spaces
    if token == "/dev/null":
        return None
    return token[len(prefix):] if token.startswith(prefix) else token


def parse_unified_diff(text: str) -> list[dict]:
    """Parse ``git diff`` text into one internal dict per file.

    Every file gets ``blocks``: maximal runs of consecutive ``+``/``-`` lines, each
    ``{"old_first", "new_first", "section", "lines": [...]}``, where ``old_first`` /
    ``new_first`` are the line numbers the cursor was at when the run started (for a
    pure deletion ``new_first`` is therefore the new-file line that follows it).
    """
    files: list[dict] = []
    cur: Optional[dict] = None
    in_hunk = False          # False while reading the per-file header lines
    skipping = False         # inside a combined (merge-conflict) diff we don't parse
    block: Optional[dict] = None
    section = ""
    old_ln = new_ln = 0

    def flush() -> None:
        nonlocal block
        if block is not None and cur is not None:
            cur["blocks"].append(block)
        block = None

    # NOT str.splitlines(): that would also split on form feed, vertical tab, U+2028
    # and friends, which can legitimately appear inside source lines.
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            flush()
            cur = _new_file(_header_path(line[len("diff --git "):]))
            files.append(cur)
            in_hunk, skipping = False, False
            continue
        unmerged = next((p for p in _UNMERGED_PREFIXES if line.startswith(p)), None)
        if unmerged:
            # Merge conflict: `git diff` prints a combined diff, `git diff --staged`
            # only the notice "* Unmerged path <file>". Reported so it isn't silently
            # lost, but not parsed. (Hunk bodies always start with + - space or \,
            # so none of these can be file content.)
            flush()
            cur = _new_file(line[len(unmerged):])
            cur["status"] = "unmerged"
            files.append(cur)
            in_hunk, skipping = False, True
            continue
        if cur is None or skipping:
            continue

        m = _HUNK_RE.match(line)
        if m:
            flush()
            in_hunk = True
            old_start, old_count, new_start, new_count = (
                int(m.group(1)), int(m.group(2) or 1), int(m.group(3)), int(m.group(4) or 1))
            section = m.group(5).strip()
            # When a side has count 0 its start is the line *before* the change.
            old_ln = old_start + (1 if old_count == 0 else 0)
            new_ln = new_start + (1 if new_count == 0 else 0)
            cur["old_span"] += old_count
            cur["new_span"] += new_count
            continue

        if not in_hunk:
            # Per-file header: mode/rename/binary markers and the ---/+++ paths.
            if line.startswith("new file mode"):
                cur["status"] = "added"
            elif line.startswith("deleted file mode"):
                cur["status"] = "deleted"
            elif line.startswith("rename from "):
                cur["old_path"], cur["status"] = line[len("rename from "):], "renamed"
            elif line.startswith("rename to "):
                cur["path"] = line[len("rename to "):]
            elif line.startswith(("Binary files ", "GIT binary patch")):
                cur["is_binary"] = True
            elif line.startswith("--- "):
                cur["old_path"] = _side_path(line[4:], "a/") or cur["old_path"]
            elif line.startswith("+++ "):
                cur["path"] = _side_path(line[4:], "b/") or cur["path"]
            continue

        # Hunk body. Lines starting with "---"/"+++" here are content, not headers.
        tag, body = line[:1], line[1:].rstrip("\r")
        if tag in ("+", "-"):
            if block is None:
                block = {"old_first": old_ln, "new_first": new_ln, "section": section, "lines": []}
            if tag == "+":
                block["lines"].append(
                    {"type": "addition", "old_line": None, "new_line": new_ln, "text": body})
                new_ln += 1
            else:
                block["lines"].append(
                    {"type": "deletion", "old_line": old_ln, "new_line": None, "text": body})
                old_ln += 1
        elif tag == " ":
            flush()  # a context line ends the current run
            old_ln += 1
            new_ln += 1
        # tag == "\\": "\ No newline at end of file"; anything else: ignore.
    flush()
    return files


# --------------------------------------------------------------------------- #
# 3. Building the public JSON structure
# --------------------------------------------------------------------------- #
def _build_hunk(block: dict, total_lines: Optional[int], use_old: bool,
                include_content: bool) -> dict:
    lines = block["lines"]
    added = sum(1 for l in lines if l["type"] == "addition")
    deleted = len(lines) - added
    old_first, new_first = block["old_first"], block["new_first"]

    old_start, old_end = (old_first, old_first + deleted - 1) if deleted else (None, None)
    new_start, new_end = (new_first, new_first + added - 1) if added else (None, None)

    if use_old:                      # new version has no lines: use the old coordinates
        start, end = old_start, old_end
    elif added:
        start, end = new_start, new_end
    else:                            # pure deletion: point where the lines used to be
        start = end = new_first
    if total_lines:
        start, end = min(max(start, 1), total_lines), min(max(end, 1), total_lines)

    hunk = {
        "type": "modification" if added and deleted else ("addition" if added else "deletion"),
        "section": block["section"],
        "start_line": start,
        "end_line": end,
        "old_start": old_start,
        "old_end": old_end,
        "new_start": new_start,
        "new_end": new_end,
        "lines_added": added,
        "lines_deleted": deleted,
    }
    if include_content:
        hunk["lines"] = lines
    return hunk


def extract_diff(git_args: Sequence[str] = (), repo: Optional[str] = None,
                 include_content: bool = True) -> dict:
    """Run ``git diff <git_args>`` and return the structured result (JSON-serialisable).

    Raises ``ExtractionError`` if git fails or the arguments change the output into
    something that is not a unified diff (e.g. ``--stat``, ``--name-only``).
    """
    git_args = list(git_args)

    # Pass 1: minimal hunks (-U0) with exact line ranges and section headings.
    patch = run_git_diff(git_args, 0, repo)
    parsed = parse_unified_diff(patch)
    if patch.strip() and not parsed:
        raise ExtractionError(
            "git output is not a unified diff; remove options such as --stat, "
            "--name-only or --raw from the arguments")

    # Pass 2: full context, only to learn each file's total number of lines.
    spans: dict[str, tuple[int, int]] = {}
    if any(f["blocks"] for f in parsed):
        for f in parse_unified_diff(run_git_diff(git_args, _FULL_CONTEXT, repo)):
            # A file with no hunk (binary, pure rename, mode change) has spans (0, 0):
            # that means "unknown", not "empty", so it must not be recorded.
            if f["old_span"] or f["new_span"]:
                spans[f["path"]] = (f["old_span"], f["new_span"])

    files, hunk_id = [], 0
    for f in parsed:
        old_total, new_total = spans.get(f["path"], (None, None))
        use_old = new_total == 0 and bool(old_total)
        total = old_total if use_old else new_total
        if total is None and f["status"] in ("added", "deleted") and not f["is_binary"]:
            total = 0  # empty file: git prints no hunk
        if f["status"] == "unmerged":
            total = None  # conflict: we don't parse it, so we don't know its length

        hunks = []
        for block in f["blocks"]:
            hunk = _build_hunk(block, total, use_old, include_content)
            hunks.append({"id": hunk_id, **hunk})
            hunk_id += 1

        files.append({
            "path": f["path"],
            "old_path": f["old_path"] if f["old_path"] != f["path"] else None,
            "status": f["status"],
            "is_binary": f["is_binary"],
            "total_lines": total,
            "lines_added": sum(h["lines_added"] for h in hunks),
            "lines_deleted": sum(h["lines_deleted"] for h in hunks),
            "hunks": hunks,
        })

    return {
        "schema_version": SCHEMA_VERSION,
        "git_args": git_args,
        "summary": {
            "files_changed": len(files),
            "hunks": hunk_id,
            "lines_added": sum(f["lines_added"] for f in files),
            "lines_deleted": sum(f["lines_deleted"] for f in files),
        },
        "files": files,
    }


# --------------------------------------------------------------------------- #
# 4. Branch graph
# --------------------------------------------------------------------------- #
BRANCH_SCHEMA_VERSION = "1.0"
_BASE_CANDIDATES = ("main", "master")
_MAX_BRANCH_COMMITS = 5000   # upper bound for max_commits
_MAX_BRANCH_STATS = 100      # ahead/behind cost two git calls per branch: cap them


def _list_refs(repo: Optional[str], include_remotes: bool) -> list[dict]:
    """Branches and tags (and remote branches on request) that point at a commit."""
    patterns = ["refs/heads", "refs/tags"] + (["refs/remotes"] if include_remotes else [])
    # %00 is a NUL byte: ref names may hold any character except a newline.
    fmt = "%(refname)%00%(objectname)%00%(objecttype)%00%(*objectname)%00%(*objecttype)"
    out = _git(["for-each-ref", f"--format={fmt}", *patterns], repo).stdout
    refs = []
    for line in out.decode("utf-8", errors="replace").split("\n"):
        if not line:
            continue
        refname, obj, otype, peeled, ptype = (line.split("\0") + [""] * 5)[:5]
        # An annotated tag points at a tag object: use the commit it peels to.
        commit = obj if otype == "commit" else (peeled if ptype == "commit" else "")
        if not commit:
            continue  # a tag of a tree or a blob: nothing to draw
        if refname.startswith("refs/heads/"):
            kind, name = "branch", refname[len("refs/heads/"):]
        elif refname.startswith("refs/tags/"):
            kind, name = "tag", refname[len("refs/tags/"):]
        else:
            kind, name = "remote", refname[len("refs/remotes/"):]
            if name.endswith("/HEAD"):
                continue  # origin/HEAD is an alias, not a branch
        refs.append({"refname": refname, "name": name, "type": kind, "commit": commit})
    return refs


def _read_commits(tips: Sequence[str], limit: int, repo: Optional[str]) -> tuple[list[dict], bool]:
    """Up to ``limit`` commits reachable from ``tips``, children before parents.

    Returns the commits and whether the history was cut at ``limit``.
    """
    if not tips:
        return [], False  # `git log --stdin` fails on a repository without commits
    fmt = "%H%x1f%P%x1f%an%x1f%aI%x1f%s"
    # --stdin: the tips are fed through a pipe, so many branches cannot overflow the
    # command line (Windows allows about 8000 characters).
    proc = _git(["log", "--stdin", "--topo-order", f"--max-count={limit + 1}", "-z",
                 f"--format={fmt}"], repo, input_text="\n".join(tips) + "\n")
    commits = []
    for record in proc.stdout.decode("utf-8", errors="replace").split("\0"):
        if record:
            sha, parents, author, date, subject = (record.split("\x1f") + [""] * 5)[:5]
            commits.append({"id": sha, "parents": parents.split(), "author": author,
                            "date": date, "subject": subject})
    # We asked for one more than `limit` just to learn whether history was cut.
    return commits[:limit], len(commits) > limit


def layout_graph(commits: Sequence[dict], refs_by_commit: dict[str, list[dict]],
                 head_commit: Optional[str] = None, base_commit: Optional[str] = None,
                 collapse: bool = True) -> tuple[list[dict], list[dict]]:
    """Turn commits into laid-out nodes and edges (see the module docstring).

    ``commits`` must be ordered newest first with every child before its parents
    (what ``git log --topo-order`` gives). Pure function: no git involved.
    """
    by_id = {c["id"]: c for c in commits}
    child_count = {c["id"]: 0 for c in commits}
    for c in commits:
        for parent in c["parents"]:
            if parent in child_count:
                child_count[parent] += 1

    def roles_of(c: dict) -> list[str]:
        roles = []
        n = child_count[c["id"]]
        if n == 0:
            roles.append("tip")
        if n > 1:
            roles.append("fork")
        if len(c["parents"]) > 1:
            roles.append("merge")
        if not c["parents"]:
            roles.append("root")
        if any(p not in by_id for p in c["parents"]):
            roles.append("boundary")
        return roles

    roles = {c["id"]: roles_of(c) for c in commits}
    # A commit that is none of these has exactly one parent (inside the window) and
    # one child: it can be folded into the edge between its neighbours.
    kept = [c for c in commits
            if not collapse or roles[c["id"]] or c["id"] in refs_by_commit
            or c["id"] == head_commit]
    row_of = {c["id"]: row for row, c in enumerate(kept)}

    edges = []
    for c in kept:
        for index, parent in enumerate(c["parents"]):
            if parent not in by_id:
                continue  # beyond max_commits: shown as a "boundary" role instead
            hidden = 0
            while parent not in row_of:          # fold a run of plain commits
                hidden += 1
                parent = by_id[parent]["parents"][0]
            edges.append({
                "from_row": row_of[c["id"]], "to_row": row_of[parent], "lane": 0,
                "type": "first_parent" if index == 0 else "merge", "hidden_commits": hidden,
            })

    # Lane assignment, as `git log --graph` does it: lanes[i] is the row that the line
    # in column i is heading to. A node takes the leftmost column whose line ends at
    # it (several lines may converge); its first parent continues in that column and
    # every other parent gets a column of its own.
    base_row = row_of.get(base_commit) if base_commit else None
    out_edges: dict[int, list[dict]] = {}
    for e in edges:
        out_edges.setdefault(e["from_row"], []).append(e)
    lanes: list[Optional[int]] = [None]

    def free_lane(first: int) -> int:
        for i in range(first, len(lanes)):
            if lanes[i] is None:
                return i
        lanes.append(None)
        return len(lanes) - 1

    node_lane = []
    for row in range(len(kept)):
        # Until the base branch's tip is placed, column 0 stays free for it: the base
        # line is then always the leftmost, whichever tip happens to be the newest.
        first = 1 if base_row is not None and row < base_row else 0
        waiting = [i for i, target in enumerate(lanes) if target == row]
        if row == base_row:
            lane = 0
        elif waiting:
            lane = waiting[0]
        else:
            lane = free_lane(first)
        for i in waiting:
            lanes[i] = None
        node_lane.append(lane)
        own: set[int] = set()
        for k, e in enumerate(out_edges.get(row, [])):
            if k == 0:
                track = lane
            else:
                # Join a line already heading to that parent, but never one of this
                # node's own edges: two edges to the same parent (a merged branch
                # whose commits were folded) must stay visibly apart.
                same = [i for i, target in enumerate(lanes)
                        if target == e["to_row"] and i not in own]
                track = same[0] if same else free_lane(first)
            lanes[track] = e["to_row"]
            e["lane"] = track
            own.add(track)

    nodes = [{
        "row": row, "lane": node_lane[row], "id": c["id"][:7], "full_id": c["id"],
        "roles": roles[c["id"]], "refs": refs_by_commit.get(c["id"], []),
        "is_head": c["id"] == head_commit, "parent_count": len(c["parents"]),
        "subject": c["subject"], "author": c["author"], "date": c["date"],
    } for row, c in enumerate(kept)]
    return nodes, edges


def extract_branches(repo: Optional[str] = None, base: Optional[str] = None,
                     only_branches: Optional[Sequence[str]] = None, max_commits: int = 200,
                     include_remotes: bool = False, collapse: bool = True) -> dict:
    """Describe how the branches of a repository relate, laid out for drawing.

    ``base`` is the reference branch (default: ``main`` or ``master`` if they exist).
    ``only_branches`` limits the graph to those local branches plus the base; tags
    still label the commits they point at. ``max_commits`` bounds how much history
    is read. Raises ``ExtractionError`` on a git failure or an unknown branch name.
    """
    max_commits = max(1, min(int(max_commits), _MAX_BRANCH_COMMITS))
    all_refs = _list_refs(repo, include_remotes)
    branches = [r for r in all_refs if r["type"] == "branch"]
    local = {r["name"]: r for r in branches}

    current = _git(["symbolic-ref", "-q", "--short", "HEAD"], repo,
                   ok=(0, 1)).stdout.decode("utf-8", errors="replace").strip() or None
    head_commit = _git(["rev-parse", "--verify", "-q", "HEAD^{commit}"], repo,
                       ok=(0, 1)).stdout.decode("utf-8", errors="replace").strip() or None

    if base is None:
        base = next((name for name in _BASE_CANDIDATES if name in local), None)
    base_ref = None
    if base is not None:
        base_ref = local.get(base) or next(
            (r for r in all_refs if r["type"] == "remote" and r["name"] == base), None)
        if base_ref is None:
            raise ExtractionError(f"unknown base branch: {base!r}")

    if only_branches:
        for name in only_branches:
            if name not in local:
                raise ExtractionError(f"unknown branch: {name!r}")
        wanted = set(only_branches) | ({base} if base in local else set())
        tip_refs = [r for r in branches if r["name"] in wanted]
        if base_ref is not None and base_ref not in tip_refs:
            tip_refs.append(base_ref)  # a remote base
    else:
        wanted = set(local)
        tip_refs = list(all_refs)
    tips = [r["refname"] for r in tip_refs]
    if current is None and head_commit is not None:
        tips.append(head_commit)  # detached HEAD

    commits, truncated = _read_commits(tips, max_commits, repo)
    in_window = {c["id"] for c in commits}
    order = {"branch": 0, "remote": 1, "tag": 2}
    refs_by_commit: dict[str, list[dict]] = {}
    for r in sorted(all_refs, key=lambda r: (order[r["type"]], r["name"] != current, r["name"])):
        if r["commit"] in in_window:
            refs_by_commit.setdefault(r["commit"], []).append({
                "name": r["name"], "type": r["type"],
                "is_head": r["type"] == "branch" and r["name"] == current,
            })

    nodes, edges = layout_graph(commits, refs_by_commit, head_commit,
                                base_ref["commit"] if base_ref else None, collapse)

    node_of = {n["full_id"]: n for n in nodes}
    shown = sorted((r for r in branches if r["name"] in wanted),
                   key=lambda r: (r["name"] != base, r["name"] != current, r["name"]))
    records = []
    for index, r in enumerate(shown):
        is_base = base_ref is not None and r["refname"] == base_ref["refname"]
        ahead = behind = fork = None
        if base_ref is not None and index < _MAX_BRANCH_STATS:
            if is_base:
                ahead = behind = 0
            else:
                counts = _git(["rev-list", "--left-right", "--count",
                               f"{base_ref['refname']}...{r['refname']}"], repo).stdout.split()
                behind, ahead = int(counts[0]), int(counts[1])  # left side = only on base
                merge_base = _git(["merge-base", base_ref["refname"], r["refname"]], repo,
                                  ok=(0, 1)).stdout.decode("utf-8", errors="replace").strip()
                fork = merge_base[:7] or None  # None: unrelated histories
        node = node_of.get(r["commit"])
        records.append({
            "name": r["name"], "tip": r["commit"][:7],
            "row": node["row"] if node else None, "lane": node["lane"] if node else None,
            "is_base": is_base, "is_head": r["name"] == current,
            "ahead": ahead, "behind": behind,
            "merged_into_base": None if ahead is None or is_base else ahead == 0,
            "fork_point": fork,
        })

    return {
        "schema_version": BRANCH_SCHEMA_VERSION,
        "kind": "branch_graph",
        "base": base_ref["name"] if base_ref else None,
        "head": current,
        "detached": current is None and head_commit is not None,
        "collapsed": collapse,
        "truncated": truncated,
        "summary": {
            "branches": len(records),
            "tags": sum(1 for n in nodes for r in n["refs"] if r["type"] == "tag"),
            "commits_scanned": len(commits),
            "nodes": len(nodes),
            "lanes": 1 + max([n["lane"] for n in nodes] + [e["lane"] for e in edges], default=-1),
        },
        "nodes": nodes,
        "edges": edges,
        "branches": records,
    }


# --------------------------------------------------------------------------- #
# 5. Command line
# --------------------------------------------------------------------------- #
_OWN_OPTIONS_WITH_VALUE = {"--repo", "-o", "--output", "--base", "--max-commits"}
_OWN_FLAGS = {"--no-content", "--branches", "--no-collapse", "--remotes", "-h", "--help"}


def _split_argv(argv: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split ``argv`` into this script's options and the arguments for ``git diff``
    (or the branch names, with ``--branches``).

    Our options must come first; everything from the first unknown token on goes to
    git untouched. argparse's REMAINDER can't do this: it rejects git options such as
    ``--staged`` that appear after one of our options.
    """
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _OWN_OPTIONS_WITH_VALUE:
            i += 2
        elif tok in _OWN_FLAGS or tok.startswith(
                ("--repo=", "--output=", "--base=", "--max-commits=")):
            i += 1
        else:
            break
    own, rest = list(argv[:i]), list(argv[i:])
    if rest[:1] == ["--"]:  # optional separator between our options and git's
        rest = rest[1:]
    return own, rest


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        usage="%(prog)s [--repo PATH] [-o FILE] [--no-content] [GIT_DIFF_ARGS ...]\n"
              "       %(prog)s --branches [--repo PATH] [-o FILE] [--base BRANCH] "
              "[--max-commits N] [--no-collapse] [--remotes] [BRANCH ...]",
        description="Run `git diff` and print the changes as JSON for the Dot Pad pipeline, "
                    "or (with --branches) describe how the branches relate.",
        epilog="Everything after this script's own options is passed to `git diff`, "
               "e.g.: extraction_json.py --repo . main...feature-branch. "
               "With --branches it is a list of branch names to show instead.",
        allow_abbrev=False,
    )
    parser.add_argument("--repo", help="path of the git repository (default: current directory)")
    parser.add_argument("-o", "--output", help="write the JSON to this file instead of stdout")
    parser.add_argument("--no-content", action="store_true",
                        help="omit the text of the changed lines (much smaller output)")
    parser.add_argument("--branches", action="store_true",
                        help="output the branch graph instead of a diff")
    parser.add_argument("--base", help="with --branches: reference branch (default: main/master)")
    parser.add_argument("--max-commits", type=int, default=200,
                        help="with --branches: how much history to read (default: 200)")
    parser.add_argument("--no-collapse", action="store_true",
                        help="with --branches: one node per commit instead of folding plain runs")
    parser.add_argument("--remotes", action="store_true",
                        help="with --branches: also show remote-tracking branches")

    own, rest = _split_argv(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(own)
    if not args.branches and (args.base or args.no_collapse or args.remotes
                              or args.max_commits != 200):
        parser.error("--base, --max-commits, --no-collapse and --remotes need --branches")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles default to a legacy code page

    try:
        if args.branches:
            result = extract_branches(
                repo=args.repo, base=args.base, only_branches=rest or None,
                max_commits=args.max_commits, include_remotes=args.remotes,
                collapse=not args.no_collapse)
        else:
            result = extract_diff(rest, repo=args.repo, include_content=not args.no_content)
    except ExtractionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
