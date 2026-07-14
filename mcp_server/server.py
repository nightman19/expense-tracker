"""
MCP Server — Stage A (tools) + Stage B (resources) + Stage C (prompts) +
Stage D (notifications).

This server does NOT talk to the database directly. It's a thin translator:
every tool/resource/prompt here calls the real FastAPI app (app.main) over
HTTP, the exact same way any other HTTP client would. That separation is
deliberate — it's the core lesson of this whole layer. The MCP server has
zero business logic of its own.

Four primitives, four different jobs:
  - A TOOL is an action the LLM decides to invoke mid-conversation, with
    arguments it chooses (e.g. "create this expense for me").
  - A RESOURCE is addressable, read-only context — more like a URL a client
    fetches directly to load into context, not something the LLM reasons
    about invoking. The client (not necessarily the LLM) decides when to
    read it.
  - A PROMPT is a reusable, opinionated workflow template. It doesn't just
    return data (like a resource) or perform an action (like a tool) — it
    returns ready-to-send message(s), with real data already filled in,
    plus instructions for what the LLM should do with that data. The
    client asks for it by name (usually via a slash-command-style UI);
    MCP does the templating.
  - A NOTIFICATION is the server speaking first. Everything above is
    request → response: the client asks, the server answers. A notification
    flips that — the server proactively tells a client "the thing you
    subscribed to just changed," with no request behind it. This is the one
    primitive FastMCP's decorators don't cover, so this stage drops down to
    the low-level `Server` object underneath FastMCP (`mcp._mcp_server`) to
    register subscribe/unsubscribe handlers directly. Worth noticing: this
    is the same low-level object every high-level decorator above has been
    registering into all along — FastMCP is a convenience layer on top of it,
    not a separate thing.

Run the FastAPI app first (in a separate terminal):
    uvicorn app.main:app --reload

Then run this server:
    python mcp_server/server.py

Or inspect it without any LLM involved, using the official dev tool:
    mcp dev mcp_server/server.py
"""
import json
import os
from typing import Optional

import httpx
from mcp.server.fastmcp import Context, FastMCP
from pydantic import AnyUrl

API_BASE_URL = os.environ.get("EXPENSE_API_URL", "http://127.0.0.1:8000")

mcp = FastMCP("expense-tracker")

# Stage D: which resource URIs has a client asked to be notified about?
# A real multi-client server would key this per-session; for this learning
# project one process-wide set is enough to see the mechanism work.
_subscribed_uris: set[str] = set()


def _client() -> httpx.AsyncClient:
    """One place that constructs the HTTP client — keeps base_url and timeout consistent everywhere."""
    return httpx.AsyncClient(base_url=API_BASE_URL, timeout=10.0)


@mcp._mcp_server.subscribe_resource()
async def _on_subscribe(uri: AnyUrl) -> None:
    """Called when a client sends resources/subscribe for a given URI."""
    _subscribed_uris.add(str(uri))


@mcp._mcp_server.unsubscribe_resource()
async def _on_unsubscribe(uri: AnyUrl) -> None:
    """Called when a client sends resources/unsubscribe for a given URI."""
    _subscribed_uris.discard(str(uri))


@mcp.tool()
async def create_category(name: str, color: Optional[str] = None) -> dict:
    """Create a new spending category (e.g. 'Food', 'Transport'). Fails if the name already exists."""
    async with _client() as client:
        payload = {"name": name}
        if color is not None:
            payload["color"] = color
        response = await client.post("/categories", json=payload)
        if response.status_code == 409:
            return {"error": f"Category '{name}' already exists"}
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def list_categories() -> list[dict]:
    """List all existing spending categories."""
    async with _client() as client:
        response = await client.get("/categories")
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def create_expense(
    amount: float,
    description: str,
    date: Optional[str] = None,
    category_id: Optional[int] = None,
    ctx: Context = None,
) -> dict:
    """
    Record a new expense.

    Args:
        amount: The expense amount, must be positive.
        description: A short description of what was purchased.
        date: ISO date string (YYYY-MM-DD). Defaults to today if omitted.
        category_id: The ID of an existing category. Use list_categories to find valid IDs.
    """
    async with _client() as client:
        payload = {"amount": amount, "description": description}
        if date is not None:
            payload["date"] = date
        if category_id is not None:
            payload["category_id"] = category_id
        response = await client.post("/expenses", json=payload)
        response.raise_for_status()
        created = response.json()

    # Stage D: this expense changes that month's summary. If any client has
    # subscribed to that specific resource, tell them — don't make them poll.
    month = created["date"][:7]  # "2026-07-10" -> "2026-07"
    uri = f"expense://summary/{month}"
    if ctx is not None and uri in _subscribed_uris:
        await ctx.session.send_resource_updated(AnyUrl(uri))

    return created


