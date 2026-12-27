# Twiggy Genie

Twiggy Genie is a food-ordering web app, commerce API, and authenticated MCP server. The React frontend is deployed on Vercel, FastAPI and MCP on Render, and PostgreSQL is hosted on Neon. Local development uses SQLite, Python, and Node.js. No container setup is required.

- Live frontend: https://twiggy-beta-gules.vercel.app
- Live API: https://twiggy-genie-api-r2az.onrender.com
- Live MCP endpoint: https://twiggy-genie-api-r2az.onrender.com/mcp

## Try the demo

Open the [live app](https://twiggy-beta-gules.vercel.app), select **Sign in**, and use one of these public accounts:

| Account | Email | Password | City | Profile |
|---|---|---|---|---|
| Demo 1 | `demo1@gmail.com` | `demo1` | Bengaluru | Vegetarian, peanut allergy, ₹1,000 budget |
| Demo 2 | `demo2@gmail.com` | `demo2` | Delhi | Jain, gluten allergy, ₹600 budget |
| Demo 3 | `demo3@gmail.com` | `demo3` | Mumbai | Non-vegetarian, no listed allergens, ₹1,200 budget |

These accounts are shared. See [Test login for the web app](#test-login-for-the-web-app) for account behavior and an isolated signup option.

## Feature status

| Requirement | Status | Evidence or condition |
|---|---|---|
| M1: auth and profile | Implemented | Signup, login, address, city, diet, allergens, budget, and user-owned data |
| M2: commerce API | Implemented | Dataset search, menus, guarded carts and orders, ETA, and status simulator |
| M3: remote MCP | Implemented | Authenticated `/mcp`, typed tools, and preview-bound order placement |
| M4: Genie agent | Implemented | Multi-turn edits, one-question clarification, verified cards, and explicit confirmation |
| M5: code guardrails | Implemented | Diet, allergen, budget, restaurant, and confirmation checks in commerce code |
| M6: evaluations | Implemented | 40 HTTP sample tasks and a 15-turn conversation review; measured results below |
| G1: streaming and trace | Implemented | SSE chat stages, text deltas for model replies, and visible tool calls |
| G2: preference memory | Implemented | Recent-order suggestions and user-scoped chat history |
| G3: live tracking | Implemented | Authenticated SSE status updates in orders and chat |
| Bonus: voice | Implemented with keys | Groq Whisper input requires `GROQ_API_KEY`; browser speech output requires browser support |
| Bonus: Hinglish | Partial | Bedrock is instructed to follow the user's language; verified catalogue replies currently use English templates |
| Bonus: group orders | Implemented | Shared links with participant additions |
| Bonus: time and weather | Implemented | Time-based suggestions and weather-backed suggestions when the weather service responds |

The status table describes code paths, not a guarantee that every deployed optional provider key is present. Food requests are checked against the available dataset; an unavailable exact dish is reported as unavailable.

## What is implemented

- Signup, login, food profile, city, address, allergens, diet, and default budget.
- City map and address picker at signup and in the profile: search an address, click or drag a pin, or use browser location. The selected latitude and longitude are saved with the delivery address. Evaluation users without an address receive a clearly marked city-centre test address.
- Required `POST /api/eval/token` profile-to-bearer-token endpoint.
- Dataset-seeded restaurant and dish search, menus, road-route ETA when Amazon Location Routes is configured, per-user cart, confirmation preview, orders, cancellation, and lifecycle simulator.
- MCP tools at `/mcp`, authenticated by the user's bearer token.
- Genie chat with code-checked selection for common ordering requests and Amazon Bedrock Nova 2 Lite for open-ended requests. Both paths execute the same server-side commerce tools.
- Separate Discover tab for browsing the provided dataset by dish, restaurant, cuisine, price, rating, ETA, spice, veg and Jain filters. Restaurant cards open menus; dish cards show price, ETA, spice and allergens and add to the shared cart. Search and menus honor the active chat's extra restrictions when a chat session is open.
- Server-side checks for user isolation, diet, Jain-friendly dishes, declared and conservative name-derived allergens, restaurant state, explicit budget limits, one-time confirmations, and a second confirmation above ₹2,000.
- Streaming chat with a readable live tool trace, live cart, SSE status updates in the order view and chat, authenticated Groq Whisper voice transcription, browser speech output, Hinglish instructions, group-order links, recent-order suggestions, and time/weather suggestions.
- Large Vercel-side wake-up screen that waits for the Render API and seeded menu readiness endpoint.
- Multi-turn eval runner for all 40 sample intents and focused commerce tests.

## Local setup on Windows (no containers)

Requirements: Python 3.12+ and Node.js 20+. PostgreSQL and Docker are not required for local development.

1. Copy the sample environment file if you do not already have a local `.env`:

   ```powershell
   Copy-Item .env.example .env
   ```

   The example is configured for a local SQLite database. In `.env`, set `APP_SECRET_KEY` to a long random value, add a Bedrock API key as `AWS_BEARER_TOKEN_BEDROCK` for open-ended Genie chat, and add a Groq key as `GROQ_API_KEY` for voice transcription. Set `AWS_LOCATION_WEB_API_KEY` and `AWS_LOCATION_ROUTES_API_KEY` when you have created the separate Location keys. Keep `.env` private and never upload it. The default chat model is `global.amazon.nova-2-lite-v1:0` through Bedrock from `us-east-2`. AWS IAM credentials or a role can be used instead of a Bedrock API key.

2. Install backend dependencies from the repository root:

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```

3. Start the API and MCP server in one PowerShell window:

   ```powershell
   Set-Location backend
   ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   On first startup, tables are created and the app seeds the dataset. Readiness is available at `http://127.0.0.1:8000/api/healthz`.

4. In another PowerShell window, install and start the frontend:

   ```powershell
   Set-Location frontend
   npm ci
   npm run dev
   ```

   Open `http://localhost:5173`. Vite proxies local `/api` requests to port 8000. The frontend begins with the wake-up screen and switches to signup/login when API readiness succeeds.

5. To run focused backend tests:

   ```powershell
   Set-Location backend
   ..\.venv\Scripts\python.exe -m pytest
   ```

The local database file is created automatically. The test suite creates an isolated in-memory SQLite database and does not need a local database service.

The signup and profile forms open an Amazon Location map after a city is selected when `AWS_LOCATION_WEB_API_KEY` is configured. Users can search an Indian address, click the map, drag the pin, or use browser location. The backend rejects a pin more than 60 km from the selected city centre. Users can still type an address when the web key is absent. If coordinates are unavailable, ETA uses the centre of the selected city and remains an estimate.

## Test login for the web app

The three permanent public demo accounts are listed at the top of this README. They are created automatically when the API starts with `DEMO_ACCOUNTS_ENABLED=true` (the default). Render connects to Neon before creating them. They are ordinary login accounts with hashed passwords, separate user IDs, and separate carts, chats, and orders. The demo addresses and map pins use the listed city centers.

Open the [live web app](https://twiggy-beta-gules.vercel.app), select **Sign in**, and enter any row's email and password. These credentials are intentionally public and short for judging; ordinary signup still requires a password of at least 10 characters. Anyone using the same demo account can see and change its cart, chat, orders, and profile. On API restart, the seeder restores each demo account's listed password and profile but keeps its user ID, cart, chat, and order history. If an email was already registered by a different, non-demo user, startup stops rather than taking over that account. Set `DEMO_ACCOUNTS_ENABLED=false` to disable automatic seeding.

For an isolated test, create a disposable account on the web app instead: select **Create account**, enter a unique email, a password of at least 10 characters, a city, diet, budget, and delivery address, then submit. Sign out and use **Sign in** with the same email and password. Email verification is not required. A map pin is optional; an address is required.

For a repeatable API-created test login, this PowerShell example creates a unique vegetarian account and verifies that the login endpoint accepts it. The printed email and password also work in the web sign-in form. Use a fresh account for each tester:

```powershell
$email = "twiggy-judge-$([guid]::NewGuid().ToString('N'))@example.com"
$password = 'TwiggyJudge2026!'
$profile = @{
  name = 'Twiggy Judge'
  email = $email
  password = $password
  city = 'Bengaluru'
  diet = 'veg'
  allergens = @('peanut')
  budget = 500
  address = 'Test address, Bengaluru'
} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'https://twiggy-genie-api-r2az.onrender.com/api/auth/signup' -ContentType 'application/json' -Body $profile | Out-Null
$login = Invoke-RestMethod -Method Post -Uri 'https://twiggy-genie-api-r2az.onrender.com/api/auth/login' -ContentType 'application/json' -Body (@{ email = $email; password = $password } | ConvertTo-Json)
"Email: $email"
"Password: $password"
"Login user: $($login.user.email)"
```

The separate evaluation-token endpoint below creates an account with a random, unrecoverable password. Its token is for API and MCP tests, not for signing in through the web form.

### Amazon Location keys

Create two API keys in Amazon Location Service in `us-east-2`:

1. `twiggy-web-location`: select Maps `GetTile` and Places `Autocomplete`, `Geocode`, `GetPlace`, `ReverseGeocode`, `SearchText`, and `Suggest`. Set allowed website referrers to `https://twiggy-beta-gules.vercel.app/*` and, for local development, `http://localhost:5173/*`. Put its value in `AWS_LOCATION_WEB_API_KEY`. This key is returned by `/api/location/config` to the browser, so its AWS allowed-referrer and action restrictions are required. It grants no Routes access.
2. `twiggy-backend-routes`: select only Routes `CalculateRoutes` and `CalculateRouteMatrix`. Do not apply a website-referrer restriction to this server-side key. Store its value in `AWS_LOCATION_ROUTES_API_KEY` on Render or in the ignored local `.env`. This key stays on the backend; do not place it in Vercel.

The backend sends one route-matrix request for restaurants in the user's city and caches each result for 10 minutes. It uses the route distance and duration to calculate menu and search ETAs and adds dish preparation time. If the key is absent, the user has no pin, or the routing service is unavailable, the existing straight-line distance estimate remains available. A route-matrix request is billed per origin-destination pair, so monitor usage in AWS.

## Test bearer token

The required evaluation endpoint creates a new isolated user for every request:

```powershell
$profile = @{
  diet = "veg"
  allergens = @("peanut")
  city = "Bengaluru"
  budget = 500
} | ConvertTo-Json

$result = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/eval/token" `
  -ContentType "application/json" -Body $profile
$result.token
```

Send that token as `Authorization: Bearer <token>` to the authenticated REST API or MCP endpoint. Dataset IDs are stable; for example, `get_menu` accepts `R001` and `add_to_cart` accepts `D0001`.

### MCP client

- Local endpoint: `http://localhost:8000/mcp`
- Deployed endpoint: `https://twiggy-genie-api-r2az.onrender.com/mcp`
- Transport: Streamable HTTP
- Auth: bearer token returned by signup/login or `/api/eval/token`

For MCP Inspector, connect to the URL and provide the token as an Authorization bearer header. The tools include the required eight names plus `update_cart_item` and `remove_from_cart` for multi-turn edits. MCP invocation of `place_order` counts as caller consent for ordinary orders; an order above ₹2,000 still requires `high_value_confirmed=true`. Genie separately checks the actual user's affirmative response in its conversation state before it invokes placement.

The local endpoint was checked with MCP Inspector CLI; the hosted endpoint was checked with an official MCP SDK client. To repeat the Inspector check against the hosted endpoint, use:

```powershell
$profile = @{ diet='veg'; allergens=@('peanut'); city='Bengaluru'; budget=500 } | ConvertTo-Json
$token = (Invoke-RestMethod -Method Post -Uri 'https://twiggy-genie-api-r2az.onrender.com/api/eval/token' -ContentType 'application/json' -Body $profile).token
npx.cmd --yes @modelcontextprotocol/inspector --cli https://twiggy-genie-api-r2az.onrender.com/mcp --transport http --method tools/list --header "Authorization: Bearer $token"
```

The CLI listed the required eight tools and the two cart-editing tools, then successfully called `view_cart` with structured output. The local test suite checks expired, reused, changed-cart, changed-profile, and other-user confirmation IDs.

## Hosted deployment

### 1. Neon

Create a PostgreSQL database and copy its pooled or direct connection string into Render's `DATABASE_URL` environment variable. Use the `postgresql+psycopg://` driver form. Keep this secret out of Git. Local development continues to use SQLite; only the hosted service needs this PostgreSQL URL.

### 2. Render API and MCP

Create a Render Blueprint from the repository using `render.yaml`, or create a Python web service from the repository root:

- Build command: `pip install -r backend/requirements.txt`
- Start command: `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`
- Health check path: `/api/healthz`

Set `APP_ENV=production`, a unique `APP_SECRET_KEY`, the Neon `DATABASE_URL`, `AWS_BEARER_TOKEN_BEDROCK` (or IAM credentials), `GROQ_API_KEY`, and the remaining values below. Never reuse the sample secret or commit production secrets. `GROQ_API_KEY` is used only for speech transcription. Render receives the default model IDs and region from `render.yaml`.

Voice input records audio in the browser after the user grants microphone permission, then posts it to the authenticated backend endpoint `/api/speech/transcribe`. The backend sends the audio to Groq and returns the transcript for the user to review before sending it to Genie. The API key remains on the backend; audio uploads are limited to 25 MB and are not retained by the app after the request. Microphone capture requires a secure context (HTTPS in production; localhost is secure for local development).

| Render setting | Value |
|---|---|
| `MCP_RESOURCE_URL` | `https://twiggy-genie-api-r2az.onrender.com/mcp` |
| `MCP_ISSUER_URL` | `https://twiggy-genie-api-r2az.onrender.com/auth` |
| `MCP_ALLOWED_HOSTS` | `twiggy-genie-api-r2az.onrender.com,twiggy-genie-api-r2az.onrender.com:*` |
| `FRONTEND_ORIGINS` | `https://twiggy-beta-gules.vercel.app` |
| `MCP_ALLOWED_ORIGINS` | `https://twiggy-beta-gules.vercel.app` |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` |
| `AWS_REGION` | `us-east-2` |
| `AWS_LOCATION_WEB_API_KEY` | Restricted browser Maps and Places key; enables the map and search |
| `AWS_LOCATION_ROUTES_API_KEY` | Backend-only Routes key; enables road-distance ETAs |
| `BEDROCK_MODEL_ID` | `global.amazon.nova-2-lite-v1:0` |
| `EVAL_TOKEN_ENABLED` | `true` while competition evaluators need the test-token endpoint |
| `DEMO_ACCOUNTS_ENABLED` | `true` to create and maintain the three public demo logins at API startup |

The Neon URL must use the `postgresql+psycopg://` driver form.

Create a Bedrock API key in the AWS console for `us-east-2` and place it in Render's `AWS_BEARER_TOKEN_BEDROCK` secret setting. For local development, put it in the ignored `.env` file. The backend loads that file into the AWS SDK environment; credentials never go to the browser. Nova 2 Lite supports the global inference profile from Ohio, but AWS may process global-profile requests in another region. If you need US-only processing, select the supported `us.amazon.nova-2-lite-v1:0` profile and verify its price and permissions. The app's MCP endpoint and commerce guardrails do not depend on the chat model.

Render's free web service can sleep after inactivity. The Vercel app actively checks `/api/healthz` and holds a full-screen “Waking Twiggy up” view until the backend and seeded dataset are ready. The first request may still take about a minute. Vercel cannot eliminate that backend cold start.

### 3. Vercel frontend

Import the public GitHub repository in Vercel and set the project root to `frontend`. Build with `npm run build`, output directory `dist`, and configure:

- `VITE_API_BASE_URL=https://twiggy-genie-api-r2az.onrender.com`

Add the deployed Vercel origin to Render's `FRONTEND_ORIGINS` and `MCP_ALLOWED_ORIGINS`. The frontend calls Render directly; the MCP URL remains on Render. `frontend/vercel.json` sends app routes to the SPA entry point.

## Uploading to GitHub

Before creating the first commit, confirm the local secrets file is ignored and not staged:

```powershell
Set-Location C:\Users\ashmi\Desktop\Twiggy
git check-ignore -v .env
git status --short
```

The public repository is https://github.com/AshmithShetty/Twiggy. Before pushing updates, review `git status --short` and `git diff --cached --name-only`. The staged list must not include `.env`, `.venv`, local database files, `node_modules`, or built output. `.env.example` contains placeholders and local defaults.

## Evaluation

Start the local API and run at least 25 sample tasks (default: all 40):

```powershell
Set-Location backend
$env:LLM_INPUT_USD_PER_1M = '0.30'
$env:LLM_OUTPUT_USD_PER_1M = '2.50'
..\.venv\Scripts\python.exe scripts\evaluate_intents.py --base-url http://127.0.0.1:8000 --limit 40 --output eval-results.json
```

The runner uses fresh users, calls the chat HTTP endpoint, sends `yes` after an order preview, sends a second `yes` for totals above ₹2,000, and checks the resulting dish IDs against the raw dataset. Latency includes token creation, chat turns, and cart reads. If no model call occurs, model cost is zero. Otherwise, set the provider-specific input and output rates to estimate cost; an unknown rate is reported as unknown.

**Measured local results, 27 December 2026:**

| Metric | Result |
|---|---:|
| Sample entries run | 40 |
| Distinct request texts | 13 |
| Task success | 34/40 (85%) |
| Constraint violations | 0 |
| Average tool calls | 2.10 |
| Average end-to-end latency | 176.93 ms |
| Estimated model cost for these 40 requests | $0.00 |

The sample requests used the validated catalogue path, so they made zero model calls. This is not a price estimate for open-ended Bedrock conversations. Six failed entries ask for unavailable combinations: paneer biryani is absent from Pune (5); the named Spice House 7 is absent from the dataset (6); chicken biryani is absent from the Delhi and Pune catalogues (15, 29); and no dessert priced below ₹150 exists in the Mumbai and Hyderabad catalogues (20, 34). The large paneer-biryani request mentions the extra confirmation but remains a task failure because no cart was built. The app asks for another choice instead of fabricating availability or silently swapping dishes. The earlier selector could return an unrelated dish for these requests. The full per-entry report is generated as `backend/eval-results.json`; it is ignored by Git to avoid committing evaluation users' traces.

Genie now parses common requests into a typed catalogue request, filters every candidate by category, dish words, city, diet, allergens, budget, spice, and ETA, and ranks only verified matches. Browse turns show up to three cards; order turns add the selected item through the same tool service used by MCP and show the server-generated preview. Recent recommendation IDs and facts live in the user-scoped chat session for follow-up comparisons. Bedrock receives read-only tools for open-ended conversation and cannot edit the cart or place an order. If Bedrock is unavailable, the validated catalogue and checkout flow still works.

## AI usage log

| Use | System | Role and boundary |
|---|---|---|
| Runtime open-ended chat | Amazon Bedrock Nova 2 Lite | Generates conversational replies and may call read-only tools. Application code validates catalogue matches and owns every cart edit and order confirmation. Requires backend Bedrock credentials. |
| Runtime speech input | Groq Whisper | Transcribes microphone audio sent through the authenticated backend endpoint. Requires `GROQ_API_KEY`; audio is not retained by the app after the request. |
| Runtime speech output | Browser speech synthesis | Reads chat replies only when the user selects Listen or enables Auto voice. This is browser functionality, not a server-side generative model. |

The supplied restaurant and dish dataset is the source for menu facts. No AI-generated dish, price, allergen, restaurant, or ETA is accepted as catalogue truth. The 40-sample evaluation recorded zero Bedrock model turns, so its model cost was zero; open-ended chat and transcription can incur provider charges. Add any other development AI tools used outside this repository to this log before submission.

## Tests

Genie shows up to three catalog-backed dish cards after a menu search, with price, ETA, spice, allergens, and an Add to cart action. Clarifying questions offer quick answer buttons. The chat and cart sidebar render the same active order preview, including quantities, total, address, ETA, expiry, and confirmation. Successful cart tools update the sidebar as their events arrive. Recent conversations can be reopened after a reload, including any still-valid preview. Cart edits offer a five-minute Undo; the server checks the cart revision and revalidates the old items against current diet, allergens, availability, and budget before restoring them. The browser displays progress stages and streams final Bedrock text as it arrives for responses that cannot mutate the cart. Speech playback starts off and is available through Listen or the optional Auto voice setting.

The preview and Undo endpoints are user-scoped. To run local verification, use `..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider` from `backend` and `npm run build` from `frontend`.

`backend/tests` covers core safety and order-confirmation rules. The evaluator exercises the sample intents through the API. For a live MCP protocol check, use MCP Inspector with a token from the test-token endpoint.

To check the configured Nova 2 Lite endpoint with one real tool-call request, run from `backend`:

```powershell
$env:RUN_BEDROCK_LIVE = '1'
..\.venv\Scripts\python.exe -m pytest tests/test_bedrock_live.py -q
```

This opt-in test uses Bedrock credentials from the backend environment and incurs one small model request. It passed against the `us-east-2` global Nova 2 Lite profile on 27 December 2026. The regular test suite skips it to avoid unexpected AWS calls.

