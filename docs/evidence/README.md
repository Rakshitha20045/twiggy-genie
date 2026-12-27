# Feature evidence

These captures use disposable accounts and an isolated database. Orders and tracking come from the running simulator. The recorded evidence was captured locally. [Live website](https://twiggy-vercel-live.vercel.app/)

| Evidence | Location |
| --- | --- |
| Account setup, profile editing, and discovery | [Recording](recordings/account-and-discovery.webm) · [Profile screenshot](screenshots/profile-edit.png) · [Menu screenshot](screenshots/restaurant-menu.png) |
| Genie ordering, tool traces, and cancellation | [Recording](recordings/genie-and-checkout.webm) · [Genie preview](screenshots/genie-preview-and-traces.png) |
| Quantity change and high-value checkout | [Recording](recordings/quantity-and-high-value.webm) · [Second approval](screenshots/high-value-approval.png) · [Checkout receipt](screenshots/checkout-success.png) |
| Order tracking | [Accepted status](screenshots/tracking.png) · [Cancelled status](screenshots/cancelled-order.png) |
| Dietary and budget rules, meal suggestions, and memory | [Allergen guard](screenshots/allergen-guard.png) · [Budget guard](screenshots/budget-guard.png) · [Meal suggestion](screenshots/meal-time.png) · [Preference memory](screenshots/preference-memory.png) |
| Native microphone recovery | [Recording](recordings/voice-recovery.webm) · [Screenshot](screenshots/voice-recovery.png) |
| Streamable HTTP MCP | [Inspector output](verification/mcp-inspector.txt) |
| Evaluations | [Live summary](evaluation/evaluation.json) · [Per-intent results](evaluation/evaluation.jsonl) · [Normal application run](evaluation/evaluation-application.json) · [Per-intent results](evaluation/evaluation-application.jsonl) |

The microphone recording shows a native Edge speech-service error and the application's recovery message. Automated voice checks separately verified transcript review, explicit submission, and approval using a virtual capture device.

[Open the user handbook](../USER_HANDBOOK.pdf).
