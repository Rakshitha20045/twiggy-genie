# Twiggy Genie delivery plan

1. Seed the commerce service from the supplied catalog. Keep identity, cart edits, availability, and checkout validation in the server.
2. Expose the eight tools over authenticated Streamable HTTP and verify them with the official MCP client.
3. Build the Genie chat and cart. Let the model propose and edit a cart. Handle approval in the application, show the exact amount and items, and require a second approval above ₹2,000.
4. Run the supplied intents, record actual outcomes and costs, and document setup, deployment, and the architecture.
5. Layer in preference memory, live tracking, Hinglish, browser voice where supported, group ordering, and suggestions. Prioritize a reliable ordering flow and clear error states.
