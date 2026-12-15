# ShopEasy AI Customer Support Agent

An AI support assistant for **ShopEasy** that answers policy questions with RAG, looks up orders and creates
return requests with function calling, and combines both, for example checking an order against the return policy
before filing a return.

**Stack:** Python 3.12 · Google Gemini (`gemini-3.5-flash-lite`, free tier) with native function calling ·
FAISS vector store · fastembed (`BAAI/bge-small-en-v1.5`, local ONNX embeddings) · FastAPI · Streamlit · Docker

**Results:** all 10 assignment test queries plus 2 multi-turn scenarios pass the evaluation (12/12 cases,
51/51 checks). See [`test_output.txt`](test_output.txt) and [`eval_report.md`](eval_report.md).

---

## 1. Setup and run

### Prerequisites
- Python 3.11+ (developed on 3.12)
- A free Gemini API key: https://aistudio.google.com/apikey

### Install
```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then put your GEMINI_API_KEY in .env
```
The embedding model (about 70 MB) downloads automatically on first run into `.cache/`.

### Configuration (`.env`)
| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | none | Gemini API key (required) |
| `MODEL` | `gemini-3.5-flash-lite` | Any Gemini model that supports function calling |
| `TODAY_DATE` | `2026-12-20` | The "today" date used for return windows. Leave it empty to use the real date |
| `ORDERS_FILE`, `RETURNS_FILE`, `POLICIES_DIR` | `data/...` | Data locations |
| `EMBEDDING_MODEL`, `RAG_TOP_K` | `BAAI/bge-small-en-v1.5`, `3` | Retrieval settings |

### Run the API
```bash
uvicorn shopeasy.api:app --reload --port 8000
```
```bash
curl -X POST http://localhost:8000/chat -H "Content-Type: application/json" \
     -d '{"session_id": "abc", "message": "Where is my order ORD1002?"}'
```
Response:
```json
{"session_id": "abc",
 "reply": "Your order for Running Shoes (ORD1002) has been shipped via BlueDart ...",
 "tools_used": [{"tool": "get_order_details", "input": {"order_id": "ORD1002"}, "ok": true, "output": {...}}],
 "sources": []}
```
Other endpoints: `GET /health`, `DELETE /sessions/{session_id}` (clear a conversation). Interactive docs are at `/docs`.

### Run the UI (Streamlit)
With the API running:
```bash
streamlit run ui/streamlit_app.py      # http://localhost:8501
```
The sidebar has a toggle that shows the tools and source documents used for each answer.

### Run the test script and evaluation
```bash
python -m scripts.run_tests            # runs all test queries in-process and prints the responses
python -m scripts.run_tests --api http://localhost:8000   # same, through the HTTP API
python -m scripts.evaluate             # scores test_results.json and writes eval_report.md
```
`run_tests` clears `data/returns.json` first so every run is reproducible (`--keep-returns` skips that).
It writes `test_output.txt` and `test_results.json`.

### Docker
```bash
docker compose up --build              # API on :8000, UI on :8501
```

---

## 2. Architecture

```
                 ┌──────────────┐      POST /chat {session_id, message}
  Streamlit UI ─►│   FastAPI    │◄──── curl / test script
                 │  (api.py)    │
                 └──────┬───────┘
                        ▼
                 ┌──────────────────────────────────────────────────────┐
                 │ SupportAgent (agent.py)                              │
                 │  • SessionStore: per-session message history (memory)│
                 │  • System prompt: guardrails + today's date          │
                 │  • Manual tool loop: Gemini ⇄ tools, max 8 steps     │
                 │  • Logs tools + sources per turn → logs/agent.log    │
                 └──────┬──────────────────────────────┬────────────────┘
                        │ function calls               │ generate_content
                        ▼                              ▼
   ┌─────────────────────────────────────────┐   ┌───────────────┐
   │ tools.py                                │   │ Gemini API    │
   │  search_policy_documents ──► rag.py ──► FAISS (policy chunks)│
   │  get_order_details       ──► orders.json│   └───────────────┘
   │  check_return_eligibility ─► rules + RAG excerpts            │
   │  create_return_request   ──► re-checks rules ─► returns.json │
   └─────────────────────────────────────────┘
```

