"""Configuration for the mas-evaluate-web-backend service."""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MAS_WEB_")

    # Path to the mas-evaluate-script checkout. All artifact reads (runs/,
    # reports/, manifests/) and CLI subprocess invocations are rooted here.
    pipeline_root: Path = Path(__file__).resolve().parents[2] / "mas-evaluate-script"

    # Runtime checkouts observed by the live monitor. These remain read-only and
    # can be overridden with MAS_WEB_CENTRALIZED_ROOT / MAS_WEB_DECENTRALIZED_ROOT.
    centralized_root: Path = Path(__file__).resolve().parents[2] / "mas-centralized"
    decentralized_root: Path = Path(__file__).resolve().parents[2] / "mas-decentralized"

    # Durable immutable snapshots for interactive runtime history. Override with
    # MAS_WEB_HISTORY_ROOT when the backend checkout is not suitable for data.
    history_root: Path = Path(__file__).resolve().parents[1] / "runtime-history"

    cors_origins: list[str] = [
        "*",
    ]

    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False


settings = Settings()
