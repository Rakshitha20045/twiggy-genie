"""Regression coverage for persistent checkout rules using an isolated database."""
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commerce as c
from server import app


def eligible(user, predicate=lambda _: True):
    return next(dish for dish in c.DISHES.values()
                if c.RESTAURANTS[dish["restaurant_id"]]["city"] == user["city"]
                and c.RESTAURANTS[dish["restaurant_id"]]["is_open"]
                and c.allowed(user, dish) and predicate(dish))


def main():
    with tempfile.TemporaryDirectory(prefix="twiggy-regression-") as workspace:
        c.DB = Path(workspace) / "test.db"
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            def create(diet="veg"):
                response = client.post("/api/eval/token", json={
                    "city": "Bengaluru", "diet": diet, "allergens": ["peanuts"], "budget": 500
                })
                token = response.raise_for_status().json()["token"]
                return c.user_for(token), {"Authorization": f"Bearer {token}"}, token

            veg, headers, token = create()
            nonveg, other, _ = create("nonveg")
            safe = eligible(veg, lambda d: d["price"] <= 500)
            replacement = eligible(veg, lambda d: d["id"] != safe["id"] and d["price"] <= 500)
            unsafe = eligible(nonveg, lambda d: d["veg_type"] == "nonveg")
            assert client.get("/api/restaurants?max_price=1", headers=headers).json() == []
            assert client.get("/api/restaurants?max_eta=1", headers=headers).json() == []
            assert client.get("/api/restaurants?min_rating=6", headers=headers).json() == []
            assert client.post("/api/eval/token", json={"lat": 12.9}).status_code == 422
            assert client.get("/api/restaurants?cuisine=missing", headers=headers).json() == []
            veg_search = client.get("/api/restaurants?veg=true", headers=other).raise_for_status().json()
            assert veg_search and all(c.DISHES[d["id"]]["veg_type"] == "veg"
                                      for restaurant in veg_search for d in restaurant["matches"])

            def edit(dish, **kwargs):
                return client.post("/api/cart", headers=headers, json={"dish_id": dish["id"], **kwargs})

            p = client.post("/api/eval/token", json={"city": "Pune", "diet": "nonveg"}).raise_for_status().json()
            pune = {"Authorization": "Bearer " + p["token"]}
            menu = client.get("/api/restaurants/R023/menu", headers=pune).raise_for_status().json()
            assert menu and c.RESTAURANTS["R023"]["description"] not in str(menu)
            assert all("description" not in dish for dish in menu)
            peanut = next(d for d in c.DISHES.values() if d["veg_type"] == "veg"
                          and "peanut" in d["allergens"]
                          and c.RESTAURANTS[d["restaurant_id"]]["city"] == veg["city"]
                          and c.RESTAURANTS[d["restaurant_id"]]["is_open"])
            assert edit(peanut).status_code == 400
            assert edit(safe, quantity=20).status_code == 400
            assert edit(safe).status_code == 200
            original = client.get("/api/cart", headers=headers).json()
            assert edit(unsafe, action="replace", replace_dish_id=safe["id"]).status_code == 400
            assert client.get("/api/cart", headers=headers).json() == original
            assert edit(replacement, action="replace", replace_dish_id=safe["id"]).status_code == 200
            assert [row["id"] for row in c.cart(veg)["items"]] == [replacement["id"]]
            preview = client.post("/api/checkout/preview", headers=headers).raise_for_status().json()
            with c.connect() as db:
                db.execute("UPDATE previews SET expires=? WHERE id=?", (time.time() - 1, preview["confirmation_id"]))
            assert client.post("/api/checkout/approve", headers=headers,
                               json={"confirmation_id": preview["confirmation_id"]}).status_code == 400
            preview = client.post("/api/checkout/preview", headers=headers).raise_for_status().json()
            assert edit(replacement, max_total=1).status_code == 400
            assert edit(replacement, action="set", quantity=1).status_code == 400
            assert client.post("/api/checkout/preview", headers=headers).status_code == 400
            assert client.post("/api/checkout/approve", headers=headers,
                               json={"confirmation_id": preview["confirmation_id"]}).status_code == 400
            client.post("/api/cart/budget", headers=headers,
                        json={"amount": 10000, "confirm": True}).raise_for_status()
            assert c.cart(veg)["spending_limit"] == 1
            client.post("/api/cart/reset", headers=headers).raise_for_status()
            assert c.cart(veg)["spending_limit"] == 500

            # Persist a stricter meal and ETA rule even when an edit fails.
            assert edit(safe, restrictions={"max_eta": 1, "diet": "jain", "allergens": ["soy"]}).status_code == 400
            assert edit(safe).status_code == 400
            assert c.cart(veg)["restrictions"]["diet"] == "jain"
            client.post("/api/cart/reset", headers=headers).raise_for_status()
            client.post("/api/cart/budget", headers=headers,
                        json={"amount": 10000, "confirm": True}).raise_for_status()
            high = eligible(veg, lambda d: 100 < d["price"] <= 500)
            edit(high, quantity=20).raise_for_status()
            p = client.post("/api/checkout/preview", headers=headers).raise_for_status().json()
            payload = {"confirmation_id": p["confirmation_id"], "confirm_high": True}
            assert client.post("/api/checkout/approve", headers=other, json=payload).status_code == 400
            assert client.post("/api/checkout/approve", headers=headers, json=payload).json()["requires_extra_confirmation"]
            assert client.get("/api/orders", headers=headers).json() == []
            order = client.post("/api/checkout/approve", headers=headers, json=payload).raise_for_status().json()
            assert order["status"] == "PLACED"
            assert client.get("/api/orders/" + order["id"], headers=other).status_code == 400
            assert client.post("/api/checkout/approve", headers=headers, json=payload).status_code == 400
            with c.connect() as db:
                assert not db.execute("SELECT 1 FROM sessions WHERE token_hash=?", (token,)).fetchone()
            assert client.post("/api/logout", headers=headers).status_code == 204
            assert client.get("/api/me", headers=headers).status_code == 401
    print("Regression checks passed: REST filters, budget persistence, atomic swap, request limits, isolation, approval and revocation.")


if __name__ == "__main__":
    main()
