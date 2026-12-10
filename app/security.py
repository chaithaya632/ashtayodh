import hmac
import re
import secrets
import time
from collections import defaultdict, deque
from fastapi import Depends, HTTPException, Request, status
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from app.config import SECRET_KEY
from app.database import get_db
from app.models import AdminUser, PlayerAccount

SESSION_COOKIE_NAME = "ashtayodh_session"
PLAYER_COOKIE_NAME = "ashtayodh_player_session"
SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours

_ph = PasswordHasher()
_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="ashtayodh-admin-session")
_player_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="ashtayodh-player-session")


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    try:
        return _ph.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


def _create_token(serializer: URLSafeTimedSerializer, payload: dict) -> str:
    return serializer.dumps(payload)


def _decode_token(serializer: URLSafeTimedSerializer, token: str) -> dict | None:
    try:
        data = serializer.loads(token, max_age=SESSION_MAX_AGE)
        if isinstance(data, dict) and "uid" in data and "csrf" in data:
            return data
        return None
    except (BadSignature, SignatureExpired):
        return None


def create_session_token(admin_id: int, username: str, csrf_token: str) -> str:
    return _create_token(
        _serializer, {"uid": admin_id, "username": username, "csrf": csrf_token}
    )


def decode_session_token(token: str) -> dict | None:
    return _decode_token(_serializer, token)


def create_player_session_token(account_id: int, roll_no: str, csrf_token: str) -> str:
    return _create_token(
        _player_serializer, {"uid": account_id, "roll_no": roll_no, "csrf": csrf_token}
    )


def decode_player_session_token(token: str) -> dict | None:
    return _decode_token(_player_serializer, token)


def generate_random_player_password() -> str:
    """Generate an easy-to-type 6-char team credential with unambiguous characters."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    code = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"ASH-{code}"


def normalize_roll_no(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "", value.strip().upper())


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf(session_data: dict | None, submitted_token: str | None) -> bool:
    if not session_data or not submitted_token:
        return False
    expected = str(session_data.get("csrf", ""))
    return bool(expected) and hmac.compare_digest(expected, submitted_token.strip())


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned or "item"


class SlidingWindowRateLimiter:
    """Simple per-IP sliding window limiter for login and PDF downloads."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str) -> bool:
        now = time.monotonic()
        bucket = self._hits[key]
        cutoff = now - self.window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= self.max_requests:
            return False
        bucket.append(now)
        return True

    def clear(self) -> None:
        self._hits.clear()


login_rate_limiter = SlidingWindowRateLimiter(max_requests=12, window_seconds=300)
pdf_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)
ai_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=300)


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


def get_session_data(request: Request) -> dict | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    return decode_session_token(token)


def get_player_session_data(request: Request) -> dict | None:
    token = request.cookies.get(PLAYER_COOKIE_NAME)
    if not token:
        return None
    return decode_player_session_token(token)


def get_current_admin(
    request: Request, db: Session = Depends(get_db)
) -> AdminUser | None:
    data = get_session_data(request)
    if not data:
        return None
    return db.get(AdminUser, data["uid"])


def get_current_player(
    request: Request, db: Session = Depends(get_db)
) -> PlayerAccount | None:
    data = get_player_session_data(request)
    if not data:
        return None
    return db.get(PlayerAccount, data["uid"])


def require_admin(
    request: Request,
    admin: AdminUser | None = Depends(get_current_admin),
) -> AdminUser:
    if not admin:
        accept = request.headers.get("accept", "")
        if request.url.path.startswith("/api/") or "application/json" in accept:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Admin authentication required.",
            )
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/admin/login"},
        )
    return admin


def require_player(
    request: Request,
    player: PlayerAccount | None = Depends(get_current_player),
) -> PlayerAccount:
    if not player:
        accept = request.headers.get("accept", "")
        if request.url.path.startswith("/api/") or "application/json" in accept:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Player authentication required.",
            )
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/player/login"},
        )
    return player
