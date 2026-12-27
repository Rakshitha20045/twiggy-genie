# Architecture

Twiggy Genie serves a browser interface, REST API, and authenticated Model Context Protocol (MCP) endpoint through FastAPI. The browser and MCP clients share the same commerce rules and SQLite state.

| Area | Location | Responsibility |
| --- | --- | --- |
| Web and protocol entry points | [server.py](server.py), [static/](static/) | Serve the UI, authenticate API users, expose eight MCP tools over Streamable HTTP, and stream chat and tracking events. |
| Commerce | [commerce.py](commerce.py), [delivery.py](delivery.py) | Store accounts, carts and orders, apply checkout rules, and validate delivery coordinates. |
| Genie | [agent.py](agent.py), [catalog_request.py](catalog_request.py), [intent.py](intent.py), [meal_time.py](meal_time.py) | Interpret requests, resolve catalog matches, invoke model tools, and suggest meals using local time. |
| Seed catalog | [data/](data/) | Keep the original restaurants, dishes, and sample intents. Restaurant descriptions stay out of tool responses. |
| Verification | [tests/](tests/), [evals.py](evals.py), [docs/evidence/](docs/evidence/README.md) | Exercise API, browser, and MCP behavior, and preserve evaluation results and feature captures. |

## Ordering and approvals

1. The browser opens a streamed Genie turn. Genie uses the catalog or calls a tool-capable model. The model can search, edit the cart, and request a preview.
2. The commerce layer verifies that the restaurant is open, the order is within budget, and items meet the user's dietary and allergen restrictions. An item replacement and its validation run in one transaction.
3. A preview binds an expiring, single-use confirmation ID to the user and cart snapshot. Cart and profile changes invalidate outstanding previews.
4. The browser submits checkout only after explicit approval. External MCP clients call the same placement tool with the confirmation ID. A total above ₹2,000 requires a separate second approval. Placement consumes the preview and clears the cart in one transaction.

Provider backoff retries inference requests only. Short waits honor the Retry-After header, and a shared cooldown suppresses calls during a longer quota window. Repeated identical cart edits within a model turn are suppressed. After an interrupted turn, the browser refreshes the cart before retrying. An unambiguous catalog order can return the committed cart and a fresh preview after a single model tool round.

## Delivery and tracking

The service accepts pins within 35 km of the selected city centre. Older out-of-area pins use a city-centre estimate and must be corrected before ordering. ETA combines dish preparation time, five minutes of handling, and great-circle travel at 18 km/h. Simulated order statuses advance with elapsed time, and the browser subscribes through server-sent events.

## Storage and deployment

SQLite is the local default. Set DATABASE_URL to use PostgreSQL for hosted profiles, carts, orders, previews, and session token digests. PostgreSQL locks the account row during cart and checkout writes so concurrent approvals cannot place the same order twice. Passwords use salted PBKDF2, and sessions expire after 24 hours. Sign-out revokes the session. Use HTTPS in production. The hosted backend keeps user state in PostgreSQL. Configure accepted MCP hostnames and origins for the deployment.

Orders and deliveries are simulated. The catalog does not establish cross-contact safety. Native speech recognition and live model availability depend on external services. See [README](README.md) for setup, environment variables, and measured evaluation results.
