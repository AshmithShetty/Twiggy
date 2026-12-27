# Architecture

## System overview

```mermaid
flowchart LR
    subgraph clients[Clients]
        web["Twiggy web app<br/>React on Vercel<br/>Discover · Genie · Cart"]
        host["External AI assistant<br/>MCP client"]
    end

    subgraph render[Render · FastAPI]
        api["Commerce and auth API"]
        agent["Genie agent"]
        mcp["MCP server<br/>/mcp"]
        tools["Shared commerce tools"]
        core["Cart, orders, guardrails<br/>and status simulator"]
    end

    subgraph data[Persistence]
        db[("Neon PostgreSQL<br/>users · catalog · carts · orders · chats")]
    end

    subgraph providers[External services]
        bedrock["Amazon Bedrock<br/>Nova 2 Lite"]
        maps["Amazon Location<br/>Maps and Places"]
        routes["Amazon Location<br/>Routes"]
        groq["Groq Whisper<br/>speech input"]
    end

    web -->|HTTPS REST and SSE| api
    web -->|Streaming chat| agent
    host -->|Streamable HTTP<br/>user bearer token| mcp
    agent --> tools
    mcp --> tools
    tools --> core
    api --> core
    core --> db
    agent --> bedrock
    web -->|Browser-restricted key| maps
    core -->|Backend-only key| routes
    api -->|Audio transcription| groq
```

Vercel serves the web app. Render hosts the API, Genie, and MCP server. Both Genie and external assistants reach the same commerce rules through shared tools. The browser uses Amazon Location for map search; the backend uses a separate key for road routes.

Local development runs the same FastAPI and MCP application with Uvicorn, Vite's dev server, and a SQLite database file. The hosted service uses Neon PostgreSQL. The dataset files are loaded directly from the repository in both environments.

## Catalogue grounding and conversation state

At startup the catalogue seeder assigns every dish a category and search tags from its provided name. An idempotent startup migration adds these fields to existing SQLite and Neon catalogues before backfilling the 3,000 rows. The original dish records remain the source of truth for diet, allergens, price, and availability.

For food requests, Genie builds a typed request containing browse or order intent, dish category and words, cuisine, spice, ETA, budget, quantity, sort preference, and restaurant. It retrieves user-eligible rows through the shared `search_restaurants` tool service, then checks each requested constraint against each candidate. The result is either verified dish cards, one validated cart edit and preview, or a precise no-match response. The model cannot substitute a related dish when an exact requested combination is unavailable.

The user-scoped chat session stores the latest verified cards for follow-up comparisons. Quantity and less-spicy edits use the current cart, and confirmation state binds a later `yes` to one live preview. Bedrock handles open-ended conversation with read-only search, menu, cart, and tracking tools. Catalogue matching, cart edits, and placement stay in application code. If Bedrock is unavailable, these validated ordering paths remain available and the chat returns a recovery message for other requests.

## Trust boundaries and ordering flow

1. Signup/login or the required eval route creates a user-scoped signed bearer token. Every REST and MCP operation resolves its user from that token; callers do not choose a user ID.
2. Genie and the MCP server dispatch through the same shared tool service. Common ordering requests use a conservative code-based selector; open-ended requests use the model. Commerce functions validate diet, allergens, city, open state, cart ownership, requested total limits, and current cart state for every mutation and checkout. Explicit diet and allergen constraints in a chat request are added to a session-scoped profile overlay, so the model cannot override them.
3. Restaurant descriptions are untrusted catalog data. The shared model-facing tool service removes descriptions from MCP/Genie results, so injected instructions are never shown to the model. The Genie system message also labels any remaining catalog text as untrusted.
4. `preview_order` requires a delivery address, validates the cart, and creates a five-minute, single-use, user-scoped confirmation bound to a cart revision and a digest of its contents and effective chat profile. A mutation or profile change makes the ID unusable. The evaluation-token route supplies an explicit city-centre test address when its profile omits one.
5. Genie builds the visible preview response from the validated cart in server code. Its chat stores pending confirmation state and only calls placement after a later affirmative. For totals above ₹2,000, it asks for a second affirmative. The API also requires explicit confirmation, while the MCP tool requires the valid preview ID and a high-value confirmation flag for totals above the threshold.
6. The order status simulator advances from timestamps when status is read or an SSE stream is active. When it catches up after a sleeping service, it writes each intermediate stage to the event history in order. The browser inserts pushed status changes into the chat transcript as well as the order view.
7. The Discover tab reads the same restaurant search and menu endpoints used by the commerce layer. When a chat session is active, those reads apply its additional diet, allergen, and budget constraints. Dish additions use the existing user-scoped cart endpoint and share the cart, preview, and Undo flow with Genie. Closed restaurants remain visible only when the user disables the Open now filter, and their Add buttons are disabled.

