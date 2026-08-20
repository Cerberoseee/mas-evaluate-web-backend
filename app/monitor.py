"""Passive live monitor for centralized and decentralized MAS runtimes.

The monitor deliberately does not import or modify either runtime. It tails the
latest session log for agent messages and snapshots the runtime's data tree.
"""

from __future__ import annotations

import difflib
import json
import mimetypes
import os
import re
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

RuntimeName = Literal["centralized", "decentralized"]

AGENTS = (
    ("ProjectManager", "Plans work and routes the workflow"),
    ("Engineer", "Implements changes in the workspace"),
    ("CodeReviewer", "Reviews implementation quality"),
    ("QA", "Validates behavior and completion"),
)
AGENT_NAMES = {name for name, _ in AGENTS}
TARGET_NAMES = {
    "projectmanager": "ProjectManager",
    "engineer": "Engineer",
    "codereviewer": "CodeReviewer",
    "qa": "QA",
}
LOG_LINE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d+) "
    r"\[INFO\] __main__: \[(?P<source>[^\]]+)\] (?P<content>.*)$"
)
HANDOFF_LINE = re.compile(
    r"HandoffMessage\(.*?source='(?P<source>ProjectManager|Engineer|CodeReviewer|QA)'.*?"
    r"target='(?P<target>ProjectManager|Engineer|CodeReviewer|QA)'"
)
TRANSFER_TARGET = re.compile(
    r"(?:transfer_to_|Transferred to )(?P<target>project_?manager|engineer|code_?reviewer|qa)",
    re.IGNORECASE,
)
AUTOGEN_EVENT_MARKER = "[INFO] autogen_core.events: "
ENGINEER_TRAJECTORY = re.compile(r"mini_traj_[A-Za-z0-9_-]+_turn\d+\.json")
IGNORED_DIRECTORIES = {".git", ".venv", "__pycache__", "node_modules", "dist", "build"}
MAX_MESSAGES = 300
MAX_DATA_ENTRIES = 500
MAX_ENGINEER_LOGS = 40
MAX_FILE_PREVIEW_BYTES = 512 * 1024
MAX_TRAJECTORY_BYTES = 5 * 1024 * 1024
MAX_TRAJECTORY_ENTRIES = 200
MAX_TRAJECTORY_TEXT = 300_000
MAX_DIFF_BYTES = 1024 * 1024
MAX_DIFF_FILES = 200
MAX_GIT_METADATA_BYTES = 256 * 1024
MINI_TRAJ_NAME = re.compile(r"^mini_traj_[A-Za-z0-9_-]+_turn(?P<turn>\d+)\.json$")


class PayloadTooLargeError(ValueError):
    pass


@dataclass
class SessionCache:
    path: Path
    offset: int = 0
    messages: list[dict] = field(default_factory=list)
    status: str = "idle"
    active_agent: str | None = None
    pending_handoff_source: str | None = None
    pending_handoff_target: str | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    autogen_calls: int = 0
    engineer_prompt_tokens: int = 0
    engineer_completion_tokens: int = 0
    engineer_calls: int = 0
    latency_total_seconds: float = 0.0
    latency_samples: int = 0
    last_latency_seconds: float | None = None
    pending_llm_starts: dict[str, datetime] = field(default_factory=dict)
    processed_engineer_logs: set[str] = field(default_factory=set)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    last_event_at: datetime | None = None


