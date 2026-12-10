import base64
import functools
import hashlib
import hmac
import json
import time
from collections import defaultdict, deque
from flask import current_app, g, jsonify, request
from app.extensions import db
from app.models import User


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def create_access_token(user: User, expires_in: int | None = None) -> str:
    ttl = expires_in or current_app.config.get("TOKEN_EXPIRY_SECONDS", 86400)
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user.id,
        "email": user.email,
        "role": user.role,
        "iat": now,
        "exp": now + ttl,
    }
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    secret = current_app.config["SECRET_KEY"].encode("utf-8")
    signature = hmac.new(secret, signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(signature)}"


def decode_access_token(token: str) -> dict | None:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            return None
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        secret = current_app.config["SECRET_KEY"].encode("utf-8")
        expected_sig = hmac.new(secret, signing_input, hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def get_current_user() -> User | None:
    if hasattr(g, "current_user"):
        return g.current_user
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        g.current_user = None
        return None
    token = auth_header[7:].strip()
    payload = decode_access_token(token)
    if not payload:
        g.current_user = None
        return None
    user = db.session.get(User, payload.get("sub"))
    if not user or not user.is_active:
        g.current_user = None
        return None
    g.current_user = user
    return user


def require_auth(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*roles: str):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if not user:
                return jsonify({"error": "Authentication required."}), 401
            if user.role not in roles:
                return (
                    jsonify(
                        {
                            "error": "Insufficient permissions for this action.",
                            "required_roles": list(roles),
                        }
                    ),
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator


_rate_buckets: dict[str, deque] = defaultdict(deque)


def reset_rate_limits() -> None:
    _rate_buckets.clear()


def require_auth_media(fn):
    """Authenticate media/streaming endpoints via Bearer header or ?token= query param."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            q_token = (request.args.get("token") or "").strip()
            if q_token:
                payload = decode_access_token(q_token)
                if payload:
                    candidate = db.session.get(User, payload.get("sub"))
                    if candidate and candidate.is_active:
                        g.current_user = candidate
                        user = candidate
        if not user:
            return jsonify({"error": "Authentication required."}), 401
        return fn(*args, **kwargs)

    return wrapper


def rate_limit(max_requests: int = 30, window_seconds: int = 60):
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            if current_app.config.get("TESTING"):
                return fn(*args, **kwargs)
            ip = request.remote_addr or "unknown"
            key = f"{fn.__name__}:{ip}"
            now = time.time()
            bucket = _rate_buckets[key]
            while bucket and now - bucket[0] > window_seconds:
                bucket.popleft()
            if len(bucket) >= max_requests:
                return (
                    jsonify(
                        {
                            "error": "Too many requests. Please wait before trying again."
                        }
                    ),
                    429,
                )
            bucket.append(now)
            return fn(*args, **kwargs)

        return wrapper

    return decorator
