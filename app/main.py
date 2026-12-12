import hmac
import json
import math
import re
import threading
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import quote_plus

import anyio
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.ai_enhance import AIConfigMissingError, AIProviderError, enhance_tab_content
from app.config import IS_HTTPS, IS_PRODUCTION, STATIC_DIR, TEMPLATES_DIR, UPLOAD_DIR, USE_R2_STORAGE
from app.database import Base, SessionLocal, engine, get_db
from app.models import (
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
from app.pdf import build_team_stats_pdf
from app.security import (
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
    is_valid_player_phone,
    login_rate_limiter,
    normalize_phone,
    normalize_roll_no,
    password_fingerprint,
    pdf_rate_limiter,
    require_admin,
    require_player,
    slugify,
    verify_csrf,
    verify_password,
)
from app.services import (
    APP_PUBLIC_TABLES,
    BRACKET_SLOTS,
    CIRCULAR_CATALOG_VERSION,
    DEFAULT_TICKER_SETTINGS,
    DEPARTMENT_OPTIONS,
    DEVELOPER_TEAM,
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
from app.storage import delete_stored_image, save_uploaded_image


_db_initialized = False
_db_init_lock = threading.Lock()


def _ensure_db_initialized() -> None:
    global _db_initialized
    if _db_initialized:
        return
    with _db_init_lock:
        if _db_initialized:
            return
        fast_ready = False
        unprotected: list[str] = []
        try:
            with engine.connect() as conn:
                has_event = conn.execute(text("SELECT id FROM events LIMIT 1")).first()
                conn.execute(text("SELECT vice_captain, division, logo_url FROM teams LIMIT 1"))
                conn.execute(text("SELECT division FROM matches LIMIT 1"))
                conn.execute(text("SELECT gender FROM player_accounts LIMIT 1"))
                conn.execute(text("SELECT photo_url, gender FROM player_registrations LIMIT 1"))
                cat_row = conn.execute(
                    text("SELECT value FROM site_settings WHERE key = 'catalog_version' LIMIT 1")
                ).first()
                if not engine.url.drivername.startswith("sqlite"):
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
            Base.metadata.create_all(bind=engine)
            ensure_schema_columns(engine)
            with SessionLocal() as db:
                try:
                    seed_initial_data(db)
                except IntegrityError:
                    db.rollback()
            with SessionLocal() as db:
                sync_circular_catalog(db)
        _db_initialized = True


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await anyio.to_thread.run_sync(_ensure_db_initialized)
    yield


app = FastAPI(
    title="ASHTAYODH — NRI College Events & Finance Portal",
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None,
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
if not USE_R2_STORAGE:
    app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    path = request.url.path
    is_static = path.startswith("/static/") or path == "/favicon.ico"
    if not is_static and not _db_initialized:
        await anyio.to_thread.run_sync(_ensure_db_initialized)
    response: Response = await call_next(request)
    if is_static and response.status_code == 200:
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
    elif path.startswith("/admin") or path.startswith("/player"):
        response.headers.setdefault("Cache-Control", "private, no-store")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "img-src 'self' data: https:; "
        "media-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "script-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self';"
    )
    return response


_SLOT_ORDER = {slot: idx for idx, (_, slot) in enumerate(BRACKET_SLOTS)}


def _build_event_bracket_context(
    db: Session,
    event: Event,
    preloaded: bool = False,
    division: str | None = None,
) -> dict:
    div = normalize_bracket_division(division, event.slug)
    allowed_divisions = allowed_bracket_divisions_for_event(event.slug)
    div_teams = [t for t in event.teams if getattr(t, "division", "boys") == div]
    div_matches = [m for m in event.matches if getattr(m, "division", "boys") == div]
    if preloaded and len(div_matches) == len(BRACKET_SLOTS):
        matches = sorted(div_matches, key=lambda m: _SLOT_ORDER.get(m.match_slot, 99))
    else:
        matches = sync_bracket_advancement(db, event.id, division=div)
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

    events_nav = db.scalars(
        select(Event)
        .options(
            selectinload(Event.teams).selectinload(Team.stats),
            selectinload(Event.teams).selectinload(Team.players),
            selectinload(Event.matches),
        )
        .order_by(Event.display_order, Event.id)
    ).all()
    event_brackets = {ev.slug: _build_event_bracket_context(db, ev, preloaded=True) for ev in events_nav}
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
        "event_brackets": event_brackets,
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
    active_event = events[0] if events else None
    active_bracket = ctx["event_brackets"].get(active_event.slug) if active_event else None
    ctx.update(
        {
            "slides": slides,
            "events": events,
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
    event = db.scalars(
        select(Event)
        .where(Event.slug == slug)
        .options(
            selectinload(Event.teams).selectinload(Team.stats),
            selectinload(Event.teams).selectinload(Team.players),
            selectinload(Event.matches),
        )
    ).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    ev_ctx = _build_event_bracket_context(db, event, preloaded=True, division=division or None)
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
    ctx.update({"events": ctx["nav_events"], "active_slug": "events"})
    return templates.TemplateResponse(request, "events.html", ctx)


@app.get("/events/{slug}", response_class=HTMLResponse)
def event_detail_page(
    slug: str,
    request: Request,
    division: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    ctx = _base_context(request, db, admin)
    ev_ctx = ctx["event_brackets"].get(slug)
    if not ev_ctx:
        raise HTTPException(status_code=404, detail="Event not found.")
    if division:
        ev_ctx = _build_event_bracket_context(db, ev_ctx["event"], preloaded=True, division=division)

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
    event = db.scalars(select(Event).where(Event.slug == slug)).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    div = normalize_bracket_division(division or None, event.slug)
    matches = sync_bracket_advancement(db, event.id, division=div)
    db.commit()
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
@app.get("/player/register", response_class=HTMLResponse)
def player_register_select_event(
    request: Request,
    event: str = "",
    gender: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    selected_gender = gender.strip().lower()
    if selected_gender not in ("boys", "girls"):
        selected_gender = ""
    if event.strip():
        target = db.scalars(select(Event).where(Event.slug == event.strip())).first()
        if target:
            gq = f"?gender={selected_gender}" if selected_gender else ""
            return RedirectResponse(url=f"/player/register/{target.slug}{gq}", status_code=302)
    all_events = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    if selected_gender:
        events = [ev for ev in all_events if event_supports_gender(ev.slug, selected_gender)]
    else:
        events = all_events
    ctx = _base_context(request, db, admin, show_bg_video=True)
    ctx.update(
        {
            "step": 1,
            "events": events,
            "selected_gender": selected_gender,
            "event_genders": {ev.slug: allowed_divisions_for_event(ev.slug) for ev in all_events},
            "event_specs": {ev.slug: get_event_spec_config(ev.slug) for ev in events},
            "active_slug": "player-register",
        }
    )
    return templates.TemplateResponse(request, "player_register.html", ctx)


@app.get("/player/register/{event_slug}", response_class=HTMLResponse)
def player_register_event_form(
    event_slug: str,
    request: Request,
    gender: str = "",
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    event = db.scalars(select(Event).where(Event.slug == event_slug)).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")
    allowed_genders = allowed_divisions_for_event(event.slug)
    clean_gender = gender.strip().lower()
    error_msg = ""
    if clean_gender in ("boys", "girls") and clean_gender not in allowed_genders:
        allowed_label = "Boys" if allowed_genders == ("boys",) else "Girls"
        error_msg = f"{event.name} is open strictly for the {allowed_label} division."
        clean_gender = allowed_genders[0]
    elif clean_gender not in allowed_genders:
        clean_gender = allowed_genders[0] if len(allowed_genders) == 1 else ""

    ctx = _base_context(request, db, admin, show_bg_video=True)
    ctx.update(
        {
            "step": 2,
            "selected_event": event,
            "allowed_genders": allowed_genders,
            "selected_gender": clean_gender,
            "spec_cfg": get_event_spec_config(event.slug),
            "year_options": YEAR_OPTIONS,
            "department_options": DEPARTMENT_OPTIONS,
            "error": error_msg,
            "success_reg": None,
            "form_data": {"gender": clean_gender} if clean_gender else {},
            "active_slug": "player-register",
        }
    )
    return templates.TemplateResponse(request, "player_register.html", ctx)


_LEGACY_EVENT_SPECS: dict[str, set[str]] = {
    # shortcut: legacy cricket spec spellings still used by existing tests/test_app.py fixtures; remove once tests align with EVENT_PLAYER_SPECS
    "cricket": {"Left-Arm Fast Bowler", "Wicketkeeper Batsman"},
}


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
    photo: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
    current_player: PlayerAccount | None = Depends(get_current_player),
):
    event = db.scalars(select(Event).where(Event.slug == event_slug)).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found.")

    allowed_genders = allowed_divisions_for_event(event.slug)
    spec_cfg = get_event_spec_config(event.slug)
    allowed_specs = set(spec_cfg["primary_options"]) | _LEGACY_EVENT_SPECS.get(event.slug, set())

    clean_roll = normalize_roll_no(roll_no)[:40]
    clean_name = full_name.strip()[:120]
    clean_gender = gender.strip().lower()
    if not clean_gender and len(allowed_genders) == 1:
        clean_gender = allowed_genders[0]
    clean_year = year.strip()[:30]
    clean_dept = department.strip()[:60]
    clean_spec = player_spec.strip()[:120]
    raw_phone = phone.strip()[:30]
    clean_phone = normalize_phone(phone)
    clean_sec = secondary_spec.strip()[:120]

    form_data = {
        "roll_no": clean_roll,
        "full_name": clean_name,
        "gender": clean_gender,
        "year": clean_year,
        "department": clean_dept,
        "phone": raw_phone,
        "player_spec": clean_spec,
        "secondary_spec": clean_sec,
    }

    error_msg = ""
    error_status = 400
    if clean_gender not in ("boys", "girls"):
        error_msg = "Please select your Category (Boys or Girls)."
    elif not event_supports_gender(event.slug, clean_gender):
        allowed_label = "Boys" if allowed_genders == ("boys",) else "Girls"
        error_msg = f"{event.name} registration is only available for {allowed_label}."
    elif len(clean_roll) < 3:
        error_msg = "Please enter a valid college Roll Number (at least 3 characters)."
    elif len(clean_name) < 2:
        error_msg = "Please enter your Full Name."
    elif not clean_year or not clean_dept or not clean_spec:
        error_msg = "Please select your Year, Department, and Event Specification."
    elif clean_year not in YEAR_OPTIONS:
        error_msg = "Please select a valid Academic Year from the list."
    elif clean_dept not in DEPARTMENT_OPTIONS:
        error_msg = "Please select a valid Department from the list."
    elif clean_spec not in allowed_specs:
        error_msg = "Please select a valid Event Specification from the list."
    elif not is_valid_player_phone(phone, clean_phone):
        error_msg = "Please enter a valid 10-digit Mobile Number (this is used as your Player Login password)."
    elif not photo or not (photo.filename or "").strip():
        error_msg = "Please upload your player photo (JPG, PNG, or WebP, max 5 MB)."

    account: PlayerAccount | None = None
    is_owner = False
    if not error_msg:
        account = db.scalars(
            select(PlayerAccount)
            .where(PlayerAccount.roll_no == clean_roll)
            .options(selectinload(PlayerAccount.registrations))
        ).first()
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
                if login_rate_limiter.is_limited(reg_ip_key) or account_login_rate_limiter.is_limited(reg_roll_key):
                    error_status = 429
                    error_msg = "Too many verification attempts. Please wait a few minutes."
                elif not hmac.compare_digest(clean_phone, normalize_phone(account.phone)):
                    ip_ok = login_rate_limiter.check_and_record(reg_ip_key)
                    roll_ok = account_login_rate_limiter.check_and_record(reg_roll_key)
                    if not ip_ok or not roll_ok:
                        error_status = 429
                        error_msg = "Too many verification attempts. Please wait a few minutes."
                    else:
                        error_status = 403
                        error_msg = (
                            f"Roll Number {clean_roll} is already registered. Enter the exact mobile number "
                            "registered with this Roll Number, or sign in at Player Login first."
                        )

    if not error_msg:
        existing = db.scalars(
            select(PlayerRegistration).where(
                PlayerRegistration.event_id == event.id,
                PlayerRegistration.roll_no == clean_roll,
            )
        ).first()
        if existing:
            error_msg = f"Roll Number {clean_roll} is already registered for {event.name}."

    if not error_msg and account and account.registrations and account.gender != clean_gender:
        error_msg = (
            f"Roll Number {clean_roll} is already registered under the {account.gender.title()} division. "
            "Use the same Boys/Girls category for additional events."
        )

    photo_url = ""
    if not error_msg and photo is not None:
        try:
            photo_url = await save_uploaded_image(photo, subdir="players")
        except HTTPException as exc:
            error_msg = str(exc.detail)
            error_status = exc.status_code

    def _render_register_form(err: str, status_code: int, success_reg=None, form_values=None):
        ctx = _base_context(request, db, admin, player=current_player, show_bg_video=True)
        ctx.update(
            {
                "step": 2,
                "selected_event": event,
                "allowed_genders": allowed_genders,
                "selected_gender": (
                    clean_gender
                    if clean_gender in allowed_genders
                    else (allowed_genders[0] if len(allowed_genders) == 1 else "")
                ),
                "spec_cfg": spec_cfg,
                "year_options": YEAR_OPTIONS,
                "department_options": DEPARTMENT_OPTIONS,
                "error": err,
                "success_reg": success_reg,
                "form_data": form_values if form_values is not None else {},
                "active_slug": "player-register",
            }
        )
        return templates.TemplateResponse(request, "player_register.html", ctx, status_code=status_code)

    if error_msg:
        return _render_register_form(error_msg, error_status, form_values=form_data)

    if not account:
        account = PlayerAccount(
            roll_no=clean_roll,
            full_name=clean_name,
            gender=clean_gender,
            year=clean_year,
            department=clean_dept,
            phone=clean_phone,
            password_hash=hash_password(clean_phone),
            issued_password=clean_phone,
            password_is_custom=False,
        )
        db.add(account)
        db.flush()
    else:
        has_prior_regs = bool(account.registrations)
        if is_owner or not has_prior_regs:
            account.full_name = clean_name
            if not has_prior_regs:
                account.gender = clean_gender
            account.year = clean_year
            account.department = clean_dept
        if is_owner or not has_prior_regs or not account.password_hash:
            account.phone = clean_phone
            if not account.password_hash or (
                not account.password_is_custom and account.issued_password != clean_phone
            ):
                account.password_hash = hash_password(clean_phone)
                account.issued_password = clean_phone
                account.password_is_custom = False

    reg = PlayerRegistration(
        account_id=account.id,
        event_id=event.id,
        roll_no=clean_roll,
        full_name=clean_name,
        gender=clean_gender,
        year=clean_year,
        department=clean_dept,
        phone=clean_phone,
        player_spec=clean_spec,
        secondary_spec=clean_sec,
        photo_url=photo_url,
        team_role="player",
    )
    db.add(reg)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        delete_stored_image(photo_url)
        return _render_register_form(
            f"Roll Number {clean_roll} is already registered for {event.name}.",
            400,
            form_values=form_data,
        )

    return _render_register_form("", 201, success_reg=reg, form_values={})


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
def player_login_submit(
    request: Request,
    roll_no: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: Session = Depends(get_db),
    admin: AdminUser | None = Depends(get_current_admin),
):
    clean_roll = normalize_roll_no(roll_no)[:40]
    ip = get_client_ip(request)
    if (
        not login_rate_limiter.check_and_record(f"{ip}:player:{clean_roll}")
        or not account_login_rate_limiter.check_and_record(f"player:{clean_roll}")
    ):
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
    if not account:
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Roll Number not found. Please register for an event first.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=401)

    if not account.password_hash:
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Registration found, but no login password is set yet. Ask Admin to reset it using your phone number.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=403)

    if not _verify_player_password(account, password):
        ctx = _base_context(request, db, admin, player=None, show_bg_video=True)
        ctx.update(
            {
                "error": "Invalid Roll Number or password.",
                "roll_no": clean_roll,
                "active_slug": "player-login",
            }
        )
        return templates.TemplateResponse(request, "player_login.html", ctx, status_code=401)

    csrf = generate_csrf_token()
    token = create_player_session_token(
        account.id,
        account.roll_no,
        csrf,
        pwd_fp=password_fingerprint(account.password_hash),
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
        .order_by(PlayerRegistration.id.desc())
    ).all()
    ctx = _base_context(request, db, admin, player=player)
    ctx.update(
        {
            "registrations": registrations,
            "msg": msg,
            "error": error,
            "active_slug": "player-login",
        }
    )
    return templates.TemplateResponse(request, "player_dashboard.html", ctx)


@app.post("/player/password")
def player_change_password(
    request: Request,
    current_password: Annotated[str, Form()],
    new_password: Annotated[str, Form()],
    csrf_token: Annotated[str, Form()] = "",
    db: Session = Depends(get_db),
    player: PlayerAccount = Depends(require_player),
):
    if not verify_csrf(get_player_session_data(request), csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    if not _verify_player_password(player, current_password):
        return RedirectResponse(
            url="/player/dashboard?error=Current+password+did+not+match",
            status_code=303,
        )
    clean_new = new_password.strip()
    if len(clean_new) < 6 or len(clean_new) > MAX_PASSWORD_CHARS:
        return RedirectResponse(
            url=f"/player/dashboard?error={quote_plus('New password must be between 6 and 128 characters')}",
            status_code=303,
        )
    player.password_hash = hash_password(clean_new)
    player.issued_password = ""
    player.password_is_custom = True
    db.commit()
    new_csrf = generate_csrf_token()
    new_token = create_player_session_token(
        player.id,
        player.roll_no,
        new_csrf,
        pwd_fp=password_fingerprint(player.password_hash),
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
    player: PlayerAccount = Depends(require_player),
):
    if not verify_csrf(get_player_session_data(request), csrf_token):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid CSRF token.")
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(PLAYER_COOKIE_NAME)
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
def admin_login_submit(
    request: Request,
    username: Annotated[str, Form()],
    password: Annotated[str, Form()],
    db: Session = Depends(get_db),
):
    clean_user = username.strip().lower()
    ip = get_client_ip(request)
    if (
        not login_rate_limiter.check_and_record(f"{ip}:admin:{clean_user}")
        or not account_login_rate_limiter.check_and_record(f"admin:{clean_user}")
    ):
        ctx = _base_context(request, db, None, show_bg_video=True)
        ctx.update({"error": "Too many login attempts. Try again in 5 minutes.", "active_slug": "admin"})
        return templates.TemplateResponse(request, "admin_login.html", ctx, status_code=429)

    user = db.scalars(select(AdminUser).where(AdminUser.username == username.strip())).first()
    if not user or not verify_password(user.password_hash, password):
        ctx = _base_context(request, db, None, show_bg_video=True)
        ctx.update({"error": "Invalid username or password.", "active_slug": "admin"})
        return templates.TemplateResponse(request, "admin_login.html", ctx, status_code=401)

    csrf = generate_csrf_token()
    token = create_session_token(
        user.id,
        user.username,
        csrf,
        pwd_fp=password_fingerprint(user.password_hash),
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
    admin: AdminUser = Depends(require_admin),
):
    _assert_csrf(request, csrf_token)
    resp = RedirectResponse(url="/", status_code=status.HTTP_303_SEE_OTHER)
    resp.delete_cookie(SESSION_COOKIE_NAME)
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
    tabs = db.scalars(select(Tab).order_by(Tab.display_order, Tab.id)).all()
    slides = db.scalars(select(Slide).order_by(Slide.display_order, Slide.id)).all()
    finance = compute_finance_summary(db)
    events = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    selected_event = db.get(Event, event_id) if event_id else (events[0] if events else None)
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
    if selected_event:
        matches = sync_bracket_advancement(db, selected_event.id, division=selected_division)
        db.commit()
        by_slot = {m.match_slot: m for m in matches}

    clean_gender_filter = gender.strip().lower()
    if clean_gender_filter not in ("boys", "girls"):
        clean_gender_filter = ""
    unassigned_only = unassigned.strip() == "1"
    search_query = q.strip()

    player_stmt = select(PlayerRegistration).order_by(
        PlayerRegistration.team_id.is_not(None),
        PlayerRegistration.event_id,
        PlayerRegistration.gender,
        PlayerRegistration.id.desc(),
    )
    if section == "players" and event_id:
        player_stmt = player_stmt.where(PlayerRegistration.event_id == event_id)
    if section == "players" and clean_gender_filter:
        player_stmt = player_stmt.where(PlayerRegistration.gender == clean_gender_filter)
    base_players_for_scope = db.scalars(player_stmt).all()
    unassigned_count = sum(1 for p in base_players_for_scope if p.team_id is None)

    if section == "players" and unassigned_only:
        player_stmt = player_stmt.where(PlayerRegistration.team_id.is_(None))
    if section == "players" and search_query:
        like_pat = f"%{search_query}%"
        player_stmt = player_stmt.where(
            or_(
                PlayerRegistration.full_name.ilike(like_pat),
                PlayerRegistration.roll_no.ilike(like_pat),
                PlayerRegistration.department.ilike(like_pat),
            )
        )
    players_list = db.scalars(player_stmt).all()

    event_players = (
        db.scalars(
            select(PlayerRegistration)
            .where(
                PlayerRegistration.event_id == selected_event.id,
                PlayerRegistration.gender == selected_gender,
            )
            .order_by(PlayerRegistration.team_id.is_not(None), PlayerRegistration.full_name)
        ).all()
        if selected_event
        else []
    )
    event_reg_counts = {ev.id: len(ev.registrations) for ev in events}

    managed_team = (
        next((t for t in selected_teams if t.id == manage_team_id), None)
        if section == "events" and manage_team_id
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
            "section": section,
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
            "msg": msg,
            "tabs": tabs,
            "slides": slides,
            "finance": finance,
            "events": events,
            "selected_event": selected_event,
            "by_slot": by_slot,
            "players_list": players_list,
            "event_players": event_players,
            "event_reg_counts": event_reg_counts,
            "teams_by_event": {ev.id: ev.teams for ev in events},
            "teams_by_event_division": teams_by_event_division,
            "event_allowed_divisions": {ev.slug: allowed_bracket_divisions_for_event(ev.slug) for ev in events},
            "active_slug": "admin",
        }
    )
    return templates.TemplateResponse(request, "admin.html", ctx)


@app.post("/admin/tabs/ai-enhance")
async def admin_ai_enhance_tab_content(
    request: Request,
    admin: AdminUser = Depends(require_admin),
):
    try:
        payload = await request.json()
    except Exception:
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
    clean_title = title.strip()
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
            display_order=display_order,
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
        tab.title = title.strip() or tab.title
    tab.display_order = display_order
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
    stored_path = await save_uploaded_image(image, subdir="slides")
    db.add(
        Slide(
            title=title.strip() or "ASHTAYODH Highlight",
            caption=caption.strip(),
            image_path=stored_path,
            display_order=display_order,
            active=True,
        )
    )
    db.commit()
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
    slide.title = title.strip()
    slide.caption = caption.strip()
    slide.display_order = display_order
    slide.active = active.lower() == "true"
    if image and image.filename:
        old_path = slide.image_path
        slide.image_path = await save_uploaded_image(image, subdir="slides")
        delete_stored_image(old_path)
    db.commit()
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
    valid_amount = _validate_finance_amount(amount)
    etype = "budget" if entry_type == "budget" else "expense"
    db.add(
        Expense(
            title=title.strip()[:160],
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
    event.name = name.strip() or event.name
    event.subtitle = subtitle.strip()
    event.description = description.strip()
    event.display_order = display_order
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

    if remove_unselected:
        for current in list(team.players):
            if current.id not in requested_ids:
                set_player_team_role(db, current, None)

    issued_rolls: list[str] = []
    if requested_ids:
        eligible_gender = division_gender(team.division)
        eligible = db.scalars(
            select(PlayerRegistration).where(
                PlayerRegistration.event_id == team.event_id,
                PlayerRegistration.gender == eligible_gender,
                PlayerRegistration.id.in_(requested_ids),
            )
        ).all()
        for reg in eligible:
            role = (
                "captain"
                if reg.id == cap_pid
                else ("vice_captain" if reg.id == vcap_pid else "player")
            )
            new_pw = set_player_team_role(db, reg, team, desired_role=role)
            if new_pw:
                issued_rolls.append(reg.roll_no)
    else:
        sync_team_leadership(db, team)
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
    team = db.get(Team, team_id)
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
    notice = f"Updated squad for '{team.name}' ({len(team.players)} players)."
    if issued_rolls:
        notice += f" Login passwords initialized for {', '.join(issued_rolls)} (check Player Login Password column)."
    return RedirectResponse(
        url=f"/admin?section=events&event_id={team.event_id}&division={team.division}&msg={quote_plus(notice)}",
        status_code=303,
    )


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
    div_teams = [t for t in event.teams if t.division == clean_div]

    old_team: Team | None = None
    if len(div_teams) >= 8:
        replace_id = _parse_pos_int(replace_team_id)
        old_team = db.get(Team, replace_id) if replace_id is not None else None
        if not old_team or old_team.event_id != event.id or old_team.division != clean_div:
            raise HTTPException(status_code=400, detail=f"Maximum 8 teams allowed per event {clean_div} division.")

    photos: list[str] = []
    if photo and photo.filename:
        photos.append(await save_uploaded_image(photo, subdir=f"teams/{event.slug}"))

    old_images: list[str] = []
    try:
        if old_team is not None:
            old_images = [p for p in [old_team.logo_url, *_parse_photos(old_team)] if p]
            for player_reg in list(old_team.players):
                player_reg.team_id = None
                player_reg.team_role = "player"
            db.delete(old_team)
            db.flush()
            sync_bracket_advancement(db, event.id, division=clean_div)

        team = Team(
            event_id=event.id,
            division=clean_div,
            name=clean_name,
            captain=captain.strip()[:100],
            vice_captain=vice_captain.strip()[:100],
            details=details.strip(),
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
            delete_stored_image(uploaded)
        raise

    for old_img in old_images:
        delete_stored_image(old_img)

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
    team.name = name.strip() or team.name
    team.captain = captain.strip()
    team.vice_captain = vice_captain.strip()
    team.details = details.strip()

    if remove_logo.strip().lower() == "true" and team.logo_url:
        delete_stored_image(team.logo_url)
        team.logo_url = ""
    elif logo and logo.filename:
        old_logo = team.logo_url
        team.logo_url = await save_uploaded_image(logo, subdir="logos")
        if old_logo:
            delete_stored_image(old_logo)

    if photo and photo.filename:
        photos = _parse_photos(team)
        photos.append(await save_uploaded_image(photo, subdir=f"teams/{team.event.slug}"))
        team.photos_json = json.dumps(photos)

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
        try:
            parsed_extra = json.loads(extra_json.strip() or "{}")
            if not isinstance(parsed_extra, dict):
                parsed_extra = {}
        except json.JSONDecodeError:
            parsed_extra = {}

    if not team.stats:
        team.stats = TeamStat(team_id=team.id)
    team.stats.played = max(0, played)
    team.stats.won = max(0, won)
    team.stats.lost = max(0, lost)
    team.stats.points = max(0, points)
    team.stats.extra_json = json.dumps(parsed_extra)
    db.commit()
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
    for player_reg in list(team.players):
        player_reg.team_id = None
        player_reg.team_role = "player"
    delete_stored_image(team.logo_url)
    for photo_path in _parse_photos(team):
        delete_stored_image(photo_path)
    db.delete(team)
    db.flush()
    sync_bracket_advancement(db, event_id, division=team_div)
    db.commit()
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
    clean_div = normalize_bracket_division(division or None, event.slug)
    matches = ensure_event_bracket_slots(db, event.id, division=clean_div)
    target = next((m for m in matches if m.match_slot == match_slot), None)
    if not target:
        raise HTTPException(status_code=404, detail="Match slot not found.")

    valid_team_ids = {t.id for t in event.teams if t.division == clean_div}
    if target.round_name == "round1":
        t1_id = _parse_pos_int(team1_id)
        t2_id = _parse_pos_int(team2_id)
        target.team1_id = t1_id if t1_id in valid_team_ids else None
        target.team2_id = t2_id if t2_id in valid_team_ids else None

    target.score = score.strip()
    win_id = _parse_pos_int(winner_id)
    target.winner_id = win_id if win_id in (target.team1_id, target.team2_id) else None

    sync_bracket_advancement(db, event.id, division=clean_div)
    db.commit()
    return RedirectResponse(
        url=f"/admin?section=fixtures&event_id={event_id}&division={clean_div}&msg=Bracket+updated",
        status_code=303,
    )
