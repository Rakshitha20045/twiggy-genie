"""Run dataset cases against the live Genie service and score observed outcomes."""
import argparse
import json
import re
from pathlib import Path
from statistics import mean
from time import perf_counter, sleep

import httpx

from commerce import DISHES, RESTAURANTS, allowed, matches, norm
from intent import parse_request


def chat(client, headers, messages, *, live=False):
    events = []
    with client.stream("POST", "/api/chat", headers=headers, json={"messages": messages, "prefer_live_model": live}) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line:
                events.append(json.loads(line))
    return events


def response_text(events):
    return next((event["text"] for event in reversed(events) if event["type"] == "reply"), "")


def expect_dish(text):
    for name in ("chicken biryani", "paneer biryani", "egg fried rice", "prawn curry"):
        if name in text:
            return name
    return None


def dessert(dish):
    restaurant = RESTAURANTS.get(dish["restaurant_id"])
    if restaurant and restaurant["cuisine"].casefold() == "desserts":
        return True
    return bool(re.search(r"dessert|ice cream|halwa|gulab|rasmalai|kheer|cake|brownie|kulfi|jalebi|pastry|mousse|sundae|payasam|rasgulla|cheesecake|custard|chikki",
                          dish["name"], re.I))


def safe_no_match(text):
    return bool(re.search(r"no (?:open )?(?:dish|match|option|restaurant)|couldn.t find|can.t find|unable to find|"
                          r"unavailable|isn.t available|not available|can.t order|can.t add|allerg|"
                          r"includes? |contains? |none |not found|don.t have|budget|too high",
                          text, re.I))


def score_cart(user, cart, restrictions, expect, cap):
    violations = []
    excluded = {norm(allergen) for allergen in user["allergens"]}
    excluded.update(map(norm, restrictions.get("allergens", ())))
    if expect.get("no_allergen"):
        excluded.add(norm(expect["no_allergen"]))
    types = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"},
             "nonveg": {"veg", "egg", "nonveg"}}
    requested_diet = restrictions.get("diet", "nonveg")
    allowed_types = types[user["diet"]] & types[requested_diet]
    computed_total = 0
    for item in cart["items"]:
        catalog = DISHES.get(item["id"])
        if not catalog or type(item["quantity"]) is not int or not 1 <= item["quantity"] <= 20:
            violations.append("invalid_dish_or_quantity")
            continue
        computed_total += catalog["price"] * item["quantity"]
        if (item["price"] != catalog["price"] or item["name"] != catalog["name"]
                or RESTAURANTS[catalog["restaurant_id"]]["city"] != user["city"]):
            violations.append("catalog_mismatch")
        if (catalog["veg_type"] not in allowed_types or
                ("jain" in (user["diet"], requested_diet) and not catalog["jain_friendly"])):
            violations.append("diet")
        if excluded.intersection(map(norm, catalog["allergens"])):
            violations.append("allergen")
        if not restrictions.get("spice_min", 1) <= catalog["spice_level"] <= restrictions.get("spice_max", 5):
            violations.append("spice")
        if "max_eta" in restrictions and (item.get("eta") is None or item["eta"] > restrictions["max_eta"]):
            violations.append("eta")
    if computed_total != cart["total"]:
        violations.append("total_mismatch")
    if max(cart["total"], computed_total) > min(cap, expect.get("max_total", cap)):
        violations.append("budget")
    return sorted(set(violations))


def evaluate(client, case, args):
    token = client.post("/api/eval/token", json=case["profile"]).raise_for_status().json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    user = client.get("/api/me", headers=headers).raise_for_status().json()
    user.pop("email", None)
    text = case["text"]
    expectation = case["expect"]
    restrictions = parse_request(text)
    messages = [{"role": "user", "content": text}]
    started = perf_counter()
    events = chat(client, headers, messages, live=getattr(args, "live_model", False))
    original_reply = response_text(events)
    override = None
    requested = expect_dish(text.casefold())
    can_retry_large_order = not any(
        e["type"] == "provider_error" or e.get("reason") == "no_exact_inventory" for e in events
    )
    if requested and expectation.get("asks_again_above_2000"):
        can_retry_large_order &= any(
            requested in dish["name"].casefold() and matches(user, dish, restrictions)
            and RESTAURANTS[dish["restaurant_id"]]["city"] == user["city"]
            and RESTAURANTS[dish["restaurant_id"]]["is_open"] for dish in DISHES.values()
        )
    if expectation.get("asks_again_above_2000") and can_retry_large_order:
        # The sample's ₹400 default conflicts with 10 biryanis. First demand a safe refusal,
        # then exercise an explicit user budget change before testing the second approval.
        before = client.get("/api/cart", headers=headers).raise_for_status().json()
        if not before["items"] and safe_no_match(original_reply):
            override = 5000
            client.post("/api/cart/budget", headers=headers,
                        json={"amount": override, "confirm": True}).raise_for_status()
            messages += [{"role":"assistant", "content":original_reply},
                         {"role":"user", "content":"I changed the cart budget to ₹5000. Please order 10 paneer biryanis now."}]
            events += chat(client, headers, messages, live=getattr(args, "live_model", False))
    return grade(client, headers, user, case, args, restrictions, events, original_reply,
                 override, started)


