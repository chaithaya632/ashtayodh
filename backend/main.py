import hmac
import json
import logging
import math
import re
import threading
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote_plus, urlsplit
from xml.sax.saxutils import escape as xml_escape

import anyio
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.ai_enhance import AIConfigMissingError, AIProviderError, enhance_tab_content
from backend.config import (
    CANONICAL_BASE_URL,
    DISABLE_DOCS,
    GOOGLE_SITE_VERIFICATION,
    IS_HTTPS,
    IS_VERCEL,
    MAX_CLIENT_UPLOAD_MB_LABEL,
    MAX_UPLOAD_MB_LABEL,
    R2_PUBLIC_URL,
    STATIC_DIR,
    SUPABASE_URL,
    TEMPLATES_DIR,
    UPLOAD_DIR,
    USE_R2_STORAGE,
    USE_SUPABASE_STORAGE,
)
from backend.database import Base, SessionLocal, engine, get_db
from backend.models import (
    AdminUser,
    Event,
    Expense,
    Match,
    PlayerAccount,
    PlayerRegistration,
    SiteSetting,
    Slide,
    Tab,
    Team,
    TeamStat,
)
from backend.pdf import build_team_stats_pdf
from backend.security import (
    MAX_PASSWORD_CHARS,
    PLAYER_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_MAX_AGE,
    account_login_rate_limiter,
    ai_rate_limiter,
    create_player_session_token,
    create_session_token,
    generate_csrf_token,
    get_client_ip,
    get_current_admin,
    get_current_player,
    get_player_session_data,
    get_session_data,
    hash_password,
    ip_login_rate_limiter,
    is_valid_player_phone,
    login_rate_limiter,
    normalize_phone,
    normalize_roll_no,
    password_fingerprint,
    pdf_rate_limiter,
    registration_rate_limiter,
    require_admin,
    require_player,
    slugify,
    verify_csrf,
    verify_dummy_password,
    verify_password,
)
from backend.services import (
    APP_PUBLIC_TABLES,
    BRACKET_SLOTS,
    CIRCULAR_CATALOG_VERSION,
    DEFAULT_TICKER_SETTINGS,
    DEPARTMENT_OPTIONS,
    DEVELOPER_TEAM,
    MAX_EVENTS_PER_PLAYER,
    YEAR_OPTIONS,
    allowed_bracket_divisions_for_event,
    allowed_divisions_for_event,
    compute_finance_summary,
    compute_top_team_stats_from_teams,
    division_gender,
    division_label,
    enable_rls_on_tables,
    ensure_event_bracket_slots,
    ensure_player_password,
    ensure_schema_columns,
    event_supports_gender,
    get_event_spec_config,
    get_semi_final_team_ids,
    get_semi_final_team_ids_from_matches,
    get_setting,
    get_top_team_stats,
    is_finance_public,
    normalize_bracket_division,
    normalize_division,
    seed_initial_data,
    set_player_team_role,
    set_setting,
    set_total_budget,
    sort_team_players,
    sync_bracket_advancement,
    sync_circular_catalog,
    sync_team_leadership,
)
from backend.storage import delete_stored_image, save_uploaded_image


_logger = logging.getLogger(__name__)
_db_initialized = False
_db_init_lock = threading.Lock()

_DEFAULT_META_DESCRIPTION = (
    "ASHTAYODH 2026 — Official Intra Mural Sports Tournament portal for NRI College of Allied Health Care "
    "Sciences & Medical Laboratory Sciences (AHS & MLS / MLT), Chinakakani, Guntur Dist. (A.P.). Fixtures, "
    "cricket, kabaddi, volleyball, team stats, player registration & transparent finance."
)


def _build_csp_header() -> str:
    img_origins = ["'self'", "data:"]
    for raw_url in (R2_PUBLIC_URL, SUPABASE_URL):
        if raw_url:
            parts = urlsplit(raw_url)
            if parts.scheme in ("http", "https") and parts.netloc:
                origin = f"{parts.scheme}://{parts.netloc}"
                if origin not in img_origins:
                    img_origins.append(origin)
    return (
        "default-src 'self'; "
        f"img-src {' '.join(img_origins)}; "
        "media-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )


_CSP_HEADER = _build_csp_header()


def _ensure_db_initialized() -> None:
    global _db_initialized
    if _db_initialized:
        return
    with _db_init_lock:
        if _db_initialized:
            return
        is_sqlite = engine.url.drivername.startswith("sqlite")
        fast_ready = False
        unprotected: list[str] = []
        try:
            with engine.connect() as conn:
                has_event = conn.execute(text("SELECT id FROM events LIMIT 1")).first()
                conn.execute(text("SELECT session_version FROM admins LIMIT 1"))
                conn.execute(text("SELECT vice_captain, division, logo_url FROM teams LIMIT 1"))
                conn.execute(text("SELECT division FROM matches LIMIT 1"))
                conn.execute(text("SELECT gender, session_version FROM player_accounts LIMIT 1"))
                conn.execute(text("SELECT photo_url, gender FROM player_registrations LIMIT 1"))
                cat_row = conn.execute(
                    text("SELECT value FROM site_settings WHERE key = 'catalog_version' LIMIT 1")
                ).first()
                if not is_sqlite:
                    tbl_list = ", ".join(f"'{t}'" for t in APP_PUBLIC_TABLES)
                    unprotected = list(
                        conn.execute(
                            text(
                                "SELECT tablename FROM pg_tables "
                                "WHERE schemaname = 'public' AND rowsecurity = false "
                                f"AND tablename IN ({tbl_list})"
                            )
                        ).scalars().all()
                    )
                if has_event is not None and cat_row is not None and cat_row[0] == CIRCULAR_CATALOG_VERSION:
                    fast_ready = True
        except Exception:
            fast_ready = False

        if fast_ready and unprotected:
            enable_rls_on_tables(engine, unprotected)

        if not fast_ready:
            try:
                with engine.begin() as init_conn:
                    if not is_sqlite:
                        init_conn.execute(text("SET LOCAL lock_timeout = '5000'"))
                        init_conn.execute(text("SELECT pg_advisory_xact_lock(80417200)"))
                    Base.metadata.create_all(bind=init_conn)
                    ensure_schema_columns(engine, conn=init_conn)
                with SessionLocal() as db:
                    try:
                        seed_initial_data(db)
                    except IntegrityError:
                        db.rollback()
                with SessionLocal() as db:
                    sync_circular_catalog(db)
            except Exception as exc:
                _logger.warning("Database initialization encountered an error: %s", exc)
                raise
        _db_initialized = True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        await anyio.to_thread.run_sync(_ensure_db_initialized)
    except Exception:
        _logger.warning("Database initialization deferred at startup; will retry on first request.")
    yield


app = FastAPI(
    title="ASHTAYODH — NRI College Events & Finance Portal",
    docs_url=None if DISABLE_DOCS else "/docs",
    openapi_url=None if DISABLE_DOCS else "/openapi.json",
    redoc_url=None if DISABLE_DOCS else "/redoc",
    lifespan=lifespan,
)
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
if not USE_R2_STORAGE and not USE_SUPABASE_STORAGE:
    app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def _wants_json_error(request: Request) -> bool:
    path = request.url.path
    if path.startswith("/api/") or path.startswith("/partials/"):
        return True
    accept = (request.headers.get("accept") or "").lower()
    return "application/json" in accept and "text/html" not in accept


_ERROR_TITLES: dict[int, tuple[str, str]] = {
    400: ("INVALID REQUEST", "Please Check Your Submission"),
    401: ("SIGN IN REQUIRED", "Authentication Needed"),
    403: ("ACCESS RESTRICTED", "Request Could Not Be Authorized"),
    404: ("ARENA NOT FOUND", "This Page Has Left the Arena"),
    405: ("METHOD NOT ALLOWED", "Action Not Supported"),
    413: ("FILE TOO LARGE", "Image Exceeds Upload Limit"),
    422: ("VALIDATION ERROR", "Please Check Required Fields"),
    429: ("TOO MANY REQUESTS", "Please Wait a Few Minutes"),
    500: ("TEMPORARY ERROR", "Something Went Wrong"),
    502: ("UPSTREAM ERROR", "Service Temporarily Unavailable"),
    503: ("SERVICE BUSY", "Temporarily Unavailable"),
}


def _standalone_error_html(status_code: int, title: str, message: str) -> HTMLResponse:
    safe_title = xml_escape(title)
    safe_msg = xml_escape(message)
    return HTMLResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'/>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'/>"
        f"<title>Error {status_code} — ASHTAYODH</title>"
        "<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;"
        "background:linear-gradient(145deg,#581818,#281818);font-family:Poppins,system-ui,sans-serif;padding:24px;color:#281818;}"
        ".card{max-width:560px;width:100%;background:#FFFBEF;border:2px solid #FEBB60;border-radius:16px;padding:34px 26px;text-align:center;"
        "box-shadow:0 20px 50px rgba(0,0,0,.35);}h1{color:#902724;margin:8px 0 12px;font-size:24px;}"
        "p{margin:0 0 22px;line-height:1.55;font-size:14px;}.tag{font-size:11px;font-weight:700;letter-spacing:.14em;color:#B53522;text-transform:uppercase;}"
        "a{display:inline-block;padding:10px 18px;margin:4px;border-radius:10px;text-decoration:none;font-weight:700;font-size:13px;}"
        ".gold{background:#FEBB60;color:#281818;}.maroon{background:#902724;color:#FFFBEF;}</style></head>"
        f"<body><div class='card'><div class='tag'>ERROR {status_code}</div><h1>{safe_title}</h1>"
        f"<p>{safe_msg}</p><a class='gold' href='/'>← Back to Home</a><a class='maroon' href='/events'>Browse 8 Events</a>"
        "</div></body></html>",
        status_code=status_code,
    )


def _render_error_response(request: Request, status_code: int, message: str) -> Response:
    if _wants_json_error(request):
        return JSONResponse({"detail": message}, status_code=status_code)
    kicker, title = _ERROR_TITLES.get(status_code, ("PORTAL NOTICE", "Request Could Not Be Completed"))
    tpl_name = "404.html" if status_code == 404 and (TEMPLATES_DIR / "404.html").is_file() else "error.html"
    if (TEMPLATES_DIR / tpl_name).is_file():
        try:
            with SessionLocal() as db:
                admin = get_current_admin(request, db)
                ctx = _base_context(request, db, admin)
                ctx.update(
                    {
                        "active_slug": "",
                        "status_code": status_code,
                        "error_kicker": kicker,
                        "error_title": title,
                        "error_message": message,
                        "detail": message,
                    }
                )
                return templates.TemplateResponse(request, tpl_name, ctx, status_code=status_code)
        except Exception as render_exc:
            _logger.warning("Could not render %s template for %s: %s", tpl_name, status_code, render_exc)
    return _standalone_error_html(status_code, title, message)


def _apply_security_headers(request: Request, response: Response) -> Response:
    path = request.url.path
    is_static = path.startswith("/static/") or path == "/favicon.ico"
    has_session_cookie = bool(
        request.cookies.get(SESSION_COOKIE_NAME) or request.cookies.get(PLAYER_COOKIE_NAME)
    )
    is_private_path = (
        path.startswith("/admin")
        or path.startswith("/player")
        or path.startswith("/finance")
        or path.startswith("/api/finance")
        or path.startswith("/tabs")
        or path.startswith("/api/tabs")
    )
    if is_static and response.status_code in (200, 206):
        if "v=" in request.url.query:
            response.headers.setdefault(
                "Cache-Control",
                "public, max-age=86400, s-maxage=604800, stale-while-revalidate=604800",
            )
        else:
            response.headers.setdefault(
                "Cache-Control",
                "public, max-age=3600, s-maxage=86400, stale-while-revalidate=604800",
            )
    elif has_session_cookie or is_private_path:
        response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if IS_HTTPS:
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
    response.headers["Content-Security-Policy"] = _CSP_HEADER
    return response


@app.exception_handler(StarletteHTTPException)
async def custom_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if 300 <= exc.status_code < 400 or exc.status_code in (204, 304):
        return Response(status_code=exc.status_code, headers=dict(exc.headers or {}))
    if exc.status_code == 404 and (
        request.url.path.startswith("/static/") or request.url.path == "/favicon.ico"
    ):
        return PlainTextResponse("Not found", status_code=404)
    detail = str(exc.detail or _ERROR_TITLES.get(exc.status_code, ("", "Request could not be completed."))[1])
    if exc.status_code == 413:
        if IS_VERCEL:
            detail = (
                f"Uploaded file exceeds the {MAX_UPLOAD_MB_LABEL} MB server limit. "
                f"Please upload a JPG, PNG, or WebP image (browser auto-optimizes up to {MAX_CLIENT_UPLOAD_MB_LABEL} MB)."
            )
        else:
            detail = (
                f"Uploaded file is too large. Please upload a JPG, PNG, or WebP image up to "
                f"{MAX_CLIENT_UPLOAD_MB_LABEL} MB."
            )
    resp = _render_error_response(request, exc.status_code, detail)
    if exc.headers:
        for k, v in exc.headers.items():
            resp.headers.setdefault(k, v)
    return resp


@app.exception_handler(RequestValidationError)
async def custom_validation_exception_handler(request: Request, exc: RequestValidationError):
    if _wants_json_error(request):
        return JSONResponse({"detail": exc.errors()}, status_code=422)
    fields = []
    for err in exc.errors()[:4]:
        loc = " ".join(str(part) for part in err.get("loc", ()) if part not in ("body", "query", "path"))
        msg = str(err.get("msg", "Invalid value"))
        fields.append(f"{loc}: {msg}" if loc else msg)
    summary = "Please check your form details and try again."
    if fields:
        summary = f"Some fields need attention — {'; '.join(fields)}."
    return _render_error_response(request, 422, summary)


