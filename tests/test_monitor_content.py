import json
from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main_module
from app.monitor import MAX_FILE_PREVIEW_BYTES, MonitorService, PayloadTooLargeError


def make_service(tmp_path: Path) -> tuple[MonitorService, Path]:
    centralized = tmp_path / "centralized"
    decentralized = tmp_path / "decentralized"
    (centralized / "data").mkdir(parents=True)
    (centralized / "logs").mkdir(parents=True)
    service = MonitorService(
        {"centralized": centralized, "decentralized": decentralized}  # type: ignore[arg-type]
    )
    return service, centralized


def test_data_file_preview_is_bounded_and_binary_aware(tmp_path: Path) -> None:
    service, root = make_service(tmp_path)
    (root / "data" / "hello.txt").write_text("hello world", encoding="utf-8")
    (root / "data" / "large.txt").write_bytes(b"a" * (MAX_FILE_PREVIEW_BYTES + 50))
    (root / "data" / "image.bin").write_bytes(b"abc\0def")

    text = service.read_data_file("centralized", "hello.txt")
    large = service.read_data_file("centralized", "large.txt")
    binary = service.read_data_file("centralized", "image.bin")

    assert text["content"] == "hello world"
    assert text["binary"] is False
    assert large["truncated"] is True
    assert len(large["content"]) == MAX_FILE_PREVIEW_BYTES
    assert binary["binary"] is True
    assert binary["content"] is None


def test_data_file_preview_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    service, root = make_service(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    (root / "data" / "escape.txt").symlink_to(outside)

    for path in ("../secret.txt", str(outside), "escape.txt", "."):
        try:
            service.read_data_file("centralized", path)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError(f"unsafe path was readable: {path}")


def test_engineer_log_is_listed_and_normalized_without_hidden_context(tmp_path: Path) -> None:
    service, root = make_service(tmp_path)
    name = "mini_traj_20260812T120000Z_turn03.json"
    payload = {
        "info": {
            "exit_status": "Submitted",
            "model_stats": {"instance_cost": 0.125, "api_calls": 2},
        },
        "messages": [
            {"role": "system", "content": "hidden system prompt"},
            {"role": "user", "content": "very large task context"},
            {
                "role": "assistant",
                "content": "Inspecting files",
                "tool_calls": [
                    {
                        "type": "function",
                        "function": {
                            "name": "bash",
                            "arguments": json.dumps({"command": "ls -la"}),
                        },
                    }
                ],
            },
            {"role": "tool", "content": "file.py\nREADME.md"},
        ],
    }
    (root / "logs" / name).write_text(json.dumps(payload), encoding="utf-8")

    state = service.get_state("centralized")
    detail = service.read_engineer_log("centralized", name)

    assert state["engineer_logs"][0]["turn"] == 3
    assert detail["exit_status"] == "Submitted"
    assert detail["cost"] == 0.125
    assert [entry["role"] for entry in detail["entries"]] == ["assistant", "tool"]
    assert detail["entries"][0]["tool_calls"] == [{"name": "bash", "arguments": "ls -la"}]
    serialized = json.dumps(detail)
    assert "hidden system prompt" not in serialized
    assert "very large task context" not in serialized


def test_engineer_log_rejects_bad_name_invalid_json_and_oversize(tmp_path: Path) -> None:
    service, root = make_service(tmp_path)
    invalid_name = "mini_traj_bad_turn01.json"
    (root / "logs" / invalid_name).write_text("not json", encoding="utf-8")
    huge_name = "mini_traj_huge_turn02.json"
    (root / "logs" / huge_name).write_bytes(b"x" * (5 * 1024 * 1024 + 1))

    try:
        service.read_engineer_log("centralized", "../secret.json")
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("trajectory traversal was accepted")

    try:
        service.read_engineer_log("centralized", invalid_name)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid trajectory JSON was accepted")

    try:
        service.read_engineer_log("centralized", huge_name)
    except PayloadTooLargeError:
        pass
    else:
        raise AssertionError("oversize trajectory was accepted")


def test_content_endpoints_return_preview_and_security_errors(tmp_path: Path, monkeypatch) -> None:
    service, root = make_service(tmp_path)
    (root / "data" / "notes.md").write_text("# Notes", encoding="utf-8")
    name = "mini_traj_api_turn01.json"
    (root / "logs" / name).write_text(
        json.dumps({"info": {"exit_status": "Submitted"}, "messages": []}),
        encoding="utf-8",
    )
    monkeypatch.setattr(main_module, "monitor_service", service)
    client = TestClient(main_module.app)

    preview = client.get("/api/monitor/centralized/file", params={"path": "notes.md"})
    traversal = client.get("/api/monitor/centralized/file", params={"path": "../secret.txt"})
    engineer = client.get(f"/api/monitor/centralized/engineer-logs/{name}")

    assert preview.status_code == 200
    assert preview.json()["content"] == "# Notes"
    assert traversal.status_code == 404
    assert engineer.status_code == 200
    assert engineer.json()["turn"] == 1
