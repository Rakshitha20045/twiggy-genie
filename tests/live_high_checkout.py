"""Verify an actual model-selected high-total order with seeded inventory."""
import json
import os
import httpx

BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8776")


def main():
    with httpx.Client(base_url=BASE, timeout=160) as client:
        token = client.post("/api/eval/token", json={"city":"Hyderabad", "diet":"veg",
                                                   "allergens":["peanut"], "budget":400}).raise_for_status().json()["token"]
        headers = {"Authorization": "Bearer " + token}
        menu = client.get("/api/restaurants/R058/menu", headers=headers).raise_for_status().json()
        item = next(d for d in menu if 200 < d["price"] <= 400)
        assert client.post("/api/cart", headers=headers,
                           json={"dish_id":item["id"],"quantity":10}).status_code == 400
        client.post("/api/cart/budget", headers=headers, json={"amount":5000,"confirm":True}).raise_for_status()
        with client.stream("POST", "/api/chat", headers=headers, json={
            "prefer_live_model":True,
            "messages":[{"role":"user","content":f'Order 10 {item["name"]} (menu ID {item["id"]}) for my team.'}],
        }) as response:
            events = [json.loads(line) for line in response.raise_for_status().iter_lines() if line]
        errors = [event["code"] for event in events if event["type"] == "provider_error"]
        assert not errors, f"Live provider error: {errors}"
        assert any(event["type"] == "tool" and event.get("source") == "model" and event["name"] == "add_to_cart"
                   and event["ok"] for event in events)
        cart = next(event["preview"] for event in reversed(events) if event["type"] == "preview")
        assert [(d["id"],d["quantity"]) for d in cart["items"]] == [(item["id"],10)]
        assert cart["total"] > 2000 and cart["requires_extra_confirmation"]
        assert not client.get("/api/orders",headers=headers).raise_for_status().json()
        payload = {"confirmation_id":cart["confirmation_id"]}
        first = client.post("/api/checkout/approve", headers=headers, json=payload).raise_for_status().json()
        assert first["requires_extra_confirmation"]
        assert not client.get("/api/orders",headers=headers).raise_for_status().json()
        order = client.post("/api/checkout/approve", headers=headers,
                            json={**payload,"confirm_high":True}).raise_for_status().json()
        assert order["total"] == cart["total"] and order["status"] == "PLACED"
        print("Live high-value seeded R058 order passed: budget approval, model cart, preview and two checkout approvals.")


if __name__ == "__main__":
    main()
