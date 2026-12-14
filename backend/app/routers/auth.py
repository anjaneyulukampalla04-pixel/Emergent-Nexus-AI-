"""
Authentication & Enterprise SSO Router — Phase 4.

Endpoints:
  POST /api/v1/auth/register      — Register user account (hashed password)
  POST /api/v1/auth/login         — Issue signed JWT access token
  GET  /api/v1/auth/me            — Return authenticated user profile
  GET  /api/v1/auth/sso/providers — Enterprise OIDC / SAML configuration status
  GET  /api/v1/auth/sso/oidc/start — Begin OIDC code + PKCE login
"""

import logging
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode, urlparse

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import (
    UserModel,
    SSOLoginTicketModel,
    OIDCIdentityModel,
    WorkspaceInvitationModel,
    WorkspaceMemberModel,
)
from app.schemas import (
    AuthTokenResponse,
    AcceptWorkspaceInvitationRequest,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    SSOCodeExchangeRequest,
)
from app.security.audit import record_audit_event
from app.security.auth import (
    create_access_token,
    ensure_default_workspace,
    get_current_user,
    hash_password,
    verify_password,
)
from app.security.oidc import OIDCError, authorization_url, exchange_and_validate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    payload: UserRegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Register a least-privilege reader; elevated roles require admin provisioning or an invite."""
    if not settings.ALLOW_SELF_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration is disabled. Use a workspace invitation or contact your administrator.",
        )
    existing = db.query(UserModel).filter(UserModel.email == payload.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = UserModel(
        email=payload.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="reader",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Ensure default workspace exists and add membership
    ensure_default_workspace(db)
    db.add(WorkspaceMemberModel(
        workspace_id="default",
        user_id=user.id,
        role="reader",
    ))
    db.commit()

    record_audit_event(
        db,
        action="user.register",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        user_email=user.email,
        details={"role": user.role},
        ip_address=request.client.host if request.client else None,
    )

    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return AuthTokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.post("/accept-invite", response_model=AuthTokenResponse)
def accept_workspace_invitation(
    payload: AcceptWorkspaceInvitationRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Create an account from a one-time invitation and join its workspace."""
    token_hash = hashlib.sha256(payload.token.encode("utf-8")).hexdigest()
    invitation = (
        db.query(WorkspaceInvitationModel)
        .filter(WorkspaceInvitationModel.token_hash == token_hash)
        .with_for_update()
        .first()
    )
    if not invitation or invitation.accepted_at is not None:
        raise HTTPException(status_code=400, detail="Invitation is invalid or has already been used.")

    now = datetime.now(timezone.utc)
    expires_at = invitation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise HTTPException(status_code=400, detail="Invitation has expired. Ask a workspace administrator to send a new one.")

    existing_user = db.query(UserModel).filter(UserModel.email == invitation.email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Sign in and ask the workspace administrator to add it.",
        )

    user = UserModel(
        email=invitation.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="reader",
    )
    db.add(user)
    db.flush()
    db.add(WorkspaceMemberModel(
        workspace_id=invitation.workspace_id,
        user_id=user.id,
        role=invitation.role,
        invited_by=invitation.invited_by,
    ))
    invitation.accepted_at = now
    db.commit()
    db.refresh(user)

    ensure_default_workspace(db)
    record_audit_event(
        db,
        action="workspace.invitation.accept",
        resource_type="workspace_invitation",
        resource_id=invitation.id,
        workspace_id=invitation.workspace_id,
        user_id=user.id,
        user_email=user.email,
        details={"role": invitation.role},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()

    access_token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return AuthTokenResponse(access_token=access_token, user=UserResponse.model_validate(user))


@router.post("/login", response_model=AuthTokenResponse)
def login_user(
    payload: UserLoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Authenticate credentials and issue a signed JWT access token."""
    email = payload.email.strip().lower()
    user = db.query(UserModel).filter(UserModel.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled.",
        )

    record_audit_event(
        db,
        action="user.login",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        user_email=user.email,
        ip_address=request.client.host if request.client else None,
    )

    token = create_access_token(user_id=user.id, email=user.email, role=user.role)
    return AuthTokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/me", response_model=UserResponse)
def get_me(user: UserModel = Depends(get_current_user)):
    """Return the currently authenticated user."""
    return user


@router.get("/sso/providers")
def get_sso_providers():
    """Report which supported enterprise identity integrations are ready to use."""
    providers = []
    # Only providers intentionally enabled for the current product are listed here.
    # Microsoft and generic OIDC hooks remain dormant in code.
    for provider in ("google",):
        config = _oidc_provider_config(provider)
        ready = bool(config and all(config.get(key) for key in ("issuer_url", "client_id", "client_secret", "redirect_uri")))
        name = {"google": "Google"}[provider]
        providers.append({
            "type": provider,
            "name": f"{name} sign-in",
            "configured": ready,
            "issuer_url": config.get("issuer_url") if config else None,
            "login_url": f"/api/v1/auth/sso/{provider}/start" if ready else None,
        })
    return {
        "require_auth": settings.REQUIRE_AUTH,
        "providers": providers + [{
            "type": "saml", "name": "Enterprise SAML 2.0",
            "configured": bool(settings.SSO_SAML_METADATA_URL),
            "metadata_url": settings.SSO_SAML_METADATA_URL,
        }],
    }


_OIDC_STATE_COOKIE = "aether_oidc_state"


def _oidc_provider_config(provider: str) -> Optional[dict[str, str]]:
    if provider == "google":
        return {
            "issuer_url": "https://accounts.google.com",
            "client_id": settings.SSO_GOOGLE_CLIENT_ID or "",
            "client_secret": settings.SSO_GOOGLE_CLIENT_SECRET or "",
            "redirect_uri": settings.SSO_GOOGLE_REDIRECT_URI or "",
            "scopes": "openid email profile",
        }
    if provider == "microsoft":
        tenant = (settings.SSO_MICROSOFT_TENANT or "common").strip()
        if not re.fullmatch(r"(?:common|organizations|consumers|[A-Za-z0-9.-]{1,128})", tenant) or ".." in tenant:
            return None
        return {
            "issuer_url": f"https://login.microsoftonline.com/{tenant}/v2.0",
            "client_id": settings.SSO_MICROSOFT_CLIENT_ID or "",
            "client_secret": settings.SSO_MICROSOFT_CLIENT_SECRET or "",
            "redirect_uri": settings.SSO_MICROSOFT_REDIRECT_URI or "",
            "scopes": settings.SSO_MICROSOFT_SCOPES or "openid email profile",
        }
    if provider == "oidc":
        return {
            "issuer_url": settings.SSO_OIDC_ISSUER_URL or "",
            "client_id": settings.SSO_OIDC_CLIENT_ID or "",
            "client_secret": settings.SSO_OIDC_CLIENT_SECRET or "",
            "redirect_uri": settings.SSO_OIDC_REDIRECT_URI or "",
            "scopes": settings.SSO_OIDC_SCOPES or "openid email profile",
        }
    return None


def _oidc_is_ready(provider: str) -> bool:
    config = _oidc_provider_config(provider)
    return bool(config and all(config.get(key) for key in ("issuer_url", "client_id", "client_secret", "redirect_uri")))


def _oidc_cookie(provider: str) -> str:
    return _OIDC_STATE_COOKIE if provider == "oidc" else f"aether_oidc_{provider}_state"


def _safe_return_to(value: str) -> str:
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/enterprise"
    return value


def _prepare_oidc_flow(provider: str, return_to: str, flow: str = "login", user_id: str | None = None):
    config = _oidc_provider_config(provider)
    if not config:
        raise HTTPException(status_code=404, detail="Unknown sign-in provider.")
    if not _oidc_is_ready(provider):
        raise HTTPException(status_code=503, detail="Enterprise OIDC sign-in is not fully configured.")
    redirect_uri = config["redirect_uri"]
    parsed = urlparse(redirect_uri)
    if (
        not parsed.netloc or parsed.username or parsed.password or parsed.fragment or parsed.query
        or parsed.scheme not in ({"https"} if settings.ENVIRONMENT == "production" else {"https", "http"})
    ):
        raise HTTPException(status_code=503, detail="OIDC redirect URI must be an absolute HTTPS URL in production.")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    state_token = jwt.encode({
        "state": state, "nonce": nonce, "verifier": verifier, "provider": provider,
        "flow": flow, "user_id": user_id, "return_to": _safe_return_to(return_to),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=10),
    }, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    try:
        destination = authorization_url(
            state, nonce, verifier, redirect_uri, issuer_url=config["issuer_url"],
            client_id=config["client_id"], scopes=config["scopes"],
        )
    except Exception as exc:
        logger.warning("Unable to start OIDC sign-in (%s)", type(exc).__name__)
        raise HTTPException(status_code=502, detail="Could not reach the configured identity provider.") from exc
    return config, destination, state_token


def _set_oidc_state_cookie(response: RedirectResponse | JSONResponse, provider: str, state_token: str) -> None:
    response.set_cookie(
        _oidc_cookie(provider), state_token, max_age=600, httponly=True,
        secure=settings.ENVIRONMENT == "production", samesite="lax",
        path=f"/api/v1/auth/sso/{provider}",
    )


@router.get("/sso/{provider}/start")
def start_oidc_login(provider: str, return_to: str = Query("/enterprise")):
    """Begin a provider-neutral OIDC authorization-code flow with PKCE and signed state."""
    _, destination, state_token = _prepare_oidc_flow(provider, return_to)
    response = RedirectResponse(destination, status_code=302)
    _set_oidc_state_cookie(response, provider, state_token)
    return response


@router.post("/sso/{provider}/link/start")
def start_oidc_identity_link(
    provider: str,
    return_to: str = Query("/enterprise"),
    user: UserModel = Depends(get_current_user),
):
    """Start linking an OIDC identity from an authenticated Aether account."""
    _, destination, state_token = _prepare_oidc_flow(provider, return_to, "link", user.id)
    response = JSONResponse({"authorization_url": destination})
    _set_oidc_state_cookie(response, provider, state_token)
    return response


@router.get("/sso/{provider}/callback")
def complete_oidc_login(
    provider: str,
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    """Validate provider login, then redirect with a short-lived one-time exchange code."""
    cookie_name = _oidc_cookie(provider)
    cookie_value = request.cookies.get(cookie_name, "")
    response = RedirectResponse(
        f"{settings.FRONTEND_BASE_URL.rstrip('/')}/auth/callback#" + urlencode({"error": "sso_login_failed"}),
        status_code=302,
    )
    response.delete_cookie(cookie_name, path=f"/api/v1/auth/sso/{provider}")
    try:
        config = _oidc_provider_config(provider)
        if not config or not _oidc_is_ready(provider) or not code or error:
            raise OIDCError("Provider login did not complete.")
        state_claims = jwt.decode(cookie_value, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        if state_claims.get("provider") != provider or not hmac.compare_digest(str(state_claims.get("state", "")), state):
            raise OIDCError("Login state validation failed.")
        claims = exchange_and_validate(
            code,
            str(state_claims["verifier"]),
            str(state_claims["nonce"]),
            config["redirect_uri"], issuer_url=config["issuer_url"],
            client_id=config["client_id"], client_secret=config["client_secret"],
            require_verified_email=provider != "microsoft",
        )
        email = str(claims.get("email") or "").strip().lower()
        email_verified = claims.get("email_verified") is True
        subject = str(claims["sub"])
        identity = db.query(OIDCIdentityModel).filter_by(provider=provider, subject=subject).first()
        flow = state_claims.get("flow", "login")
        if flow == "link":
            user = db.query(UserModel).filter(
                UserModel.id == state_claims.get("user_id"), UserModel.is_active.is_(True)
            ).first()
            if not user:
                raise OIDCError("The Aether account used to start identity linking is unavailable.")
            if identity and identity.user_id != user.id:
                raise OIDCError("Identity is already linked to a different Aether account.")
            if not identity:
                identity = OIDCIdentityModel(
                    provider=provider, subject=subject, user_id=user.id, email=email if email_verified else user.email
                )
                db.add(identity)
            elif email_verified:
                identity.email = email
        else:
            user = db.query(UserModel).filter(UserModel.id == identity.user_id).first() if identity else None
            if user and email_verified and identity.email != email:
                identity.email = email
            if not user:
                if not email_verified or not email:
                    raise OIDCError("Sign in to Aether first, then link this provider from your account settings.")
                user = db.query(UserModel).filter(UserModel.email == email).first()
            if not user or not user.is_active:
                raise OIDCError("Account has not been provisioned for this application.")
            if not identity:
                legacy_owner = db.query(UserModel).filter(UserModel.sso_subject == subject).first() if provider == "oidc" else None
                if legacy_owner and legacy_owner.id != user.id:
                    raise OIDCError("Identity is already linked to a different account.")
                identity = OIDCIdentityModel(provider=provider, subject=subject, user_id=user.id, email=email)
                db.add(identity)
        if provider == "oidc":
            if user.sso_subject and user.sso_subject != subject:
                raise OIDCError("Identity is already linked to a different account.")
            user.sso_subject = subject
        raw_code = secrets.token_urlsafe(32)
        ticket_now = datetime.now(timezone.utc)
        db.query(SSOLoginTicketModel).filter(
            SSOLoginTicketModel.expires_at < ticket_now - timedelta(days=1)
        ).delete(synchronize_session=False)
        ticket = SSOLoginTicketModel(
            code_hash=hashlib.sha256(raw_code.encode("utf-8")).hexdigest(),
            user_id=user.id,
            expires_at=ticket_now + timedelta(minutes=2),
        )
        db.add(ticket)
        db.commit()
        if flow == "link":
            record_audit_event(
                db, action="user.sso_identity_linked", resource_type="user", resource_id=user.id,
                user_id=user.id, user_email=user.email, details={"provider": provider},
                ip_address=request.client.host if request.client else None,
            )
        response = RedirectResponse(
            f"{settings.FRONTEND_BASE_URL.rstrip('/')}/auth/callback#" + urlencode({
                "code": raw_code,
                "return_to": _safe_return_to(str(state_claims.get("return_to", "/enterprise"))),
            }),
            status_code=302,
        )
        response.delete_cookie(cookie_name, path=f"/api/v1/auth/sso/{provider}")
        return response
    except Exception as exc:
        db.rollback()
        logger.warning("OIDC callback rejected (%s)", type(exc).__name__)
        return response


@router.post("/sso/exchange", response_model=AuthTokenResponse)
def exchange_oidc_login_code(payload: SSOCodeExchangeRequest, request: Request, db: Session = Depends(get_db)):
    """Consume a short-lived OIDC login ticket once and issue the platform JWT."""
    digest = hashlib.sha256(payload.code.encode("utf-8")).hexdigest()
    ticket = db.query(SSOLoginTicketModel).filter(SSOLoginTicketModel.code_hash == digest).first()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not ticket or ticket.consumed_at is not None or ticket.expires_at <= now:
        raise HTTPException(status_code=400, detail="SSO exchange code is invalid, expired, or already used.")
    from sqlalchemy import update
    claimed = db.execute(
        update(SSOLoginTicketModel)
        .where(SSOLoginTicketModel.id == ticket.id, SSOLoginTicketModel.consumed_at.is_(None), SSOLoginTicketModel.expires_at > now)
        .values(consumed_at=now)
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=400, detail="SSO exchange code is invalid, expired, or already used.")
    user = db.query(UserModel).filter(UserModel.id == ticket.user_id, UserModel.is_active.is_(True)).first()
    if not user:
        db.rollback()
        raise HTTPException(status_code=401, detail="Account is no longer active.")
    db.commit()
    record_audit_event(
        db,
        action="user.sso_login",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        user_email=user.email,
        details={"provider": "oidc"},
        ip_address=request.client.host if request.client else None,
    )
    return AuthTokenResponse(access_token=create_access_token(user_id=user.id, email=user.email, role=user.role), user=UserResponse.model_validate(user))
