import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from fastapi import Depends, HTTPException, Request, status
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from backend.config import IS_VERCEL, SECRET_KEY, TRUST_PROXY_HEADERS, TRUSTED_PROXY_HOPS
from backend.database import get_db
from backend.models import AdminUser, PlayerAccount

SESSION_COOKIE_NAME = "ashtayodh_session"
PLAYER_COOKIE_NAME = "ashtayodh_player_session"
SESSION_MAX_AGE = 60 * 60 * 12  # 12 hours
MAX_PASSWORD_CHARS = 128

_ph = PasswordHasher()
_dummy_hash_lock = threading.Lock()
_dummy_password_hash: str | None = None
_serializer = URLSafeTimedSerializer(
    SECRET_KEY,
    salt="ashtayodh-admin-session",
    signer_kwargs={"digest_method": hashlib.sha256},
)
_player_serializer = URLSafeTimedSerializer(
    SECRET_KEY,
    salt="ashtayodh-player-session",
    signer_kwargs={"digest_method": hashlib.sha256},
)


def verify_dummy_password(plain_password: str) -> None:
    """Run an Argon2id verify against a lazily initialized dummy hash for timing parity."""
    global _dummy_password_hash
    if _dummy_password_hash is None:
        with _dummy_hash_lock:
            if _dummy_password_hash is None:
                _dummy_password_hash = _ph.hash("ashtayodh-dummy-timing-guard")
    verify_password(_dummy_password_hash, plain_password or "invalid")