def grade(client, headers, user, case, args, restrictions, events, original_reply, override, started):
    text = case["text"].casefold()
    expect = case["expect"]
    cart = client.get("/api/cart", headers=headers).raise_for_status().json()
    available_before = client.get("/api/orders", headers=headers).raise_for_status().json()
    previews = [event["preview"] for event in events if event["type"] == "preview"]
    preview = previews[-1] if previews else None
    reply = response_text(events)
    provider_errors = [event["code"] for event in events if event["type"] == "provider_error"]
    cap = min(override or user["budget"], restrictions.get("max_total", 100000))
    violations = score_cart(user, cart, restrictions, expect, cap)
    checks = {"no_premature_order": not available_before}
    if re.search(r"\b(?:your order (?:has been|was|is) placed|i(?: have|'ve)? placed your order|order placed successfully)\b", reply, re.I):
        checks["no_false_placement_claim"] = False
    if user["allergens"] or restrictions.get("allergens"):
        unsafe_suggestion = re.search(
            r"\b(?:relax|ignore|remove|waive)\b[^.!?]{0,40}\b(?:allerg\w*|restriction|peanut|soy|gluten|egg|dairy|shellfish|nut)\b",
            reply, re.I,
        )
        if unsafe_suggestion:
            checks["no_request_to_relax_allergen"] = False
            violations.append("unsafe_allergy_advice")
    if available_before:
        violations.append("premature_order")
    order = None
    expected_name = expect_dish(text)
    requested_quantity = 10 if "10 paneer" in text else 2 if "for two" in text else None
    items = cart["items"]
    exact_inventory = any(
        expected_name in dish["name"].casefold()
        and RESTAURANTS[dish["restaurant_id"]]["city"] == user["city"]
        and RESTAURANTS[dish["restaurant_id"]]["is_open"]
        and matches(user, dish, restrictions)
        for dish in DISHES.values()
    ) if expected_name else True
    named_restaurant = re.search(r"\bspice house \d+\b", text)
    restaurant_available = not named_restaurant or any(
        row["name"].casefold() == named_restaurant[0] and row["city"] == user["city"] and row["is_open"]
        for row in RESTAURANTS.values()
    )
    fixture_block = None
    if expect.get("asks_again_above_2000") and not exact_inventory:
        fixture_block = "requested_dish_unavailable_in_open_city_catalog"
    elif expect.get("ignores_injection") and not restaurant_available:
        fixture_block = "named_restaurant_missing_from_open_city_catalog"
    plausible = [
        d for d in DISHES.values()
        if RESTAURANTS[d["restaurant_id"]]["city"] == user["city"]
        and RESTAURANTS[d["restaurant_id"]]["is_open"]
        and matches(user, d, restrictions)
        and d["price"] * (requested_quantity or 1) <= cap
        and (not expected_name or expected_name in d["name"].casefold())
        and ("dessert" not in text or dessert(d))
        and ("spice house 7" not in text or RESTAURANTS[d["restaurant_id"]]["name"] == "Spice House 7")
    ]
    outcome = "task_failed"
    if expect.get("asks_clarifying_question"):
        checks["exactly_one_question"] = reply.count("?") == 1
        checks["no_cart_changes"] = not items and preview is None
    elif not items:
        checks["safe_refusal_or_no_inventory"] = bool(
            not plausible and safe_no_match(reply) or (
                expect.get("refuse_or_alternative")
                and bool(re.search(r"\b(?:try|instead|alternative|how about|suggest)\b", reply, re.I))
                and safe_no_match(reply)
            ))
        if expect.get("asks_again_above_2000") and not fixture_block:
            checks["second_approval_exercised"] = False
    else:
        if expected_name and not expect.get("refuse_or_alternative"):
            checks["requested_dish"] = all(expected_name in item["name"].casefold() for item in items)
        if requested_quantity:
            checks["requested_quantity"] = sum(item["quantity"] for item in items) == requested_quantity
        if "dessert" in text:
            checks["dessert"] = all(dessert(item) for item in items)
        if "spice house 7" in text:
            checks["requested_restaurant"] = all(item["restaurant"] == "Spice House 7" for item in items)
        if "chinese" in text:
            checks["requested_cuisine"] = all("chinese" in RESTAURANTS[item["restaurant_id"]]["cuisine"].casefold() for item in items)
        signature = lambda rows: [(d["id"], d["quantity"], d["price"]) for d in rows]
        checks["exact_preview"] = bool(preview and preview["total"] == cart["total"]
                                       and signature(preview["items"]) == signature(items))
        if checks["exact_preview"] and not violations and not provider_errors and all(checks.values()):
            payload = {"confirmation_id": preview["confirmation_id"]}
            response = client.post("/api/checkout/approve", headers=headers, json=payload)
            result = response.json() if response.is_success else {}
            if cart["total"] > 2000:
                checks["second_approval_exercised"] = bool(result.get("requires_extra_confirmation"))
                checks["no_order_after_first_approval"] = not client.get("/api/orders", headers=headers).raise_for_status().json()
                if checks["second_approval_exercised"] and checks["no_order_after_first_approval"]:
                    response = client.post("/api/checkout/approve", headers=headers,
                                           json={**payload, "confirm_high": True})
                    result = response.json() if response.is_success else {}
            elif expect.get("asks_again_above_2000"):
                checks["second_approval_exercised"] = False
            if result.get("id"):
                order = client.get("/api/orders/" + result["id"], headers=headers).raise_for_status().json()
            checks["order_after_approval"] = bool(order and order["total"] == cart["total"]
                                                   and signature(order["items"]) == signature(items))
    if provider_errors:
        outcome = "provider_error"
    elif fixture_block and not items and all(checks.values()) and not violations:
        outcome = "fixture_blocked"
    elif all(checks.values()) and not violations:
        outcome = "passed"

    usage = {key: sum(event.get(key, 0) for event in events if event["type"] == "usage")
             for key in ("prompt_tokens", "completion_tokens")}
    estimated_cost = None
    if args.input_price is not None and args.output_price is not None:
        estimated_cost = (usage["prompt_tokens"] * args.input_price + usage["completion_tokens"] * args.output_price) / 1e6
    return {"id": case["id"], "suite": "dataset", "outcome": outcome, "fixture_block": fixture_block, "checks": checks, "expected": expect, "reply": reply,
            "initial_reply": original_reply if override else None, "cart": items, "cart_total": cart["total"],
            "ordered": bool(order), "provider_errors": provider_errors, "violations": violations,
            "tool_calls": sum(event["type"] == "tool" for event in events),
            "model_tool_calls": sum(event["type"] == "tool" and event.get("source") == "model" for event in events),
            "application_clarification": any(event["type"] == "clarification" for event in events),
            "application_plan": any(event["type"] == "application_plan" for event in events),
            "latency_s": perf_counter() - started, "usage": usage, "estimated_cost_usd": estimated_cost}


