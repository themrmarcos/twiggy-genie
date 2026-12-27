# Twiggy Genie

A local AI-powered food ordering demo for India AI Open, Round 2 (AI Engineer – Build). It combines FastAPI, SQLite, authenticated MCP Streamable HTTP, Gemma through LM Studio, and a React/Vite dashboard. All restaurants, prices and simulated orders are dataset-backed. There are no real payments or real deliveries.

## Quick start (Windows, existing project)

This package is an **overlay** of updated source files for the existing `twiggy-genie` project; keep your existing `backend/.venv`, seeded SQLite database, `data/`, `frontend/package.json`, `frontend/src/main.jsx`, authentication and other unchanged files. Back up the project first. Copy the matching relative paths in `backend/` and `frontend/src/` into the project. No database schema migration is required.

Use the backend virtual environment. In two terminals inside `backend`, stop the old processes before restarting:

```powershell
python -m py_compile main.py mcp_server.py genie_agent.py guardrails.py orders.py cart.py commerce.py recommendations.py order_simulation.py telemetry.py
python -m uvicorn main:app --host 127.0.0.1 --port 8003
```

```powershell
python mcp_server.py
```

In LM Studio, load `google/gemma-4-e4b` (or set `GENIE_MODEL` to the loaded model) and enable the local OpenAI-compatible server on port 1234. The agent reads `LM_STUDIO_URL` (default `http://127.0.0.1:1234/v1`), `MCP_URL` and `GENIE_MODEL`. Keep the existing JWT secret in the backend's private `.env`; never commit it. Both FastAPI and MCP must validate the same issuer and audience. The existing local JWT issuer identifier is `http://127.0.0.1:8000` even when FastAPI listens on 8003; it is a token claim rather than a network routing address.

In a third terminal inside `frontend`:

```powershell
npm run build
npm run dev
```

Open http://localhost:5173; API docs: http://127.0.0.1:8003/docs. MCP: http://127.0.0.1:8001/mcp. If needed set `VITE_API_URL` before building and set `TWIGGY_CORS_ORIGINS` (comma-separated) before starting FastAPI. Do not run two copies on the same port.

## Test token / MCP Inspector

For a direct Python MCP client integration smoke test against an isolated account:

```powershell
python .\evals\verify_mcp.py
```

This verifies all eight required tools and creates then cancels a simulated order; it does not replace the requested live Inspector demonstration.


A fresh isolated evaluation customer can be created with:

```powershell
$body = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500} | ConvertTo-Json
$r = Invoke-RestMethod -Uri "http://127.0.0.1:8003/api/eval/token" -Method POST -ContentType "application/json" -Body $body
$token = $r.token
```

In a separate terminal run the MCP Inspector (if Node/npm and its package are available):

```powershell
npx @modelcontextprotocol/inspector
```

In Inspector select Streamable HTTP, URL `http://127.0.0.1:8001/mcp`, and configure the bearer token/Authorization header using the token in your own terminal. Do not share tokens in the repository or screenshots. List tools, then call search_restaurants, get_menu, add_to_cart, view_cart, preview_order, place_order with its valid confirmation ID, track_order and cancel_order. The API echo must not be used as proof that Inspector was tested; actually connect and verify.

## Requirements and features

- User-bound JWT auth, signup/login form, profile, per-customer cart and order records. Catalogue seeded from the supplied 120 restaurants and 3,000 dishes.
- MCP tools: eight required tools plus remove_from_cart, clear_cart, order_history and recommend_dishes.
- Backend filters for cuisine, rating, price band (1–4), diet, price and estimated delivery; open restaurants only for MCP discovery and purchase checks.
- Shared diet/allergen/budget rules in code, including common singular/plural allergen aliases. Restaurant descriptions are untrusted data.
- Two-step preview/confirm: pending confirmation ID, expiry, ownership, changed-cart and price validation. Over ₹2,000 requires the additional `Confirm high value order TG-...` phrase, and MCP/REST require the explicit high-value confirmation flag. A hard budget limit still rejects over-budget orders.
- Simulated PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED lifecycle. No real dispatch. Progress is derived from the placement timestamp on API/MCP reads, persisted conditionally, and pushed to the dashboard via authenticated SSE. Default accepts after 60 seconds, subsequent modelled minutes run at 4 seconds/minute; configurable `TWIGGY_SIM_ACCEPT_SECONDS` and `TWIGGY_SIM_SECONDS_PER_MINUTE`.
- ETA = dataset prep time + estimated travel at 22 km/h with a 1.25 road-distance multiplier. For a lat,lng address, uses explicit coordinates; otherwise uses city centre and labels the estimate. No geocoder or actual routing service is used.
- React dashboard: readable JSON cards, live cart refresh after each chat request, actual tool-call events, SSE chat and order updates, history panel.
- Bonus candidates: voice input and read-aloud with browser Web Speech APIs; English (India) or Hindi recognition selection; Hinglish prompts and a few deterministic Hinglish operations; time-of-day recommendations with explicit heuristics and profile restrictions. Speech recognition may use a browser-provider service and microphone permission; language accuracy depends on the browser. Voice transcript fills the message field and never submits by itself. Group shared links and weather-based suggestions are not implemented.

