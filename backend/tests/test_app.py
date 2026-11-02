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
