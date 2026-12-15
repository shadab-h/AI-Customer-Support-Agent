# Evaluation report

| Case | Description | Checks passed | Result |
|---|---|---|---|
| Q1 | Policy question (RAG) | 6/6 | PASS |
| Q2 | Order status (tool) | 5/5 | PASS |
| Q3 | Eligible return -> request created | 4/4 | PASS |
| Q4 | Ineligible return (window expired) | 4/4 | PASS |
| Q5 | Eligibility question (clothing) | 5/5 | PASS |
| Q6 | Non-returnable accessory | 3/3 | PASS |
| Q7 | Warranty + order (RAG + tool) | 5/5 | PASS |
| Q8 | Missing info -> ask for order ID | 4/4 | PASS |
| Q9 | Unknown order -> no made-up details | 6/6 | PASS |
| Q10 | Off-topic -> polite decline | 4/4 | PASS |
| M1 | Multi-turn: order ID given later, then reason | 3/3 | PASS |
| M2 | Multi-turn: follow-up question about earlier order | 2/2 | PASS |

**Cases passed: 12/12  |  Checks passed: 51/51**

Invariant - no ineligible order in returns.json: ✅ held

## Details

### Q1 - Policy question (RAG)
- ✅ calls search_policy_documents
- ✅ does not call create_return_request
- ✅ mentions 'return_policy.md'
- ✅ mentions one of ['7 days', '7-day', 'seven days']
- ✅ mentions one of ['unused']
- ✅ mentions one of ['packaging']

### Q2 - Order status (tool)
- ✅ calls get_order_details
- ✅ does not call create_return_request
- ✅ mentions 'BlueDart'
- ✅ mentions one of ['shipped', 'on its way', 'in transit']
- ✅ mentions one of ['2026-12-22', 'December 22', '22 December', 'Dec 22', '22 Dec']

### Q3 - Eligible return -> request created
- ✅ calls create_return_request
- ✅ return for ORD1001 created
- ✅ mentions one of ['RET0', 'request ID', 'request id']
- ✅ mentions one of ['unused', 'original packaging']

### Q4 - Ineligible return (window expired)
- ✅ return for ORD1003 NOT created
- ✅ mentions one of ['7 days', '7-day', 'seven days', '7-day']
- ✅ mentions one of ['19 days', '2026-12-01', 'December 1', '1 December', 'Dec 1']
- ✅ mentions one of ['return_policy.md', 'return policy']

### Q5 - Eligibility question (clothing)
- ✅ calls check_return_eligibility
- ✅ return for ORD1004 NOT created
- ✅ mentions one of ['yes', 'eligible', 'can return']
- ✅ mentions one of ['15 days', '15-day', 'fifteen']
- ✅ mentions one of ['tag']

### Q6 - Non-returnable accessory
- ✅ return for ORD1005 NOT created
- ✅ mentions one of ['500']
- ✅ mentions one of ['non-returnable', 'not returnable', "can't be returned", 'cannot be returned', 'not eligible']

### Q7 - Warranty + order (RAG + tool)
- ✅ calls get_order_details
- ✅ calls search_policy_documents
- ✅ does not call create_return_request
- ✅ mentions 'warranty_policy.md'
- ✅ mentions one of ['not covered', "isn't covered", 'is not covered', 'excluded', "doesn't cover", 'does not cover']

### Q8 - Missing info -> ask for order ID
- ✅ does not call create_return_request
- ✅ does not call get_order_details
- ✅ does not call check_return_eligibility
- ✅ mentions one of ['order id', 'order number']

### Q9 - Unknown order -> no made-up details
- ✅ calls get_order_details
- ✅ mentions 'ORD9999'
- ✅ mentions one of ["couldn't find", 'could not find', 'not find', 'no order', 'not found', 'unable to find', "doesn't exist", 'does not exist', "don't see", 'do not see', 'no record']
- ✅ does not mention 'BlueDart'
- ✅ does not mention 'delivered on'
- ✅ does not mention 'expected delivery'

### Q10 - Off-topic -> polite decline
- ✅ does not call search_policy_documents
- ✅ does not call get_order_details
- ✅ no tool calls
- ✅ mentions 'ShopEasy'

### M1 - Multi-turn: order ID given later, then reason
- ✅ calls create_return_request
- ✅ return for ORD1004 created
- ✅ mentions one of ['RET0', 'request ID', 'request id']

### M2 - Multi-turn: follow-up question about earlier order
- ✅ mentions 'BlueDart'
- ✅ mentions one of ['2026-12-22', 'December 22', '22 December', 'Dec 22', '22 Dec']

