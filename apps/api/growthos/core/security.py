"""Password hashing, session tokens, credential encryption, and webhook signatures."""
import hashlib
import hmac
import json
import secrets
import time
from datetime import timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from growthos.config import get_settings
from growthos.core.db import utcnow
from growthos.core.errors import DomainError, Forbidden

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("timing-equaliser")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    """Always performs a hash so response time does not reveal whether an account exists."""
    try:
        ok = _hasher.verify(hashed or _DUMMY_HASH, password)
    except (Argon2Error, InvalidHashError):
        return False
    return ok and hashed is not None


def issue_session(user_id: str) -> str:
    s = get_settings()
    t = utcnow()
    claims = {"sub": user_id, "iat": t, "exp": t + timedelta(hours=s.session_hours), "iss": "growthos"}
    return jwt.encode(claims, s.session_secret, algorithm="HS256")


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True)


def verify_session(token: str) -> dict[str, Any]:
    """Return verified claims from a GrowthOS session or, in Supabase mode, a Supabase access token."""
    s = get_settings()
    try:
        if s.auth_mode == "local" or jwt.decode(token, options={"verify_signature": False}).get("iss") == "growthos":
            return jwt.decode(token, s.session_secret, algorithms=["HS256"], issuer="growthos")
        if s.supabase_jwt_secret:
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated")
        key = _jwks_client(f"{s.supabase_url}/auth/v1/.well-known/jwks.json").get_signing_key_from_jwt(token)
        return jwt.decode(token, key.key, algorithms=["ES256", "RS256"], audience="authenticated")
    except jwt.PyJWTError as e:
        err = Forbidden("Your session has expired. Sign in again.")
        err.status = 401
        raise err from e


def _fernet() -> MultiFernet:
    keys = [k.strip() for k in get_settings().credential_encryption_keys.split(",") if k.strip()]
    return MultiFernet([Fernet(k) for k in keys])


def encrypt_json(data: dict[str, Any]) -> bytes:
    return _fernet().encrypt(json.dumps(data).encode())


def decrypt_json(blob: bytes) -> dict[str, Any]:
    try:
        return json.loads(_fernet().decrypt(bytes(blob)))
    except InvalidToken as e:
        raise DomainError("Stored credentials cannot be decrypted. Reconnect this integration.") from e


def sign_payload(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Verify an `X-Hub-Signature-256: sha256=<hex>` style header. Fails closed without a secret."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    return hmac.compare_digest(sign_payload(secret, body), header.removeprefix("sha256="))


def verify_timestamped_signature(secret: str, body: bytes, ts: str | None, sig: str | None) -> bool:
    """HMAC over `timestamp.body` with a five-minute window, to stop replays."""
    if not secret or not ts or not sig or not ts.isdigit() or abs(time.time() - int(ts)) > 300:
        return False
    return hmac.compare_digest(sign_payload(secret, ts.encode() + b"." + body), sig)


def make_token(purpose: str, value: str) -> str:
    """Compact signed token for unsubscribe links and chat visitors."""
    mac = sign_payload(get_settings().session_secret, f"{purpose}:{value}".encode())[:32]
    return f"{value}.{mac}"


def read_token(purpose: str, token: str) -> str:
    value, _, mac = token.rpartition(".")
    if not value or not hmac.compare_digest(make_token(purpose, value).rpartition(".")[2], mac):
        raise Forbidden("This link is not valid.")
    return value


def public_key() -> str:
    return "pk_" + secrets.token_urlsafe(18)


def content_hash(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
