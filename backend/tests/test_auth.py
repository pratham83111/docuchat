import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app import auth
from app.auth import AuthError, AuthUser, current_user, verify_token
from app.config import settings

KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()


class FakeClient:
    def __init__(self, error=None):
        self.error = error

    def get_signing_key_from_jwt(self, token):
        if self.error:
            raise self.error
        return SimpleNamespace(key=KEY.public_key())


@pytest.fixture(autouse=True)
def fake_jwks(monkeypatch):
    monkeypatch.setattr(auth, "_jwks_client", lambda: FakeClient())


def make_token(key=KEY, algorithm="EdDSA", **overrides):
    claims = {
        "sub": "u1",
        "iss": settings.auth_issuer,
        "aud": settings.auth_audience,
        "exp": int(time.time()) + 900,
        "is_anonymous": True,
    }
    claims.update(overrides)
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": "k1"})


def test_valid_token_returns_user():
    assert verify_token(make_token()) == AuthUser("u1", True)


def test_expired_token_rejected():
    with pytest.raises(AuthError):
        verify_token(make_token(exp=int(time.time()) - 120))


def test_wrong_audience_rejected():
    with pytest.raises(AuthError):
        verify_token(make_token(aud="http://evil.example"))


def test_wrong_issuer_rejected():
    with pytest.raises(AuthError):
        verify_token(make_token(iss="http://evil.example"))


def test_signature_from_other_key_rejected():
    with pytest.raises(AuthError):
        verify_token(make_token(key=OTHER_KEY))


def test_hs256_token_rejected():
    token = make_token(key="s" * 32, algorithm="HS256")
    with pytest.raises(AuthError):
        verify_token(token)


def test_unknown_kid_rejected(monkeypatch):
    err = jwt.PyJWKClientError("no matching kid")
    monkeypatch.setattr(auth, "_jwks_client", lambda: FakeClient(err))
    with pytest.raises(AuthError):
        verify_token(make_token())


def test_missing_or_malformed_header_returns_401():
    app = FastAPI()

    @app.get("/me")
    def me(user: AuthUser = Depends(current_user)):
        return {"id": user.id}

    client = TestClient(app)
    for headers in ({}, {"Authorization": "Bearer"}, {"Authorization": "Basic x"}):
        r = client.get("/me", headers=headers)
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
    ok = client.get("/me", headers={"Authorization": f"Bearer {make_token()}"})
    assert ok.status_code == 200 and ok.json() == {"id": "u1"}


def test_token_issued_slightly_in_the_future_is_accepted():
    now = int(time.time())
    token = make_token(iat=now + 10, nbf=now + 10, exp=now + 900)
    assert verify_token(token) == AuthUser("u1", True)


def test_token_issued_far_in_the_future_is_rejected():
    now = int(time.time())
    with pytest.raises(AuthError):
        verify_token(make_token(iat=now + 120, exp=now + 900))
    with pytest.raises(AuthError):
        verify_token(make_token(nbf=now + 120, exp=now + 900))
