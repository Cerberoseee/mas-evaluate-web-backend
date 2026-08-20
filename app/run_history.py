"""Persistent immutable state for interactive MAS runtime runs."""

from __future__ import annotations

import json
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .monitor import RuntimeName

RUN_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
COPY_IGNORES = {".venv", "node_modules", "__pycache__", ".pytest_cache"}
ACTIVE_STATUSES = {"pending", "running"}



class RunDeletionBlockedError(ValueError):
    def __init__(self, message: str, dependent_run_ids: list[str] | None = None) -> None:
        super().__init__(message)
        self.dependent_run_ids = dependent_run_ids or []

class RunHistoryStore:
    def __init__(self, root: Path, runtime_roots: dict[RuntimeName, Path]) -> None:
        self.root = root.resolve()
        self.runtime_roots = {name: path.resolve() for name, path in runtime_roots.items()}
        self._lock = threading.RLock()
        self._selection_path = self.root / "selection.json"
        self.root.mkdir(parents=True, exist_ok=True)
        for runtime in self.runtime_roots:
            (self.root / runtime).mkdir(parents=True, exist_ok=True)
        self._selected: dict[str, str | None] = self._read_selection()
        self._reconcile_interrupted_runs()
        self._repair_selection()

    def list_runs(self, runtime: RuntimeName) -> list[dict[str, Any]]:
        with self._lock:
            records = []
            for path in (self.root / runtime).glob("*/metadata.json"):
                record = self._read_json(path)
                if isinstance(record, dict) and record.get("runtime") == runtime:
                    records.append(record)
            return sorted(records, key=lambda item: str(item.get("created_at") or ""), reverse=True)

    def get_run(self, runtime: RuntimeName, run_id: str) -> dict[str, Any] | None:
        if not self._valid_run_id(run_id):
            return None
        with self._lock:
            record = self._read_json(self._metadata_path(runtime, run_id))
            if not isinstance(record, dict) or record.get("runtime") != runtime:
                return None
            return record

    def selected_run_id(self, runtime: RuntimeName) -> str | None:
        with self._lock:
            if runtime in self._selected and self._selected[runtime] is None:
                return None
            selected = self._selected.get(runtime)
            if selected and self.get_run(runtime, selected):
                return selected
            runs = self.list_runs(runtime)
            return str(runs[0]["id"]) if runs else None

    def clear_selection(self, runtime: RuntimeName) -> None:
        with self._lock:
            self._selected[runtime] = None
            self._write_selection()

    def select_run(self, runtime: RuntimeName, run_id: str) -> dict[str, Any]:
        with self._lock:
            record = self.get_run(runtime, run_id)
            if record is None:
                raise FileNotFoundError(run_id)
            self._selected[runtime] = run_id
            self._write_selection()
            return record

    def create_run(
        self,
        runtime: RuntimeName,
        prompt: str,
        parent_run_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            parent = self.get_run(runtime, parent_run_id) if parent_run_id else None
            if parent_run_id and parent is None:
                raise FileNotFoundError(parent_run_id)
            source_data = (
                self.data_root(runtime, parent_run_id)
                if parent_run_id
                else self.runtime_roots[runtime] / "data"
            )
            if source_data.is_dir():
                self._validate_symlinks(source_data)
            now = datetime.now(timezone.utc)
            run_id = f"{now.strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:8]}"
            final_root = self.run_root(runtime, run_id)
            temporary_root = final_root.with_name(f".{run_id}.tmp")
            temporary_root.mkdir(parents=True, exist_ok=False)
            try:
                data_root = temporary_root / "data"
                if source_data.is_dir():
                    shutil.copytree(
                        source_data,
                        data_root,
                        symlinks=True,
                        ignore=self._copy_ignore,
                    )
                else:
                    data_root.mkdir(parents=True)
                for name in ("workspace", "project_board", "knowledge_base"):
                    (data_root / name).mkdir(parents=True, exist_ok=True)
                (temporary_root / "logs").mkdir()
                record: dict[str, Any] = {
                    "id": run_id,
                    "runtime": runtime,
                    "prompt": prompt,
                    "status": "pending",
                    "parent_run_id": parent_run_id,
                    "created_at": now.isoformat(),
                    "started_at": None,
                    "finished_at": None,
                    "job_id": None,
                    "return_code": None,
                    "session_name": f"session_{run_id}.log",
                    "usage": None,
                    "changes": None,
                    "data_size_bytes": self._directory_size(data_root),
                    "error": None,
                }
                self._write_json(temporary_root / "metadata.json", record)
                temporary_root.replace(final_root)
            except BaseException:
                shutil.rmtree(temporary_root, ignore_errors=True)
                raise
            self._selected[runtime] = run_id
            self._write_selection()
            return record

    def update_run(self, runtime: RuntimeName, run_id: str, **updates: Any) -> dict[str, Any]:
        with self._lock:
            record = self.get_run(runtime, run_id)
            if record is None:
                raise FileNotFoundError(run_id)
            record.update(updates)
            self._write_json(self._metadata_path(runtime, run_id), record)
            return record

    def delete_run(self, runtime: RuntimeName, run_id: str) -> dict[str, Any]:
        with self._lock:
            record = self.get_run(runtime, run_id)
            if record is None:
                raise FileNotFoundError(run_id)
            if record.get("status") in ACTIVE_STATUSES:
                raise RunDeletionBlockedError("Active runs cannot be deleted")
            dependent_ids = [
                str(candidate["id"])
                for candidate in self.list_runs(runtime)
                if candidate.get("parent_run_id") == run_id
            ]
            if dependent_ids:
                raise RunDeletionBlockedError(
                    "Delete child runs before deleting their parent",
                    sorted(dependent_ids),
                )

            run_root = self.run_root(runtime, run_id)
            tombstone = run_root.with_name(f".deleting_{run_id}_{uuid.uuid4().hex[:8]}")
            was_selected = self.selected_run_id(runtime) == run_id
            if was_selected:
                self._selected[runtime] = None
                self._write_selection()
            try:
                run_root.replace(tombstone)
            except OSError:
                if was_selected:
                    self._selected[runtime] = run_id
                    self._write_selection()
                raise
            shutil.rmtree(tombstone)
            return record

    def archive_logs(self, runtime: RuntimeName, run_id: str) -> list[str]:
        with self._lock:
            destination = self.logs_root(runtime, run_id)
            destination.mkdir(parents=True, exist_ok=True)
            source = self.runtime_roots[runtime] / "logs"
            names = [f"session_{run_id}.log"]
            names.extend(path.name for path in source.glob(f"mini_traj_{run_id}_turn*.json"))
            copied = []
            for name in names:
                source_path = source / name
                if not source_path.is_file() or source_path.is_symlink():
                    continue
                shutil.copy2(source_path, destination / name)
                copied.append(name)
            return copied

    def finalize_run(
        self,
        runtime: RuntimeName,
        run_id: str,
        *,
        status: str,
        return_code: int | None,
        usage: dict | None,
        changes: dict | None,
        error: str | None = None,
    ) -> dict[str, Any]:
        self.archive_logs(runtime, run_id)
        return self.update_run(
            runtime,
            run_id,
            status=status,
            return_code=return_code,
            finished_at=datetime.now(timezone.utc).isoformat(),
            usage=usage,
            changes=changes,
            data_size_bytes=self._directory_size(self.data_root(runtime, run_id)),
            error=error,
        )

    def run_root(self, runtime: RuntimeName, run_id: str) -> Path:
        if not self._valid_run_id(run_id):
            raise FileNotFoundError(run_id)
        path = (self.root / runtime / run_id).resolve()
        try:
            path.relative_to((self.root / runtime).resolve())
        except ValueError as exc:
            raise FileNotFoundError(run_id) from exc
        return path

    def data_root(self, runtime: RuntimeName, run_id: str) -> Path:
        return self.run_root(runtime, run_id) / "data"

    def logs_root(self, runtime: RuntimeName, run_id: str) -> Path:
        return self.run_root(runtime, run_id) / "logs"

    def _metadata_path(self, runtime: RuntimeName, run_id: str) -> Path:
        return self.run_root(runtime, run_id) / "metadata.json"

    def _reconcile_interrupted_runs(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for runtime in self.runtime_roots:
            for record in self.list_runs(runtime):
                if record.get("status") not in ACTIVE_STATUSES:
                    continue
                run_id = str(record["id"])
                self.archive_logs(runtime, run_id)
                record["status"] = "interrupted"
                record["finished_at"] = now
                record["error"] = "Backend restarted before this run completed."
                self._write_json(self._metadata_path(runtime, run_id), record)

    def _repair_selection(self) -> None:
        changed = False
        for runtime in self.runtime_roots:
            if runtime in self._selected and self._selected[runtime] is None:
                continue
            selected = self._selected.get(runtime)
            if selected and self.get_run(runtime, selected):
                continue
            runs = self.list_runs(runtime)
            if runs:
                self._selected[runtime] = str(runs[0]["id"])
            else:
                self._selected.pop(runtime, None)
            changed = True
        if changed:
            self._write_selection()

    def _read_selection(self) -> dict[str, str | None]:
        value = self._read_json(self._selection_path)
        if not isinstance(value, dict):
            return {}
        return {
            str(key): None if item is None else str(item)
            for key, item in value.items()
            if item is None or isinstance(item, str)
        }

    def _write_selection(self) -> None:
        self._write_json(self._selection_path, self._selected)

    def snapshot_size(self, runtime: RuntimeName, run_id: str) -> int:
        return self._directory_size(self.data_root(runtime, run_id))

    @staticmethod
    def _validate_symlinks(source_root: Path) -> None:
        resolved_root = source_root.resolve()
        for path in source_root.rglob("*"):
            if not path.is_symlink():
                continue
            try:
                target = path.resolve(strict=True)
                target.relative_to(resolved_root)
            except (OSError, RuntimeError, ValueError) as exc:
                raise ValueError(f"Snapshot contains an unsafe symlink: {path}") from exc
            if path.readlink().is_absolute():
                raise ValueError(f"Snapshot contains an absolute symlink: {path}")

    @staticmethod
    def _valid_run_id(run_id: str | None) -> bool:
        return bool(run_id) and len(run_id) <= 80 and all(char in RUN_ID_CHARS for char in run_id)

    @staticmethod
    def _copy_ignore(_directory: str, names: list[str]) -> set[str]:
        return {name for name in names if name in COPY_IGNORES or name.endswith(".pyc")}

    @staticmethod
    def _directory_size(root: Path) -> int:
        total = 0
        if not root.exists():
            return total
        for path in root.rglob("*"):
            try:
                if path.is_file() and not path.is_symlink():
                    total += path.stat().st_size
            except OSError:
                continue
        return total

    @staticmethod
    def _read_json(path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    @staticmethod
    def _write_json(path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
