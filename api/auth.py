"""Who is calling: Supabase Auth tokens → Research Room people and roles.

- Production (and any AUTH_MODE other than ``local``): every request must carry
  ``Authorization: Bearer <Supabase access token>``. The token's signature, expiry,
  audience and issuer are checked. Then the email is resolved with the *same* rule as
  the Streamlit sign-in (``user_service.resolve_oidc_actor``): only emails an admin has
  added get in, and the role comes from Research Room's users table, never the token.
- Only sign-in methods listed in SUPABASE_AUTH_PROVIDERS are trusted (default: google).
  This stops someone creating an email/password account with an owner's address.
- ``AUTH_MODE=local`` (development only, refused in production): the local owner.

Signing keys: projects on asymmetric JWT signing keys (ES256/RS256) are verified via
the project's JWKS endpoint; legacy projects use SUPABASE_JWT_SECRET (HS256).
"""

from __future__ import annotations

from functools import lru_cache

import jwt
from fastapi import Header

from config import get_settings
from core.access import Actor
from core.exceptions import ConfigurationError
from services import user_service
from services.user_service import AccessNotGranted, NotSignedIn

AUDIENCE = "authenticated"


class InvalidToken(NotSignedIn):
    """A sign-in token that was presented but rejected. The message says why (safe to show)."""

    @property
    def user_message(self) -> str:  # type: ignore[override]
        return str(self)


ASYMMETRIC = ("ES256", "RS256")


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=600)


def reset_jwks_cache() -> None:
    _jwks_client.cache_clear()


def verify_token(token: str) -> dict:
    """Return the verified claims, or raise NotSignedIn / AccessNotGranted."""
    settings = get_settings()
    if not settings.supabase_url:
        raise ConfigurationError("SUPABASE_URL is not set; the API cannot verify sign-in tokens.")
    issuer = f"{settings.supabase_url}/auth/v1"
    try:
        alg = jwt.get_unverified_header(token).get("alg")
        if alg in ASYMMETRIC:
            key = _jwks_client(f"{issuer}/.well-known/jwks.json").get_signing_key_from_jwt(token).key
        elif alg == "HS256" and settings.supabase_jwt_secret:
            key = settings.supabase_jwt_secret
        else:
            raise InvalidToken(f"Unsupported token signing algorithm: {alg!r}.")
        claims = jwt.decode(token, key, algorithms=[alg], audience=AUDIENCE, issuer=issuer,
                            options={"require": ["exp", "sub", "aud", "iss"]})
    except InvalidToken:
        raise
    except jwt.ExpiredSignatureError:
        raise InvalidToken("Your sign-in has expired. Sign in again.") from None
    except (jwt.PyJWTError, ValueError) as exc:
        raise InvalidToken(f"Invalid sign-in token ({exc.__class__.__name__}).") from None

    provider = str((claims.get("app_metadata") or {}).get("provider") or "").lower()
    if provider not in settings.supabase_auth_providers:
        raise AccessNotGranted(str(claims.get("email") or ""),
                               f"Sign-in with {provider or 'this method'} is not allowed here. "
                               f"Use: {', '.join(settings.supabase_auth_providers)}.")
    return claims


def actor_from_token(token: str) -> Actor:
    claims = verify_token(token)
    meta = claims.get("user_metadata") or {}
    name = meta.get("full_name") or meta.get("name")
    return user_service.resolve_oidc_actor(claims.get("email"), name)


def current_request_actor(authorization: str | None = Header(default=None)) -> Actor:
    """FastAPI dependency: the person making this request."""
    settings = get_settings()
    if settings.auth_mode == "local" and settings.app_env != "production":
        return user_service.resolve_local_actor()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise NotSignedIn("Sign in to use Research Room.")
    return actor_from_token(authorization.split(" ", 1)[1].strip())
