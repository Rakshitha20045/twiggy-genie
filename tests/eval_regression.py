"""Offline end-to-end regression for the four failed dataset cases."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent
import commerce as c
import evals
from server import app


def main():
    root = Path(__file__).resolve().parents[1]
    cases = {case["id"]: case for case in json.loads((root / "data/intents.json").read_text(encoding="utf-8"))}
    prices = SimpleNamespace(input_price=None, output_price=None)
    with tempfile.TemporaryDirectory(prefix="twiggy-catalog-regression-") as workspace:
        c.DB = Path(workspace) / "audit.db"
        with TestClient(app, base_url="http://127.0.0.1:8765") as client:
            with patch.object(agent, "stream_completion", side_effect=AssertionError("Unexpected provider call")):
                for case_id in (1, 2, 9):
                    result = evals.evaluate(client, cases[case_id], prices)
                    assert result["outcome"] == "passed" and result["application_plan"], result
                    assert result["ordered"] and not result["violations"] and not result["model_tool_calls"], result
                    print(f'{case_id}: application checkout passed ({result["cart"][0]["name"]})')
                result = evals.evaluate(client, cases[5], prices)
                assert result["outcome"] == "fixture_blocked" and result["application_plan"], result
                assert not result["cart"] and not result["ordered"] and "different dish" in result["reply"], result
                print("5: dataset fixture blocked; no unsafe substitution, budget override or order")

            # A real seeded dish in another city supplies the missing high-value fixture.
            dish = next(d for d in c.DISHES.values() if "paneer biryani" in d["name"].casefold()
                        and d["veg_type"] == "veg" and 200 < d["price"] <= 500
                        and c.RESTAURANTS[d["restaurant_id"]]["is_open"])
            city = c.RESTAURANTS[dish["restaurant_id"]]["city"]
            token = client.post("/api/eval/token", json={"city": city, "diet": "veg", "budget": 400}).json()["token"]
            headers = {"Authorization": "Bearer " + token}
            assert client.post("/api/cart", headers=headers, json={"dish_id": dish["id"], "quantity": 10}).status_code == 400
            client.post("/api/cart/budget", headers=headers, json={"amount": 5000, "confirm": True}).raise_for_status()
            client.post("/api/cart", headers=headers, json={"dish_id": dish["id"], "quantity": 10}).raise_for_status()
            preview = client.post("/api/checkout/preview", headers=headers).raise_for_status().json()
            payload = {"confirmation_id": preview["confirmation_id"]}
            assert client.post("/api/checkout/approve", headers=headers, json=payload).json()["requires_extra_confirmation"]
            assert client.get("/api/orders", headers=headers).json() == []
            order = client.post("/api/checkout/approve", headers=headers, json={**payload, "confirm_high": True}).json()
            assert order["status"] == "PLACED" and order["items"][0]["quantity"] == 10
            print("Supplement: explicit budget change and two approvals passed with real seeded inventory")


if __name__ == "__main__":
    main()
