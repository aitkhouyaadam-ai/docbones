"""Credentials for Vercel AI Gateway.

On a Vercel deployment no API key is needed: each request carries a short-lived OIDC token
in the ``x-vercel-oidc-token`` header, which app.py records here. Locally, set
``AI_GATEWAY_API_KEY`` (or ``VERCEL_OIDC_TOKEN`` from ``vercel env pull``).
"""

from __future__ import annotations

import os

GATEWAY_URL = "https://ai-gateway.vercel.sh/v1"
_request_token: str = ""


def remember_request_token(token: str | None) -> None:
    """Record the OIDC token of the current request (tokens rotate within the hour)."""
    global _request_token
    if token:
        _request_token = token


def gateway_key() -> str:
    """The best available AI Gateway credential, or an empty string."""
    return (
        os.environ.get("AI_GATEWAY_API_KEY")
        or _request_token
        or os.environ.get("VERCEL_OIDC_TOKEN", "")
    )


def gateway_available() -> bool:
    """True when running on Vercel or when a gateway credential is configured."""
    return bool(os.environ.get("VERCEL") or gateway_key())
