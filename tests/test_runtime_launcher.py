import asyncio
import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_module
from app.jobs import Job, JobManager
from app.monitor import MonitorService
from app.run_history import RunHistoryStore


class FakeRuntimeManager:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.jobs: dict[str, Job] = {}
        self.last_env: dict[str, str] | None = None

    async def start(self, command: list[str], env: dict[str, str] | None = None) -> Job:
        self.last_env = env
        job = Job(id="test-runtime-job", command=command, cwd=str(self.root), env=env)
        self.jobs[job.id] = job
        return job

    def get_job(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    async def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if job is None or job.status not in ("pending", "running"):
            return False
        job.status = "cancelled"
        return True


def test_build_runtime_command_keeps_prompt_as_one_argument() -> None:
    prompt = 'Build a CLI Todo App with JSON storage; echo "not a shell"'

    command = main_module._build_runtime_command(prompt)

    assert command == ["uv", "run", "python", "main.py", prompt]


def test_runtime_endpoint_starts_exact_command_and_rejects_duplicate(
    tmp_path: Path, monkeypatch,
) -> None:
    runtime_root = tmp_path / "centralized"
    decentralized_root = tmp_path / "decentralized"
    for root in (runtime_root, decentralized_root):
        root.mkdir()
        (root / "main.py").write_text("# fake runtime\n", encoding="utf-8")
        for name in ("workspace", "project_board", "knowledge_base"):
            (root / "data" / name).mkdir(parents=True, exist_ok=True)
        (root / "logs").mkdir()
    (runtime_root / "data" / "workspace" / "base.txt").write_text("base", encoding="utf-8")
    roots = {"centralized": runtime_root, "decentralized": decentralized_root}
    manager = FakeRuntimeManager(runtime_root)
    history = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "runtime_roots", roots)
    monkeypatch.setattr(main_module, "history_store", history)
    monkeypatch.setattr(main_module, "monitor_service", MonitorService(roots))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "runtime_job_history_ids", {})
    monkeypatch.setitem(main_module.runtime_job_managers, "centralized", manager)
    monkeypatch.setitem(main_module.runtime_start_locks, "centralized", asyncio.Lock())
    client = TestClient(main_module.app)
    prompt = "Build a CLI Todo App with JSON storage"

    response = client.post("/api/monitor/centralized/run", json={"prompt": prompt})

    assert response.status_code == 200
    payload = response.json()
    assert payload["command"] == ["uv", "run", "python", "main.py", prompt]
    run_id = payload["history_run_id"]
    assert run_id
    assert manager.last_env is not None
    run_data = history.data_root("centralized", run_id)
    assert manager.last_env["MAS_RUN_ID"] == run_id
    assert manager.last_env["MAS_WORKSPACE_PATH"] == str(run_data / "workspace")
    assert manager.last_env["MAS_BOARD_PATH"] == str(run_data / "project_board")
    assert manager.last_env["MAS_DOCS_PATH"] == str(run_data / "knowledge_base")
    assert (run_data / "workspace" / "base.txt").read_text(encoding="utf-8") == "base"
    assert "env" not in payload
    assert "MAS_WORKSPACE_PATH" not in response.text

    history_response = client.get("/api/monitor/centralized/history")
    assert history_response.status_code == 200
    assert history_response.json()["selected_run_id"] == run_id
    assert history_response.json()["runs"][0]["prompt"] == prompt

    duplicate = client.post("/api/monitor/centralized/run", json={"prompt": "another task"})
    assert duplicate.status_code == 409
    selection = client.post(f"/api/monitor/centralized/history/{run_id}/select", json={})
    assert selection.status_code == 409
    fresh_mode = client.post("/api/monitor/centralized/history/new", json={})
    assert fresh_mode.status_code == 409


    deletion = client.delete(f"/api/monitor/centralized/history/{run_id}")
    assert deletion.status_code == 409
    assert history.get_run("centralized", run_id) is not None
def test_runtime_endpoint_rejects_cli_option_prompt() -> None:
    client = TestClient(main_module.app)

    response = client.post("/api/monitor/centralized/run", json={"prompt": "--help"})

    assert response.status_code == 422


def test_job_manager_cancellation_preserves_cancelled_status(tmp_path: Path) -> None:
    async def scenario() -> None:
        manager = JobManager(tmp_path)
        job = await manager.start([sys.executable, "-c", "import time; time.sleep(30)"])
        for _ in range(100):
            if job.process is not None:
                break
            await asyncio.sleep(0.01)
        assert job.process is not None

        assert await manager.cancel(job.id) is True
        assert job.runner_task is not None
        await asyncio.wait_for(job.runner_task, timeout=3)
        assert job.status == "cancelled"
        assert job.return_code is not None

    asyncio.run(scenario())