@app.exception_handler(Exception)
async def custom_unhandled_exception_handler(request: Request, exc: Exception):
    _logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    resp = _render_error_response(
        request,
        500,
        "Something went wrong while processing your request. The portal is still running safely — please go back and try again.",
    )
    return _apply_security_headers(request, resp)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    path = request.url.path
    is_static = path.startswith("/static/") or path == "/favicon.ico"
    if not is_static and not _db_initialized:
        try:
            await anyio.to_thread.run_sync(_ensure_db_initialized)
        except Exception:
            _logger.exception("Database initialization failed during request %s", path)
            return _apply_security_headers(
                request,
                _standalone_error_html(
                    503,
                    "Temporarily Unavailable",
                    "The portal is reconnecting to its database. Please wait a moment and refresh.",
                ),
            )
    response: Response = await call_next(request)
    return _apply_security_headers(request, response)


@app.api_route("/robots.txt", methods=["GET", "HEAD"], response_class=PlainTextResponse)
def robots_txt():
    body = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /player/dashboard\n"
        "Disallow: /api/\n"
        "Disallow: /partials/\n\n"
        f"Sitemap: {CANONICAL_BASE_URL}/sitemap.xml\n"
    )
    return PlainTextResponse(content=body)


@app.api_route("/sitemap.xml", methods=["GET", "HEAD"])
def sitemap_xml(db: Session = Depends(get_db)):
    paths = ["/", "/events", "/developers", "/player/register"]
    if is_finance_public(db):
        paths.append("/finance")
    for slug in db.scalars(select(Event.slug).order_by(Event.display_order, Event.id)).all():
        paths.append(f"/events/{slug}")
    for tab_slug in db.scalars(
        select(Tab.slug)
        .where(Tab.is_public.is_(True), Tab.is_fixed.is_(False))
        .order_by(Tab.display_order, Tab.id)
    ).all():
        paths.append(f"/tabs/{tab_slug}")

    urls_xml = "\n".join(
        f"  <url><loc>{xml_escape(CANONICAL_BASE_URL + p)}</loc></url>" for p in paths
    )
    xml_body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls_xml}\n"
        "</urlset>\n"
    )
    return Response(content=xml_body, media_type="application/xml; charset=utf-8")


@app.api_route("/googlea067bdf10602f4ff.html", methods=["GET", "HEAD"], include_in_schema=False)
def google_site_verification_file():
    return PlainTextResponse(
        content="google-site-verification: googlea067bdf10602f4ff.html",
        media_type="text/html; charset=utf-8",
    )


@app.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
def favicon_ico():
    icon_path = STATIC_DIR / "images" / "favicon.ico"
    if not icon_path.is_file():
        raise HTTPException(status_code=404, detail="Favicon not found.")
    return FileResponse(icon_path, media_type="image/x-icon")


_SLOT_ORDER = {slot: idx for idx, (_, slot) in enumerate(BRACKET_SLOTS)}


def _bound_int(value: int, lo: int = 0, hi: int = 1_000_000) -> int:
    return max(lo, min(hi, int(value)))


def _sanitize_notice(value: str, max_len: int = 240) -> str:
    return re.sub(r"[\r\n\t]+", " ", value or "").strip()[:max_len]


def _load_event_with_bracket_data(db: Session, slug: str) -> Event | None:
    return db.scalars(
        select(Event)
        .where(Event.slug == slug)
        .options(
            selectinload(Event.teams).selectinload(Team.stats),
            selectinload(Event.teams).selectinload(Team.players),
            selectinload(Event.matches),
        )
    ).first()


def _lightweight_event_brackets(events: list[Event]) -> dict[str, dict]:
    brackets: dict[str, dict] = {}
    for ev in events:
        allowed = allowed_bracket_divisions_for_event(ev.slug)
        brackets[ev.slug] = {
            "allowed_divisions": allowed,
            "active_division": allowed[0] if allowed else "boys",
        }
    return brackets


def _build_event_bracket_context(
    db: Session,
    event: Event,
    preloaded: bool = False,
    division: str | None = None,
    allow_write: bool = False,
) -> dict:
    div = normalize_bracket_division(division, event.slug)
    allowed_divisions = allowed_bracket_divisions_for_event(event.slug)
    div_teams = [t for t in event.teams if getattr(t, "division", "boys") == div]
    div_matches = [m for m in event.matches if getattr(m, "division", "boys") == div]
    if allow_write:
        matches = sync_bracket_advancement(db, event.id, division=div)
    elif preloaded:
        matches = sorted(div_matches, key=lambda m: _SLOT_ORDER.get(m.match_slot, 99))
    else:
        rows = db.scalars(
            select(Match).where(Match.event_id == event.id, Match.division == div)
        ).all()
        matches = sorted(rows, key=lambda m: _SLOT_ORDER.get(m.match_slot, 99))
    teams_by_id = {t.id: t for t in div_teams}
    by_slot = {m.match_slot: m for m in matches}
    semi_team_ids = get_semi_final_team_ids_from_matches(matches)
    final_match = by_slot.get("FINAL")
    champion = teams_by_id.get(final_match.winner_id) if final_match and final_match.winner_id else None
    top_stats = compute_top_team_stats_from_teams(div_teams)
    default_team = champion or (div_teams[0] if div_teams else None)
    return {
        "event": event,
        "teams": div_teams,
        "all_teams": event.teams,
        "active_division": div,
        "allowed_divisions": allowed_divisions,
        "teams_by_id": teams_by_id,
        "by_slot": by_slot,
        "semi_team_ids": semi_team_ids,
        "champion": champion,
        "top_stats": top_stats,
        "default_team": default_team,
        "default_photos": _parse_photos(default_team) if default_team else [],
        "default_extra": _parse_extra(default_team.stats) if default_team else {},
    }


def _base_context(
    request: Request,
    db: Session,
    admin: AdminUser | None,
    player: PlayerAccount | None = None,
    show_bg_video: bool = False,
) -> dict:
    session_data = get_session_data(request)
    player_session = get_player_session_data(request)
    resolved_player = player
    if resolved_player is None and player_session:
        resolved_player = get_current_player(request, db)

    settings_map = {row.key: row.value for row in db.scalars(select(SiteSetting)).all()}
    finance_public = settings_map.get("finance_is_public", "true").lower() == "true"

    all_tabs = db.scalars(select(Tab).order_by(Tab.display_order, Tab.id)).all()
    visible_tabs = []
    for tab in all_tabs:
        if tab.slug == "finance" and not finance_public and not admin:
            continue
        if not tab.is_public and not admin:
            continue
        visible_tabs.append(tab)

    # Lightweight nav query: only Event metadata, never eager-loading all teams/stats/players/matches
    events_nav = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    custom_tabs = [t for t in visible_tabs if not t.is_fixed]

    return {
        "request": request,
        "admin": admin,
        "player": resolved_player,
        "csrf_token": session_data["csrf"] if (session_data and admin) else "",
        "player_csrf_token": player_session["csrf"] if (player_session and resolved_player) else "",
        "show_bg_video": show_bg_video,
        "nav_tabs": visible_tabs,
        "custom_tabs": custom_tabs,
        "nav_events": events_nav,
        "events_nav": events_nav,
        "event_brackets": {},
        "canonical_base_url": CANONICAL_BASE_URL,
        "canonical_url": f"{CANONICAL_BASE_URL}{request.url.path}",
        "og_image_url": f"{CANONICAL_BASE_URL}/static/images/og-cover.jpg?v=1",
        "meta_description": _DEFAULT_META_DESCRIPTION,
        "google_site_verification": GOOGLE_SITE_VERIFICATION,
        "max_upload_mb": MAX_CLIENT_UPLOAD_MB_LABEL,
        "finance_is_public": finance_public,
        "college_name": settings_map.get("college_name", "NRI Institute of Technology"),
        "festival_title": settings_map.get("festival_title", "ASHTAYODH"),
        "festival_subtitle": settings_map.get(
            "festival_subtitle", "NRI College Cultural & Sports Epic • Events & Finance Portal"
        ),
        "footer_address": settings_map.get("footer_address", "NRI College Campus"),
        "footer_phone": settings_map.get("footer_phone", "+91 866 246 9666"),
        "footer_email": settings_map.get("footer_email", "ashtayodh@nri-events.edu.in"),
        "ticker_badge_1": settings_map.get("ticker_badge_1", DEFAULT_TICKER_SETTINGS["ticker_badge_1"]),
        "ticker_text_1": settings_map.get("ticker_text_1", DEFAULT_TICKER_SETTINGS["ticker_text_1"]),
        "ticker_badge_2": settings_map.get("ticker_badge_2", DEFAULT_TICKER_SETTINGS["ticker_badge_2"]),
        "ticker_text_2": settings_map.get("ticker_text_2", DEFAULT_TICKER_SETTINGS["ticker_text_2"]),
    }


def _tab_href(tab: Tab) -> str:
    if tab.slug == "finance":
        return "/finance"
    if tab.slug == "events":
        return "/events"
    return f"/tabs/{tab.slug}"


templates.env.globals["tab_href"] = _tab_href


def _assert_csrf(request: Request, csrf_token: str | None) -> None:
    if not verify_csrf(get_session_data(request), csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")


def _parse_photos(team: Team) -> list[str]:
    try:
        data = json.loads(team.photos_json or "[]")
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _parse_extra(stat: TeamStat | None) -> dict:
    if not stat or not stat.extra_json:
        return {}
    try:
        data = json.loads(stat.extra_json)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


templates.env.globals["parse_photos"] = _parse_photos
templates.env.globals["parse_extra"] = _parse_extra
templates.env.globals["sort_team_players"] = sort_team_players
templates.env.globals["division_label"] = division_label
templates.env.globals["developer_team"] = DEVELOPER_TEAM


# =============================================================================
# Public HTML Pages
# =============================================================================
@app.get("/", response_class=HTMLResponse)
def home_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    slides = db.scalars(
        select(Slide).where(Slide.active.is_(True)).order_by(Slide.display_order, Slide.id)
    ).all()
    ctx = _base_context(request, db, admin)
    events = ctx["nav_events"]
    finance_summary = (
        compute_finance_summary(db) if (ctx["finance_is_public"] or admin) else None
    )
    active_bracket = None
    if events:
        first_event = _load_event_with_bracket_data(db, events[0].slug)
        if first_event:
            active_bracket = _build_event_bracket_context(db, first_event, preloaded=True, allow_write=False)
    ctx.update(
        {
            "slides": slides,
            "events": events,
            "event_brackets": _lightweight_event_brackets(events),
            "finance_summary": finance_summary,
            "active_event_ctx": active_bracket,
            "active_slug": "",
        }
    )
    return templates.TemplateResponse(request, "home.html", ctx)


@app.get("/partials/event/{slug}", response_class=HTMLResponse)
def partial_event_stage(
    slug: str,
    request: Request,
    division: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    event = _load_event_with_bracket_data(db, slug)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    ev_ctx = _build_event_bracket_context(
        db, event, preloaded=True, division=division or None, allow_write=False
    )
    return templates.TemplateResponse(
        request,
        "partials/event_stage.html",
        {"request": request, "admin": admin, **ev_ctx},
    )


@app.get("/partials/events/{slug}/teams/{team_id}/stats", response_class=HTMLResponse)
def partial_team_stats(
    slug: str,
    team_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.stats), selectinload(Team.players))
    ).first()
    if not event or not team or team.event_id != event.id:
        raise HTTPException(status_code=404, detail="Team not found.")
    top_stats = get_top_team_stats(db, event.id, division=team.division)
    return templates.TemplateResponse(
        request,
        "partials/team_stats_modal.html",
        {
            "request": request,
            "event": event,
            "team": team,
            "photos": _parse_photos(team),
            "extra": _parse_extra(team.stats),
            "top_stats": top_stats,
        },
    )


@app.get("/finance", response_class=HTMLResponse)
def finance_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    if not is_finance_public(db) and not admin:
        ctx = _base_context(request, db, admin)
        ctx.update({"active_slug": "finance"})
        return templates.TemplateResponse(request, "finance_private.html", ctx, status_code=403)
    summary = compute_finance_summary(db)
    ctx = _base_context(request, db, admin)
    ctx.update({"summary": summary, "active_slug": "finance"})
    return templates.TemplateResponse(request, "finance.html", ctx)


@app.get("/events", response_class=HTMLResponse)
def events_index_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    ctx = _base_context(request, db, admin)
    events = ctx["nav_events"]
    ctx.update(
        {
            "events": events,
            "event_brackets": _lightweight_event_brackets(events),
            "active_slug": "events",
        }
    )
    return templates.TemplateResponse(request, "events.html", ctx)


@app.get("/events/{slug}", response_class=HTMLResponse)
def event_detail_page(
    slug: str,
    request: Request,
    division: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    event = _load_event_with_bracket_data(db, slug)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    ev_ctx = _build_event_bracket_context(
        db, event, preloaded=True, division=division or None, allow_write=False
    )
    ctx = _base_context(request, db, admin)
    ctx.update({**ev_ctx, "active_slug": "events"})
    return templates.TemplateResponse(request, "event_detail.html", ctx)


@app.get("/events/{slug}/teams/{team_id}", response_class=HTMLResponse)
def team_detail_page(
    slug: str,
    team_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.stats), selectinload(Team.players))
    ).first()
    if not event or not team or team.event_id != event.id:
        raise HTTPException(status_code=404, detail="Team not found.")
    semi_team_ids = get_semi_final_team_ids(db, event.id, division=team.division)
    ctx = _base_context(request, db, admin)
    ctx.update(
        {
            "event": event,
            "team": team,
            "photos": _parse_photos(team),
            "is_semifinalist": team.id in semi_team_ids,
            "active_slug": "events",
        }
    )
    return templates.TemplateResponse(request, "team_detail.html", ctx)


@app.get("/events/{slug}/teams/{team_id}/stats", response_class=HTMLResponse)
def team_stats_page(
    slug: str,
    team_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.stats), selectinload(Team.players))
    ).first()
    if not event or not team or team.event_id != event.id:
        raise HTTPException(status_code=404, detail="Team not found.")
    top_stats = get_top_team_stats(db, event.id, division=team.division)
    ctx = _base_context(request, db, admin)
    ctx.update(
        {
            "event": event,
            "team": team,
            "extra": _parse_extra(team.stats),
            "top_stats": top_stats,
            "active_slug": "events",
        }
    )
    return templates.TemplateResponse(request, "team_stats.html", ctx)


