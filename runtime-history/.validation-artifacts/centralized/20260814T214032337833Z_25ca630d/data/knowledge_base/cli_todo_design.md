CLI Todo App - Design Document

Overview:
Build a minimal cross-platform CLI Todo application that stores tasks in a JSON file. Priorities: simplicity, correctness, easy install, and robust persistence.

Tech choice:
- Language: Python 3.10+ (recommended) for portability and fast development.
- CLI library: Click (for ergonomics) or argparse if minimal deps are required.

High-level components:
- CLI layer: parses commands and arguments; maps to use-case functions.
- Storage layer: responsible for reading/writing JSON file atomically and exposing CRUD operations.
- Model: Todo item structure and validation.
- Tests: unit tests for storage and model; integration tests for CLI commands.

Data schema (JSON):
- Root: array of todo objects
- Todo object:
  - id: string (UUID v4) or integer (monotonic id)
  - title: string
  - description: string (optional)
  - created_at: ISO8601 timestamp
  - due_date: ISO8601 date (optional)
  - completed: boolean
  - completed_at: ISO8601 timestamp (nullable)
  - tags: array of strings
  - order: integer (optional)

Storage considerations:
- Default path: environment variable TODO_FILE or fallback to ~/.todo.json
- Use atomic write: write to a temp file in same directory then rename
- Use file locking where appropriate (portalocker or fcntl) to reduce corruption risk
- Make a simple backup on first write if file exists and appears to be valid JSON

CLI commands (proposed):
- todo add "TITLE" [-d DESC] [-t YYYY-MM-DD] [--tags tag1,tag2]
- todo list [--all|--completed|--pending] [--sort created|due|order]
- todo complete <id>
- todo delete <id>
- todo edit <id> [--title T] [--desc D] [--due D] [--tags T1,T2]
- todo export [--file path] (exports raw JSON)
- todo config [--file path] (sets default storage path locally via env or config)

UX notes:
- IDs: short prefixes of UUID or incremental ints for easy typing
- Output: human-friendly table by default; --json for machine output
- Exit codes: 0 success, non-zero for errors (with helpful stderr messages)

Testing strategy:
- Unit tests: storage (read/write edge cases), model validation, CLI parsing
- Integration tests: run CLI in a temp directory and assert file contents
- QA: cross-platform checks (Windows, macOS, Linux)

Extensibility:
- Future features: sync, multiple lists, reminders, priorities
- Keep storage abstraction so backend can be swapped later

Code layout (planned):
- src/cli_todo_app/
  - __main__.py (entry point)
  - cli.py (Click commands)
  - storage.py (JSON storage abstraction)
  - model.py (Todo model and validation)
  - utils.py
- tests/
  - test_storage.py
  - test_cli_integration.py

Links:
- Project board tickets: data/project_board/tickets/
- Implementation ticket: data/project_board/tickets/T-20260814-002-implement-cli.md

Notes:
- Keep the initial MVP small and well-documented. Prefer clarity over adding many features at first.