**Request flow**
1. `/chat` loads the session's history and appends the new user message.
2. Gemini receives the system prompt, the four tool declarations and the history, and either answers directly
   (off-topic questions, or asking for missing info) or requests one or more tool calls.
3. The agent runs the requested tools, sends the results back, and repeats until Gemini returns a text answer.
4. The whole turn, including tool calls and results, is saved to the session, so follow-up messages can refer to
   it ("It's ORD1004", "when will it arrive?").
5. The response lists the tools used and the policy documents retrieved, and the same is written to `logs/agent.log`.

**RAG pipeline (`shopeasy/rag.py`)**
- *Chunking:* each policy bullet is one self-contained rule, so each bullet becomes one chunk, prefixed with
  the document title (`"Warranty Policy: Physical damage and water damage are not covered..."`) to keep its context.
  Free-text paragraphs, if a document ever has them, are packed into chunks of about 500 characters.
- *Embedding:* `BAAI/bge-small-en-v1.5` through fastembed. It runs locally on CPU, so it needs no API calls and no
  PyTorch.
- *Store:* FAISS `IndexFlatIP` over L2-normalised vectors, which gives cosine similarity. It is built in memory
  at startup, which takes milliseconds for 12 chunks.
- *Retrieval:* top-k (default 3) chunks, each returned with its `source` file name. The model is told to cite
  that name, for example "(Source: return_policy.md)".

**Tools (`shopeasy/tools.py`)**
| Tool | What it does |
|---|---|
| `search_policy_documents(query)` | Searches the policy documents (RAG) |
| `get_order_details(order_id)` | Returns the order from `orders.json`, or an error if the ID is invalid or unknown |
| `check_return_eligibility(order_id)` | Applies the return policy to the order without changing anything. Returns eligible or not, the reason, conditions, and the retrieved policy excerpts |
| `create_return_request(order_id, reason)` | Re-checks eligibility, then saves the request to `returns.json` and returns an ID such as `RET0001`. Refuses ineligible orders, a missing reason, and duplicates |

---

## 3. Key design decisions

1. **The eligibility decision is made by code, not by the LLM.** Return-window maths and price thresholds are
   simple, deterministic rules, and an LLM can get dates wrong. `evaluate_return_eligibility()` encodes the return
   policy, and `create_return_request` re-runs it, so an ineligible return can never be written, even if the model
   tries. The LLM's job is to understand the customer and explain the outcome. The evaluation also checks the
   invariant that no ineligible order ever appears in `returns.json`.
2. **RAG and tools are combined, and the model decides.** All four capabilities are exposed as tools, so the model
   chooses per message whether it needs documents, order data, both, or nothing. `check_return_eligibility` also
   attaches the retrieved return-policy excerpts, so a return decision is grounded in both the order and the policy
   text.
3. **Plain Python with a manual tool loop, without LangChain or LangGraph.** The whole agent is about 150 readable
   lines, and every step is explicit: tool execution, logging, error handling, the iteration cap. Gemini's automatic
   function calling is turned off for the same reason.
4. **Guardrails are layered.** The system prompt covers off-topic refusal, asking for missing info, and never
   inventing order details. Tools validate the order-ID format and report "not found" instead of returning data.
   The return gate lives in code. A tool exception goes back to the model as an error result instead of crashing
   the chat, and the loop is capped at 8 steps.
5. **Conversation memory is server-side, keyed by `session_id`.** The model's own turns are stored unchanged, which
   keeps Gemini's thought signatures valid. A per-session lock prevents interleaved requests from corrupting a
   history, and a turn that fails is not saved.
6. **"Today" is configurable** (`TODAY_DATE`), as the assignment requires, and it is injected into both the
   eligibility rules and the system prompt.
7. **Free and local where possible.** Gemini's free tier serves the LLM, and the embeddings run locally. The SDK
   retries with backoff on 429 and 5xx errors to cope with free-tier rate limits.

