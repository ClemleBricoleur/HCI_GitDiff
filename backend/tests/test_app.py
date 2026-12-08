"""Exercise the HTTP contract against real, isolated temporary Git repositories.

Run from the project root with ``python -m unittest backend.tests.test_app -v``.
Joshua's extractor is used as the reference so API integration cannot silently
rename, wrap, or drop fields from the shared JSON format.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient

from backend.app import create_app
from extraction_json import ExtractionError, extract_diff


class DiffApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name) / "repo"
        self.repo.mkdir()
        environment = mock.patch.dict(os.environ, {
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_AUTHOR_NAME": "API Test",
            "GIT_AUTHOR_EMAIL": "api-test@example.invalid",
            "GIT_COMMITTER_NAME": "API Test",
            "GIT_COMMITTER_EMAIL": "api-test@example.invalid",
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.git("init", "-q", "-b", "main")
        self.write("a.txt", "first\nsecond\nthird\n")
        self.write("b.txt", "one\ntwo\n")
        self.commit("initial")
        self.client = self.make_client(self.repo)

    def make_client(self, repo):
        client = TestClient(create_app(
            repo_path=repo, allowed_origins=["http://localhost:5173"]
        ))
        self.addCleanup(client.close)
        return client

    def git(self, *args):
        result = subprocess.run(
            ["git", *args], cwd=self.repo, check=True,
            capture_output=True, text=True, encoding="utf-8",
        )
        return result.stdout.strip()

    def write(self, name, content):
        with (self.repo / name).open("w", encoding="utf-8", newline="") as stream:
            stream.write(content)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def assert_diff(self, response, git_args=(), include_content=True):
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), extract_diff(
            git_args, repo=str(self.repo), include_content=include_content
        ))
        self.assertEqual(response.headers.get("cache-control"), "no-store")
        return response.json()

    def test_health_and_demo_are_available(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok", "schema_version": "1.0"})
        demo = self.client.get("/demo")
        self.assertEqual(demo.status_code, 200)
        self.assertIn("text/html", demo.headers["content-type"])
        self.assertIn("/api/diff", demo.text)

    def test_default_unstaged_preserves_the_complete_json(self):
        self.write("a.txt", "first\nchanged\nthird\nextra\n")
        data = self.assert_diff(self.client.get("/api/diff"))
        self.assertEqual(data["git_args"], [])
        self.assertEqual(data["files"][0]["path"], "a.txt")
        self.assertEqual(data["summary"]["lines_added"], 2)

    def test_staged_and_unstaged_changes_stay_separate(self):
        self.write("a.txt", "staged\nsecond\nthird\n")
        self.git("add", "a.txt")
        self.write("b.txt", "one\nunstaged\n")
        staged = self.assert_diff(
            self.client.get("/api/diff", params={"mode": "staged"}), ["--staged"]
        )
        unstaged = self.assert_diff(self.client.get("/api/diff"))
        self.assertEqual([item["path"] for item in staged["files"]], ["a.txt"])
        self.assertEqual([item["path"] for item in unstaged["files"]], ["b.txt"])

    def test_compare_resolves_branches_and_preserves_extractor_output(self):
        base = self.git("rev-parse", "main")
        self.git("checkout", "-q", "-b", "feature")
        self.write("a.txt", "first\nfeature\nthird\n")
        self.write("added.txt", "new file\n")
        self.commit("feature change")
        head = self.git("rev-parse", "feature")
        # Uncommitted work must not leak into a comparison between commits.
        self.write("b.txt", "uncommitted\n")
        response = self.client.get("/api/diff", params={
            "mode": "compare", "base": "main", "head": "feature",
        })
        data = self.assert_diff(response, [base, head])
        self.assertEqual(data["git_args"], [base, head])
        self.assertEqual([item["path"] for item in data["files"]], ["a.txt", "added.txt"])

    def test_content_can_be_omitted_without_changing_geometry(self):
        self.write("a.txt", "first\nchanged\nthird\n")
        data = self.assert_diff(
            self.client.get("/api/diff", params={"include_content": "false"}),
            include_content=False,
        )
        hunk = data["files"][0]["hunks"][0]
        self.assertNotIn("lines", hunk)
        self.assertEqual((hunk["start_line"], hunk["end_line"]), (2, 2))

    def test_clean_repository_returns_empty_json_not_an_error(self):
        for mode, args in (("unstaged", []), ("staged", ["--staged"])):
            with self.subTest(mode=mode):
                data = self.assert_diff(self.client.get("/api/diff", params={"mode": mode}), args)
                self.assertEqual(data["files"], [])
                self.assertEqual(data["summary"], {
                    "files_changed": 0, "hunks": 0, "lines_added": 0, "lines_deleted": 0,
                })

    def test_invalid_query_combinations_are_rejected(self):
        cases = [
            {"mode": "invalid"},
            {"include_content": "not-a-boolean"},
            {"mode": "compare"},
            {"mode": "compare", "base": "main"},
            {"mode": "compare", "head": "main"},
            {"mode": "compare", "base": "", "head": "main"},
            {"mode": "compare", "base": "main", "head": "   "},
            {"base": "main"},
            {"mode": "unstaged", "head": "main"},
            {"mode": "staged", "base": "main", "head": "main"},
            {"repo": "../other-repository"},
            {"path": "../other-file.txt"},
            {"git_args": "--output=api-test-leak.txt"},
        ]
        for params in cases:
            with self.subTest(params=params):
                response = self.client.get("/api/diff", params=params)
                self.assertEqual(response.status_code, 422, response.text)

    def test_unknown_refs_blobs_and_option_injection_are_rejected(self):
        for reference in ("no-such-branch", "HEAD:a.txt", "--output=api-test-leak.txt", "--help"):
            for parameter in ("base", "head"):
                with self.subTest(parameter=parameter, reference=reference):
                    response = self.client.get("/api/diff", params={
                        "mode": "compare", "base": "main", "head": "main", parameter: reference,
                    })
                    self.assertEqual(response.status_code, 422, response.text)
        self.assertFalse((self.repo / "api-test-leak.txt").exists())

    def test_repository_configuration_failures_are_generic_503(self):
        not_a_repository = Path(self.temp.name) / "ordinary-directory"
        not_a_repository.mkdir()
        for path in (self.repo / "does-not-exist", not_a_repository):
            with self.subTest(path=path):
                response = self.make_client(path).get("/api/diff")
                self.assertEqual(response.status_code, 503, response.text)
                self.assertIsInstance(response.json()["detail"], str)
                self.assertNotIn(str(path), response.text)
                self.assertNotIn("fatal:", response.text)

    def test_missing_git_executable_is_reported_as_service_unavailable(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("private PATH details")):
            response = self.client.get("/api/diff")
        self.assertEqual(response.status_code, 503, response.text)
        self.assertIsInstance(response.json()["detail"], str)
        self.assertNotIn("private PATH details", response.text)

    def test_extraction_failures_after_repository_check_are_generic_503(self):
        for error_type in (ExtractionError, OSError):
            with self.subTest(error_type=error_type.__name__):
                with mock.patch(
                    "backend.app.extract_diff",
                    side_effect=error_type("private repository and Git error details"),
                ) as extractor:
                    response = self.client.get("/api/diff")
                extractor.assert_called_once_with([], repo=str(self.repo), include_content=True)
                self.assertEqual(response.status_code, 503, response.text)
                self.assertIsInstance(response.json()["detail"], str)
                self.assertNotIn("private repository and Git error details", response.text)

    def test_cors_permits_only_the_configured_frontend(self):
        headers = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"}
        response = self.client.options("/api/diff", headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], headers["Origin"])
        self.assertIn("GET", response.headers["access-control-allow-methods"])
        denied = self.client.options("/api/diff", headers={**headers, "Origin": "https://untrusted.invalid"})
        self.assertNotIn("access-control-allow-origin", denied.headers)
        actual = self.client.get("/api/diff", headers={"Origin": "http://localhost:5173"})
        self.assertEqual(actual.headers["access-control-allow-origin"], "http://localhost:5173")

    def test_openapi_documents_frontend_parameters_and_response(self):
        response = self.client.get("/openapi.json")
        self.assertEqual(response.status_code, 200)
        operation = response.json()["paths"]["/api/diff"]["get"]
        parameters = {item["name"]: item for item in operation["parameters"]}
        self.assertEqual(set(parameters), {"mode", "base", "head", "include_content"})
        self.assertEqual(parameters["mode"]["schema"]["default"], "unstaged")
        self.assertIs(parameters["include_content"]["schema"]["default"], True)
        self.assertIn("application/json", operation["responses"]["200"]["content"])
        self.assertIn("422", operation["responses"])
        self.assertEqual(self.client.get("/docs").status_code, 200)

    def make_feature_branch(self):
        # a.txt gets two separate hunks, added.txt one, so hunks 0-2 cross a file boundary
        self.write("a.txt", "first\nfeature\nthird\nfourth\n")
        self.commit("more lines")
        base = self.git("rev-parse", "HEAD")
        self.write("a.txt", "changed\nfeature\nthird\nchanged too\n")
        self.write("added.txt", "new file\n")
        self.commit("feature change")
        return {"mode": "compare", "base": base, "head": "HEAD"}

    def test_file_list_has_no_line_content(self):
        params = self.make_feature_branch()
        data = self.client.get("/api/files", params=params).json()
        self.assertEqual(data["summary"]["files_changed"], 2)
        first, second = data["files"]
        self.assertEqual((first["path"], first["status"]), ("a.txt", "modified"))
        self.assertEqual(first["hunk_ids"], [0, 1])
        self.assertEqual((second["path"], second["status"]), ("added.txt", "added"))
        self.assertEqual(second["hunk_ids"], [2])
        self.assertNotIn("hunks", first)

    def test_file_list_rejects_include_content(self):
        response = self.client.get("/api/files", params={"include_content": "true"})
        self.assertEqual(response.status_code, 422, response.text)

    def test_single_file_keeps_global_hunk_ids(self):
        params = self.make_feature_branch()
        whole = self.client.get("/api/diff", params=params).json()
        response = self.client.get("/api/files/added.txt", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), whole["files"][1])
        self.assertEqual(response.json()["hunks"][0]["id"], 2)

    def test_single_file_in_a_subfolder(self):
        (self.repo / "src").mkdir()
        self.write("src/main.py", "print('hi')\n")
        self.git("add", "-A")
        response = self.client.get("/api/files/src/main.py", params={"mode": "staged"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["path"], "src/main.py")

    def test_file_outside_the_diff_is_404(self):
        self.write("a.txt", "first\nchanged\nthird\n")
        for path in ("b.txt", "no-such-file.txt", "..%2Foutside.txt"):
            with self.subTest(path=path):
                response = self.client.get(f"/api/files/{path}")
                self.assertEqual(response.status_code, 404, response.text)

    def test_hunk_detail_returns_old_and_new_lines(self):
        params = self.make_feature_branch()
        data = self.client.get("/api/hunks/1", params=params).json()
        self.assertEqual(data["file"]["path"], "a.txt")
        self.assertNotIn("hunks", data["file"])
        hunk = data["hunk"]
        self.assertEqual((hunk["old_start"], hunk["old_end"]), (4, 4))
        self.assertEqual((hunk["new_start"], hunk["new_end"]), (4, 4))
        self.assertEqual(
            [(line["type"], line["old_line"], line["new_line"], line["text"]) for line in hunk["lines"]],
            [("deletion", 4, None, "fourth"), ("addition", None, 4, "changed too")],
        )

    def test_hunk_navigation_crosses_files_and_stops_at_the_ends(self):
        params = self.make_feature_branch()
        expected = {0: (None, 1), 1: (0, 2), 2: (1, None)}
        for hunk_id, (previous_id, next_id) in expected.items():
            with self.subTest(hunk_id=hunk_id):
                data = self.client.get(f"/api/hunks/{hunk_id}", params=params).json()
                self.assertEqual(data["hunk"]["id"], hunk_id)
                self.assertEqual((data["previous_id"], data["next_id"]), (previous_id, next_id))
                self.assertEqual(data["total_hunks"], 3)

    def test_unknown_hunk_is_404_and_bad_id_is_422(self):
        self.write("a.txt", "first\nchanged\nthird\n")
        self.assertEqual(self.client.get("/api/hunks/1").status_code, 404)
        self.assertEqual(self.client.get("/api/hunks/-1").status_code, 404)
        self.assertEqual(self.client.get("/api/hunks/abc").status_code, 422)

    def test_deletion_only_hunk_points_at_the_old_lines(self):
        self.write("a.txt", "first\nthird\n")
        hunk = self.client.get("/api/hunks/0").json()["hunk"]
        self.assertEqual(hunk["type"], "deletion")
        self.assertEqual((hunk["old_start"], hunk["old_end"]), (2, 2))
        self.assertEqual((hunk["new_start"], hunk["new_end"]), (None, None))
        self.assertEqual((hunk["start_line"], hunk["end_line"]), (2, 2))

    def test_bad_repository_is_503_on_every_endpoint(self):
        client = self.make_client(self.repo / "does-not-exist")
        for url in ("/api/files", "/api/files/a.txt", "/api/hunks/0"):
            with self.subTest(url=url):
                self.assertEqual(client.get(url).status_code, 503)

    def test_websocket_sends_the_diff_on_connect(self):
        self.write("a.txt", "first\nchanged\nthird\n")
        with self.client.websocket_connect("/ws/diff?include_content=false") as socket:
            message = socket.receive_json()
        self.assertEqual(message["type"], "diff")
        self.assertEqual(message["data"], extract_diff([], repo=str(self.repo), include_content=False))

    def test_websocket_refresh_only_sends_when_the_diff_changed(self):
        with self.client.websocket_connect("/ws/diff") as socket:
            self.assertEqual(socket.receive_json()["data"]["files"], [])
            socket.send_text("refresh")  # nothing changed, so no message for this one
            self.write("a.txt", "first\nchanged\nthird\n")
            socket.send_text("refresh")
            data = socket.receive_json()["data"]
        self.assertEqual([item["path"] for item in data["files"]], ["a.txt"])

    def test_websocket_notices_changes_without_a_refresh(self):
        client = TestClient(create_app(repo_path=self.repo, allowed_origins=[], poll_seconds=0.05))
        self.addCleanup(client.close)
        with client.websocket_connect("/ws/diff") as socket:
            self.assertEqual(socket.receive_json()["data"]["files"], [])
            self.write("a.txt", "first\nchanged\nthird\n")
            data = socket.receive_json()["data"]
        self.assertEqual([item["path"] for item in data["files"]], ["a.txt"])

    def test_websocket_reports_errors_and_recovers(self):
        repo = Path(self.temp.name) / "created-later"
        with self.make_client(repo).websocket_connect("/ws/diff") as socket:
            message = socket.receive_json()
            self.assertEqual(message["type"], "error")
            self.assertNotIn(str(repo), message["detail"])
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            socket.send_text("refresh")
            self.assertEqual(socket.receive_json()["type"], "diff")

    def test_websocket_rejects_bad_params(self):
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.client.websocket_connect("/ws/diff?mode=compare"):
                pass
        self.assertEqual(closed.exception.code, 1008)

    def test_websocket_only_accepts_the_configured_frontend(self):
        with self.assertRaises(WebSocketDisconnect) as closed:
            with self.client.websocket_connect("/ws/diff", headers={"Origin": "https://untrusted.invalid"}):
                pass
        self.assertEqual(closed.exception.code, 1008)
        with self.client.websocket_connect("/ws/diff", headers={"Origin": "http://localhost:5173"}) as socket:
            self.assertEqual(socket.receive_json()["type"], "diff")

    def test_read_endpoints_preserve_worktree_and_index_bytes(self):
        self.write("a.txt", "staged\nsecond\nthird\n")
        self.git("add", "a.txt")
        self.write("b.txt", "one\nunstaged\n")
        self.write("untracked.txt", "leave this alone\n")

        def snapshot():
            files = {
                path.relative_to(self.repo).as_posix(): path.read_bytes()
                for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.relative_to(self.repo).parts
            }
            return files, (self.repo / ".git" / "index").read_bytes(), self.git("rev-parse", "HEAD")

        before = snapshot()
        for params in ({}, {"mode": "staged"}, {"mode": "compare", "base": "main", "head": "HEAD"}):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/diff", params=params).status_code, 200)
        self.assertEqual(snapshot(), before)


if __name__ == "__main__":
    unittest.main()
