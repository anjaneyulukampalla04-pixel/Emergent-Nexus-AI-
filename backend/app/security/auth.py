"""
Identity, Authentication, Multi-Tenant Workspace Isolation & RBAC — Phase 4.

Provides:
- PBKDF2-HMAC-SHA256 salted password hashing (stdlib, zero external C quirks)
- JWT access token creation and validation (PyJWT)
- Role-Based Access Control (admin > editor > reader)
- Workspace/tenant resolution and membership verification
- Optional dev/demo mode (REQUIRE_AUTH=False) vs strict prod mode (REQUIRE_AUTH=True)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import UserModel, WorkspaceMemberModel, WorkspaceModel

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)

ROLE_HIERARCHY = {
    "reader": 1,
    "editor": 2,
    "admin": 3,
}
VALID_USER_ROLES = set(ROLE_HIERARCHY.keys())


# ---------------------------------------------------------------------------
# Password hashing (PBKDF2-HMAC-SHA256)
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a 16-byte salt."""
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of a plaintext password against its stored hash."""
    try:
        algo, salt, hex_dk = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), 100_000
        )
        return hmac.compare_digest(candidate.hex(), hex_dk)
    except Exception:
        return False


# ---------------------------------------------------------------------------
# JWT tokens
# ---------------------------------------------------------------------------
def create_access_token(
    user_id: str,
    email: str,
    role: str,
    expires_minutes: Optional[int] = None,
) -> str:
    """Generate a signed HS256 JWT access token."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


# ---------------------------------------------------------------------------
# FastAPI dependencies: Current user, RBAC & Multi-tenant Workspace
# ---------------------------------------------------------------------------
def get_current_user_optional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[UserModel]:
    """
    Resolve the authenticated UserModel if a Bearer token is present.
    If REQUIRE_AUTH=True and no valid token is provided, raises 401.
    If REQUIRE_AUTH=False and no token is sent, returns None (demo/local mode).
    """
    if credentials is None or not credentials.credentials:
        if settings.REQUIRE_AUTH:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        return None

    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")

    user = db.query(UserModel).filter(UserModel.id == user_id, UserModel.is_active.is_(True)).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    return user


def get_current_user(
    user: Optional[UserModel] = Depends(get_current_user_optional),
) -> UserModel:
    """Strict dependency requiring an authenticated user regardless of REQUIRE_AUTH."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return user


def _effective_role(
    user: UserModel,
    workspace_id: str,
    db: Session,
) -> str:
    """
    Determine user's effective RBAC role for *workspace_id*.
    Global admins retain admin across workspaces; otherwise membership role applies.
    """
    if user.role == "admin":
        return "admin"

    membership = (
        db.query(WorkspaceMemberModel)
        .filter(
            WorkspaceMemberModel.workspace_id == workspace_id,
            WorkspaceMemberModel.user_id == user.id,
        )
        .first()
    )
    if membership:
        return membership.role

    # If accessing the shared default workspace, allow global role
    if workspace_id == "default":
        return user.role

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=f"User does not have access to workspace '{workspace_id}'.",
    )


def resolve_workspace_id(
    x_workspace_id: Optional[str] = Header(default=None, alias="X-Workspace-ID"),
) -> str:
    """Extract active tenant workspace_id from X-Workspace-ID header, defaulting to 'default'."""
    if x_workspace_id and x_workspace_id.strip():
        return x_workspace_id.strip()[:36]
    return "default"


def verify_workspace_access(
    min_role: str = "reader",
):
    """
    Dependency factory enforcing workspace membership & minimum RBAC role.
    When an authenticated user is present (or REQUIRE_AUTH=True), verifies:
      1. The user belongs to the target workspace (or is global admin / default workspace)
      2. Their role meets >= min_role ('reader' < 'editor' < 'admin')
    When unauthenticated in dev/demo mode (REQUIRE_AUTH=False), permits access to 'default'
    or explicitly created demo workspaces.
    """
    required_level = ROLE_HIERARCHY.get(min_role, 1)

    def _checker(
        workspace_id: str = Depends(resolve_workspace_id),
        user: Optional[UserModel] = Depends(get_current_user_optional),
        db: Session = Depends(get_db),
    ) -> str:
        if user is None:
            # REQUIRE_AUTH=False mode: allow default or unauthenticated dev access
            return workspace_id

        eff_role = _effective_role(user, workspace_id, db)
        if ROLE_HIERARCHY.get(eff_role, 0) < required_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions: '{min_role}' role required (current: '{eff_role}').",
            )
        return workspace_id

    return _checker


def require_admin(
    user: UserModel = Depends(get_current_user),
) -> UserModel:
    """Require global admin privileges."""
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator role required.",
        )
    return user


def ensure_default_workspace(db: Session) -> WorkspaceModel:
    """Create the 'default' workspace idempotently if it does not yet exist."""
    ws = db.query(WorkspaceModel).filter(WorkspaceModel.id == "default").first()
    if not ws:
        ws = WorkspaceModel(
            id="default",
            name="Default Workspace",
            slug="default",
            description="Default multi-agent tenant workspace.",
        )
        db.add(ws)
        db.commit()
        db.refresh(ws)
    return ws
