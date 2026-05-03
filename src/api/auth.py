"""FastAPI router: POST /api/v1/auth/login.

Issues a signed JWT for a dashboard user identified by email + password +
tenant_slug. Uses the admin DB session (bypasses RLS) for the lookup so that
the login endpoint does not itself require a tenant context.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

import jwt as pyjwt
from fastapi import APIRouter, HTTPException
from passlib.context import CryptContext
from pydantic import BaseModel
from sqlalchemy import text

from src.config.settings import settings
from src.db.session import get_admin_session

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_pwd = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

_GET_TENANT = text("SELECT id FROM tenants WHERE slug = :slug")
_GET_USER = text(
    """
    SELECT id, hashed_password, role, is_active
    FROM dashboard_users
    WHERE email = :email AND tenant_id = :tid
    """
)


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_slug: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    tenant_id: str


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest) -> TokenResponse:
    """Authenticate a dashboard user and return a signed JWT."""
    async with get_admin_session() as session:
        tenant_result = await session.execute(_GET_TENANT, {"slug": body.tenant_slug})
        tenant_row = tenant_result.fetchone()
        if tenant_row is None:
            raise HTTPException(status_code=401, detail="Invalid credentials")

        tenant_id: UUID = tenant_row[0]

        user_result = await session.execute(
            _GET_USER, {"email": body.email, "tid": str(tenant_id)}
        )
        user_row = user_result.fetchone()

    if user_row is None or not user_row.is_active:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not _pwd.verify(body.password, user_row.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    payload = {
        "sub": str(user_row.id),
        "tenant_id": str(tenant_id),
        "role": user_row.role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES),
    }
    token = pyjwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)

    return TokenResponse(access_token=token, role=user_row.role, tenant_id=str(tenant_id))
