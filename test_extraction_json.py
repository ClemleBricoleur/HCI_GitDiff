"""Tests for extraction_json.

They build small real git repositories in a temp directory, because the point of the
module is how it interprets what git actually prints.

Run with:  python -m unittest -v
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import extraction_json as ej

TEN = "".join(f"l{i}\n" for i in range(1, 11))  # l1 ... l10


class GitRepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        # Isolate from the developer's own git configuration.
        patcher = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
        })
        patcher.start()
        self.addCleanup(patcher.stop)
        self.git("init", "-q", "-b", "main")

    # -- helpers ----------------------------------------------------------- #
    def git(self, *args, check=True):
        return subprocess.run(["git", *args], cwd=self.repo, check=check,
                              capture_output=True, text=True)

    def write(self, rel, content, binary=False):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if binary:
            path.write_bytes(content)
        else:
            with open(path, "w", encoding="utf-8", newline="") as fh:  # keep \r\n as given
                fh.write(content)

    def commit(self, message="c"):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def extract(self, *git_args, **kwargs):
        return ej.extract_diff(list(git_args), repo=str(self.repo), **kwargs)

    def only_hunk(self, result):
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual(len(result["files"][0]["hunks"]), 1)
        return result["files"][0]["hunks"][0]


class HunkGeometry(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", TEN)
        self.commit("base")

    def test_modification(self):
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        result = self.extract()
        f = result["files"][0]
        h = self.only_hunk(result)
        self.assertEqual((f["path"], f["status"], f["total_lines"]), ("a.txt", "modified", 10))
        self.assertEqual(h["type"], "modification")
        self.assertEqual((h["old_start"], h["old_end"], h["new_start"], h["new_end"]), (5, 5, 5, 5))
        self.assertEqual((h["start_line"], h["end_line"]), (5, 5))
        self.assertEqual((h["lines_added"], h["lines_deleted"]), (1, 1))
        self.assertEqual(h["lines"], [
            {"type": "deletion", "old_line": 5, "new_line": None, "text": "l5"},
            {"type": "addition", "old_line": None, "new_line": 5, "text": "L5"},
        ])

    def test_pure_addition(self):
        self.write("a.txt", TEN.replace("l2\n", "l2\nx1\nx2\nx3\n"))
        h = self.only_hunk(self.extract())
        self.assertEqual(h["type"], "addition")
        self.assertEqual((h["new_start"], h["new_end"]), (3, 5))
        self.assertEqual((h["old_start"], h["old_end"]), (None, None))
        self.assertEqual((h["start_line"], h["end_line"]), (3, 5))

    def test_pure_deletion_is_anchored_on_the_line_that_follows(self):
        self.write("a.txt", TEN.replace("l4\nl5\nl6\n", ""))
        result = self.extract()
        h = self.only_hunk(result)
        self.assertEqual(result["files"][0]["total_lines"], 7)
        self.assertEqual(h["type"], "deletion")
        self.assertEqual((h["old_start"], h["old_end"]), (4, 6))
        self.assertEqual((h["new_start"], h["new_end"]), (None, None))
        self.assertEqual((h["start_line"], h["end_line"]), (4, 4))  # new line 4 is "l7"

    def test_deletion_at_end_is_clamped_to_last_line(self):
        self.write("a.txt", TEN.replace("l9\nl10\n", ""))
        result = self.extract()
        h = self.only_hunk(result)
        self.assertEqual(result["files"][0]["total_lines"], 8)
        self.assertEqual((h["old_start"], h["old_end"]), (9, 10))
        self.assertEqual((h["start_line"], h["end_line"]), (8, 8))

    def test_deletion_at_start(self):
        self.write("a.txt", TEN.replace("l1\nl2\n", ""))
        h = self.only_hunk(self.extract())
        self.assertEqual((h["old_start"], h["old_end"]), (1, 2))
        self.assertEqual((h["start_line"], h["end_line"]), (1, 1))

    def test_hunks_are_minimal_and_ordered_with_global_ids(self):
        self.write("b.txt", TEN)
        self.commit("b")
        self.write("a.txt", TEN.replace("l2\n", "L2\n").replace("l8\n", "L8\n"))
        self.write("b.txt", TEN.replace("l5\n", ""))
        result = self.extract()
        self.assertEqual([f["path"] for f in result["files"]], ["a.txt", "b.txt"])
        ids = [h["id"] for f in result["files"] for h in f["hunks"]]
        self.assertEqual(ids, [0, 1, 2])
        self.assertEqual([h["start_line"] for h in result["files"][0]["hunks"]], [2, 8])
        self.assertEqual(result["summary"], {
            "files_changed": 2, "hunks": 3, "lines_added": 2, "lines_deleted": 3})

    def test_include_content_false_omits_lines(self):
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        h = self.only_hunk(self.extract(include_content=False))
        self.assertNotIn("lines", h)
        self.assertEqual(h["lines_added"], 1)

    def test_section_heading_is_the_enclosing_function(self):
        py = "def foo():\n    a = 1\n    b = 2\n\ndef bar():\n    x = 1\n    y = 2\n"
        self.write("m.py", py)
        self.commit("py")
        self.write("m.py", py.replace("y = 2", "y = 3"))
        self.assertEqual(self.only_hunk(self.extract())["section"], "def bar():")


class FileStatuses(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", TEN)
        self.commit("base")

    def test_new_file(self):
        self.write("b.txt", "x\ny\nz\n")
        self.git("add", "b.txt")
        result = self.extract("--staged")
        f, h = result["files"][0], self.only_hunk(result)
        self.assertEqual((f["status"], f["old_path"], f["total_lines"]), ("added", None, 3))
        self.assertEqual((h["type"], h["start_line"], h["end_line"]), ("addition", 1, 3))

    def test_deleted_file_uses_old_coordinates(self):
        (self.repo / "a.txt").unlink()
        result = self.extract()
        f, h = result["files"][0], self.only_hunk(result)
        self.assertEqual((f["status"], f["total_lines"]), ("deleted", 10))
        self.assertEqual((h["type"], h["start_line"], h["end_line"]), ("deletion", 1, 10))

    def test_emptied_file_uses_old_coordinates(self):
        self.write("a.txt", "")
        result = self.extract()
        f, h = result["files"][0], self.only_hunk(result)
        self.assertEqual((f["status"], f["total_lines"]), ("modified", 10))
        self.assertEqual((h["start_line"], h["end_line"]), (1, 10))

    def test_rename_with_edit(self):
        self.git("mv", "a.txt", "c.txt")
        self.write("c.txt", TEN.replace("l5\n", "L5\n"))
        self.git("add", "-A")
        result = self.extract("--staged")
        f = result["files"][0]
        self.assertEqual((f["status"], f["old_path"], f["path"]), ("renamed", "a.txt", "c.txt"))
        self.assertEqual(self.only_hunk(result)["start_line"], 5)

    def test_pure_rename_has_no_hunks(self):
        self.git("mv", "a.txt", "c.txt")
        f = self.extract("--staged")["files"][0]
        self.assertEqual((f["status"], f["old_path"], f["path"], f["hunks"]),
                         ("renamed", "a.txt", "c.txt", []))
        self.assertIsNone(f["total_lines"])

    def test_binary_file(self):
        self.write("img.bin", b"\x00\x01\x02" * 10, binary=True)
        self.commit("bin")
        self.write("img.bin", b"\x00\x09\x02" * 10, binary=True)
        f = self.extract()["files"][0]
        self.assertTrue(f["is_binary"])
        self.assertEqual(f["hunks"], [])
        self.assertIsNone(f["total_lines"])

    def test_empty_new_file(self):
        self.write("empty.txt", "")
        self.git("add", "empty.txt")
        f = self.extract("--staged")["files"][0]
        self.assertEqual((f["path"], f["status"], f["total_lines"], f["hunks"]),
                         ("empty.txt", "added", 0, []))

    def test_paths_with_spaces_and_unicode(self):
        self.write("my dir/with space.txt", TEN)
        self.write("한글 파일.txt", "안녕\n")
        self.commit("odd names")
        self.write("my dir/with space.txt", TEN.replace("l3\n", "L3\n"))
        self.write("한글 파일.txt", "안녕하세요\n")
        self.write("empty file.txt", "")
        self.git("add", "-A")
        result = self.extract("--staged")
        by_path = {f["path"]: f for f in result["files"]}
        self.assertEqual(set(by_path), {"my dir/with space.txt", "한글 파일.txt", "empty file.txt"})
        self.assertEqual(by_path["한글 파일.txt"]["hunks"][0]["lines"][1]["text"], "안녕하세요")
        self.assertEqual(by_path["empty file.txt"]["status"], "added")

    def test_merge_conflict_is_reported_as_unmerged(self):
        self.git("checkout", "-q", "-b", "other")
        self.write("a.txt", TEN.replace("l5\n", "OTHER\n"))
        self.commit("other")
        self.git("checkout", "-q", "main")
        self.write("a.txt", TEN.replace("l5\n", "MAIN\n"))
        self.commit("main")
        self.git("merge", "other", check=False)
        result = self.extract()
        f = result["files"][0]
        self.assertEqual((f["path"], f["status"], f["hunks"]), ("a.txt", "unmerged", []))

    def test_staged_diff_in_the_middle_of_a_conflict(self):
        # `git diff --staged` prints only "* Unmerged path a.txt" for the conflict.
        # It used to be rejected as "not a unified diff".
        self.git("checkout", "-q", "-b", "other")
        self.write("a.txt", TEN.replace("l5\n", "OTHER\n"))
        self.write("new.txt", "x\ny\n")
        self.commit("other")
        self.git("checkout", "-q", "main")
        self.write("a.txt", TEN.replace("l5\n", "MAIN\n"))
        self.commit("main")
        self.git("merge", "other", check=False)
        files = {f["path"]: f for f in self.extract("--staged")["files"]}
        self.assertEqual((files["a.txt"]["status"], files["a.txt"]["hunks"],
                          files["a.txt"]["total_lines"]), ("unmerged", [], None))
        self.assertEqual(files["new.txt"]["status"], "added")   # the clean part still parses

    def test_files_without_hunks_have_null_total_lines_next_to_text_changes(self):
        # Regression: next to a file with hunks they used to report total_lines 0.
        self.write("img.bin", b"\x00\x01\x02" * 10, binary=True)
        self.write("run.sh", "echo hi\n")
        self.commit("more files")
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        self.write("img.bin", b"\x00\x09\x02" * 10, binary=True)
        self.git("add", "-A")
        self.git("update-index", "--chmod=+x", "run.sh")   # a mode-only change
        files = {f["path"]: f for f in self.extract("--staged")["files"]}
        self.assertEqual(files["a.txt"]["total_lines"], 10)
        for path in ("img.bin", "run.sh"):
            self.assertIsNone(files[path]["total_lines"], path)
            self.assertEqual(files[path]["hunks"], [], path)
        self.assertTrue(files["img.bin"]["is_binary"])


class ContentEdgeCases(GitRepoCase):
    def test_content_that_looks_like_diff_headers(self):
        old = "keep\n-- sql comment\n++ plus\n@@ -1 +1 @@ fake\ndiff --git a/x b/x\nend\n"
        self.write("t.txt", old)
        self.commit("tricky")
        self.write("t.txt", "keep\nend\n")
        result = self.extract()
        f = result["files"][0]
        self.assertEqual(f["path"], "t.txt")
        self.assertEqual(len(result["files"]), 1)
        self.assertEqual([l["text"] for l in self.only_hunk(result)["lines"]],
                         ["-- sql comment", "++ plus", "@@ -1 +1 @@ fake", "diff --git a/x b/x"])

    def test_crlf_is_stripped_and_exotic_separators_do_not_split_lines(self):
        self.write("w.txt", "a\r\nbc\r\nd\x0ce\r\n")
        self.commit("crlf")
        self.write("w.txt", "a\r\nBC\r\nd\x0ce\r\n")
        result = self.extract()
        self.assertEqual(result["files"][0]["total_lines"], 3)
        texts = [l["text"] for l in self.only_hunk(result)["lines"]]
        self.assertEqual(texts, ["bc", "BC"])

    def test_no_newline_at_end_of_file(self):
        self.write("n.txt", "a\nb")
        self.commit("nonl")
        self.write("n.txt", "a\nc")
        result = self.extract()
        h = self.only_hunk(result)
        self.assertEqual(result["files"][0]["total_lines"], 2)
        self.assertEqual((h["type"], h["start_line"], h["end_line"]), ("modification", 2, 2))
        self.assertEqual([l["text"] for l in h["lines"]], ["b", "c"])


class GitInvocation(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", TEN)
        self.write("other.txt", TEN)
        self.commit("base")

    def test_between_two_branches_and_path_filter(self):
        self.git("checkout", "-q", "-b", "feature")
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        self.write("other.txt", TEN.replace("l1\n", ""))
        self.commit("feature")
        result = self.extract("main", "feature")
        self.assertEqual([f["path"] for f in result["files"]], ["a.txt", "other.txt"])
        self.assertEqual(result["git_args"], ["main", "feature"])
        only_a = self.extract("main", "feature", "--", "a.txt")
        self.assertEqual([f["path"] for f in only_a["files"]], ["a.txt"])

    def test_staged_and_unstaged_are_separate(self):
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        self.git("add", "a.txt")
        self.write("other.txt", TEN.replace("l6\n", "L6\n"))
        self.assertEqual([f["path"] for f in self.extract("--staged")["files"]], ["a.txt"])
        self.assertEqual([f["path"] for f in self.extract()["files"]], ["other.txt"])

    def test_three_dots_shows_only_what_the_branch_changed(self):
        # What a GitHub pull request shows. With two dots, whatever landed on main
        # after the fork appears as if the branch had undone it.
        self.git("checkout", "-q", "-b", "feature")
        self.write("a.txt", TEN + "extra\n")
        self.commit("feature")
        self.git("checkout", "-q", "main")
        self.write("other.txt", TEN.replace("l1\n", ""))
        self.commit("main moves on")
        three = self.extract("main...feature")
        two = self.extract("main", "feature")
        self.assertEqual([f["path"] for f in three["files"]], ["a.txt"])
        self.assertEqual([f["path"] for f in two["files"]], ["a.txt", "other.txt"])

    def test_no_changes(self):
        result = self.extract()
        self.assertEqual(result["files"], [])
        self.assertEqual(result["summary"]["hunks"], 0)

    def test_user_config_cannot_change_the_format(self):
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        # mnemonicPrefix makes git print i/ and w/ instead of a/ and b/; noprefix drops
        # them. Each one separately, because they would mask each other.
        for key in ("diff.mnemonicPrefix", "diff.noprefix", "color.ui"):
            with self.subTest(config=key):
                self.git("config", key, "always" if key == "color.ui" else "true")
                try:
                    f = self.extract()["files"][0]
                    self.assertEqual(f["path"], "a.txt")
                    self.assertEqual(f["old_path"], None)
                    self.assertEqual(f["hunks"][0]["lines"][1]["text"], "L5")
                finally:
                    self.git("config", "--unset", key)

    def test_errors(self):
        with self.assertRaises(ej.ExtractionError):
            self.extract("no-such-branch")
        with self.assertRaises(ej.ExtractionError):
            ej.extract_diff([], repo=str(self.repo / "does-not-exist"))
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))
        with self.assertRaises(ej.ExtractionError):
            self.extract("--name-only")
        with self.assertRaises(ej.ExtractionError):
            self.extract("--quiet")


class CommandLine(GitRepoCase):
    def setUp(self):
        super().setUp()
        self.write("a.txt", TEN)
        self.commit("base")
        self.write("a.txt", TEN.replace("l5\n", "L5\n"))

    def test_writes_json_file(self):
        out = self.repo.parent / (self.repo.name + "-out.json")
        self.addCleanup(lambda: out.unlink(missing_ok=True))
        self.assertEqual(ej.main(["--repo", str(self.repo), "-o", str(out), "--no-content"]), 0)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["schema_version"], ej.SCHEMA_VERSION)
        self.assertNotIn("lines", data["files"][0]["hunks"][0])

    def test_git_options_after_own_options(self):
        self.git("add", "-A")
        out = self.repo.parent / (self.repo.name + "-staged.json")
        self.addCleanup(lambda: out.unlink(missing_ok=True))
        self.assertEqual(ej.main(["--repo", str(self.repo), "-o", str(out), "--staged"]), 0)
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["git_args"], ["--staged"])

    def test_error_returns_nonzero(self):
        self.assertEqual(ej.main(["--repo", str(self.repo), "no-such-branch"]), 1)


class ParserWithoutGit(unittest.TestCase):
    """Hand-written diff text: pins the parser's behaviour independently of git."""

    def test_rename_with_spaces_and_context_lines(self):
        text = "\n".join([
            "diff --git a/old name.txt b/new name.txt",
            "similarity index 80%",
            "rename from old name.txt",
            "rename to new name.txt",
            "index 111..222 100644",
            "--- a/old name.txt\t",
            "+++ b/new name.txt\t",
            "@@ -1,4 +1,4 @@ heading",
            " keep",
            "-gone",
            "+new",
            " keep",
            "-gone2",
            "+new2",
            "",
        ])
        (f,) = ej.parse_unified_diff(text)
        self.assertEqual((f["old_path"], f["path"], f["status"]),
                         ("old name.txt", "new name.txt", "renamed"))
        # A context line splits the +/- lines into two runs.
        self.assertEqual([(b["old_first"], b["new_first"]) for b in f["blocks"]], [(2, 2), (4, 4)])
        self.assertEqual((f["old_span"], f["new_span"]), (4, 4))


if __name__ == "__main__":
    unittest.main()
