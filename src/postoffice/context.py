"""The caller and current repo of the tool call being handled.

The auth middleware in `server` resolves both once per HTTP request and binds
them to that request's ASGI scope. Tools read them back only through
current_caller() and current_repo(), which take them from the HTTP request
that carries the current tool call. A contextvar set in the middleware would
not do: in the SDK's stateful mode a tool runs in the session's task, which
keeps the contextvars of the session's first request.
"""

from dataclasses import dataclass, field

from mcp.server.lowlevel.server import request_ctx
from starlette.types import Scope

SCOPE_KEY = "postoffice.identity"


@dataclass(frozen=True)
class Identity:
    """Who is calling, from the request's token, and the checkout it works in.

    `token_hash` is the sha256 of the request's token, never the token, so a
    long-lived request can check the credential is still live. It is left out
    of the repr. `door` is the door of the listener that authenticated the
    request, which the box's stored door matched then. `repo_path` is the
    repo path header the request carried, as sent and unchecked, or None.
    """

    box_id: str
    repo_id: str | None
    token_hash: str = field(repr=False)
    door: str
    repo_path: str | None = None


def bind(scope: Scope, identity: Identity) -> Scope:
    """Return a copy of an HTTP request's scope carrying `identity`."""
    return {**scope, SCOPE_KEY: identity}


def _identity() -> Identity:
    """Return the identity bound to the HTTP request of the current tool call."""
    ctx = request_ctx.get(None)
    request = ctx.request if ctx is not None else None
    scope = getattr(request, "scope", None)
    identity = scope.get(SCOPE_KEY) if isinstance(scope, dict) else None
    if isinstance(identity, Identity):
        return identity
    raise RuntimeError("no authenticated request in this context")


def current_caller() -> str:
    """Return the caller's box id, from the token on the current request."""
    return _identity().box_id


def current_repo() -> str | None:
    """Return the caller's current repo id, or None when none matched."""
    return _identity().repo_id


def current_repo_path() -> str | None:
    """Return the repo path header the caller sent, or None when it sent none."""
    return _identity().repo_path
