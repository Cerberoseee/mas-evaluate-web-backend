# mas-evaluate-web-backend

A small FastAPI service that demonstrates [`mas-evaluate-script`](../mas-evaluate-script)
(the `mas-evaluate-pipeline` SWE-bench communication benchmark). It does **not**
modify that repository — it only:

1. **Reads** its artifacts directly off disk (`manifests/`, `runs/`, `reports/`),
   reusing `mas_evaluate_pipeline`'s own `manifest.py` / `reporting.py` / `models.py`
   for parsing, so the web UI never re-implements or drifts from pipeline logic.
2. **Invokes** the `mas-evaluate` CLI as a subprocess (`uv run mas-evaluate <subcommand> ...`,
   with `cwd` set to the `mas-evaluate-script` checkout) for the four pipeline stages —
   `prepare-suite`, `run-benchmark`, `grade-runs`, `report` — and streams the combined
   stdout/stderr back to callers over Server-Sent Events.

## Requirements

- Python 3.13 (matches `mas-evaluate-pipeline`'s `requires-python`)
- [`uv`](https://docs.astral.sh/uv/)
- A sibling checkout of `mas-evaluate-script` (default: `../mas-evaluate-script`
  relative to this repo)
- `uv` available on `PATH` at runtime, since the pipeline runner shells out to
  `uv run mas-evaluate ...`

## Setup

```bash
cd mas-evaluate-web-backend
uv sync
```

This installs FastAPI/uvicorn plus `mas-evaluate-pipeline` itself, resolved as an
**editable path dependency** pointing at `../mas-evaluate-script` (see
`[tool.uv.sources]` in `pyproject.toml`). If your checkout lives somewhere else,
either symlink it next to this repo or edit that path.

## Configuration

All settings are environment variables prefixed `MAS_WEB_` (see `app/config.py`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `MAS_WEB_PIPELINE_ROOT` | `../mas-evaluate-script` | Root of the mas-evaluate-script checkout; all artifact reads and CLI subprocess `cwd` are relative to this |
| `MAS_WEB_HOST` | `127.0.0.1` | Bind host |
| `MAS_WEB_PORT` | `8000` | Bind port |
| `MAS_WEB_RELOAD` | `false` | Enable uvicorn auto-reload for development |

## Run

```bash
uv run python -m app
# Uvicorn running on http://127.0.0.1:8000
```

## API overview

Read endpoints (safe, no side effects):

- `GET /api/health` — reports the resolved `pipeline_root` and whether it exists
- `GET /api/run-ids` — run ids found under `runs/`
- `GET /api/manifests`, `GET /api/manifests/{name}` — manifest metadata / full task list
- `GET /api/runs/{run_id}` — run records (filterable by `arm`, `status`, `instance_id`, `resolved`)
- `GET /api/runs/{run_id}/{arm}/{instance_id}/{repeat_index}` — full detail: patch diff,
  stdout/stderr, telemetry, grade result
- `GET /api/reports/{run_id}/summary` — per-arm summary + paired deltas (uses the cached
  `reports/<run_id>/summary.json` if present, otherwise recomputes live from run records
  via `mas_evaluate_pipeline.reporting`)
- `GET /api/reports/{run_id}/markdown` — the generated `report.md`

Pipeline-runner endpoints (invoke the real CLI):

- `POST /api/pipeline/run` — body `{"subcommand": "prepare-suite", "args": {"count": "5", ...}}`;
  starts `uv run mas-evaluate <subcommand> --<key> <value> ...` as a subprocess and
  returns a job id. `subcommand` is restricted to `prepare-suite`, `run-benchmark`,
  `grade-runs`, `report` — the same four stages the CLI exposes.
- `GET /api/pipeline/jobs`, `GET /api/pipeline/jobs/{id}` — job status + captured output lines
- `GET /api/pipeline/jobs/{id}/stream` — Server-Sent Events stream of live output
- `POST /api/pipeline/jobs/{id}/cancel` — terminates a running subprocess

Note: `run-benchmark` and `grade-runs` depend on the MAS adapter repos
(`mas-centralized`, `mas-decentralized`) and, for grading, Docker — the same
prerequisites the CLI itself requires. This backend does not add or relax those
requirements; it just shells out to the same command you'd type yourself.

## Why a separate repo?

Keeping this as its own project (rather than adding a `webapp/` folder inside
`mas-evaluate-script`) means the pipeline repository stays exactly as it is —
no new dependencies, no new modules, nothing to review or maintain there. This
backend simply consumes `mas_evaluate_pipeline` as an ordinary Python package
and calls its CLI like any other external tool would.
