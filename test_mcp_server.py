"""
Tests for the MCP server: tools (Stage A), resources (Stage B),
prompts (Stage C), and notifications (Stage D).

IMPORTANT: unlike test_api.py, these tests need the real FastAPI app running
and reachable over HTTP, because the MCP tools call it via httpx — that's
the whole point of Stage A (the MCP server has no direct DB access).

Before running these tests, start the API in a separate terminal:
    uvicorn app.main:app --reload

Then run:
    pytest test_mcp_server.py -v
"""
import asyncio
import json
import os

import httpx
import mcp.types as types
import pytest
from mcp.shared.memory import create_connected_server_and_client_session as connect

from mcp_server.server import mcp

API_BASE_URL = os.environ.get("EXPENSE_API_URL", "http://127.0.0.1:8000")


def get_data(result):
    """
    MCP tool results carry data two ways depending on return type:
    - list-returning tools: one content block per item, real data in structuredContent['result']
    - dict-returning tools: a single JSON content block
    This helper normalizes both cases.
    """
    if result.structuredContent is not None and "result" in result.structuredContent:
        return result.structuredContent["result"]
    return json.loads(result.content[0].text)


@pytest.fixture(scope="module", autouse=True)
def check_api_is_running():
    """Fail fast with a clear message if the API isn't up, instead of a confusing connection error mid-test."""
    try:
        httpx.get(API_BASE_URL, timeout=2.0)
    except httpx.ConnectError:
        pytest.fail(
            f"Could not reach the API at {API_BASE_URL}. "
            f"Start it first with: uvicorn app.main:app --reload"
        )


@pytest.fixture
async def mcp_client():
    async with connect(mcp._mcp_server) as client:
        yield client


@pytest.fixture
async def mcp_client_with_notifications():
    """
    A separate fixture from mcp_client because it needs a message_handler
    wired in to capture server->client notifications — the default fixture
    has no way to observe those.
    """
    received = []

    async def message_handler(message):
        if isinstance(message, types.ServerNotification):
            received.append(message)

    async with connect(mcp._mcp_server, message_handler=message_handler) as client:
        yield client, received


@pytest.mark.anyio
async def test_list_tools_registered(mcp_client):
    tools = await mcp_client.list_tools()
    names = {t.name for t in tools.tools}
    assert names == {
        "create_category",
        "list_categories",
        "create_expense",
        "list_expenses",
        "create_budget",
        "get_summary",
    }


@pytest.mark.anyio
async def test_create_and_list_category(mcp_client):
    result = await mcp_client.call_tool("create_category", {"name": "MCP Test Category"})
    created = get_data(result)
    assert created["name"] == "MCP Test Category"

    result = await mcp_client.call_tool("list_categories", {})
    categories = get_data(result)
    assert any(c["name"] == "MCP Test Category" for c in categories)


@pytest.mark.anyio
async def test_duplicate_category_returns_error_dict(mcp_client):
    await mcp_client.call_tool("create_category", {"name": "MCP Dup Test"})
    result = await mcp_client.call_tool("create_category", {"name": "MCP Dup Test"})
    data = get_data(result)
    assert "error" in data


@pytest.mark.anyio
async def test_create_expense_and_summary(mcp_client):
    cat_result = await mcp_client.call_tool("create_category", {"name": "MCP Groceries"})
    category_id = get_data(cat_result)["id"]

    await mcp_client.call_tool(
        "create_expense",
        {"amount": 50.0, "description": "Weekly shop", "date": "2026-07-05", "category_id": category_id},
    )
    await mcp_client.call_tool("create_budget", {"category_id": category_id, "monthly_limit": 40.0})

    result = await mcp_client.call_tool("get_summary", {"month": "2026-07"})
    summary = get_data(result)

    breakdown = {b["category_name"]: b for b in summary["by_category"]}
    assert breakdown["MCP Groceries"]["over_budget"] is True


@pytest.mark.anyio
async def test_list_expenses_filtered_by_category(mcp_client):
    cat_result = await mcp_client.call_tool("create_category", {"name": "MCP Filter Test"})
    category_id = get_data(cat_result)["id"]

    await mcp_client.call_tool(
        "create_expense", {"amount": 10.0, "description": "Item A", "category_id": category_id}
    )
    await mcp_client.call_tool(
        "create_expense", {"amount": 20.0, "description": "Item B", "category_id": category_id}
    )

    result = await mcp_client.call_tool("list_expenses", {"category_id": category_id})
    expenses = get_data(result)
    assert len(expenses) == 2


# --- Stage B: Resources ---

@pytest.mark.anyio
async def test_resources_are_discoverable(mcp_client):
    resources = await mcp_client.list_resources()
    uris = {str(r.uri) for r in resources.resources}
    assert "expense://categories" in uris


@pytest.mark.anyio
async def test_resource_templates_are_discoverable(mcp_client):
    templates = await mcp_client.list_resource_templates()
    uri_templates = {t.uriTemplate for t in templates.resourceTemplates}
    assert "expense://summary/{month}" in uri_templates


