import os
import secrets
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"

IS_VERCEL = os.getenv("VERCEL") == "1" or bool(os.getenv("VERCEL_ENV"))
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
IS_PRODUCTION = APP_ENV == "production"
IS_HTTPS = IS_PRODUCTION or IS_VERCEL

WRITABLE_ROOT = Path("/tmp") if IS_VERCEL else BASE_DIR
UPLOAD_DIR = WRITABLE_ROOT / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _load_secret_key() -> str:
    env_key = os.getenv("SECRET_KEY", "").strip()
    if env_key:
        return env_key
    if IS_PRODUCTION and not IS_VERCEL:
        raise RuntimeError("SECRET_KEY environment variable must be set in production.")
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
    elif url.startswith("postgresql://") and "+psycopg" not in url:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    if url.startswith("postgresql+psycopg://"):
        parts = urlsplit(url)
        clean_qs = [
            (k, v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
            if k not in {"supa", "pgbouncer", "connection_limit", "pool_timeout"}
        ]
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(clean_qs), parts.fragment))
    return url


SECRET_KEY = _load_secret_key()
_default_db_path = (WRITABLE_ROOT / "ashtayodh.db").as_posix()
_raw_db_url = (
    os.getenv("DATABASE_URL")
    or os.getenv("POSTGRES_URL")
    or os.getenv("POSTGRES_PRISMA_URL")
    or os.getenv("POSTGRES_URL_NON_POOLING")
    or f"sqlite:///{_default_db_path}"
)
DATABASE_URL = _normalize_database_url(_raw_db_url)

ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "Charan").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Ashtayodh@2026").strip()

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB per image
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
