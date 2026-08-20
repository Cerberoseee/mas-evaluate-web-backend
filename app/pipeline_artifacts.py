"""Helpers for reading mas-evaluate-script artifacts (manifests, run
records, reports) from disk. All logic for interpreting these artifacts is
delegated to the mas_evaluate_pipeline package itself (installed as an
external dependency) -- this module only resolves paths safely relative to
the configured pipeline_root and does small amounts of file I/O.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from mas_evaluate_pipeline.manifest import load_manifest
from mas_evaluate_pipeline.models import RunRecord
from mas_evaluate_pipeline.reporting import load_run_records, pairwise_deltas, summarize

from .config import settings

__all__ = [
    "load_manifest",
    "load_run_records",
    "pairwise_deltas",
    "summarize",
    "RunRecord",
    "runs_root_for",
    "reports_root_for",
    "manifests_root",
    "read_text_safe",
    "read_json_safe",
    "record_key",
]


def _pipeline_root() -> Path:
    return settings.pipeline_root.resolve()


def _ensure_within_root(path: Path) -> Path:
    root = _pipeline_root()
    resolved = path.resolve()
    if not str(resolved).startswith(str(root)):
        raise HTTPException(status_code=400, detail="path escapes pipeline root")
    return resolved


def runs_root_for(run_id: str) -> Path:
    return _ensure_within_root(_pipeline_root() / "runs" / run_id)


def reports_root_for(run_id: str) -> Path:
    return _ensure_within_root(_pipeline_root() / "reports" / run_id)


def manifests_root() -> Path:
    return _ensure_within_root(_pipeline_root() / "manifests")


def read_text_safe(path: str | None, max_bytes: int = 200_000) -> str | None:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = _pipeline_root() / candidate
    if not candidate.exists():
        return None
    data = candidate.read_bytes()
    truncated = len(data) > max_bytes
    text = data[:max_bytes].decode("utf-8", errors="replace")
    if truncated:
        text += "\n\n... [truncated]"
    return text


def read_json_safe(path: str | None) -> Any | None:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = _pipeline_root() / candidate
    if not candidate.exists():
        return None
    try:
        return json.loads(candidate.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def record_key(record: RunRecord) -> str:
    return f"{record.arm.value}/{record.instance_id}/{record.repeat_index}"
