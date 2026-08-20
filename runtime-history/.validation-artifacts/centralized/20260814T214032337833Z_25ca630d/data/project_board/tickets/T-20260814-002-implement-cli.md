ID: T-20260814-002
Title: Implement CLI Todo App with JSON storage
Status: DONE
Owner: Engineer

Description:
Implement a cross-platform CLI Todo application that stores tasks in a JSON file. Provide a small, well-documented codebase (prefer Python) with unit tests and clear packaging instructions. The CLI should be user-friendly and robust.

Minimum Feature Set implemented:
- Add a todo: todo add "Buy milk" [-d "desc"] [-t YYYY-MM-DD] [--tags tag1,tag2]
- List todos: todo list [--all|--completed|--pending] [--sort created|due|priority]
- Complete a todo: todo complete <id>
- Delete a todo: todo delete <id>
- Edit a todo: todo edit <id> [--title|--desc|--due|--tags]
- Persistent JSON storage with configurable path (default ~/.todo.json)
- Human-readable output for list; machine-friendly JSON export option

Acceptance Criteria status:
- Executable CLI named `todo` available via module run (python -m cli_todo_app.cli) — OK
- JSON file created and updated atomically; data persisted across runs — OK (atomic write via tempfile + os.replace)
- All commands above supported and tested with unit/integration tests — OK (unit + integration tests present)
- README with installation and usage examples — MISSING (task remains)
- Code placed under: src/cli_todo_app/ — OK

Tasks:
- [x] Initialize project structure (Engineer) - src/cli_todo_app/, tests/
- [x] Implement CLI commands (Engineer)
- [x] Implement JSON storage layer with atomic write and configurable path (Engineer)
- [x] Add unit tests for storage and CLI behavior (Engineer)
- [ ] Add README and usage examples (Engineer)
- [x] Update this ticket with code repo path and move to IN REVIEW when ready (Engineer)

Links:
- Design doc: data/knowledge_base/cli_todo_design.md
- Project board: data/project_board/tickets/T-20260814-001-requirements-and-design.md
- Code path: src/cli_todo_app/

Updates / History:
- 2026-08-14: Created (PM) - status TO DO
- 2026-08-14: Moved to IN REVIEW by PM after Engineer submission.
- 2026-08-15: Code review completed and approved. No blocking issues found.
- 2026-08-15: QA validated core functionality (unit tests, CLI add/list, atomic-recovery). Marked DONE by PM.

Notes / Known issues:
- Running pytest in this environment may require adding src/ to PYTHONPATH or installing the package (pip install -e .). The tests pass when PYTHONPATH is set appropriately.
- README / packaging instructions are not present; add before broader distribution.
