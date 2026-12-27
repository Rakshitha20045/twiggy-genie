# Twiggy Genie

Twiggy Genie is a food ordering demo with a commerce API, an authenticated MCP server, and a web chat. Orders and delivery status are simulated.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn server:app --port 8765
```

Open [Genie](http://127.0.0.1:8765/), create an account, and choose your city, diet, allergens, and budget. Set `GROQ_API_KEY` in the local `.env` and restart to enable chat. Menus, the cart, checkout, and MCP also work without Groq.

The app reads 120 restaurants and 3,000 dishes from the supplied JSON files and keeps user state in SQLite. Set coordinates at signup through the API for address-specific estimates. When coordinates are omitted, ETA uses the city centre.

## Connect an MCP client

Create a fresh evaluator account and retrieve its bearer token.

```powershell
$profile = @{diet="veg"; allergens=@("peanut"); city="Bengaluru"; budget=500} | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8765/api/eval/token -ContentType application/json -Body $profile
```

In MCP Inspector, select Streamable HTTP, enter `http://127.0.0.1:8765/mcp`, and add an `Authorization` header with value `Bearer <token>` using `$session.token`. Sign-in tokens from the web API work at the same endpoint.

The tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. After preview, show the items and total to the user. Once they approve, send `confirmation_id` and `confirm: true`. If the service asks for a second confirmation above ₹2,000, show the amount again and send `confirm_high: true` only after the second approval. Cancellation is available through the ACCEPTED stage.

## Verification and evaluation

```powershell
.\.venv\Scripts\python.exe tests/smoke.py
.\.venv\Scripts\python.exe evals.py
```

The official MCP Python client passed the smoke test for all eight tools, including rejected anonymous access, cross-user confirmation, stale previews, replay, and the high-value second approval.

A 25-case endpoint run completed without a configured Groq key. It made zero model calls and provides no evidence about agent quality or constraint handling. With chat enabled, the eval script writes per-case evidence, task outcomes, observed violations, average tool calls, and latency to `eval-results.json`. Supply `--input-price` and `--output-price` in USD per million tokens for estimated cost. Qualitative checks are marked for manual review.

## Deploy

Build with `docker build -t twiggy-genie .`. Run behind HTTPS and mount a persistent volume at `/state`. Set `MCP_HOSTS` to your public host and `MCP_ORIGINS` to any browser MCP origin you allow. Keep evaluator token issuance enabled for judging. Set `ENABLE_EVAL_TOKENS=0` after judging if the deployment remains public. Rotate API keys that have been shared and keep the replacement in your deployment’s secrets store.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the request and confirmation flows.
