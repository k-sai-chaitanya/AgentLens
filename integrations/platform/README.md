# Platform integration

`agentlens.agent.json` is the registration payload for the AgentLens agent in the Maruti Suzuki
Agentic AI Platform: identity, category, hue, what it makes, the systems it works with, and the
read-only permission set it requests.

The field names are readable on purpose. The reference prototype
(`Maruti Suzuki Agentic AI Platform v1.2 1.html`) stores the same data in compact agent objects
(`n`, `short`, `m`, `h`, `cat`, `makes`, `sys`, `perms`, `idle`); the platform onboarding schema has
not been confirmed, so the adapter that maps this file to it lives with the integration work, not in
the engine.

Rules:

- every permission is `read` except writing AgentLens's own evaluation records;
- the agent never writes to platform conversations, runs or traces;
- `entry` is the AgentLens workspace route, opened from the agent card.
