"""Exercise the public HTTP routes and all eight tools through the official MCP client."""
import asyncio
import os

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8765")


async def main():
    async with httpx.AsyncClient(base_url=BASE) as http:
        assert (await http.get("/")).status_code == 200
        assert (await http.post("/mcp", json={})).status_code == 401
        profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
        token = (await http.post("/api/eval/token", json=profile)).json()["token"]
        other = (await http.post("/api/eval/token", json=profile)).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(headers=headers) as mcp_http:
            async with streamable_http_client(f"{BASE}/mcp", http_client=mcp_http) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert len(tools.tools) == 8 and all(t.outputSchema for t in tools.tools)

                    async def call(name, args=None, error=False):
                        result = await session.call_tool(name, args or {})
                        assert result.isError == error, (name, result)
                        return result.structuredContent

                    restaurants = (await call("search_restaurants"))["result"]
                    restaurant = restaurants[0]
                    dishes = (await call("get_menu", {"restaurant_id": restaurant["id"]}))["result"]
                    dish = dishes[0]
                    assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in dishes)
                    await call("add_to_cart", {"dish_id": dish["id"], "max_total": 1}, error=True)
                    assert (await call("view_cart"))["items"] == []
                    await call("add_to_cart", {"dish_id": dish["id"]}, error=True)
                    assert (await http.post("/api/cart/reset", headers=headers, json={})).status_code == 200
                    await call("add_to_cart", {"dish_id": dish["id"]})
                    preview = await call("preview_order")
                    await call("place_order", {"confirmation_id": preview["confirmation_id"]}, error=True)
                    await call("add_to_cart", {"dish_id": dish["id"], "action": "set", "quantity": 2})
                    await call("place_order", {"confirmation_id": preview["confirmation_id"], "confirm": True}, error=True)
                    preview = await call("preview_order")
                    approval = {"confirmation_id": preview["confirmation_id"], "confirm": True}
                    foreign = await http.post("/api/checkout/approve", headers={"Authorization": f"Bearer {other}"},
                                              json={"confirmation_id": preview["confirmation_id"]})
                    assert foreign.status_code == 400
                    order = await call("place_order", approval)
                    await call("place_order", approval, error=True)
                    assert (await call("track_order", {"order_id": order["id"]}))["status"] == "PLACED"
                    assert (await call("cancel_order", {"order_id": order["id"]}))["status"] == "CANCELLED"
                    expensive = max(dishes, key=lambda item: item["price"])
                    override = await http.post("/api/cart/budget", headers=headers,
                                               json={"amount": 20000, "confirm": True})
                    assert override.status_code == 200
                    await call("add_to_cart", {"dish_id": expensive["id"], "quantity": 20})
                    preview = await call("preview_order")
                    assert preview["requires_extra_confirmation"]
                    approval = {"confirmation_id": preview["confirmation_id"], "confirm": True, "confirm_high": True}
                    await call("place_order", approval, error=True)
                    assert (await call("place_order", approval))["status"] == "PLACED"
    print("All eight MCP tools passed. Auth, cart isolation, stale approval, replay and high-total checks passed.")


asyncio.run(main())
