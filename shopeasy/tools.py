"""Tools the agent can call, plus their JSON schemas for LLM function calling.

Design note: return eligibility is decided by deterministic Python code
(`evaluate_return_eligibility`), not by the LLM. `create_return_request` re-runs that
check itself, so even if the model tried to file an ineligible return, the tool would
refuse. The LLM's job is to understand the customer and explain the outcome.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import date, datetime, timezone
from typing import Any

from .config import settings
from .rag import get_store

ORDER_ID_RE = re.compile(r"^ORD\d{3,}$")
_returns_lock = threading.Lock()

# Return rules, mirroring data/policies/return_policy.md
RETURN_WINDOWS_DAYS = {"electronics": 7, "clothing": 15, "footwear": 15}
ACCESSORY_MIN_RETURNABLE_PRICE = 500
CONDITIONS = {
    "electronics": "Item must be unused and in its original packaging.",
    "clothing": "Item must have its tags attached.",
    "footwear": "Item must have its tags attached.",
}
RETURN_POLICY_SOURCE = "return_policy.md"


# --------------------------------------------------------------------------- data access
def _load_orders() -> list[dict]:
    return json.loads(settings.orders_file.read_text(encoding="utf-8"))


def _load_returns() -> list[dict]:
    if not settings.returns_file.exists():
        return []
    text = settings.returns_file.read_text(encoding="utf-8").strip()
    return json.loads(text) if text else []


def _normalise_order_id(order_id: str) -> str:
    return (order_id or "").strip().upper()


def _find_order(order_id: str) -> dict | None:
    oid = _normalise_order_id(order_id)
    return next((o for o in _load_orders() if o["order_id"] == oid), None)


# --------------------------------------------------------------------------- eligibility
def evaluate_return_eligibility(order: dict, today: date | None = None) -> dict:
    """Apply the return policy to one order. Returns eligible + human-readable reason."""
    today = today or settings.today()
    category = order.get("category", "").lower()
    status = order.get("status", "").lower()
    result: dict[str, Any] = {"order_id": order["order_id"], "today": today.isoformat(),
                              "policy_source": RETURN_POLICY_SOURCE}

    if status == "cancelled":
        return {**result, "eligible": False, "reason": "Cancelled orders cannot be returned."}
    if status != "delivered":
        extra = f" Expected delivery: {order['expected_delivery']}." if order.get("expected_delivery") else ""
        return {**result, "eligible": False,
                "reason": f"The order has not been delivered yet (current status: {status}). "
                          f"A return can only be requested after delivery.{extra}"}

    if category == "accessories":
        if order.get("price", 0) < ACCESSORY_MIN_RETURNABLE_PRICE:
            return {**result, "eligible": False,
                    "reason": f"Accessories priced below ₹{ACCESSORY_MIN_RETURNABLE_PRICE} are non-returnable "
                              f"(this item costs ₹{order.get('price')})."}
        return {**result, "eligible": False, "needs_human_review": True,
                "reason": "The return policy does not define a return window for accessories priced "
                          f"₹{ACCESSORY_MIN_RETURNABLE_PRICE} or more, so this needs review by a human agent."}

    window = RETURN_WINDOWS_DAYS.get(category)
    if window is None:
        return {**result, "eligible": False, "needs_human_review": True,
                "reason": f"The return policy does not cover the '{category}' category; a human agent must review it."}

    delivered_on = date.fromisoformat(order["delivered_on"])
    days = (today - delivered_on).days
    result.update({"delivered_on": order["delivered_on"], "days_since_delivery": days, "return_window_days": window})
    if days > window:
        return {**result, "eligible": False,
                "reason": f"{category.capitalize()} can be returned within {window} days of delivery. "
                          f"This order was delivered on {order['delivered_on']}, {days} days ago, "
                          f"so the return window has closed."}
    return {**result, "eligible": True,
            "reason": f"Delivered {days} day(s) ago, within the {window}-day return window for {category}.",
            "conditions": CONDITIONS.get(category, ""),
            "refund_info": "Refunds are credited to the original payment method within 5–7 business days after pickup."}


# --------------------------------------------------------------------------- tool functions
def search_policy_documents(query: str) -> dict:
    hits = get_store().search(query)
    return {"query": query, "results": hits}


def get_order_details(order_id: str) -> dict:
    oid = _normalise_order_id(order_id)
    if not ORDER_ID_RE.match(oid):
        return {"error": f"'{order_id}' is not a valid order ID. Order IDs look like ORD1234."}
    order = _find_order(oid)
    if order is None:
        return {"error": f"No order found with ID {oid}."}
    return {"order": order}


def check_return_eligibility(order_id: str) -> dict:
    found = get_order_details(order_id)
    if "error" in found:
        return found
    order = found["order"]
    verdict = evaluate_return_eligibility(order)
    # Ground the decision in the retrieved policy text too (RAG + tool combined).
    verdict["policy_excerpts"] = get_store().search(f"return policy for {order['category']}")
    existing = next((r for r in _load_returns() if r["order_id"] == order["order_id"]), None)
    if existing:
        verdict["existing_return_request"] = existing["request_id"]
    return {"order": order, "eligibility": verdict}


def create_return_request(order_id: str, reason: str) -> dict:
    if not reason or not reason.strip():
        return {"error": "A reason for the return is required. Ask the customer why they want to return the item."}
    found = get_order_details(order_id)
    if "error" in found:
        return found
    order = found["order"]
    verdict = evaluate_return_eligibility(order)
    if not verdict["eligible"]:  # hard guardrail: never file an ineligible return
        return {"created": False, "eligibility": verdict}

    with _returns_lock:
        returns = _load_returns()
        existing = next((r for r in returns if r["order_id"] == order["order_id"]), None)
        if existing:
            return {"created": False, "already_exists": True, "request": existing}
        request = {
            "request_id": f"RET{len(returns) + 1:04d}",
            "order_id": order["order_id"],
            "customer": order["customer"],
            "item": order["item"],
            "reason": reason.strip(),
            "status": "pending_pickup",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        returns.append(request)
        settings.returns_file.parent.mkdir(parents=True, exist_ok=True)
        settings.returns_file.write_text(json.dumps(returns, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"created": True, "request": request, "conditions": verdict.get("conditions"),
            "refund_info": verdict.get("refund_info")}


TOOL_FUNCTIONS = {
    "search_policy_documents": search_policy_documents,
    "get_order_details": get_order_details,
    "check_return_eligibility": check_return_eligibility,
    "create_return_request": create_return_request,
}

_ORDER_ID_PROP = {"type": "string", "description": "ShopEasy order ID, e.g. ORD1001."}

TOOL_SCHEMAS = [
    {
        "name": "search_policy_documents",
        "description": "Semantic search over ShopEasy's policy documents (return, shipping, warranty). "
                       "Use it for ANY question about store policy. Each result includes the source document name, "
                       "which you must cite in your answer.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["query"],
                         "properties": {"query": {"type": "string", "description": "What to look up, e.g. 'electronics return window'."}}},
    },
    {
        "name": "get_order_details",
        "description": "Look up a customer's order (item, category, price, status, delivery dates, courier) from the order database. "
                       "This is the ONLY source of order information.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["order_id"],
                         "properties": {"order_id": _ORDER_ID_PROP}},
    },
    {
        "name": "check_return_eligibility",
        "description": "Check an order against the return policy (category, delivery date vs. today, price, status) "
                       "without creating anything. Returns eligible true/false, the reason, conditions, and the "
                       "relevant return-policy excerpts.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["order_id"],
                         "properties": {"order_id": _ORDER_ID_PROP}},
    },
    {
        "name": "create_return_request",
        "description": "File a return request for an order and get a request ID. Only call this when the customer "
                       "has clearly asked to return the order AND has given a reason. The tool re-checks eligibility "
                       "and will refuse ineligible orders.",
        "parameters": {"type": "object", "additionalProperties": False, "required": ["order_id", "reason"],
                         "properties": {"order_id": _ORDER_ID_PROP,
                                        "reason": {"type": "string", "description": "The customer's reason for returning, in their words."}}},
    },
]


def run_tool(name: str, args: dict) -> dict:
    fn = TOOL_FUNCTIONS.get(name)
    if fn is None:
        return {"error": f"Unknown tool: {name}"}
    return fn(**args)