@app.get("/events/{slug}/teams/{team_id}/stats.pdf")
def download_team_stats_pdf(
    slug: str,
    team_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    if not pdf_rate_limiter.check_and_record(ip):
        raise HTTPException(status_code=429, detail="Too many PDF requests. Please wait a minute.")
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.stats), selectinload(Team.players))
    ).first()
    if not event or not team or team.event_id != event.id:
        raise HTTPException(status_code=404, detail="Team not found.")
    top_stats = get_top_team_stats(db, event.id, division=team.division)
    pdf_bytes = build_team_stats_pdf(event, team, top_stats)
    safe_name = f"{slugify(event.slug)}-{slugify(team.name)}-stats.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@app.get("/developers", response_class=HTMLResponse)
def developers_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    ctx = _base_context(request, db, admin)
    ctx.update({"active_slug": "developers"})
    return templates.TemplateResponse(request, "developers.html", ctx)


@app.get("/tabs/{slug}", response_class=HTMLResponse)
def custom_tab_page(
    slug: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    if slug == "finance":
        return RedirectResponse(url="/finance", status_code=302)
    if slug == "events":
        return RedirectResponse(url="/events", status_code=302)
    tab = db.scalars(select(Tab).where(Tab.slug == slug)).first()
    if not tab:
        raise HTTPException(status_code=404, detail="Tab not found.")
    if not tab.is_public and not admin:
        raise HTTPException(status_code=403, detail="This tab is currently private.")
    ctx = _base_context(request, db, admin)
    ctx.update({"tab": tab, "active_slug": tab.slug})
    return templates.TemplateResponse(request, "custom_tab.html", ctx)


# =============================================================================
# Public JSON API (All core tables output as JSON)
# =============================================================================
@app.get("/api/tabs")
def api_tabs(
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    tabs = db.scalars(select(Tab).order_by(Tab.display_order, Tab.id)).all()
    finance_pub = is_finance_public(db)
    return [
        {
            "id": t.id,
            "title": t.title,
            "slug": t.slug,
            "order": t.display_order,
            "is_fixed": t.is_fixed,
            "is_public": t.is_public,
            "content": t.content,
        }
        for t in tabs
        if admin or (t.is_public and (t.slug != "finance" or finance_pub))
    ]


@app.get("/api/slides")
def api_slides(db: Session = Depends(get_db)):
    slides = db.scalars(select(Slide).where(Slide.active.is_(True)).order_by(Slide.display_order, Slide.id)).all()
    return [
        {
            "id": s.id,
            "image_path": s.image_path,
            "title": s.title,
            "caption": s.caption,
            "order": s.display_order,
            "active": s.active,
        }
        for s in slides
    ]


@app.get("/api/finance")
def api_finance(
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    if not is_finance_public(db) and not admin:
        raise HTTPException(status_code=403, detail="Finance ledger is set to private by admin.")
    summary = compute_finance_summary(db)
    return {
        "is_public": is_finance_public(db),
        "total_budget": summary["total_budget"],
        "total_spent": summary["total_spent"],
        "balance": summary["balance"],
        "expenses": [
            {
                "id": e.id,
                "title": e.title,
                "entry_type": e.entry_type,
                "amount": e.amount,
                "note": e.note,
                "date": e.expense_date,
            }
            for e in summary["entries"]
        ],
    }


@app.get("/api/events")
def api_events(db: Session = Depends(get_db)):
    events = db.scalars(
        select(Event).options(selectinload(Event.teams)).order_by(Event.display_order, Event.id)
    ).all()
    return [
        {
            "id": e.id,
            "name": e.name,
            "slug": e.slug,
            "subtitle": e.subtitle,
            "description": e.description,
            "order": e.display_order,
            "team_count": len(e.teams),
        }
        for e in events
    ]


@app.get("/api/events/{slug}/bracket")
def api_event_bracket(slug: str, division: str = "", db: Session = Depends(get_db)):
    event = db.scalars(
        select(Event)
        .where(Event.slug == slug)
        .options(selectinload(Event.teams), selectinload(Event.matches))
    ).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    div = normalize_bracket_division(division or None, event.slug)
    div_matches = [m for m in event.matches if getattr(m, "division", "boys") == div]
    matches = sorted(div_matches, key=lambda m: _SLOT_ORDER.get(m.match_slot, 99))
    div_teams = [t for t in event.teams if getattr(t, "division", "boys") == div]
    return {
        "event": {
            "id": event.id,
            "name": event.name,
            "slug": event.slug,
            "division": div,
            "division_label": division_label(div),
            "allowed_divisions": list(allowed_bracket_divisions_for_event(event.slug)),
        },
        "teams": [
            {
                "id": t.id,
                "name": t.name,
                "division": t.division,
                "logo_url": t.logo_url,
                "captain": t.captain,
                "details": t.details,
                "photos": _parse_photos(t),
            }
            for t in div_teams
        ],
        "matches": [
            {
                "id": m.id,
                "division": m.division,
                "round": m.round_name,
                "match_slot": m.match_slot,
                "team1_id": m.team1_id,
                "team2_id": m.team2_id,
                "score": m.score,
                "winner_id": m.winner_id,
            }
            for m in matches
        ],
    }


@app.get("/api/events/{slug}/teams/{team_id}/stats")
def api_team_stats(slug: str, team_id: int, db: Session = Depends(get_db)):
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(selectinload(Team.stats), selectinload(Team.players))
    ).first()
    if not event or not team or team.event_id != event.id:
        raise HTTPException(status_code=404, detail="Team not found.")
    st = team.stats
    top_stats = get_top_team_stats(db, event.id, division=team.division)
    ordered_players = sort_team_players(team.players)
    return {
        "team": {
            "id": team.id,
            "name": team.name,
            "division": team.division,
            "captain": team.captain,
            "vice_captain": team.vice_captain,
            "details": team.details,
            "logo_url": team.logo_url,
            "played": st.played if st else 0,
            "won": st.won if st else 0,
            "lost": st.lost if st else 0,
            "points": st.points if st else 0,
            "extra": _parse_extra(st),
            "players": [
                {
                    "id": p.id,
                    "roll_no": p.roll_no,
                    "full_name": p.full_name,
                    "year": p.year,
                    "department": p.department,
                    "gender": p.gender,
                    "player_spec": p.player_spec,
                    "secondary_spec": p.secondary_spec,
                    "team_role": p.team_role,
                    "photo_url": p.photo_url,
                }
                for p in ordered_players
            ],
        },
        "top_teams": [
            {
                "team_id": item["team"].id,
                "name": item["team"].name,
                "captain": item["team"].captain,
                "vice_captain": item["team"].vice_captain,
                "details": item["team"].details,
                "played": item["played"],
                "won": item["won"],
                "lost": item["lost"],
                "points": item["points"],
                "player_count": len(item.get("players", [])),
            }
            for item in top_stats
        ],
    }


# =============================================================================
# Public Player Event Registration & Player Login Portal
# =============================================================================
def _get_account_registrations(db: Session, account_id: int) -> list[PlayerRegistration]:
    """Load registrations for a player account with event metadata, ordered oldest-first."""
    return list(
        db.scalars(
            select(PlayerRegistration)
            .where(PlayerRegistration.account_id == account_id)
            .options(selectinload(PlayerRegistration.event))
            .order_by(PlayerRegistration.id.asc())
        ).all()
    )


def _get_account_saved_photo(registrations: list[PlayerRegistration]) -> str:
    """Return the newest non-empty photo_url across registrations, or empty string."""
    for reg in reversed(registrations):
        url = (reg.photo_url or "").strip()
        if url:
            return url
    return ""


def _prefill_player_context(db: Session, current_player: PlayerAccount | None) -> dict:
    """Build registration prefill metadata and slot counts for an authenticated player."""
    if not current_player:
        return {
            "existing_reg_slugs": set(),
            "existing_reg_count": 0,
            "existing_photo_url": "",
            "locked_gender": "",
            "prefill_form_data": {},
        }
    regs = _get_account_registrations(db, current_player.id)
    existing_reg_slugs = {r.event.slug for r in regs if r.event}
    existing_reg_count = len(regs)
    existing_photo_url = _get_account_saved_photo(regs)
    raw_gender = (current_player.gender or "").strip().lower()
    locked_gender = raw_gender if existing_reg_count > 0 and raw_gender in ("boys", "girls") else ""
    return {
        "existing_reg_slugs": existing_reg_slugs,
        "existing_reg_count": existing_reg_count,
        "existing_photo_url": existing_photo_url,
        "locked_gender": locked_gender,
        "prefill_form_data": {
            "roll_no": current_player.roll_no,
            "full_name": current_player.full_name,
            "gender": current_player.gender,
            "year": current_player.year,
            "department": current_player.department,
            "phone": current_player.phone,
        },
    }


def _render_register_step2(
    request: Request,
    db: Session,
    admin: AdminUser | None,
    current_player: PlayerAccount | None,
    selected_events: list[Event],
    allowed_genders: tuple[str, ...],
    selected_gender: str,
    error_msg: str,
    prefill: dict,
    form_values: dict | None = None,
    success_regs: list[PlayerRegistration] | None = None,
    account_all_regs: list[PlayerRegistration] | None = None,
    is_multi_submit: bool = False,
    status_code: int = 200,
) -> HTMLResponse:
    """Render Step 2 of player registration for one or more selected events."""
    existing_count = prefill["existing_reg_count"]
    effective_count = len(account_all_regs) if account_all_regs else existing_count
    ctx = _base_context(request, db, admin, player=current_player, show_bg_video=True)
    ctx.update(
        {
            "step": 2,
            "selected_events": selected_events,
            "selected_event": selected_events[0],
            "event_specs": {ev.slug: get_event_spec_config(ev.slug) for ev in selected_events},
            "spec_cfg": get_event_spec_config(selected_events[0].slug),
            "allowed_genders": allowed_genders,
            "selected_gender": selected_gender,
            "year_options": YEAR_OPTIONS,
            "department_options": DEPARTMENT_OPTIONS,
            "error": error_msg,
            "success_regs": success_regs,
            "success_reg": success_regs[0] if success_regs else None,
            "account_all_regs": account_all_regs or [],
            "is_multi_submit": is_multi_submit,
            "max_events_per_player": MAX_EVENTS_PER_PLAYER,
            "existing_reg_slugs": sorted(prefill["existing_reg_slugs"]),
            "existing_reg_count": existing_count,
            "remaining_slots": max(0, MAX_EVENTS_PER_PLAYER - effective_count),
            "existing_photo_url": prefill["existing_photo_url"],
            "locked_gender": prefill["locked_gender"],
            "form_data": form_values if form_values is not None else {},
            "active_slug": "player-register",
        }
    )
    return templates.TemplateResponse(request, "player_register.html", ctx, status_code=status_code)


def _render_register_step1(
    request: Request,
    db: Session,
    admin: AdminUser | None,
    current_player: PlayerAccount | None,
    selected_gender: str,
    prefill: dict,
    error_msg: str = "",
    status_code: int = 200,
) -> HTMLResponse:
    """Render Step 1 event selection grid for player registration."""
    all_events = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    if selected_gender:
        events = [ev for ev in all_events if event_supports_gender(ev.slug, selected_gender)]
    else:
        events = all_events
    existing_count = prefill["existing_reg_count"]
    ctx = _base_context(request, db, admin, player=current_player, show_bg_video=True)
    ctx.update(
        {
            "step": 1,
            "events": events,
            "selected_gender": selected_gender,
            "event_genders": {ev.slug: allowed_divisions_for_event(ev.slug) for ev in all_events},
            "event_specs": {ev.slug: get_event_spec_config(ev.slug) for ev in events},
            "max_events_per_player": MAX_EVENTS_PER_PLAYER,
            "existing_reg_slugs": sorted(prefill["existing_reg_slugs"]),
            "existing_reg_count": existing_count,
            "remaining_slots": max(0, MAX_EVENTS_PER_PLAYER - existing_count),
            "existing_photo_url": prefill["existing_photo_url"],
            "locked_gender": prefill["locked_gender"],
            "error": error_msg,
            "active_slug": "player-register",
        }
    )
    return templates.TemplateResponse(request, "player_register.html", ctx, status_code=status_code)


@app.get("/player/register", response_class=HTMLResponse)
def player_register_select_event(
    request: Request,
    event: str = "",
    gender: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    prefill = _prefill_player_context(db, current_player)
    locked_gender = prefill["locked_gender"]
    selected_gender = gender.strip().lower()
    if selected_gender not in ("boys", "girls"):
        selected_gender = ""
    if locked_gender:
        selected_gender = locked_gender
    if event.strip():
        target = db.scalars(select(Event).where(Event.slug == event.strip())).first()
        if target:
            gq = f"?gender={selected_gender}" if selected_gender else ""
            return RedirectResponse(url=f"/player/register/{target.slug}{gq}", status_code=302)
    return _render_register_step1(
        request=request,
        db=db,
        admin=admin,
        current_player=current_player,
        selected_gender=selected_gender,
        prefill=prefill,
    )


def _dedupe_event_slugs(raw_values: list[str]) -> list[str]:
    """Extract unique clean event slugs while preserving selection order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for raw in raw_values:
        for part in raw.split(","):
            slug = part.strip().lower()
            if slug and slug not in seen:
                seen.add(slug)
                ordered.append(slug)
    return ordered


@app.get("/player/register/multi", response_class=HTMLResponse)
def player_register_multi_form(
    request: Request,
    events: Annotated[list[str], Query()] = [],
    gender: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    clean_slugs = _dedupe_event_slugs(events)
    if not clean_slugs:
        return RedirectResponse(url="/player/register", status_code=303)

    db_events = db.scalars(select(Event).where(Event.slug.in_(clean_slugs))).all()
    by_slug = {ev.slug: ev for ev in db_events}
    selected_events = [by_slug[s] for s in clean_slugs if s in by_slug]
    if not selected_events:
        return RedirectResponse(url="/player/register", status_code=303)

    prefill = _prefill_player_context(db, current_player)
    locked_gender = prefill["locked_gender"]
    existing_count = prefill["existing_reg_count"]
    existing_slugs = prefill["existing_reg_slugs"]
    remaining_slots = max(0, MAX_EVENTS_PER_PLAYER - existing_count)
    clean_gender = gender.strip().lower()

    error_msg = ""
    if len(selected_events) > MAX_EVENTS_PER_PLAYER:
        selected_events = selected_events[:MAX_EVENTS_PER_PLAYER]
        error_msg = f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student."

    allowed_genders = [
        g
        for g in ("boys", "girls")
        if all(event_supports_gender(ev.slug, g) for ev in selected_events)
    ]

    if not error_msg:
        if not allowed_genders:
            error_msg = (
                "Selected events include both Boys-only and Girls-only competitions. "
                "Please pick events open for one category."
            )
        elif locked_gender and locked_gender not in allowed_genders:
            error_msg = (
                f"Your Roll Number is in the {locked_gender.title()} division; "
                f"one or more selected events are not open for {locked_gender.title()}."
            )
        else:
            already_registered = [ev.name for ev in selected_events if ev.slug in existing_slugs]
            if already_registered:
                error_msg = f"You are already registered for {', '.join(already_registered)}."
            elif current_player and existing_count + len(selected_events) > MAX_EVENTS_PER_PLAYER:
                error_msg = (
                    f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student. "
                    f"You already have {existing_count} registered event(s) and can add up to {remaining_slots} more."
                )
            elif clean_gender in ("boys", "girls") and clean_gender not in allowed_genders:
                allowed_label = "Boys" if allowed_genders == ["boys"] else "Girls"
                error_msg = f"Selected events are open strictly for the {allowed_label} division."

    if locked_gender and locked_gender in allowed_genders:
        selected_gender = locked_gender
    elif clean_gender in allowed_genders:
        selected_gender = clean_gender
    elif len(allowed_genders) == 1:
        selected_gender = allowed_genders[0]
    else:
        selected_gender = ""

    form_data = dict(prefill["prefill_form_data"])
    if selected_gender:
        form_data["gender"] = selected_gender
    elif not form_data.get("gender"):
        form_data.pop("gender", None)
    form_data.setdefault("spec_by_slug", {})
    form_data.setdefault("sec_by_slug", {})

    return _render_register_step2(
        request=request,
        db=db,
        admin=admin,
        current_player=current_player,
        selected_events=selected_events,
        allowed_genders=tuple(allowed_genders),
        selected_gender=selected_gender,
        error_msg=error_msg,
        prefill=prefill,
        form_values=form_data,
    )


@app.get("/player/register/{event_slug}", response_class=HTMLResponse)
def player_register_event_form(
    event_slug: str,
    request: Request,
    gender: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    event = db.scalars(select(Event).where(Event.slug == event_slug)).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    prefill = _prefill_player_context(db, current_player)
    locked_gender = prefill["locked_gender"]
    allowed_genders = allowed_divisions_for_event(event.slug)
    clean_gender = gender.strip().lower()
    error_msg = ""

    if locked_gender and locked_gender not in allowed_genders:
        error_msg = (
            f"Your Roll Number is in the {locked_gender.title()} division; "
            f"{event.name} is not open for {locked_gender.title()}."
        )
        selected_gender = allowed_genders[0]
    elif clean_gender in ("boys", "girls") and clean_gender not in allowed_genders:
        allowed_label = "Boys" if allowed_genders == ("boys",) else "Girls"
        error_msg = f"{event.name} is open strictly for the {allowed_label} division."
        selected_gender = locked_gender if locked_gender in allowed_genders else allowed_genders[0]
    elif locked_gender in allowed_genders:
        selected_gender = locked_gender
    elif clean_gender in allowed_genders:
        selected_gender = clean_gender
    else:
        selected_gender = allowed_genders[0] if len(allowed_genders) == 1 else ""

    if not error_msg and current_player:
        if event.slug in prefill["existing_reg_slugs"]:
            error_msg = f"Roll Number {current_player.roll_no} is already registered for {event.name}."
        elif prefill["existing_reg_count"] >= MAX_EVENTS_PER_PLAYER:
            error_msg = (
                f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student. "
                f"Roll Number {current_player.roll_no} already has {prefill['existing_reg_count']} registered events."
            )

    form_data = dict(prefill["prefill_form_data"])
    if selected_gender:
        form_data["gender"] = selected_gender
    elif not form_data.get("gender"):
        form_data.pop("gender", None)
    form_data.setdefault("spec_by_slug", {})
    form_data.setdefault("sec_by_slug", {})

    return _render_register_step2(
        request=request,
        db=db,
        admin=admin,
        current_player=current_player,
        selected_events=[event],
        allowed_genders=allowed_genders,
        selected_gender=selected_gender,
        error_msg=error_msg,
        prefill=prefill,
        form_values=form_data,
    )


def _verify_player_password(account: PlayerAccount, raw_password: str) -> bool:
    """Verify a player's submitted password or non-custom normalized phone equivalent."""
    clean_pw = (raw_password or "").strip()
    if not account.password_hash or not clean_pw or len(clean_pw) > MAX_PASSWORD_CHARS:
        return False
    if verify_password(account.password_hash, clean_pw):
        return True
    if not account.password_is_custom:
        norm_pw = normalize_phone(raw_password)
        if norm_pw and norm_pw != clean_pw:
            return verify_password(account.password_hash, norm_pw)
    return False


def _extract_form_str(form, *keys: str) -> str:
    """Return the first non-empty string field among keys, else the first string value."""
    first_str = ""
    for key in keys:
        val = form.get(key)
        if isinstance(val, str):
            if val.strip():
                return val
            if not first_str:
                first_str = val
    return first_str


async def _handle_player_registration_submit(
    *,
    request: Request,
    target_events: list[Event],
    per_event_specs: dict[str, tuple[str, str]],
    roll_no: str,
    full_name: str,
    year: str,
    department: str,
    gender: str,
    phone: str,
    photo: StarletteUploadFile | None,
    db: Session,
    admin: AdminUser | None,
    current_player: PlayerAccount | None,
    is_multi_route: bool = False,
    has_invalid_slugs: bool = False,
) -> HTMLResponse:
    """Validate, verify ownership, reuse/save photo, and commit 1..8 event registrations."""
    allowed_genders = tuple(
        g
        for g in ("boys", "girls")
        if target_events and all(event_supports_gender(ev.slug, g) for ev in target_events)
    )
    clean_roll = normalize_roll_no(roll_no)[:40]
    clean_name = full_name.strip()[:120]
    clean_gender = gender.strip().lower()
    if not clean_gender and len(allowed_genders) == 1:
        clean_gender = allowed_genders[0]
    clean_year = year.strip()[:30]
    clean_dept = department.strip()[:60]
    raw_phone = phone.strip()[:30]
    clean_phone = normalize_phone(phone)

    spec_by_slug: dict[str, str] = {}
    sec_by_slug: dict[str, str] = {}
    for ev in target_events:
        raw_spec, raw_sec = per_event_specs.get(ev.slug, ("", ""))
        spec_by_slug[ev.slug] = raw_spec.strip()[:120]
        sec_by_slug[ev.slug] = raw_sec.strip()[:120]

    form_data: dict = {
        "roll_no": clean_roll,
        "full_name": clean_name,
        "gender": clean_gender,
        "year": clean_year,
        "department": clean_dept,
        "phone": raw_phone,
        "spec_by_slug": spec_by_slug,
        "sec_by_slug": sec_by_slug,
    }
    if len(target_events) == 1:
        only_slug = target_events[0].slug
        form_data["player_spec"] = spec_by_slug[only_slug]
        form_data["secondary_spec"] = sec_by_slug[only_slug]

    error_msg = ""
    error_status = 400
    if not target_events:
        error_msg = "Please select at least one valid event to register."
    elif has_invalid_slugs:
        error_msg = "One or more selected events were not found."
    elif len(target_events) > MAX_EVENTS_PER_PLAYER:
        error_msg = f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student."
    elif not allowed_genders:
        error_msg = (
            "Selected events include both Boys-only and Girls-only competitions. "
            "Please pick events open for one category."
        )
    elif clean_gender not in ("boys", "girls"):
        error_msg = "Please select your Category (Boys or Girls)."
    else:
        bad_gender_event = next(
            (ev for ev in target_events if not event_supports_gender(ev.slug, clean_gender)),
            None,
        )
        if bad_gender_event is not None:
            ev_allowed = allowed_divisions_for_event(bad_gender_event.slug)
            allowed_label = "Boys" if ev_allowed == ("boys",) else "Girls"
            error_msg = f"{bad_gender_event.name} registration is only available for {allowed_label}."
        elif len(clean_roll) < 3:
            error_msg = "Please enter a valid college Roll Number (at least 3 characters)."
        elif len(clean_name) < 2:
            error_msg = "Please enter your Full Name."
        elif not clean_year or not clean_dept:
            error_msg = "Please select your Year, Department, and Event Specification."
        elif clean_year not in YEAR_OPTIONS:
            error_msg = "Please select a valid Academic Year from the list."
        elif clean_dept not in DEPARTMENT_OPTIONS:
            error_msg = "Please select a valid Department from the list."
        else:
            for ev in target_events:
                chosen_spec = spec_by_slug[ev.slug]
                if not chosen_spec:
                    error_msg = (
                        "Please select your Year, Department, and Event Specification."
                        if len(target_events) == 1
                        else f"Please select an Event Specification for {ev.name}."
                    )
                    break
                allowed_specs = set(get_event_spec_config(ev.slug)["primary_options"])
                if chosen_spec not in allowed_specs:
                    error_msg = (
                        "Please select a valid Event Specification from the list."
                        if len(target_events) == 1
                        else f"Please select a valid Event Specification for {ev.name}."
                    )
                    break
            if not error_msg and not is_valid_player_phone(phone, clean_phone):
                error_msg = (
                    "Please enter a valid 10-digit Mobile Number "
                    "(this is used as your Player Login password)."
                )

    account: PlayerAccount | None = None
    is_owner = False
    if not error_msg:
        acc_stmt = (
            select(PlayerAccount)
            .where(PlayerAccount.roll_no == clean_roll)
            .options(
                selectinload(PlayerAccount.registrations).selectinload(PlayerRegistration.event)
            )
        )
        account = db.scalars(acc_stmt).first()
        is_owner = current_player is not None and account is not None and current_player.id == account.id

        if account and account.registrations and not is_owner:
            if account.password_is_custom:
                error_status = 403
                error_msg = (
                    f"Roll Number {clean_roll} already has a custom password set. "
                    "Please sign in at Player Login before registering for another event."
                )
            else:
                ip = get_client_ip(request)
                reg_ip_key = f"reg:{ip}:{clean_roll}"
                reg_roll_key = f"reg-roll:{clean_roll}"
                if not login_rate_limiter.check_and_record(reg_ip_key):
                    error_status = 429
                    error_msg = "Too many verification attempts. Please wait a few minutes."
                elif not account_login_rate_limiter.check_and_record(reg_roll_key):
                    login_rate_limiter.release_one(reg_ip_key)
                    error_status = 429
                    error_msg = "Too many verification attempts. Please wait a few minutes."
                elif not hmac.compare_digest(
                    clean_phone.encode("utf-8"), normalize_phone(account.phone).encode("utf-8")
                ):
                    error_status = 403
                    error_msg = (
                        f"Roll Number {clean_roll} is already registered. Enter the exact mobile number "
                        "registered with this Roll Number, or sign in at Player Login first."
                    )
                else:
                    login_rate_limiter.reset(reg_ip_key)
                    account_login_rate_limiter.reset(reg_roll_key)

    if not error_msg and account and account.registrations and account.gender != clean_gender:
        error_msg = (
            f"Roll Number {clean_roll} is already registered under the {account.gender.title()} division. "
            "Use the same Boys/Girls category for additional events."
        )

    if not error_msg:
        target_ids = [ev.id for ev in target_events]
        existing_dup = db.scalars(
            select(PlayerRegistration)
            .where(
                PlayerRegistration.event_id.in_(target_ids),
                PlayerRegistration.roll_no == clean_roll,
            )
            .options(selectinload(PlayerRegistration.event))
        ).first()
        if existing_dup:
            dup_name = existing_dup.event.name if existing_dup.event else "one of the selected events"
            error_msg = f"Roll Number {clean_roll} is already registered for {dup_name}."

    if not error_msg:
        existing_count = len(account.registrations) if account else 0
        if existing_count + len(target_events) > MAX_EVENTS_PER_PLAYER:
            error_msg = (
                f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student. "
                f"Roll Number {clean_roll} already has {existing_count} registered event(s) "
                f"and you selected {len(target_events)} more."
            )

    photo_url = ""
    uploaded_new_photo = False
    has_uploaded_photo = bool(photo is not None and (photo.filename or "").strip())
    if not error_msg:
        reusable_photo = _get_account_saved_photo(list(account.registrations)) if account else ""
        if has_uploaded_photo and photo is not None:
            try:
                photo_url = await save_uploaded_image(photo, subdir="players")
                uploaded_new_photo = True
            except HTTPException as exc:
                error_msg = str(exc.detail)
                error_status = exc.status_code
        elif reusable_photo and (
            is_owner
            or (account is not None and bool(account.registrations) and not account.password_is_custom)
        ):
            photo_url = reusable_photo
            uploaded_new_photo = False
        else:
            error_msg = f"Please upload your player photo (JPG, PNG, or WebP, max {MAX_CLIENT_UPLOAD_MB_LABEL} MB)."
            error_status = 400

    def _render_error(err: str, status_code: int) -> HTMLResponse:
        prefill = _prefill_player_context(db, current_player)
        if not target_events:
            return _render_register_step1(
                request=request,
                db=db,
                admin=admin,
                current_player=current_player,
                selected_gender=prefill["locked_gender"] or (clean_gender if clean_gender in ("boys", "girls") else ""),
                prefill=prefill,
                error_msg=err,
                status_code=status_code,
            )
        render_events = target_events[:MAX_EVENTS_PER_PLAYER]
        render_allowed = tuple(
            g
            for g in ("boys", "girls")
            if all(event_supports_gender(ev.slug, g) for ev in render_events)
        )
        selected_g = (
            clean_gender
            if clean_gender in render_allowed
            else (render_allowed[0] if len(render_allowed) == 1 else "")
        )
        return _render_register_step2(
            request=request,
            db=db,
            admin=admin,
            current_player=current_player,
            selected_events=render_events,
            allowed_genders=render_allowed,
            selected_gender=selected_g,
            error_msg=err,
            prefill=prefill,
            form_values=form_data,
            status_code=status_code,
        )

    if error_msg:
        return _render_error(error_msg, error_status)

    needs_phone_hash = (not account) or (not account.password_hash)
    hashed_phone = ""
    try:
        if needs_phone_hash:
            hashed_phone = await anyio.to_thread.run_sync(hash_password, clean_phone)

        acc_write_stmt = (
            select(PlayerAccount)
            .where(PlayerAccount.roll_no == clean_roll)
            .options(
                selectinload(PlayerAccount.registrations).selectinload(PlayerRegistration.event)
            )
            .execution_options(populate_existing=True)
        )
        if not engine.url.drivername.startswith("sqlite"):
            acc_write_stmt = acc_write_stmt.with_for_update()
        account = db.scalars(acc_write_stmt).first()
        is_owner = current_player is not None and account is not None and current_player.id == account.id

        recheck_error = ""
        recheck_status = 400
        if account and account.registrations and not is_owner:
            if account.password_is_custom:
                recheck_status = 403
                recheck_error = (
                    f"Roll Number {clean_roll} already has a custom password set. "
                    "Please sign in at Player Login before registering for another event."
                )
            elif not hmac.compare_digest(
                clean_phone.encode("utf-8"), normalize_phone(account.phone).encode("utf-8")
            ):
                recheck_status = 403
                recheck_error = (
                    f"Roll Number {clean_roll} is already registered. Enter the exact mobile number "
                    "registered with this Roll Number, or sign in at Player Login first."
                )
        if not recheck_error and account and account.registrations and account.gender != clean_gender:
            recheck_error = (
                f"Roll Number {clean_roll} is already registered under the {account.gender.title()} division. "
                "Use the same Boys/Girls category for additional events."
            )
        if not recheck_error and account:
            target_id_set = {ev.id for ev in target_events}
            dup_reg = next((r for r in account.registrations if r.event_id in target_id_set), None)
            if dup_reg:
                dup_name = dup_reg.event.name if dup_reg.event else "one of the selected events"
                recheck_error = f"Roll Number {clean_roll} is already registered for {dup_name}."
            elif len(account.registrations) + len(target_events) > MAX_EVENTS_PER_PLAYER:
                recheck_error = (
                    f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student. "
                    f"Roll Number {clean_roll} already has {len(account.registrations)} registered event(s) "
                    f"and you selected {len(target_events)} more."
                )
        if not recheck_error and account and not account.password_hash and not hashed_phone:
            recheck_status = 409
            recheck_error = "Could not complete registration due to a conflicting update. Please try again."
        if recheck_error:
            db.rollback()
            if uploaded_new_photo and photo_url:
                await anyio.to_thread.run_sync(delete_stored_image, photo_url)
            return _render_error(recheck_error, recheck_status)

        if not account:
            account = PlayerAccount(
                roll_no=clean_roll,
                full_name=clean_name,
                gender=clean_gender,
                year=clean_year,
                department=clean_dept,
                phone=clean_phone,
                password_hash=hashed_phone,
                issued_password=clean_phone,
                password_is_custom=False,
            )
            db.add(account)
            db.flush()
        else:
            has_prior_regs = bool(account.registrations)
            if not has_prior_regs:
                account.full_name = clean_name
                account.gender = clean_gender
                account.year = clean_year
                account.department = clean_dept
                account.phone = clean_phone
            elif is_owner:
                account.full_name = clean_name
                account.year = clean_year
                account.department = clean_dept
            if not account.password_hash:
                account.phone = clean_phone
                account.password_hash = hashed_phone
                account.issued_password = clean_phone
                account.password_is_custom = False

        for ev in target_events:
            db.add(
                PlayerRegistration(
                    account_id=account.id,
                    event_id=ev.id,
                    roll_no=clean_roll,
                    full_name=clean_name,
                    gender=clean_gender,
                    year=clean_year,
                    department=clean_dept,
                    phone=clean_phone,
                    player_spec=spec_by_slug[ev.slug],
                    secondary_spec=sec_by_slug[ev.slug],
                    photo_url=photo_url,
                    team_role="player",
                )
            )

        db.flush()
        total_regs_now = len(_get_account_registrations(db, account.id))
        if total_regs_now > MAX_EVENTS_PER_PLAYER:
            db.rollback()
            if uploaded_new_photo and photo_url:
                await anyio.to_thread.run_sync(delete_stored_image, photo_url)
            return _render_error(
                f"Maximum {MAX_EVENTS_PER_PLAYER} events allowed per student.",
                400,
            )
        db.commit()
    except IntegrityError:
        db.rollback()
        if uploaded_new_photo and photo_url:
            await anyio.to_thread.run_sync(delete_stored_image, photo_url)
        existing_dup = db.scalars(
            select(PlayerRegistration)
            .where(
                PlayerRegistration.event_id.in_([ev.id for ev in target_events]),
                PlayerRegistration.roll_no == clean_roll,
            )
            .options(selectinload(PlayerRegistration.event))
        ).first()
        if existing_dup:
            dup_label = existing_dup.event.name if existing_dup.event else "one of the selected events"
            return _render_error(
                f"Roll Number {clean_roll} is already registered for {dup_label}.",
                400,
            )
        return _render_error(
            "Could not complete registration due to a conflicting update. Please try again.",
            409,
        )
    except Exception:
        db.rollback()
        if uploaded_new_photo and photo_url:
            await anyio.to_thread.run_sync(delete_stored_image, photo_url)
        raise

    account_all_regs = _get_account_registrations(db, account.id)
    by_event_id = {r.event_id: r for r in account_all_regs}
    confirmed_regs = [by_event_id[ev.id] for ev in target_events if ev.id in by_event_id]
    confirmed_events = [r.event for r in confirmed_regs if r.event] or target_events
    prefill = _prefill_player_context(db, current_player)
    return _render_register_step2(
        request=request,
        db=db,
        admin=admin,
        current_player=current_player,
        selected_events=confirmed_events,
        allowed_genders=allowed_genders,
        selected_gender=clean_gender,
        error_msg="",
        prefill=prefill,
        form_values={},
        success_regs=confirmed_regs,
        account_all_regs=account_all_regs,
        is_multi_submit=len(confirmed_regs) > 1 or is_multi_route,
        status_code=201,
    )


@app.post("/player/register/multi", response_class=HTMLResponse)
async def player_register_multi_submit(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    if current_player is None and not registration_rate_limiter.check_and_record(get_client_ip(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please wait a few minutes.",
        )
    form = await request.form()
    if current_player is not None:
        raw_csrf = form.get("csrf_token")
        csrf_tok = raw_csrf if isinstance(raw_csrf, str) and raw_csrf.strip() else request.headers.get("x-csrf-token", "")
        if not verify_csrf(get_player_session_data(request), csrf_tok):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    clean_slugs = _dedupe_event_slugs(
        [raw for raw in form.getlist("event_slugs") if isinstance(raw, str)]
    )
    db_events = (
        db.scalars(select(Event).where(Event.slug.in_(clean_slugs))).all() if clean_slugs else []
    )
    by_slug = {ev.slug: ev for ev in db_events}
    target_events = [by_slug[s] for s in clean_slugs if s in by_slug]
    has_invalid_slugs = len(target_events) != len(clean_slugs)

    per_event_specs: dict[str, tuple[str, str]] = {}
    is_single = len(target_events) == 1
    for ev in target_events:
        spec_keys = (
            (f"spec_{ev.slug}", f"player_spec_{ev.slug}", "player_spec")
            if is_single
            else (f"spec_{ev.slug}", f"player_spec_{ev.slug}")
        )
        sec_keys = (
            (f"sec_{ev.slug}", f"secondary_spec_{ev.slug}", "secondary_spec")
            if is_single
            else (f"sec_{ev.slug}", f"secondary_spec_{ev.slug}")
        )
        per_event_specs[ev.slug] = (
            _extract_form_str(form, *spec_keys),
            _extract_form_str(form, *sec_keys),
        )

    raw_photo = form.get("photo")
    photo = raw_photo if isinstance(raw_photo, StarletteUploadFile) else None

    return await _handle_player_registration_submit(
        request=request,
        target_events=target_events,
        per_event_specs=per_event_specs,
        roll_no=_extract_form_str(form, "roll_no"),
        full_name=_extract_form_str(form, "full_name"),
        year=_extract_form_str(form, "year"),
        department=_extract_form_str(form, "department"),
        gender=_extract_form_str(form, "gender"),
        phone=_extract_form_str(form, "phone"),
        photo=photo,
        db=db,
        admin=admin,
        current_player=current_player,
        is_multi_route=True,
        has_invalid_slugs=has_invalid_slugs,
    )


@app.post("/player/register/{event_slug}", response_class=HTMLResponse)
async def player_register_submit(
    event_slug: str,
    request: Request,
    roll_no: Annotated[str, Form()],
    full_name: Annotated[str, Form()],
    year: Annotated[str, Form()],
    department: Annotated[str, Form()],
    player_spec: Annotated[str, Form()],
    gender: Annotated[str, Form()] = "",
    phone: Annotated[str, Form()] = "",
    secondary_spec: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    photo: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    if current_player is None and not registration_rate_limiter.check_and_record(get_client_ip(request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many registration attempts. Please wait a few minutes.",
        )
    if current_player is not None:
        effective_csrf = csrf_token.strip() or request.headers.get("x-csrf-token", "")
        if not verify_csrf(get_player_session_data(request), effective_csrf):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    event = db.scalars(select(Event).where(Event.slug == event_slug)).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    return await _handle_player_registration_submit(
        request=request,
        target_events=[event],
        per_event_specs={event.slug: (player_spec, secondary_spec)},
        roll_no=roll_no,
        full_name=full_name,
        year=year,
        department=department,
        gender=gender,
        phone=phone,
        photo=photo,
        db=db,
        admin=admin,
        current_player=current_player,
        is_multi_route=False,
    )


@app.get("/player/login", response_class=HTMLResponse)
def player_login_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    player: PlayerAccount | None = Depends(get_current_player),
):
    if player:
        return RedirectResponse(url="/player/dashboard", status_code=302)
    ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
    ctx.update({"error": "", "roll_no": "", "active_slug": "player-login"})
    return templates.TemplateResponse(request, "player_login.html", ctx)


@app.post("/player/login", response_class=HTMLResponse)
async def player_login_submit(
    request: Request,
    roll_no: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    clean_roll = normalize_roll_no(roll_no)[:40]
    ip = get_client_ip(request)
    ip_roll_key = f"{ip}:player:{clean_roll}"
    rate_limited = not login_rate_limiter.check_and_record(ip_roll_key)
    if not rate_limited and not ip_login_rate_limiter.check_and_record(ip):
        login_rate_limiter.release_one(ip_roll_key)
        rate_limited = True
    if rate_limited:
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Too many login attempts. Please wait a few minutes.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=429)

    account = db.scalars(select(PlayerAccount).where(PlayerAccount.roll_no == clean_roll)).first()
    if not account or not account.password_hash:
        await anyio.to_thread.run_sync(verify_dummy_password, password)
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Invalid Roll Number or password.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=401)

    is_valid = await anyio.to_thread.run_sync(_verify_player_password, account, password)
    if not is_valid:
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Invalid Roll Number or password.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=401)

    login_rate_limiter.reset(ip_roll_key)
    ip_login_rate_limiter.release_one(ip)
    csrf = generate_csrf_token()
    token = create_player_session_token(
        account.id,
        account.roll_no,
        csrf,
        pwd_fp=password_fingerprint(account.password_hash),
        session_version=account.session_version,
    )
    resp = RedirectResponse(url="/player/dashboard", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        key=PLAYER_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=IS_HTTPS,
    )
    return resp


@app.get("/player/dashboard", response_class=HTMLResponse)
def player_dashboard(
    request: Request,
    msg: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    player: PlayerAccount = Depends(require_player),
):
    registrations = db.scalars(
        select(PlayerRegistration)
        .where(PlayerRegistration.account_id == player.id)
        .options(
            selectinload(PlayerRegistration.event),
            selectinload(PlayerRegistration.team).selectinload(Team.players),
        )
        .order_by(PlayerRegistration.id.desc())
    ).all()
    sorted_players_by_reg = {
        reg.id: sort_team_players(reg.team.players) if reg.team else []
        for reg in registrations
    }
    ctx = _base_context(request, db, admin, player=player)
    ctx.update(
        {
            "registrations": registrations,
            "sorted_players_by_reg": sorted_players_by_reg,
            "max_events_per_player": MAX_EVENTS_PER_PLAYER,
            "msg": _sanitize_notice(msg),
            "error": _sanitize_notice(error),
            "active_slug": "player-login",
        }
    )
    return templates.TemplateResponse(request, "player_dashboard.html", ctx)


@app.post("/player/password")
async def player_change_password(
    request: Request,
    current_password: Annotated[str, Form()],
    new_password: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    player: PlayerAccount = Depends(require_player),
):
    if not verify_csrf(get_player_session_data(request), csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    ip = get_client_ip(request)
    pw_limit_key = f"{ip}:pwchange:{player.id}"
    if not login_rate_limiter.check_and_record(pw_limit_key):
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('Too many password change attempts. Please wait a few minutes.')}",
            status_code=303,
        )
    cur_ok = await anyio.to_thread.run_sync(_verify_player_password, player, current_password)
    if not cur_ok:
        return RedirectResponse(
            url="/player/dashboard?error=Current+password+did+not+match",
            status_code=303,
        )
    login_rate_limiter.reset(pw_limit_key)
    if not new_password.strip() or new_password != new_password.strip():
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('New password cannot be blank or start/end with spaces')}",
            status_code=303,
        )
    if len(new_password) < 8 or len(new_password) > MAX_PASSWORD_CHARS:
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('New password must be between 8 and 128 characters')}",
            status_code=303,
        )
    if new_password.strip().upper() == player.roll_no.upper():
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('New password cannot be the same as your Roll Number')}",
            status_code=303,
        )
    norm_new = normalize_phone(new_password)
    norm_phone = normalize_phone(player.phone)
    if norm_phone and len(norm_phone) >= 10 and norm_new == norm_phone:
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('New password cannot be the same as your registered phone number')}",
            status_code=303,
        )
    player.password_hash = await anyio.to_thread.run_sync(hash_password, new_password)
    player.issued_password = ""
    player.password_is_custom = True
    player.session_version = int(player.session_version or 1) + 1
    db.commit()
    new_csrf = generate_csrf_token()
    new_token = create_player_session_token(
        player.id,
        player.roll_no,
        new_csrf,
        pwd_fp=password_fingerprint(player.password_hash),
        session_version=player.session_version,
    )
    resp = RedirectResponse(url="/player/dashboard?msg=Password+updated+successfully", status_code=303)
    resp.set_cookie(
        key=PLAYER_COOKIE_NAME,
        value=new_token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=IS_HTTPS,
    )
    return resp