def test_history_selection_and_endpoint_continuation(tmp_path: Path, monkeypatch) -> None:
    runtime_root = tmp_path / "centralized"
    decentralized_root = tmp_path / "decentralized"
    for root in (runtime_root, decentralized_root):
        (root / "data" / "workspace").mkdir(parents=True)
        (root / "data" / "project_board").mkdir()
        (root / "data" / "knowledge_base").mkdir()
        (root / "logs").mkdir()
        (root / "main.py").write_text("# fake runtime\n", encoding="utf-8")
    roots = {"centralized": runtime_root, "decentralized": decentralized_root}
    history = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    first = history.create_run("centralized", "first")
    first_file = history.data_root("centralized", first["id"]) / "workspace" / "state.txt"
    first_file.write_text("first result", encoding="utf-8")
    history.update_run("centralized", first["id"], status="success")
    second = history.create_run("centralized", "second", first["id"])
    (history.data_root("centralized", second["id"]) / "workspace" / "state.txt").write_text(
        "second result", encoding="utf-8"
    )
    history.update_run("centralized", second["id"], status="success")
    manager = FakeRuntimeManager(runtime_root)
    monkeypatch.setattr(main_module, "runtime_roots", roots)
    monkeypatch.setattr(main_module, "history_store", history)
    monkeypatch.setattr(main_module, "monitor_service", MonitorService(roots))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "runtime_job_history_ids", {})
    monkeypatch.setitem(main_module.runtime_job_managers, "centralized", manager)
    monkeypatch.setitem(main_module.runtime_start_locks, "centralized", asyncio.Lock())
    client = TestClient(main_module.app)

    selected = client.post(f"/api/monitor/centralized/history/{first['id']}/select", json={})
    assert selected.status_code == 200
    snapshot = client.get("/api/monitor/centralized").json()
    assert snapshot["history_run_id"] == first["id"]
    file_response = client.get(
        "/api/monitor/centralized/file", params={"path": "workspace/state.txt"}
    )
    assert file_response.json()["content"] == "first result"

    launched = client.post("/api/monitor/centralized/run", json={"prompt": "continue first"})
    assert launched.status_code == 200
    child_id = launched.json()["history_run_id"]
    child = history.get_run("centralized", child_id)
    assert child is not None
    assert child["parent_run_id"] == first["id"]
    child_file = history.data_root("centralized", child_id) / "workspace" / "state.txt"
    assert child_file.read_text(encoding="utf-8") == "first result"
    child_file.write_text("child changed", encoding="utf-8")
    assert first_file.read_text(encoding="utf-8") == "first result"


    manager.jobs["test-runtime-job"].status = "success"
    fresh_mode = client.post("/api/monitor/centralized/history/new", json={})
    assert fresh_mode.status_code == 200
    assert fresh_mode.json()["selected_run_id"] is None
    fresh_snapshot = client.get("/api/monitor/centralized").json()
    assert fresh_snapshot["history_run_id"] is None
    assert fresh_snapshot["runtime_job"] is None
    assert fresh_snapshot["data_root"] == str(runtime_root / "data")

    fresh_launch = client.post("/api/monitor/centralized/run", json={"prompt": "fresh root"})
    assert fresh_launch.status_code == 200
    fresh_id = fresh_launch.json()["history_run_id"]
    fresh_record = history.get_run("centralized", fresh_id)
    assert fresh_record is not None
    assert fresh_record["parent_run_id"] is None
    assert not (history.data_root("centralized", fresh_id) / "workspace" / "state.txt").exists()

