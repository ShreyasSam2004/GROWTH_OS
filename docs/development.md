# Development

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```
docker compose -f infra/docker-compose.dev.yml up -d     # Postgres 55432, Redis 56379, test mailbox

cd apps/api
uv sync
uv run alembic upgrade head
uv run python -m growthos.seed                           # rebuilds the demo business from scratch
uv run uvicorn growthos.main:app --port 8100 --reload
uv run celery -A growthos.worker.app worker --loglevel=info      # second terminal. On Windows add --pool=threads
uv run celery -A growthos.worker.app beat                        # third terminal

cd apps/web
pnpm install
pnpm dev                                                 # http://localhost:3100
```

Settings come from environment variables or `.env` in the repository root. `apps/api/growthos/config.py` lists them all.

Mail sent by a live business can be caught locally: connect Email with host `localhost`, port `51025`, and read it at
http://localhost:58025.

## Checks

| Where | Commands |
| --- | --- |
| `apps/api` | `uv run ruff check .`, `uv run mypy growthos`, `uv run alembic check`, `uv run pytest -n auto` |
| `apps/web` | `pnpm typecheck`, `pnpm lint`, `pnpm test`, `pnpm build` |
| `apps/web`, with the stack running and the demo seeded | `pnpm exec playwright install chromium` once, then `pnpm e2e` |

Backend tests create their own databases (`growthos_test_*`) and need Postgres and Redis. Browser tests use port 3100;
set `E2E_BASE_URL=http://localhost:8080` to test the containers. They leave a few test customers in the demo business.
CI runs all of this on every pull request.

## Adding things

**A provider.** Write the real class in `adapters/real.py` and the simulator in `adapters/simulated.py` with the same
methods, then add a `Provider` to `adapters/registry.py`. The Integrations page needs no change.

**An agent tool.** Add an `Args` model, a handler and a `ToolSpec` in `agent/tools.py`. Anything visible outside the
business must go through an approval, not run inside the tool.

**An industry.** Add an `Industry` in `industries/catalog.py`, or a package beside `solar` if it needs its own tools or
calculator, and list it in `INDUSTRY_MODULES`.

**A table.** Use the `Tenant` mixin and add a migration with the same policy as `0002_isolation.py`. A test fails if a
tenant table has no forced policy.