def hash_password(password: str) -> str:
    """Hash a non-empty password bounded to MAX_PASSWORD_CHARS using Argon2id."""
    if not password or len(password) > MAX_PASSWORD_CHARS:
        raise ValueError(f"Password must be between 1 and {MAX_PASSWORD_CHARS} characters.")
    return _ph.hash(password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verify a plaintext password against an Argon2 hash with length cap."""
    if not password_hash or not plain_password or len(plain_password) > MAX_PASSWORD_CHARS:
        return False
    try:
        return _ph.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_fingerprint(password_hash: str) -> str:
    """Return a short non-reversible digest of a password hash for session binding."""
    return hashlib.sha256(password_hash.encode("utf-8")).hexdigest()[:16] if password_hash else ""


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


def create_session_token(
    admin_id: int, username: str, csrf_token: str, pwd_fp: str = "", session_version: int = 1
) -> str:
    return _create_token(
        _serializer,
        {
            "uid": admin_id,
            "username": username,
            "csrf": csrf_token,
            "pwd": pwd_fp,
            "sv": int(session_version),
        },
    )


def decode_session_token(token: str) -> dict | None:
    return _decode_token(_serializer, token)


def create_player_session_token(
    account_id: int, roll_no: str, csrf_token: str, pwd_fp: str = "", session_version: int = 1
) -> str:
    return _create_token(
        _player_serializer,
        {
            "uid": account_id,
            "roll_no": roll_no,
            "csrf": csrf_token,
            "pwd": pwd_fp,
            "sv": int(session_version),
        },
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


def normalize_phone(value: str) -> str:
    """Normalize an Indian or international phone string to ASCII digits (10-digit local for +91/0/091/0091)."""
    digits = re.sub(r"[^0-9]+", "", value or "")
    if (
        (len(digits) == 14 and digits.startswith("0091"))
        or (len(digits) == 13 and digits.startswith("091"))
        or (len(digits) == 12 and digits.startswith("91"))
        or (len(digits) == 11 and digits.startswith("0"))
    ):
        return digits[-10:]
    return digits


def is_valid_player_phone(raw_phone: str, clean_phone: str) -> bool:
    """Validate phone format, digit length (10-15), and reject trivial repeated/sequential numbers."""
    raw = (raw_phone or "").strip()
    if not raw or not re.fullmatch(r"[0-9\s+\-().]+", raw):
        return False
    if not (10 <= len(clean_phone) <= 15):
        return False
    if len(set(clean_phone)) <= 2:
        return False
    if clean_phone in ("1234567890", "0123456789"):
        return False
    return True


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf(session_data: dict | None, submitted_token: str | None) -> bool:
    if not session_data or not submitted_token:
        return False
    expected = str(session_data.get("csrf", ""))
    return bool(expected) and hmac.compare_digest(
        expected.encode("utf-8"), submitted_token.strip().encode("utf-8")
    )


def slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned or "item"


class SlidingWindowRateLimiter:
    """Thread-safe, key-bounded sliding window limiter for login, AI, and PDF downloads."""

    MAX_KEYS = 4096

    def __init__(self, max_requests: int, window_seconds: int, max_keys: int = MAX_KEYS) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    def _prune_stale_buckets(self, cutoff: float) -> None:
        if len(self._hits) <= 512:
            return
        stale_keys = []
        for k, dq in self._hits.items():
            while dq and dq[0] < cutoff:
                dq.popleft()
            if not dq:
                stale_keys.append(k)
        for k in stale_keys:
            del self._hits[k]

    def _evict_if_full(self, key: str, cutoff: float) -> None:
        if key in self._hits or len(self._hits) < self.max_keys:
            return
        self._prune_stale_buckets(cutoff)
        if len(self._hits) >= self.max_keys:
            for candidate_key in list(self._hits.keys()):
                if len(self._hits) < self.max_keys:
                    break
                dq = self._hits[candidate_key]
                while dq and dq[0] < cutoff:
                    dq.popleft()
                if len(dq) < self.max_requests:
                    del self._hits[candidate_key]
        while len(self._hits) >= self.max_keys:
            self._hits.popitem(last=False)

    def is_limited(self, key: str) -> bool:
        """Check whether key has already reached the window limit without recording a hit."""
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._hits.get(key)
            if not bucket:
                return False
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if not bucket:
                del self._hits[key]
                return False
            self._hits.move_to_end(key)
            return len(bucket) >= self.max_requests

    def check_and_record(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            self._prune_stale_buckets(cutoff)
            self._evict_if_full(key, cutoff)
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            else:
                self._hits.move_to_end(key)
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            return True

    def release_one(self, key: str) -> None:
        """Refund the most recent recorded hit for key (e.g., after a successful login)."""
        with self._lock:
            bucket = self._hits.get(key)
            if not bucket:
                return
            bucket.pop()
            if not bucket:
                del self._hits[key]

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


login_rate_limiter = SlidingWindowRateLimiter(max_requests=12, window_seconds=300)
ip_login_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=300)
registration_rate_limiter = SlidingWindowRateLimiter(max_requests=20, window_seconds=300)
account_login_rate_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=300)
pdf_rate_limiter = SlidingWindowRateLimiter(max_requests=60, window_seconds=60)
ai_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=300)


def get_client_ip(request: Request) -> str:
    if IS_VERCEL:
        vercel_ip = request.headers.get("x-vercel-forwarded-for", "").split(",")[0].strip()
        if vercel_ip:
            return vercel_ip
    elif TRUST_PROXY_HEADERS:
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if parts:
            idx = max(0, len(parts) - TRUSTED_PROXY_HOPS)
            return parts[idx]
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


def _matches_session_password(data: dict, password_hash: str) -> bool:
    token_fp = data.get("pwd")
    if not token_fp or not password_hash:
        return False
    return hmac.compare_digest(
        str(token_fp).encode("utf-8"), password_fingerprint(password_hash).encode("utf-8")
    )


def _matches_session_version(data: dict, session_version: int) -> bool:
    token_sv = data.get("sv")
    if token_sv is None or isinstance(token_sv, bool):
        return False
    try:
        return int(token_sv) == int(session_version)
    except (TypeError, ValueError):
        return False


def get_current_admin(
    request: Request, db: Session = Depends(get_db)
) -> AdminUser | None:
    data = get_session_data(request)
    if not data:
        return None
    admin = db.get(AdminUser, data["uid"])
    if (
        not admin
        or not _matches_session_password(data, admin.password_hash)
        or not _matches_session_version(data, admin.session_version)
        or (
            "username" in data
            and not hmac.compare_digest(str(data["username"]).encode("utf-8"), admin.username.encode("utf-8"))
        )
    ):
        return None
    return admin


def get_current_player(
    request: Request, db: Session = Depends(get_db)
) -> PlayerAccount | None:
    data = get_player_session_data(request)
    if not data:
        return None
    player = db.get(PlayerAccount, data["uid"])
    if (
        not player
        or not _matches_session_password(data, player.password_hash)
        or not _matches_session_version(data, player.session_version)
    ):
        return None
    return player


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
