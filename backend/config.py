import logging
import os
import secrets
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
STATIC_DIR = FRONTEND_DIR / "static"
TEMPLATES_DIR = FRONTEND_DIR / "templates"

IS_VERCEL = os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_ENV"))
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
IS_PRODUCTION = APP_ENV == "production"
IS_HTTPS = IS_PRODUCTION or IS_VERCEL
DISABLE_DOCS = IS_PRODUCTION or IS_VERCEL
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "").strip() == "1"
_raw_proxy_hops = os.getenv("TRUSTED_PROXY_HOPS", "1").strip()
TRUSTED_PROXY_HOPS = (
    int(_raw_proxy_hops)
    if _raw_proxy_hops.isascii() and _raw_proxy_hops.isdigit() and int(_raw_proxy_hops) >= 1
    else 1
)

CANONICAL_BASE_URL = (
    os.getenv("CANONICAL_BASE_URL", "https://ahsmlt.nrisprots.in").strip().rstrip("/")
    or "https://ahsmlt.nrisprots.in"
)
GOOGLE_SITE_VERIFICATION = os.getenv(
    "GOOGLE_SITE_VERIFICATION", "5GMWdpgxzIJ_XaPuwdHtJlf2gBYtuhq2IX_KSjRSIS8"
).strip()

WRITABLE_ROOT = Path("/tmp") if IS_VERCEL else BASE_DIR
UPLOAD_DIR = WRITABLE_ROOT / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _load_secret_key() -> str:
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        if IS_PRODUCTION and len(env_key) < 32:
            raise RuntimeError("SECRET_KEY must be at least 32 characters in production.")
        return env_key
    if IS_PRODUCTION and not IS_VERCEL:
        raise RuntimeError("SECRET_KEY environment variable must be set in production.")
    if IS_VERCEL:
        _logger.critical(
            "SECRET_KEY is not set on Vercel; using ephemeral /tmp fallback. "
            "Set a 32+ char SECRET_KEY in Vercel Environment Variables immediately."
        )
    dev_secret_file = WRITABLE_ROOT / ".dev_secret"
    if dev_secret_file.exists():
        return dev_secret_file.read_text(encoding="utf-8").strip()
    generated = secrets.token_urlsafe(48)
    try:
        dev_secret_file.write_text(generated, encoding="utf-8")
    except OSError:
        pass
    return generated


def _normalize_database_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql+psycopg2://"):
        url = "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgresql+psycopg://"):
        parts = urlsplit(url)
        clean_qs = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k not in {"supa", "pgbouncer", "connection_limit", "pool_timeout"}
        ]
        host = (parts.hostname or "").lower()
        has_sslmode = any(k.lower() == "sslmode" for k, _ in clean_qs)
        if host not in ("localhost", "127.0.0.1", "::1", "") and not has_sslmode:
            clean_qs.append(("sslmode", "require"))
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(clean_qs), parts.fragment))
    return url


SECRET_KEY = _load_secret_key()
_default_db_path = (WRITABLE_ROOT / "ashtayodh.db").as_posix()
_env_db_url = (
    os.getenv("DATABASE_URL")
    or os.getenv("POSTGRES_URL")
    or os.getenv("POSTGRES_PRISMA_URL")
    or os.getenv("POSTGRES_URL_NON_POOLING")
    or ""
).strip()
if not _env_db_url and IS_VERCEL:
    _logger.critical(
        "DATABASE_URL is not set on Vercel; falling back to ephemeral /tmp SQLite database."
    )
DATABASE_URL = _normalize_database_url(_env_db_url or f"sqlite:///{_default_db_path}")

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "Charan").strip() or "Charan"
_env_admin_password = os.getenv("ADMIN_PASSWORD", "").strip()
_DEFAULT_ADMIN_PASSWORD = "Ashtayodh@2026"
if not _env_admin_password:
    if IS_PRODUCTION and not IS_VERCEL:
        raise RuntimeError("ADMIN_PASSWORD environment variable must be set in production.")
    if IS_VERCEL:
        _logger.critical(
            "ADMIN_PASSWORD is not set on Vercel; using default fallback password. "
            "Set ADMIN_PASSWORD in Vercel Environment Variables immediately."
        )
    ADMIN_PASSWORD = _DEFAULT_ADMIN_PASSWORD
else:
    if _env_admin_password == _DEFAULT_ADMIN_PASSWORD:
        if IS_PRODUCTION and not IS_VERCEL:
            raise RuntimeError("ADMIN_PASSWORD must not use the default password in production.")
        if IS_VERCEL:
            _logger.critical(
                "ADMIN_PASSWORD matches the default password on Vercel. "
                "Rotate ADMIN_PASSWORD in Vercel Environment Variables immediately."
            )
    ADMIN_PASSWORD = _env_admin_password

MAX_CLIENT_UPLOAD_BYTES = 7 * 1024 * 1024  # 7 MB accepted & auto-optimized in browser
MAX_CLIENT_UPLOAD_MB_LABEL = "7"
# Vercel enforces a hard 4.5 MB request-body ceiling before Python runs, so server accepts <= 3.5 MB on Vercel
MAX_UPLOAD_BYTES = 3_500_000 if IS_VERCEL else MAX_CLIENT_UPLOAD_BYTES
MAX_UPLOAD_MB_LABEL = "3.5" if IS_VERCEL else MAX_CLIENT_UPLOAD_MB_LABEL
ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

# Optional Cloudflare R2 / S3 storage
R2_ENDPOINT_URL = os.getenv("R2_ENDPOINT_URL", "").strip()
R2_ACCESS_KEY_ID = os.getenv("R2_ACCESS_KEY_ID", "").strip()
R2_SECRET_ACCESS_KEY = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
R2_BUCKET_NAME = os.getenv("R2_BUCKET_NAME", "").strip()
R2_PUBLIC_URL = os.getenv("R2_PUBLIC_URL", "").strip().rstrip("/")

USE_R2_STORAGE = bool(
    R2_ENDPOINT_URL and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME
)
if USE_R2_STORAGE and not R2_PUBLIC_URL:
    _logger.critical(
        "USE_R2_STORAGE is enabled but R2_PUBLIC_URL is empty; uploaded images will not resolve publicly."
    )

# Supabase Storage (permanent public media bucket when deployed with Supabase)
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_ROLE_KEY = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_SECRET_KEY") or ""
).strip()
SUPABASE_STORAGE_BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "ashtayodh-media").strip()
USE_SUPABASE_STORAGE = bool(
    SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY and SUPABASE_STORAGE_BUCKET
)

# Optional AI Text Enhancement (Google Gemini / Groq / OpenAI)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
