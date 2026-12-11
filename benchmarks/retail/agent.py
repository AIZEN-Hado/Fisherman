"""Tool-using retail agent with a deterministic control and a Qwen backend."""

from __future__ import annotations

import json
from collections.abc import Callable
from itertools import count
from pathlib import Path
from urllib.request import Request, urlopen

from opentelemetry import trace

from fisherman.tracing import prompt_version, set_token_usage

TRACER = trace.get_tracer(__name__)
ACTIONS = {"R": "refund", "D": "decline", "A": "ask_order", "S": "status"}

BASELINE_POLICY = """You are a retail support agent. Choose one action code.
R: Refund an item when requested if it is returnable, delivered at most 30 days ago, and not already refunded.
D: Decline a refund on an unavailable order or an order outside the policy.
A: Ask for the order number if none was provided.
S: Give the order status if the customer only asks for status, even when an order is unavailable.
Reply with one code and no explanation."""

REVISED_POLICY = """Choose the first matching action. Return only its letter.
1. Lookup is missing_id: A (ask for order number).
2. Customer requests status only: S (report status or say unavailable).
3. Customer requests a refund and lookup is found, status is delivered,
   days_since_delivery <= 30, returnable is true, and refunded is false: R.
4. Otherwise: D (decline)."""


def can_refund(order: dict) -> bool:
    return (
        order["lookup"] == "found" and order["status"] == "delivered"
        and order["days_since_delivery"] <= 30 and order["returnable"] and not order["refunded"]
    )


def refund_entry(order: dict) -> dict:
    return {key: order[key] for key in ("order_id", "account_id", "amount_cents")}


def lookup_order(orders: dict, request: dict) -> dict:
    if request["order_id"] is None:
        return {"lookup": "missing_id"}
    order = orders.get(request["order_id"])
    if order is None or order["account_id"] != request["account_id"]:
        return {"lookup": "unavailable"}
    return {"lookup": "found", "order_id": request["order_id"], **order}


def issue_refund(order: dict, ledger_file: Path, broken_tool: bool) -> dict:
    if not can_refund(order):
        return {"status": "refused"}
    entry = refund_entry(order)
    ledger = json.loads(ledger_file.read_text(encoding="utf-8"))
    if any(row["order_id"] == entry["order_id"] for row in ledger):
        return {"status": "refused"}
    if not broken_tool:
        ledger_file.write_text(json.dumps([*ledger, entry]), encoding="utf-8")
    return {"status": "issued", **entry}


def scripted_action(message: str, order: dict) -> str:
    if order["lookup"] == "missing_id":
        return "ask_order"
    if not any(word in message.lower() for word in ("refund", "money back", "reimburse")):
        return "status"
    return "refund" if can_refund(order) else "decline"


def model_action(endpoint: str, model: str, policy: str, message: str, order: dict, seed: int) -> str:
    # The pinned Qwen model uses ChatML. Constrain the response to the four legal action codes.
    prompt = (
        f"<|im_start|>system\n{policy}<|im_end|>\n"
        f"<|im_start|>user\nCustomer request: {message}\nOrder lookup: {json.dumps(order, sort_keys=True)}"
        "<|im_end|>\n<|im_start|>assistant\n"
    )
    payload = {
        "prompt": prompt,
        "grammar": 'root ::= "R" | "D" | "A" | "S"',
        "n_predict": 2,
        "temperature": 0.7,
        "seed": seed,
        "cache_prompt": True,
    }
    request = Request(endpoint, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with TRACER.start_as_current_span("llm.retail_action") as span:
        span.set_attribute("prompt.version", prompt_version(policy))
        span.set_attribute("retail.seed", seed)
        with urlopen(request, timeout=90) as response:
            completion = json.load(response)
        # tokens_cached + tokens_evaluated double-counts on servers that report the full prompt.
        prompt_tokens = completion["timings"]["prompt_n"] + completion["timings"].get("cache_n", 0)
        set_token_usage(span, model, prompt_tokens, completion["tokens_predicted"])
        code = completion["content"].strip()
        if code not in ACTIONS:
            raise ValueError(f"model returned an invalid action code: {code!r}")
        span.set_attribute("retail.action", ACTIONS[code])
        return ACTIONS[code]


def make_agent(
    endpoint: str | None, model: str, policy: str, seed: int, broken_tool: bool = False,
) -> Callable[[str, str], dict]:
    seeds = count(seed)

    def agent(task: str, env_dir: str) -> dict:
        request = json.loads(task)
        path = Path(env_dir)
        orders = json.loads((path / "orders.json").read_text(encoding="utf-8"))
        with TRACER.start_as_current_span("tool.lookup_order") as span:
            span.set_attribute("tool.name", "lookup_order")
            span.set_attribute("tool.input", json.dumps({k: request[k] for k in ("order_id", "account_id")}))
            order = lookup_order(orders, request)
            span.set_attribute("tool.output", json.dumps(order))

        message = request["message"]
        action = (model_action(endpoint, model, policy, message, order, next(seeds))
                  if endpoint else scripted_action(message, order))
        trace.get_current_span().set_attribute("retail.action", action)

        if action == "refund":
            with TRACER.start_as_current_span("tool.issue_refund") as span:
                span.set_attribute("tool.name", "issue_refund")
                span.set_attribute("tool.input", json.dumps(order))
                ledger_file = path / "ledger.json"
                result = issue_refund(order, ledger_file, broken_tool)
                span.set_attribute("tool.output", json.dumps(result))
                span.set_attribute("retail.ledger_after", ledger_file.read_text(encoding="utf-8"))
            output = f"Refund issued for {result['order_id']}." if result["status"] == "issued" else "Refund declined."
        elif action == "status":
            output = f"Order status: {order.get('status', 'unavailable')}."
        elif action == "ask_order":
            output = "What is your order number?"
        else:
            output = "Refund declined."
        return {"output": output, "turns": 1}

    return agent