def test_history_finalizer_persists_archived_usage_and_changes(tmp_path: Path, monkeypatch) -> None:
    runtime_root = tmp_path / "centralized"
    decentralized_root = tmp_path / "decentralized"
    for root in (runtime_root, decentralized_root):
        (root / "data" / "workspace").mkdir(parents=True)
        (root / "data" / "project_board").mkdir()
        (root / "data" / "knowledge_base").mkdir()
        (root / "logs").mkdir()
    roots = {"centralized": runtime_root, "decentralized": decentralized_root}
    history = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    run = history.create_run("centralized", "finalize")
    run_id = run["id"]
    trajectory_name = f"mini_traj_{run_id}_turn01.json"
    (runtime_root / "logs" / trajectory_name).write_text(
        json.dumps(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "extra": {
                            "response": {
                                "usage": {"prompt_tokens": 30, "completion_tokens": 7}
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    dispatch = json.dumps(
        {
            "type": "Message",
            "sender": "SwarmGroupChatManager_run/run",
            "receiver": "ProjectManager_run/run",
        }
    )
    llm_call = json.dumps(
        {
            "type": "LLMCall",
            "agent_id": "ProjectManager_run/run",
            "prompt_tokens": 100,
            "completion_tokens": 25,
        }
    )
    session_name = f"session_{run_id}.log"
    (runtime_root / "logs" / session_name).write_text(
        "".join(
            [
                "2026-08-12 10:00:00,000 [INFO] __main__: Starting SDLC for: demo\n",
                f"2026-08-12 10:00:02,000 [INFO] autogen_core.events: {dispatch}\n",
                f"2026-08-12 10:00:07,000 [INFO] autogen_core.events: {llm_call}\n",
                "2026-08-12 10:00:08,000 [INFO] autogen_core: "
                f"HandoffMessage(source='Engineer', content='trajectory: {runtime_root / 'logs' / trajectory_name}', target='ProjectManager')\n",
                "2026-08-12 10:00:20,000 [INFO] __main__: SDLC workflow finished.\n",
            ]
        ),
        encoding="utf-8",
    )
    job = Job(id="finished", command=["fake"], cwd=str(runtime_root), status="success")
    job.started_at = "2026-08-12T10:00:00+00:00"
    job.finished_at = "2026-08-12T10:00:20+00:00"
    job.return_code = 0
    monkeypatch.setattr(main_module, "runtime_roots", roots)
    monkeypatch.setattr(main_module, "history_store", history)
    monkeypatch.setattr(main_module, "monitor_service", MonitorService(roots))  # type: ignore[arg-type]

    asyncio.run(main_module._finalize_runtime_history("centralized", run_id, job))

    finalized = history.get_run("centralized", run_id)
    assert finalized is not None
    assert finalized["status"] == "success"
    assert finalized["return_code"] == 0
    assert finalized["usage"]["prompt_tokens"] == 130
    assert finalized["usage"]["completion_tokens"] == 32
    assert finalized["usage"]["total_tokens"] == 162
    assert finalized["changes"]["available"] is False
    assert "diff" not in finalized["changes"]
    assert (history.logs_root("centralized", run_id) / session_name).is_file()
    assert (history.logs_root("centralized", run_id) / trajectory_name).is_file()


def test_delete_selected_history_endpoint_resets_monitor(tmp_path: Path, monkeypatch) -> None:
    runtime_root = tmp_path / "centralized"
    decentralized_root = tmp_path / "decentralized"
    for root in (runtime_root, decentralized_root):
        (root / "data" / "workspace").mkdir(parents=True)
        (root / "data" / "project_board").mkdir()
        (root / "data" / "knowledge_base").mkdir()
        (root / "logs").mkdir()
    roots = {"centralized": runtime_root, "decentralized": decentralized_root}
    history = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    run = history.create_run("centralized", "delete me")
    history.update_run("centralized", run["id"], status="success")
    manager = FakeRuntimeManager(runtime_root)
    monkeypatch.setattr(main_module, "runtime_roots", roots)
    monkeypatch.setattr(main_module, "history_store", history)
    monkeypatch.setattr(main_module, "monitor_service", MonitorService(roots))  # type: ignore[arg-type]
    monkeypatch.setattr(main_module, "runtime_job_history_ids", {})
    monkeypatch.setitem(main_module.runtime_job_managers, "centralized", manager)
    monkeypatch.setitem(main_module.runtime_start_locks, "centralized", asyncio.Lock())
    client = TestClient(main_module.app)
    assert client.post(
        f"/api/monitor/centralized/history/{run['id']}/select", json={}
    ).status_code == 200

    response = client.delete(f"/api/monitor/centralized/history/{run['id']}")

    assert response.status_code == 200
    assert response.json() == {
        "deleted": True,
        "id": run["id"],
        "selected_run_id": None,
    }
    assert history.get_run("centralized", run["id"]) is None
    assert not history.run_root("centralized", run["id"]).exists()
    snapshot = client.get("/api/monitor/centralized").json()
    assert snapshot["history_run_id"] is None
    assert snapshot["session"] is None
    assert snapshot["messages"] == []
    assert snapshot["engineer_logs"] == []
    assert client.delete(
        f"/api/monitor/centralized/history/{run['id']}"
    ).status_code == 404
