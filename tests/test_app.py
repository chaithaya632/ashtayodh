import io
import os
import re
import tempfile
from pathlib import Path
from PIL import Image
import pytest
from fastapi.testclient import TestClient

_TEST_TMP = Path(tempfile.mkdtemp(prefix="ashtayodh_test_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_TMP / 'test.db').as_posix()}"

import app.storage as storage_mod
storage_mod.UPLOAD_DIR = _TEST_TMP / "uploads"
storage_mod.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

from app.config import ADMIN_PASSWORD, ADMIN_USERNAME
from app.database import Base, SessionLocal, engine
from app.main import app
from app.security import login_rate_limiter, pdf_rate_limiter
from app.services import seed_initial_data


@pytest.fixture(autouse=True)
def reset_db():
    login_rate_limiter.clear()
    pdf_rate_limiter.clear()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_initial_data(db)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def _login_and_get_csrf(client: TestClient) -> str:
    resp = client.post(
        "/admin/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    dash = client.get("/admin")
    assert dash.status_code == 200
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', dash.text)
    assert match is not None
    return match.group(1)


def test_public_pages_and_8_events(client: TestClient):
    home = client.get("/")
    assert home.status_code == 200
    assert "ASHTAYODH" in home.text
    assert "Event by 2023 AHS &amp; MLS at NRI College of Medical Lab Technology" in home.text
    assert "Cricket" in home.text
    assert "nav-tree-flyout" in home.text
    assert 'data-select-tab="rules-honor"' in home.text
    # Background video must NOT play on non-login pages
    assert 'id="epicBgVideo"' not in home.text

    # Background video MUST render on Admin Login, Player Login, and Player Registration
    for video_route in ("/admin/login", "/player/login", "/player/register", "/player/register/cricket"):
        page = client.get(video_route)
        assert page.status_code == 200
        assert 'id="epicBgVideo"' in page.text
        assert "/static/video/epic-bg.mp4" in page.text

    partial_kabaddi = client.get("/partials/event/kabaddi")
    assert partial_kabaddi.status_code == 200
    assert "Kabaddi" in partial_kabaddi.text

    cricket_team_id = client.get("/api/events/cricket/bracket").json()["teams"][0]["id"]
    partial_stats = client.get(f"/partials/events/cricket/teams/{cricket_team_id}/stats")
    assert partial_stats.status_code == 200
    assert "Top Team Statistics" in partial_stats.text

    api_events = client.get("/api/events")
    assert api_events.status_code == 200
    events_json = api_events.json()
    assert len(events_json) == 8
    assert events_json[0]["name"] == "Cricket"
    assert [e["slug"] for e in events_json] == [
        "cricket",
        "kabaddi",
        "volleyball",
        "badminton",
        "carroms",
        "chess",
        "throwball-tennikoit",
        "athletics",
    ]

    cricket = client.get("/events/cricket")
    assert cricket.status_code == 200
    assert "Knockout Bracket" in cricket.text
    cricket_girls = client.get("/partials/event/cricket?division=girls")
    assert cricket_girls.status_code == 200
    assert "Girls" in cricket_girls.text


def test_admin_auth_and_csrf_protection(client: TestClient):
    unauth = client.get("/admin", follow_redirects=False)
    assert unauth.status_code == 303
    assert unauth.headers["location"] == "/admin/login"

    bad_login = client.post(
        "/admin/login",
        data={"username": ADMIN_USERNAME, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    csrf = _login_and_get_csrf(client)
    bad_csrf = client.post(
        "/admin/tabs/create",
        data={"title": "Sponsors", "csrf_token": "tampered"},
    )
    assert bad_csrf.status_code == 403

    ok_tab = client.post(
        "/admin/tabs/create",
        data={"title": "Sponsors", "display_order": "5", "is_public": "true", "content": "Gold sponsors", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert ok_tab.status_code == 303
    assert any(t["title"] == "Sponsors" for t in client.get("/api/tabs").json())


def test_fixed_tabs_cannot_be_deleted(client: TestClient):
    csrf = _login_and_get_csrf(client)
    tabs = client.get("/api/tabs").json()
    finance_tab = next(t for t in tabs if t["slug"] == "finance")
    resp = client.post(
        f"/admin/tabs/{finance_tab['id']}/delete",
        data={"csrf_token": csrf},
    )
    assert resp.status_code == 400


def test_finance_visibility_toggle_and_math(client: TestClient):
    pub_fin = client.get("/api/finance")
    assert pub_fin.status_code == 200
    data = pub_fin.json()
    assert data["balance"] == pytest.approx(data["total_budget"] - data["total_spent"])

    csrf = _login_and_get_csrf(client)
    # Add new expense and verify auto-calculation
    add_resp = client.post(
        "/admin/finance/create",
        data={
            "title": "Sound Upgrade",
            "entry_type": "expense",
            "amount": "5000",
            "note": "Stage mics",
            "expense_date": "2026-12-09",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert add_resp.status_code == 303
    updated = client.get("/api/finance").json()
    assert updated["total_spent"] == pytest.approx(data["total_spent"] + 5000.0)
    assert updated["balance"] == pytest.approx(updated["total_budget"] - updated["total_spent"])

    # Toggle Finance to Private
    client.post(
        "/admin/finance/visibility",
        data={"finance_is_public": "false", "csrf_token": csrf},
        follow_redirects=False,
    )
    # Public visitor (new client without admin cookie) gets 403
    with TestClient(app) as visitor:
        assert visitor.get("/finance").status_code == 403
        assert visitor.get("/api/finance").status_code == 403
    # Admin still sees /finance
    assert client.get("/finance").status_code == 200


def test_bracket_auto_advancement_and_pdf_export(client: TestClient):
    csrf = _login_and_get_csrf(client)
    bracket = client.get("/api/events/cricket/bracket").json()
    event_id = bracket["event"]["id"]
    r1_1 = next(m for m in bracket["matches"] if m["match_slot"] == "R1_1")
    alt_winner_id = r1_1["team2_id"]

    # Change Round 1 Match 1 winner to team2; SF_1 should auto-update and stale SF_1 winner cleared
    upd = client.post(
        f"/admin/events/{event_id}/matches/R1_1/update",
        data={
            "team1_id": str(r1_1["team1_id"]),
            "team2_id": str(r1_1["team2_id"]),
            "score": "155/6 vs 158/4",
            "winner_id": str(alt_winner_id),
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert upd.status_code == 303
    new_bracket = client.get("/api/events/cricket/bracket").json()
    sf1 = next(m for m in new_bracket["matches"] if m["match_slot"] == "SF_1")
    assert sf1["team1_id"] == alt_winner_id
    assert sf1["winner_id"] is None

    # Test Semi-Final Team Stats page + ReportLab PDF generation
    stats_page = client.get(f"/events/cricket/teams/{alt_winner_id}/stats")
    assert stats_page.status_code == 200
    assert "Top Team Statistics" in stats_page.text

    pdf_resp = client.get(f"/events/cricket/teams/{alt_winner_id}/stats.pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")


def test_safe_image_upload_validation_and_sanitization(client: TestClient):
    csrf = _login_and_get_csrf(client)

    # Reject disallowed extension
    bad_ext = client.post(
        "/admin/slides/create",
        data={"title": "Bad", "caption": "", "display_order": "7", "csrf_token": csrf},
        files={"image": ("payload.html", b"<script>alert(1)</script>", "text/html")},
    )
    assert bad_ext.status_code == 400

    # Accept valid PNG and sanitize/re-encode to WebP
    buf = io.BytesIO()
    Image.new("RGB", (120, 80), color=(88, 24, 24)).save(buf, format="PNG")
    buf.seek(0)
    ok_upload = client.post(
        "/admin/slides/create",
        data={"title": "Epic Banner", "caption": "Sanitized slide", "display_order": "7", "csrf_token": csrf},
        files={"image": ("banner.png", buf.getvalue(), "image/png")},
        follow_redirects=False,
    )
    assert ok_upload.status_code == 303
    slides = client.get("/api/slides").json()
    uploaded = next(s for s in slides if s["title"] == "Epic Banner")
    assert uploaded["image_path"].endswith(".webp")
    stored_file = storage_mod.UPLOAD_DIR / uploaded["image_path"].removeprefix("/uploads/")
    assert stored_file.is_file()
    stored_file.unlink(missing_ok=True)


def test_player_registration_team_wizard_roles_and_login(client: TestClient):
    # 1. Step 1 Boys vs Girls filtered event selection & Step 2 circular forms
    step1_boys = client.get("/player/register?gender=boys")
    assert step1_boys.status_code == 200
    assert "Cricket" in step1_boys.text
    assert "Volleyball" in step1_boys.text
    assert "/player/register/throwball-tennikoit" not in step1_boys.text

    step1_girls = client.get("/player/register?gender=girls")
    assert step1_girls.status_code == 200
    assert "Throwball &amp; Tennikoit" in step1_girls.text or "Throwball & Tennikoit" in step1_girls.text
    assert "/player/register/volleyball" not in step1_girls.text

    cricket_form = client.get("/player/register/cricket?gender=boys")
    assert cricket_form.status_code == 200
    assert "B.Sc. (MLT)" in cricket_form.text
    assert "Right-Hand Batsman" in cricket_form.text

    def _sample_png() -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (180, 180), color=(216, 168, 88)).save(buf, format="PNG")
        return buf.getvalue()

    # Cross-gender restrictions: Girls cannot register for Boys-only Volleyball & Boys cannot for Throwball/Tennikoit
    bad_vb = client.post(
        "/player/register/volleyball",
        data={
            "gender": "girls",
            "roll_no": "23MLT900",
            "full_name": "Kavya Sri",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Setter",
        },
        files={"photo": ("kavya.png", _sample_png(), "image/png")},
    )
    assert bad_vb.status_code == 400
    assert "Boys" in bad_vb.text

    bad_tt = client.post(
        "/player/register/throwball-tennikoit",
        data={
            "gender": "boys",
            "roll_no": "23MLT901",
            "full_name": "Kiran Raj",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Tennikoit — Singles Specialist",
        },
        files={"photo": ("kiran.png", _sample_png(), "image/png")},
    )
    assert bad_tt.status_code == 400
    assert "Girls" in bad_tt.text

    # Registration without required photo is rejected
    no_photo = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23kp1a0501",
            "full_name": "Arjun Varma",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Right-Hand Batsman",
        },
    )
    assert no_photo.status_code == 400
    assert "upload your player photo" in no_photo.text

    # Register Cricket Boy, Athletics Boy (same roll), Kabaddi Boy, and Cricket Girl
    r1 = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23kp1a0501",
            "full_name": "Arjun Varma",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "phone": "9876543210",
            "player_spec": "Right-Hand Batsman",
            "secondary_spec": "Opening Striker",
        },
        files={"photo": ("arjun.png", _sample_png(), "image/png")},
    )
    assert r1.status_code == 201
    assert "23KP1A0501" in r1.text
    photo_match = re.search(r'/uploads/players/[a-f0-9]+\.webp', r1.text)
    assert photo_match is not None
    arjun_photo_url = photo_match.group(0)

    # Same roll_no cannot switch gender across events
    wrong_gender_same_roll = client.post(
        "/player/register/kabaddi",
        data={
            "gender": "girls",
            "roll_no": "23KP1A0501",
            "full_name": "Arjun Varma",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Raider (Right/Left)",
        },
        files={"photo": ("bad.png", _sample_png(), "image/png")},
    )
    assert wrong_gender_same_roll.status_code == 400
    assert "Boys division" in wrong_gender_same_roll.text

    # Duplicate same-event registration is rejected cleanly
    dup = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23KP1A0501",
            "full_name": "Arjun Varma",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Right-Hand Batsman",
        },
        files={"photo": ("dup.png", _sample_png(), "image/png")},
    )
    assert dup.status_code == 400
    assert "already registered" in dup.text

    # Same roll_no can register for Athletics (boys)
    r_ath = client.post(
        "/player/register/athletics",
        data={
            "gender": "boys",
            "roll_no": "23KP1A0501",
            "full_name": "Arjun Varma",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "100m Run",
        },
        files={"photo": ("arjun_ath.png", _sample_png(), "image/png")},
    )
    assert r_ath.status_code == 201

    # Different boy registers ONLY for Kabaddi
    r_kab = client.post(
        "/player/register/kabaddi",
        data={
            "gender": "boys",
            "roll_no": "23KP1A0499",
            "full_name": "Bhanu Teja",
            "year": "B.Sc. 2nd Year",
            "department": "Radiology",
            "player_spec": "Raider (Right/Left)",
        },
        files={"photo": ("bhanu.png", _sample_png(), "image/png")},
    )
    assert r_kab.status_code == 201
    kab_photo_match = re.search(r'/uploads/players/[a-f0-9]+\.webp', r_kab.text)
    assert kab_photo_match is not None
    kab_photo_file = storage_mod.UPLOAD_DIR / kab_photo_match.group(0).removeprefix("/uploads/")
    assert kab_photo_file.is_file()

    # Girl registers for Cricket (Girls division)
    r_girl = client.post(
        "/player/register/cricket",
        data={
            "gender": "girls",
            "roll_no": "23MLT201",
            "full_name": "Divya Lakshmi",
            "year": "Diploma 2nd Year",
            "department": "Cardiology / Cathlab",
            "player_spec": "Batting All-Rounder",
        },
        files={"photo": ("divya.png", _sample_png(), "image/png")},
    )
    assert r_girl.status_code == 201

    # Player cannot login before getting into a team (password not generated yet)
    pre_login = client.post(
        "/player/login",
        data={"roll_no": "23KP1A0501", "password": "anything"},
    )
    assert pre_login.status_code == 403

    # 2. Admin Create Team Step 2 filters strictly by BOTH Event AND Division (Boys vs Girls)
    csrf = _login_and_get_csrf(client)
    players_page = client.get("/admin?section=players")
    assert players_page.status_code == 200
    assert "Arjun Varma" in players_page.text
    assert "Divya Lakshmi" in players_page.text

    events = client.get("/api/events").json()
    cricket_ev = next(e for e in events if e["slug"] == "cricket")
    kabaddi_ev = next(e for e in events if e["slug"] == "kabaddi")

    # Cricket Boys wizard MUST list Arjun (Boys), and NEVER Bhanu (Kabaddi) or Divya (Girls)
    wiz_cricket_boys = client.get(f"/admin?section=events&create_step=2&event_id={cricket_ev['id']}&division=boys")
    assert wiz_cricket_boys.status_code == 200
    assert "23KP1A0501" in wiz_cricket_boys.text
    assert "23KP1A0499" not in wiz_cricket_boys.text
    assert "23MLT201" not in wiz_cricket_boys.text

    # Cricket Girls wizard MUST list Divya (Girls), and NEVER Arjun (Boys)
    wiz_cricket_girls = client.get(f"/admin?section=events&create_step=2&event_id={cricket_ev['id']}&division=girls")
    assert wiz_cricket_girls.status_code == 200
    assert "23MLT201" in wiz_cricket_girls.text
    assert "23KP1A0501" not in wiz_cricket_girls.text

    wiz_kabaddi = client.get(f"/admin?section=events&create_step=2&event_id={kabaddi_ev['id']}&division=boys")
    assert wiz_kabaddi.status_code == 200
    assert "23KP1A0499" in wiz_kabaddi.text
    assert "23KP1A0501" not in wiz_kabaddi.text

    # Delete 1 seeded Cricket Boys team (max 8) and create a new Boys team drafting Arjun as Captain
    boys_bracket = client.get("/api/events/cricket/bracket?division=boys").json()
    girls_bracket = client.get("/api/events/cricket/bracket?division=girls").json()
    drop_team_id = boys_bracket["teams"][-1]["id"]
    girls_team_id = girls_bracket["teams"][0]["id"]
    client.post(f"/admin/teams/{drop_team_id}/delete", data={"csrf_token": csrf}, follow_redirects=False)

    arjun_reg_match = re.search(r'name="player_ids"\s+value="(\d+)"', wiz_cricket_boys.text)
    assert arjun_reg_match is not None
    arjun_reg_id = arjun_reg_match.group(1)

    # Admin cannot assign a Boy player to a Girls team
    bad_assign = client.post(
        f"/admin/players/{arjun_reg_id}/assign",
        data={"team_id": str(girls_team_id), "team_role": "player", "csrf_token": csrf},
    )
    assert bad_assign.status_code == 400

    create_resp = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={
            "division": "boys",
            "name": "NRI Vanguard XI",
            "details": "Custom squad drafted from registered players",
            "captain_player_id": arjun_reg_id,
            "player_ids": [arjun_reg_id],
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 303

    # Admin uploads Team Logo AFTER creating the team and verifies visibility across all views
    new_team = next(
        t for t in client.get("/api/events/cricket/bracket?division=boys").json()["teams"] if t["name"] == "NRI Vanguard XI"
    )
    logo_resp = client.post(
        f"/admin/teams/{new_team['id']}/update",
        data={
            "name": "NRI Vanguard XI",
            "captain": "Arjun Varma (23KP1A0501)",
            "vice_captain": "",
            "details": "Custom squad with logo",
            "played": "1",
            "won": "1",
            "lost": "0",
            "points": "4",
            "extra_json": "{}",
            "csrf_token": csrf,
        },
        files={"logo": ("team_crest.png", _sample_png(), "image/png")},
        follow_redirects=False,
    )
    assert logo_resp.status_code == 303

    updated_team = next(
        t for t in client.get("/api/events/cricket/bracket?division=boys").json()["teams"] if t["name"] == "NRI Vanguard XI"
    )
    assert updated_team["logo_url"].startswith("/uploads/logos/")
    team_logo_url = updated_team["logo_url"]
    assert (storage_mod.UPLOAD_DIR / team_logo_url.removeprefix("/uploads/")).is_file()

    # Verify Admin Registered Players shows generated password for 23KP1A0501
    players_after = client.get(f"/admin?section=players&event_id={cricket_ev['id']}&gender=boys")
    pw_match = re.search(r"ASH-[A-Z0-9]{6}", players_after.text)
    assert pw_match is not None
    issued_pw = pw_match.group(0)

    # 3. Player logs in with Roll No + system-generated random password
    with TestClient(app) as player_client:
        p_login = player_client.post(
            "/player/login",
            data={"roll_no": "23KP1A0501", "password": issued_pw},
            follow_redirects=False,
        )
        assert p_login.status_code == 303
        assert p_login.headers["location"] == "/player/dashboard"

        dash = player_client.get("/player/dashboard")
        assert dash.status_code == 200
        assert "NRI Vanguard XI" in dash.text
        assert "Captain" in dash.text

    # 4. Admin updates role to Vice-Captain and verifies both player photo & team logo on Details, Stats, and PDF
    upd_role = client.post(
        f"/admin/players/{arjun_reg_id}/assign",
        data={
            "team_id": str(new_team["id"]),
            "team_role": "vice_captain",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert upd_role.status_code == 303
    stats_partial = client.get(f"/partials/events/cricket/teams/{new_team['id']}/stats")
    assert "Vice-Captain: Arjun Varma (23KP1A0501)" in stats_partial.text
    assert arjun_photo_url in stats_partial.text
    assert team_logo_url in stats_partial.text

    team_details_page = client.get(f"/events/cricket/teams/{new_team['id']}")
    assert team_details_page.status_code == 200
    assert arjun_photo_url in team_details_page.text
    assert team_logo_url in team_details_page.text

    team_stats_full = client.get(f"/events/cricket/teams/{new_team['id']}/stats")
    assert team_stats_full.status_code == 200
    assert arjun_photo_url in team_stats_full.text
    assert team_logo_url in team_stats_full.text

    pdf = client.get(f"/events/cricket/teams/{new_team['id']}/stats.pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")

    # Admin deletes Kabaddi registration cleanly and removes stored photo
    kab_match = re.search(r'name="player_ids"\s+value="(\d+)"', wiz_kabaddi.text)
    assert kab_match is not None
    del_resp = client.post(
        f"/admin/players/{kab_match.group(1)}/delete",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert del_resp.status_code == 303
    assert "23KP1A0499" not in client.get("/admin?section=players").text
    assert not kab_photo_file.is_file()


def test_circular_catalog_upgrade_from_legacy_seed(client: TestClient):
    from app.models import Event, SiteSetting, Team
    from app.services import CIRCULAR_CATALOG_VERSION, sync_circular_catalog

    # Simulate legacy production DB state prior to circular update
    with SessionLocal() as db:
        db.query(SiteSetting).filter(SiteSetting.key == "catalog_version").delete()
        row = db.get(SiteSetting, "college_name")
        if row:
            row.value = "NRI Institute of Technology"
        for legacy_slug, target_slug in [
            ("chaturanga-chess", "chess"),
            ("nritya-classical-dance", "carroms"),
            ("rana-gatha-theatre", "throwball-tennikoit"),
        ]:
            ev = db.query(Event).filter(Event.slug == target_slug).first()
            if ev:
                ev.slug = legacy_slug
        # Remove seeded Girls teams/matches cleanly so upgrade must recreate them
        for tm in db.query(Team).filter(Team.division == "girls").all():
            db.delete(tm)
        db.commit()

    with SessionLocal() as db:
        seed_initial_data(db)
        sync_circular_catalog(db)
        assert db.get(SiteSetting, "catalog_version").value == CIRCULAR_CATALOG_VERSION
        assert "Medical Lab Technology" in db.get(SiteSetting, "college_name").value

    events = client.get("/api/events").json()
    assert len(events) == 8
    slugs = [e["slug"] for e in events]
    assert slugs == [
        "cricket",
        "kabaddi",
        "volleyball",
        "badminton",
        "carroms",
        "chess",
        "throwball-tennikoit",
        "athletics",
    ]
    assert len(client.get("/api/events/cricket/bracket?division=girls").json()["teams"]) == 8
    assert len(client.get("/api/events/throwball-tennikoit/bracket?division=girls").json()["teams"]) == 8


def test_admin_tab_ai_enhance_endpoint_and_ui(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    import httpx
    import app.config as cfg

    # 1. Unauthenticated request blocked with 401 JSON
    unauth = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Notice", "content": "test", "csrf_token": "x"},
        headers={"Accept": "application/json"},
    )
    assert unauth.status_code == 401

    csrf = _login_and_get_csrf(client)

    # 2. Both Add New Menu Tab and Existing Tabs render AI Enhance + Undo buttons
    tabs_page = client.get("/admin?section=tabs")
    assert tabs_page.status_code == 200
    assert tabs_page.text.count("data-ai-enhance") >= 5  # Add New Tab + 4 default tabs
    assert tabs_page.text.count("data-ai-undo") >= 5

    # 3. Bad CSRF rejected
    bad_csrf = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Notice", "content": "Draft", "csrf_token": "tampered"},
        headers={"Accept": "application/json"},
    )
    assert bad_csrf.status_code == 403

    # 4. Empty content rejected cleanly
    empty_resp = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Notice", "content": "   ", "csrf_token": csrf},
        headers={"Accept": "application/json"},
    )
    assert empty_resp.status_code == 400

    # 5. Without any configured AI key, endpoint returns helpful 503 setup message
    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "")
    monkeypatch.setattr(cfg, "GROQ_API_KEY", "")
    monkeypatch.setattr(cfg, "OPENAI_API_KEY", "")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    no_key = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Match Rules", "content": "student come 8.30 am bring id card", "csrf_token": csrf},
        headers={"Accept": "application/json"},
    )
    assert no_key.status_code == 503
    assert "GEMINI_API_KEY" in no_key.json()["detail"]

    # 6. With GEMINI_API_KEY configured, 503 on primary model falls back cleanly to next model
    calls: list[dict] = []

    class _BusyResp:
        status_code = 503

        @staticmethod
        def json():
            return {"error": {"code": 503, "message": "high demand"}}

    class _FakeResp:
        status_code = 200

        @staticmethod
        def json():
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": "All participating students must report to the college playground by 8:30 AM and carry a valid college ID card for entry."
                                }
                            ]
                        }
                    }
                ]
            }

    async def _fake_post(self, url, headers=None, json=None, **kwargs):
        calls.append({"url": url, "headers": headers or {}, "json": json or {}})
        return _BusyResp() if len(calls) == 1 else _FakeResp()

    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(cfg, "GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_post)

    ok = client.post(
        "/admin/tabs/ai-enhance",
        json={
            "title": "Match Day Notice",
            "content": "student must come 8.30 am playground bring id card without no entry",
            "csrf_token": csrf,
        },
        headers={"Accept": "application/json"},
    )
    assert ok.status_code == 200
    assert "8:30 AM" in ok.json()["enhanced_content"]
    assert len(calls) == 2
    assert "gemini-3.8-flash" in calls[0]["url"]
    assert "gemini-3.5-flash-lite" in calls[1]["url"]
    assert calls[1]["headers"].get("x-goog-api-key") == "test-gemini-key"
    assert "key=" not in calls[1]["url"]
    assert "system_instruction" in calls[1]["json"]
    assert "generationConfig" not in calls[1]["json"]


def test_stats_show_team_details_and_every_player_small_profile(client: TestClient):
    def _sample_png(color: tuple[int, int, int]) -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (140, 140), color=color).save(buf, format="PNG")
        return buf.getvalue()

    registrations = [
        ("23MLT101", "Vikram Sai", "Right-Hand Batsman", (144, 39, 36)),
        ("23MLT102", "Suresh Babu", "Left-Arm Fast Bowler", (216, 168, 88)),
        ("23MLT103", "Kalyan Kumar", "Wicketkeeper Batsman", (82, 45, 37)),
    ]
    photo_urls: list[str] = []
    for roll_no, full_name, spec, color in registrations:
        resp = client.post(
            "/player/register/cricket",
            data={
                "gender": "boys",
                "roll_no": roll_no,
                "full_name": full_name,
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "player_spec": spec,
                "secondary_spec": "Fielding Specialist",
            },
            files={"photo": (f"{roll_no}.png", _sample_png(color), "image/png")},
        )
        assert resp.status_code == 201
        m = re.search(r"/uploads/players/[a-f0-9]+\.webp", resp.text)
        assert m is not None
        photo_urls.append(m.group(0))

    csrf = _login_and_get_csrf(client)
    events = client.get("/api/events").json()
    cricket_ev = next(e for e in events if e["slug"] == "cricket")

    # Find registered player IDs from Cricket Boys create wizard
    wiz = client.get(f"/admin?section=events&create_step=2&event_id={cricket_ev['id']}&division=boys")
    assert wiz.status_code == 200
    pid_matches = re.findall(r'name="player_ids"\s+value="(\d+)"', wiz.text)
    assert len(pid_matches) >= 3

    boys_bracket = client.get("/api/events/cricket/bracket?division=boys").json()
    seeded_team_id = boys_bracket["teams"][0]["id"]
    drop_team_id = boys_bracket["teams"][-1]["id"]
    client.post(f"/admin/teams/{drop_team_id}/delete", data={"csrf_token": csrf}, follow_redirects=False)

    create_resp = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={
            "division": "boys",
            "name": "MLT Conquerors XI",
            "details": "B.Sc. MLT 2nd Year Boys Official Squad — Courtyard Ground",
            "captain_player_id": pid_matches[0],
            "vice_captain_player_id": pid_matches[1],
            "player_ids": pid_matches[:3],
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 303

    created_team = next(
        t for t in client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
        if t["name"] == "MLT Conquerors XI"
    )
    tid = created_team["id"]

    # 1. Partial Stats Inspector (tree graph / flyout) shows Team Details + all 3 players + small profile photos
    partial = client.get(f"/partials/events/cricket/teams/{tid}/stats")
    assert partial.status_code == 200
    assert "Team Details" in partial.text
    assert "B.Sc. MLT 2nd Year Boys Official Squad — Courtyard Ground" in partial.text
    assert "All Players &amp; Small Profiles (3)" in partial.text
    for _, full_name, spec, _ in registrations:
        assert full_name in partial.text
        assert spec in partial.text
    for photo_url in photo_urls:
        assert photo_url in partial.text
        assert f'src="{photo_url}"' in partial.text

    # 2. Full Team Stats page includes Team Details, Every Player Small Profile, and Top Team mini strip
    full_stats = client.get(f"/events/cricket/teams/{tid}/stats")
    assert full_stats.status_code == 200
    assert "Team Details &amp; Statistics" in full_stats.text
    assert "B.Sc. MLT 2nd Year Boys Official Squad — Courtyard Ground" in full_stats.text
    assert "Every Player &amp; Small Profile Photo (3)" in full_stats.text
    for roll_no, full_name, spec, _ in registrations:
        assert roll_no in full_stats.text
        assert full_name in full_stats.text
        assert spec in full_stats.text
    for photo_url in photo_urls:
        assert photo_url in full_stats.text

    # 3. Stats JSON API exposes details + ordered players with photo_url (Captain -> Vice-Captain -> Player)
    api_stats = client.get(f"/api/events/cricket/teams/{tid}/stats")
    assert api_stats.status_code == 200
    payload = api_stats.json()
    assert payload["team"]["details"] == "B.Sc. MLT 2nd Year Boys Official Squad — Courtyard Ground"
    api_players = payload["team"]["players"]
    assert len(api_players) == 3
    assert api_players[0]["team_role"] == "captain"
    assert api_players[1]["team_role"] == "vice_captain"
    assert api_players[2]["team_role"] == "player"
    assert all(p["photo_url"].startswith("/uploads/players/") for p in api_players)

    # 4. Stats PDF compiles cleanly with Team Details & ordered squad
    pdf = client.get(f"/events/cricket/teams/{tid}/stats.pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-")

    # 5. Seeded team without drafted players still renders Team Details + leadership fallback in stats
    seeded_partial = client.get(f"/partials/events/cricket/teams/{seeded_team_id}/stats")
    assert seeded_partial.status_code == 200
    assert "Team Details" in seeded_partial.text
    assert "All Players &amp; Small Profiles (0)" in seeded_partial.text


def test_official_16_schedule_pdf_brackets_and_sub_divisions(client: TestClient):
    from app.models import Match, SiteSetting, Team
    from app.services import CIRCULAR_CATALOG_VERSION, OFFICIAL_BRACKETS, sync_circular_catalog

    # 1. Verify all 16 official PDF brackets & exact Round 1 pairings (plus Girls Badminton Singles #8 = 2K24 AHS)
    for (slug, div), expected_pairs in OFFICIAL_BRACKETS.items():
        resp = client.get(f"/api/events/{slug}/bracket?division={div}")
        assert resp.status_code == 200
        data = resp.json()
        assert data["event"]["division"] == div
        teams_by_id = {t["id"]: t["name"] for t in data["teams"]}
        assert len(teams_by_id) == 8
        by_slot = {m["match_slot"]: m for m in data["matches"]}
        for slot, exp_t1, exp_t2 in expected_pairs:
            assert teams_by_id[by_slot[slot]["team1_id"]] == exp_t1
            assert teams_by_id[by_slot[slot]["team2_id"]] == exp_t2


def test_developer_team_promotion_and_developers_page(client: TestClient):
    home = client.get("/")
    assert home.status_code == 200
    # 2-member team promotion visible cleanly on homepage & footer
    assert "2-Member" in home.text
    assert "Talari Harsha Vardhan Babu" in home.text
    assert "Medisetti Chaitanya Swamy" in home.text
    assert "https://crackit.talariharsha.in/" in home.text
    assert "https://www.talariharsha.in/" in home.text
    assert "https://medisetti-chaitanya-swamy.vercel.app" in home.text
    assert "/static/images/harsha-profile.webp" in home.text
    assert "/static/images/chaitanya-profile.webp" in home.text
    assert "/static/images/crackit-business-card.webp" in home.text
    assert 'href="/developers"' in home.text
    # Member 2 highlighted cleanly once (no duplicate footer card copy) with safe external link rel
    assert home.text.count('class="dev-card is-featured"') == 1
    assert home.text.count('class="dev-team-band') == 1
    assert 'rel="noopener noreferrer"' in home.text

    devs = client.get("/developers")
    assert devs.status_code == 200
    assert 'class="dev-team-band' not in devs.text
    assert 'class="dev-card is-featured"' not in devs.text
    assert "Website Creators — 2-Member Team" in devs.text
    assert "CRACKIT AI" in devs.text
    assert "https://crackit.talariharsha.in/" in devs.text
    assert "/static/images/harsha-profile.webp" in devs.text
    assert "/static/images/chaitanya-profile.webp" in devs.text
    assert "/static/images/crackit-business-card.webp" in devs.text
    assert "Talari Harsha Vardhan Babu" in devs.text
    assert "Medisetti Chaitanya Swamy" in devs.text
    assert "harshavardhantalari6@gmail.com" in devs.text
    assert "swamys50047@gmail.com" in devs.text
    assert "+91 8309558941" in devs.text
    assert "+91 8978123879" in devs.text
    assert "https://github.com/harshavardhantalari6-source" in devs.text
    assert "https://github.com/chaithaya632" in devs.text
    assert "Wildlife Population Intelligence System" in devs.text
    assert "EMAILSHIELD INDIA" in devs.text
    assert 'dev-full-card ornate-corners is-featured' in devs.text

    # Confirm all static profile photos & business card asset serve 200 cleanly
    for img_url in (
        "/static/images/harsha-profile.webp",
        "/static/images/chaitanya-profile.webp",
        "/static/images/crackit-business-card.webp",
    ):
        img_resp = client.get(img_url)
        assert img_resp.status_code == 200
        assert len(img_resp.content) > 1000


def test_simplified_admin_manage_squad_search_and_plain_stats(client: TestClient):
    def _sample_png() -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (120, 120), color=(144, 39, 36)).save(buf, format="PNG")
        return buf.getvalue()

    # Register 2 Boys and 1 Girl for Cricket
    for gender, roll, name, spec in [
        ("boys", "23AHS101", "Karthik Reddy", "Right-Hand Batsman"),
        ("boys", "23AHS102", "Pradeep Varma", "Right-Arm Fast/Medium Bowler"),
        ("girls", "23MLT299", "Sneha Rao", "Batting All-Rounder"),
    ]:
        r = client.post(
            "/player/register/cricket",
            data={
                "gender": gender,
                "roll_no": roll,
                "full_name": name,
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "player_spec": spec,
            },
            files={"photo": (f"{roll}.png", _sample_png(), "image/png")},
        )
        assert r.status_code == 201

    csrf = _login_and_get_csrf(client)
    events = client.get("/api/events").json()
    cricket_ev = next(e for e in events if e["slug"] == "cricket")
    boys_team = client.get("/api/events/cricket/bracket?division=boys").json()["teams"][0]
    tid = boys_team["id"]

    # 1. Admin opens /admin default view -> sees organized guide, plain team table, and no Extra Stats JSON
    admin_home = client.get("/admin")
    assert admin_home.status_code == 200
    assert "Manage Squad" in admin_home.text
    assert "Top Performer / Note" in admin_home.text
    assert "Extra Stats JSON" not in admin_home.text

    # 2. Manage Squad drawer shows eligible boys and excludes girls
    drawer = client.get(
        f"/admin?section=events&event_id={cricket_ev['id']}&division=boys&manage_team_id={tid}"
    )
    assert drawer.status_code == 200
    assert f"Select Players for {boys_team['name']}" in drawer.text
    assert "23AHS101" in drawer.text
    assert "23AHS102" in drawer.text
    assert "23MLT299" not in drawer.text

    # Grab all registration IDs from DB for squad POST & security check
    from app.models import PlayerRegistration

    with SessionLocal() as db:
        p1 = db.query(PlayerRegistration).filter_by(roll_no="23AHS101").one().id
        p2 = db.query(PlayerRegistration).filter_by(roll_no="23AHS102").one().id
        p_girl = db.query(PlayerRegistration).filter_by(roll_no="23MLT299").one().id

    # CSRF check & unauthenticated check
    assert client.post(f"/admin/teams/{tid}/squad", data={"csrf_token": "bad"}).status_code == 403
    with TestClient(app) as anon:
        unauth = anon.post(f"/admin/teams/{tid}/squad", data={"csrf_token": "x"}, follow_redirects=False)
        assert unauth.status_code == 303

    # 3. Draft both boys into boys_team (attempting to pass p_girl must be ignored safely)
    save_squad = client.post(
        f"/admin/teams/{tid}/squad",
        data={
            "csrf_token": csrf,
            "captain_player_id": str(p1),
            "vice_captain_player_id": str(p2),
            "player_ids": [str(p1), str(p2), str(p_girl)],
        },
        follow_redirects=False,
    )
    assert save_squad.status_code == 303
    api_team = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    rolls = [p["roll_no"] for p in api_team["players"]]
    assert set(rolls) == {"23AHS101", "23AHS102"}
    assert "23MLT299" not in rolls
    assert "Karthik Reddy (23AHS101)" in api_team["captain"]
    assert "Pradeep Varma (23AHS102)" in api_team["vice_captain"]

    # 4. Uncheck Pradeep (p2) in Manage Squad -> moves Pradeep back to Waiting for Team & searchable
    client.post(
        f"/admin/teams/{tid}/squad",
        data={
            "csrf_token": csrf,
            "captain_player_id": str(p1),
            "vice_captain_player_id": "",
            "player_ids": [str(p1)],
        },
        follow_redirects=False,
    )
    wait_list = client.get(f"/admin?section=players&event_id={cricket_ev['id']}&unassigned=1&q=Pradeep")
    assert wait_list.status_code == 200
    wait_main = wait_list.text.split("<main")[1]
    assert "23AHS102" in wait_main
    assert "23AHS101" not in wait_main

    # 5. Plain Top Performer & Highlight inputs save cleanly without raw JSON
    upd_plain = client.post(
        f"/admin/teams/{tid}/update",
        data={
            "csrf_token": csrf,
            "name": boys_team["name"],
            "captain": "Karthik Reddy (23AHS101)",
            "vice_captain": "",
            "details": "Official batch cricket team",
            "played": "1",
            "won": "1",
            "lost": "0",
            "points": "4",
            "use_plain_extra": "1",
            "top_performer": "Karthik (55*)",
            "extra_note": "NRR +1.45",
        },
        follow_redirects=False,
    )
    assert upd_plain.status_code == 303
    extra_saved = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["extra"]
    assert extra_saved["Top Performer"] == "Karthik (55*)"
    assert extra_saved["Highlight"] == "NRR +1.45"

    # 6. Fixtures tab uses clear human round names
    fixtures = client.get(f"/admin?section=fixtures&event_id={cricket_ev['id']}")
    assert fixtures.status_code == 200
    assert "Quarter-Final • Match 1" in fixtures.text
    assert "Semi-Final 1" in fixtures.text
    assert "Grand Final" in fixtures.text

    # 2. Verify sub-bracket navigation tabs render cleanly on inline partial under strictly 8 Events
    assert len(client.get("/api/events").json()) == 8
    bad_partial = client.get("/partials/event/badminton?division=girls_singles")
    assert bad_partial.status_code == 200
    for label in ("Boys Singles", "Boys Doubles", "Girls Singles", "Girls Doubles"):
        assert label in bad_partial.text
    assert "2K24 AHS" in bad_partial.text

    tt_partial = client.get("/partials/event/throwball-tennikoit?division=girls_tenn_dbl")
    assert tt_partial.status_code == 200
    for label in ("Girls Throwball", "Tennikoit Singles", "Tennikoit Doubles"):
        assert label in tt_partial.text

    # 3. Boys Badminton player can be assigned cleanly into Boys Doubles team (gender matches sub-bracket)
    buf = io.BytesIO()
    Image.new("RGB", (120, 120), color=(216, 168, 88)).save(buf, format="PNG")
    reg_resp = client.post(
        "/player/register/badminton",
        data={
            "gender": "boys",
            "roll_no": "23MLT777",
            "full_name": "Rohan Chakri",
            "year": "B.Sc. 3rd Year",
            "department": "B.Sc. (MLT)",
            "player_spec": "Doubles Specialist",
        },
        files={"photo": ("rohan.png", buf.getvalue(), "image/png")},
    )
    assert reg_resp.status_code == 201

    csrf = _login_and_get_csrf(client)
    bad_ev = next(e for e in client.get("/api/events").json() if e["slug"] == "badminton")
    wiz_bd = client.get(f"/admin?section=events&create_step=2&event_id={bad_ev['id']}&division=boys_doubles")
    assert wiz_bd.status_code == 200
    assert "23MLT777" in wiz_bd.text
    pid = re.search(r'name="player_ids"\s+value="(\d+)"', wiz_bd.text).group(1)
    bd_team = client.get("/api/events/badminton/bracket?division=boys_doubles").json()["teams"][0]
    assign_resp = client.post(
        f"/admin/players/{pid}/assign",
        data={"team_id": str(bd_team["id"]), "team_role": "captain", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert assign_resp.status_code == 303
    assert "Boys Doubles" in client.get(f"/events/badminton/teams/{bd_team['id']}/stats").text

    # 4. Simulate live DB upgrade from old placeholder seed (`circular-2026-12-v3`) to v4 official brackets
    with SessionLocal() as db:
        set_row = db.get(SiteSetting, "catalog_version")
        if set_row:
            set_row.value = "circular-2026-12-v3"
        cricket = db.query(Team).filter(Team.division == "boys").all()
        for idx, tm in enumerate(cricket[:8]):
            tm.name = f"Legacy Seed {idx}"
            tm.captain = f"Captain {idx}"
        # Collapse Carroms / Badminton / Throwball sub-divisions back to legacy flat 'boys'/'girls'
        for tm in db.query(Team).filter(Team.division.in_(["boys_doubles", "girls_doubles", "girls_tenn_sgl", "girls_tenn_dbl"])).all():
            db.delete(tm)
        for tm in db.query(Team).filter(Team.division == "boys_singles").all():
            tm.division = "boys"
            tm.name = f"Old {tm.name}"
        for tm in db.query(Team).filter(Team.division == "girls_singles").all():
            tm.division = "girls"
        for tm in db.query(Team).filter(Team.division == "girls_throwball").all():
            tm.division = "girls"
        for m in db.query(Match).filter(Match.division.in_(["boys_doubles", "girls_doubles", "girls_tenn_sgl", "girls_tenn_dbl"])).all():
            db.delete(m)
        for m in db.query(Match).filter(Match.division == "boys_singles").all():
            m.division = "boys"
        for m in db.query(Match).filter(Match.division.in_(["girls_singles", "girls_throwball"])).all():
            m.division = "girls"
        db.commit()

    with SessionLocal() as db:
        sync_circular_catalog(db)
        assert db.get(SiteSetting, "catalog_version").value == CIRCULAR_CATALOG_VERSION

    for (slug, div), expected_pairs in OFFICIAL_BRACKETS.items():
        data = client.get(f"/api/events/{slug}/bracket?division={div}").json()
        teams_by_id = {t["id"]: t["name"] for t in data["teams"]}
        by_slot = {m["match_slot"]: m for m in data["matches"]}
        for slot, exp_t1, exp_t2 in expected_pairs:
            assert teams_by_id[by_slot[slot]["team1_id"]] == exp_t1
            assert teams_by_id[by_slot[slot]["team2_id"]] == exp_t2


def test_developer_team_promotion_and_developers_page(client: TestClient):
    home = client.get("/")
    assert home.status_code == 200
    # 2-member team promotion visible cleanly on homepage & footer
    assert "2-Member" in home.text
    assert "Talari Harsha Vardhan Babu" in home.text
    assert "Medisetti Chaitanya Swamy" in home.text
    assert "https://crackit.talariharsha.in/" in home.text
    assert "https://www.talariharsha.in/" in home.text
    assert "https://medisetti-chaitanya-swamy.vercel.app" in home.text
    assert "/static/images/harsha-profile.webp" in home.text
    assert "/static/images/chaitanya-profile.webp" in home.text
    assert "/static/images/crackit-business-card.webp" in home.text
    assert 'href="/developers"' in home.text
    # Member 2 highlighted cleanly once (no duplicate footer card copy) with safe external link rel
    assert home.text.count('class="dev-card is-featured"') == 1
    assert home.text.count('class="dev-team-band') == 1
    assert 'rel="noopener noreferrer"' in home.text

    devs = client.get("/developers")
    assert devs.status_code == 200
    assert 'class="dev-team-band' not in devs.text
    assert 'class="dev-card is-featured"' not in devs.text
    assert "Website Creators — 2-Member Team" in devs.text
    assert "CRACKIT AI" in devs.text
    assert "https://crackit.talariharsha.in/" in devs.text
    assert "/static/images/harsha-profile.webp" in devs.text
    assert "/static/images/chaitanya-profile.webp" in devs.text
    assert "/static/images/crackit-business-card.webp" in devs.text
    assert "Talari Harsha Vardhan Babu" in devs.text
    assert "Medisetti Chaitanya Swamy" in devs.text
    assert "harshavardhantalari6@gmail.com" in devs.text
    assert "swamys50047@gmail.com" in devs.text
    assert "+91 8309558941" in devs.text
    assert "+91 8978123879" in devs.text
    assert "https://github.com/harshavardhantalari6-source" in devs.text
    assert "https://github.com/chaithaya632" in devs.text
    assert "Wildlife Population Intelligence System" in devs.text
    assert "EMAILSHIELD INDIA" in devs.text
    assert 'dev-full-card ornate-corners is-featured' in devs.text

    # Confirm all static profile photos & business card asset serve 200 cleanly
    for img_url in (
        "/static/images/harsha-profile.webp",
        "/static/images/chaitanya-profile.webp",
        "/static/images/crackit-business-card.webp",
    ):
        img_resp = client.get(img_url)
        assert img_resp.status_code == 200
        assert len(img_resp.content) > 1000


def test_simplified_admin_manage_squad_search_and_plain_stats(client: TestClient):
    def _sample_png() -> bytes:
        buf = io.BytesIO()
        Image.new("RGB", (120, 120), color=(144, 39, 36)).save(buf, format="PNG")
        return buf.getvalue()

    # Register 2 Boys and 1 Girl for Cricket
    for gender, roll, name, spec in [
        ("boys", "23AHS101", "Karthik Reddy", "Right-Hand Batsman"),
        ("boys", "23AHS102", "Pradeep Varma", "Right-Arm Fast/Medium Bowler"),
        ("girls", "23MLT299", "Sneha Rao", "Batting All-Rounder"),
    ]:
        r = client.post(
            "/player/register/cricket",
            data={
                "gender": gender,
                "roll_no": roll,
                "full_name": name,
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "player_spec": spec,
            },
            files={"photo": (f"{roll}.png", _sample_png(), "image/png")},
        )
        assert r.status_code == 201

    csrf = _login_and_get_csrf(client)
    events = client.get("/api/events").json()
    cricket_ev = next(e for e in events if e["slug"] == "cricket")
    boys_team = client.get("/api/events/cricket/bracket?division=boys").json()["teams"][0]
    tid = boys_team["id"]

    # 1. Admin opens /admin default view -> sees organized guide, plain team table, and no Extra Stats JSON
    admin_home = client.get("/admin")
    assert admin_home.status_code == 200
    assert "Manage Squad" in admin_home.text
    assert "Top Performer / Note" in admin_home.text
    assert "Extra Stats JSON" not in admin_home.text

    # 2. Manage Squad drawer shows eligible boys and excludes girls
    drawer = client.get(
        f"/admin?section=events&event_id={cricket_ev['id']}&division=boys&manage_team_id={tid}"
    )
    assert drawer.status_code == 200
    assert f"Select Players for {boys_team['name']}" in drawer.text
    assert "23AHS101" in drawer.text
    assert "23AHS102" in drawer.text
    assert "23MLT299" not in drawer.text

    # Grab all registration IDs from DB for squad POST & security check
    from app.models import PlayerRegistration

    with SessionLocal() as db:
        p1 = db.query(PlayerRegistration).filter_by(roll_no="23AHS101").one().id
        p2 = db.query(PlayerRegistration).filter_by(roll_no="23AHS102").one().id
        p_girl = db.query(PlayerRegistration).filter_by(roll_no="23MLT299").one().id

    # CSRF check & unauthenticated check
    assert client.post(f"/admin/teams/{tid}/squad", data={"csrf_token": "bad"}).status_code == 403
    with TestClient(app) as anon:
        unauth = anon.post(f"/admin/teams/{tid}/squad", data={"csrf_token": "x"}, follow_redirects=False)
        assert unauth.status_code == 303

    # 3. Draft both boys into boys_team (attempting to pass p_girl must be ignored safely)
    save_squad = client.post(
        f"/admin/teams/{tid}/squad",
        data={
            "csrf_token": csrf,
            "captain_player_id": str(p1),
            "vice_captain_player_id": str(p2),
            "player_ids": [str(p1), str(p2), str(p_girl)],
        },
        follow_redirects=False,
    )
    assert save_squad.status_code == 303
    api_team = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    rolls = [p["roll_no"] for p in api_team["players"]]
    assert set(rolls) == {"23AHS101", "23AHS102"}
    assert "23MLT299" not in rolls
    assert "Karthik Reddy (23AHS101)" in api_team["captain"]
    assert "Pradeep Varma (23AHS102)" in api_team["vice_captain"]

    # 4. Uncheck Pradeep (p2) in Manage Squad -> moves Pradeep back to Waiting for Team & searchable
    client.post(
        f"/admin/teams/{tid}/squad",
        data={
            "csrf_token": csrf,
            "captain_player_id": str(p1),
            "vice_captain_player_id": "",
            "player_ids": [str(p1)],
        },
        follow_redirects=False,
    )
    wait_list = client.get(f"/admin?section=players&event_id={cricket_ev['id']}&unassigned=1&q=Pradeep")
    assert wait_list.status_code == 200
    wait_main = wait_list.text.split("<main")[1]
    assert "23AHS102" in wait_main
    assert "23AHS101" not in wait_main

    # 5. Plain Top Performer & Highlight inputs save cleanly without raw JSON
    upd_plain = client.post(
        f"/admin/teams/{tid}/update",
        data={
            "csrf_token": csrf,
            "name": boys_team["name"],
            "captain": "Karthik Reddy (23AHS101)",
            "vice_captain": "",
            "details": "Official batch cricket team",
            "played": "1",
            "won": "1",
            "lost": "0",
            "points": "4",
            "use_plain_extra": "1",
            "top_performer": "Karthik (55*)",
            "extra_note": "NRR +1.45",
        },
        follow_redirects=False,
    )
    assert upd_plain.status_code == 303
    extra_saved = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["extra"]
    assert extra_saved["Top Performer"] == "Karthik (55*)"
    assert extra_saved["Highlight"] == "NRR +1.45"

    # 6. Fixtures tab uses clear human round names
    fixtures = client.get(f"/admin?section=fixtures&event_id={cricket_ev['id']}")
    assert fixtures.status_code == 200
    assert "Quarter-Final • Match 1" in fixtures.text
    assert "Semi-Final 1" in fixtures.text
    assert "Grand Final" in fixtures.text
