import json
from pathlib import Path

import pytest

from app.jobs import Job
from app.run_history import RunDeletionBlockedError, RunHistoryStore


def make_roots(tmp_path: Path) -> dict:
    roots = {}
    for runtime in ("centralized", "decentralized"):
        root = tmp_path / runtime
        for name in ("workspace", "project_board", "knowledge_base"):
            (root / "data" / name).mkdir(parents=True, exist_ok=True)
        (root / "logs").mkdir()
        roots[runtime] = root
    return roots


def test_first_snapshot_and_child_continuation_are_isolated(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    source = roots["centralized"] / "data"
    (source / "workspace" / "state.txt").write_text("base", encoding="utf-8")
    (source / "workspace" / ".git").mkdir()
    (source / "workspace" / ".git" / "config").write_text("git metadata", encoding="utf-8")
    (source / "workspace" / "node_modules").mkdir()
    (source / "workspace" / "node_modules" / "dependency.js").write_text("ignored", encoding="utf-8")
    (source / "project_board" / "board.md").write_text("board", encoding="utf-8")
    (source / "knowledge_base" / "notes.md").write_text("notes", encoding="utf-8")
    store = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]

    parent = store.create_run("centralized", "first")
    parent_data = store.data_root("centralized", parent["id"])
    (parent_data / "workspace" / "state.txt").write_text("parent result", encoding="utf-8")
    store.update_run("centralized", parent["id"], status="success")
    child = store.create_run("centralized", "continue", parent["id"])
    child_data = store.data_root("centralized", child["id"])

    assert child["parent_run_id"] == parent["id"]
    assert (child_data / "workspace" / "state.txt").read_text(encoding="utf-8") == "parent result"
    assert (child_data / "project_board" / "board.md").read_text(encoding="utf-8") == "board"
    assert (child_data / "knowledge_base" / "notes.md").read_text(encoding="utf-8") == "notes"
    assert (child_data / "workspace" / ".git" / "config").is_file()
    assert not (child_data / "workspace" / "node_modules").exists()

    (child_data / "workspace" / "state.txt").write_text("child result", encoding="utf-8")
    assert (parent_data / "workspace" / "state.txt").read_text(encoding="utf-8") == "parent result"
    assert (source / "workspace" / "state.txt").read_text(encoding="utf-8") == "base"


