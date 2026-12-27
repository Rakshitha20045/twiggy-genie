"""Run all eight tools through MCP Inspector CLI against a local Twiggy instance."""
import json
import os
import subprocess

import httpx


BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8770")


def main():
    with httpx.Client(base_url=BASE) as http:
        response = http.post("/api/eval/token", json={"city": "Bengaluru", "diet": "veg",
                                                    "allergens": ["peanuts"], "budget": 500})
        token = response.raise_for_status().json()["token"]

        def invoke(method, name=None, **args):
            command = ["npx.cmd" if os.name == "nt" else "npx", "--yes",
                       "@modelcontextprotocol/inspector", "--cli", BASE + "/mcp", "--transport", "http",
                       "--header", "Authorization: Bearer " + token, "--method", method]
            if name:
                command += ["--tool-name", name, "--tool-args-json", json.dumps(args)]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=90)
            if not result.stdout.strip():
                raise AssertionError(f"Inspector returned no JSON for {name or method} (exit {result.returncode})")
            data = json.loads(result.stdout)
            print(name or method, "rejected" if data.get("isError") else "passed", flush=True)
            return data

        tools = invoke("tools/list")["tools"]
        assert len(tools) == 8 and all(tool["inputSchema"] and tool["outputSchema"] for tool in tools)
        restaurants = invoke("tools/call", "search_restaurants", veg=True)["structuredContent"]["result"]
        assert restaurants and "description" not in restaurants[0]
        dishes = invoke("tools/call", "get_menu", restaurant_id=restaurants[0]["id"])["structuredContent"]["result"]
        dish = next(dish for dish in dishes if dish["price"] <= 500)
        assert all(dish["veg_type"] == "veg" and "peanut" not in dish["allergens"] for dish in dishes)
        assert invoke("tools/call", "add_to_cart", dish_id=dish["id"], quantity=20)["isError"]
        invoke("tools/call", "search_restaurants", max_total=1)
        assert invoke("tools/call", "add_to_cart", dish_id=dish["id"])["isError"]
        http.post("/api/cart/reset", json={}, headers={"Authorization": f"Bearer {token}"}).raise_for_status()
        assert not invoke("tools/call", "add_to_cart", dish_id=dish["id"])["isError"]
        assert invoke("tools/call", "view_cart")["structuredContent"]["total"] == dish["price"]
        preview = invoke("tools/call", "preview_order")["structuredContent"]
        assert invoke("tools/call", "place_order", confirmation_id=preview["confirmation_id"])["isError"]
        placed = invoke("tools/call", "place_order", confirmation_id=preview["confirmation_id"], confirm=True)
        order_id = placed["structuredContent"]["id"]
        assert invoke("tools/call", "track_order", order_id=order_id)["structuredContent"]["id"] == order_id
        cancelled = invoke("tools/call", "cancel_order", order_id=order_id)
        assert cancelled["structuredContent"]["status"] == "CANCELLED"
    print("All eight tools verified with MCP Inspector CLI.")


if __name__ == "__main__":
    main()