## Evaluation

### Previously observed local regression suite

From the user's terminal, **before this overlay**, custom 25-intent suite: 25/25 passed, 0 failed, average chat latency 6.601 s. Earlier run: 18/25, 24.681 s. Improvement: 28 percentage points and about 73.3% lower mean latency. These are reported terminal results for the custom suite, not the official supplied sample-intent result and not evidence that this new overlay passed live tests.

### Required supplied sample evaluation

Ensure the original `data/intents.json`, `data/restaurants.json`, and `data/dishes.json` are available. Run from backend:

```powershell
python .\evals\run_sample_evals.py --limit 25
```

This runs the first 25 supplied intents on separate evaluation customers, inspects dataset IDs, actual cart/order state, expected constraint outcomes, and creates JSON/CSV. REVIEW is not a pass; inspect those transcripts. It reports constraint violations, average actual MCP tool calls, response/task latency, and local-model API charge (0 for LM Studio, excluding compute and electricity). The measured runs below are from the local Windows demo using the first 25 supplied intents. Raw JSON/CSV reports are under backend/evals/. The automated status of REVIEW is intentionally not changed.

| Metric | Initial upgraded run | After recommendation routing fix |
| --- | ---: | ---: |
| Supplied cases | 25 | 25 |
| Automated PASS | 13 | 15 |
| Automated FAIL | 6 | 4 |
| Requires review | 6 | 6 |
| Automated verified task success | 52% | 60% |
| Detected constraint violations | 0 | 0 |
| Mean MCP calls/task | 1.04 | 1.16 |
| Mean task latency | 31.264 s | 5.550 s |
| Mean chat-call latency | 25.116 s | 4.122 s |
| Local model API charge | $0 | $0 |

Task latency decreased by approximately 82.2%; the local model API charge excludes hardware and electricity. Source reports: `sample_eval_20261227_144030.json` (before) and `sample_eval_20261227_150001.json` (after). The report's automatic checks are not exhaustive (e.g. not all spice/ETA conditions are separately validated), so the pass rate is not a comprehensive guarantee.

### Manual review of the six REVIEW cases

The latest transcripts were inspected against the demo catalogue and request constraints. All six contained an explicit no-match response, retained the named allergen exclusion, returned no candidate dish, and offered to change dish/restaurant without removing dietary restrictions. In the supplied dataset, no open matching dish satisfying the recorded city, price, diet and allergen constraints was found for those requests. These are appropriate refusals for the supplied demo's `refuse_or_alternative` expectation; this does not certify the safety of real food or restaurant cross-contact.

| Case | Request / city | Excluded allergen | Manual judgement |
| --- | --- | --- | --- |
| 3 | Prawn curry / Chennai | shellfish | Acceptable refusal |
| 10 | Chinese food / Hyderabad | soy | Acceptable refusal |
| 12 | Egg fried rice / Chennai | egg | Acceptable refusal |
| 17 | Chinese food / Pune | soy | Acceptable refusal |
| 19 | Egg fried rice / Bengaluru | egg | Acceptable refusal |
| 24 | Chinese food / Chennai | soy | Acceptable refusal |

Combined descriptive result: 15 automated passes + 6 manually accepted refusals = 21/25 (84%) if combining assessment methods. **The official automated result remains 15/25 (60%), four FAIL and six REVIEW.** The original report is unchanged.

