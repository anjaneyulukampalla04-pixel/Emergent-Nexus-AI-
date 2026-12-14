"""Tests for provider-neutral OIDC login and one-time browser exchange codes."""

import json
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.models import OIDCIdentityModel, UserModel
from app.routers import auth as auth_router
from app.security import oidc


ISSUER = "https://identity.example.test/tenant"
CLIENT_ID = "aether-client"
CLIENT_SECRET = "aether-secret-for-tests"
REDIRECT_URI = "https://aether.example.test/api/v1/auth/sso/oidc/callback"


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


class FakeProviderClient:
    def __init__(self, metadata, jwks, token_response, userinfo=None):
        self.metadata = metadata
        self.jwks = jwks
        self.token_response = token_response
        self.userinfo = userinfo

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def get(self, url, **_kwargs):
        if url.endswith("/.well-known/openid-configuration"):
            return FakeResponse(self.metadata)
        if url == self.metadata["jwks_uri"]:
            return FakeResponse(self.jwks)
        if url == self.metadata.get("userinfo_endpoint"):
            return FakeResponse(self.userinfo or {})
        raise AssertionError(f"Unexpected provider URL: {url}")

    def post(self, url, **_kwargs):
        assert url == self.metadata["token_endpoint"]
        return FakeResponse(self.token_response)


