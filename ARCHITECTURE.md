# Architecture

The browser serves the chat, menu, cart, and order views from FastAPI. Genie calls Groq and dispatches model tool calls through the same FastMCP tool registry available to external assistants at `/mcp`. Both entry points use the commerce service and share its profile and availability checks.

## Checkout

Genie can search, edit, and preview the cart. The browser handles an explicit yes or an approval button and calls the checkout endpoint directly. The model receives a preview summary without the confirmation ID and has no placement tool in chat.

External MCP clients receive the ID and must collect approval before calling placement. The ID belongs to one user and one exact cart snapshot. Each cart edit invalidates outstanding previews. Placement checks expiration, availability, diet and allergens again, and consumes the preview and cart in one database transaction. For totals above ₹2,000, the first approval records that a second is required and returns without placing anything.

## Catalog and delivery

Restaurant descriptions stay out of model and client tool results. Structured fields drive filtering. The ETA uses great-circle distance, an assumed travel speed of 18 km/h, five minutes of handling, and the dish prep time. Order status derives from elapsed time and the browser subscribes to changes through server-sent events.

## State and scope

SQLite is intended for a single deployment with a persistent volume. Passwords use salted PBKDF2 and each session token grants access to one account. The demo collects no payment. Browser speech support varies. Group ordering and live weather suggestions remain outside the current implementation.