def test_selection_persists_and_active_metadata_reconciles_on_restart(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    history_root = tmp_path / "history"
    store = RunHistoryStore(history_root, roots)  # type: ignore[arg-type]
    first = store.create_run("centralized", "one")
    second = store.create_run("centralized", "two", first["id"])
    store.select_run("centralized", first["id"])
    store.update_run("centralized", second["id"], status="running", job_id="job-2")
    session_name = f"session_{second['id']}.log"
    (roots["centralized"] / "logs" / session_name).write_text("partial session", encoding="utf-8")

    restarted = RunHistoryStore(history_root, roots)  # type: ignore[arg-type]

    assert restarted.selected_run_id("centralized") == first["id"]
    interrupted = restarted.get_run("centralized", second["id"])
    assert interrupted is not None
    assert interrupted["status"] == "interrupted"
    assert interrupted["finished_at"] is not None
    assert "restarted" in interrupted["error"].lower()
    assert (restarted.logs_root("centralized", second["id"]) / session_name).read_text(
        encoding="utf-8"
    ) == "partial session"
    assert not list(history_root.rglob("*.tmp"))


def test_archives_only_exact_run_logs_and_trajectories(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    store = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    run = store.create_run("centralized", "archive")
    run_id = run["id"]
    live_logs = roots["centralized"] / "logs"
    expected = {
        f"session_{run_id}.log": "session",
        f"mini_traj_{run_id}_turn01.json": "{}",
        f"mini_traj_{run_id}_turn02.json": "{}",
    }
    for name, content in expected.items():
        (live_logs / name).write_text(content, encoding="utf-8")
    (live_logs / "session_unrelated.log").write_text("other", encoding="utf-8")
    (live_logs / "mini_traj_unrelated_turn01.json").write_text("{}", encoding="utf-8")

    copied = store.archive_logs("centralized", run_id)

    assert set(copied) == set(expected)
    assert {path.name for path in store.logs_root("centralized", run_id).iterdir()} == set(expected)


def test_cleared_selection_persists_as_fresh_root_mode(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    (roots["centralized"] / "data" / "workspace" / "base.txt").write_text(
        "runtime base", encoding="utf-8"
    )
    history_root = tmp_path / "history"
    store = RunHistoryStore(history_root, roots)  # type: ignore[arg-type]
    previous = store.create_run("centralized", "previous")
    (store.data_root("centralized", previous["id"]) / "workspace" / "base.txt").write_text(
        "historical result", encoding="utf-8"
    )

    store.clear_selection("centralized")
    restarted = RunHistoryStore(history_root, roots)  # type: ignore[arg-type]

    assert restarted.selected_run_id("centralized") is None
    selection = json.loads((history_root / "selection.json").read_text(encoding="utf-8"))
    assert selection["centralized"] is None
    fresh = restarted.create_run(
        "centralized", "fresh", restarted.selected_run_id("centralized")
    )
    assert fresh["parent_run_id"] is None
    assert (
        restarted.data_root("centralized", fresh["id"]) / "workspace" / "base.txt"
    ).read_text(encoding="utf-8") == "runtime base"


def test_snapshot_rejects_symlink_escape(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (roots["centralized"] / "data" / "workspace" / "escape").symlink_to(outside)
    store = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="unsafe symlink"):
        store.create_run("centralized", "unsafe")


def test_job_environment_is_private() -> None:
    job = Job(
        id="job",
        command=["python", "main.py"],
        cwd="/runtime",
        env={"API_KEY": "do-not-expose", "MAS_RUN_ID": "run"},
    )

    serialized = json.dumps(job.to_dict())

    assert "API_KEY" not in serialized
    assert "do-not-expose" not in serialized
    assert "env" not in job.to_dict()


def test_monitor_observation_uses_exact_selected_snapshot(tmp_path: Path) -> None:
    from app.monitor import MonitorService

    roots = make_roots(tmp_path)
    selected_data = tmp_path / "selected" / "data"
    selected_logs = tmp_path / "selected" / "logs"
    (selected_data / "workspace").mkdir(parents=True)
    selected_logs.mkdir(parents=True)
    (selected_data / "workspace" / "selected.txt").write_text("selected state", encoding="utf-8")
    session_name = "session_selected-run.log"
    (selected_logs / session_name).write_text(
        "2026-08-12 12:00:00,000 [INFO] __main__: [Engineer] selected message\n"
        "2026-08-12 12:00:01,000 [INFO] autogen_core: "
        "HandoffMessage(source='Engineer', content='trajectory: "
        "mini_traj_legacy-trajectory_turn01.json', target='ProjectManager')\n",
        encoding="utf-8",
    )
    (selected_logs / "mini_traj_legacy-trajectory_turn01.json").write_text(
        json.dumps({"info": {}, "messages": []}), encoding="utf-8"
    )
    (selected_logs / "mini_traj_other-run_turn01.json").write_text(
        json.dumps({"info": {}, "messages": []}), encoding="utf-8"
    )
    (roots["centralized"] / "logs" / "session_newer.log").write_text(
        "2026-08-12 13:00:00,000 [INFO] __main__: [QA] unrelated\n", encoding="utf-8"
    )
    service = MonitorService(roots)  # type: ignore[arg-type]
    service.set_observation(
        "centralized",
        data_root=selected_data,
        logs_root=selected_logs,
        session_name=session_name,
    )

    state = service.get_state("centralized")

    assert state["session"] == session_name
    assert [message["content"] for message in state["messages"]] == ["selected message"]
    assert [entry["path"] for entry in state["data_entries"] if entry["kind"] == "file"] == [
        "workspace/selected.txt"
    ]
    assert [item["name"] for item in state["engineer_logs"]] == [
        "mini_traj_legacy-trajectory_turn01.json"
    ]
    assert service.read_data_file("centralized", "workspace/selected.txt")["content"] == "selected state"


def test_delete_run_guards_dependencies_and_clears_selected_state(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    store = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    parent = store.create_run("centralized", "parent")
    store.update_run("centralized", parent["id"], status="success")
    child = store.create_run("centralized", "child", parent["id"])
    store.update_run("centralized", child["id"], status="success")
    store.select_run("centralized", parent["id"])

    with pytest.raises(RunDeletionBlockedError) as blocked:
        store.delete_run("centralized", parent["id"])
    assert blocked.value.dependent_run_ids == [child["id"]]
    assert store.get_run("centralized", parent["id"]) is not None

    store.delete_run("centralized", child["id"])
    deleted = store.delete_run("centralized", parent["id"])

    assert deleted["id"] == parent["id"]
    assert store.get_run("centralized", child["id"]) is None
    assert store.get_run("centralized", parent["id"]) is None
    assert store.selected_run_id("centralized") is None
    assert not store.run_root("centralized", parent["id"]).exists()


def test_delete_run_rejects_active_and_invalid_ids(tmp_path: Path) -> None:
    roots = make_roots(tmp_path)
    store = RunHistoryStore(tmp_path / "history", roots)  # type: ignore[arg-type]
    active = store.create_run("centralized", "active")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")

    with pytest.raises(RunDeletionBlockedError, match="Active"):
        store.delete_run("centralized", active["id"])
    with pytest.raises(FileNotFoundError):
        store.delete_run("centralized", "../outside.txt")

    assert outside.read_text(encoding="utf-8") == "keep"
    assert store.get_run("centralized", active["id"]) is not None
