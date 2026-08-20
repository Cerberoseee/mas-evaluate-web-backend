from pathlib import Path

from app.monitor import MonitorService


def write_log(root: Path, content: str) -> Path:
    logs = root / "logs"
    logs.mkdir(parents=True)
    path = logs / "session_test.log"
    path.write_text(content, encoding="utf-8")
    return path


def test_monitor_parses_messages_active_agent_and_data(tmp_path: Path) -> None:
    centralized = tmp_path / "centralized"
    decentralized = tmp_path / "decentralized"
    log = write_log(
        centralized,
        "\n".join(
            [
                "2026-08-12 18:31:31,941 [INFO] __main__: Starting SDLC for: demo",
                "2026-08-12 18:31:32,034 [INFO] __main__: [user] Build a demo",
                "2026-08-12 18:31:54,714 [INFO] __main__: [ProjectManager] Planning the work",
                "2026-08-12 18:31:55,714 [INFO] __main__: [Engineer] [FunctionCall(id='1')]",
            ]
        )
        + "\n",
    )
    workspace = centralized / "data" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "main.py").write_text("print('ok')\n", encoding="utf-8")

    service = MonitorService(
        {"centralized": centralized, "decentralized": decentralized}  # type: ignore[arg-type]
    )
    state = service.get_state("centralized")

    assert state["session"] == "session_test.log"
    assert state["status"] == "running"
    assert state["active_agent"] == "Engineer"
    assert [message["source"] for message in state["messages"]] == ["user", "ProjectManager", "Engineer"]
    assert state["messages"][-1]["type"] == "tool_call"
    assert any(entry["path"] == "workspace/main.py" for entry in state["data_entries"])
    assert next(agent for agent in state["agents"] if agent["name"] == "Engineer")["active"] is True

    with log.open("a", encoding="utf-8") as handle:
        handle.write("2026-08-12 18:32:00,000 [INFO] __main__: SDLC workflow finished.\n")

    completed = service.get_state("centralized")
    assert completed["status"] == "completed"
    assert completed["active_agent"] is None
    assert all(agent["active"] is False for agent in completed["agents"])


def test_monitor_returns_idle_state_without_session(tmp_path: Path) -> None:
    roots = {
        "centralized": tmp_path / "centralized",
        "decentralized": tmp_path / "decentralized",
    }
    service = MonitorService(roots)  # type: ignore[arg-type]

    state = service.get_state("decentralized")

    assert state["status"] == "idle"
    assert state["session"] is None
    assert state["messages"] == []
    assert state["data_entries"] == []


def test_monitor_uses_handoff_target_as_active_turn(tmp_path: Path) -> None:
    centralized = tmp_path / "centralized"
    decentralized = tmp_path / "decentralized"
    write_log(
        centralized,
        "\n".join(
            [
                "2026-08-12 18:31:31,941 [INFO] __main__: Starting SDLC for: demo",
                "2026-08-12 18:31:54,714 [INFO] __main__: [Engineer] Implementation complete",
                "2026-08-12 18:31:54,715 [INFO] autogen_core: Publishing message: "
                "HandoffMessage(id='1', source='Engineer', content='done', target='ProjectManager')",
                "2026-08-12 18:31:54,716 [INFO] __main__: [Engineer] Engineer completed the turn",
            ]
        )
        + "\n",
    )
    service = MonitorService(
        {"centralized": centralized, "decentralized": decentralized}  # type: ignore[arg-type]
    )

    state = service.get_state("centralized")

    assert state["active_agent"] == "ProjectManager"
    assert state["messages"][-1]["type"] == "handoff"
    assert next(agent for agent in state["agents"] if agent["name"] == "ProjectManager")["active"] is True
