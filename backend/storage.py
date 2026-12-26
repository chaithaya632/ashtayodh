import io
import logging
import re
import struct
import uuid
from functools import lru_cache
from pathlib import Path

import anyio
from fastapi import HTTPException, UploadFile, status
import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from backend.config import (
    ALLOWED_IMAGE_EXTENSIONS,
    IS_VERCEL,
    MAX_CLIENT_UPLOAD_MB_LABEL,
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB_LABEL,
    R2_ACCESS_KEY_ID,
    R2_BUCKET_NAME,
    R2_ENDPOINT_URL,
    R2_PUBLIC_URL,
    R2_SECRET_ACCESS_KEY,
    SUPABASE_SERVICE_ROLE_KEY,
    SUPABASE_STORAGE_BUCKET,
    SUPABASE_URL,
    UPLOAD_DIR,
    USE_R2_STORAGE,
    USE_SUPABASE_STORAGE,
)

_logger = logging.getLogger(__name__)

MAX_IMAGE_WIDTH = 8000
MAX_IMAGE_HEIGHT = 8000
MAX_IMAGE_PIXELS = 25_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

_STORAGE_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*/[0-9a-f]{32}\.webp$")
_supabase_bucket_ready = False


@lru_cache(maxsize=1)
def _get_r2_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=R2_ENDPOINT_URL,
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        region_name="auto",
    )


def _supabase_headers() -> dict[str, str]:
    return {
        "apikey": SUPABASE_SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SUPABASE_SERVICE_ROLE_KEY}",
    }


def _sanitize_subdir(subdir: str) -> str:
    parts: list[str] = []
    for seg in (subdir or "").replace("\\", "/").split("/"):
        if not seg or seg in (".", ".."):
            continue
        clean = re.sub(r"[^a-z0-9_-]", "", seg.lower())
        if clean:
            parts.append(clean)
    return "/".join(parts) or "general"


async def _ensure_supabase_bucket(client: httpx.AsyncClient, force: bool = False) -> None:
    global _supabase_bucket_ready
    if (_supabase_bucket_ready and not force) or not USE_SUPABASE_STORAGE:
        return
    try:
        resp = await client.get(
            f"{SUPABASE_URL}/storage/v1/bucket/{SUPABASE_STORAGE_BUCKET}",
            headers=_supabase_headers(),
        )
        if resp.status_code == 200:
            _supabase_bucket_ready = True
            return
        if resp.status_code == 404:
            create_resp = await client.post(
                f"{SUPABASE_URL}/storage/v1/bucket",
                headers={**_supabase_headers(), "Content-Type": "application/json"},
                json={"id": SUPABASE_STORAGE_BUCKET, "name": SUPABASE_STORAGE_BUCKET, "public": True},
            )
            if create_resp.status_code in (200, 201, 409):
                _supabase_bucket_ready = True
                return
            _logger.warning(
                "Supabase bucket create returned HTTP %s for %s",
                create_resp.status_code,
                SUPABASE_STORAGE_BUCKET,
            )
        else:
            _logger.warning(
                "Supabase bucket check returned HTTP %s for %s",
                resp.status_code,
                SUPABASE_STORAGE_BUCKET,
            )
    except Exception as exc:
        _logger.warning("Supabase bucket check failed for %s: %s", SUPABASE_STORAGE_BUCKET, exc)
    _supabase_bucket_ready = False


def _validate_image_dimensions(width: int, height: int) -> None:
    if width <= 0 or height <= 0:
        raise ValueError("Invalid image dimensions.")
    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT or (width * height) > MAX_IMAGE_PIXELS:
        raise Image.DecompressionBombError(
            f"Image dimensions ({width}x{height}) exceed allowed limit."
        )


_ALLOWED_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")


class _AnimatedImageError(ValueError):
    pass


def _process_image_bytes(raw_bytes: bytes, max_dim: tuple[int, int], webp_quality: int) -> bytes:
    with Image.open(io.BytesIO(raw_bytes), formats=_ALLOWED_IMAGE_FORMATS) as img:
        if img.format not in _ALLOWED_IMAGE_FORMATS:
            raise UnidentifiedImageError("Unsupported image format.")
        if getattr(img, "n_frames", 1) > 1:
            raise _AnimatedImageError("Animated images are not supported.")
        _validate_image_dimensions(*img.size)
        img.verify()
    with Image.open(io.BytesIO(raw_bytes), formats=_ALLOWED_IMAGE_FORMATS) as img:
        if img.format not in _ALLOWED_IMAGE_FORMATS:
            raise UnidentifiedImageError("Unsupported image format.")
        if getattr(img, "n_frames", 1) > 1:
            raise _AnimatedImageError("Animated images are not supported.")
        _validate_image_dimensions(*img.size)
        transposed = ImageOps.exif_transpose(img)
        has_alpha = transposed.mode in ("RGBA", "LA", "PA", "RGBa") or (
            transposed.mode == "P" and "transparency" in transposed.info
        )
        normalized = transposed.convert("RGBA" if has_alpha else "RGB")
        normalized.thumbnail(max_dim, Image.Resampling.LANCZOS)
        out_buf = io.BytesIO()
        normalized.save(out_buf, format="WEBP", quality=webp_quality, method=4)
        return out_buf.getvalue()


def _put_r2_object(key: str, body: bytes) -> None:
    _get_r2_client().put_object(
        Bucket=R2_BUCKET_NAME,
        Key=key,
        Body=body,
        ContentType="image/webp",
        CacheControl="public, max-age=31536000, immutable",
    )


