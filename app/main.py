"""FastAPI application: read endpoints over mas-evaluate-script artifacts,
plus pipeline-runner endpoints that invoke the `mas-evaluate` CLI as a
subprocess (cwd = the mas-evaluate-script checkout) and stream logs via SSE.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from .config import settings
from .jobs import JobManager
from .monitor import MonitorService, PayloadTooLargeError, RuntimeName
from .run_history import RunDeletionBlockedError, RunHistoryStore
from .pipeline_artifacts import (
    load_manifest,
    load_run_records,
    manifests_root,
    pairwise_deltas,
    read_json_safe,
    read_text_safe,
    record_key,
    reports_root_for,
    runs_root_for,
    summarize,
)

app = FastAPI(title="mas-evaluate-web-backend", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

job_manager = JobManager(settings.pipeline_root.resolve())
runtime_roots = {
    "centralized": settings.centralized_root.resolve(),
    "decentralized": settings.decentralized_root.resolve(),
}
monitor_service = MonitorService(runtime_roots)
history_store = RunHistoryStore(settings.history_root, runtime_roots)
runtime_job_managers = {
    runtime: JobManager(root) for runtime, root in runtime_roots.items()
}
runtime_start_locks = {runtime: asyncio.Lock() for runtime in runtime_roots}
runtime_job_history_ids: dict[str, str] = {}
runtime_finalizer_tasks: set[asyncio.Task] = set()

for runtime in runtime_roots:
    selected_run_id = history_store.selected_run_id(runtime)
    if selected_run_id:
        selected = history_store.get_run(runtime, selected_run_id)
        monitor_service.set_observation(
            runtime,
            data_root=history_store.data_root(runtime, selected_run_id),
            logs_root=history_store.logs_root(runtime, selected_run_id),
            session_name=selected.get("session_name") if selected else None,
        )


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "pipeline_root": str(settings.pipeline_root.resolve()),
        "pipeline_root_exists": settings.pipeline_root.exists(),
    }


# ---------------------------------------------------------------------------
# Discovery: run ids, manifests
# ---------------------------------------------------------------------------


@app.get("/api/run-ids")
def list_run_ids() -> list[str]:
    runs_dir = settings.pipeline_root.resolve() / "runs"
    if not runs_dir.exists():
        return []
    return sorted(p.name for p in runs_dir.iterdir() if p.is_dir())


@app.get("/api/manifests")
def list_manifests() -> list[dict]:
    manifests_dir = manifests_root()
    if not manifests_dir.exists():
        return []
    results = []
    for path in sorted(manifests_dir.glob("*.json")):
        try:
            manifest = load_manifest(path)
        except Exception:
            continue
        results.append(
            {
                "name": path.name,
                "dataset_name": manifest.dataset_name,
                "dataset_split": manifest.dataset_split,
                "selection_strategy": manifest.selection_strategy,
                "created_at": manifest.created_at.isoformat(),
                "task_count": len(manifest.tasks),
            }
        )
    return results


@app.get("/api/manifests/{name}")
def get_manifest(name: str) -> dict:
    manifests_dir = manifests_root()
    path = (manifests_dir / name).resolve()
    if not str(path).startswith(str(manifests_dir)) or not path.exists():
        raise HTTPException(status_code=404, detail="manifest not found")
    manifest = load_manifest(path)
    return manifest.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


@app.get("/api/runs/{run_id}")
def list_runs(
    run_id: str,
    arm: str | None = Query(default=None),
    status: str | None = Query(default=None),
    instance_id: str | None = Query(default=None),
    resolved: bool | None = Query(default=None),
) -> list[dict]:
    runs_root = runs_root_for(run_id)
    if not runs_root.exists():
        raise HTTPException(status_code=404, detail=f"no runs found for run_id={run_id}")
    records = load_run_records(runs_root)

    def matches(record) -> bool:
        if arm and record.arm.value != arm:
            return False
        if status and record.status.value != status:
            return False
        if instance_id and instance_id.lower() not in record.instance_id.lower():
            return False
        if resolved is not None and record.grade.resolved != resolved:
            return False
        return True

    filtered = [record for record in records if matches(record)]
    return [
        {
            "key": record_key(record),
            "run_id": record.run_id,
            "arm": record.arm.value,
            "instance_id": record.instance_id,
            "repeat_index": record.repeat_index,
            "status": record.status.value,
            "failure_class": record.failure_class.value,
            "duration_seconds": record.duration_seconds,
            "started_at": record.started_at.isoformat(),
            "completed_at": record.completed_at.isoformat() if record.completed_at else None,
            "grade_status": record.grade.status,
            "resolved": record.grade.resolved,
            "total_tokens": record.telemetry.total_tokens,
            "total_steps": record.telemetry.total_steps,
            "tool_calls": record.telemetry.tool_calls,
            "tool_failures": record.telemetry.tool_failures,
        }
        for record in filtered
    ]


@app.get("/api/runs/{run_id}/{arm}/{instance_id}/{repeat_index}")
def get_run_detail(run_id: str, arm: str, instance_id: str, repeat_index: int) -> dict:
    runs_root = runs_root_for(run_id)
    if not runs_root.exists():
        raise HTTPException(status_code=404, detail="run not found")
    records = load_run_records(runs_root)
    record = next(
        (
            r
            for r in records
            if r.arm.value == arm and r.instance_id == instance_id and r.repeat_index == repeat_index
        ),
        None,
    )
    if record is None:
        raise HTTPException(status_code=404, detail="run record not found")

    return {
        "record": record.model_dump(mode="json"),
        "patch": read_text_safe(record.patch_path),
        "stdout": read_text_safe(record.stdout_path),
        "stderr": read_text_safe(record.stderr_path),
        "telemetry_detail": read_json_safe(record.telemetry_path),
        "result": read_json_safe(record.result_path),
    }


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


@app.get("/api/reports/{run_id}/summary")
def get_report_summary(run_id: str) -> dict:
    runs_root = runs_root_for(run_id)
    reports_root = reports_root_for(run_id)

    summary_path = reports_root / "summary.json"
    deltas_path = reports_root / "paired_deltas.json"
    if summary_path.exists() and deltas_path.exists():
        return {
            "summary": json.loads(summary_path.read_text(encoding="utf-8")),
            "paired_deltas": json.loads(deltas_path.read_text(encoding="utf-8")),
            "source": "cached_report",
        }

    if not runs_root.exists():
        raise HTTPException(status_code=404, detail=f"no runs or reports found for run_id={run_id}")
    records = load_run_records(runs_root)
    rows = summarize(records)
    deltas = pairwise_deltas(records)
    return {
        "summary": [row.model_dump(mode="json") for row in rows],
        "paired_deltas": deltas,
        "source": "computed_live",
    }


@app.get("/api/reports/{run_id}/markdown")
def get_report_markdown(run_id: str) -> dict:
    reports_root = reports_root_for(run_id)
    report_path = reports_root / "report.md"
    if not report_path.exists():
        raise HTTPException(status_code=404, detail="report.md not found; run the report command first")
    return {"markdown": report_path.read_text(encoding="utf-8")}


# ---------------------------------------------------------------------------
# Live MAS monitor and runtime launcher
# ---------------------------------------------------------------------------


class RuntimeRunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=10_000)
    rounds: int | None = Field(default=None, ge=1, le=500)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        prompt = value.strip()
        if not prompt:
            raise ValueError("prompt must not be blank")
        if prompt.startswith("-"):
            raise ValueError("prompt must not start with '-' because it would be parsed as a CLI option")
        return prompt


def _build_runtime_command(prompt: str, rounds: int | None = None) -> list[str]:
    command = ["uv", "run", "python", "main.py", prompt]
    if rounds is not None:
        command.extend(["--rounds", str(rounds)])
    return command


def _latest_runtime_job(runtime: RuntimeName):
    manager = runtime_job_managers[runtime]
    return max(manager.jobs.values(), key=lambda job: job.created_at, default=None)


def _runtime_job_response(job, *, include_lines: bool = False) -> dict:
    result = job.to_dict()
    result["history_run_id"] = runtime_job_history_ids.get(job.id)
    result["last_line"] = job.lines[-1] if job.lines else None
    if include_lines:
        result["lines"] = job.lines[-200:]
    return result


def _selected_runtime_job(runtime: RuntimeName):
    selected_run_id = history_store.selected_run_id(runtime)
    if selected_run_id is None:
        return None
    candidates = [
        job
        for job in runtime_job_managers[runtime].jobs.values()
        if runtime_job_history_ids.get(job.id) == selected_run_id
    ]
    return max(candidates, key=lambda job: job.created_at, default=None)


def _runtime_monitor_state(runtime: RuntimeName) -> dict:
    state = monitor_service.get_state(runtime)
    job = _selected_runtime_job(runtime)
    state["history_run_id"] = history_store.selected_run_id(runtime)
    state["runtime_job"] = _runtime_job_response(job) if job else None
    return state


@app.get("/api/monitor/{runtime}")
def get_runtime_monitor(runtime: RuntimeName) -> dict:
    return _runtime_monitor_state(runtime)




def _active_runtime_job(runtime: RuntimeName):
    return next(
        (
            job
            for job in runtime_job_managers[runtime].jobs.values()
            if job.status in ("pending", "running")
        ),
        None,
    )


def _observe_history_run(runtime: RuntimeName, run_id: str, *, live_logs: bool = False) -> None:
    record = history_store.get_run(runtime, run_id)
    if record is None:
        raise FileNotFoundError(run_id)
    monitor_service.set_observation(
        runtime,
        data_root=history_store.data_root(runtime, run_id),
        logs_root=runtime_roots[runtime] / "logs" if live_logs else history_store.logs_root(runtime, run_id),
        session_name=record.get("session_name"),
    )



def _observe_runtime_base(runtime: RuntimeName) -> None:
    monitor_service.set_observation(
        runtime,
        data_root=runtime_roots[runtime] / "data",
        logs_root=runtime_roots[runtime] / "logs",
        session_name="",
    )

def _changes_summary(changes: dict) -> dict:
    return {
        key: value
        for key, value in changes.items()
        if key not in {"diff", "workspace"}
    }


async def _finalize_runtime_history(runtime: RuntimeName, run_id: str, job) -> None:
    try:
        if job.runner_task is not None:
            try:
                await job.runner_task
            except asyncio.CancelledError:
                pass
        await asyncio.to_thread(history_store.archive_logs, runtime, run_id)
        final_monitor = MonitorService(runtime_roots)
        record = history_store.get_run(runtime, run_id)
        final_monitor.set_observation(
            runtime,
            data_root=history_store.data_root(runtime, run_id),
            logs_root=history_store.logs_root(runtime, run_id),
            session_name=record.get("session_name") if record else None,
        )
        state = final_monitor.get_state(runtime)
        changes = final_monitor.get_changes(runtime)
        await asyncio.to_thread(
            history_store.update_run,
            runtime,
            run_id,
            status=job.status,
            started_at=job.started_at,
            finished_at=job.finished_at or datetime.now(timezone.utc).isoformat(),
            return_code=job.return_code,
            usage=state["usage"],
            changes=_changes_summary(changes),
            data_size_bytes=history_store.snapshot_size(runtime, run_id),
            error=job.lines[-1] if job.status == "failed" and job.lines else None,
        )
        if history_store.selected_run_id(runtime) == run_id:
            _observe_history_run(runtime, run_id)
    except Exception as exc:
        try:
            await asyncio.to_thread(
                history_store.update_run,
                runtime,
                run_id,
                status="failed",
                finished_at=datetime.now(timezone.utc).isoformat(),
                return_code=job.return_code,
                error=f"History finalization failed: {exc}",
            )
            _observe_history_run(runtime, run_id)
        except Exception:
            pass


def _track_finalizer(task: asyncio.Task) -> None:
    runtime_finalizer_tasks.add(task)
    task.add_done_callback(runtime_finalizer_tasks.discard)


@app.get("/api/monitor/{runtime}/history")
def list_runtime_history(runtime: RuntimeName) -> dict:
    return {
        "selected_run_id": history_store.selected_run_id(runtime),
        "runs": history_store.list_runs(runtime),
    }


@app.get("/api/monitor/{runtime}/history/{run_id}")
def get_runtime_history(runtime: RuntimeName, run_id: str) -> dict:
    record = history_store.get_run(runtime, run_id)
    if record is None:
        raise HTTPException(status_code=404, detail="history run not found")
    return record


@app.post("/api/monitor/{runtime}/history/new")
async def prepare_new_runtime_run(runtime: RuntimeName) -> dict:
    async with runtime_start_locks[runtime]:
        active_job = _active_runtime_job(runtime)
        if active_job is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot prepare a new run while runtime job {active_job.id} is active",
            )
        history_store.clear_selection(runtime)
        _observe_runtime_base(runtime)
    return {"selected_run_id": None}


@app.post("/api/monitor/{runtime}/history/{run_id}/select")
async def select_runtime_history(runtime: RuntimeName, run_id: str) -> dict:
    async with runtime_start_locks[runtime]:
        active_job = _active_runtime_job(runtime)
        if active_job is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot change history while runtime job {active_job.id} is active",
            )
        try:
            record = history_store.select_run(runtime, run_id)
            _observe_history_run(runtime, run_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="history run not found") from exc
    return record




@app.delete("/api/monitor/{runtime}/history/{run_id}")
async def delete_runtime_history(runtime: RuntimeName, run_id: str) -> dict:
    async with runtime_start_locks[runtime]:
        active_job = _active_runtime_job(runtime)
        if active_job is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot delete history while runtime job {active_job.id} is active",
            )
        was_selected = history_store.selected_run_id(runtime) == run_id
        try:
            await asyncio.to_thread(history_store.delete_run, runtime, run_id)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="history run not found") from exc
        except RunDeletionBlockedError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": str(exc),
                    "dependent_run_ids": exc.dependent_run_ids,
                },
            ) from exc
        except OSError as exc:
            raise HTTPException(status_code=500, detail="Unable to remove history run") from exc
        if was_selected:
            _observe_runtime_base(runtime)
    return {
        "deleted": True,
        "id": run_id,
        "selected_run_id": history_store.selected_run_id(runtime),
    }
@app.get("/api/monitor/{runtime}/changes")
def get_runtime_changes(runtime: RuntimeName) -> dict:
    return monitor_service.get_changes(runtime)


@app.get("/api/monitor/{runtime}/file")
def get_runtime_data_file(
    runtime: RuntimeName,
    path: str = Query(min_length=1, max_length=2_000),
) -> dict:
    try:
        return monitor_service.read_data_file(runtime, path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="data file not found") from exc


@app.get("/api/monitor/{runtime}/engineer-logs/{name}")
def get_engineer_log(runtime: RuntimeName, name: str) -> dict:
    try:
        return monitor_service.read_engineer_log(runtime, name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Engineer log not found") from exc
    except PayloadTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/monitor/{runtime}/run")
async def run_runtime(runtime: RuntimeName, request: RuntimeRunRequest) -> dict:
    root = runtime_roots[runtime]
    if not (root / "main.py").is_file():
        raise HTTPException(status_code=503, detail=f"runtime checkout is unavailable: {root}")

    async with runtime_start_locks[runtime]:
        active_job = _active_runtime_job(runtime)
        if active_job is not None:
            raise HTTPException(
                status_code=409,
                detail=f"{runtime} runtime already has an active job: {active_job.id}",
            )
        parent_run_id = history_store.selected_run_id(runtime)
        try:
            history = await asyncio.to_thread(
                history_store.create_run,
                runtime,
                request.prompt,
                parent_run_id,
            )
        except (OSError, FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=500, detail=f"Unable to create run snapshot: {exc}") from exc

        run_id = str(history["id"])
        data_root = history_store.data_root(runtime, run_id)
        _observe_history_run(runtime, run_id, live_logs=True)
        environment = os.environ.copy()
        environment.update(
            {
                "MAS_RUN_ID": run_id,
                "MAS_WORKSPACE_PATH": str(data_root / "workspace"),
                "MAS_BOARD_PATH": str(data_root / "project_board"),
                "MAS_DOCS_PATH": str(data_root / "knowledge_base"),
            }
        )
        try:
            job = await runtime_job_managers[runtime].start(
                _build_runtime_command(request.prompt, request.rounds),
                env=environment,
            )
        except Exception as exc:
            await asyncio.to_thread(
                history_store.update_run,
                runtime,
                run_id,
                status="failed",
                finished_at=datetime.now(timezone.utc).isoformat(),
                error=f"Unable to start runtime: {exc}",
            )
            _observe_history_run(runtime, run_id)
            raise HTTPException(status_code=500, detail="Unable to start runtime") from exc

        runtime_job_history_ids[job.id] = run_id
        await asyncio.to_thread(
            history_store.update_run,
            runtime,
            run_id,
            status="running",
            job_id=job.id,
        )
        _track_finalizer(asyncio.create_task(_finalize_runtime_history(runtime, run_id, job)))
    return _runtime_job_response(job)


@app.get("/api/monitor/{runtime}/job")
def get_runtime_job(runtime: RuntimeName) -> dict | None:
    job = _latest_runtime_job(runtime)
    return _runtime_job_response(job, include_lines=True) if job else None


@app.post("/api/monitor/{runtime}/jobs/{job_id}/cancel")
async def cancel_runtime_job(runtime: RuntimeName, job_id: str) -> dict:
    manager = runtime_job_managers[runtime]
    if manager.get_job(job_id) is None:
        raise HTTPException(status_code=404, detail="runtime job not found")
    cancelled = await manager.cancel(job_id)
    if not cancelled:
        raise HTTPException(status_code=400, detail="runtime job is not running")
    return {"cancelled": True}


@app.get("/api/monitor/{runtime}/stream")
async def stream_runtime_monitor(runtime: RuntimeName, request: Request):
    async def event_source():
        previous_payload: str | None = None
        unchanged_ticks = 0
        while not await request.is_disconnected():
            payload = json.dumps(_runtime_monitor_state(runtime), separators=(",", ":"))
            if payload != previous_payload:
                yield f"event: snapshot\ndata: {payload}\n\n"
                previous_payload = payload
                unchanged_ticks = 0
            else:
                unchanged_ticks += 1
                if unchanged_ticks >= 15:
                    yield ": keep-alive\n\n"
                    unchanged_ticks = 0
            await asyncio.sleep(1)

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Pipeline runner: execute mas-evaluate CLI subcommands, stream logs via SSE
# ---------------------------------------------------------------------------

ALLOWED_SUBCOMMANDS = {"prepare-suite", "run-benchmark", "grade-runs", "report"}


class PipelineCommandRequest(BaseModel):
    subcommand: str
    args: dict[str, str] = {}


def _build_command(subcommand: str, args: dict[str, str]) -> list[str]:
    if subcommand not in ALLOWED_SUBCOMMANDS:
        raise HTTPException(status_code=400, detail=f"unsupported subcommand: {subcommand}")
    command = ["uv", "run", "mas-evaluate", subcommand]
    for key, value in args.items():
        if not key.replace("-", "").isalnum():
            raise HTTPException(status_code=400, detail=f"invalid arg name: {key}")
        command.append(f"--{key}")
        if value != "":
            command.append(value)
    return command


@app.post("/api/pipeline/run")
async def run_pipeline_command(request: PipelineCommandRequest) -> dict:
    command = _build_command(request.subcommand, request.args)
    job = await job_manager.start(command)
    return job.to_dict()


@app.get("/api/pipeline/jobs")
def list_pipeline_jobs() -> list[dict]:
    return job_manager.list_jobs()


@app.get("/api/pipeline/jobs/{job_id}")
def get_pipeline_job(job_id: str) -> dict:
    job = job_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return {**job.to_dict(), "lines": job.lines}


@app.post("/api/pipeline/jobs/{job_id}/cancel")
async def cancel_pipeline_job(job_id: str) -> dict:
    cancelled = await job_manager.cancel(job_id)
    if not cancelled:
        raise HTTPException(status_code=400, detail="job not running or not found")
    return {"cancelled": True}


@app.get("/api/pipeline/jobs/{job_id}/stream")
async def stream_pipeline_job(job_id: str):
    job = job_manager.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")

    async def event_source():
        async for chunk in job_manager.subscribe(job_id):
            yield chunk

    return StreamingResponse(event_source(), media_type="text/event-stream")
