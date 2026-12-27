import tempfile,sys
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import commerce as c
from meal_time import meal_period, timed_suggestion, MEALS

def main():
    cases=[(23,29,"dinner"),(23,30,"breakfast"),(5,29,"breakfast"),(5,30,"lunch"),
           (10,29,"lunch"),(10,30,"evening snack"),(13,29,"evening snack"),(13,30,"dinner"),(18,30,"dinner")]
    for hour, minute, expected in cases:
        instant=datetime(2026,1,1,hour,minute,tzinfo=timezone.utc)
        assert meal_period(instant)==expected, (instant, expected)
    with tempfile.TemporaryDirectory() as tmp:
        c.DB=Path(tmp)/"meal.db"; c.init()
        token,_=c.create_user("veg",["peanut"],"Bengaluru",450)
        user=c.user_for(token)
        rule={"diet":"veg","allergens":["peanut"]}
        for hour, minute, meal in [(23,30,"breakfast"),(5,30,"lunch"),(10,30,"evening snack"),(13,30,"dinner")]:
            now=datetime(2026,1,1,hour,minute,tzinfo=timezone.utc)
            cart=c.cart(user)
            text=timed_suggestion(user,"What should I eat now?",cart,rule,now)
            assert text.startswith("For "+meal+", try "),text
            matches=[d for d in c.DISHES.values() if f"{d['name']} from {c.RESTAURANTS[d['restaurant_id']]['name']} for ₹{d['price']}," in text]
            assert matches and all(c.RESTAURANTS[d["restaurant_id"]]["is_open"] and c.matches(user,d,rule)
                                   and d["price"]<=450 and any(tag in d["name"].lower() for tag in MEALS[meal]) for d in matches)
            assert timed_suggestion(user,"What should I eat now?",{**cart,"total":450},rule,now).startswith("I couldn")
            assert timed_suggestion(user,"What should I eat now?",cart,{**rule,"max_eta":0},now).startswith("I couldn")
        assert timed_suggestion(user,"Suggest breakfast",c.cart(user),rule,datetime(2026,1,1,13,30,tzinfo=timezone.utc)).startswith("For breakfast")
        assert timed_suggestion(user,"Order dinner",c.cart(user),rule) is None
        assert not c.cart(user)["items"]
        from fastapi.testclient import TestClient
        from server import app
        import json
        with TestClient(app) as client, patch("agent.provider_config", side_effect=AssertionError("Unexpected provider request")):
            response = client.post("/api/chat", headers={"Authorization":"Bearer "+token}, json={
                "messages":[{"role":"user","content":"Suggest breakfast under Rs 450, no peanuts"}],
            }).raise_for_status()
            events = [json.loads(line) for line in response.text.splitlines()]
            assert len(events) == 1 and events[0]["type"] == "reply" and events[0]["text"].startswith("For breakfast")
            assert not client.get("/api/cart",headers={"Authorization":"Bearer "+token}).json()["items"]

    print("9 timezone boundary checks; 4 meal windows with inventory/diet/allergen/price assertions; 8 budget/ETA no-match checks; explicit meal, order routing and read-only HTTP chat assertions passed.")

if __name__=="__main__": main()