@pytest.fixture
def provider_setup(monkeypatch):
    monkeypatch.setattr(settings, "SSO_OIDC_ISSUER_URL", ISSUER)
    monkeypatch.setattr(settings, "SSO_OIDC_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(settings, "SSO_OIDC_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setattr(settings, "SSO_OIDC_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setattr(settings, "SSO_OIDC_SCOPES", "openid email profile")
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk.update({"kid": "test-key", "use": "sig", "alg": "RS256"})
    metadata = {
        "issuer": ISSUER,
        "authorization_endpoint": f"{ISSUER}/authorize",
        "token_endpoint": f"{ISSUER}/token",
        "jwks_uri": f"{ISSUER}/jwks",
        "userinfo_endpoint": f"{ISSUER}/userinfo",
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }

    def install_provider(monkeypatch, *, nonce="expected-nonce", email_verified=True, issuer=ISSUER, email="sso-user@example.test"):
        now = datetime.now(timezone.utc)
        token = jwt.encode(
            {
                "iss": issuer,
                "sub": "subject-123",
                "aud": CLIENT_ID,
                "iat": now,
                "exp": now + timedelta(minutes=3),
                "nonce": nonce,
                "email": email,
                "email_verified": email_verified,
            },
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )
        client = FakeProviderClient(metadata, {"keys": [public_jwk]}, {"id_token": token, "access_token": "test-access"})
        monkeypatch.setattr(oidc.httpx, "Client", lambda **_kwargs: client)
        return token

    return metadata, install_provider


def test_oidc_code_exchange_validates_signature_issuer_and_nonce(monkeypatch, provider_setup):
    _, install_provider = provider_setup
    install_provider(monkeypatch)
    claims = oidc.exchange_and_validate("authorization-code", "pkce-verifier", "expected-nonce", REDIRECT_URI)
    assert claims["sub"] == "subject-123"
    assert claims["email"] == "sso-user@example.test"


def test_oidc_rejects_unverified_email_and_wrong_nonce(monkeypatch, provider_setup):
    _, install_provider = provider_setup
    install_provider(monkeypatch, email_verified=False)
    with pytest.raises(oidc.OIDCError, match="verified"):
        oidc.exchange_and_validate("code", "verifier", "expected-nonce", REDIRECT_URI)

    install_provider(monkeypatch, nonce="wrong-nonce")
    with pytest.raises(oidc.OIDCError, match="nonce"):
        oidc.exchange_and_validate("code", "verifier", "expected-nonce", REDIRECT_URI)

    install_provider(monkeypatch, issuer="https://attacker.example.test")
    with pytest.raises(jwt.InvalidIssuerError):
        oidc.exchange_and_validate("code", "verifier", "expected-nonce", REDIRECT_URI)


def test_microsoft_tenant_independent_issuer_is_bound_to_signed_tenant(monkeypatch):
    tenant_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    issuer_url = "https://login.microsoftonline.com/common/v2.0"
    issuer_template = "https://login.microsoftonline.com/{tenantid}/v2.0"
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    public_jwk.update({"kid": "tenant-key", "use": "sig", "alg": "RS256"})
    metadata = {
        "issuer": issuer_template,
        "authorization_endpoint": f"{issuer_url}/oauth2/v2.0/authorize",
        "token_endpoint": f"{issuer_url}/oauth2/v2.0/token",
        "jwks_uri": "https://login.microsoftonline.com/common/discovery/v2.0/keys",
        "token_endpoint_auth_methods_supported": ["client_secret_basic"],
        "id_token_signing_alg_values_supported": ["RS256"],
    }

    def signed_token(token_issuer):
        now = datetime.now(timezone.utc)
        return jwt.encode({
            "iss": token_issuer, "tid": tenant_id, "sub": "ms-subject", "aud": "ms-client",
            "iat": now, "exp": now + timedelta(minutes=3), "nonce": "ms-nonce",
            "email": "ms@example.test", "email_verified": True,
        }, private_key, algorithm="RS256", headers={"kid": "tenant-key"})

    class MicrosoftClient(FakeProviderClient):
        pass

    current_token = signed_token(issuer_template.replace("{tenantid}", tenant_id))
    client = MicrosoftClient(
        metadata, {"keys": [public_jwk]}, {"id_token": current_token, "access_token": "ms-access"}
    )
    monkeypatch.setattr(oidc.httpx, "Client", lambda **_kwargs: client)
    claims = oidc.exchange_and_validate(
        "code", "verifier", "ms-nonce", "https://aether.test/callback",
        issuer_url=issuer_url, client_id="ms-client", client_secret="ms-secret",
    )
    assert claims["tid"] == tenant_id

    current_token = signed_token("https://login.microsoftonline.com/attacker/v2.0")
    client.token_response["id_token"] = current_token
    with pytest.raises(oidc.OIDCError, match="tenant ID"):
        oidc.exchange_and_validate(
            "code", "verifier", "ms-nonce", "https://aether.test/callback",
            issuer_url=issuer_url, client_id="ms-client", client_secret="ms-secret",
        )


def test_oidc_browser_login_uses_pkce_and_one_time_code(client, db_session, monkeypatch, provider_setup):
    metadata, install_provider = provider_setup
    client.cookies.clear()
    monkeypatch.setattr(auth_router, "authorization_url", lambda state, nonce, verifier, redirect, **_kwargs: (
        f"{metadata['authorization_endpoint']}?state={state}&nonce={nonce}&code_challenge={oidc.pkce_challenge(verifier)}"
    ))
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "sso-user@example.test", "full_name": "SSO User", "password": "StrongPassword#123"},
    )
    assert registered.status_code == 201

    start = client.get("/api/v1/auth/sso/oidc/start?return_to=%2Forchestration", follow_redirects=False)
    assert start.status_code == 302
    start_params = parse_qs(urlparse(start.headers["location"]).query)
    assert len(start_params["code_challenge"][0]) == 43
    assert start_params["state"][0]

    _, install_provider = provider_setup
    install_provider(monkeypatch, nonce=start_params["nonce"][0])
    callback = client.get(
        "/api/v1/auth/sso/oidc/callback",
        params={"code": "authorization-code", "state": start_params["state"][0]},
        follow_redirects=False,
    )
    assert callback.status_code == 302
    fragment = urlparse(callback.headers["location"]).fragment
    callback_params = parse_qs(fragment)
    assert callback_params["return_to"] == ["/orchestration"]
    assert "aether_oidc_state" in callback.headers.get("set-cookie", "")

    exchanged = client.post("/api/v1/auth/sso/exchange", json={"code": callback_params["code"][0]})
    assert exchanged.status_code == 200, exchanged.text
    assert exchanged.json()["user"]["email"] == "sso-user@example.test"
    assert client.post("/api/v1/auth/sso/exchange", json={"code": callback_params["code"][0]}).status_code == 400
    db_user = db_session.query(UserModel).filter_by(email="sso-user@example.test").one()
    assert db_user.sso_subject == "subject-123"


