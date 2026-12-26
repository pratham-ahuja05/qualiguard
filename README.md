# QualiGuard

A web chat where a quality manager asks about automotive quality records. An agent investigates
through a separate MCP service, shows each step live, and proposes changes. Nothing changes until a
person approves it, and competing approvals cannot corrupt a record.

**Status: Phase 2 of 3.** The full flow works locally with a labelled test model. The assignment
example has also passed once with live Gemini. Hosting comes in Phase 3.

## Run it

You need Docker Desktop. From the repository root in PowerShell:

```powershell
docker compose up --build
```

Open <http://localhost:5173> and sign in with `demo` / `local-only-demo`. Then ask:

> Find overdue corrective actions, tell me why they're late, and move the due dates to January 15.

| Task | Command |
|---|---|
| Stop, keeping data | `docker compose down` |
| Stop and delete this project's local data | `docker compose down --volumes` |
| API documentation (local only) | <http://localhost:8000/docs> |

If port 5173 or 8000 is taken, set `$env:WEB_PORT` or `$env:API_PORT` first. A `.env` file is
optional; see [.env.example](.env.example). Changing `OWNER_DB_PASSWORD` or
`POSTGRES_ADMIN_PASSWORD` only takes effect on a new data volume.

## Choose the model

| Mode | Set in `.env` | Notes |
|---|---|---|
| Test model (default) | Nothing | Follows fixed rules, needs no key, and is labelled "Test model (not AI)" in the UI |
| Gemini | `MODEL_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL` | Uses your quota |

The app never falls back from Gemini to the test model. To see which models a key can use, and then
make one small request:

```powershell
docker compose run --rm api python -m qualiguard.ops.check_model list
docker compose run --rm api python -m qualiguard.ops.check_model smoke
```

Set `VISITOR_DAILY_RUNS`, `GLOBAL_DAILY_RUNS` and `GLOBAL_DAILY_MODEL_CALLS` from the quota your
account really has. The local defaults (50, 200 and 1600) are only suitable for the test model.

## Test it

| Check | Command | Needs |
|---|---|---|
| Lint and all backend tests | `.\scripts\test.ps1` | Docker |
| One test | `.\scripts\test.ps1 -k ten_concurrent -v` | Docker |
| Approvals and a killed investigation survive restarts | `python scripts\verify_restart.py` | Docker, Python 3 |
| Real browser flow | `.\scripts\browser-check.ps1` | Docker |
| Frontend type-check and build | `docker build --target build frontend` | Docker |

Tests run on a separate, temporary PostgreSQL and MCP service, and never touch the local stack's
data. The
browser and restart checks also use their own temporary stacks and always use the test model. If PowerShell
blocks scripts, prefix the command with `powershell -ExecutionPolicy Bypass -File`.

## How it fits together

See [docs/architecture.md](docs/architecture.md) for the diagram and trust boundaries,
[docs/decisions.md](docs/decisions.md) for the reasoning, and
[docs/requirements.md](docs/requirements.md) for which test covers which requirement.

## Demo data and retention

- Each browser gets its own workspace with 45 fictional records. Dates are relative to the day the
  workspace was created and do not move afterwards. The wording is kept free of factory jargon.
- Changing the seed data affects new workspaces only. To see it, open a private window.
- "Overdue" means open work due strictly before today in the business timezone (default
  `Asia/Kolkata`). Closed and cancelled records are never overdue.
- A session lasts 12 hours. The workspace cookie lasts 180 days, so signing in again from the same
  browser restores the same work.
- If that cookie is lost, the old workspace cannot be reached and a new one is created. The old data
  and its audit history stay in the database. There is no automatic deletion and no public reset.
- New workspaces are limited to 50 a day in total. Returning browsers are not affected.

## Known limitations

- Each question stands alone. The agent does not remember earlier answers, except when it asks you to
  clarify.
- Changes must be asked for plainly, such as "move CA-1001 to January 15". Unrecognised wording is
  treated as read-only, and one request can change only one kind of field.
- "Source found" means the cited entry exists on that record. It does not prove the explanation.
- If the server dies during an investigation, the run is marked interrupted after about 20 seconds.
  It does not resume, but saved proposals remain.
- Workspace isolation relies on application queries plus composite foreign keys, not row-level
  security.
- Everyone shares one demo account; the browser cookie is what separates workspaces.

## Dependencies

Edit a `requirements.in` file, then regenerate the hashed lock files:

```powershell
docker run --rm -v "${PWD}:/w" -w /w/backend python:3.12-slim sh -c "pip -q install uv && uv pip compile -q --generate-hashes requirements.in -o requirements.txt && uv pip compile -q --generate-hashes requirements-dev.in -o requirements-dev.txt"
```

## AI assistance

This project was built with Claude Code, which wrote the code, tests and documentation from the
author's written specification. The author reviews and commits each change.
