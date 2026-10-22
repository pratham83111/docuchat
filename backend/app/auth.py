from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request

from app.config import settings


@dataclass(frozen=True)
class AuthUser:
    id: str
    is_anonymous: bool


class AuthError(Exception):
    pass


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(settings.auth_jwks_url)


def verify_token(token: str) -> AuthUser:
    try:
        key = _jwks_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["EdDSA"],
            audience=settings.auth_audience,
            issuer=settings.auth_issuer,
            leeway=30,  # tolerate small clock differences between frontend and backend
            options={"require": ["exp", "sub", "iss", "aud"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(str(exc)) from exc
    return AuthUser(id=claims["sub"], is_anonymous=bool(claims.get("is_anonymous", False)))


def current_user(request: Request) -> AuthUser:
    unauthorized = HTTPException(
        status_code=401,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthorized
    try:
        user = verify_token(token.strip())
    except AuthError:
        raise unauthorized from None
    request.state.user_id = user.id
    return user
