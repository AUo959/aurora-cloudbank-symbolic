"""Queue-backed isolated workers for published OPAL2 packages (#1304, Phase 4).

Jobs name a published archive by digest, the inputs, the environment and the
limits. ``WorkerQueue`` keeps them in SQLite, so several worker processes on one
host can share a queue: a worker claims a job with a lease, runs it through
``tool_isolation.run_isolated`` (a fresh isolated child per job) and records the
result. A job whose lease expires without a result is claimed again, up to
``max_attempts``; then it fails with ``OPQ-Q003``.

Before every run the worker fetches the archive from the registry (which checks
its digest) and re-checks the publisher signature against the current trust
store, so a key revoked after publishing stops new runs (``OPQ-Q002``).

Codes: ``OPQ-Q001`` package not in the registry, ``OPQ-Q002`` publisher no longer
trusted, ``OPQ-Q003`` attempts exhausted, ``OPQ-Q004`` isolated run refused or failed.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .artifact_registry import ArtifactRegistry, RegistryError
from .tool_isolation import ENVIRONMENTS, IsolationError, IsolationLimits, run_isolated
from .tool_trust import TrustStore, verify_package_trust

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    archive_sha256 TEXT NOT NULL,
    environment TEXT NOT NULL,
    request TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_until REAL NOT NULL DEFAULT 0,
    worker_id TEXT,
    result TEXT,
    created_at REAL NOT NULL,
    finished_at REAL
)
"""
_INSERT = (
    "INSERT INTO jobs (job_id, archive_sha256, environment, request, status, created_at) "
    "VALUES (?, ?, ?, ?, 'queued', ?)"
)
_CANDIDATE = (
    "SELECT job_id FROM jobs WHERE (status = 'queued') OR (status = 'running' AND lease_until < ?) "
    "ORDER BY created_at LIMIT 1"
)
_CLAIM = (
    "UPDATE jobs SET status = 'running', attempts = attempts + 1, lease_until = ?, worker_id = ? "
    "WHERE job_id = ? AND ((status = 'queued') OR (status = 'running' AND lease_until < ?))"
)
_LOAD = "SELECT job_id, archive_sha256, environment, request, attempts FROM jobs WHERE job_id = ?"
_FINISH = (
    "UPDATE jobs SET status = ?, result = ?, finished_at = ?, lease_until = 0 "
    "WHERE job_id = ? AND worker_id = ? AND status = 'running'"
)
_STATUS = "SELECT status, attempts, result FROM jobs WHERE job_id = ?"


@dataclass(frozen=True)
class Job:
    """A claimed job."""

    job_id: str
    archive_sha256: str
    environment: str
    inputs: list[Mapping[str, Any]]
    limits: IsolationLimits
    attempts: int


class WorkerQueue:
    """A SQLite job queue shared by the worker processes of one host."""

    def __init__(self, path: str | Path, *, lease_seconds: float = 120.0, max_attempts: int = 3) -> None:
        """Open (and create) the queue database."""
        self.path = str(path)
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        with closing(self._connect()) as connection, connection:
            connection.execute(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def enqueue(
        self,
        archive_sha256: str,
        inputs: list[Mapping[str, Any]],
        *,
        environment: str = "neutral",
        limits: IsolationLimits = IsolationLimits(),
    ) -> str:
        """Add a job and return its id."""
        if environment not in ENVIRONMENTS:
            raise ValueError(f"unknown environment: {environment}")
        job_id = str(uuid.uuid4())
        request = json.dumps({"inputs": list(inputs), "limits": limits.to_dict()}, sort_keys=True)
        with closing(self._connect()) as connection:
            connection.execute(_INSERT, (job_id, archive_sha256, environment, request, time.time()))
        return job_id

    def claim(self, worker_id: str) -> Job | None:
        """Take the oldest runnable job under a lease, or return ``None`` when there is none."""
        now = time.time()
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(_CANDIDATE, (now,)).fetchone()
            if row is None:
                connection.execute("COMMIT")
                return None
            connection.execute(_CLAIM, (now + self.lease_seconds, worker_id, row[0], now))
            job = connection.execute(_LOAD, (row[0],)).fetchone()
            connection.execute("COMMIT")
        request = json.loads(job[3])
        return Job(job[0], job[1], job[2], request["inputs"], IsolationLimits(**request["limits"]), job[4])

    def finish(self, job: Job, worker_id: str, status: str, result: Mapping[str, Any]) -> bool:
        """Record a result; ``False`` when the lease was lost to another worker."""
        with closing(self._connect()) as connection:
            cursor = connection.execute(
                _FINISH, (status, json.dumps(dict(result), sort_keys=True), time.time(), job.job_id, worker_id)
            )
            return cursor.rowcount == 1

    def status(self, job_id: str) -> dict[str, Any]:
        """Return a job's status, attempts and result."""
        with closing(self._connect()) as connection:
            row = connection.execute(_STATUS, (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return {"status": row[0], "attempts": row[1], "result": json.loads(row[2]) if row[2] else None}


def _failure(code: str, message: str) -> tuple[str, dict[str, Any]]:
    return "failed", {"code": code, "message": message}


def execute_job(job: Job, registry: ArtifactRegistry, trust_store: TrustStore) -> tuple[str, dict[str, Any]]:
    """Fetch, re-check and run one job; return its final status and result."""
    with tempfile.TemporaryDirectory(prefix="opal2-job-") as scratch:
        try:
            path = registry.fetch(job.archive_sha256, Path(scratch) / "package.opaltool")
        except RegistryError as exc:
            return _failure("OPQ-Q001", str(exc))
        trust = verify_package_trust(path, trust_store)
        if not trust.trusted:
            return _failure("OPQ-Q002", f"{trust.code} {trust.detail}")
        try:
            run = run_isolated(path, job.inputs, environment=job.environment, limits=job.limits)
        except IsolationError as exc:
            return _failure("OPQ-Q004", f"{exc.code} {exc}")
    return "succeeded", run.to_dict()


def work_once(
    queue: WorkerQueue,
    registry: ArtifactRegistry,
    trust_store: TrustStore,
    *,
    worker_id: str | None = None,
    execute: Callable[[Job, ArtifactRegistry, TrustStore], tuple[str, dict[str, Any]]] = execute_job,
) -> str | None:
    """Claim and finish at most one job; return its id, or ``None`` when the queue is empty."""
    worker = worker_id or f"worker-{uuid.uuid4()}"
    job = queue.claim(worker)
    if job is None:
        return None
    if job.attempts > queue.max_attempts:
        status, result = _failure("OPQ-Q003", f"gave up after {job.attempts - 1} attempts")
    else:
        status, result = execute(job, registry, trust_store)
    queue.finish(job, worker, status, result)
    return job.job_id
