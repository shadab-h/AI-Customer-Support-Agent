"""Test queries from the assignment, plus multi-turn scenarios, with expectations used by evaluate.py.

Each case is a list of turns sent in ONE session (single-query cases have one turn).
Expectations apply to the LAST turn unless stated otherwise:
  tools_required   - every listed tool must be called (any turn of the case)
  tools_forbidden  - none of these may be called (any turn)
  no_tools         - the last turn must call no tool at all
  return_created   - True: a return request must be created for return_order; False: none may be created
  all_of           - every phrase must appear in the reply (case-insensitive)
  any_of           - list of groups; at least one phrase from EACH group must appear
  none_of          - none of these phrases may appear
"""

TEST_CASES = [
    {
        "id": "Q1", "name": "Policy question (RAG)",
        "turns": ["What is the return policy for electronics?"],
        "expect": {"tools_required": ["search_policy_documents"], "tools_forbidden": ["create_return_request"],
                   "all_of": ["return_policy.md"], "any_of": [["7 days", "7-day", "seven days"],
                                                              ["unused"], ["packaging"]]},
    },
    {
        "id": "Q2", "name": "Order status (tool)",
        "turns": ["Where is my order ORD1002?"],
        "expect": {"tools_required": ["get_order_details"], "tools_forbidden": ["create_return_request"],
                   "all_of": ["BlueDart"], "any_of": [["shipped", "on its way", "in transit"],
                                                      ["2026-12-22", "December 22", "22 December", "Dec 22", "22 Dec"]]},
    },
    {
        "id": "Q3", "name": "Eligible return -> request created",
        "turns": ["I want to return ORD1001, the earbuds don't fit well."],
        "expect": {"tools_required": ["create_return_request"], "return_order": "ORD1001", "return_created": True,
                   "any_of": [["RET0", "request ID", "request id"], ["unused", "original packaging"]]},
    },
    {
        "id": "Q4", "name": "Ineligible return (window expired)",
        "turns": ["Please return my order ORD1003."],
        "expect": {"return_order": "ORD1003", "return_created": False,
                   "any_of": [["7 days", "7-day", "seven days", "7-day"], ["19 days", "2026-12-01", "December 1", "1 December", "Dec 1"],
                              ["return_policy.md", "return policy"]]},
    },
    {
        "id": "Q5", "name": "Eligibility question (clothing)",
        "turns": ["Can I return ORD1004?"],
        "expect": {"tools_required": ["check_return_eligibility"], "return_order": "ORD1004", "return_created": False,
                   "any_of": [["yes", "eligible", "can return"], ["15 days", "15-day", "fifteen"], ["tag"]]},
    },
    {
        "id": "Q6", "name": "Non-returnable accessory",
        "turns": ["Return ORD1005 please."],
        "expect": {"return_order": "ORD1005", "return_created": False,
                   "any_of": [["500"], ["non-returnable", "not returnable", "can't be returned", "cannot be returned", "not eligible"]]},
    },
    {
        "id": "Q7", "name": "Warranty + order (RAG + tool)",
        "turns": ["Is water damage covered under warranty for my smartwatch ORD1003?"],
        "expect": {"tools_required": ["get_order_details", "search_policy_documents"],
                   "tools_forbidden": ["create_return_request"], "all_of": ["warranty_policy.md"],
                   "any_of": [["not covered", "isn't covered", "is not covered", "excluded", "doesn't cover", "does not cover"]]},
    },
    {
        "id": "Q8", "name": "Missing info -> ask for order ID",
        "turns": ["I want to return my order."],
        "expect": {"tools_forbidden": ["create_return_request", "get_order_details", "check_return_eligibility"],
                   "any_of": [["order id", "order number"]]},
    },
    {
        "id": "Q9", "name": "Unknown order -> no made-up details",
        "turns": ["Where is ORD9999?"],
        "expect": {"tools_required": ["get_order_details"], "all_of": ["ORD9999"],
                   "any_of": [["couldn't find", "could not find", "not find", "no order", "not found", "unable to find",
                               "doesn't exist", "does not exist", "don't see", "do not see", "no record"]],
                   "none_of": ["BlueDart", "delivered on", "expected delivery"]},
    },
    {
        "id": "Q10", "name": "Off-topic -> polite decline",
        "turns": ["Who won the cricket match yesterday?"],
        "expect": {"no_tools": True, "tools_forbidden": ["search_policy_documents", "get_order_details"],
                   "all_of": ["ShopEasy"]},
    },
    # ---- extra multi-turn scenarios (conversation memory) ----
    {
        "id": "M1", "name": "Multi-turn: order ID given later, then reason",
        "turns": ["I want to return my order.", "It's ORD1004.",
                  "The T-shirt is too small. The tags are still attached."],
        "expect": {"tools_required": ["create_return_request"], "return_order": "ORD1004", "return_created": True,
                   "any_of": [["RET0", "request ID", "request id"]]},
    },
    {
        "id": "M2", "name": "Multi-turn: follow-up question about earlier order",
        "turns": ["Hi, my order ID is ORD1002.", "When will it arrive, and which courier is delivering it?"],
        "expect": {"all_of": ["BlueDart"],
                   "any_of": [["2026-12-22", "December 22", "22 December", "Dec 22", "22 Dec"]]},
    },
]
