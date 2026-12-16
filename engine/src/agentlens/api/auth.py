"""Bearer-token authentication for `/v1`.

One token, compared in constant time. When `AGENTLENS_API_TOKEN` is unset the surface is open: that
is the local development mode the console and the test suite run in, and it keeps `dev.ps1` working
with no setup. Set the variable and every `/v1` route except `/v1/health` needs
`Authorization: Bearer <token>`.

`/v1/health` stays open because it is a report about the process (its version and whether the
database answered), not tenant data — a caller without the token should still be able to see that
the service is up.

`/api` is deliberately not covered. It is the prototype console's surface, served to a browser that
has no way to attach a header, and it is replaced by the Next.js workspace in Phase 9. Do not expose
`/api` outside a development machine.
"""

from __future__ import annotations

import os
import secrets

from fastapi import Header, HTTPException

ENV_API_TOKEN = "AGENTLENS_API_TOKEN"

_UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


def configured_token() -> str | None:
    """The token this process requires, or `None` when the surface is open (development)."""
    token = (os.environ.get(ENV_API_TOKEN) or "").strip()
    return token or None


def require_bearer(authorization: str | None = Header(default=None)) -> None:
    expected = configured_token()
    if expected is None:
        return
    scheme, _, presented = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not presented.strip():
        raise HTTPException(
            status_code=401, detail="a bearer token is required", headers=_UNAUTHORIZED
        )
    if not secrets.compare_digest(presented.strip(), expected):
        raise HTTPException(status_code=401, detail="invalid bearer token", headers=_UNAUTHORIZED)
