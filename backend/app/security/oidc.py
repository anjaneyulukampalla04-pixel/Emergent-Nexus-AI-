"""Small, provider-neutral OpenID Connect authorization-code + PKCE client."""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt

from app.config import settings


class OIDCError(ValueError):
    """Raised when an identity provider response cannot be trusted or used."""


def _safe_endpoint(value: Any) -> str:
    if not isinstance(value, str):
        raise OIDCError("Provider metadata is missing an endpoint.")
    parsed = urlparse(value)
    if parsed.scheme not in ({"https"} if settings.ENVIRONMENT == "production" else {"https", "http"}):
        raise OIDCError("Provider endpoints must use HTTPS in production.")
    if not parsed.netloc or parsed.username or parsed.password:
        raise OIDCError("Provider metadata contains an invalid endpoint.")
    return value


def _discovery(client: httpx.Client, issuer_url: str | None = None) -> dict[str, Any]:
    issuer = (issuer_url or settings.SSO_OIDC_ISSUER_URL or "").rstrip("/")
    if not issuer:
        raise OIDCError("OIDC is not configured.")
    issuer = _safe_endpoint(issuer)
    response = client.get(f"{issuer}/.well-known/openid-configuration")
    response.raise_for_status()
    metadata = response.json()
    metadata_issuer = str(metadata.get("issuer", "")).rstrip("/") if isinstance(metadata, dict) else ""
    issuer_matches = metadata_issuer == issuer
    # Tenant-independent Microsoft discovery uses an issuer template. The
    # signed token's concrete tenant issuer is verified after JWT validation.
    configured_segments, metadata_segments = issuer.split("/"), metadata_issuer.split("/")
    tenant_template_matches = (
        len(configured_segments) == len(metadata_segments)
        and any(part in {"common", "organizations", "consumers"} for part in configured_segments)
        and all(actual == expected or (expected == "{tenantid}" and actual in {"common", "organizations", "consumers"})
                for actual, expected in zip(configured_segments, metadata_segments))
    )
    if not isinstance(metadata, dict) or not (issuer_matches or tenant_template_matches):
        raise OIDCError("Provider discovery issuer does not match the configured issuer.")
    metadata["issuer"] = _safe_endpoint(metadata.get("issuer"))
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        metadata[key] = _safe_endpoint(metadata.get(key))
    if metadata.get("userinfo_endpoint"):
        metadata["userinfo_endpoint"] = _safe_endpoint(metadata["userinfo_endpoint"])
    return metadata


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def authorization_url(
    state: str, nonce: str, verifier: str, redirect_uri: str,
    *, issuer_url: str | None = None, client_id: str | None = None, scopes: str | None = None,
) -> str:
    client_id = client_id or settings.SSO_OIDC_CLIENT_ID
    if not client_id:
        raise OIDCError("OIDC client ID is not configured.")
    with httpx.Client(timeout=10.0, trust_env=False, follow_redirects=False) as client:
        metadata = _discovery(client, issuer_url)
    allowed_scopes = (scopes or settings.SSO_OIDC_SCOPES or "openid email profile").split()
    if "openid" not in allowed_scopes:
        allowed_scopes.insert(0, "openid")
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(dict.fromkeys(allowed_scopes)),
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    return f"{metadata['authorization_endpoint']}?{urlencode(params)}"


def exchange_and_validate(
    code: str, verifier: str, nonce: str, redirect_uri: str,
    *, issuer_url: str | None = None, client_id: str | None = None,
    client_secret: str | None = None, require_verified_email: bool = True,
) -> dict[str, Any]:
    client_id = client_id or settings.SSO_OIDC_CLIENT_ID
    client_secret = client_secret or settings.SSO_OIDC_CLIENT_SECRET
    if not client_id or not client_secret:
        raise OIDCError("OIDC client credentials are not configured.")
    with httpx.Client(timeout=10.0, trust_env=False, follow_redirects=False) as client:
        metadata = _discovery(client, issuer_url)
        methods = metadata.get("token_endpoint_auth_methods_supported", ["client_secret_basic"])
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": verifier,
        }
        if "client_secret_basic" in methods:
            response = client.post(
                metadata["token_endpoint"], data=form,
                auth=(client_id, client_secret),
            )
        elif "client_secret_post" in methods:
            response = client.post(
                metadata["token_endpoint"],
                data={**form, "client_id": client_id, "client_secret": client_secret},
            )
        else:
            raise OIDCError("Provider has no supported client-secret token authentication method.")
        response.raise_for_status()
        tokens = response.json()
        id_token = tokens.get("id_token")
        if not isinstance(id_token, str):
            raise OIDCError("Provider did not return an ID token.")

        header = jwt.get_unverified_header(id_token)
        alg = header.get("alg")
        supported = set(metadata.get("id_token_signing_alg_values_supported", ["RS256"]))
        if alg not in supported or alg not in {"RS256", "RS384", "RS512", "PS256", "ES256"}:
            raise OIDCError("Provider used an unsupported ID-token signature algorithm.")
        kid = header.get("kid")
        jwks_response = client.get(metadata["jwks_uri"])
        jwks_response.raise_for_status()
        jwks = jwks_response.json().get("keys", [])
        key_data = next((
            key for key in jwks
            if key.get("kid") == kid
            and key.get("use", "sig") == "sig"
            and key.get("alg") in (None, alg)
            and (not key.get("key_ops") or "verify" in key["key_ops"])
        ), None)
        if not key_data:
            raise OIDCError("No signing key matched the provider ID token.")
        key = jwt.PyJWK.from_dict(key_data, algorithm=alg).key
        claims = jwt.decode(
            id_token,
            key=key,
            algorithms=[alg],
            audience=client_id,
            issuer=None if "{tenantid}" in metadata["issuer"] else metadata["issuer"],
            options={"require": ["iss", "sub", "aud", "exp", "iat", "nonce"]},
        )
        if "{tenantid}" in metadata["issuer"]:
            tenant_id = claims.get("tid")
            if not isinstance(tenant_id, str) or not tenant_id:
                raise OIDCError("Microsoft identity token is missing its tenant ID.")
            expected_issuer = metadata["issuer"].replace("{tenantid}", tenant_id)
            if claims.get("iss") != expected_issuer:
                raise OIDCError("Microsoft token issuer does not match its signed tenant ID.")
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise OIDCError("ID-token nonce did not match the login request.")
        audience = claims.get("aud")
        if claims.get("azp") and claims["azp"] != client_id:
            raise OIDCError("ID token authorized-party claim is invalid.")
        if isinstance(audience, list) and len(audience) > 1 and claims.get("azp") != client_id:
            raise OIDCError("ID token authorized-party claim is invalid.")

        if not claims.get("email") and metadata.get("userinfo_endpoint") and tokens.get("access_token"):
            userinfo = client.get(
                metadata["userinfo_endpoint"],
                headers={"Authorization": f"Bearer {tokens['access_token']}"},
            )
            userinfo.raise_for_status()
            profile = userinfo.json()
            if profile.get("sub") != claims.get("sub"):
                raise OIDCError("UserInfo subject did not match the signed ID token.")
            claims.update(profile)
        if not isinstance(claims.get("sub"), str) or not claims["sub"]:
            raise OIDCError("Provider subject is invalid.")
        email = claims.get("email")
        if not isinstance(email, str) or not email:
            if require_verified_email:
                raise OIDCError("Provider must supply an email address verified by the identity provider.")
            claims["email"] = ""
        elif require_verified_email and claims.get("email_verified") is not True:
            raise OIDCError("Provider must supply an email address verified by the identity provider.")
        return claims