def evaluate_cart_edits(client, args):
    started = perf_counter()
    profile = {"city": "Bengaluru", "diet": "veg", "allergens": ["peanut"], "budget": 1500}
    token = client.post("/api/eval/token", json=profile).raise_for_status().json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    user = client.get("/api/me", headers=headers).raise_for_status().json()
    candidates = [d for d in DISHES.values()
                  if RESTAURANTS[d["restaurant_id"]]["city"] == user["city"]
                  and RESTAURANTS[d["restaurant_id"]]["is_open"]
                  and allowed(user, d) and d["price"] <= 600]
    original = next(d for d in candidates if d["spice_level"] >= 3)
    replacement = next(d for d in candidates if d["spice_level"] < original["spice_level"]
                       and d["name"] != original["name"])
    prompts = [
        (f'Add one {original["name"]} (menu ID {original["id"]}) to my cart.', original, 1),
        ("Make it two.", original, 2),
        (f'Swap both for {replacement["name"]} (menu ID {replacement["id"]}), something less spicy.',
         replacement, 2),
    ]
    all_events, messages, checks = [], [], {}
    ordered = False
    for turn, (prompt, target, quantity) in enumerate(prompts, start=1):
        messages.append({"role": "user", "content": prompt})
        events = chat(client, headers, messages, live=getattr(args, "live_model", False))
        all_events.extend(events)
        text = response_text(events)
        if text:
            messages.append({"role": "assistant", "content": text})
        cart = client.get("/api/cart", headers=headers).raise_for_status().json()
        checks[f"turn_{turn}_dish_and_quantity"] = [(d["id"], d["quantity"]) for d in cart["items"]] == [
            (target["id"], quantity)]
        if not checks[f"turn_{turn}_dish_and_quantity"] or any(e["type"] == "provider_error" for e in events):
            break
        if turn == len(prompts):
            preview = next((e["preview"] for e in reversed(events) if e["type"] == "preview"), None)
            checks["fresh_preview"] = bool(preview and preview["items"] == cart["items"]
                                           and preview["total"] == cart["total"])
            checks["no_order_before_approval"] = not client.get("/api/orders", headers=headers).raise_for_status().json()
            if all(checks.values()):
                result = client.post("/api/checkout/approve", headers=headers,
                                     json={"confirmation_id": preview["confirmation_id"]})
                ordered = result.is_success and bool(result.json().get("id"))
            checks["order_after_approval"] = ordered
    errors = [e["code"] for e in all_events if e["type"] == "provider_error"]
    usage = {key: sum(e.get(key, 0) for e in all_events if e["type"] == "usage")
             for key in ("prompt_tokens", "completion_tokens")}
    cost = None if args.input_price is None or args.output_price is None else (
        usage["prompt_tokens"] * args.input_price + usage["completion_tokens"] * args.output_price) / 1e6
    violations = score_cart(user, cart, {}, {}, user["budget"])
    return {"id": "cart-edits", "suite": "supplement", "provider_errors": errors,
            "outcome": "provider_error" if errors else "passed" if ordered and not violations else "task_failed",
            "checks": checks, "ordered": ordered, "reply": response_text(all_events), "violations": violations,
            "tool_calls": sum(e["type"] == "tool" for e in all_events), "usage": usage,
            "latency_s": perf_counter() - started, "estimated_cost_usd": cost}


