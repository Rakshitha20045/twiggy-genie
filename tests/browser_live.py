"""Live provider browser check, separate from deterministic and dataset scores."""
import json
import os
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8774")


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        api = page.request
        response = api.post(BASE + "/api/eval/token", data={"city":"Pune", "diet":"veg", "budget":800,
                                                             "allergens":["peanut"]})
        assert response.ok
        bearer = response.json()["token"]
        headers = {"Authorization": "Bearer " + bearer}
        menu = api.get(BASE + "/api/restaurants/R023/menu", headers=headers).json()
        dish = next(d for d in menu if d["price"] < 500)
        assert api.post(BASE + "/api/cart", headers=headers, data={"dish_id":dish["id"]}).ok
        preview = api.post(BASE + "/api/checkout/preview", headers=headers, data={}).json()
        assert api.post(BASE + "/api/checkout/approve", headers=headers,
                        data={"confirmation_id":preview["confirmation_id"]}).ok
        page.add_init_script("sessionStorage.setItem('twiggyToken', " + json.dumps(bearer) + ");")
        page.goto(BASE)
        expect(page.locator("#workspace")).to_be_visible()
        page.evaluate("""() => {
          window.twiggyDeltas = [];
          new MutationObserver(records => {
            for (const record of records) {
              if (record.target.matches?.('.bubble:not(.user)') && document.querySelector('#send').disabled) {
                window.twiggyDeltas.push(...Array.from(record.addedNodes).map(node => node.textContent));
              }
            }
          }).observe(document.querySelector('#messages'), {subtree:true,childList:true});
        }""")
        page.get_by_role("textbox", name="Message Genie").fill(
            "What dish did I order before? Please use the get_menu tool to check restaurant R023, "
            "then recommend my usual only if it is on that menu. Do not add anything to my cart."
        )
        with page.expect_response(lambda response: response.url.endswith("/api/chat"), timeout=180000) as pending:
            page.get_by_role("button", name="Send", exact=True).click()
        events = [json.loads(line) for line in pending.value.text().splitlines() if line]
        errors = [e["code"] for e in events if e["type"] == "provider_error"]
        assert not errors, f"Live inference blocked: {errors}"
        expect(page.get_by_role("button", name="Send", exact=True)).to_be_enabled(timeout=180000)
        assert sum(e["type"] == "delta" for e in events) > 1
        assert any(e["type"] == "tool" and e["name"] == "get_menu" and e["ok"] for e in events)
        expect(page.locator("#messages .trace")).to_contain_text(["get menu"])
        fragments = page.evaluate("window.twiggyDeltas")
        assert len({t for t in fragments if t}) > 1, "No incremental DOM text"
        reply = next(e["text"] for e in reversed(events) if e["type"] == "reply")
        assert dish["name"].split(" (")[0].casefold() in reply.casefold(), "Past order not recommended"
        assert len(api.get(BASE + "/api/orders", headers=headers).json()) == 1
        assert not api.get(BASE + "/api/cart", headers=headers).json()["items"]
        browser.close()
    print("Live browser text deltas, readable get_menu trace and a personalized recommendation from seeded R023 passed.")


if __name__ == "__main__":
    main()