@mcp.tool()
async def list_expenses(
    category_id: Optional[int] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> list[dict]:
    """
    List expenses, optionally filtered by category and/or date range (ISO YYYY-MM-DD dates).
    """
    async with _client() as client:
        params = {}
        if category_id is not None:
            params["category_id"] = category_id
        if start_date is not None:
            params["start_date"] = start_date
        if end_date is not None:
            params["end_date"] = end_date
        response = await client.get("/expenses", params=params)
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def create_budget(category_id: int, monthly_limit: float) -> dict:
    """Set a monthly spending limit for a category. Fails if that category already has a budget."""
    async with _client() as client:
        response = await client.post(
            "/budgets", json={"category_id": category_id, "monthly_limit": monthly_limit}
        )
        if response.status_code == 409:
            return {"error": "A budget already exists for this category. Use update instead."}
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def get_summary(month: Optional[str] = None) -> dict:
    """
    Get spending totals for a month, broken down by category, including budget status.

    Args:
        month: Format YYYY-MM. Defaults to the current month if omitted.
    """
    async with _client() as client:
        params = {"month": month} if month else {}
        response = await client.get("/summary", params=params)
        response.raise_for_status()
        return response.json()


# --- Stage B: Resources ---
# Resources return text (we use JSON strings). Unlike tools, there's no
# "structuredContent vs. content" split to worry about — a resource read
# just gets back exactly what the function returns, serialized as its
# declared mime_type.

@mcp.resource("expense://categories", mime_type="application/json")
async def categories_resource() -> str:
    """All spending categories, as addressable read-only context (not an action to invoke)."""
    async with _client() as client:
        response = await client.get("/categories")
        response.raise_for_status()
        return json.dumps(response.json())


@mcp.resource("expense://summary/{month}", mime_type="application/json")
async def summary_resource(month: str) -> str:
    """
    A given month's spending summary (YYYY-MM), addressable directly by URI —
    e.g. expense://summary/2026-07 — rather than invoked as a tool call.
    """
    async with _client() as client:
        response = await client.get("/summary", params={"month": month})
        response.raise_for_status()
        return json.dumps(response.json())


# --- Stage C: Prompts ---
# A prompt doesn't return raw data (that's a resource) and it isn't an action
# (that's a tool) — it returns a ready-to-send message with real data already
# woven in, plus instructions for the LLM. The "template" part is doing real
# work here: we fetch the month's actual numbers and build them into the text
# ourselves, so the LLM receives a fully-formed request, not a fill-in-the-blank.

@mcp.prompt(name="monthly-review", description="Generate a spending reflection for a given month")
async def monthly_review(month: Optional[str] = None) -> str:
    """
    Args:
        month: Format YYYY-MM. Defaults to the current month if omitted.
    """
    async with _client() as client:
        params = {"month": month} if month else {}
        response = await client.get("/summary", params=params)
        response.raise_for_status()
        summary = response.json()

    lines = [
        f"Here is my spending summary for {summary['month']}:",
        f"Total spent: {summary['total_spent']}",
        "",
        "Breakdown by category:",
    ]
    for cat in summary["by_category"]:
        line = f"- {cat['category_name']}: {cat['total_spent']}"
        if cat["budget_limit"] is not None:
            status = "OVER budget" if cat["over_budget"] else "within budget"
            line += f" (budget: {cat['budget_limit']}, {status}, remaining: {cat['budget_remaining']})"
        lines.append(line)

    lines += [
        "",
        "Please write a short, honest reflection on this month's spending. "
        "Call out any categories that are over budget, note any spending "
        "that looks unusually high, and suggest one concrete, realistic "
        "adjustment for next month. Keep it to a few sentences — no need "
        "for a full financial plan.",
    ]

    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()