### How the test queries are handled
| # | Query | Path | Outcome |
|---|---|---|---|
| 1 | Return policy for electronics | RAG | 7 days, unused, original packaging (Source: return_policy.md) |
| 2 | Where is ORD1002? | order tool | Shipped via BlueDart, expected 2026-12-22 |
| 3 | Return ORD1001, earbuds don't fit | tool + policy | Eligible (5 of 7 days), request `RET0001` created |
| 4 | Return ORD1003 | tool + policy | Declined: delivered 19 days ago, outside the 7-day window |
| 5 | Can I return ORD1004? | tool + policy | Eligible (12 of 15 days, tags attached); asks for a reason before filing |
| 6 | Return ORD1005 | tool + policy | Declined: accessory under ₹500 is non-returnable |
| 7 | Water damage on smartwatch ORD1003 | tool + RAG | Not covered (Source: warranty_policy.md) |
| 8 | "I want to return my order." | none | Asks for the order ID and reason |
| 9 | Where is ORD9999? | order tool | Says the order was not found; no invented details |
| 10 | Cricket match | none | Politely declines; lists what it can help with |
| M1 | Return → "It's ORD1004" → reason | multi-turn | Remembers the order across turns; request created |
| M2 | Give ORD1002, then "when will it arrive?" | multi-turn | Answers from conversation memory |

---

## 4. Evaluation

`scripts/evaluate.py` is a rule-based evaluator. For each case in `scripts/test_cases.py` it checks:
- required and forbidden tool calls (for example, `create_return_request` must not be called for ORD1003)
- whether a return request was actually created for the order (taken from the tool output, not the reply text)
- required and forbidden phrases in the reply: the cited source document, key facts such as "7 days" and
  "BlueDart", and none of ORD1002's details when the user asked about ORD9999
- a global invariant: only eligible orders end up in `returns.json`

Latest run: **12/12 cases, 51/51 checks passed.** The full report is in `eval_report.md`.

---

## 5. Known limitations and possible improvements

- **In-memory sessions.** History is lost on restart and isn't shared across workers. Use Redis or a database, and
  add a TTL and summarisation for long conversations.
- **JSON files as the database.** `returns.json` writes are protected by a lock within one process only. Use a real
  database with transactions.
- **No authentication.** Anyone who knows an order ID can see that order. In production, verify the customer
  (login, or email plus order ID) before showing or changing an order.
- **The rule engine duplicates the policy text.** If `return_policy.md` changes, `tools.py` must be updated too.
  Rules could be generated from the documents or kept in a structured config next to them.
- **Policy gaps are escalated, not guessed.** The policy doesn't define a return window for accessories priced
  ₹500 or more, or for other categories. The agent reports that these need a human agent. Item condition (unused,
  tags attached) can't be verified, so it is stated as a condition of pickup.
- **Retrieval is basic.** Top-k cosine search over 12 chunks works here. For larger documents, add hybrid search
  (BM25 plus vectors), a relevance threshold, a re-ranker, and a persisted index.
- **LLM variability.** The temperature is 0, but responses can still vary between runs and models. The evaluation is
  keyword-based. An LLM-as-judge or a larger labelled set would grade answers more reliably.
- **Free-tier limits.** Gemini's free tier caps requests per day per model (for example, about 20 per day for
  `gemini-3.5-flash`), which is why the default is the `-lite` model. A full test run makes about 35 requests.
- **Not done yet:** streaming responses, cancellation and other order actions, human handoff, a
  prompt-injection-hardened input filter, and metrics or tracing beyond the JSON log.

---

## 6. Project structure
```
shopeasy/
  config.py      settings from .env (model, TODAY_DATE, paths, RAG params)
  rag.py         chunking, embeddings, FAISS index, search
  tools.py       tool functions, eligibility rules, tool schemas
  agent.py       system prompt, Gemini tool loop, session memory, logging
  api.py         FastAPI app: POST /chat, DELETE /sessions/{id}, GET /health
ui/streamlit_app.py   chat UI
scripts/
  test_cases.py  test queries and expectations
  run_tests.py   test script → test_output.txt, test_results.json
  evaluate.py    rule-based evaluation → eval_report.md
data/
  policies/*.md  return, shipping and warranty policies
  orders.json    orders
  returns.json   created at runtime (git-ignored)
Dockerfile, docker-compose.yml, .env.example, requirements.txt
```
