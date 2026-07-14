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

27 tests total, all passing: 11 for the API, 16 for the MCP layer across all
four primitives. If MCP tests fail with `KeyError` on a rerun, it's almost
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

## License

MIT — see [`LICENSE`](./LICENSE).