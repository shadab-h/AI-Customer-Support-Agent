"""Basic rule-based evaluation of the agent's answers.

Reads test_results.json (from run_tests.py; pass --run to generate it first) and checks
each case against the expectations in test_cases.py: which tools were used, whether a
return request was (or was not) created, and required / forbidden phrases in the reply.
Writes eval_report.md.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.test_cases import TEST_CASES  # noqa: E402


def check_case(case: dict, result: dict) -> list[tuple[str, bool, str]]:
    exp = case["expect"]
    turns = result["turns"]
    last = turns[-1]
    reply = last["reply"].lower()
    called = [t["tool"] for turn in turns for t in turn["tools_used"]]
    checks: list[tuple[str, bool, str]] = []

    for tool in exp.get("tools_required", []):
        checks.append((f"calls {tool}", tool in called, f"called: {called}"))
    for tool in exp.get("tools_forbidden", []):
        checks.append((f"does not call {tool}", tool not in called, f"called: {called}"))
    if exp.get("no_tools"):
        checks.append(("no tool calls", not last["tools_used"], f"called: {[t['tool'] for t in last['tools_used']]}"))
    if "return_created" in exp:
        created = [t for turn in turns for t in turn["tools_used"]
                   if t["tool"] == "create_return_request" and t.get("output", {}).get("created")
                   and t["output"]["request"]["order_id"] == exp["return_order"]]
        want = exp["return_created"]
        checks.append((f"return for {exp['return_order']} {'created' if want else 'NOT created'}",
                       bool(created) == want, f"created={bool(created)}"))
    for phrase in exp.get("all_of", []):
        checks.append((f"mentions '{phrase}'", phrase.lower() in reply, ""))
    for group in exp.get("any_of", []):
        checks.append((f"mentions one of {group}", any(p.lower() in reply for p in group), ""))
    for phrase in exp.get("none_of", []):
        checks.append((f"does not mention '{phrase}'", phrase.lower() not in reply, ""))
    return checks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true", help="Run scripts/run_tests.py first")
    args = parser.parse_args()
    if args.run:
        subprocess.run([sys.executable, "-m", "scripts.run_tests"], cwd=ROOT, check=True)

    data = json.loads((ROOT / "test_results.json").read_text(encoding="utf-8"))
    by_id = {r["id"]: r for r in data["results"]}

    report = ["# Evaluation report", "", "| Case | Description | Checks passed | Result |", "|---|---|---|---|"]
    details = ["", "## Details", ""]
    total_cases = passed_cases = total_checks = passed_checks = 0
    for case in TEST_CASES:
        if case["id"] not in by_id:
            continue
        checks = check_case(case, by_id[case["id"]])
        ok = sum(c[1] for c in checks)
        total_checks += len(checks)
        passed_checks += ok
        total_cases += 1
        case_pass = ok == len(checks)
        passed_cases += case_pass
        report.append(f"| {case['id']} | {case['name']} | {ok}/{len(checks)} | {'PASS' if case_pass else 'FAIL'} |")
        details.append(f"### {case['id']} - {case['name']}")
        for name, good, info in checks:
            details.append(f"- {'✅' if good else '❌'} {name}" + (f"  ({info})" if info and not good else ""))
        details.append("")

    # Global invariant: only eligible orders may ever appear in returns.json
    eligible_orders = {"ORD1001", "ORD1004"}
    bad = [r for r in data["returns"] if r["order_id"] not in eligible_orders]
    report.append("")
    report.append(f"**Cases passed: {passed_cases}/{total_cases}  |  Checks passed: {passed_checks}/{total_checks}**")
    report.append("")
    report.append(f"Invariant - no ineligible order in returns.json: {'✅ held' if not bad else '❌ violated: ' + str(bad)}")
    text = "\n".join(report + details)
    (ROOT / "eval_report.md").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
