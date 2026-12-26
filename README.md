# Twiggy Genie

Twiggy Genie is a food-ordering web app, commerce API, and authenticated MCP server. The React frontend can be deployed on Vercel; FastAPI and the MCP Streamable HTTP endpoint can run on Render; PostgreSQL can be hosted on Neon. Local development uses SQLite, Python, and Node.js. No container setup is required or included.

## What is implemented

- Signup, login, food profile, city, address, allergens, diet, and default budget.
- Required `POST /api/eval/token` profile-to-bearer-token endpoint.
- Dataset-seeded restaurant and dish search, menus, ETA estimate, per-user cart, confirmation preview, orders, cancellation, and lifecycle simulator.
- MCP tools at `/mcp`, authenticated by the user's bearer token.
- Genie chat using Groq's OpenAI-compatible API with the Groq-hosted `openai/gpt-oss-20b` model, streaming tool calls, and server-side tool execution.
- Server-side checks for user isolation, diet, Jain-friendly dishes, declared and conservative name-derived allergens, restaurant state, explicit budget limits, one-time confirmations, and a second confirmation above ₹2,000.
- Streaming chat with a readable live tool trace, live cart, order status via SSE, authenticated Groq Whisper voice transcription, browser speech output, Hinglish instructions, group-order links, recent-order preference context, and time/weather suggestions.
- Large Vercel-side wake-up screen that waits for the Render API and seeded menu readiness endpoint.
- Eval runner for all 40 sample intents and focused commerce tests.

## Local setup on Windows (no containers)

Requirements: Python 3.12+ and Node.js 20+. PostgreSQL and Docker are not required for local development.

1. Copy the sample environment file if you do not already have a local `.env`:

   ```powershell
   Copy-Item .env.example .env
   ```

   The example is configured for a local SQLite database. In `.env`, set `APP_SECRET_KEY` to a long random value and add your Groq key as `GROQ_API_KEY` to use Genie chat. Keep `.env` private and never upload it. The default model is Groq's `openai/gpt-oss-20b`; `GROQ_BASE_URL` is preconfigured for Groq.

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
- Deployed endpoint: `https://<render-service>.onrender.com/mcp`
- Transport: Streamable HTTP
- Auth: bearer token returned by signup/login or `/api/eval/token`

For MCP Inspector, connect to the URL and provide the token as an Authorization bearer header. The tools include the required eight names plus `update_cart_item` and `remove_from_cart` for multi-turn edits. MCP invocation of `place_order` counts as caller consent for ordinary orders; an order above ₹2,000 still requires `high_value_confirmed=true`. Genie separately checks the actual user's affirmative response in its conversation state before it invokes placement.

## Hosted deployment

### 1. Neon

Create a PostgreSQL database and copy its pooled or direct connection string into Render's `DATABASE_URL` environment variable. Use the `postgresql+psycopg://` driver form. Keep this secret out of Git. Local development continues to use SQLite; only the hosted service needs this PostgreSQL URL.

### 2. Render API and MCP

Create a Render Blueprint from the repository using `render.yaml`, or create a Python web service from the repository root:

- Build command: `pip install -r backend/requirements.txt`
- Start command: `cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`
- Health check path: `/api/healthz`

Set `APP_ENV=production`, a unique `APP_SECRET_KEY`, the Neon `DATABASE_URL`, `GROQ_API_KEY`, and the remaining values below. Never reuse the sample secret or commit production secrets. `GROQ_TRANSCRIPTION_MODEL` defaults to `whisper-large-v3-turbo`; Render receives this default from `render.yaml`.

Voice input records audio in the browser after the user grants microphone permission, then posts it to the authenticated backend endpoint `/api/speech/transcribe`. The backend sends the audio to Groq and returns the transcript for the user to review before sending it to Genie. The API key remains on the backend; audio uploads are limited to 25 MB and are not retained by the app after the request. Microphone capture requires a secure context (HTTPS in production; localhost is secure for local development).

| Render setting | Value |
|---|---|
| `MCP_RESOURCE_URL` | `https://<render-service>.onrender.com/mcp` |
| `MCP_ISSUER_URL` | `https://<render-service>.onrender.com/auth` |
| `MCP_ALLOWED_HOSTS` | `<render-service>.onrender.com,<render-service>.onrender.com:*` |
| `FRONTEND_ORIGINS` | `https://<your-vercel-domain>.vercel.app` |
| `MCP_ALLOWED_ORIGINS` | `https://<your-vercel-domain>.vercel.app` |
| `GROQ_BASE_URL` | `https://api.groq.com/openai/v1` |
| `GROQ_MODEL` | `openai/gpt-oss-20b` |
| `EVAL_TOKEN_ENABLED` | `true` while competition evaluators need the test-token endpoint |

Replace both hostname placeholders with the actual deployment hostnames. The Neon URL must use the `postgresql+psycopg://` driver form.

Render's free web service can sleep after inactivity. The Vercel app actively checks `/api/healthz` and holds a full-screen “Waking Twiggy up” view until the backend and seeded dataset are ready. The first request may still take about a minute. Vercel cannot eliminate that backend cold start.

### 3. Vercel frontend

Import the public GitHub repository in Vercel and set the project root to `frontend`. Build with `npm run build`, output directory `dist`, and configure:

- `VITE_API_BASE_URL=https://<render-service>.onrender.com`

Add the deployed Vercel origin to Render's `FRONTEND_ORIGINS` and `MCP_ALLOWED_ORIGINS`. The frontend calls Render directly; the MCP URL remains on Render. `frontend/vercel.json` sends app routes to the SPA entry point.

## Uploading to GitHub

Before creating the first commit, confirm the local secrets file is ignored and not staged:

```powershell
Set-Location C:\Users\ashmi\Desktop\Twiggy
git check-ignore -v .env
git status --short
```

After creating an empty GitHub repository, initialize and push the project (replace the URL with your repository's HTTPS URL):

```powershell
git init
git add .
git status --short
git diff --cached --name-only
git commit -m "Prepare Twiggy Genie for deployment"
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
git push -u origin main
```

Review the staged file list before committing. It must not include `.env`, `.venv`, local database files, `node_modules`, or built output. `.env.example` is safe to upload because it contains placeholders and local defaults.

## Evaluation

After adding a working Groq API key to `.env`, start the local API and run at least 25 sample tasks (default: all 40):

```powershell
Set-Location backend
..\.venv\Scripts\python.exe scripts\evaluate_intents.py --base-url http://127.0.0.1:8000 --limit 40 --output eval-results.json
```

The runner reports task success, violations, average tool calls, average latency, and estimated USD cost when token rates are configured as `LLM_INPUT_USD_PER_1M` and `LLM_OUTPUT_USD_PER_1M`. The sample environment lists Groq's currently published GPT-OSS 20B rates as optional values; confirm current prices before using them. The runner does not report unknown costs as zero.

**Results:** not run against a configured LLM in this workspace because `.env` contains a placeholder Groq key. Run the command above after adding your key and replace this note with the resulting report before submission. No eval scores are fabricated.

## Tests

`backend/tests` covers core safety and order-confirmation rules. The evaluator exercises the sample intents through the API. For a live MCP protocol check, use MCP Inspector with a token from the test-token endpoint.