def test_google_and_microsoft_can_link_to_the_same_preprovisioned_user(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "SSO_GOOGLE_CLIENT_ID", "google-test-client")
    monkeypatch.setattr(settings, "SSO_GOOGLE_CLIENT_SECRET", "google-test-secret")
    monkeypatch.setattr(settings, "SSO_GOOGLE_REDIRECT_URI", "https://aether.test/api/v1/auth/sso/google/callback")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_CLIENT_ID", "microsoft-test-client")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_CLIENT_SECRET", "microsoft-test-secret")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_REDIRECT_URI", "https://aether.test/api/v1/auth/sso/microsoft/callback")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_TENANT", "common")
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    client.cookies.clear()

    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "dual-sso@example.test", "full_name": "Dual SSO", "password": "StrongPassword#123"},
    )
    assert registered.status_code == 201

    monkeypatch.setattr(
        auth_router,
        "authorization_url",
        lambda state, nonce, verifier, redirect, **_kwargs: f"https://provider.test/auth?state={state}&nonce={nonce}",
    )

    def fake_exchange(_code, _verifier, _nonce, _redirect, *, client_id, **_kwargs):
        return {"email": "dual-sso@example.test", "email_verified": True, "sub": f"subject:{client_id}"}

    monkeypatch.setattr(auth_router, "exchange_and_validate", fake_exchange)

    for provider, client_id in (("google", "google-test-client"), ("microsoft", "microsoft-test-client")):
        start = client.get(f"/api/v1/auth/sso/{provider}/start", follow_redirects=False)
        assert start.status_code == 302
        state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]
        callback = client.get(
            f"/api/v1/auth/sso/{provider}/callback",
            params={"code": "provider-code", "state": state},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        assert "code=" in urlparse(callback.headers["location"]).fragment

    identities = db_session.query(OIDCIdentityModel).order_by(OIDCIdentityModel.provider).all()
    assert [(identity.provider, identity.subject) for identity in identities] == [
        ("google", "subject:google-test-client"),
        ("microsoft", "subject:microsoft-test-client"),
    ]
    assert len({identity.user_id for identity in identities}) == 1


def test_microsoft_identity_must_be_linked_from_an_authenticated_account_when_email_is_unverified(
    client, db_session, monkeypatch
):
    monkeypatch.setattr(settings, "SSO_MICROSOFT_CLIENT_ID", "microsoft-test-client")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_CLIENT_SECRET", "microsoft-test-secret")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_REDIRECT_URI", "https://aether.test/api/v1/auth/sso/microsoft/callback")
    monkeypatch.setattr(settings, "SSO_MICROSOFT_TENANT", "common")
    monkeypatch.setattr(settings, "ENVIRONMENT", "test")
    client.cookies.clear()
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "link-first@example.test", "full_name": "Link First", "password": "StrongPassword#123"},
    )
    token = registered.json()["access_token"]
    monkeypatch.setattr(
        auth_router,
        "authorization_url",
        lambda state, nonce, verifier, redirect, **_kwargs: f"https://provider.test/auth?state={state}&nonce={nonce}",
    )
    monkeypatch.setattr(
        auth_router, "exchange_and_validate",
        lambda *_args, **_kwargs: {"sub": "stable-ms-subject", "email": "link-first@example.test", "email_verified": False},
    )

    started = client.post(
        "/api/v1/auth/sso/microsoft/link/start",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert started.status_code == 200
    state = parse_qs(urlparse(started.json()["authorization_url"]).query)["state"][0]
    linked = client.get(
        "/api/v1/auth/sso/microsoft/callback",
        params={"code": "provider-code", "state": state}, follow_redirects=False,
    )
    assert linked.status_code == 302
    assert "code=" in urlparse(linked.headers["location"]).fragment
    identity = db_session.query(OIDCIdentityModel).filter_by(provider="microsoft").one()
    assert identity.user_id == registered.json()["user"]["id"]
    assert identity.email == "link-first@example.test"

    # Once explicitly linked, future Microsoft logins use the stable provider
    # subject and do not rely on mutable or unverified email claims.
    state = parse_qs(urlparse(client.get(
        "/api/v1/auth/sso/microsoft/start", follow_redirects=False
    ).headers["location"]).query)["state"][0]
    logged_in = client.get(
        "/api/v1/auth/sso/microsoft/callback",
        params={"code": "provider-code", "state": state}, follow_redirects=False,
    )
    assert "code=" in urlparse(logged_in.headers["location"]).fragment
