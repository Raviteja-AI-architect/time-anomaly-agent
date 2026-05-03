"""FastAPI dependencies for the HITL Dashboard API.

Provides:
  - get_current_user: decodes Bearer JWT → CurrentUser
  - require_role: role-gate factory used in endpoint dependencies
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import jwt as pyjwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.config.settings import settings

_bearer = HTTPBearer()


@dataclass
class CurrentUser:
    user_id: str
    tenant_id: str
    role: str


async def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
) -> CurrentUser:
    """Decode and validate the Bearer JWT; raise 401 on any error."""
    try:
        payload = pyjwt.decode(
            creds.credentials,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        return CurrentUser(
            user_id=payload["sub"],
            tenant_id=payload["tenant_id"],
            role=payload["role"],
        )
    except pyjwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {exc}") from exc


def require_role(*roles: str) -> Callable[..., Awaitable[CurrentUser]]:
    """Return a FastAPI dependency that enforces the given roles."""

    async def _check(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return user

    return _check
