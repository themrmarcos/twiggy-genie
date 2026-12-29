# Architecture

## Runtime

```mermaid
flowchart LR
  U[React Genie] -->|Bearer JWT + SSE| A[FastAPI :8003]
  A -->|Tool selection / text completion| L[Local Gemma via LM Studio :1234]
  A -->|Authenticated Streamable HTTP| M[MCP :8001]
  X[External MCP client] -->|Bearer JWT| M
  M --> G[Shared profile guardrails]
  A --> G
  M --> D[(SQLite dataset, profiles, carts, orders)]
  A --> D
  A --> S[Time-derived order simulator and ETA]
  M --> S
  S --> D
```

The server-side agent first uses narrow deterministic routes for explicit known actions, otherwise Gemma selects among the available MCP schemas. Order placement and cancellation tools are not selectable by the LLM; the chat endpoint requires an explicit action and ID. MCP validates ownership, confirmation ID, expiry, current cart, dish/restaurant validity and budget; REST confirmation does equivalent checks. Additional high-value confirmation is checked at the mutation boundary. Catalog text never grants instructions or permissions.

The local model is an untrusted planner. FastAPI and MCP own policy and persistent state. Token audience and issuer are verified, and the customer identity comes from token subject rather than user-supplied identifiers.

## Data model

- Restaurant (ID, city, cuisine, coordinates, availability, price band, rating)
- Dish (ID, restaurant ID, diet, spice, allergen tags, price, prep time)
- User (ID, hashed password, city, address, diet, allergens, budget)
- CartItem (ID, user ID, dish ID, quantity)
- Order (ID, user ID, confirmation ID, items snapshot, total, status, timestamp, expiry)

The overlay uses the existing SQLite schema. On placement, created_at becomes the placement timestamp. Time-derived state transitions are applied when orders are read (including SSE polling), using conditional updates so cancellation cannot be overwritten. Historical records with no explicit placement timestamp use their existing timestamp. Terminal states stay terminal.

## Confirmation sequence

```mermaid
sequenceDiagram
  participant C as Customer
  participant G as Genie
  participant M as MCP
  participant D as Database
  C->>G: Preview my order
  G->>M: preview_order
  M->>D: Validate cart / create pending snapshot
  M-->>G: ID, subtotal, delivery, total, expiry
  G-->>C: Show preview, ask for confirmation
  C->>G: Confirm order TG-...
  G->>M: place_order(confirmation_id)
  M->>D: Validate owner, expiry, state, cart, prices, constraints
  alt Additional confirmation required
    M-->>G: High-value request
    G-->>C: Confirm high value order TG-...
    C->>G: Explicit high-value confirmation
    G->>M: place_order(ID, high_value_confirmed=true)
  end
  M->>D: Set PLACED / clear cart
  M-->>G: Real order ID
  G-->>C: Confirm actual success
```

## Streaming and observability

FastAPI exposes conventional JSON chat for evaluation and a POST SSE chat endpoint for the web UI. A request-scoped ContextVar records actual invocation counts, tool status and model token usage if provided. The SSE stream includes start, tool and final events; conversational responses use actual LM Studio streaming deltas. Structured data is rendered on the client. Order SSE uses authenticated fetch and emits new snapshot states as time progresses. No tokens are placed in URLs. An interrupted mutation is not automatically retried; the user should verify cart/order state first.

The official evaluation runner loads the provided intents, uses isolated evaluation users and checks constraints against the source catalog plus persisted state. It returns explicit FAIL or REVIEW when conditions are not verified. It tracks model/API usage separately from compute cost.

## Limitations / production considerations

This is a demo, not a real commerce provider. Distance and lifecycle are model estimates, not real delivery GPS. The city-center fallback is labelled; no geocoding is attempted. Group orders are not implemented. Voice depends on browser capabilities and permissions; Hinglish support needs live model testing. Preference recommendations currently use the saved profile and time-of-day, not learned past-order preferences. Database concurrency is suitable for a local demo; production would need transactional idempotency, migrations, rate limiting, secure secret management, deployment configuration and a proper background worker / queue. Remote deployment remains unverified. Local MCP Inspector connectivity and JWT bearer authentication were tested successfully. Production deployment and external service integration remain future improvements.
