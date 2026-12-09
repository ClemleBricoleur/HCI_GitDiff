"""Serve Joshua's extraction_json output without changing its JSON schema."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Annotated, Literal, Sequence

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from extraction_json import SCHEMA_VERSION, ExtractionError, extract_diff


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ORIGINS = (
    "http://localhost:3000", "http://127.0.0.1:3000",
    "http://localhost:5173", "http://127.0.0.1:5173",
)
POLL_SECONDS = 2
logger = logging.getLogger(__name__)
UNAVAILABLE = "Cannot read the configured Git repository. Check the server configuration and logs."


class RevisionQuery(BaseModel):
    """A small read-only interface, rather than arbitrary Git command arguments."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["unstaged", "staged", "compare"] = "unstaged"
    base: str | None = Field(default=None, min_length=1, max_length=256)
    head: str | None = Field(default=None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def validate_comparison(self) -> RevisionQuery:
        if self.mode == "compare":
            if self.base is None or self.head is None:
                raise ValueError("compare mode requires both base and head")
            for ref in (self.base, self.head):
                if ref.startswith("-") or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in ref):
                    raise ValueError("base and head must be Git revision names, not options or whitespace")
        elif self.base is not None or self.head is not None:
            raise ValueError("base and head are only allowed in compare mode")
        return self


class DiffQuery(RevisionQuery):
    include_content: bool = True


def _json(payload: dict) -> JSONResponse:
    return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})


def _without_hunks(file: dict) -> dict:
    return {key: value for key, value in file.items() if key != "hunks"}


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
    poll_seconds: float = POLL_SECONDS,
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

    def read_diff(query: RevisionQuery, include_content: bool = True) -> dict:
        _check_repository(repo)
        if query.mode == "compare":
            git_args = [
                _resolve_commit(repo, query.base, "base"),
                _resolve_commit(repo, query.head, "head"),
            ]
        else:
            git_args = ["--staged"] if query.mode == "staged" else []
        try:
            return extract_diff(git_args, repo=str(repo), include_content=include_content)
        except (ExtractionError, OSError) as exc:
            logger.warning("Git diff extraction failed: %s", exc)
            raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc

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
        return _json(read_diff(query, query.include_content))

    @application.get("/api/files", tags=["Diff"], response_model=None)
    def files(query: Annotated[RevisionQuery, Query()]) -> JSONResponse:
        """Changed files for a file picker: no code, only each file's hunk ids."""
        payload = read_diff(query, include_content=False)
        return _json({**payload, "files": [
            {**_without_hunks(file), "hunk_ids": [hunk["id"] for hunk in file["hunks"]]}
            for file in payload["files"]
        ]})

    @application.get("/api/files/{path:path}", tags=["Diff"], response_model=None)
    def file_detail(path: str, query: Annotated[DiffQuery, Query()]) -> JSONResponse:
        """One changed file. Its hunk ids are the same ones as in /api/diff."""
        for file in read_diff(query, query.include_content)["files"]:
            if file["path"] == path:
                return _json(file)
        raise HTTPException(status_code=404, detail="This file is not in the selected diff")

    @application.get("/api/hunks/{hunk_id}", tags=["Diff"], response_model=None)
    def hunk_detail(hunk_id: int, query: Annotated[RevisionQuery, Query()]) -> JSONResponse:
        """One hunk with its old/new lines. previous_id/next_id are null at the ends."""
        payload = read_diff(query)
        total = payload["summary"]["hunks"]
        for file in payload["files"]:
            for hunk in file["hunks"]:
                if hunk["id"] == hunk_id:
                    return _json({
                        "file": _without_hunks(file),
                        "hunk": hunk,
                        "previous_id": hunk_id - 1 if hunk_id > 0 else None,
                        "next_id": hunk_id + 1 if hunk_id + 1 < total else None,
                        "total_hunks": total,
                    })
        raise HTTPException(status_code=404, detail="No such hunk in the selected diff")

    def read_message(query: DiffQuery) -> dict:
        try:
            return {"type": "diff", "data": read_diff(query, query.include_content)}
        except HTTPException as exc:
            return {"type": "error", "detail": exc.detail}

    @application.websocket("/ws/diff")
    async def watch_diff(websocket: WebSocket, query: Annotated[DiffQuery, Query()]) -> None:
        """Send the diff on connect, then again each time it changes.

        Any text from the client means "check now" instead of waiting for the next poll.
        """
        # CORSMiddleware doesn't cover WebSockets, any web page could open this otherwise.
        origin = websocket.headers.get("origin")
        if origin is not None and origin not in allowed_origins:
            await websocket.close(code=1008)
            return
        await websocket.accept()
        last = None
        try:
            while True:
                message = await asyncio.to_thread(read_message, query)
                if message != last:
                    await websocket.send_json(message)
                    last = message
                try:
                    await asyncio.wait_for(websocket.receive_text(), poll_seconds)
                except TimeoutError:
                    pass
        except WebSocketDisconnect:
            pass

    @application.get("/demo", include_in_schema=False)
    def demo() -> FileResponse:
        """An independent fetch example for checking the HTTP connection."""
        return FileResponse(Path(__file__).with_name("demo.html"), media_type="text/html")

    return application


app = create_app()
