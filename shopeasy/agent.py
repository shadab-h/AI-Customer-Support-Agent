"""The ShopEasy support agent: Gemini function calling in a manual tool loop.

The model decides per message whether it needs the policy documents (RAG tool), the
order tools, both, or neither. We run the loop ourselves (automatic function calling
is disabled) so every tool call can be logged and the eligibility guardrail stays in
our own code.
"""
from __future__ import annotations

import logging
import threading
import time
import json
from dataclasses import dataclass, field
from typing import Any

from google import genai
from google.genai import types

from .config import settings
from .tools import TOOL_SCHEMAS, run_tool

log = logging.getLogger("shopeasy.agent")

SYSTEM_PROMPT = f"""You are the customer support assistant for ShopEasy, an online store in India (prices in ₹).
Today's date is {settings.today().isoformat()}. Use this date for all date calculations.

You can help with: store policies (returns, shipping, warranty), looking up orders, and return requests.

How to work:
- Policy questions: call search_policy_documents and answer only from what it returns. Always name the source
  document(s) in your answer, e.g. "(Source: return_policy.md)". If the documents don't cover it, say so.
- Order questions: call get_order_details. Order details (status, dates, items, prices, courier) must come only
  from tool results. Never guess or invent them. If an order is not found, say so and ask the customer to
  double-check the ID.
- Return requests: first call check_return_eligibility. If the order is eligible and the customer has asked to
  return it and given a reason, call create_return_request and give them the request ID, any conditions (e.g.
  unused/original packaging, tags attached) and refund timing. If they only asked whether they can return it,
  tell them it's eligible and ask for the reason before filing. If it is not eligible, do not file anything;
  explain why, citing return_policy.md.
- Warranty questions about a specific order: look up the order AND search the warranty policy, then combine them.
- Missing information: if you need an order ID (or a return reason) and don't have it from this conversation,
  ask for it. Remember order IDs and details the customer gave earlier in the conversation.
- Off-topic: if the question isn't about ShopEasy, its policies, or the customer's orders (e.g. sports, news,
  general knowledge, coding), politely decline in one or two sentences and say what you can help with.
  Don't call any tool for these.

Style: friendly, concise, plain text (short paragraphs or a few bullets, no headings). Address the customer directly."""

FALLBACK_REPLY = "Sorry, I couldn't complete that request. Please try rephrasing it."


@dataclass
class ChatResult:
    session_id: str
    reply: str
    tools_used: list[dict] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    model: str = ""
    latency_s: float = 0.0


class SessionStore:
    """In-memory conversation memory keyed by session_id (list of Gemini Content turns)."""

    def __init__(self) -> None:
        self._messages: dict[str, list[types.Content]] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def lock(self, session_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def get(self, session_id: str) -> list[types.Content]:
        return list(self._messages.get(session_id, []))

    def save(self, session_id: str, messages: list[types.Content]) -> None:
        self._messages[session_id] = messages

    def reset(self, session_id: str) -> None:
        self._messages.pop(session_id, None)


def _sources_from(tool_name: str, result: dict) -> set[str]:
    found: set[str] = set()
    if tool_name == "search_policy_documents":
        found |= {r["source"] for r in result.get("results", [])}
    elig = result.get("eligibility") or {}
    if elig.get("policy_source"):
        found.add(elig["policy_source"])
    return found


def _build_tool() -> types.Tool:
    return types.Tool(function_declarations=[
        types.FunctionDeclaration(name=t["name"], description=t["description"],
                                  parameters_json_schema=t["parameters"])
        for t in TOOL_SCHEMAS
    ])


class SupportAgent:
    def __init__(self, client: genai.Client | None = None, sessions: SessionStore | None = None):
        # Retries with backoff on 429/5xx: the free tier has low per-minute limits.
        self.client = client or genai.Client(
            api_key=settings.gemini_api_key or None,
            http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(
                attempts=6, initial_delay=2.0, max_delay=60.0, http_status_codes=[429, 500, 502, 503, 504])),
        )
        self.sessions = sessions or SessionStore()
        self.config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[_build_tool()],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.0,  # deterministic support answers
        )

    def chat(self, session_id: str, message: str) -> ChatResult:
        start = time.perf_counter()
        with self.sessions.lock(session_id):
            # Work on a copy so a failed request never leaves half a turn in memory.
            messages = self.sessions.get(session_id)
            messages.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
            tools_used: list[dict] = []
            sources: set[str] = set()
            reply = ""

            for _ in range(settings.max_tool_iterations):
                response = self.client.models.generate_content(
                    model=settings.model, contents=messages, config=self.config)
                candidate = response.candidates[0] if response.candidates else None
                if candidate is None or candidate.content is None:
                    reply = "Sorry, I can't help with that request. I can help with ShopEasy orders, returns, shipping and warranty."
                    break
                # Keep the model turn as-is (it can carry thought signatures needed for later turns).
                messages.append(candidate.content)

                calls = response.function_calls or []
                if not calls:
                    reply = (response.text or "").strip()
                    break

                result_parts = []
                for call in calls:
                    args = dict(call.args or {})
                    try:
                        result = run_tool(call.name, args)
                        is_error = "error" in result
                    except Exception as exc:  # tool bug or bad args: report to the model, don't crash
                        log.exception("Tool %s failed", call.name)
                        result, is_error = {"error": f"Tool failed: {exc}"}, True
                    tools_used.append({"tool": call.name, "input": args, "ok": not is_error, "output": result})
                    sources |= _sources_from(call.name, result)
                    result_parts.append(types.Part.from_function_response(name=call.name, response=result, id=call.id))
                # All results for this step go back together in one turn.
                messages.append(types.Content(role="user", parts=result_parts))
            else:
                reply = FALLBACK_REPLY

            if not reply:
                reply = FALLBACK_REPLY
                messages.append(types.Content(role="model", parts=[types.Part.from_text(text=reply)]))
            self.sessions.save(session_id, messages)

        result = ChatResult(session_id=session_id, reply=reply, tools_used=tools_used,
                            sources=sorted(sources), model=settings.model,
                            latency_s=round(time.perf_counter() - start, 2))
        _log_turn(message, result)
        return result

    def reset(self, session_id: str) -> None:
        self.sessions.reset(session_id)


def _log_turn(message: str, result: ChatResult) -> None:
    """One JSON line per turn in logs/agent.log: which tools and documents were used."""
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "session_id": result.session_id, "message": message,
             "tools_used": result.tools_used, "sources": result.sources, "model": result.model,
             "latency_s": result.latency_s, "reply": result.reply}
    log.info("session=%s tools=%s sources=%s", result.session_id,
             [t["tool"] for t in result.tools_used], result.sources)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.log_dir / "agent.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