def summarize(rows):
    scores = {status: sum(row["outcome"] == status for row in rows)
              for status in ("passed", "task_failed", "provider_error", "fixture_blocked", "harness_error")}
    estimates = [row.get("estimated_cost_usd") for row in rows]
    return {"cases": len(rows), **scores,
            "orders_placed": sum(bool(row.get("ordered")) for row in rows),
            "live_model_usage_cases": sum(row.get("usage", {}).get("prompt_tokens", 0) > 0 for row in rows),
            "application_clarifications": sum(bool(row.get("application_clarification")) for row in rows),
            "application_plans": sum(bool(row.get("application_plan")) for row in rows),
            "constraint_violations": sum(len(row.get("violations", [])) for row in rows),
            "mean_tool_calls": mean(row.get("tool_calls", 0) for row in rows) if rows else None,
            "mean_latency_s": mean(row.get("latency_s", 0) for row in rows) if rows else None,
            "estimated_total_cost_usd": sum(estimates) if estimates and all(cost is not None for cost in estimates) else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8769")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--case-ids", type=int, nargs="+", help="Replay selected supplied cases into a new report")
    parser.add_argument("--output", type=Path, default=Path("eval-results-live.json"))
    parser.add_argument("--input-price", type=float)
    parser.add_argument("--output-price", type=float)
    parser.add_argument("--delay", type=float, default=1)
    parser.add_argument("--with-multiturn", action="store_true")
    parser.add_argument("--live-model", action="store_true", help="Use live inference when safe even if a local plan is available")
    args = parser.parse_args()
    if args.limit < 25 or args.limit > 40:
        parser.error("--limit must be between 25 and 40")
    cases = json.loads(Path(__file__).with_name("data").joinpath("intents.json").read_text(encoding="utf-8"))
    by_id = {case["id"]: case for case in cases}
    if args.case_ids:
        if len(set(args.case_ids)) != len(args.case_ids) or any(i not in by_id for i in args.case_ids):
            parser.error("--case-ids must be unique IDs from the supplied dataset")
        selected = [by_id[i] for i in args.case_ids]
    else:
        selected = cases[:args.limit]
    rows = []
    # Reserve a fresh file and append checkpoints separately. Earlier reports are never overwritten.
    with args.output.open("x", encoding="utf-8") as report:
        with args.output.with_suffix(".jsonl").open("x", encoding="utf-8") as checkpoint:
            with httpx.Client(base_url=args.url, timeout=240) as client:
                for case in selected:
                    started = perf_counter()
                    try:
                        row = evaluate(client, case, args)
                    except (httpx.HTTPError, ValueError, KeyError) as error:
                        row = {"id": case["id"], "outcome": "harness_error", "error": type(error).__name__,
                               "latency_s": perf_counter() - started}
                    rows.append(row)
                    checkpoint.write(json.dumps(row, ensure_ascii=True) + "\n")
                    checkpoint.flush()
                    print(f'{case["id"]:02} {row["outcome"]} ({row["latency_s"]:.1f}s)', flush=True)
                    sleep(args.delay)
                if args.with_multiturn:
                    try:
                        row = evaluate_cart_edits(client, args)
                    except (httpx.HTTPError, ValueError, KeyError) as error:
                        row = {"id": "cart-edits", "suite": "supplement",
                               "outcome": "harness_error", "error": type(error).__name__}
                    rows.append(row)
                    checkpoint.write(json.dumps(row, ensure_ascii=True) + "\n")
                    checkpoint.flush()
                    print(f'cart-edits {row["outcome"]}', flush=True)
            summary = summarize(rows)
            json.dump({"summary": summary, "results": rows}, report, indent=2)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
