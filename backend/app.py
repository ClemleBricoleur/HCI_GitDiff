"""Serve Joshua's extraction_json output without changing its JSON schema."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Annotated, Literal, Sequence

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from extraction_json import SCHEMA_VERSION, ExtractionError, extract_diff


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ORIGINS = (
    "http://localhost:3000", "http://127.0.0.1:3000",
    "http://localhost:5173", "http://127.0.0.1:5173",
)
logger = logging.getLogger(__name__)
UNAVAILABLE = "Cannot read the configured Git repository. Check the server configuration and logs."


class DiffQuery(BaseModel):
    """A small read-only interface, rather than arbitrary Git command arguments."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["unstaged", "staged", "compare"] = "unstaged"
    base: str | None = Field(default=None, min_length=1, max_length=256)
    head: str | None = Field(default=None, min_length=1, max_length=256)
    include_content: bool = True

    @model_validator(mode="after")
    def validate_comparison(self) -> DiffQuery:
        if self.mode == "compare":
            if self.base is None or self.head is None:
                raise ValueError("compare mode requires both base and head")
            for ref in (self.base, self.head):
                if ref.startswith("-") or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in ref):
                    raise ValueError("base and head must be Git revision names, not options or whitespace")
        elif self.base is not None or self.head is not None:
            raise ValueError("base and head are only allowed in compare mode")
        return self


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=10,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Git repository check failed: %s", exc)
        raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc


def _check_repository(repo: Path) -> None:
    result = _git(repo, "rev-parse", "--is-inside-work-tree")
    if result.returncode != 0 or result.stdout.strip() != "true":
        logger.warning("Configured path is not a Git work tree: %s", repo)
        raise HTTPException(status_code=503, detail=UNAVAILABLE)


def _resolve_commit(repo: Path, ref: str, parameter: str) -> str:
    # Resolve refs to commits before passing them to the extractor. This also
    # removes ambiguity between branch names and paths with the same name.
    result = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}")
    sha = result.stdout.strip()
    if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise HTTPException(status_code=422, detail=f"{parameter} must identify an existing commit or branch")
    return sha


def create_app(
    repo_path: str | Path | None = None,
    allowed_origins: Sequence[str] | None = None,
) -> FastAPI:
    """Use one server-configured local repository; clients cannot choose a path."""
    repo = Path(repo_path if repo_path is not None else os.getenv("HCI_REPO_PATH") or PROJECT_ROOT).resolve()
    if allowed_origins is None:
        configured_origins = os.getenv("HCI_CORS_ORIGINS")
        allowed_origins = (
            [origin.strip() for origin in configured_origins.split(",") if origin.strip()]
            if configured_origins is not None else DEFAULT_ORIGINS
        )

    application = FastAPI(
        title="HCI Git Diff JSON Bridge", version="0.1.0",
        description="Read local Git changes and return the existing extraction_json schema for the frontend.",
    )
    application.add_middleware(
        CORSMiddleware, allow_origins=list(allowed_origins),
        allow_credentials=False, allow_methods=["GET"], allow_headers=["Accept"],
    )

    @application.get("/health", tags=["Service"])
    def health() -> dict[str, str]:
        """Check that the HTTP service is running (does not check repository readiness)."""
        return {"status": "ok", "schema_version": SCHEMA_VERSION}

    @application.get(
        "/api/diff", tags=["Diff"], response_model=None,
        response_description="The unchanged JSON object returned by extraction_json.extract_diff.",
        responses={503: {"description": "Git or the configured repository is unavailable."}},
    )
    def diff(query: Annotated[DiffQuery, Query()]) -> JSONResponse:
        """Unstaged/index changes, or a comparison between two commit revisions.

        Compare mode requires base and head. Its git_args contains the resolved
        commit SHAs. Untracked files are not included by Git diff.
        """
        _check_repository(repo)
        if query.mode == "compare":
            git_args = [
                _resolve_commit(repo, query.base, "base"),
                _resolve_commit(repo, query.head, "head"),
            ]
        else:
            git_args = ["--staged"] if query.mode == "staged" else []
        try:
            payload = extract_diff(git_args, repo=str(repo), include_content=query.include_content)
        except (ExtractionError, OSError) as exc:
            logger.warning("Git diff extraction failed: %s", exc)
            raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc
        return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})

    @application.get("/demo", include_in_schema=False)
    def demo() -> FileResponse:
        """An independent fetch example for checking the HTTP connection."""
        return FileResponse(Path(__file__).with_name("demo.html"), media_type="text/html")

    return application


app = create_app()
