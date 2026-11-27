# Expense Tracker + MCP Server

A small expense-tracking API, with a Model Context Protocol (MCP) server
built on top of it. This is a personal learning project — the API is simple
on purpose; the real subject is the MCP layer, and going deep enough on it
to use all four of its core primitives (tools, resources, prompts,
notifications) rather than just the one most tutorials stop at.

See [`LEARNINGS.md`](./LEARNINGS.md) for a written record of the actual bugs
hit while building this and what each one taught.

## Why two layers

```
┌─────────────────────┐         ┌──────────────────────────┐
│   MCP Server         │  HTTP   │   FastAPI App             │
│   (mcp_server/)       │ ──────▶ │   (app/)                   │
│                        │         │                            │
│  tools · resources     │         │  categories · expenses     │
│  prompts · notifications│        │  budgets · summary          │
└─────────────────────┘         └──────────────────────────┘
                                          │
                                          ▼
                                    SQLite (expenses.db)
```

The MCP server has **no direct database access** and **no business logic**
of its own — every tool, resource, and prompt it exposes is a thin `httpx`
call into the real API, the same way any other HTTP client would call it.
That separation is deliberate: it's the clearest way to see that MCP is a
protocol for exposing *existing* functionality to an LLM client, not a
different way of building the functionality itself.

## Quickstart

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Two terminals:

```bash
# Terminal 1 — the API
uvicorn app.main:app --reload
# -> http://127.0.0.1:8000/docs for interactive Swagger UI

# Terminal 2 — the MCP server (stdio transport)
python mcp_server/server.py
```

Or inspect the MCP server directly, no LLM involved, using the official dev tool:

```bash
mcp dev mcp_server/server.py
```

## Testing

```bash
# Layer 1 — API tests (self-contained, resets its own DB)
pytest test_api.py -v

# Layer 2 — MCP tests (needs the API running in another terminal first,
# since the MCP server talks to it over real HTTP)
uvicorn app.main:app --reload &
pytest test_mcp_server.py -v
```

50 tests total, all passing: 27 for the API (including period-budget windows and
overview math), 7 for auth, and 16 for the MCP layer across all four primitives. If MCP tests fail with `KeyError` on a rerun, it's almost
always stale data from a previous run colliding on a unique constraint (see
`LEARNINGS.md` §5) — stop `uvicorn`, delete `expenses.db`, restart, rerun.

**Don't run both test files in a single `pytest` invocation**
(`pytest test_api.py test_mcp_server.py`). `test_api.py`'s fixture deletes
`expenses.db` on teardown — fine on its own, but if `test_mcp_server.py`
runs afterward in the same session, that deletion happens out from under the
still-running `uvicorn` process it depends on. Run them as two separate
`pytest` commands, as shown above.

## Project structure

```
expense-tracker/
├── app/                      # Layer 1: the real API, no MCP awareness
│   ├── main.py                 # FastAPI app + router wiring
│   ├── database.py              # SQLModel engine + session dependency
│   ├── models.py                  # table models: Category, Expense, Budget
│   ├── schemas.py                   # request/response shapes
│   └── routers/
│       ├── categories.py
│       ├── expenses.py
│       ├── budgets.py
│       └── summary.py               # the aggregation endpoint — see below
├── mcp_server/
│   └── server.py               # Layer 2: tools, resources, prompts, notifications
├── test_api.py                # Layer 1 tests
├── test_mcp_server.py         # Layer 2 tests
├── requirements.txt
├── LEARNINGS.md                # bugs hit + what they taught
└── README.md
```

## Data model

- **Category** — `id, name, color`
- **Expense** — `id, amount, description, date, category_id`
- **Budget** — one per category — `id, category_id, monthly_limit`

`GET /summary?month=YYYY-MM` is the endpoint the whole MCP layer is built
around: aggregated totals, a per-category breakdown, and budget status
(remaining amount, over/under). It's exposed three separate ways in the MCP
server, deliberately, so the difference between the primitives is visible in
real code rather than just in the spec:

| Primitive | How it exposes `/summary` | Why this shape |
|---|---|---|
| **Tool** `get_summary` | callable by the LLM with a chosen `month` argument | an *action* the model decides to invoke |
| **Resource** `expense://summary/{month}` | addressable directly by URI | *context* a client fetches, not something the model reasons about invoking |
| **Prompt** `monthly-review` | returns a fully-formed message with real numbers already embedded, plus instructions | an *opinionated workflow*, not raw data |

## Period budgets (day / week / month)

An overall spending limit, separate from the per-category budgets above. Set
once per period; it recurs automatically.

| Method | Path | Notes |
|--------|------|-------|
| `GET` | `/overview?period=day\|week\|month&date=YYYY-MM-DD` | Spent vs. budget for the period containing `date` (default: today). Weeks run Mon–Sun. |
| `GET` | `/period-budgets` | All overall budgets |
| `PUT` | `/period-budgets/{period}` | Create or replace the budget for a period (idempotent) |
| `DELETE` | `/period-budgets/{period}` | Remove it (404 if none is set) |

`remaining` is **computed from the expenses in the window on every request,
never stored** — so deleting or editing an expense can't leave a running
balance wrong. The window logic is a pure function (`app/periods.py`) so every
boundary (Sunday vs. Monday, leap February, a week spanning New Year) is
unit-tested directly. The table is new, so `create_all` adds it on deploy
without touching existing data — no migration needed.

## What each MCP primitive does here

- **Tools** (`create_category`, `list_categories`, `create_expense`,
  `list_expenses`, `create_budget`, `get_summary`) — actions the LLM decides
  to call, with arguments it chooses.
