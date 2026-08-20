CLI Todo App - Release Notes & Runbook

Summary:
This is a minimal CLI Todo application written in Python that uses a JSON file for persistent storage. Core features implemented: add, list, complete, delete, edit, export. Storage uses atomic writes (temp file + os.replace) and recovers gracefully from corrupt JSON by moving it to a .corrupt backup.

Where to find the code:
- src/cli_todo_app/ (package)
- Key files: cli.py (CLI entry), storage.py (JSON storage abstraction), __main__.py
- Tests: tests/

How to run (development):
- Recommended: create a virtualenv and install in editable mode:
  python -m venv .venv
  source .venv/bin/activate
  pip install -e .  # when packaging files (setup.py/pyproject) are added
- Without install (quick): ensure src/ is on PYTHONPATH:
  PYTHONPATH=src python -m cli_todo_app.cli add "Buy milk" --desc "2L"
  or in code: python -m cli_todo_app.cli list
- Use TODO_FILE environment variable to set the storage path for testing:
  export TODO_FILE=/tmp/mytodo.json

Usage examples:
- Add: python -m cli_todo_app.cli add "Buy milk" --desc "2L" --tags shopping,groceries
- List: python -m cli_todo_app.cli list
- Complete: python -m cli_todo_app.cli complete 1
- Delete: python -m cli_todo_app.cli delete 1
- Edit: python -m cli_todo_app.cli edit 2 --title "New title"
- Export JSON: python -m cli_todo_app.cli export

Notes & Known limitations:
- Tests: pytest-based tests exist under tests/ and pass when the package is importable (add src/ to PYTHONPATH or install the package). In CI or developer machines, run: PYTHONPATH=src pytest -q
- In some constrained environments, pytest may not be preinstalled; install it into the virtualenv (pip install pytest).
- Concurrency: writes are atomic, but there is no file lock; for heavy concurrent access consider adding a file-locking mechanism (portalocker or fcntl on UNIX).
- README/packaging: the repository is missing a README and packaging metadata (pyproject.toml / setup.cfg). Add these before publishing.

Next steps / backlog:
- Add README with installation and quick start
- Add packaging metadata (pyproject.toml) and tests in CI
- Add optional file-locking for stronger concurrent-safety
- Consider more user-friendly IDs (short UUIDs) and richer filtering/sorting options

Links:
- Design doc: data/knowledge_base/cli_todo_design.md
- Project tickets: data/project_board/tickets/
- Implementation code: src/cli_todo_app/