@pytest.mark.anyio
async def test_read_categories_resource(mcp_client):
    await mcp_client.call_tool("create_category", {"name": "MCP Resource Test"})

    result = await mcp_client.read_resource("expense://categories")
    categories = json.loads(result.contents[0].text)
    assert any(c["name"] == "MCP Resource Test" for c in categories)


@pytest.mark.anyio
async def test_read_summary_resource_matches_tool(mcp_client):
    """The resource and the get_summary tool hit the same endpoint — they should agree."""
    cat_result = await mcp_client.call_tool("create_category", {"name": "MCP Resource Summary Test"})
    category_id = get_data(cat_result)["id"]
    await mcp_client.call_tool(
        "create_expense",
        {"amount": 77.0, "description": "Resource test expense", "date": "2026-07-20", "category_id": category_id},
    )

    tool_result = await mcp_client.call_tool("get_summary", {"month": "2026-07"})
    tool_summary = get_data(tool_result)

    resource_result = await mcp_client.read_resource("expense://summary/2026-07")
    resource_summary = json.loads(resource_result.contents[0].text)

    assert tool_summary["total_spent"] == resource_summary["total_spent"]


# --- Stage C: Prompts ---

@pytest.mark.anyio
async def test_prompt_is_discoverable(mcp_client):
    prompts = await mcp_client.list_prompts()
    names = {p.name for p in prompts.prompts}
    assert "monthly-review" in names


@pytest.mark.anyio
async def test_monthly_review_prompt_reflects_real_data(mcp_client):
    cat_result = await mcp_client.call_tool("create_category", {"name": "MCP Prompt Test"})
    category_id = get_data(cat_result)["id"]
    await mcp_client.call_tool(
        "create_expense",
        {"amount": 200.0, "description": "Big purchase", "date": "2026-07-15", "category_id": category_id},
    )
    await mcp_client.call_tool("create_budget", {"category_id": category_id, "monthly_limit": 50.0})

    result = await mcp_client.get_prompt("monthly-review", {"month": "2026-07"})
    text = result.messages[0].content.text

    # The prompt should embed the real numbers, not a placeholder
    assert "MCP Prompt Test" in text
    assert "200.0" in text
    assert "OVER budget" in text


@pytest.mark.anyio
async def test_monthly_review_prompt_no_data_case(mcp_client):
    """A month with no expenses should still produce a valid prompt, not crash."""
    result = await mcp_client.get_prompt("monthly-review", {"month": "2019-01"})
    text = result.messages[0].content.text
    assert "2019-01" in text
    assert "Total spent: 0" in text


# --- Stage D: Notifications ---

@pytest.mark.anyio
async def test_ctx_param_hidden_from_tool_schema(mcp_client):
    """create_expense takes a ctx: Context param for sending notifications —
    it must never leak into the public tool schema an LLM sees."""
    tools = await mcp_client.list_tools()
    create_expense_tool = next(t for t in tools.tools if t.name == "create_expense")
    assert "ctx" not in create_expense_tool.inputSchema["properties"]


@pytest.mark.anyio
async def test_subscribing_to_summary_triggers_notification_on_matching_expense(
    mcp_client_with_notifications,
):
    client, received = mcp_client_with_notifications

    cat = await client.call_tool("create_category", {"name": "MCP Notification Test"})
    category_id = get_data(cat)["id"]

    await client.subscribe_resource("expense://summary/2026-07")

    await client.call_tool(
        "create_expense",
        {"amount": 15.0, "description": "Notif test", "date": "2026-07-22", "category_id": category_id},
    )
    await asyncio.sleep(0.2)  # give the async notification a moment to arrive

    updated_uris = [
        n.root.params.uri
        for n in received
        if isinstance(n.root, types.ResourceUpdatedNotification)
    ]
    assert str(updated_uris[0]) == "expense://summary/2026-07"


@pytest.mark.anyio
async def test_expense_in_unsubscribed_month_sends_no_notification(
    mcp_client_with_notifications,
):
    """The whole point of subscribing to a SPECIFIC uri: unrelated changes
    shouldn't trigger a notification. This is the case most worth getting
    right — a server that notifies on every change regardless of
    subscription defeats the purpose of subscribing at all."""
    client, received = mcp_client_with_notifications

    cat = await client.call_tool("create_category", {"name": "MCP Notification Test 2"})
    category_id = get_data(cat)["id"]

    await client.subscribe_resource("expense://summary/2026-07")

    # expense in a DIFFERENT month than the subscription
    await client.call_tool(
        "create_expense",
        {"amount": 15.0, "description": "Wrong month", "date": "2026-08-01", "category_id": category_id},
    )
    await asyncio.sleep(0.2)

    assert len(received) == 0


@pytest.mark.anyio
async def test_unsubscribe_stops_notifications(mcp_client_with_notifications):
    client, received = mcp_client_with_notifications

    cat = await client.call_tool("create_category", {"name": "MCP Unsubscribe Test"})
    category_id = get_data(cat)["id"]

    await client.subscribe_resource("expense://summary/2026-09")
    await client.unsubscribe_resource("expense://summary/2026-09")

    await client.call_tool(
        "create_expense",
        {"amount": 9.0, "description": "After unsubscribe", "date": "2026-09-05", "category_id": category_id},
    )
    await asyncio.sleep(0.2)

    assert len(received) == 0