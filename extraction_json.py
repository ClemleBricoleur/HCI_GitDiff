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

Usage (from Python, e.g. a FastAPI endpoint)::

    from extraction_json import extract_diff
    data = extract_diff(["main", "feature-branch"], repo="/path/to/repo")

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
  pure renames, mode-only changes).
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


class ExtractionError(Exception):
    """Raised when git fails or its output cannot be interpreted."""


# --------------------------------------------------------------------------- #
# 1. Running git
# --------------------------------------------------------------------------- #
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

    cmd = [
        "git",
        "-c", "core.quotepath=false",  # keep non-ASCII file names readable
        "diff", *head, *_FORMAT_FLAGS, f"--unified={context}", *tail,
    ]
    # Read-only tool: don't let git opportunistically rewrite .git/index.
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}

    if repo is not None and not Path(repo).is_dir():
        raise ExtractionError(f"repository path does not exist: {repo}")
    try:
        proc = subprocess.run(cmd, cwd=repo, env=env, capture_output=True)
    except FileNotFoundError as exc:
        raise ExtractionError("the `git` executable was not found in PATH") from exc

    # Exit code 1 + output is how `--exit-code` says "there are differences".
    if proc.returncode != 0 and not (proc.returncode == 1 and proc.stdout):
        message = proc.stderr.decode("utf-8", errors="replace").strip()
        if not message:
            message = "no output (are you passing --quiet?)"
        raise ExtractionError(f"git diff failed (exit {proc.returncode}): {message}")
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

    # NOT str.splitlines(): that would also split on \x0b, \x0c, , ... which
    # can legitimately appear inside source lines.
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            flush()
            cur = _new_file(_header_path(line[len("diff --git "):]))
            files.append(cur)
            in_hunk, skipping = False, False
            continue
        if line.startswith(("diff --cc ", "diff --combined ")):
            # Merge conflict. Reported so it isn't silently lost, but not parsed.
            flush()
            cur = _new_file(line.split(" ", 2)[2])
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
            spans[f["path"]] = (f["old_span"], f["new_span"])

    files, hunk_id = [], 0
    for f in parsed:
        old_total, new_total = spans.get(f["path"], (None, None))
        use_old = new_total == 0 and bool(old_total)
        total = old_total if use_old else new_total
        if total is None and f["status"] in ("added", "deleted") and not f["is_binary"]:
            total = 0  # empty file: git prints no hunk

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
# 4. Command line
# --------------------------------------------------------------------------- #
_OWN_OPTIONS_WITH_VALUE = {"--repo", "-o", "--output"}
_OWN_FLAGS = {"--no-content", "-h", "--help"}


def _split_argv(argv: Sequence[str]) -> tuple[list[str], list[str]]:
    """Split ``argv`` into this script's options and the arguments for ``git diff``.

    Our options must come first; everything from the first unknown token on goes to
    git untouched. argparse's REMAINDER can't do this: it rejects git options such as
    ``--staged`` that appear after one of our options.
    """
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in _OWN_OPTIONS_WITH_VALUE:
            i += 2
        elif tok in _OWN_FLAGS or tok.startswith(("--repo=", "--output=")):
            i += 1
        else:
            break
    own, rest = list(argv[:i]), list(argv[i:])
    if rest[:1] == ["--"]:  # optional separator between our options and git's
        rest = rest[1:]
    return own, rest


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        usage="%(prog)s [--repo PATH] [-o FILE] [--no-content] [GIT_DIFF_ARGS ...]",
        description="Run `git diff` and print the changes as JSON for the Dot Pad pipeline.",
        epilog="Everything after this script's own options is passed to `git diff`, "
               "e.g.: extraction_json.py --repo . main feature-branch",
        allow_abbrev=False,
    )
    parser.add_argument("--repo", help="path of the git repository (default: current directory)")
    parser.add_argument("-o", "--output", help="write the JSON to this file instead of stdout")
    parser.add_argument("--no-content", action="store_true",
                        help="omit the text of the changed lines (much smaller output)")

    own, git_args = _split_argv(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(own)

    try:
        result = extract_diff(git_args, repo=args.repo, include_content=not args.no_content)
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
