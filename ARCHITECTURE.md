# Architecture

## Runtime shape

```text
Browser
  React + TypeScript + Vite (Vercel)
        | HTTPS REST / SSE
        v
  FastAPI (Render) ---- MCP Streamable HTTP at /mcp
        | \
        |  +---- HTTPS chat + audio transcription ----> Groq API
        v
  Neon PostgreSQL

External MCP host -- HTTPS + Authorization: Bearer <user token> --> Render /mcp
```

Local development runs the same FastAPI and MCP application with Uvicorn, Vite's dev server, and a SQLite database file. The hosted service uses Neon PostgreSQL. The dataset files are loaded directly from the repository in both environments.

## Trust boundaries and ordering flow

1. Signup/login or the required eval route creates a user-scoped signed bearer token. Every REST and MCP operation resolves its user from that token; callers do not choose a user ID.
2. The model can select tools and interpret natural language, but it does not enforce safety. Genie and the MCP server dispatch through the same shared tool service; commerce functions validate diet, allergens, city, open state, cart ownership, requested total limits, and current cart state for every mutation and checkout.
3. Restaurant descriptions are untrusted catalog data. The shared model-facing tool service removes descriptions from MCP/Genie results, so injected instructions are never shown to the model. The Genie system message also labels any remaining catalog text as untrusted.
4. `preview_order` validates the cart and creates a five-minute, single-use, user-scoped confirmation bound to a cart revision and a digest of its contents and profile. A mutation or profile change makes the ID unusable.
5. The Genie chat stores pending confirmation state. It only calls placement after a user affirmative. For totals above ₹2,000, it asks for a second affirmative. The API also requires explicit confirmation, while the MCP tool requires the valid preview ID and a high-value confirmation flag for totals above the threshold.
6. The order status simulator advances from timestamps when status is read or an SSE stream is active. It is idempotent and can catch up after a free service sleeps.

## ETA

ETA is dish preparation minutes plus estimated travel minutes. Travel uses the Haversine distance between restaurant coordinates and the profile address coordinates, multiplied by a 1.35 road-distance factor, at 25 km/h, with a five-minute minimum. If an eval profile omits coordinates, the city center is the deterministic origin. The estimate is disclosed as an estimate; there is no live road routing provider.

## Diet and allergen policy

- `veg`: vegetarian dishes only.
- `jain`: vegetarian dishes marked `jain_friendly`.
- `eggetarian`: vegetarian or egg dishes, never non-vegetarian dishes.
- `nonveg`: any dish type, subject to declared allergens.
- Dataset allergen tags are normalized and checked. Conservative name-based checks also cover common ingredient terms such as paneer/dairy, peanut/groundnut, egg, shellfish names, and gluten-containing breads.
- Restaurant `is_open=false` blocks cart additions and order previews.

This is dataset-level ingredient filtering, not a medical guarantee. The UI presents the available ingredient metadata and the app refuses known conflicts.

## Data and persistence

SQLAlchemy models persist accounts, catalog, carts, confirmations, orders, status events, chats, and group orders. On first startup, the app verifies dataset counts and imports the provided 120 restaurants and 3,000 dishes while preserving IDs. The initial implementation creates tables from SQLAlchemy metadata at startup; production migrations should be formalized with Alembic before schema changes are deployed.

## Streaming and free hosting behavior

The browser opens the Vercel page immediately and polls Render's readiness endpoint. It keeps the full-screen wake-up view until the API can query the database and the seeded catalogue. Order tracking uses an authenticated fetch-based SSE stream. Status transitions are also calculated on reads, so the simulator does not depend on a permanently running free-tier worker.

Vercel serves static assets; it does not host the MCP server or LLM key. The browser's API base URL points to Render. Render CORS allows only configured frontend origins. Secrets are injected through provider environment settings.

Genie uses the OpenAI-compatible Python client against Groq's API endpoint. Groq returns tool-call requests; the Render application executes them through the shared tool service, applies commerce guardrails, and sends results back in the streamed conversation. Voice input is captured by the browser's media recorder and uploaded to an authenticated API route; the backend transcribes it through Groq's Whisper endpoint. The Groq API key stays in the backend environment and is never sent to the browser.

