# Twiggy Genie

Twiggy Genie is a simulated food-ordering service for AccioJob India AI Open. Browse the catalog on the website, order in natural language with Genie, or connect an external AI assistant over MCP. Checkout and delivery tracking are simulated.

[Live website](https://twiggy-vercel-live.vercel.app/) · [Open the user handbook (PDF)](docs/USER_HANDBOOK.pdf) · [Architecture](ARCHITECTURE.md) · [Feature evidence](docs/evidence/README.md)

![Genie showing a cart update and order preview](docs/evidence/screenshots/genie-preview-and-traces.png)

## Features

- Browse 120 restaurants and 3,000 dishes across six cities. Filter by cuisine, price, rating, spice, or estimated delivery time. Delivery pins must be within 35 km of the selected city centre.
- Manage an account, delivery pin, diet, allergens, and default budget. The server applies dietary, availability, and budget rules to the cart and checkout. Catalog allergen labels cannot establish cross-contact safety.
- Ask Genie to find dishes, adjust quantities, or prepare an order preview. The browser shows streamed replies and tool activity. Past orders and the time of day can inform recommendations.
- Review and explicitly approve each order. Totals above ₹2,000 require a second approval. Track or cancel simulated orders from **My orders**.
- Use voice input in a browser with speech recognition. Review and submit the transcript before Genie acts. Automated voice checks passed with a virtual capture device. Physical microphone ordering remains unverified.

## Run locally

Use Python 3.10 or later. In PowerShell, from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m uvicorn server:app --port 8765
```

Open [Twiggy Genie](http://127.0.0.1:8765/) and create an account. Set `GROQ_API_KEY` in the ignored `.env` file and restart the server to enable live model calls. Catalog browsing, cart controls, checkout, and MCP work without an LLM key.

| Setting | Purpose |
| --- | --- |
| `GENIE_PROVIDER` | `groq` by default |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq secret and tool-capable model |
| `OPENROUTER_API_KEY`, `OPENROUTER_MODEL` | Required if you explicitly select `openrouter` |
| `DATABASE_URL` | PostgreSQL connection string for hosted persistence. Store it as a secret. |
| `TWIGGY_DB` | SQLite file path. Defaults to `twiggy.db` locally |
| `ENABLE_EVAL_TOKENS` | Set to `1` during judging and `0` when public token issuance is unnecessary |
| `MCP_HOSTS`, `MCP_ORIGINS` | Comma-separated public hosts and browser origins |

## Connect an MCP client

Use **Streamable HTTP** with `http://127.0.0.1:8765/mcp` for a local server. Add an `Authorization` header with value `Bearer <token>`. Authorized testers can obtain a disposable per-user token through `POST /api/eval/token`. Keep tokens private.

```powershell
$env:TWIGGY_URL = "http://127.0.0.1:8765"
$profile = @{city="Bengaluru";diet="veg";allergens=@("peanut");budget=500} | ConvertTo-Json
$session = Invoke-RestMethod -Method Post -Uri "$env:TWIGGY_URL/api/eval/token" -ContentType "application/json" -Body $profile
```

The eight tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`. Show the preview before passing its confirmation ID with `confirm: true`. If the server requires another approval above ₹2,000, collect it explicitly before sending `confirm_high: true`.

## Tests

Run these checks from the repository root. Start the server before running the browser, smoke, or Inspector scripts.

```powershell
$env:TWIGGY_URL = "http://127.0.0.1:8765"
foreach ($test in "regression","catalog_delivery","meal_time","eval_regression","hidden_readiness","smoke","inspector") {
    .\.venv\Scripts\python.exe "tests/$test.py"
    if ($LASTEXITCODE -ne 0) { throw "$test failed" }
}
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe tests/browser.py
.\.venv\Scripts\python.exe tests/browser_voice.py
```

Inspector requires Node.js and npx. Browser tests use Microsoft Edge. Run `tests/browser_live.py` and `tests/live_high_checkout.py` with a configured live provider.

## Evaluation & Results

The [final live evaluation](docs/evidence/evaluation/evaluation.json) ran 25 seed intents plus one multi-turn supplement. The supplement passed. [Per-scenario results](docs/evidence/evaluation/evaluation.jsonl)

| Metric | Result |
| --- | ---: |
| Passed / attempted | 24 / 26 (92.31%) |
| Task failures / provider errors | 0 / 0 |
| Fixture blocks | 2 |
| Recorded constraint violations | 0 |
| Scenarios with reported model usage | 12 |
| Mean tool calls | 1.08 |
| Mean latency | 0.56 s |
| Estimated token cost | $0.00374 |

The two fixture blocks were safely refused. The requested paneer biryani had no eligible match in Pune, and Spice House 7 was absent from the Bengaluru catalog.

| Verification run | Passed | Failed | Scope |
| --- | ---: | ---: | --- |
| Final verification | 11/11 | 0 | Regression, browser, MCP, live streaming and preference memory, and live high-value checkout |
| Clean-install verification | 9/9 | 0 | Regression, browser, and MCP scripts |

The readiness audit passed **50/50**, and MCP Inspector verified all eight tools. [Feature evidence](docs/evidence/README.md)

## Deployment

The [Vercel website](https://twiggy-vercel-live.vercel.app/) forwards API requests to the [Render backend](https://twiggy-genie-rpk6.onrender.com/). The deployed site passed evaluator token issuance, Genie preview, explicit checkout, and live tracking through Delivered. The public Streamable HTTP endpoint passed all eight MCP smoke checks, including authentication, cart isolation, stale confirmation rejection, replay protection, and high-value approval. [Public MCP endpoint](https://twiggy-genie-rpk6.onrender.com/mcp) The free-tier setup uses Vercel for the static site, Render for the Docker API and MCP server, and Neon for PostgreSQL. Local development defaults to SQLite.

1. Provision a Neon Free project. Store the TLS-enabled pooled connection string in Render as DATABASE_URL.
2. Create a Render Free web service using the repository Dockerfile or the included Render Blueprint. Set GROQ_API_KEY in Render's environment settings. Configure MCP_HOSTS with the Render hostname and MCP_ORIGINS with the browser MCP origins you want to allow. MCP clients connect directly to the backend's /mcp endpoint.
3. Run the staging command below with the real Render HTTPS origin and a new directory outside the repository. Deploy that directory with the Vercel CLI. The generated rewrite forwards /api requests to Render while the browser stays on the Vercel origin.

```powershell
python deployment/stage_vercel_frontend.py https://twiggy-genie-rpk6.onrender.com ../twiggy-vercel
Set-Location ../twiggy-vercel
npx.cmd --yes vercel deploy --prod
```

Render Free can sleep after 15 minutes of inactivity, and a cold start can take about a minute. Allow the backend to wake before starting a demo. PostgreSQL retains accounts, carts and orders across backend restarts. The public service starts with an empty account database and uses the original catalog files.

After deployment, confirm the website and /api/eval/token work through the frontend. Run the MCP smoke and Inspector checks with TWIGGY_URL set to the Render HTTPS origin.