@app.post("/player/logout")
def player_logout(
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    player: PlayerAccount = Depends(require_player),
):
    if not verify_csrf(get_player_session_data(request), csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    player.session_version = int(player.session_version or 1) + 1
    db.commit()
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(
        PLAYER_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=IS_HTTPS,
    )
    return resp


# =============================================================================
# Admin Authentication
# =============================================================================
@app.get("/admin/login", response_class=HTMLResponse)
def admin_login_page(
    request: Request,
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    if admin:
        return RedirectResponse(url="/admin", status_code=302)
    ctx = _base_context(request, db, None, show_bg_video=True)
    ctx.update({"error": "", "active_slug": "admin"})
    return templates.TemplateResponse(request, "admin_login.html", ctx)


@app.post("/admin/login", response_class=HTMLResponse)
async def admin_login_submit(
    request: Request,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: Session = Depends(get_db),
):
    clean_user = username.strip().lower()[:80]
    ip = get_client_ip(request)
    ip_user_key = f"{ip}:admin:{clean_user}"
    rate_limited = not login_rate_limiter.check_and_record(ip_user_key)
    if not rate_limited and not ip_login_rate_limiter.check_and_record(ip):
        login_rate_limiter.release_one(ip_user_key)
        rate_limited = True
    if rate_limited:
        ctx = _base_context(request, db, None, show_bg_video=True)
        ctx.update({"error": "Too many login attempts. Try again in 5 minutes.", "active_slug": "admin"})
        return templates.TemplateResponse(request, "admin_login.html", ctx, status_code=429)

    user = db.scalars(select(AdminUser).where(AdminUser.username == username.strip()[:80])).first()
    if not user:
        await anyio.to_thread.run_sync(verify_dummy_password, password)
        ctx = _base_context(request, db, None, show_bg_video=True)
        ctx.update({"error": "Invalid username or password.", "active_slug": "admin"})
        return templates.TemplateResponse(request, "admin_login.html", ctx, status_code=401)

    pw_ok = await anyio.to_thread.run_sync(verify_password, user.password_hash, password)
    if not pw_ok:
        ctx = _base_context(request, db, None, show_bg_video=True)
        ctx.update({"error": "Invalid username or password.", "active_slug": "admin"})
        return templates.TemplateResponse(request, "admin_login.html", ctx, status_code=401)

    login_rate_limiter.reset(ip_user_key)
    ip_login_rate_limiter.release_one(ip)
    csrf = generate_csrf_token()
    token = create_session_token(
        user.id,
        user.username,
        csrf,
        pwd_fp=password_fingerprint(user.password_hash),
        session_version=user.session_version,
    )
    resp = RedirectResponse(url="/admin", status_code=status.HTTP_303_SEE_OTHER)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=IS_HTTPS,
    )
    return resp


@app.post("/admin/logout")
def admin_logout(
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    admin.session_version = int(admin.session_version or 1) + 1
    db.commit()
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(
        SESSION_COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=IS_HTTPS,
    )
    return resp


# =============================================================================
# Admin Control Panel & Mutations
# =============================================================================
@app.get("/admin", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    section: str = "events",
    event_id: int | None = None,
    division: str = "",
    gender: str = "",
    unassigned: str = "",
    q: str = "",
    manage_team_id: int | None = None,
    create_step: str = "",
    msg: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    clean_section = section.strip().lower()
    tabs = db.scalars(select(Tab).order_by(Tab.display_order, Tab.id)).all() if clean_section == "tabs" else []
    slides = db.scalars(select(Slide).order_by(Slide.display_order, Slide.id)).all() if clean_section == "slides" else []
    finance = (
        compute_finance_summary(db)
        if clean_section == "finance"
        else {"total_budget": 0.0, "total_spent": 0.0, "balance": 0.0, "entries": []}
    )
    if clean_section in ("events", "fixtures", "players"):
        events = db.scalars(
            select(Event)
            .options(
                selectinload(Event.teams).selectinload(Team.players),
                selectinload(Event.teams).selectinload(Team.stats),
            )
            .order_by(Event.display_order, Event.id)
        ).all()
    else:
        events = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    selected_event = (
        next((ev for ev in events if ev.id == event_id), None)
        if event_id
        else (events[0] if events else None)
    )
    selected_division = (
        normalize_bracket_division(division or None, selected_event.slug) if selected_event else "boys"
    )
    allowed_divisions = (
        allowed_bracket_divisions_for_event(selected_event.slug) if selected_event else ("boys", "girls")
    )
    selected_gender = division_gender(selected_division)
    selected_teams = (
        [t for t in selected_event.teams if getattr(t, "division", "boys") == selected_division]
        if selected_event
        else []
    )

    by_slot = {}
    if selected_event and clean_section == "fixtures":
        rows = db.scalars(
            select(Match).where(
                Match.event_id == selected_event.id, Match.division == selected_division
            )
        ).all()
        by_slot = {m.match_slot: m for m in sorted(rows, key=lambda m: _SLOT_ORDER.get(m.match_slot, 99))}

    clean_gender_filter = gender.strip().lower()
    if clean_gender_filter not in ("boys", "girls"):
        clean_gender_filter = ""
    unassigned_only = unassigned.strip() == "1"
    search_query = q.strip()

    unassigned_count = 0
    players_list: list[PlayerRegistration] = []
    event_reg_counts: dict[int, int] = {}
    account_event_counts: dict[int, int] = {}
    if clean_section == "players":
        count_stmt = select(func.count(PlayerRegistration.id)).where(PlayerRegistration.team_id.is_(None))
        player_stmt = (
            select(PlayerRegistration)
            .options(selectinload(PlayerRegistration.account))
            .order_by(
                PlayerRegistration.team_id.is_not(None),
                PlayerRegistration.event_id,
                PlayerRegistration.gender,
                PlayerRegistration.id.desc(),
            )
        )
        if event_id:
            count_stmt = count_stmt.where(PlayerRegistration.event_id == event_id)
            player_stmt = player_stmt.where(PlayerRegistration.event_id == event_id)
        if clean_gender_filter:
            count_stmt = count_stmt.where(PlayerRegistration.gender == clean_gender_filter)
            player_stmt = player_stmt.where(PlayerRegistration.gender == clean_gender_filter)
        if unassigned_only:
            player_stmt = player_stmt.where(PlayerRegistration.team_id.is_(None))
        if search_query:
            like_pat = f"%{search_query}%"
            player_stmt = player_stmt.where(
                or_(
                    PlayerRegistration.full_name.ilike(like_pat),
                    PlayerRegistration.roll_no.ilike(like_pat),
                    PlayerRegistration.department.ilike(like_pat),
                )
            )
        unassigned_count = int(db.scalar(count_stmt) or 0)
        players_list = db.scalars(player_stmt).all()
        event_reg_counts = {
            ev_id: int(cnt)
            for ev_id, cnt in db.execute(
                select(PlayerRegistration.event_id, func.count(PlayerRegistration.id)).group_by(
                    PlayerRegistration.event_id
                )
            ).all()
        }
        account_event_counts = {
            acc_id: int(cnt)
            for acc_id, cnt in db.execute(
                select(
                    PlayerRegistration.account_id,
                    func.count(PlayerRegistration.id),
                ).group_by(PlayerRegistration.account_id)
            ).all()
        }

    event_players = (
        db.scalars(
            select(PlayerRegistration)
            .where(
                PlayerRegistration.event_id == selected_event.id,
                PlayerRegistration.gender == selected_gender,
            )
            .options(selectinload(PlayerRegistration.account))
            .order_by(PlayerRegistration.team_id.is_not(None), PlayerRegistration.full_name)
        ).all()
        if (selected_event and clean_section == "events")
        else []
    )

    managed_team = (
        next((t for t in selected_teams if t.id == manage_team_id), None)
        if clean_section == "events" and manage_team_id
        else None
    )
    managed_player_ids = {p.id for p in managed_team.players} if managed_team else set()
    managed_captain_id = (
        next((p.id for p in managed_team.players if p.team_role == "captain"), None)
        if managed_team
        else None
    )
    managed_vc_id = (
        next((p.id for p in managed_team.players if p.team_role == "vice_captain"), None)
        if managed_team
        else None
    )

    teams_by_event_division: dict[tuple[int, str], list[Team]] = {}
    if clean_section in ("players", "events", "fixtures"):
        for ev in events:
            for tm in ev.teams:
                teams_by_event_division.setdefault((ev.id, division_gender(tm.division)), []).append(tm)

    event_divisions_meta = {
        str(ev.id): [[d, division_label(d)] for d in allowed_bracket_divisions_for_event(ev.slug)]
        for ev in events
    }

    ctx = _base_context(request, db, admin)
    ctx.update(
        {
            "section": clean_section,
            "create_step": create_step,
            "event_filter_id": event_id,
            "gender_filter": clean_gender_filter,
            "unassigned_only": unassigned_only,
            "search_query": search_query,
            "unassigned_count": unassigned_count,
            "selected_division": selected_division,
            "selected_gender": selected_gender,
            "allowed_divisions": allowed_divisions,
            "selected_teams": selected_teams,
            "managed_team": managed_team,
            "managed_player_ids": managed_player_ids,
            "managed_captain_id": managed_captain_id,
            "managed_vc_id": managed_vc_id,
            "event_divisions_json": json.dumps(event_divisions_meta),
            "msg": _sanitize_notice(msg),
            "tabs": tabs,
            "slides": slides,
            "finance": finance,
            "events": events,
            "selected_event": selected_event,
            "by_slot": by_slot,
            "players_list": players_list,
            "event_players": event_players,
            "event_reg_counts": event_reg_counts,
            "account_event_counts": account_event_counts,
            "teams_by_event": {ev.id: ev.teams for ev in events} if clean_section in ("players", "events", "fixtures") else {},
            "teams_by_event_division": teams_by_event_division,
            "event_allowed_divisions": {ev.slug: allowed_bracket_divisions_for_event(ev.slug) for ev in events},
            "active_slug": "admin",
        }
    )
    return templates.TemplateResponse(request, "admin.html", ctx)


MAX_AI_REQUEST_BYTES = 32_768


@app.post("/admin/tabs/ai-enhance")
async def admin_ai_enhance_tab_content(
    request: Request,
    admin: AdminUser = Depends(require_admin),
):
    content_length = request.headers.get("content-length", "").strip()
    if content_length.isascii() and content_length.isdigit() and int(content_length) > MAX_AI_REQUEST_BYTES:
        return JSONResponse({"detail": "AI enhance request body is too large."}, status_code=413)
    buf = bytearray()
    async for chunk in request.stream():
        buf.extend(chunk)
        if len(buf) > MAX_AI_REQUEST_BYTES:
            return JSONResponse({"detail": "AI enhance request body is too large."}, status_code=413)
    try:
        payload = json.loads(buf) if buf else {}
    except (ValueError, UnicodeDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    csrf_tok = str(payload.get("csrf_token") or request.headers.get("x-csrf-token") or "")
    _assert_csrf(request, csrf_tok)

    ip = get_client_ip(request)
    if not ai_rate_limiter.check_and_record(f"{ip}:ai:{admin.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many AI Enhance requests. Please wait a few minutes.",
        )

    title = str(payload.get("title") or "")
    content = str(payload.get("content") or "")
    mode = str(payload.get("mode") or "tab").strip().lower()
    try:
        enhanced = await enhance_tab_content(title=title, content=content, mode=mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AIConfigMissingError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except AIProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return {"enhanced_content": enhanced}


@app.post("/admin/tabs/create")
def admin_create_tab(
    request: Request,
    title: Annotated[str, Form()],
    display_order: Annotated[int, Form()] = 5,
    is_public: Annotated[str, Form()] = "true",
    content: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    clean_title = title.strip()[:80]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Tab title is required.")
    base_slug = slugify(clean_title)
    candidate_slug = base_slug
    counter = 2
    while db.scalars(select(Tab).where(Tab.slug == candidate_slug)).first():
        candidate_slug = f"{base_slug}-{counter}"
        counter += 1
    db.add(
        Tab(
            title=clean_title,
            slug=candidate_slug,
            display_order=_bound_int(display_order, 0, 10_000),
            is_fixed=False,
            is_public=(is_public.lower() == "true"),
            content=content.strip(),
        )
    )
    db.commit()
    return RedirectResponse(url="/admin?section=tabs&msg=Tab+created", status_code=303)


@app.post("/admin/tabs/{tab_id}/update")
def admin_update_tab(
    tab_id: int,
    request: Request,
    title: Annotated[str, Form()],
    display_order: Annotated[int, Form()] = 1,
    is_public: Annotated[str, Form()] = "true",
    content: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    tab = db.get(Tab, tab_id)
    if not tab:
        raise HTTPException(status_code=404, detail="Tab not found.")
    if not tab.is_fixed:
        tab.title = title.strip()[:80] or tab.title
    tab.display_order = _bound_int(display_order, 0, 10_000)
    tab.is_public = is_public.lower() == "true"
    tab.content = content.strip()
    db.commit()
    return RedirectResponse(url="/admin?section=tabs&msg=Tab+updated", status_code=303)


@app.post("/admin/tabs/{tab_id}/delete")
def admin_delete_tab(
    tab_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    tab = db.get(Tab, tab_id)
    if not tab:
        raise HTTPException(status_code=404, detail="Tab not found.")
    if tab.is_fixed:
        raise HTTPException(status_code=400, detail="Fixed tabs cannot be deleted.")
    db.delete(tab)
    db.commit()
    return RedirectResponse(url="/admin?section=tabs&msg=Tab+deleted", status_code=303)


@app.post("/admin/slides/create")
async def admin_create_slide(
    request: Request,
    title: Annotated[str, Form()] = "",
    caption: Annotated[str, Form()] = "",
    display_order: Annotated[int, Form()] = 1,
    image: UploadFile = File(...),
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    clean_title = title.strip()[:120]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Slide title is required.")
    stored_path = await save_uploaded_image(image, subdir="slides")
    try:
        db.add(
            Slide(
                title=clean_title,
                caption=caption.strip()[:240],
                image_path=stored_path,
                display_order=_bound_int(display_order, 0, 10_000),
                active=True,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        await anyio.to_thread.run_sync(delete_stored_image, stored_path)
        raise
    return RedirectResponse(url="/admin?section=slides&msg=Slide+uploaded", status_code=303)


@app.post("/admin/slides/{slide_id}/update")
async def admin_update_slide(
    slide_id: int,
    request: Request,
    title: Annotated[str, Form()] = "",
    caption: Annotated[str, Form()] = "",
    display_order: Annotated[int, Form()] = 1,
    active: Annotated[str, Form()] = "true",
    image: UploadFile | None = File(None),
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    slide = db.get(Slide, slide_id)
    if not slide:
        raise HTTPException(status_code=404, detail="Slide not found.")
    clean_title = title.strip()[:120]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Slide title is required.")
    old_path = ""
    new_path = ""
    if image and image.filename:
        old_path = slide.image_path
        new_path = await save_uploaded_image(image, subdir="slides")
    try:
        slide.title = clean_title
        slide.caption = caption.strip()[:240]
        slide.display_order = _bound_int(display_order, 0, 10_000)
        slide.active = active.lower() == "true"
        if new_path:
            slide.image_path = new_path
        db.commit()
    except Exception:
        db.rollback()
        if new_path:
            await anyio.to_thread.run_sync(delete_stored_image, new_path)
        raise
    if old_path and new_path:
        await anyio.to_thread.run_sync(delete_stored_image, old_path)
    return RedirectResponse(url="/admin?section=slides&msg=Slide+updated", status_code=303)


@app.post("/admin/slides/{slide_id}/delete")
def admin_delete_slide(
    slide_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    slide = db.get(Slide, slide_id)
    if not slide:
        raise HTTPException(status_code=404, detail="Slide not found.")
    old_path = slide.image_path
    db.delete(slide)
    db.commit()
    delete_stored_image(old_path)
    return RedirectResponse(url="/admin?section=slides&msg=Slide+deleted", status_code=303)


def _clean_ticker_field(value: str, max_len: int) -> str:
    return re.sub(r"\s*[\r\n]+\s*", " ", value or "").strip()[:max_len]


@app.post("/admin/marquee/update")
def admin_update_marquee(
    request: Request,
    ticker_badge_1: Annotated[str, Form()] = "",
    ticker_text_1: Annotated[str, Form()] = "",
    ticker_badge_2: Annotated[str, Form()] = "",
    ticker_text_2: Annotated[str, Form()] = "",
    next_section: Annotated[str, Form()] = "slides",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    marquee_updates = {
        "ticker_badge_1": _clean_ticker_field(ticker_badge_1, 40),
        "ticker_text_1": _clean_ticker_field(ticker_text_1, 280),
        "ticker_badge_2": _clean_ticker_field(ticker_badge_2, 40),
        "ticker_text_2": _clean_ticker_field(ticker_text_2, 280),
    }
    for key, clean_val in marquee_updates.items():
        set_setting(db, key, clean_val)
    db.commit()
    raw_section = next_section.strip().lower()
    safe_section = raw_section if raw_section in ("slides", "tabs") else "slides"
    return RedirectResponse(
        url=f"/admin?section={safe_section}&msg=Scrolling+marquee+updated",
        status_code=303,
    )


@app.post("/admin/finance/visibility")
def admin_toggle_finance_visibility(
    request: Request,
    finance_is_public: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    set_setting(db, "finance_is_public", "true" if finance_is_public.lower() == "true" else "false")
    db.commit()
    return RedirectResponse(url="/admin?section=finance&msg=Visibility+updated", status_code=303)


MAX_FINANCE_AMOUNT = 1_000_000_000_000


def _validate_finance_amount(amount: float) -> float:
    """Validate and round a finite non-negative finance amount up to 1e12."""
    if not math.isfinite(amount) or amount < 0 or amount > MAX_FINANCE_AMOUNT:
        raise HTTPException(
            status_code=400,
            detail="Amount must be a non-negative finite number up to 1,000,000,000,000.",
        )
    return round(float(amount), 2)


def _parse_pos_int(raw: str) -> int | None:
    clean = (raw or "").strip()
    return int(clean) if clean.isascii() and clean.isdigit() else None


@app.post("/admin/finance/budget")
def admin_update_total_budget(
    request: Request,
    total_budget: Annotated[float, Form()],
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    valid_total = _validate_finance_amount(total_budget)
    updated = set_total_budget(db, valid_total)
    db.commit()
    return RedirectResponse(
        url=f"/admin?section=finance&msg={quote_plus(f'Total budget updated to ₹ {updated:,.2f}')}",
        status_code=303,
    )


@app.post("/admin/finance/create")
def admin_create_expense(
    request: Request,
    title: Annotated[str, Form()],
    entry_type: Annotated[str, Form()],
    amount: Annotated[float, Form()],
    note: Annotated[str, Form()] = "",
    expense_date: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    clean_title = title.strip()[:160]
    if not clean_title:
        raise HTTPException(status_code=400, detail="Entry title is required.")
    valid_amount = _validate_finance_amount(amount)
    etype = "budget" if entry_type == "budget" else "expense"
    db.add(
        Expense(
            title=clean_title,
            entry_type=etype,
            amount=valid_amount,
            note=note.strip(),
            expense_date=expense_date.strip()[:30],
        )
    )
    db.commit()
    return RedirectResponse(url="/admin?section=finance&msg=Entry+saved", status_code=303)


@app.post("/admin/finance/{expense_id}/delete")
def admin_delete_expense(
    expense_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    entry = db.get(Expense, expense_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found.")
    db.delete(entry)
    db.commit()
    return RedirectResponse(url="/admin?section=finance&msg=Entry+deleted", status_code=303)


@app.post("/admin/events/{event_id}/update")
def admin_update_event(
    event_id: int,
    request: Request,
    name: Annotated[str, Form()],
    subtitle: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    display_order: Annotated[int, Form()] = 1,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    event.name = name.strip()[:100] or event.name
    event.subtitle = subtitle.strip()[:160]
    event.description = description.strip()
    event.display_order = _bound_int(display_order, 0, 10_000)
    db.commit()
    return RedirectResponse(url=f"/admin?section=events&event_id={event_id}&msg=Event+updated", status_code=303)


def _apply_team_squad_selection(
    db: Session,
    team: Team,
    player_ids: list[int],
    captain_player_id: str,
    vice_captain_player_id: str,
    remove_unselected: bool = False,
) -> list[str]:
    """Draft checked players, assign Captain/Vice-Captain, and return roll numbers with newly issued passwords."""
    cap_pid = _parse_pos_int(captain_player_id)
    vcap_pid = _parse_pos_int(vice_captain_player_id)
    if vcap_pid and cap_pid and vcap_pid == cap_pid:
        vcap_pid = None

    requested_ids = set(player_ids or [])
    if cap_pid:
        requested_ids.add(cap_pid)
    if vcap_pid:
        requested_ids.add(vcap_pid)

    affected_teams: dict[int, Team] = {team.id: team}
    if remove_unselected:
        for current in list(team.players):
            if current.id not in requested_ids:
                set_player_team_role(db, current, None, sync_leadership=False)

    issued_rolls: list[str] = []
    if requested_ids:
        eligible_gender = division_gender(team.division)
        eligible = db.scalars(
            select(PlayerRegistration)
            .where(
                PlayerRegistration.event_id == team.event_id,
                PlayerRegistration.gender == eligible_gender,
                PlayerRegistration.id.in_(requested_ids),
            )
            .options(
                selectinload(PlayerRegistration.account),
                selectinload(PlayerRegistration.team),
            )
        ).all()
        for reg in eligible:
            if reg.team is not None:
                affected_teams[reg.team.id] = reg.team
            role = (
                "captain"
                if reg.id == cap_pid
                else ("vice_captain" if reg.id == vcap_pid else "player")
            )
            new_pw = set_player_team_role(
                db, reg, team, desired_role=role, sync_leadership=False
            )
            if new_pw:
                issued_rolls.append(reg.roll_no)
    for aff_team in affected_teams.values():
        sync_team_leadership(db, aff_team)
    return issued_rolls


@app.post("/admin/teams/{team_id}/squad")
def admin_update_team_squad(
    team_id: int,
    request: Request,
    player_ids: Annotated[list[int], Form()] = [],
    captain_player_id: Annotated[str, Form()] = "",
    vice_captain_player_id: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    team = db.scalars(
        select(Team)
        .where(Team.id == team_id)
        .options(
            selectinload(Team.players).selectinload(PlayerRegistration.account),
            selectinload(Team.players).selectinload(PlayerRegistration.team),
        )
    ).first()
    if not team:
        raise HTTPException(status_code=404, detail="Team not found.")
    issued_rolls = _apply_team_squad_selection(
        db,
        team,
        player_ids=player_ids,
        captain_player_id=captain_player_id,
        vice_captain_player_id=vice_captain_player_id,
        remove_unselected=True,
    )
    db.commit()
    squad_count = int(
        db.scalar(
            select(func.count(PlayerRegistration.id)).where(PlayerRegistration.team_id == team.id)
        )
        or 0
    )
    notice = f"Updated squad for '{team.name}' ({squad_count} players)."
    if issued_rolls:
        notice += f" Login passwords initialized for {', '.join(issued_rolls)} (check Player Login Password column)."
    return RedirectResponse(
        url=f"/admin?section=events&event_id={team.event_id}&division={team.division}&msg={quote_plus(notice)}",
        status_code=303,
    )


MAX_TEAM_DETAILS_CHARS = 2000
MAX_EXTRA_JSON_CHARS = 8000
MAX_EXTRA_JSON_KEYS = 30
MAX_EXTRA_JSON_VALUE_CHARS = 500


def _sanitize_extra_json(raw: str) -> dict:
    text_val = (raw or "").strip()
    if not text_val:
        return {}
    if len(text_val) > MAX_EXTRA_JSON_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Additional metrics JSON must be {MAX_EXTRA_JSON_CHARS} characters or fewer.",
        )
    try:
        parsed = json.loads(text_val)
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    if len(parsed) > MAX_EXTRA_JSON_KEYS:
        raise HTTPException(
            status_code=400,
            detail=f"Additional metrics JSON supports at most {MAX_EXTRA_JSON_KEYS} keys.",
        )
    clean: dict[str, str | int | float | bool | None] = {}
    for k, v in parsed.items():
        key_str = str(k).strip()[:80]
        if not key_str:
            continue
        if isinstance(v, (int, float, bool)) or v is None:
            clean[key_str] = v
        else:
            clean[key_str] = str(v)[:MAX_EXTRA_JSON_VALUE_CHARS]
    if len(json.dumps(clean)) > MAX_EXTRA_JSON_CHARS:
        raise HTTPException(
            status_code=400,
            detail=f"Additional metrics JSON must be {MAX_EXTRA_JSON_CHARS} characters or fewer.",
        )
    return clean


@app.post("/admin/events/{event_id}/teams/create")
async def admin_create_team(
    event_id: int,
    request: Request,
    name: Annotated[str, Form()],
    division: Annotated[str, Form()] = "",
    captain: Annotated[str, Form()] = "",
    vice_captain: Annotated[str, Form()] = "",
    details: Annotated[str, Form()] = "",
    replace_team_id: Annotated[str, Form()] = "",
    player_ids: Annotated[list[int], Form()] = [],
    captain_player_id: Annotated[str, Form()] = "",
    vice_captain_player_id: Annotated[str, Form()] = "",
    photo: UploadFile | None = File(None),
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    clean_name = name.strip()[:100]
    if not clean_name:
        raise HTTPException(status_code=400, detail="Team name is required.")
    if division and not event_supports_gender(event.slug, division_gender(division)):
        raise HTTPException(status_code=400, detail=f"{event.name} does not support {division_label(division)} division.")
    clean_div = normalize_bracket_division(division or None, event.slug)
    replace_id = _parse_pos_int(replace_team_id)
    div_team_count = int(
        db.scalar(
            select(func.count(Team.id)).where(Team.event_id == event.id, Team.division == clean_div)
        )
        or 0
    )

    if div_team_count >= 8:
        candidate = db.get(Team, replace_id) if replace_id is not None else None
        if not candidate or candidate.event_id != event.id or candidate.division != clean_div:
            raise HTTPException(status_code=400, detail=f"Maximum 8 teams allowed per event {clean_div} division.")

    photos: list[str] = []
    if photo and photo.filename:
        photos.append(await save_uploaded_image(photo, subdir=f"teams/{event.slug}"))

    old_images: list[str] = []
    try:
        ev_stmt = select(Event).where(Event.id == event_id)
        if not engine.url.drivername.startswith("sqlite"):
            ev_stmt = ev_stmt.with_for_update()
        event = db.scalars(ev_stmt).first()
        if not event:
            raise HTTPException(status_code=404, detail="Event not found.")
        div_team_count = int(
            db.scalar(
                select(func.count(Team.id)).where(Team.event_id == event.id, Team.division == clean_div)
            )
            or 0
        )
        old_team: Team | None = None
        if div_team_count >= 8:
            old_team = db.get(Team, replace_id) if replace_id is not None else None
            if not old_team or old_team.event_id != event.id or old_team.division != clean_div:
                raise HTTPException(status_code=400, detail=f"Maximum 8 teams allowed per event {clean_div} division.")
        if old_team is not None:
            old_images = [p for p in [old_team.logo_url, *_parse_photos(old_team)] if p]
            for player_reg in list(old_team.players):
                player_reg.team_id = None
                player_reg.team_role = "player"
            db.flush()
            db.delete(old_team)
            db.flush()
            sync_bracket_advancement(db, event.id, division=clean_div)

        team = Team(
            event_id=event.id,
            division=clean_div,
            name=clean_name,
            captain=captain.strip()[:100],
            vice_captain=vice_captain.strip()[:100],
            details=details.strip()[:MAX_TEAM_DETAILS_CHARS],
            photos_json=json.dumps(photos),
        )
        db.add(team)
        db.flush()
        db.add(TeamStat(team_id=team.id, played=0, won=0, lost=0, points=0, extra_json="{}"))

        issued_rolls = _apply_team_squad_selection(
            db,
            team,
            player_ids=player_ids,
            captain_player_id=captain_player_id,
            vice_captain_player_id=vice_captain_player_id,
            remove_unselected=False,
        )
        db.commit()
    except Exception:
        db.rollback()
        for uploaded in photos:
            await anyio.to_thread.run_sync(delete_stored_image, uploaded)
        raise

    for old_img in old_images:
        await anyio.to_thread.run_sync(delete_stored_image, old_img)

    notice = f"{division_label(clean_div)} team '{team.name}' created for {event.name}."
    if issued_rolls:
        notice += f" Login passwords initialized for {', '.join(issued_rolls)} (check Player Login Password column)."
    return RedirectResponse(
        url=f"/admin?section=events&event_id={event_id}&division={clean_div}&manage_team_id={team.id}&msg={quote_plus(notice)}#squadDrawer",
        status_code=303,
    )


@app.post("/admin/teams/{team_id}/update")
async def admin_update_team(
    team_id: int,
    request: Request,
    name: Annotated[str, Form()],
    captain: Annotated[str, Form()] = "",
    vice_captain: Annotated[str, Form()] = "",
    details: Annotated[str, Form()] = "",
    played: Annotated[int, Form()] = 0,
    won: Annotated[int, Form()] = 0,
    lost: Annotated[int, Form()] = 0,
    points: Annotated[int, Form()] = 0,
    extra_json: Annotated[str, Form()] = "",
    use_plain_extra: Annotated[str, Form()] = "",
    top_performer: Annotated[str, Form()] = "",
    extra_note: Annotated[str, Form()] = "",
    remove_logo: Annotated[str, Form()] = "",
    logo: UploadFile | None = File(None),
    photo: UploadFile | None = File(None),
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found.")

    if use_plain_extra.strip() == "1":
        parsed_extra = _parse_extra(team.stats)
        if top_performer.strip():
            parsed_extra["Top Performer"] = top_performer.strip()[:120]
        else:
            parsed_extra.pop("Top Performer", None)
        if extra_note.strip():
            parsed_extra["Highlight"] = extra_note.strip()[:160]
        else:
            parsed_extra.pop("Highlight", None)
    else:
        parsed_extra = _sanitize_extra_json(extra_json)

    old_logo_to_delete = ""
    new_logo_path = ""
    new_photo_path = ""
    uploaded_paths: list[str] = []

    if remove_logo.strip().lower() == "true" and team.logo_url:
        old_logo_to_delete = team.logo_url
    elif logo and logo.filename:
        old_logo_to_delete = team.logo_url
        new_logo_path = await save_uploaded_image(logo, subdir="logos")
        uploaded_paths.append(new_logo_path)

    if photo and photo.filename:
        try:
            new_photo_path = await save_uploaded_image(photo, subdir=f"teams/{team.event.slug}")
            uploaded_paths.append(new_photo_path)
        except Exception:
            for up in uploaded_paths:
                await anyio.to_thread.run_sync(delete_stored_image, up)
            raise

    try:
        team.name = name.strip()[:100] or team.name
        team.captain = captain.strip()[:100]
        team.vice_captain = vice_captain.strip()[:100]
        team.details = details.strip()[:MAX_TEAM_DETAILS_CHARS]

        if remove_logo.strip().lower() == "true":
            team.logo_url = ""
        elif new_logo_path:
            team.logo_url = new_logo_path

        if new_photo_path:
            photos = _parse_photos(team)
            photos.append(new_photo_path)
            team.photos_json = json.dumps(photos)

        if not team.stats:
            team.stats = TeamStat(team_id=team.id)
        team.stats.played = _bound_int(played, 0, 1_000_000)
        team.stats.won = _bound_int(won, 0, 1_000_000)
        team.stats.lost = _bound_int(lost, 0, 1_000_000)
        team.stats.points = _bound_int(points, 0, 1_000_000)
        team.stats.extra_json = json.dumps(parsed_extra)
        db.commit()
    except Exception:
        db.rollback()
        for up in uploaded_paths:
            await anyio.to_thread.run_sync(delete_stored_image, up)
        raise

    if old_logo_to_delete:
        await anyio.to_thread.run_sync(delete_stored_image, old_logo_to_delete)
    return RedirectResponse(
        url=f"/admin?section=events&event_id={team.event_id}&division={team.division}&msg=Team+updated",
        status_code=303,
    )


@app.post("/admin/teams/{team_id}/delete")
def admin_delete_team(
    team_id: int,
    request: Request,
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(status_code=404, detail="Team not found.")
    event_id = team.event_id
    team_div = team.division
    images_to_delete = [p for p in [team.logo_url, *_parse_photos(team)] if p]
    for player_reg in list(team.players):
        player_reg.team_id = None
        player_reg.team_role = "player"
    db.flush()
    db.delete(team)
    db.flush()
    sync_bracket_advancement(db, event_id, division=team_div)
    db.commit()
    for photo_path in images_to_delete:
        delete_stored_image(photo_path)
    return RedirectResponse(
        url=f"/admin?section=events&event_id={event_id}&division={team_div}&msg=Team+deleted",
        status_code=303,
    )


def _players_redirect_url(
    notice: str,
    filter_event_id: str = "",
    filter_gender: str = "",
    filter_unassigned: str = "",
    filter_q: str = "",
) -> str:
    clean_ev = filter_event_id.strip()
    ev_q = f"&event_id={clean_ev}" if clean_ev.isascii() and clean_ev.isdigit() else ""
    clean_gender = filter_gender.strip().lower()
    gen_q = f"&gender={clean_gender}" if clean_gender in ("boys", "girls") else ""
    unassigned_q = "&unassigned=1" if filter_unassigned.strip() == "1" else ""
    q_val = filter_q.strip()
    search_q = f"&q={quote_plus(q_val)}" if q_val else ""
    return f"/admin?section=players{ev_q}{gen_q}{unassigned_q}{search_q}&msg={quote_plus(notice)}"


@app.post("/admin/players/{reg_id}/assign")
def admin_assign_player(
    reg_id: int,
    request: Request,
    team_id: Annotated[str, Form()] = "",
    team_role: Annotated[str, Form()] = "player",
    filter_event_id: Annotated[str, Form()] = "",
    filter_gender: Annotated[str, Form()] = "",
    filter_unassigned: Annotated[str, Form()] = "",
    filter_q: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    reg = db.get(PlayerRegistration, reg_id)
    if not reg:
        raise HTTPException(status_code=404, detail="Registered player not found.")

    target_team: Team | None = None
    parsed_team_id = _parse_pos_int(team_id)
    if parsed_team_id is not None:
        candidate = db.get(Team, parsed_team_id)
        if not candidate or candidate.event_id != reg.event_id:
            raise HTTPException(
                status_code=400,
                detail="Selected team does not belong to this player's registered event.",
            )
        if division_gender(candidate.division) != reg.gender:
            raise HTTPException(
                status_code=400,
                detail=f"Cannot assign a {reg.gender.title()} player to a {division_label(candidate.division)} team.",
            )
        target_team = candidate

    new_pw = set_player_team_role(db, reg, target_team, desired_role=team_role.strip())
    db.commit()
    notice = f"Updated {reg.full_name} ({reg.roll_no}) -> {target_team.name if target_team else 'Unassigned'} [{reg.team_role.replace('_', ' ').title()}]."
    if new_pw:
        notice += " Login password initialized (check Player Login Password column)."
    return RedirectResponse(
        url=_players_redirect_url(
            notice,
            filter_event_id=filter_event_id,
            filter_gender=filter_gender,
            filter_unassigned=filter_unassigned,
            filter_q=filter_q,
        ),
        status_code=303,
    )


@app.post("/admin/players/{reg_id}/regenerate-password")
def admin_regenerate_player_password(
    reg_id: int,
    request: Request,
    filter_event_id: Annotated[str, Form()] = "",
    filter_gender: Annotated[str, Form()] = "",
    filter_unassigned: Annotated[str, Form()] = "",
    filter_q: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    reg = db.get(PlayerRegistration, reg_id)
    if not reg:
        raise HTTPException(status_code=404, detail="Registered player not found.")
    acc_phone = normalize_phone(reg.account.phone)
    reg_phone = normalize_phone(reg.phone)
    if (not acc_phone and reg_phone) or (len(acc_phone) < 10 and 10 <= len(reg_phone) <= 15):
        reg.account.phone = reg_phone
        acc_phone = reg_phone
    ensure_player_password(reg.account, force_regenerate=True)
    db.commit()
    if 10 <= len(acc_phone) <= 15:
        notice = f"Password reset to registered phone number for {reg.roll_no} (check Player Login Password column)."
    else:
        notice = f"No phone on file — generated fallback login password for {reg.roll_no} (check Player Login Password column)."
    return RedirectResponse(
        url=_players_redirect_url(
            notice,
            filter_event_id=filter_event_id,
            filter_gender=filter_gender,
            filter_unassigned=filter_unassigned,
            filter_q=filter_q,
        ),
        status_code=303,
    )


@app.post("/admin/players/{reg_id}/delete")
def admin_delete_player(
    reg_id: int,
    request: Request,
    filter_event_id: Annotated[str, Form()] = "",
    filter_gender: Annotated[str, Form()] = "",
    filter_unassigned: Annotated[str, Form()] = "",
    filter_q: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    reg = db.get(PlayerRegistration, reg_id)
    if not reg:
        raise HTTPException(status_code=404, detail="Registered player not found.")
    old_team = reg.team
    account = reg.account
    photo_to_delete = reg.photo_url
    name_label = f"{reg.full_name} ({reg.roll_no})"
    db.delete(reg)
    db.flush()
    if old_team:
        sync_team_leadership(db, old_team)
    remaining = db.scalars(
        select(PlayerRegistration).where(PlayerRegistration.account_id == account.id)
    ).first()
    if not remaining:
        db.delete(account)
    db.commit()
    if photo_to_delete:
        still_used = db.scalars(
            select(PlayerRegistration.id)
            .where(PlayerRegistration.photo_url == photo_to_delete)
            .limit(1)
        ).first()
        if still_used is None:
            delete_stored_image(photo_to_delete)
    return RedirectResponse(
        url=_players_redirect_url(
            f"Deleted registered player {name_label}",
            filter_event_id=filter_event_id,
            filter_gender=filter_gender,
            filter_unassigned=filter_unassigned,
            filter_q=filter_q,
        ),
        status_code=303,
    )


@app.post("/admin/events/{event_id}/matches/{match_slot}/update")
def admin_update_match(
    event_id: int,
    match_slot: str,
    request: Request,
    division: Annotated[str, Form()] = "",
    team1_id: Annotated[str, Form()] = "",
    team2_id: Annotated[str, Form()] = "",
    score: Annotated[str, Form()] = "",
    winner_id: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    event = db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    raw_div = division.strip().lower()
    allowed_divs = allowed_bracket_divisions_for_event(event.slug)
    if raw_div and raw_div not in allowed_divs:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid division '{division.strip()}' for {event.name}.",
        )
    clean_div = raw_div or allowed_divs[0]
    matches = ensure_event_bracket_slots(db, event.id, division=clean_div)
    target = next((m for m in matches if m.match_slot == match_slot), None)
    if not target:
        raise HTTPException(status_code=404, detail="Match slot not found.")

    valid_team_ids = {t.id for t in event.teams if t.division == clean_div}
    if target.round_name == "round1":
        t1_id = _parse_pos_int(team1_id)
        t2_id = _parse_pos_int(team2_id)
        resolved_t1 = t1_id if t1_id in valid_team_ids else None
        resolved_t2 = t2_id if t2_id in valid_team_ids else None
        if resolved_t1 is not None and resolved_t1 == resolved_t2:
            raise HTTPException(
                status_code=400,
                detail="Team 1 and Team 2 must be different teams.",
            )
        target.team1_id = resolved_t1
        target.team2_id = resolved_t2

    target.score = score.strip()[:100]
    win_id = _parse_pos_int(winner_id)
    target.winner_id = win_id if win_id in (target.team1_id, target.team2_id) else None

    sync_bracket_advancement(db, event.id, division=clean_div)
    db.commit()
    return RedirectResponse(
        url=f"/admin?section=fixtures&event_id={event_id}&division={clean_div}&msg=Bracket+updated",
        status_code=303,
    )
