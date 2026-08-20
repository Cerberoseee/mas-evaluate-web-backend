import json
import shutil
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_module
from app.monitor import MAX_DIFF_BYTES, MonitorService


def make_runtime(tmp_path: Path) -> tuple[MonitorService, Path]:
    centralized = tmp_path / "centralized"
    decentralized = tmp_path / "decentralized"
    (centralized / "logs").mkdir(parents=True)
    (centralized / "data" / "workspace").mkdir(parents=True)
    service = MonitorService(
        {"centralized": centralized, "decentralized": decentralized}  # type: ignore[arg-type]
    )
    return service, centralized


def log_line(timestamp: str, logger: str, body: str) -> str:
    return f"{timestamp} [INFO] {logger}: {body}\n"


def test_usage_aggregates_autogen_engineer_tokens_and_latency(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    trajectory_name = "mini_traj_usage_turn01.json"
    (root / "logs" / trajectory_name).write_text(
        json.dumps(
            {
                "messages": [
                    {
                        "role": "assistant",
                        "extra": {
                            "response": {
                                "usage": {"prompt_tokens": 30, "completion_tokens": 7, "total_tokens": 37}
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    dispatch = {
        "type": "Message",
        "sender": "SwarmGroupChatManager_run/run",
        "receiver": "ProjectManager_run/run",
    }
    llm_call = {
        "type": "LLMCall",
        "agent_id": "ProjectManager_run/run",
        "prompt_tokens": 100,
        "completion_tokens": 25,
    }
    session = root / "logs" / "session_usage.log"
    session.write_text(
        "".join(
            [
                log_line("2026-08-12 10:00:00,000", "__main__", "Starting SDLC for: demo"),
                log_line("2026-08-12 10:00:02,000", "autogen_core.events", json.dumps(dispatch)),
                log_line("2026-08-12 10:00:07,000", "autogen_core.events", json.dumps(llm_call)),
                log_line(
                    "2026-08-12 10:00:08,000",
                    "autogen_core",
                    f"HandoffMessage(source='Engineer', content='trajectory: {root / 'logs' / trajectory_name}', target='ProjectManager')",
                ),
                log_line("2026-08-12 10:00:20,000", "__main__", "SDLC workflow finished."),
            ]
        ),
        encoding="utf-8",
    )

    usage = service.get_state("centralized")["usage"]

    assert usage["prompt_tokens"] == 130
    assert usage["completion_tokens"] == 32
    assert usage["total_tokens"] == 162
    assert usage["autogen_calls"] == 1
    assert usage["engineer_calls"] == 1
    assert usage["llm_calls"] == 2
    assert usage["average_latency_seconds"] == 5.0
    assert usage["last_latency_seconds"] == 5.0
    assert usage["elapsed_seconds"] == 20.0


def git(workspace: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Test User", "-c", "user.email=test@example.com", *args],
        cwd=workspace,
        check=True,
        capture_output=True,
    )


def initialize_repo(workspace: Path) -> None:
    git(workspace, "init", "-q")
    (workspace / "modified.txt").write_text("before\n", encoding="utf-8")
    (workspace / "deleted.txt").write_text("remove me\n", encoding="utf-8")
    git(workspace, "add", ".")
    git(workspace, "commit", "-qm", "initial files")


def test_changes_combines_modified_deleted_staged_and_untracked_files(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    workspace = root / "data" / "workspace"
    initialize_repo(workspace)
    (workspace / "modified.txt").write_text("before\nafter\n", encoding="utf-8")
    (workspace / "deleted.txt").unlink()
    (workspace / "staged.txt").write_text("staged\n", encoding="utf-8")
    git(workspace, "add", "staged.txt")
    (workspace / "untracked.txt").write_text("new file\nsecond line\n", encoding="utf-8")
    index_before = (workspace / ".git" / "index").read_bytes()

    changes = service.get_changes("centralized")
    statuses = {item["path"]: item["status"] for item in changes["files"]}

    assert (workspace / ".git" / "index").read_bytes() == index_before

    assert changes["available"] is True
    assert changes["source"] == "working_tree"
    assert statuses == {
        "deleted.txt": "deleted",
        "modified.txt": "modified",
        "staged.txt": "added",
        "untracked.txt": "added",
    }
    assert "diff --git a/modified.txt b/modified.txt" in changes["diff"]
    assert "diff --git a/staged.txt b/staged.txt" in changes["diff"]
    assert changes["diff"].count("diff --git a/staged.txt b/staged.txt") == 1
    assert "diff --git a/untracked.txt b/untracked.txt" in changes["diff"]
    assert changes["additions"] >= 4
    assert changes["deletions"] >= 1


def test_clean_workspace_falls_back_to_latest_commit(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    workspace = root / "data" / "workspace"
    initialize_repo(workspace)

    changes = service.get_changes("centralized")

    assert changes["available"] is True
    assert changes["source"] == "latest_commit"
    assert changes["commit"]["subject"] == "initial files"
    assert changes["file_count"] == 2
    assert "diff --git" in changes["diff"]


def test_changes_do_not_mutate_copied_snapshot_index(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    workspace = root / "data" / "workspace"
    initialize_repo(workspace)
    (workspace / "modified.txt").write_text("before\nafter\n", encoding="utf-8")
    selected_data = tmp_path / "selected-data"
    copied_workspace = selected_data / "workspace"
    shutil.copytree(workspace, copied_workspace)
    service.set_observation(
        "centralized",
        data_root=selected_data,
        logs_root=root / "logs",
        session_name=None,
    )
    index = copied_workspace / ".git" / "index"
    before = index.read_bytes()

    changes = service.get_changes("centralized")

    assert changes["available"] is True
    assert index.read_bytes() == before
    assert "diff --git" in changes["diff"]


def test_changes_are_bounded_and_missing_repo_is_safe(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    workspace = root / "data" / "workspace"
    no_repo = service.get_changes("centralized")
    assert no_repo["available"] is False

    initialize_repo(workspace)
    (workspace / "huge.txt").write_text("x" * (MAX_DIFF_BYTES + 100_000), encoding="utf-8")
    bounded = service.get_changes("centralized")

    assert bounded["available"] is True
    assert bounded["truncated"] is True
    assert len(bounded["diff"].encode("utf-8")) <= MAX_DIFF_BYTES


def test_changes_endpoint_uses_fixed_runtime_workspace(tmp_path: Path, monkeypatch) -> None:
    service, root = make_runtime(tmp_path)
    initialize_repo(root / "data" / "workspace")
    monkeypatch.setattr(main_module, "monitor_service", service)
    client = TestClient(main_module.app)

    response = client.get("/api/monitor/centralized/changes")
    invalid_runtime = client.get("/api/monitor/../../changes")

    assert response.status_code == 200
    assert response.json()["source"] == "latest_commit"
    assert invalid_runtime.status_code in {404, 422}


def test_changes_preserve_rename_source_and_destination(tmp_path: Path) -> None:
    service, root = make_runtime(tmp_path)
    workspace = root / "data" / "workspace"
    initialize_repo(workspace)
    git(workspace, "mv", "modified.txt", "renamed.txt")

    changes = service.get_changes("centralized")
    renamed = next(item for item in changes["files"] if item["status"] == "renamed")

    assert renamed["path"] == "renamed.txt"
    assert renamed["previous_path"] == "modified.txt"