- **Resources** (`expense://categories`, `expense://summary/{month}`) —
  addressable, read-only context; the second is a URI *template*, resolved
  per-month rather than hardcoded.
- **Prompts** (`monthly-review`) — a reusable template that fetches real
  data and returns a ready-to-send message asking for a spending reflection.
- **Notifications** — when `create_expense` lands in a month a client has
  subscribed to (via `resources/subscribe`), the server proactively sends
  `notifications/resources/updated` for that specific URI — no polling
  required. This is the one primitive FastMCP's decorators don't cover, so
  this part drops to the low-level `Server` object underneath FastMCP
  (`mcp._mcp_server.subscribe_resource()`) to register the handlers directly.

## Dependency note

`mcp` is pinned to `<2` in `requirements.txt` deliberately — v2 is in beta
and renaming its core class (`FastMCP` → `MCPServer`) as part of a spec
update. Pinning avoids the project breaking under a future `pip install
--upgrade`.

## Authentication

This API has no user accounts — it's a single-user personal tool — but it
does have a shared **API key** check (`app/auth.py`), because CORS alone
doesn't protect anything from a direct `curl`/script request; it only stops
*browsers* from letting *other websites* call this API on a user's behalf.
Once this is deployed on a public URL, an API key is the difference between
"only I can read/write my financial data" and "anyone who finds the URL can."

- **Local dev:** leave `API_KEY` unset. `verify_api_key` skips the check
  entirely when it's unset — no header needed, nothing to configure.
- **Deployed:** set `API_KEY` to a real secret value in Render's environment
  variables. Every request to `/categories`, `/expenses`, `/budgets`, and
  `/summary` now requires a matching `X-API-Key` header, or it gets a `401`.
  The root `/` health-check route is deliberately exempt (see
  `test_root_route_is_exempt_from_auth` in `test_auth.py`).
- **Two callers need this header, both already wired up:**
  - The frontend — set `VITE_API_KEY` in Vercel to the same value (see
    `expense-tracker-ui`'s README).
  - The MCP server — set `EXPENSE_API_KEY` to the same value, if you ever
    point it at the deployed API instead of a local one.

Verified end-to-end, not just reasoned about: with `API_KEY` set, a request
with no header or the wrong header gets `401`; the frontend's `api.ts` and
the MCP server's `_client()` both send the header automatically when their
respective env vars are set. See `test_auth.py` for the automated proof, and
`LEARNINGS.md` #10 for a real gotcha hit while building it — that file
**must** be run as its own separate `pytest` invocation, never combined with
`test_api.py` or `test_mcp_server.py`, or it silently breaks the other suite.

## Deployment

The database layer (`app/database.py`) reads a `DATABASE_URL` environment
variable, defaulting to local SQLite if it's unset — so nothing changes for
local dev, and the exact same codebase works against a real Postgres in
production without a single `if` statement in your own code.

**1. Database — [Neon](https://neon.tech), free tier, no credit card, never expires**
(Render's *own* free Postgres, by contrast, is deleted after 90 days — a real
risk for data you actually want to keep. Neon's free tier has no such limit.)
- Create a project, copy the connection string it gives you
  (`postgresql://user:pass@ep-xxx.neon.tech/dbname?sslmode=require`)

**2. API — [Render](https://render.com), free tier**
- New Web Service → connect this GitHub repo
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Environment variables:
  - `DATABASE_URL` → the Neon connection string from step 1
  - `API_KEY` → a real secret value you generate (e.g. `openssl rand -hex 32`) — see Authentication above
  - `CORS_ORIGINS` → leave unset for now; you'll set this after step 3
- Deploy, note the `https://your-app.onrender.com` URL Render gives you

A `render.yaml` blueprint is included if you'd rather use Render's
infrastructure-as-code flow instead of clicking through the dashboard.

Free-tier reality check: Render's free web services spin down after 15
minutes of inactivity, so the first request after idle time takes 30–60
seconds to wake back up. Fine for a personal single-user app you check a few
times a day; not something to build a multi-user product on without
upgrading.

**3. Frontend** — see [`expense-tracker-ui`](../expense-tracker-ui)'s README.
Once it's deployed on Vercel, come back and set `CORS_ORIGINS` on Render to
that Vercel URL (comma-separated if you have more than one, e.g. your
Vercel URL plus `http://localhost:5173` for continued local dev against the
deployed API).

**Continuing to test on your phone against your local backend?** `CORS_ORIGINS`
now defaults to just `http://localhost:5173,http://127.0.0.1:5173` — your
LAN IP (e.g. `http://192.168.0.170:5173`) is no longer baked in as a repo
default (that's specific to your network, not something that belongs
committed to a public repo). Set it explicitly for local phone testing:
```bash
CORS_ORIGINS="http://localhost:5173,http://192.168.0.170:5173" uvicorn app.main:app --reload
```

### ⚠️ Don't run `test_api.py` against your real `DATABASE_URL`

This was discovered directly while preparing this deployment guide: `test_api.py`'s
fixture only knows how to reset a **SQLite file** between runs — it has no
equivalent for Postgres. Point `DATABASE_URL` at your real Neon database and
run `pytest test_api.py`, and it will create real test categories/expenses
in your actual data with nothing cleaning them up afterward. Keep
`test_api.py` runs pointed at local SQLite (the default, if `DATABASE_URL`
is unset) — that's what it was built and verified against.

## License

MIT — see [`LICENSE`](./LICENSE).
