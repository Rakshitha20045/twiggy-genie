"""Exercise approval and account UI with Playwright and local Edge."""
import os
import re
import time

from playwright.sync_api import expect, sync_playwright


BASE = os.getenv("TWIGGY_URL", "http://127.0.0.1:8771")


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page()
        page.goto(BASE)
        email = f"browser-{time.time_ns()}@example.invalid"
        password = "browser-check-only"
        account = page.locator("#account")
        account.get_by_label("Email").fill(email)
        account.get_by_label("Password").fill(password)
        account.get_by_role("button", name="Create an account").click()
        account.get_by_label("Delivery address").fill("Browser test address")
        account.get_by_label("Allergens").fill("peanut")
        account.get_by_role("button", name="Create account", exact=True).click()
        expect(page.locator("#identity")).to_contain_text("Bengaluru")
        profile = page.evaluate("""async () => {
          return await (await fetch('/api/me', {
            headers:{Authorization:'Bearer '+sessionStorage.getItem('twiggyToken')}
          })).json();
        }""")
        assert profile["address"] == "Browser test address" and profile["allergens"] == ["peanut"]
        page.get_by_role("button", name="Sign out").click()
        account.get_by_label("Email").fill(email)
        account.get_by_label("Password").fill(password)
        account.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.locator("#workspace")).to_be_visible()
        page.locator("#delivery-summary").click()
        delivery = page.locator("#delivery-form")
        delivery.get_by_label("Delivery address").fill("Pinned browser address")
        delivery.get_by_label("Map pin or coordinates").fill("12.975,77.595")
        delivery.get_by_role("button", name="Save delivery location").click()
        expect(page.locator("#delivery-summary")).to_have_text("Deliver to Pinned browser address")
        expect(page.locator("#delivery-feedback")).to_contain_text("Delivery estimates now use this pin")
        page.get_by_role("button", name="Browse menus").click()
        page.get_by_role("button", name="Menu", exact=True).first.click()
        catalog = page.locator("#catalog")
        row = next(row for row in catalog.locator(".cart-line").all()
                   if 101 <= int(re.search(r"₹([\d,]+)", row.inner_text())[1].replace(",", "")) <= 500)
        row.get_by_role("button", name="Add", exact=True).click()
        expect(page.locator("#items .cart-line")).to_have_count(1)
        page.get_by_role("button", name="Review order").click()
        expect(page.get_by_role("button", name="Yes, place order")).to_be_visible()
        page.locator("#message").fill("no")
        page.get_by_role("button", name="Send", exact=True).click()
        expect(page.locator("#messages")).to_contain_text("Order declined")
        expect(page.get_by_role("button", name="Review order")).to_be_visible()
        page.get_by_role("button", name="Review order").click()
        page.locator("#message").fill("yes")
        page.get_by_role("button", name="Send", exact=True).click()
        expect(page.locator("#messages")).to_contain_text("placed.")
        expect(page.locator("#orders")).to_contain_text("accepted", timeout=30000)
        expect(page.locator("#messages")).to_contain_text("accepted")

        row.get_by_role("button", name="Add", exact=True).click()
        expect(page.locator("#items .cart-line")).to_have_count(1)
        page.get_by_text("Change cart budget").click()
        page.get_by_label("New limit for this cart").fill("10000")
        page.get_by_role("button", name="Confirm budget change").click()
        expect(page.locator("#budget")).to_contain_text("10,000")
        page.locator("#items").get_by_label("Quantity").fill("20")
        page.get_by_role("button", name="Update quantity").click()
        expect(page.locator("#items")).to_contain_text("20 ×")
        page.get_by_role("button", name="Review order").click()
        page.get_by_role("button", name="Yes, place order").click()
        expect(page.locator("#messages")).to_contain_text("confirm again")
        expect(page.locator("#orders > div")).to_have_count(1)
        page.get_by_role("button", name=re.compile(r"Confirm .* again")).click()
        expect(page.locator("#orders > div")).to_have_count(2)
        browser.close()
    print("Browser signup, profile, login, delivery pin, cart, decline, normal approval, high approval and SSE passed.")


if __name__ == "__main__":
    main()
