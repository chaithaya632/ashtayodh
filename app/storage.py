import io
import uuid
from pathlib import Path
from fastapi import HTTPException, UploadFile, status
import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import (
    ALLOWED_IMAGE_EXTENSIONS,
    MAX_UPLOAD_BYTES,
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

_supabase_bucket_ready = False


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


async def _ensure_supabase_bucket(client: httpx.AsyncClient) -> None:
    global _supabase_bucket_ready
    if _supabase_bucket_ready or not USE_SUPABASE_STORAGE:
        return
    try:
        resp = await client.get(
            f"{SUPABASE_URL}/storage/v1/bucket/{SUPABASE_STORAGE_BUCKET}",
            headers=_supabase_headers(),
        )
        if resp.status_code == 404:
            await client.post(
                f"{SUPABASE_URL}/storage/v1/bucket",
                headers={**_supabase_headers(), "Content-Type": "application/json"},
                json={"id": SUPABASE_STORAGE_BUCKET, "name": SUPABASE_STORAGE_BUCKET, "public": True},
            )
    except Exception:
        pass
    _supabase_bucket_ready = True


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
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image exceeds the 5 MB size limit.",
        )

    is_avatar_or_logo = subdir in ("players", "logos")
    max_dim = (600, 600) if is_avatar_or_logo else (1600, 1600)
    webp_quality = 82 if is_avatar_or_logo else 85

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            normalized = ImageOps.exif_transpose(img).convert("RGB")
            normalized.thumbnail(max_dim, Image.Resampling.LANCZOS)
            out_buf = io.BytesIO()
            normalized.save(out_buf, format="WEBP", quality=webp_quality, method=4)
            clean_bytes = out_buf.getvalue()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or corrupted image file.",
        ) from exc

    safe_subdir = "".join(c for c in subdir if c.isalnum() or c in {"-", "_"}) or "general"
    key = f"{safe_subdir}/{uuid.uuid4().hex}.webp"

    if USE_R2_STORAGE:
        client = _get_r2_client()
        client.put_object(
            Bucket=R2_BUCKET_NAME,
            Key=key,
            Body=clean_bytes,
            ContentType="image/webp",
            CacheControl="public, max-age=31536000, immutable",
        )
        if R2_PUBLIC_URL:
            return f"{R2_PUBLIC_URL}/{key}"
        return f"/uploads/{key}"

    if USE_SUPABASE_STORAGE:
        object_url = f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_STORAGE_BUCKET}/{key}"
        upload_headers = {
            **_supabase_headers(),
            "Content-Type": "image/webp",
            "x-upsert": "true",
            "Cache-Control": "31536000",
        }
        async with httpx.AsyncClient(timeout=20) as client:
            if not _supabase_bucket_ready:
                await _ensure_supabase_bucket(client)
            resp = await client.post(object_url, headers=upload_headers, content=clean_bytes)
            if resp.status_code == 404:
                await _ensure_supabase_bucket(client)
                resp = await client.post(object_url, headers=upload_headers, content=clean_bytes)
            if resp.status_code not in (200, 201):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Could not store uploaded photo right now. Please try again.",
                )
        return f"{SUPABASE_URL}/storage/v1/object/public/{SUPABASE_STORAGE_BUCKET}/{key}"

    target_path = (UPLOAD_DIR / key).resolve()
    if not str(target_path).startswith(str(UPLOAD_DIR.resolve())):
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
            try:
                httpx.delete(
                    f"{SUPABASE_URL}/storage/v1/object/{SUPABASE_STORAGE_BUCKET}/{key}",
                    headers=_supabase_headers(),
                    timeout=10,
                )
            except Exception:
                pass
            return
    if not image_path.startswith("/uploads/"):
        return
    rel = image_path.removeprefix("/uploads/")
    if USE_R2_STORAGE:
        try:
            _get_r2_client().delete_object(Bucket=R2_BUCKET_NAME, Key=rel)
        except Exception:
            pass
        return
    candidate = (UPLOAD_DIR / rel).resolve()
    if str(candidate).startswith(str(UPLOAD_DIR.resolve())) and candidate.is_file():
        candidate.unlink(missing_ok=True)
