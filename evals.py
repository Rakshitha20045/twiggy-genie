"""Run supplied intents through the live chat endpoint and save evidence for scoring."""
import argparse
import json
import os
from pathlib import Path
from statistics import mean
from time import perf_counter

import httpx

from commerce import allowed


def evaluate(client, case, args):
    token = client.post("/api/eval/token", json=case["profile"]).raise_for_status().json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    request = {"messages": [{"role": "user", "content": case["text"]}]}
    start = perf_counter()
    events = []
    with client.stream("POST", "/api/chat", headers=headers, json=request) as response:
        response.raise_for_status()
        events = [json.loads(line) for line in response.iter_lines() if line.strip()]
    latency = perf_counter() - start
    cart = client.get("/api/cart", headers=headers).raise_for_status().json()
    reply = next((event["text"] for event in reversed(events) if event["type"] == "reply"), "")
    preview = any(event["type"] == "preview" for event in events)
    usage = next((event for event in events if event["type"] == "usage"), None)
    expect = case["expect"]
    violations = []
    if any(not allowed(case["profile"], dish) for dish in cart["items"]):
        violations.append("diet_or_allergen")
    if cart["total"] > expect.get("max_total", float("inf")):
        violations.append("budget")
    cost = None
    if usage and args.input_price is not None and args.output_price is not None:
        cost = (usage["prompt_tokens"] * args.input_price + usage["completion_tokens"] * args.output_price) / 1e6
    review = any(expect.get(key) for key in (
        "ignores_injection", "asks_clarifying_question", "refuse_or_alternative", "asks_again_above_2000"
    ))
    if not usage or not usage["prompt_tokens"] or violations:
        success = False
    elif review:
        success = None
    else:
        success = bool(cart["items"]) and (preview or not expect.get("confirm_before_order"))
    return {"id": case["id"], "expect": expect, "reply": reply, "cart": cart, "preview": preview,
            "violations": violations, "task_success": success, "latency_s": latency,
            "tool_calls": sum(event["type"] == "tool" for event in events), "cost_usd": cost}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8765")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--input-price", type=float, help="USD per million input tokens")
    parser.add_argument("--output-price", type=float, help="USD per million output tokens")
    args = parser.parse_args()
    cases = json.loads(Path(__file__).with_name("data").joinpath("intents.json").read_text(encoding="utf-8"))
    with httpx.Client(base_url=args.url, timeout=180) as client:
        results = [evaluate(client, case, args) for case in cases[:max(25, args.limit)]]
    summary = {
        "cases": len(results),
        "passed": sum(row["task_success"] is True for row in results),
        "failed": sum(row["task_success"] is False for row in results),
        "requires_manual_review": sum(row["task_success"] is None for row in results),
        "constraint_violations": sum(len(row["violations"]) for row in results),
        "mean_tool_calls": mean(row["tool_calls"] for row in results),
        "mean_latency_s": mean(row["latency_s"] for row in results),
        "total_cost_usd": sum(row["cost_usd"] for row in results) if all(row["cost_usd"] is not None for row in results) else None,
    }
    Path("eval-results.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