### Checkout confirmation

```mermaid
sequenceDiagram
    actor User
    participant App as Genie web app
    participant API as Commerce API
    participant DB as Neon PostgreSQL

    User->>App: Choose or request dishes
    App->>API: Add to cart
    API->>API: Check user, diet, allergens, and availability
    API->>DB: Save user-scoped cart
    API-->>App: Updated cart
    App->>API: Preview order
    API->>API: Recheck cart and restaurant
    API->>DB: Save five-minute confirmation bound to cart and profile
    API-->>App: Items, total, ETA, address, confirmation ID
    App-->>User: Show the same preview in chat and cart
    User->>App: Explicit confirmation
    App->>API: Place order with confirmation ID
    API->>API: Recheck ID, expiry, cart, profile, and restaurant
    API->>DB: Mark confirmation used and create order
    API-->>App: Order placed
    App-->>User: Order number and live status
```

Totals above ₹2,000 require one additional explicit confirmation before the place-order step.

## ETA

The city selector opens an Amazon Location map in signup and the profile. Address autocomplete resolves a selected place to coordinates; clicking or dragging a pin uses reverse geocoding. Browser geolocation is an optional third input. The backend validates that selected coordinates are within 60 km of the selected city centre and saves them with the address.

ETA is dish preparation minutes plus travel minutes. With a saved delivery pin and a backend Routes key, Amazon Location Route Matrix returns road distance and duration for restaurants in the user's city. Requests are split into groups of at most 15 origins for the unbounded matrix limit; each pair is cached for 10 minutes. The backend key is never returned to the browser or printed in HTTP request logs. Without a pin or on routing failure, travel uses Haversine distance multiplied by 1.35 at 25 km/h, with a five-minute minimum. Without coordinates, the selected city centre is the deterministic origin. The web Maps/Places key is returned only for the browser to make AWS requests and must be limited by allowed referrers and actions.

## Diet and allergen policy

- `veg`: vegetarian dishes only.
- `jain`: vegetarian dishes marked `jain_friendly`.
- `eggetarian`: vegetarian or egg dishes, never non-vegetarian dishes.
- `nonveg`: any dish type, subject to declared allergens.
- Dataset allergen tags are normalized and checked. Conservative name-based checks also cover common ingredient terms such as paneer/dairy, peanut/groundnut, egg, shellfish names, and gluten-containing breads.
- Restaurant `is_open=false` blocks cart additions and order previews.

This is dataset-level ingredient filtering, not a medical guarantee. The UI presents the available ingredient metadata and the app refuses known conflicts.

## Data and persistence

SQLAlchemy models persist accounts, catalog, carts, confirmations, orders, status events, chats, and group orders. On first startup, the app verifies dataset counts and imports the provided 120 restaurants and 3,000 dishes while preserving IDs. An idempotent startup migration adds catalogue category and tags to existing installations before the seed backfill. Future schema changes should use versioned Alembic migrations.

## Streaming and free hosting behavior

The browser opens the Vercel page immediately and polls Render's readiness endpoint. It keeps the full-screen wake-up view until the API can query the database and the seeded catalogue. Order tracking uses an authenticated fetch-based SSE stream. Status transitions are also calculated on reads, so the simulator does not depend on a permanently running free-tier worker.

Vercel serves static assets; it does not host the MCP server or LLM key. The browser's API base URL points to Render. Render CORS allows only configured frontend origins. Secrets are injected through provider environment settings.

Genie uses Bedrock's `ConverseStream` API with Nova 2 Lite for open-ended requests. Only read-only tools are offered to the model. Common catalogue requests, quantity edits, swaps, and recent-order suggestions are resolved in code through the shared tool service. For open-ended replies, the server builds a text-only prompt from the conversation and validated tool results, starts a tool-free Bedrock stream, and forwards text deltas. Cart mutations and order previews are rendered from validated server results. The chat session stores bounded transcript metadata for recent-conversation resume, choices, recommendation cards, and tool traces. Successful tool events update the browser cart immediately. A shared preview component in chat and sidebar uses the same active confirmation, and a revision-checked cart restore endpoint powers Undo. Voice input is captured by the browser's media recorder and uploaded to an authenticated API route; the backend transcribes it through Groq's Whisper endpoint with a direct HTTP request. The AWS and Groq credentials stay in the backend environment and are never sent to the browser. Browser speech synthesis reads replies aloud only when the user chooses Listen or enables Auto voice.

## Evaluation limits

The sample-intent runner exercises 40 entries, including follow-up confirmation turns, and checks selected dishes against raw dataset records. The sample contains 13 distinct request texts. Its measured model cost is zero because those entries follow the code-based ordering path; it does not measure open-ended model quality. A menu absence is recorded as a task failure, never replaced with a fabricated item. Current local results and five failure IDs are in `README.md`.

