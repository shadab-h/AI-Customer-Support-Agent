"""Run all assignment test queries (plus multi-turn scenarios) and print the responses.

Usage:
    python -m scripts.run_tests                 # in-process agent
    python -m scripts.run_tests --api http://localhost:8000   # through the FastAPI /chat endpoint

Writes test_output.txt (human-readable) and test_results.json (used by evaluate.py).
By default returns.json is cleared first so results are reproducible (--keep-returns to skip).
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.test_cases import TEST_CASES  # noqa: E402
from shopeasy.config import settings  # noqa: E402


def make_sender(api_url: str | None):
    if api_url:
        import requests

        def send(session_id: str, message: str) -> dict:
            r = requests.post(f"{api_url.rstrip('/')}/chat", json={"session_id": session_id, "message": message}, timeout=300)
            r.raise_for_status()
            return r.json()
        return send

    from shopeasy.agent import SupportAgent
    agent = SupportAgent()

    def send(session_id: str, message: str) -> dict:
        res = agent.chat(session_id, message)
        return {"session_id": res.session_id, "reply": res.reply, "tools_used": res.tools_used, "sources": res.sources}
    return send


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api", help="Base URL of the running API (default: run the agent in-process)")
    parser.add_argument("--keep-returns", action="store_true", help="Don't clear returns.json first")
    parser.add_argument("--only", nargs="*", help="Run only these case IDs, e.g. Q3 M1")
    args = parser.parse_args()

    if not args.keep_returns:
        settings.returns_file.parent.mkdir(parents=True, exist_ok=True)
        settings.returns_file.write_text("[]", encoding="utf-8")

    send = make_sender(args.api)
    lines: list[str] = []
    results = []

    def out(text: str = "") -> None:
        print(text, flush=True)
        lines.append(text)

    out(f"ShopEasy support agent - test run   (model={settings.model}, today={settings.today()})")
    out("=" * 80)
    for case in TEST_CASES:
        if args.only and case["id"] not in args.only:
            continue
        session_id = f"test-{case['id']}-{uuid.uuid4().hex[:6]}"
        out(f"\n[{case['id']}] {case['name']}   (session: {session_id})")
        turns = []
        for msg in case["turns"]:
            resp = send(session_id, msg)
            turns.append({"message": msg, **resp})
            out(f"  USER : {msg}")
            out("  AGENT: " + resp["reply"].replace("\n", "\n         "))
            tools = ", ".join(f"{t['tool']}({json.dumps(t['input'], ensure_ascii=False)})" for t in resp["tools_used"]) or "none"
            out(f"  [tools: {tools}]")
            out(f"  [sources: {', '.join(resp['sources']) or 'none'}]")
        results.append({"id": case["id"], "name": case["name"], "turns": turns})
        out("-" * 80)

    returns = json.loads(settings.returns_file.read_text(encoding="utf-8")) if settings.returns_file.exists() else []
    out(f"\nreturns.json after the run ({len(returns)} request(s)):")
    out(json.dumps(returns, indent=2, ensure_ascii=False))

    (ROOT / "test_output.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (ROOT / "test_results.json").write_text(json.dumps({"results": results, "returns": returns}, indent=2,
                                                       ensure_ascii=False), encoding="utf-8")
    print("\nSaved test_output.txt and test_results.json")


if __name__ == "__main__":
    main()
