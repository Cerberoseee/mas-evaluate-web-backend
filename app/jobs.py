"""Background job manager: runs `mas-evaluate` CLI subcommands as subprocesses
inside the mas-evaluate-script checkout and fans their combined stdout/stderr
out to any number of SSE subscribers.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import signal
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator


@dataclass
class Job:
    id: str
    command: list[str]
    cwd: str
    status: str = "pending"  # pending | running | success | failed | cancelled
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str | None = None
    finished_at: str | None = None
    return_code: int | None = None
    lines: list[str] = field(default_factory=list)
    process: asyncio.subprocess.Process | None = field(default=None, repr=False)
    runner_task: asyncio.Task[None] | None = field(default=None, repr=False)
    env: dict[str, str] | None = field(default=None, repr=False)
    subscribers: list[asyncio.Queue] = field(default_factory=list, repr=False)

    def display_command(self) -> str:
        return " ".join(shlex.quote(part) for part in self.command)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "command": self.command,
            "display_command": self.display_command(),
            "cwd": self.cwd,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "return_code": self.return_code,
            "line_count": len(self.lines),
        }


class JobManager:
    def __init__(self, pipeline_root: Path) -> None:
        self.pipeline_root = pipeline_root
        self.jobs: dict[str, Job] = {}

    def list_jobs(self) -> list[dict]:
        return [job.to_dict() for job in sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)]

    def get_job(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    async def start(self, command: list[str], env: dict[str, str] | None = None) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(id=job_id, command=command, cwd=str(self.pipeline_root), env=env)
        self.jobs[job_id] = job
        job.runner_task = asyncio.create_task(self._run(job))
        return job

    async def _run(self, job: Job) -> None:
        if job.status == "cancelled":
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc).isoformat()
        try:
            process = await asyncio.create_subprocess_exec(
                *job.command,
                cwd=job.cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
                env=job.env,
            )
            job.process = process
            assert process.stdout is not None
            while True:
                raw_line = await process.stdout.readline()
                if not raw_line:
                    break
                text = raw_line.decode("utf-8", errors="replace").rstrip("\n")
                job.lines.append(text)
                self._publish(job, text)
            return_code = await process.wait()
            job.return_code = return_code
            if job.status != "cancelled":
                job.status = "success" if return_code == 0 else "failed"
        except asyncio.CancelledError:
            job.status = "cancelled"
            raise
        except FileNotFoundError as exc:
            job.lines.append(f"ERROR: {exc}")
            self._publish(job, f"ERROR: {exc}")
            job.status = "failed"
            job.return_code = -1
        except Exception as exc:  # pragma: no cover - defensive
            job.lines.append(f"ERROR: {exc}")
            self._publish(job, f"ERROR: {exc}")
            job.status = "failed"
            job.return_code = -1
        finally:
            job.finished_at = datetime.now(timezone.utc).isoformat()
            self._publish(job, None)  # sentinel: stream end

    def _publish(self, job: Job, line: str | None) -> None:
        for queue in list(job.subscribers):
            queue.put_nowait(line)

    async def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.status not in ("pending", "running"):
            return False
        job.status = "cancelled"
        if job.process is not None:
            try:
                os.killpg(job.process.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                job.process.terminate()
        elif job.runner_task is not None:
            job.runner_task.cancel()
        return True

    async def subscribe(self, job_id: str) -> AsyncIterator[str]:
        job = self.jobs.get(job_id)
        if job is None:
            return
        queue: asyncio.Queue = asyncio.Queue()
        for existing_line in job.lines:
            queue.put_nowait(existing_line)
        if job.status not in ("running", "pending"):
            queue.put_nowait(None)
        job.subscribers.append(queue)
        try:
            while True:
                line = await queue.get()
                if line is None:
                    yield "event: end\ndata: {}\n\n"
                    break
                yield f"data: {_sse_escape(line)}\n\n"
        finally:
            if queue in job.subscribers:
                job.subscribers.remove(queue)


def _sse_escape(text: str) -> str:
    return text.replace("\r", "")