class MonitorService:
    def __init__(self, roots: dict[RuntimeName, Path]) -> None:
        self.roots = {name: root.resolve() for name, root in roots.items()}
        self.data_roots = {name: root / "data" for name, root in self.roots.items()}
        self.logs_roots = {name: root / "logs" for name, root in self.roots.items()}
        self.session_names: dict[RuntimeName, str | None] = {name: None for name in self.roots}
        self._sessions: dict[RuntimeName, SessionCache] = {}

    def set_observation(
        self,
        runtime: RuntimeName,
        *,
        data_root: Path,
        logs_root: Path,
        session_name: str | None,
    ) -> None:
        self.data_roots[runtime] = data_root.resolve()
        self.logs_roots[runtime] = logs_root.resolve()
        self.session_names[runtime] = session_name
        self._sessions.pop(runtime, None)

    def get_state(self, runtime: RuntimeName) -> dict:
        root = self.roots[runtime]
        data_root = self.data_roots[runtime]
        logs_root = self.logs_roots[runtime]
        log_path = self._latest_session_log(logs_root, self.session_names[runtime])
        cache = self._refresh_session(runtime, log_path, logs_root)
        status = cache.status if cache else "idle"
        active_agent = cache.active_agent if cache else None

        if cache and status == "running" and self._is_stale(cache.path, root):
            status = "stale"
            active_agent = None
        if status != "running":
            active_agent = None

        messages = list(cache.messages) if cache else []
        return {
            "runtime": runtime,
            "runtime_root": str(root),
            "session": log_path.name if log_path else None,
            "status": status,
            "active_agent": active_agent,
            "agents": [
                {
                    "name": name,
                    "role": role,
                    "active": name == active_agent,
                }
                for name, role in AGENTS
            ],
            "messages": messages,
            "usage": self._usage(cache, status),
            "data_root": str(data_root),
            "data_entries": self._scan_data(data_root),
            "engineer_logs": self._scan_engineer_logs(
                logs_root,
                self.session_names[runtime],
                cache.processed_engineer_logs if cache else None,
            ),
            "updated_at": self._updated_at(log_path),
        }

    @staticmethod
    def _usage(cache: SessionCache | None, status: str) -> dict:
        if cache is None:
            return {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "llm_calls": 0,
                "autogen_calls": 0,
                "engineer_calls": 0,
                "elapsed_seconds": 0.0,
                "average_latency_seconds": None,
                "last_latency_seconds": None,
                "started_at": None,
                "finished_at": None,
            }
        prompt_tokens = cache.prompt_tokens + cache.engineer_prompt_tokens
        completion_tokens = cache.completion_tokens + cache.engineer_completion_tokens
        end_time = cache.finished_at
        if end_time is None:
            end_time = datetime.now().astimezone() if status == "running" else cache.last_event_at
        elapsed = 0.0
        if cache.started_at is not None and end_time is not None:
            elapsed = max(0.0, (end_time - cache.started_at).total_seconds())
        average_latency = None
        if cache.latency_samples:
            average_latency = cache.latency_total_seconds / cache.latency_samples
        return {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
            "llm_calls": cache.autogen_calls + cache.engineer_calls,
            "autogen_calls": cache.autogen_calls,
            "engineer_calls": cache.engineer_calls,
            "elapsed_seconds": round(elapsed, 3),
            "average_latency_seconds": round(average_latency, 3) if average_latency is not None else None,
            "last_latency_seconds": (
                round(cache.last_latency_seconds, 3) if cache.last_latency_seconds is not None else None
            ),
            "started_at": cache.started_at.isoformat() if cache.started_at else None,
            "finished_at": cache.finished_at.isoformat() if cache.finished_at else None,
        }

    def get_changes(self, runtime: RuntimeName) -> dict:
        workspace = (self.data_roots[runtime] / "workspace").resolve()
        if not workspace.is_dir():
            return self._empty_changes("Workspace does not exist")
        try:
            inside, _ = self._git_output(workspace, ["rev-parse", "--is-inside-work-tree"], 128)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return self._empty_changes("Workspace is not a Git repository")
        if inside.strip() != "true":
            return self._empty_changes("Workspace is not a Git repository")

        try:
            status_text, status_truncated = self._git_output(
                workspace,
                ["status", "--porcelain=v1", "-z", "--untracked-files=all"],
                MAX_GIT_METADATA_BYTES,
            )
            status_entries = self._parse_git_status(status_text)
            dirty = bool(status_entries)
            source = "working_tree" if dirty else "latest_commit"
            commit = self._git_commit(workspace)
            truncated = status_truncated

            if dirty:
                staged, staged_truncated = self._git_output(
                    workspace,
                    ["diff", "--no-ext-diff", "--no-textconv", "--cached", "--"],
                    MAX_DIFF_BYTES,
                )
                unstaged, unstaged_truncated = self._git_output(
                    workspace,
                    ["diff", "--no-ext-diff", "--no-textconv", "--"],
                    MAX_DIFF_BYTES,
                )
                diff = "\n".join(part for part in (staged, unstaged) if part)
                truncated = truncated or staged_truncated or unstaged_truncated
                untracked = [entry["path"] for entry in status_entries if entry.get("untracked")]
                untracked_diff, untracked_truncated = self._untracked_diff(workspace, untracked)
                if untracked_diff:
                    diff = "\n".join(part for part in (diff, untracked_diff) if part)
                truncated = truncated or untracked_truncated
                numstat_parts = []
                for args in (
                    ["diff", "--numstat", "--cached", "--"],
                    ["diff", "--numstat", "--"],
                ):
                    output, was_truncated = self._git_output(workspace, args, MAX_GIT_METADATA_BYTES)
                    numstat_parts.append(output)
                    truncated = truncated or was_truncated
                stats = self._parse_numstat("\n".join(numstat_parts))
                for path in untracked:
                    if path not in stats:
                        try:
                            with (workspace / path).open("rb") as handle:
                                raw = handle.read(MAX_DIFF_BYTES + 1)
                            additions = raw[:MAX_DIFF_BYTES].count(b"\n")
                            if raw and not raw[:MAX_DIFF_BYTES].endswith(b"\n"):
                                additions += 1
                            stats[path] = (additions, 0)
                            if len(raw) > MAX_DIFF_BYTES:
                                truncated = True
                        except OSError:
                            stats[path] = (0, 0)
            else:
                diff, truncated = self._git_output(
                    workspace,
                    ["show", "--format=", "--no-ext-diff", "--no-textconv", "HEAD", "--"],
                    MAX_DIFF_BYTES,
                )
                numstat, numstat_truncated = self._git_output(
                    workspace,
                    ["show", "--numstat", "--format=", "HEAD", "--"],
                    MAX_GIT_METADATA_BYTES,
                )
                truncated = truncated or numstat_truncated
                stats = self._parse_numstat(numstat)
                status_entries = [
                    {"path": path, "status": "changed"} for path in stats
                ]

            raw_diff = diff.encode("utf-8", errors="replace")
            if len(raw_diff) > MAX_DIFF_BYTES:
                diff = raw_diff[:MAX_DIFF_BYTES].decode("utf-8", errors="replace")
                truncated = True
            files = []
            seen = set()
            for entry in status_entries:
                path = entry["path"]
                if path in seen or len(files) >= MAX_DIFF_FILES:
                    continue
                seen.add(path)
                additions, deletions = stats.get(path, (0, 0))
                files.append(
                    {
                        "path": path,
                        "previous_path": entry.get("previous_path"),
                        "status": entry["status"],
                        "additions": additions,
                        "deletions": deletions,
                    }
                )
            if len(status_entries) > MAX_DIFF_FILES:
                truncated = True
            return {
                "available": True,
                "source": source,
                "workspace": str(workspace),
                "files": files,
                "file_count": len(files),
                "additions": sum(item["additions"] for item in files),
                "deletions": sum(item["deletions"] for item in files),
                "diff": diff,
                "truncated": truncated,
                "commit": commit,
                "message": None,
            }
        except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
            return self._empty_changes(f"Unable to read Git changes: {exc}")

    @staticmethod
    def _empty_changes(message: str) -> dict:
        return {
            "available": False,
            "source": "none",
            "workspace": None,
            "files": [],
            "file_count": 0,
            "additions": 0,
            "deletions": 0,
            "diff": "",
            "truncated": False,
            "commit": None,
            "message": message,
        }

    @staticmethod
    def _git_output(workspace: Path, args: list[str], limit: int) -> tuple[str, bool]:
        with tempfile.TemporaryDirectory() as temporary_directory, tempfile.TemporaryFile() as output:
            environment = os.environ.copy()
            environment["GIT_OPTIONAL_LOCKS"] = "0"
            git_dir = subprocess.run(
                ["git", "rev-parse", "--absolute-git-dir"],
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
            if git_dir.returncode == 0:
                source_index = Path(
                    git_dir.stdout.decode("utf-8", errors="replace").strip()
                ) / "index"
                temporary_index = Path(temporary_directory) / "index"
                if source_index.is_file():
                    shutil.copyfile(source_index, temporary_index)
                environment["GIT_INDEX_FILE"] = str(temporary_index)
            result = subprocess.run(
                ["git", "--no-optional-locks", "-c", "core.quotepath=false", *args],
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.PIPE,
                timeout=5,
                check=False,
                env=environment,
            )
            if result.returncode != 0:
                error = result.stderr[:2_000].decode("utf-8", errors="replace").strip()
                raise ValueError(error or f"git exited with {result.returncode}")
            output.seek(0)
            raw = output.read(limit + 1)
        return raw[:limit].decode("utf-8", errors="replace"), len(raw) > limit

    @staticmethod
    def _parse_git_status(status_text: str) -> list[dict]:
        records = status_text.rstrip("\0").split("\0") if status_text else []
        entries = []
        index = 0
        while index < len(records):
            record = records[index]
            if len(record) < 4:
                index += 1
                continue
            code = record[:2]
            path = record[3:]
            previous_path = None
            if "R" in code or "C" in code:
                if index + 1 < len(records):
                    previous_path = records[index + 1]
                index += 1  # porcelain -z emits destination first, then source
            if code == "??" or "A" in code:
                label = "added"
            elif "D" in code:
                label = "deleted"
            elif "R" in code:
                label = "renamed"
            elif "C" in code:
                label = "copied"
            elif "M" in code:
                label = "modified"
            else:
                label = "changed"
            entries.append(
                {
                    "path": path,
                    "previous_path": previous_path,
                    "status": label,
                    "untracked": code == "??",
                }
            )
            index += 1
        return entries

    @staticmethod
    def _parse_numstat(text: str) -> dict[str, tuple[int, int]]:
        stats: dict[str, tuple[int, int]] = {}
        for line in text.splitlines():
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            added = int(parts[0]) if parts[0].isdigit() else 0
            deleted = int(parts[1]) if parts[1].isdigit() else 0
            path = parts[-1]
            previous = stats.get(path, (0, 0))
            stats[path] = (previous[0] + added, previous[1] + deleted)
        return stats

    @staticmethod
    def _untracked_diff(workspace: Path, paths: list[str]) -> tuple[str, bool]:
        parts: list[str] = []
        size = 0
        truncated = False
        for relative in paths:
            if len(parts) >= MAX_DIFF_FILES:
                truncated = True
                break
            try:
                path = (workspace / relative).resolve(strict=True)
                path.relative_to(workspace)
                if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
                    continue
                remaining_budget = max(0, MAX_DIFF_BYTES - size)
                if remaining_budget == 0:
                    truncated = True
                    break
                with path.open("rb") as handle:
                    raw = handle.read(remaining_budget + 1)
                if len(raw) > remaining_budget:
                    raw = raw[:remaining_budget]
                    truncated = True
            except (OSError, ValueError):
                continue
            if b"\0" in raw[:8_192]:
                patch = f"diff --git a/{relative} b/{relative}\nnew file mode 100644\nBinary files /dev/null and b/{relative} differ\n"
            else:
                text = raw.decode("utf-8", errors="replace")
                patch = "".join(
                    [
                        f"diff --git a/{relative} b/{relative}\n",
                        "new file mode 100644\n",
                        *difflib.unified_diff(
                            [],
                            text.splitlines(keepends=True),
                            fromfile="/dev/null",
                            tofile=f"b/{relative}",
                        ),
                    ]
                )
            encoded_size = len(patch.encode("utf-8", errors="replace"))
            if size + encoded_size > MAX_DIFF_BYTES:
                remaining = MAX_DIFF_BYTES - size
                if remaining > 0:
                    parts.append(patch.encode("utf-8")[:remaining].decode("utf-8", errors="replace"))
                truncated = True
                break
            parts.append(patch)
            size += encoded_size
        return "\n".join(parts), truncated

    @staticmethod
    def _git_commit(workspace: Path) -> dict | None:
        try:
            output, _ = MonitorService._git_output(
                workspace,
                ["log", "-1", "--format=%H%x00%s%x00%an%x00%aI"],
                16_384,
            )
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return None
        parts = output.strip().split("\0")
        if len(parts) != 4:
            return None
        return {"sha": parts[0], "subject": parts[1], "author": parts[2], "authored_at": parts[3]}

    def read_data_file(self, runtime: RuntimeName, relative_path: str) -> dict:
        data_root = self.data_roots[runtime].resolve()
        path, safe_relative = self._resolve_regular_file(data_root, relative_path)
        with path.open("rb") as handle:
            raw = handle.read(MAX_FILE_PREVIEW_BYTES + 1)
        truncated = len(raw) > MAX_FILE_PREVIEW_BYTES
        raw = raw[:MAX_FILE_PREVIEW_BYTES]
        is_binary = b"\0" in raw
        return {
            "path": safe_relative.as_posix(),
            "size": path.stat().st_size,
            "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            "mime_type": mimetypes.guess_type(path.name)[0] or "text/plain",
            "binary": is_binary,
            "truncated": truncated,
            "content": None if is_binary else raw.decode("utf-8", errors="replace"),
        }

    def read_engineer_log(self, runtime: RuntimeName, name: str) -> dict:
        if not MINI_TRAJ_NAME.fullmatch(name):
            raise FileNotFoundError(name)
        logs_root = self.logs_roots[runtime].resolve()
        path, _ = self._resolve_regular_file(logs_root, name)
        if path.stat().st_size > MAX_TRAJECTORY_BYTES:
            raise PayloadTooLargeError(
                f"Engineer log exceeds the {MAX_TRAJECTORY_BYTES // (1024 * 1024)} MB limit"
            )
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Engineer log is not valid UTF-8 JSON") from exc

        info = payload.get("info") if isinstance(payload, dict) else {}
        info = info if isinstance(info, dict) else {}
        model_stats = info.get("model_stats")
        model_stats = model_stats if isinstance(model_stats, dict) else {}
        raw_messages = payload.get("messages") if isinstance(payload, dict) else []
        raw_messages = raw_messages if isinstance(raw_messages, list) else []
        entries, content_truncated = self._normalize_trajectory_messages(raw_messages)
        match = MINI_TRAJ_NAME.fullmatch(name)
        return {
            "name": name,
            "turn": int(match.group("turn")) if match else None,
            "size": path.stat().st_size,
            "modified_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            "exit_status": str(info.get("exit_status") or "unknown"),
            "cost": model_stats.get("instance_cost"),
            "api_calls": model_stats.get("api_calls"),
            "entries": entries,
            "truncated": content_truncated,
        }

    @staticmethod
    def _resolve_regular_file(root: Path, relative_path: str) -> tuple[Path, Path]:
        if not relative_path or "\0" in relative_path:
            raise FileNotFoundError(relative_path)
        try:
            path = (root / relative_path).resolve(strict=True)
            safe_relative = path.relative_to(root)
        except (OSError, RuntimeError, ValueError) as exc:
            raise FileNotFoundError(relative_path) from exc
        try:
            mode = path.stat().st_mode
        except OSError as exc:
            raise FileNotFoundError(relative_path) from exc
        if not stat.S_ISREG(mode):
            raise FileNotFoundError(relative_path)
        return path, safe_relative

    @staticmethod
    def _scan_engineer_logs(
        logs_root: Path,
        session_name: str | None = None,
        referenced_names: set[str] | None = None,
    ) -> list[dict]:
        if not logs_root.is_dir() or session_name == "":
            return []
        if referenced_names:
            paths = [logs_root / name for name in sorted(referenced_names) if MINI_TRAJ_NAME.fullmatch(name)]
        else:
            pattern = "mini_traj_*_turn*.json"
            if session_name and session_name.startswith("session_") and session_name.endswith(".log"):
                run_id = session_name[len("session_") : -len(".log")]
                pattern = f"mini_traj_{run_id}_turn*.json"
            paths = list(logs_root.glob(pattern))
        candidates: list[tuple[float, Path]] = []
        for path in paths:
            try:
                if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
                    continue
                candidates.append((path.stat().st_mtime, path))
            except OSError:
                continue
        results = []
        for modified, path in sorted(candidates, key=lambda item: item[0], reverse=True)[:MAX_ENGINEER_LOGS]:
            match = MINI_TRAJ_NAME.fullmatch(path.name)
            if not match:
                continue
            results.append(
                {
                    "name": path.name,
                    "turn": int(match.group("turn")),
                    "size": path.stat().st_size,
                    "modified_at": datetime.fromtimestamp(modified, timezone.utc).isoformat(),
                }
            )
        return results

    @staticmethod
    def _normalize_trajectory_messages(messages: list) -> tuple[list[dict], bool]:
        entries: list[dict] = []
        remaining = MAX_TRAJECTORY_TEXT
        truncated = False

        def clip(value: object, limit: int = 12_000) -> str:
            nonlocal remaining, truncated
            if value is None:
                return ""
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            allowed = min(limit, remaining)
            if len(text) > allowed:
                truncated = True
            result = text[:allowed]
            remaining -= len(result)
            return result

        for message in messages:
            if len(entries) >= MAX_TRAJECTORY_ENTRIES or remaining <= 0:
                truncated = True
                break
            if not isinstance(message, dict):
                continue
            role = str(message.get("role") or "unknown")
            if role in {"system", "user"}:
                continue
            content = clip(message.get("content"))
            tools = []
            raw_tools = message.get("tool_calls")
            if isinstance(raw_tools, list):
                for tool in raw_tools:
                    if not isinstance(tool, dict) or remaining <= 0:
                        continue
                    function = tool.get("function")
                    function = function if isinstance(function, dict) else {}
                    arguments: object = function.get("arguments") or ""
                    if isinstance(arguments, str):
                        try:
                            parsed_arguments = json.loads(arguments)
                            if isinstance(parsed_arguments, dict) and "command" in parsed_arguments:
                                arguments = parsed_arguments["command"]
                        except json.JSONDecodeError:
                            pass
                    tools.append(
                        {
                            "name": str(function.get("name") or tool.get("type") or "tool"),
                            "arguments": clip(arguments),
                        }
                    )
            if content or tools:
                entries.append({"role": role, "content": content, "tool_calls": tools})
        return entries, truncated

    @staticmethod
    def _latest_session_log(logs_root: Path, session_name: str | None = None) -> Path | None:
        if not logs_root.is_dir():
            return None
        if session_name is not None:
            if not session_name:
                return None
            exact = logs_root / session_name
            return exact if exact.is_file() and not exact.is_symlink() else None
        candidates = list(logs_root.glob("session_*.log"))
        return max(candidates, key=lambda path: path.stat().st_mtime, default=None)

    def _refresh_session(
        self, runtime: RuntimeName, path: Path | None, logs_root: Path
    ) -> SessionCache | None:
        if path is None:
            self._sessions.pop(runtime, None)
            return None

        cache = self._sessions.get(runtime)
        if cache is None or cache.path != path:
            cache = SessionCache(path=path)
            self._sessions[runtime] = cache

        try:
            size = path.stat().st_size
            if size < cache.offset:
                cache = SessionCache(path=path)
                self._sessions[runtime] = cache
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                handle.seek(cache.offset)
                while line := handle.readline():
                    line_offset = cache.offset
                    cache.offset = handle.tell()
                    self._consume_line(cache, line.rstrip("\r\n"), line_offset, logs_root)
        except OSError:
            return cache
        return cache

    @staticmethod
    def _consume_line(cache: SessionCache, line: str, offset: int, logs_root: Path) -> None:
        timestamp = MonitorService._parse_log_datetime(line[:23])
        if timestamp is not None:
            cache.last_event_at = timestamp
        if "Starting SDLC for:" in line:
            cache.status = "running"
            cache.started_at = timestamp or cache.started_at
            cache.finished_at = None
        elif "SDLC workflow stopped due to" in line:
            cache.status = "failed"
            cache.finished_at = timestamp
            cache.active_agent = None
            cache.pending_handoff_source = None
            cache.pending_handoff_target = None
        elif "SDLC workflow finished." in line:
            if cache.status != "failed":
                cache.status = "completed"
            cache.finished_at = timestamp
            cache.active_agent = None
            cache.pending_handoff_source = None
            cache.pending_handoff_target = None

        MonitorService._consume_usage_event(cache, line, timestamp)
        MonitorService._consume_engineer_usage(cache, line, logs_root)

        handoff_event = HANDOFF_LINE.search(line)
        if handoff_event:
            cache.pending_handoff_source = handoff_event.group("source")
            cache.pending_handoff_target = handoff_event.group("target")
            cache.active_agent = handoff_event.group("target")

        match = LOG_LINE.match(line)
        if not match:
            return
        source = match.group("source")
        content = match.group("content").strip()
        if not content:
            return

        lowered = content.lower()
        transfer_match = TRANSFER_TARGET.search(content)
        has_transfer_event = (
            "functioncall(" in lowered
            or "functionexecutionresult" in lowered
            or lowered.startswith("transferred to ")
        )
        explicit_target = None
        if transfer_match and has_transfer_event:
            explicit_target = TARGET_NAMES.get(transfer_match.group("target").replace("_", "").lower())

        handoff_target = explicit_target
        if source in AGENT_NAMES:
            if explicit_target is not None:
                cache.active_agent = explicit_target
                if cache.pending_handoff_source == source:
                    cache.pending_handoff_source = None
                    cache.pending_handoff_target = None
            elif cache.pending_handoff_source == source and cache.pending_handoff_target is not None:
                handoff_target = cache.pending_handoff_target
                cache.active_agent = cache.pending_handoff_target
                cache.pending_handoff_source = None
                cache.pending_handoff_target = None
            else:
                cache.active_agent = source

        message_type = "message"
        if handoff_target is not None:
            message_type = "handoff"
        elif "functioncall(" in lowered:
            message_type = "tool_call"
        elif "functionexecutionresult" in lowered:
            message_type = "tool_result"

        cache.messages.append(
            {
                "id": f"{cache.path.name}:{offset}",
                "timestamp": MonitorService._format_log_timestamp(match.group("timestamp")),
                "source": source,
                "content": content,
                "type": message_type,
            }
        )
        if len(cache.messages) > MAX_MESSAGES:
            del cache.messages[:-MAX_MESSAGES]

    @staticmethod
    def _consume_usage_event(cache: SessionCache, line: str, timestamp: datetime | None) -> None:
        if AUTOGEN_EVENT_MARKER not in line:
            return
        is_llm_call = '"type": "LLMCall"' in line
        is_dispatch = (
            '"type": "Message"' in line
            and "GroupChatManager" in line
            and '"receiver"' in line
        )
        if not is_llm_call and not is_dispatch:
            return
        try:
            event = json.loads(line.split(AUTOGEN_EVENT_MARKER, 1)[1])
        except (json.JSONDecodeError, IndexError):
            return
        if event.get("type") == "Message" and timestamp is not None:
            sender = str(event.get("sender") or "")
            receiver = str(event.get("receiver") or "")
            if "GroupChatManager" in sender:
                for agent in AGENT_NAMES:
                    if receiver.startswith(agent):
                        cache.pending_llm_starts[agent] = timestamp
                        break
            return
        if event.get("type") != "LLMCall":
            return
        try:
            cache.prompt_tokens += max(0, int(event.get("prompt_tokens") or 0))
            cache.completion_tokens += max(0, int(event.get("completion_tokens") or 0))
        except (TypeError, ValueError):
            pass
        cache.autogen_calls += 1
        agent_id = str(event.get("agent_id") or "")
        agent = next((name for name in AGENT_NAMES if agent_id.startswith(name)), None)
        if agent and timestamp is not None:
            started = cache.pending_llm_starts.pop(agent, None)
            if started is not None:
                latency = (timestamp - started).total_seconds()
                if 0 <= latency <= 3_600:
                    cache.latency_total_seconds += latency
                    cache.latency_samples += 1
                    cache.last_latency_seconds = latency

    @staticmethod
    def _consume_engineer_usage(cache: SessionCache, line: str, logs_root: Path) -> None:
        if "mini_traj_" not in line:
            return
        is_engineer = "source='Engineer'" in line or '\\"source\\":\\"Engineer\\"' in line
        if not is_engineer:
            return
        for name in ENGINEER_TRAJECTORY.findall(line):
            if name in cache.processed_engineer_logs:
                continue
            path = logs_root / name
            try:
                if path.is_symlink() or path.stat().st_size > MAX_TRAJECTORY_BYTES:
                    cache.processed_engineer_logs.add(name)
                    continue
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError):
                continue
            cache.processed_engineer_logs.add(name)
            messages = payload.get("messages") if isinstance(payload, dict) else []
            if not isinstance(messages, list):
                continue
            for message in messages:
                if not isinstance(message, dict):
                    continue
                extra = message.get("extra")
                extra = extra if isinstance(extra, dict) else {}
                response = extra.get("response")
                response = response if isinstance(response, dict) else {}
                usage = response.get("usage")
                if not isinstance(usage, dict):
                    continue
                try:
                    cache.engineer_prompt_tokens += max(0, int(usage.get("prompt_tokens") or 0))
                    cache.engineer_completion_tokens += max(0, int(usage.get("completion_tokens") or 0))
                except (TypeError, ValueError):
                    continue
                cache.engineer_calls += 1

    @staticmethod
    def _parse_log_datetime(value: str) -> datetime | None:
        try:
            return datetime.strptime(value, "%Y-%m-%d %H:%M:%S,%f").astimezone()
        except ValueError:
            return None

    @staticmethod
    def _format_log_timestamp(value: str) -> str:
        parsed = MonitorService._parse_log_datetime(value)
        return parsed.isoformat() if parsed is not None else value

    @staticmethod
    def _scan_data(data_root: Path) -> list[dict]:
        if not data_root.is_dir():
            return []
        entries: list[dict] = []
        try:
            for current_root, directories, files in os.walk(data_root):
                directories[:] = sorted(name for name in directories if name not in IGNORED_DIRECTORIES)
                current = Path(current_root)
                if current != data_root:
                    entries.append(MonitorService._entry(data_root, current, True))
                for name in sorted(files):
                    if name == ".DS_Store":
                        continue
                    entries.append(MonitorService._entry(data_root, current / name, False))
                    if len(entries) >= MAX_DATA_ENTRIES:
                        return entries
                if len(entries) >= MAX_DATA_ENTRIES:
                    return entries
        except OSError:
            return entries
        return entries

    @staticmethod
    def _entry(data_root: Path, path: Path, is_directory: bool) -> dict:
        try:
            stat = path.stat()
            modified_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
            size = None if is_directory else stat.st_size
        except OSError:
            modified_at = None
            size = None
        return {
            "path": path.relative_to(data_root).as_posix(),
            "name": path.name,
            "kind": "directory" if is_directory else "file",
            "size": size,
            "modified_at": modified_at,
        }

    @staticmethod
    def _updated_at(log_path: Path | None) -> str | None:
        if log_path is None:
            return None
        try:
            return datetime.fromtimestamp(log_path.stat().st_mtime, timezone.utc).isoformat()
        except OSError:
            return None

    @staticmethod
    def _is_stale(log_path: Path, runtime_root: Path) -> bool:
        try:
            age = datetime.now(timezone.utc).timestamp() - log_path.stat().st_mtime
        except OSError:
            return True
        if age <= 30:
            return False
        return not MonitorService._runtime_process_running(runtime_root)

    @staticmethod
    def _runtime_process_running(runtime_root: Path) -> bool:
        proc_root = Path("/proc")
        if not proc_root.is_dir():
            return False
        for process_dir in proc_root.iterdir():
            if not process_dir.name.isdigit():
                continue
            try:
                cwd = (process_dir / "cwd").resolve()
                command = (process_dir / "cmdline").read_bytes().replace(b"\0", b" ").decode(
                    "utf-8", errors="ignore"
                )
            except (OSError, PermissionError):
                continue
            if cwd == runtime_root and "main.py" in command:
                return True
        return False