async def save_uploaded_image(upload: UploadFile, subdir: str = "general") -> str:
    """Validate, sanitize/re-encode to WebP, and store with a random UUID filename."""
    filename = (upload.filename or "").strip()
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only JPG, PNG, and WebP images are allowed.",
        )

    raw_bytes = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        detail = (
            f"Image exceeds the {MAX_UPLOAD_MB_LABEL} MB server limit. "
            f"Please keep JavaScript enabled so images up to {MAX_CLIENT_UPLOAD_MB_LABEL} MB auto-compress before upload."
            if IS_VERCEL
            else f"Image exceeds the {MAX_CLIENT_UPLOAD_MB_LABEL} MB size limit."
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    safe_subdir = _sanitize_subdir(subdir)
    is_avatar_or_logo = safe_subdir in ("players", "logos")
    max_dim = (600, 600) if is_avatar_or_logo else (1600, 1600)
    webp_quality = 82 if is_avatar_or_logo else 85

    try:
        clean_bytes = await anyio.to_thread.run_sync(
            _process_image_bytes, raw_bytes, max_dim, webp_quality
        )
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image resolution is too large (max 8000x8000 px / 25 MP).",
        ) from exc
    except _AnimatedImageError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Animated images are not supported. Please upload a static JPG, PNG, or WebP.",
        ) from exc
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        SyntaxError,
        EOFError,
        TypeError,
        OverflowError,
        RuntimeError,
        struct.error,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or corrupted image file.",
        ) from exc

    key = f"{safe_subdir}/{uuid.uuid4().hex}.webp"

    if USE_R2_STORAGE:
        if not R2_PUBLIC_URL:
            _logger.critical("R2 storage is configured without R2_PUBLIC_URL; refusing upload.")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Image storage is misconfigured. Please contact the administrator.",
            )
        from botocore.exceptions import BotoCoreError, ClientError

        try:
            await anyio.to_thread.run_sync(_put_r2_object, key, clean_bytes)
        except (BotoCoreError, ClientError) as exc:
            _logger.warning("R2 upload error for %s: %s", key, exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Could not store uploaded photo right now. Please try again.",
            ) from exc
        return f"{R2_PUBLIC_URL}/{key}"

    if USE_SUPABASE_STORAGE:
        object_url = f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_STORAGE_BUCKET}/{key}"
        upload_headers = {
            **_supabase_headers(),
            "Content-Type": "image/webp",
            "x-upsert": "true",
            "Cache-Control": "31536000",
        }
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                if not _supabase_bucket_ready:
                    await _ensure_supabase_bucket(client)
                resp = await client.post(object_url, headers=upload_headers, content=clean_bytes)
                if resp.status_code == 404:
                    await _ensure_supabase_bucket(client, force=True)
                    resp = await client.post(object_url, headers=upload_headers, content=clean_bytes)
                if resp.status_code not in (200, 201):
                    _logger.warning("Supabase upload failed with HTTP %s for %s", resp.status_code, key)
                    raise HTTPException(
                        status_code=status.HTTP_502_BAD_GATEWAY,
                        detail="Could not store uploaded photo right now. Please try again.",
                    )
        except httpx.HTTPError as exc:
            _logger.warning("Supabase upload request error for %s: %s", key, exc.__class__.__name__)
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Could not store uploaded photo right now. Please try again.",
            ) from exc
        return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}/{key}"

    upload_root = UPLOAD_DIR.resolve()
    target_path = (upload_root / key).resolve()
    if not target_path.is_relative_to(upload_root):
        raise HTTPException(status_code=400, detail="Invalid upload path.")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_bytes(clean_bytes)
    return f"/uploads/{key}"


def delete_stored_image(image_path: str) -> None:
    """Safely remove stored uploaded images from R2, Supabase Storage, or local uploads."""
    if not image_path:
        return
    if USE_SUPABASE_STORAGE:
        supa_prefix = f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}/"
        if image_path.startswith(supa_prefix):
            key = image_path.removeprefix(supa_prefix)
            if not _STORAGE_KEY_RE.fullmatch(key):
                _logger.warning("Skipping Supabase delete for invalid key format.")
                return
            try:
                httpx.delete(
                    f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_STORAGE_BUCKET}/{key}",
                    headers=_supabase_headers(),
                    timeout=10,
                )
            except Exception as exc:
                _logger.warning("Supabase image delete failed for %s: %s", key, exc)
            return
    if USE_R2_STORAGE and R2_PUBLIC_URL:
        r2_prefix = f"{R2_PUBLIC_URL}/"
        if image_path.startswith(r2_prefix):
            key = image_path.removeprefix(r2_prefix)
            if not _STORAGE_KEY_RE.fullmatch(key):
                _logger.warning("Skipping R2 delete for invalid key format.")
                return
            try:
                _get_r2_client().delete_object(Bucket=R2_BUCKET_NAME, Key=key)
            except Exception as exc:
                _logger.warning("R2 image delete failed for %s: %s", key, exc)
            return
    if not image_path.startswith("/uploads/"):
        return
    rel = image_path.removeprefix("/uploads/")
    if USE_R2_STORAGE:
        if not _STORAGE_KEY_RE.fullmatch(rel):
            _logger.warning("Skipping R2 delete for invalid legacy key format.")
            return
        try:
            _get_r2_client().delete_object(Bucket=R2_BUCKET_NAME, Key=rel)
        except Exception as exc:
            _logger.warning("R2 image delete failed for %s: %s", rel, exc)
        return
    upload_root = UPLOAD_DIR.resolve()
    candidate = (upload_root / rel).resolve()
    if candidate.is_relative_to(upload_root) and candidate.is_file():
        candidate.unlink(missing_ok=True)
