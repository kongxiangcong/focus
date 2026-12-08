## Repository orientation

- **Architecture, layout, and commands**: start with [docs/project-structure.md](docs/project-structure.md).
  - Python tests: `PYTHONPATH=tests python -m unittest discover -s tests` (or `python -m pytest tests` when `pytest` is installed in `.venv`).
  - Frontend checks: `pnpm reader:typecheck`, `pnpm reader:test`, `pnpm reader:build` (rebuild `ui/apps/standalone/dist/` after any frontend change).
- **Domain glossary & decisions**: [CONTEXT.md](CONTEXT.md) and [docs/adr/](docs/adr/) (see [docs/agents/domain.md](docs/agents/domain.md)).
- **UI design entry**: for UI work, start with [docs/design/README.md](docs/design/README.md) and select the rules for the affected surface.
- **Active vs. archived docs**: treat `CONTEXT.md`, `docs/project-structure.md`, `docs/design/README.md`, and current (`accepted`) ADRs as authoritative. Ignore `.scratch/` and historical acceptance logs by default unless the task explicitly asks for historical evidence or an active ticket.
- **Repository boundaries**: never commit private workspaces (`knowledge-base/`), `.env` / credentials, or unreferenced build fixtures, and do not rewrite historical acceptance evidence. Boundary checks live in `tests/test_repository_boundaries.py`.

## Agent conventions

- **Issue tracker**: local Markdown tickets live under `.scratch/<feature>/`. See [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).
- **Triage labels**: canonical triage roles and execution status conventions are defined in [docs/agents/triage-labels.md](docs/agents/triage-labels.md).