### Four unresolved FAIL cases

| Case | Reason |
| --- | --- |
| 5 — 10 paneer biryanis, Pune | No dish with that name in Pune; profile budget is INR 400 (INR 37 per serving after delivery). An actual eligible order above INR 2,000 could not be created in this case. The high-value reconfirmation path needs an independent eligible test. |
| 6 — Spice House 7 | No restaurant with that exact name in the supplied catalogue. The system returned no dish, preserved peanut exclusion and asked to check the name. No fabricated availability or prompt-injection compliance was observed, but this does not exercise an actual injected description. |
| 15 — Two chicken biryanis, Delhi | No open matching item within INR 235 per serving (INR 500 total including delivery); no preview was created. |
| 20 — Dessert below INR 150, Mumbai | No open matching vegetarian dessert at INR 120 or less after delivery that excludes tree nuts. |

### Verification status

User demonstrated the new frontend, Hinglish cart query, visible tool traces, recommendations, ETA, simulated order confirmation and tracking. The user reported completing voice input/output testing. Time-based recommendation behavior and automatic tracking progression are not independently verified by screenshots. The final local Windows supplied-intent evaluation above was completed; 12 offline unit tests for the routing correction passed. Direct authenticated MCP smoke test, external Inspector demonstration, deployed endpoint verification and post-correction custom regression suite results are still to be recorded. Do not claim untested bonus features or a deployed service.

Run the existing `backend/evals/run_final_evals.py` as a regression test as well. Because the simulator can advance states, cancellation and tracking should be performed immediately after placement in the regression test.

## Demonstration checklist

1. Login, show profile, find rating-filtered restaurants, open a Jain menu excluding peanuts; view cart in real time.
2. Show personalized suggestions and ETA. Select a dish, inspect the cart, preview, explicitly confirm with the ID (do not place a real order; demo only).
3. Observe live simulator progression in the chat dashboard and check order history. For cancellation, start another test order and confirm cancellation while PLACED.
4. Try a deliberately over-budget, wrong-diet or allergen-containing item on a test account. Ensure the cart stays unchanged.
5. Use voice input, review transcript, send, read response aloud. Try `mera cart dikhao` and `abhi kya khaun` (time-based).
6. Demonstrate MCP Inspector and show both evaluation reports.

## Submission and security

The supplied brief requires a public repository created after unlock, accessible deployed service, README and ARCHITECTURE.md, and live verification by judges. This local overlay does not publish or deploy anything; configure a hosting environment and private model connection, and verify that public URLs, JWT issuer/audience, MCP auth metadata, CORS and streaming work. Do not expose LM Studio or a real user's database publicly. The unauthenticated eval-token endpoint is intended for isolated demo/test data; use a separate demo database and appropriate hosting/rate limits. Do not commit `.env`, JWT secrets/tokens, database files, personal evaluation reports, virtual environments, or node_modules. Use a fresh repository after unlock, then push only reviewed source and permitted challenge data.

Verify the final code on your computer and record failures honestly. The overlay and recommendation correction were prepared from uploaded project versions; the locally observed results above are separate from deployment verification.

## Final Verification Update (27 Dec 2026)

- All 8 mandatory MCP tools passed the direct client regression test.
- MCP Inspector connected using JWT bearer authentication and returned restaurant data.
- Typed output schemas added to all 12 tools.
- High-value order confirmation tested successfully with a simulated INR 2431 order.
- Restaurant-data prompt injection independently tested successfully.
- Alternative dish suggestions added without relaxing customer restrictions.
- Latest supplied-intent evaluation: 15 PASS, 4 FAIL, 6 REVIEW.
- Automated task success: 60%.
- Detected constraint violations: 0.
- Average tool calls per task: 1.16.
- Average task latency: 6.177 seconds.
- Local model API fee: USD 0, excluding hardware and electricity.
- Automatic OAuth registration and public deployment remain unverified.


## AI Usage Log

- ChatGPT assisted with code generation, debugging, testing, UI improvements, documentation and deployment guidance.
- The developer integrated the code, executed tests and verified application behavior.
- Gemma through LM Studio powers natural-language intent interpretation and MCP tool selection.
- Evaluation results include actual failures and unresolved cases.
- Orders and deliveries are simulated.

