"""Path-token authentication.

Clients call ``/hook/<token>[/<route>]``. Putting the secret in the URL mirrors
how Discord webhooks themselves work, so any client that can only change the
target URL (e.g. ``python-discord-webhook``) works unchanged.
"""

from __future__ import annotations

import hmac
import secrets
from typing import Mapping


def check_token(presented: str | None, tokens: Mapping[str, str]) -> str | None:
    """Return the *name* of the matching token, or ``None``.

    Every configured token is compared in constant time (no early exit) so
    response timing does not reveal which/whether a prefix matched.
    """
    if not presented:
        return None
    presented_b = presented.encode()
    matched: str | None = None
    for name, tok in tokens.items():
        if hmac.compare_digest(presented_b, tok.encode()):
            matched = name
    return matched


def new_token(nbytes: int = 32) -> str:
    """URL-safe random token suitable for ``[auth.tokens]``."""
    return secrets.token_urlsafe(nbytes)
