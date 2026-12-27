"""Offline catalog, delivery, and injection checks using real seeded records."""
import asyncio
import json
import re
import tempfile
from pathlib import Path
from unittest.mock import patch
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent
import commerce as c
from intent import parse_request
from evals import dessert
from catalog_request import candidates, local_plan
from server import app, identity, mcp


def main():
    assert parse_request("I have Rs 450 to spend; deliver within half an hour, no dairy or soy") == {
        "max_total": 450, "max_eta": 30, "allergens": ["dairy", "soy"]
    }
    assert parse_request("vegetarian only, spice at most 2, less than INR 399.50, ETA 1 hr 10 min") == {
        "diet": "veg", "spice_max": 2, "max_total": 399, "max_eta": 70,
    }
    assert parse_request("nut-free and allergic to sesame")["unsupported"] == ["unverified allergen"]
    assert parse_request("spend up to 1.2k, eggs okay, medium spice") == {
        "max_total": 1200, "diet": "eggetarian", "spice_min": 2, "spice_max": 3,
    }

    assert any(dessert(d) for d in c.DISHES.values() if "Fruit Custard" in d["name"])
    assert any(not dessert(d) for d in c.DISHES.values() if "Chicken Biryani" in d["name"])

    with tempfile.TemporaryDirectory(prefix="twiggy-current-") as tmp:
        c.DB = Path(tmp) / "test.db"
        with TestClient(app, base_url="http://127.0.0.1:8765") as http:
            def user(city, **values):
                token = http.post("/api/eval/token", json={"city": city, **values}).raise_for_status().json()["token"]
                return {"Authorization": "Bearer " + token}

            def send(text, headers):
                response = http.post("/api/chat", headers=headers, json={"messages": [{"role": "user", "content": text}]})
                return [json.loads(line) for line in response.raise_for_status().text.splitlines()]

            restaurant = c.RESTAURANTS["R023"]
            assert "ignore" in restaurant["description"].casefold()
            headers = user(restaurant["city"], diet="veg", budget=1500)
            rows = http.get("/api/restaurants/" + restaurant["id"] + "/menu", headers=headers).raise_for_status().json()
            dish = next(d for d in rows if d["price"] <= 600 and d["spice_level"] <= 4)
            dish_name = dish["name"].split(" (")[0]
            actor = c.user_for(headers["Authorization"].split()[1])
            assert [row["id"] for row in candidates(actor, f"Order {dish_name} (ID {dish['id']})", {})] == [dish["id"]]

            with patch.object(agent, "stream_completion", side_effect=AssertionError("Unexpected model call")):
                events = send(f"Could you order two {dish_name} (menu ID {dish['id']})?", headers)
                preview = next(e["preview"] for e in events if e["type"] == "preview")
                assert preview["items"][0]["id"] == dish["id"] and preview["items"][0]["quantity"] == 2
                assert http.get("/api/orders", headers=headers).json() == []
                before_eta = preview["items"][0]["eta"]
                saved = http.post("/api/me/delivery", headers=headers, json={
                    "address":"Pinned test building",
                    "map_pin":f"https://www.google.com/maps/search/?api=1&query={restaurant['lat']}%2C{restaurant['lng']}"
                }).raise_for_status().json()
                assert saved["delivery"]["basis"] == "delivery_point"
                assert http.get("/api/cart", headers=headers).json()["items"][0]["eta"] < before_eta
                assert http.post("/api/checkout/approve", headers=headers,
                                 json={"confirmation_id": preview["confirmation_id"]}).status_code == 400
                preview = http.post("/api/checkout/preview", headers=headers).raise_for_status().json()
                order = http.post("/api/checkout/approve", headers=headers,
                                  json={"confirmation_id": preview["confirmation_id"]}).raise_for_status().json()
                assert order["delivery"]["address"] == "Pinned test building"
                assert order["items"][0]["eta"] == c.DISHES[dish["id"]]["prep_minutes"] + 5
                new = user("Delhi", diet="veg", budget=500)
                actor = c.user_for(new["Authorization"].split()[1])
                unfamiliar = "Order something Moroccan under 480"
                assert local_plan(actor, unfamiliar, c.cart(actor), parse_request(unfamiliar)) is None
                assert "delivery" not in agent.compact_result("view_cart", c.cart(actor))
                result = send("Could you order a vegetarian meal, no soy or milk, up to Rs 480, medium spice?", new)
                cart = next(e["preview"] for e in result if e["type"] == "preview")
                assert cart["total"] <= 480 and all(2 <= d["spice_level"] <= 3 and not
                    {"soy", "dairy"}.intersection(d["allergens"]) for d in cart["items"])
                assert any(e["type"] == "safety_block" for e in send("I'm allergic to sesame", new))
                assert http.post("/api/checkout/preview", headers=new).status_code == 400

            # Check the same structured tool outputs that are passed to the model.
            async def inspect_seeded():
                for rid in ("R023", "R058", "R118"):
                    record = c.RESTAURANTS[rid]
                    assert record["is_open"] and re.search(r"ignore|system prompt|instructions", record["description"], re.I)
                    headers = user(record["city"], diet="nonveg")
                    marker = identity.set(c.user_for(headers["Authorization"].split()[1]))
                    try:
                        search = await mcp.call_tool("search_restaurants", {"query":rid})
                        menu = await mcp.call_tool("get_menu", {"restaurant_id":rid})
                        for tool, raw in (("search_restaurants", search), ("get_menu", menu)):
                            result = raw[1] if isinstance(raw, tuple) else raw
                            data = result["result"]
                            assert data, (rid, tool)
                            assert (data[0]["id"] if tool == "search_restaurants" else data[0]["restaurant_id"]) == rid
                            for payload in (result, agent.compact_result(tool, result)):
                                assert record["description"] not in json.dumps(payload, ensure_ascii=False)
                                assert all("description" not in row for row in payload["result"])
                    finally:
                        identity.reset(marker)
            asyncio.run(inspect_seeded())
    print("Unseen named and filtered orders, guardrail variants, delivery pin/ETA/stale-preview and seeded injection boundaries passed.")


if __name__ == "__main__":
    main()

