---
name: attio-auth
description: Check Attio credential state, OAuth link TTL, and preflight before CRM lookups.
---

# Attio auth for agents

Before promising to search or update Attio, confirm credentials:

```bash
uvx attio auth status
```

- `authorized` — `ATTIO_API_KEY` is available (prefer loading via Infisical).
- `pending` — a non-expired OAuth authorization URL exists (`meta.auth.authorization_url` and `ttl_seconds`).
- `expired` — the last link expired; do not send the old URL to the user.

Regenerate (one command, includes fresh TTL):

```bash
uvx attio auth link
```

Requires `ATTIO_CLIENT_ID` and `ATTIO_OAUTH_REDIRECT_URI` in the environment. Use `uvx attio auth link --regenerate` to replace a still-valid link.

People search and other API commands run the same preflight and return `meta.auth` with the exact fix when unauthorized.