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

import backend.storage as storage_mod
storage_mod.UPLOAD_DIR = _TEST_TMP / "uploads"
storage_mod.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

from backend.config import ADMIN_PASSWORD, ADMIN_USERNAME
from backend.database import Base, SessionLocal, engine
from backend.main import app
from backend.security import (
    account_login_rate_limiter,
    ai_rate_limiter,
    ip_login_rate_limiter,
    login_rate_limiter,
    pdf_rate_limiter,
    registration_rate_limiter,
)
from backend.services import seed_initial_data


@pytest.fixture(autouse=True)
def reset_db():
    login_rate_limiter.clear()
    ip_login_rate_limiter.clear()
    registration_rate_limiter.clear()
    account_login_rate_limiter.clear()
    pdf_rate_limiter.clear()
    ai_rate_limiter.clear()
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
    assert 'class="hero-organizer-banner"' not in home.text
    assert "/static/images/ashtayodh-eagle-crest.webp" in home.text
    assert 'class="brand-subtitle"' in home.text
    assert 'class="brand-submeta"' in home.text
    assert "NRI College of Allied Health Care Sciences &amp; Medical Laboratory Sciences" in home.text
    assert "Event Organised by NRI College of Allied Health Care Sciences &amp; Medical Laboratory Sciences" in home.text
    assert "Intra Mural Tournament • Chinakakani, Guntur Dist. (A.P.)" in home.text
    hero_html = home.text.split('id="heroSlider"', 1)[1].split("</section>", 1)[0]
    assert "Event Organised by" not in hero_html
    assert 'class="hero-slide-copy"' in hero_html  # Slides 2-6 keep editorial captions, Slide 1 omits overlay
    assert hero_html.count('class="hero-slide-copy"') == 5
    css_res = client.get("/static/css/style.css")
    assert css_res.status_code == 200
    assert "ASHTAYODH Royal Warrior Sword Pointer" in css_res.text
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
    assert ADMIN_USERNAME == "Charan"
    unauth = client.get("/admin", follow_redirects=False)
    assert unauth.status_code == 303
    assert unauth.headers["location"] == "/admin/login"

    for bad_user in ("charan", "CHARAN", "admin"):
        wrong_case = client.post(
            "/admin/login",
            data={"username": bad_user, "password": ADMIN_PASSWORD},
        )
        assert wrong_case.status_code == 401

    bad_login = client.post(
        "/admin/login",
        data={"username": ADMIN_USERNAME, "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    csrf = _login_and_get_csrf(client)
    assert "Admin (Charan)" in client.get("/admin").text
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
            "phone": "9876500001",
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
            "phone": "9876500002",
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
            "phone": "9876543210",
            "player_spec": "Right-Hand Batsman",
        },
    )
    assert no_photo.status_code == 400
    assert "Please upload your player photo" in no_photo.text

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
            "phone": "9876543210",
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
            "phone": "9876543210",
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
            "phone": "9876543210",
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
            "department": "BSC-IMAGINE",
            "phone": "9876511111",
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
            "department": "BSC-CARDIOLOGY",
            "phone": "9876522222",
            "player_spec": "All-Rounder",
        },
        files={"photo": ("divya.png", _sample_png(), "image/png")},
    )
    assert r_girl.status_code == 201

    # Player CAN log in immediately with Roll No + registered Phone (even +91 formatted) before team assignment
    bad_pre_login = client.post(
        "/player/login",
        data={"roll_no": "23KP1A0501", "password": "wrong-password"},
    )
    assert bad_pre_login.status_code == 401

    with TestClient(app) as pre_player_client:
        pre_login = pre_player_client.post(
            "/player/login",
            data={"roll_no": "23kp1a0501", "password": "+91 98765 43210"},
            follow_redirects=False,
        )
        assert pre_login.status_code == 303
        assert pre_login.headers["location"] == "/player/dashboard"
        pre_dash = pre_player_client.get("/player/dashboard")
        assert pre_dash.status_code == 200
        assert "Pending Team Draft" in pre_dash.text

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
    assert create_resp.headers["location"].endswith("#squadDrawer")
    assert "manage_team_id=" in create_resp.headers["location"]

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

    # Verify Admin Registered Players shows normalized phone password (not ASH- random code) for 23KP1A0501
    players_after = client.get(f"/admin?section=players&event_id={cricket_ev['id']}&gender=boys")
    assert "9876543210" in players_after.text
    assert re.search(r"ASH-[A-Z0-9]{6}", players_after.text) is None

    # 3. Player logs in with Roll No + registered phone number after team assignment
    with TestClient(app) as player_client:
        p_login = player_client.post(
            "/player/login",
            data={"roll_no": "23KP1A0501", "password": "9876543210"},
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
    from backend.models import AdminUser, Event, Expense, SiteSetting, Slide, Team
    from backend.services import CIRCULAR_CATALOG_VERSION, sync_circular_catalog

    # Simulate legacy production DB state prior to circular & delivery cleanup update
    with SessionLocal() as db:
        db.query(SiteSetting).filter(SiteSetting.key == "catalog_version").delete()
        legacy_adm = db.query(AdminUser).first()
        if legacy_adm:
            legacy_adm.username = "admin"
        row = db.get(SiteSetting, "college_name")
        if row:
            row.value = "NRI Institute of Technology"
        s1_legacy = db.query(Slide).filter(Slide.display_order == 1).first()
        if s1_legacy:
            s1_legacy.title = "CHILL BRO"
            s1_legacy.caption = "JUST CALM"
            s1_legacy.image_path = "/uploads/temp-chill.jpg"
        db.add_all(
            [
                Expense(title="College Management Festival Grant", entry_type="budget", amount=500000.0, note="Demo", expense_date="2026-12-01"),
                Expense(title="Alumni Cultural Sponsorship", entry_type="budget", amount=150000.0, note="Demo", expense_date="2026-12-03"),
                Expense(title="Main Arena Stage, Lighting & Sound", entry_type="expense", amount=145000.0, note="Demo", expense_date="2026-12-05"),
                Expense(title="Real Event Ground Expense", entry_type="expense", amount=12000.0, note="Legitimate", expense_date="2026-12-10"),
            ]
        )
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
        upgraded_adm = db.query(AdminUser).filter(AdminUser.username == "Charan").first()
        assert upgraded_adm is not None
        assert db.query(AdminUser).filter(AdminUser.username == "admin").first() is None
        assert "Allied Health Care Sciences" in db.get(SiteSetting, "college_name").value
        s1_after = db.query(Slide).filter(Slide.display_order == 1).first()
        assert s1_after is not None
        assert s1_after.title == "ASHTAYODH 2026 — Grand Sports Fest"
        assert s1_after.image_path == "/static/images/slide-1.jpg?v=2"
        assert s1_after.caption == ""

        # Also verify upgrading a Slide 1 that previously had "Event Organised by..." clears it off the image
        db.query(SiteSetting).filter(SiteSetting.key == "catalog_version").delete()
        s1_after.caption = "Event Organised by NRI College of Allied Health Care Sciences & Medical Laboratory Sciences • Intra Mural Tournament"
        db.commit()
        sync_circular_catalog(db)
        assert db.get(Slide, s1_after.id).caption == ""
        remaining_titles = {e.title for e in db.query(Expense).all()}
        assert "College Management Festival Grant" not in remaining_titles
        assert "Alumni Cultural Sponsorship" not in remaining_titles
        assert "Main Arena Stage, Lighting & Sound" not in remaining_titles
        assert "Real Event Ground Expense" in remaining_titles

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
    import backend.config as cfg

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
        ("23MLT102", "Suresh Babu", "Left-Arm Fast/Medium Bowler", (216, 168, 88)),
        ("23MLT103", "Kalyan Kumar", "Wicket-Keeper Batsman", (82, 45, 37)),
    ]
    photo_urls: list[str] = []
    for idx, (roll_no, full_name, spec, color) in enumerate(registrations, start=1):
        resp = client.post(
            "/player/register/cricket",
            data={
                "gender": "boys",
                "roll_no": roll_no,
                "full_name": full_name,
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "phone": f"987650010{idx}",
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
    from backend.models import Match, SiteSetting, Team
    from backend.services import CIRCULAR_CATALOG_VERSION, OFFICIAL_BRACKETS, sync_circular_catalog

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
            "phone": "9876577700",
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

    # 4. Simulate live DB upgrade from old placeholder seed (`circular-2026-12-v3`) to latest official brackets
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
    for idx, (gender, roll, name, spec) in enumerate(
        [
            ("boys", "23AHS101", "Karthik Reddy", "Right-Hand Batsman"),
            ("boys", "23AHS102", "Pradeep Varma", "Right-Arm Fast/Medium Bowler"),
            ("girls", "23MLT299", "Sneha Rao", "All-Rounder"),
        ],
        start=1,
    ):
        r = client.post(
            "/player/register/cricket",
            data={
                "gender": gender,
                "roll_no": roll,
                "full_name": name,
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "phone": f"987650020{idx}",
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
    from backend.models import PlayerRegistration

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


def _sample_png_bytes(color: tuple[int, int, int] = (144, 39, 36)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (140, 140), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _register_player(
    client: TestClient,
    *,
    event_slug: str = "cricket",
    gender: str = "boys",
    roll_no: str,
    full_name: str,
    year: str = "B.Sc. 2nd Year",
    department: str = "B.Sc. (MLT)",
    phone: str = "9876543210",
    player_spec: str = "Right-Hand Batsman",
    secondary_spec: str = "",
):
    return client.post(
        f"/player/register/{event_slug}",
        data={
            "gender": gender,
            "roll_no": roll_no,
            "full_name": full_name,
            "year": year,
            "department": department,
            "phone": phone,
            "player_spec": player_spec,
            "secondary_spec": secondary_spec,
        },
        files={"photo": (f"{roll_no}.png", _sample_png_bytes(), "image/png")},
    )


def test_phone_number_player_passwords_normalization_reset_and_sync(client: TestClient):
    from backend.models import PlayerAccount, PlayerRegistration, SiteSetting
    from backend.security import hash_password
    from backend.services import CIRCULAR_CATALOG_VERSION, sync_circular_catalog, sync_player_phone_passwords

    # 1. Phone numbers with fewer than 10 valid digits are rejected with 400
    for bad_phone in ("", "123456789", "abc-12345", "098765432"):
        bad_resp = _register_player(client, roll_no="23MLT400", full_name="Short Phone", phone=bad_phone)
        assert bad_resp.status_code == 400
        assert "10-digit Mobile Number" in bad_resp.text

    # 2. Register with formatted +91 phone -> stored normalized, immediate login ready
    ok_resp = _register_player(
        client,
        roll_no="23mlt401",
        full_name="Sandeep Kumar",
        phone="+91 98765-43210",
    )
    assert ok_resp.status_code == 201
    assert "/player/login" in ok_resp.text

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23MLT401").one()
        reg_id = db.query(PlayerRegistration).filter_by(roll_no="23MLT401").one().id
        assert acc.phone == "9876543210"
        assert acc.issued_password == "9876543210"
        assert acc.password_is_custom is False
        assert bool(acc.password_hash)

    # 3. Player can log in immediately (before team assignment) using raw, +91, or leading-0 phone
    for phone_variant in ("9876543210", "+91 98765 43210", "09876543210"):
        with TestClient(app) as p_client:
            login_resp = p_client.post(
                "/player/login",
                data={"roll_no": "23mlt401", "password": phone_variant},
                follow_redirects=False,
            )
            assert login_resp.status_code == 303
            assert login_resp.headers["location"] == "/player/dashboard"
            dash = p_client.get("/player/dashboard")
            assert dash.status_code == 200
            assert "Pending Team Draft" in dash.text

    # 4. Player updates to custom password -> phone login stops working, Admin shows Changed by Player
    with TestClient(app) as p_client:
        p_client.post("/player/login", data={"roll_no": "23MLT401", "password": "9876543210"}, follow_redirects=False)
        dash_html = p_client.get("/player/dashboard").text
        p_csrf = re.search(r'action="/player/password"[\s\S]*?name="csrf_token"\s+value="([^"]+)"', dash_html).group(1)

        # Invalid CSRF rejected, mismatched current password & short password handled cleanly
        assert (
            p_client.post(
                "/player/password",
                data={"current_password": "9876543210", "new_password": "customPass99", "csrf_token": "bad"},
            ).status_code
            == 403
        )
        wrong_cur = p_client.post(
            "/player/password",
            data={"current_password": "wrong", "new_password": "customPass99", "csrf_token": p_csrf},
            follow_redirects=False,
        )
        assert wrong_cur.status_code == 303
        assert "error=" in wrong_cur.headers["location"]

        short_new = p_client.post(
            "/player/password",
            data={"current_password": "9876543210", "new_password": "12345", "csrf_token": p_csrf},
            follow_redirects=False,
        )
        assert short_new.status_code == 303
        assert "error=" in short_new.headers["location"]

        ok_pw = p_client.post(
            "/player/password",
            data={"current_password": "9876543210", "new_password": "customPass99", "csrf_token": p_csrf},
            follow_redirects=False,
        )
        assert ok_pw.status_code == 303
        assert "msg=Password+updated+successfully" in ok_pw.headers["location"]

    with TestClient(app) as p_client:
        assert p_client.post("/player/login", data={"roll_no": "23MLT401", "password": "+91 98765 43210"}).status_code == 401
        assert (
            p_client.post(
                "/player/login",
                data={"roll_no": "23MLT401", "password": "customPass99"},
                follow_redirects=False,
            ).status_code
            == 303
        )

    csrf = _login_and_get_csrf(client)
    assert "Changed by Player" in client.get("/admin?section=players&q=23MLT401").text

    # 5. Admin regenerate-password works before team assignment and resets back to phone number
    with TestClient(app) as anon:
        assert (
            anon.post(
                f"/admin/players/{reg_id}/regenerate-password",
                data={"csrf_token": "x"},
                follow_redirects=False,
            ).status_code
            == 303
        )
    assert (
        client.post(
            f"/admin/players/{reg_id}/regenerate-password",
            data={"csrf_token": "tampered"},
        ).status_code
        == 403
    )

    reset_resp = client.post(
        f"/admin/players/{reg_id}/regenerate-password",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert reset_resp.status_code == 303
    assert "Password+reset+to+registered+phone+number" in reset_resp.headers["location"]

    with TestClient(app) as p_client:
        assert p_client.post("/player/login", data={"roll_no": "23MLT401", "password": "customPass99"}).status_code == 401
        assert (
            p_client.post(
                "/player/login",
                data={"roll_no": "23MLT401", "password": "+91 98765 43210"},
                follow_redirects=False,
            ).status_code
            == 303
        )

    # 6. sync_player_phone_passwords & sync_circular_catalog upgrade legacy non-custom accounts while preserving custom ones
    assert _register_player(client, roll_no="23MLT402", full_name="Legacy NonCustom", phone="9123456789").status_code == 201
    assert _register_player(client, roll_no="23MLT403", full_name="Legacy Custom", phone="9876500403").status_code == 201

    with SessionLocal() as db:
        acc2 = db.query(PlayerAccount).filter_by(roll_no="23MLT402").one()
        reg2 = db.query(PlayerRegistration).filter_by(roll_no="23MLT402").one()
        acc2.phone = ""
        acc2.issued_password = "ASH-LEGACY"
        acc2.password_hash = hash_password("ASH-LEGACY")
        acc2.password_is_custom = False
        reg2.phone = "0919123456789"

        acc3 = db.query(PlayerAccount).filter_by(roll_no="23MLT403").one()
        acc3.password_is_custom = True
        acc3.issued_password = ""
        acc3.password_hash = hash_password("keepMyCustom")

        ver = db.get(SiteSetting, "catalog_version")
        if ver:
            ver.value = "fixtures-2026-12-11-old"
        db.commit()

    with SessionLocal() as db:
        sync_circular_catalog(db)
        assert db.get(SiteSetting, "catalog_version").value == CIRCULAR_CATALOG_VERSION
        acc2_after = db.query(PlayerAccount).filter_by(roll_no="23MLT402").one()
        assert acc2_after.phone == "9123456789"
        assert acc2_after.issued_password == "9123456789"
        assert acc2_after.password_is_custom is False

        # Direct call is idempotent and leaves custom accounts untouched
        sync_player_phone_passwords(db)
        acc3_after = db.query(PlayerAccount).filter_by(roll_no="23MLT403").one()
        assert acc3_after.password_is_custom is True
        assert acc3_after.issued_password == ""

    with TestClient(app) as p_client:
        assert (
            p_client.post(
                "/player/login",
                data={"roll_no": "23MLT402", "password": "+91 91234 56789"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert p_client.post("/player/login", data={"roll_no": "23MLT403", "password": "9876500403"}).status_code == 401
        assert (
            p_client.post(
                "/player/login",
                data={"roll_no": "23MLT403", "password": "keepMyCustom"},
                follow_redirects=False,
            ).status_code
            == 303
        )

    # 7. Legacy account with no phone and empty password_hash gets 403 until Admin issues fallback password
    with SessionLocal() as db:
        acc2 = db.query(PlayerAccount).filter_by(roll_no="23MLT402").one()
        reg2 = db.query(PlayerRegistration).filter_by(roll_no="23MLT402").one()
        acc2.phone = ""
        acc2.issued_password = ""
        acc2.password_hash = ""
        acc2.password_is_custom = False
        reg2.phone = ""
        reg2_id = reg2.id
        db.commit()

    no_pw_login = client.post("/player/login", data={"roll_no": "23MLT402", "password": "any"})
    assert no_pw_login.status_code == 401
    assert "Invalid Roll Number or password." in no_pw_login.text

    fallback_reset = client.post(
        f"/admin/players/{reg2_id}/regenerate-password",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert fallback_reset.status_code == 303
    assert "generated+fallback+login+password" in fallback_reset.headers["location"]
    with SessionLocal() as db:
        acc2_fb = db.query(PlayerAccount).filter_by(roll_no="23MLT402").one()
        assert re.fullmatch(r"ASH-[A-Z0-9]{6}", acc2_fb.issued_password) is not None


def test_department_options_validation_and_all_allowed_values(client: TestClient):
    import html
    from backend.services import DEPARTMENT_OPTIONS

    expected_departments = [
        "B.Sc. (MLT)",
        "BSC-ANAESTHESIA",
        "BSC-CARDIOLOGY",
        "BSC-PERFUSION",
        "BSC-NEUROLOGY",
        "BSC-OPTHALMOLOGY",
        "BSC-NEPHROLOGY",
        "BSC-IMAGINE",
        "Diploma Allied & Healthcare",
    ]
    assert DEPARTMENT_OPTIONS == expected_departments

    reg_form = client.get("/player/register/cricket?gender=boys")
    assert reg_form.status_code == 200
    for dept in expected_departments:
        assert html.escape(dept) in reg_form.text
    assert "Radiology" not in reg_form.text
    assert "Cardiology / Cathlab" not in reg_form.text
    assert ">All-Rounder</option>" in reg_form.text
    assert "Batting All-Rounder" not in reg_form.text
    assert "Bowling All-Rounder" not in reg_form.text
    assert "Singles &amp; Doubles All-Rounder" in client.get("/player/register/carroms?gender=boys").text
    assert "All-Rounder / Balanced Player" in client.get("/player/register/chess?gender=boys").text
    tt_form = client.get("/player/register/throwball-tennikoit?gender=girls")
    assert "Tennikoit — Singles &amp; Doubles All-Rounder" in tt_form.text
    assert "Throwball &amp; Tennikoit — All-Rounder" in tt_form.text

    # Removed / unknown departments return 400
    for bad_dept in ("Radiology", "Cardiology / Cathlab", "B.Tech CSE"):
        bad_resp = _register_player(
            client,
            roll_no="23MLT600",
            full_name="Invalid Dept",
            department=bad_dept,
            phone="9876500600",
        )
        assert bad_resp.status_code == 400
        assert "Please select a valid Department from the list." in bad_resp.text

    # All 9 allowed departments succeed
    for idx, dept in enumerate(expected_departments, start=1):
        ok_resp = _register_player(
            client,
            roll_no=f"23DPT00{idx}",
            full_name=f"Student {idx}",
            department=dept,
            phone=f"987650070{idx}",
        )
        assert ok_resp.status_code == 201
        assert html.escape(dept) in ok_resp.text


def test_scrolling_marquee_crud_xss_escaping_and_ai_enhance_ticker(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    import httpx
    import backend.config as cfg

    # 1. Homepage renders default scrolling marquee
    home_default = client.get("/")
    assert home_default.status_code == 200
    assert 'class="epic-ticker"' in home_default.text
    assert "LIVE" in home_default.text
    assert "ASHTA ARENAS" in home_default.text

    # 2. Auth and CSRF enforcement on /admin/marquee/update
    with TestClient(app) as anon:
        anon_resp = anon.post(
            "/admin/marquee/update",
            data={"ticker_badge_1": "ALERT", "ticker_text_1": "Unauthorized"},
            follow_redirects=False,
        )
        assert anon_resp.status_code == 303
        assert anon_resp.headers["location"] == "/admin/login"

    csrf = _login_and_get_csrf(client)
    assert (
        client.post(
            "/admin/marquee/update",
            data={"ticker_badge_1": "ALERT", "ticker_text_1": "Bad CSRF", "csrf_token": "tampered"},
        ).status_code
        == 403
    )

    # 3. Update marquee: normalizes multiline whitespace, truncates 40/280, routes next_section safely
    long_badge = "B" * 60
    long_text = "T" * 320
    upd_tabs = client.post(
        "/admin/marquee/update",
        data={
            "ticker_badge_1": "  FINALS\nDAY  ",
            "ticker_text_1": "Line one\r\nLine two",
            "ticker_badge_2": long_badge,
            "ticker_text_2": long_text,
            "next_section": "tabs",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert upd_tabs.status_code == 303
    assert upd_tabs.headers["location"] == "/admin?section=tabs&msg=Scrolling+marquee+updated"

    home_updated = client.get("/")
    assert home_updated.status_code == 200
    assert "FINALS DAY" in home_updated.text
    assert "Line one Line two" in home_updated.text
    assert "B" * 40 in home_updated.text
    assert "B" * 41 not in home_updated.text
    assert "T" * 280 in home_updated.text
    assert "T" * 281 not in home_updated.text

    slides_admin = client.get("/admin?section=slides")
    assert slides_admin.status_code == 200
    assert 'id="marqueeEditor"' in slides_admin.text
    assert "FINALS DAY" in slides_admin.text
    assert "Line one Line two" in slides_admin.text
    assert slides_admin.text.count('data-ai-mode="ticker"') == 2

    # Untrusted next_section falls back to slides
    upd_fallback = client.post(
        "/admin/marquee/update",
        data={
            "ticker_badge_1": "<script>alert('xss')</script>",
            "ticker_text_1": '<img src=x onerror=alert(1)>',
            "ticker_badge_2": "",
            "ticker_text_2": "",
            "next_section": "evil",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert upd_fallback.status_code == 303
    assert upd_fallback.headers["location"] == "/admin?section=slides&msg=Scrolling+marquee+updated"

    # 4. XSS payloads are auto-escaped in .epic-ticker
    home_xss = client.get("/")
    assert home_xss.status_code == 200
    assert "<script>alert('xss')</script>" not in home_xss.text
    assert '<img src=x onerror=alert(1)>' not in home_xss.text
    assert "&lt;script&gt;alert" in home_xss.text
    assert "&lt;img src=x onerror=alert(1)&gt;" in home_xss.text

    # 5. Clearing both announcement texts hides the ticker cleanly
    client.post(
        "/admin/marquee/update",
        data={
            "ticker_badge_1": "LIVE",
            "ticker_text_1": "",
            "ticker_badge_2": "ASHTA",
            "ticker_text_2": "",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert 'class="epic-ticker"' not in client.get("/").text

    # 6. AI Enhance mode="ticker" rejects blank draft and returns single-line headline
    empty_ticker = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "LIVE", "content": "   ", "mode": "ticker", "csrf_token": csrf},
        headers={"Accept": "application/json"},
    )
    assert empty_ticker.status_code == 400
    assert "draft announcement text" in empty_ticker.json()["detail"]

    captured_calls: list[dict] = []

    class _TickerAiResp:
        status_code = 200

        @staticmethod
        def json():
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "Finals begin at 8:30 AM.\nAll teams report with college ID cards!"}
                            ]
                        }
                    }
                ]
            }

    async def _fake_gemini_post(self, url, headers=None, json=None, **kwargs):
        captured_calls.append({"url": url, "json": json or {}})
        return _TickerAiResp()

    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "test-ticker-key")
    monkeypatch.setattr(httpx.AsyncClient, "post", _fake_gemini_post)

    ai_resp = client.post(
        "/admin/tabs/ai-enhance",
        json={
            "title": "LIVE",
            "content": "finals start 8.30 am all team come id card",
            "mode": "ticker",
            "csrf_token": csrf,
        },
        headers={"Accept": "application/json"},
    )
    assert ai_resp.status_code == 200
    enhanced = ai_resp.json()["enhanced_content"]
    assert "\n" not in enhanced
    assert "\r" not in enhanced
    assert enhanced == "Finals begin at 8:30 AM. All teams report with college ID cards!"
    sent_json = captured_calls[0]["json"]
    assert "single continuous line" in sent_json["system_instruction"]["parts"][0]["text"]
    assert "Marquee Badge: LIVE" in sent_json["contents"][0]["parts"][0]["text"]


def test_team_create_squad_drawer_redirect_and_players_cvc_filter_preservation(client: TestClient):
    from backend.models import PlayerRegistration

    for idx, (roll, name, spec) in enumerate(
        [
            ("23MLT501", "Akhil Rao", "Right-Hand Batsman"),
            ("23MLT502", "Bhargav Sai", "Left-Arm Fast/Medium Bowler"),
            ("23MLT503", "Charan Teja", "Wicket-Keeper Batsman"),
            ("23MLT504", "Deepak Varma", "All-Rounder"),
        ],
        start=1,
    ):
        r = _register_player(
            client,
            roll_no=roll,
            full_name=name,
            department="BSC-NEUROLOGY",
            phone=f"987650050{idx}",
            player_spec=spec,
        )
        assert r.status_code == 201

    with SessionLocal() as db:
        regs = {
            r.roll_no: r.id
            for r in db.query(PlayerRegistration)
            .filter(PlayerRegistration.roll_no.in_(["23MLT501", "23MLT502", "23MLT503", "23MLT504"]))
            .all()
        }

    csrf = _login_and_get_csrf(client)
    cricket_ev = next(e for e in client.get("/api/events").json() if e["slug"] == "cricket")
    boys_teams = client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
    drop_id = boys_teams[-1]["id"]
    replace_candidate_id = boys_teams[-2]["id"]
    client.post(f"/admin/teams/{drop_id}/delete", data={"csrf_token": csrf}, follow_redirects=False)

    # 1. Creating a team redirects directly to #squadDrawer with C/VC and squad drafted
    create_resp = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={
            "division": "boys",
            "name": "Neuro Strikers XI",
            "details": "Drafted squad",
            "captain_player_id": str(regs["23MLT501"]),
            "vice_captain_player_id": str(regs["23MLT502"]),
            "player_ids": [str(regs["23MLT503"])],
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 303
    loc = create_resp.headers["location"]
    new_team = next(
        t for t in client.get("/api/events/cricket/bracket?division=boys").json()["teams"] if t["name"] == "Neuro Strikers XI"
    )
    tid = new_team["id"]
    assert loc.startswith(f"/admin?section=events&event_id={cricket_ev['id']}&division=boys&manage_team_id={tid}&msg=")
    assert loc.endswith("#squadDrawer")

    drawer_page = client.get(loc)
    assert drawer_page.status_code == 200
    assert 'id="squadDrawer"' in drawer_page.text
    assert "Select Players for Neuro Strikers XI" in drawer_page.text

    stats_after_create = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    assert {p["roll_no"] for p in stats_after_create["players"]} == {"23MLT501", "23MLT502", "23MLT503"}
    assert stats_after_create["captain"] == "Akhil Rao (23MLT501)"
    assert stats_after_create["vice_captain"] == "Bhargav Sai (23MLT502)"

    # 2. When 8/8 slots are full, creation requires replace_team_id and redirects to replacement #squadDrawer
    blocked_create = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={"division": "boys", "name": "Overflow XI", "csrf_token": csrf},
    )
    assert blocked_create.status_code == 400

    replaced_create = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={
            "division": "boys",
            "name": "Perfusion XI",
            "replace_team_id": str(replace_candidate_id),
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert replaced_create.status_code == 303
    assert replaced_create.headers["location"].endswith("#squadDrawer")

    # 3. 1. Players view exposes filter hidden inputs and direct team_role buttons (player/captain/vice_captain)
    players_filtered = client.get(
        f"/admin?section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23MLT504"
    )
    assert players_filtered.status_code == 200
    assert '<input type="hidden" name="filter_unassigned" value="1" />' in players_filtered.text
    assert '<input type="hidden" name="filter_q" value="23MLT504" />' in players_filtered.text
    assert 'name="team_role" value="player"' in players_filtered.text
    assert 'name="team_role" value="captain"' in players_filtered.text
    assert 'name="team_role" value="vice_captain"' in players_filtered.text

    # Assign 23MLT504 directly as Captain -> preserves filter params and replaces prior Captain
    assign_cap = client.post(
        f"/admin/players/{regs['23MLT504']}/assign",
        data={
            "team_id": str(tid),
            "team_role": "captain",
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23MLT50",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert assign_cap.status_code == 303
    cap_loc = assign_cap.headers["location"]
    assert f"section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23MLT50" in cap_loc

    # Assign 23MLT503 directly as Vice-Captain -> replaces prior Vice-Captain
    assign_vc = client.post(
        f"/admin/players/{regs['23MLT503']}/assign",
        data={
            "team_id": str(tid),
            "team_role": "vice_captain",
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23MLT50",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert assign_vc.status_code == 303

    team_after_roles = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    role_by_roll = {p["roll_no"]: p["team_role"] for p in team_after_roles["players"]}
    assert role_by_roll == {
        "23MLT504": "captain",
        "23MLT503": "vice_captain",
        "23MLT501": "player",
        "23MLT502": "player",
    }
    assert team_after_roles["captain"] == "Deepak Varma (23MLT504)"
    assert team_after_roles["vice_captain"] == "Charan Teja (23MLT503)"

    # Unassign Vice-Captain via 1. Players -> preserves filters & clears vice_captain
    unassign_vc = client.post(
        f"/admin/players/{regs['23MLT503']}/assign",
        data={
            "team_id": "",
            "team_role": "player",
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23MLT50",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert unassign_vc.status_code == 303
    assert "unassigned=1&q=23MLT50" in unassign_vc.headers["location"]
    team_after_unassign = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    assert team_after_unassign["vice_captain"] == ""


def test_admin_finance_total_budget_modification_and_consistency(client: TestClient):
    initial = client.get("/api/finance").json()
    assert initial["total_budget"] == pytest.approx(0.0)
    assert initial["total_spent"] == pytest.approx(0.0)
    assert initial["balance"] == pytest.approx(0.0)

    # 1. Auth and CSRF checks
    with TestClient(app) as anon:
        anon_resp = anon.post("/admin/finance/budget", data={"total_budget": "700000"}, follow_redirects=False)
        assert anon_resp.status_code == 303
        assert anon_resp.headers["location"] == "/admin/login"

    csrf = _login_and_get_csrf(client)
    assert (
        client.post(
            "/admin/finance/budget",
            data={"total_budget": "700000", "csrf_token": "tampered"},
        ).status_code
        == 403
    )

    # Seed realistic college budget + expense fixtures via Admin routes before testing budget edits
    for title, entry_type, amount in [
        ("College Management Budget", "budget", "500000"),
        ("Alumni Sponsorship", "budget", "150000"),
        ("Ground Preparation", "expense", "255500"),
    ]:
        r_add = client.post(
            "/admin/finance/create",
            data={
                "title": title,
                "entry_type": entry_type,
                "amount": amount,
                "expense_date": "2026-12-10",
                "note": "Test ledger entry",
                "csrf_token": csrf,
            },
            follow_redirects=False,
        )
        assert r_add.status_code == 303

    # 2. Reject negative, NaN, and Inf values with 400 without mutating DB
    for invalid_budget in ("-1", "-0.01", "nan", "inf", "-inf"):
        bad = client.post(
            "/admin/finance/budget",
            data={"total_budget": invalid_budget, "csrf_token": csrf},
        )
        assert bad.status_code == 400
    assert client.get("/api/finance").json()["total_budget"] == pytest.approx(650000.0)

    # 3. Increase Total Budget (650k -> 800k) and verify consistency across API, /, /finance, and /admin
    up_resp = client.post(
        "/admin/finance/budget",
        data={"total_budget": "800000", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert up_resp.status_code == 303
    assert up_resp.headers["location"].startswith("/admin?section=finance&msg=")

    fin_up = client.get("/api/finance").json()
    assert fin_up["total_budget"] == pytest.approx(800000.0)
    assert fin_up["balance"] == pytest.approx(544500.0)
    assert sum(e["amount"] for e in fin_up["expenses"] if e["entry_type"] == "budget") == pytest.approx(800000.0)

    home_up = client.get("/").text
    assert "₹ 800,000" in home_up
    assert "₹ 544,500" in home_up
    pub_fin_up = client.get("/finance").text
    assert "₹ 800,000.00" in pub_fin_up
    assert "₹ 544,500.00" in pub_fin_up
    adm_fin_up = client.get("/admin?section=finance").text
    assert "₹ 800,000.00" in adm_fin_up
    assert 'value="800000.00"' in adm_fin_up

    # 4. Decrease Total Budget below secondary budget entry (120k < 150k) -> consolidates cleanly
    down_resp = client.post(
        "/admin/finance/budget",
        data={"total_budget": "120000", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert down_resp.status_code == 303

    fin_down = client.get("/api/finance").json()
    assert fin_down["total_budget"] == pytest.approx(120000.0)
    assert fin_down["balance"] == pytest.approx(-135500.0)
    budget_rows = [e for e in fin_down["expenses"] if e["entry_type"] == "budget"]
    assert len(budget_rows) == 1
    assert budget_rows[0]["title"] == "Total Sanctioned Festival Budget"
    assert budget_rows[0]["amount"] == pytest.approx(120000.0)

    home_down = client.get("/").text
    assert "₹ 120,000" in home_down
    assert "₹ -135,500" in home_down
    pub_fin_down = client.get("/finance").text
    assert "₹ 120,000.00" in pub_fin_down
    assert "₹ -135,500.00" in pub_fin_down

    # 5. Zero budget edge case + recreation after deleting all budget rows
    zero_resp = client.post(
        "/admin/finance/budget",
        data={"total_budget": "0", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert zero_resp.status_code == 303
    assert client.get("/api/finance").json()["total_budget"] == pytest.approx(0.0)
    assert client.get("/api/finance").json()["balance"] == pytest.approx(-255500.0)

    for b_entry in [e for e in client.get("/api/finance").json()["expenses"] if e["entry_type"] == "budget"]:
        del_b = client.post(
            f"/admin/finance/{b_entry['id']}/delete",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )
        assert del_b.status_code == 303

    recreate_resp = client.post(
        "/admin/finance/budget",
        data={"total_budget": "300000.25", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert recreate_resp.status_code == 303
    fin_recreated = client.get("/api/finance").json()
    assert fin_recreated["total_budget"] == pytest.approx(300000.25)
    assert fin_recreated["balance"] == pytest.approx(44500.25)
    assert "₹ 300,000.25" in client.get("/finance").text


def test_multi_event_account_takeover_and_phone_validation(client: TestClient):
    from backend.models import PlayerAccount, PlayerRegistration
    from backend.security import verify_password

    # 1. Weak/dummy phones rejected with 400 and no account created
    for bad_phone in (
        "0000000000",
        "1111111111",
        "1234567890",
        "0123456789",
        "abc9876543210",
        "9" * 16,
        "9876543210123456",
    ):
        bad_resp = _register_player(
            client,
            roll_no="23SEC000",
            full_name="Weak Phone Test",
            phone=bad_phone,
        )
        assert bad_resp.status_code == 400
        assert "10-digit Mobile Number" in bad_resp.text
    with SessionLocal() as db:
        assert db.query(PlayerAccount).filter_by(roll_no="23SEC000").first() is None

    # 2. Invalid year and invalid player_spec rejected with 400
    bad_year = _register_player(
        client,
        roll_no="23SEC000",
        full_name="Bad Year Test",
        year="B.Sc. 9th Year",
        phone="9876509000",
    )
    assert bad_year.status_code == 400
    assert "valid Academic Year" in bad_year.text

    for event_slug, bad_spec in (
        ("cricket", "Cyber Security Lead"),
        ("cricket", "Batting All-Rounder"),
        ("cricket", "Bowling All-Rounder"),
        ("kabaddi", "Right-Hand Batsman"),
    ):
        bad_spec_resp = _register_player(
            client,
            event_slug=event_slug,
            roll_no="23SEC000",
            full_name="Bad Spec Test",
            phone="9876509000",
            player_spec=bad_spec,
        )
        assert bad_spec_resp.status_code == 400
        assert "valid Event Specification" in bad_spec_resp.text

    # 3. Victim registers for Cricket (Boys)
    victim_reg = _register_player(
        client,
        event_slug="cricket",
        roll_no="23SEC101",
        full_name="Anil Kumar",
        phone="9876543210",
        player_spec="Right-Hand Batsman",
    )
    assert victim_reg.status_code == 201

    # 4. Unauthenticated 2nd-event registration with DIFFERENT phone -> 403 & no overwrite
    with TestClient(app) as attacker:
        takeover_resp = _register_player(
            attacker,
            event_slug="kabaddi",
            roll_no="23SEC101",
            full_name="Attacker Overwrite",
            phone="9111122222",
            player_spec="Raider (Right/Left)",
        )
        assert takeover_resp.status_code == 403
        assert "exact mobile number" in takeover_resp.text

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23SEC101").one()
        regs = db.query(PlayerRegistration).filter_by(roll_no="23SEC101").all()
        assert len(regs) == 1
        assert acc.phone == "9876543210"
        assert acc.full_name == "Anil Kumar"
        assert acc.issued_password == "9876543210"
        assert acc.password_is_custom is False
        assert verify_password(acc.password_hash, "9876543210") is True
        assert verify_password(acc.password_hash, "9111122222") is False

    assert client.post("/player/login", data={"roll_no": "23SEC101", "password": "9111122222"}).status_code == 401

    # 5. Unauthenticated 2nd-event registration with SAME registered phone -> 201
    with TestClient(app) as same_phone_client:
        second_resp = _register_player(
            same_phone_client,
            event_slug="kabaddi",
            roll_no="23SEC101",
            full_name="Anil Alias",
            phone="+91 98765 43210",
            player_spec="Raider (Right/Left)",
        )
        assert second_resp.status_code == 201

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23SEC101").one()
        regs = db.query(PlayerRegistration).filter_by(roll_no="23SEC101").all()
        assert len(regs) == 2
        assert acc.full_name == "Anil Kumar"

    # 6. Victim sets custom password -> password_is_custom=True
    with TestClient(app) as victim_client:
        assert (
            victim_client.post(
                "/player/login",
                data={"roll_no": "23SEC101", "password": "9876543210"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        dash_html = victim_client.get("/player/dashboard").text
        p_csrf = re.search(
            r'action="/player/password"[\s\S]*?name="csrf_token"\s+value="([^"]+)"',
            dash_html,
        ).group(1)
        pw_upd = victim_client.post(
            "/player/password",
            data={
                "current_password": "9876543210",
                "new_password": "CustomVault#99",
                "csrf_token": p_csrf,
            },
            follow_redirects=False,
        )
        assert pw_upd.status_code == 303
        assert "msg=Password+updated+successfully" in pw_upd.headers["location"]

    # 7. Once password_is_custom=True, unauthenticated registration returns 403 EVEN with exact phone
    with TestClient(app) as unauth_client:
        blocked_custom = _register_player(
            unauth_client,
            event_slug="volleyball",
            roll_no="23SEC101",
            full_name="Anil Kumar",
            phone="9876543210",
            player_spec="Setter",
        )
        assert blocked_custom.status_code == 403
        assert "custom password set" in blocked_custom.text

    with SessionLocal() as db:
        assert db.query(PlayerRegistration).filter_by(roll_no="23SEC101").count() == 2

    # 8. Authenticated via /player/login succeeds (201) and keeps custom password intact
    with TestClient(app) as authed_client:
        login_custom = authed_client.post(
            "/player/login",
            data={"roll_no": "23SEC101", "password": "CustomVault#99"},
            follow_redirects=False,
        )
        assert login_custom.status_code == 303
        # Logged-in registration POST without player csrf_token is rejected (403)
        missing_csrf = _register_player(
            authed_client,
            event_slug="volleyball",
            roll_no="23SEC101",
            full_name="Anil Kumar",
            phone="9876543210",
            player_spec="Setter",
        )
        assert missing_csrf.status_code == 403
        p_form = authed_client.get("/player/register/volleyball")
        p_csrf = re.search(r'name="csrf_token"\s+value="([^"]+)"', p_form.text).group(1)
        authed_reg = authed_client.post(
            "/player/register/volleyball",
            data={
                "csrf_token": p_csrf,
                "gender": "boys",
                "roll_no": "23SEC101",
                "full_name": "Anil Kumar",
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "phone": "9876543210",
                "player_spec": "Setter",
            },
            files={"photo": ("23SEC101.png", _sample_png_bytes(), "image/png")},
        )
        assert authed_reg.status_code == 201

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23SEC101").one()
        assert db.query(PlayerRegistration).filter_by(roll_no="23SEC101").count() == 3
        assert acc.password_is_custom is True
        assert verify_password(acc.password_hash, "CustomVault#99") is True


def test_password_limits_corrupt_hashes_and_session_invalidation(client: TestClient):
    from backend.models import PlayerAccount, PlayerRegistration
    from backend.security import hash_password, verify_password

    # 1. Unit checks: >128 char cap & empty/corrupt hashes never raise
    valid_hash = hash_password("GoodPass123")
    assert verify_password("", "GoodPass123") is False
    assert verify_password("not-an-argon2-hash", "GoodPass123") is False
    assert verify_password("$argon2id$v=19$m=65536,t=3,p=4$corrupt$corrupt", "GoodPass123") is False
    assert verify_password(valid_hash, "A" * 129) is False
    with pytest.raises(ValueError):
        hash_password("")
    with pytest.raises(ValueError):
        hash_password("A" * 129)

    # 2. Admin & Player login reject >128 char passwords cleanly with 401 (no 500)
    assert (
        client.post(
            "/admin/login",
            data={"username": ADMIN_USERNAME, "password": "A" * 129},
        ).status_code
        == 401
    )

    assert (
        _register_player(
            client,
            roll_no="23SESS01",
            full_name="Session Guard Player",
            phone="9876502201",
        ).status_code
        == 201
    )
    with SessionLocal() as db:
        reg_id = db.query(PlayerRegistration).filter_by(roll_no="23SESS01").one().id

    assert (
        client.post(
            "/player/login",
            data={"roll_no": "23SESS01", "password": "A" * 129},
        ).status_code
        == 401
    )

    # 3. Two simultaneous player sessions; updating password keeps updater working & invalidates older cookie
    with TestClient(app) as p_client_1, TestClient(app) as p_client_2:
        assert (
            p_client_1.post(
                "/player/login",
                data={"roll_no": "23SESS01", "password": "9876502201"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert (
            p_client_2.post(
                "/player/login",
                data={"roll_no": "23SESS01", "password": "9876502201"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert p_client_1.get("/player/dashboard").status_code == 200
        assert p_client_2.get("/player/dashboard").status_code == 200

        dash_1 = p_client_1.get("/player/dashboard").text
        csrf_1 = re.search(
            r'action="/player/password"[\s\S]*?name="csrf_token"\s+value="([^"]+)"',
            dash_1,
        ).group(1)

        # >128 char current/new password rejected cleanly with 303 error redirect (no 500)
        too_long_cur = p_client_1.post(
            "/player/password",
            data={"current_password": "A" * 129, "new_password": "ValidPass12", "csrf_token": csrf_1},
            follow_redirects=False,
        )
        assert too_long_cur.status_code == 303
        assert "error=" in too_long_cur.headers["location"]

        too_long_new = p_client_1.post(
            "/player/password",
            data={"current_password": "9876502201", "new_password": "A" * 129, "csrf_token": csrf_1},
            follow_redirects=False,
        )
        assert too_long_new.status_code == 303
        assert "error=" in too_long_new.headers["location"]

        # Valid password update re-issues updater's session cookie & invalidates p_client_2's older cookie
        upd_resp = p_client_1.post(
            "/player/password",
            data={"current_password": "9876502201", "new_password": "StrongPass!2026", "csrf_token": csrf_1},
            follow_redirects=False,
        )
        assert upd_resp.status_code == 303
        assert "msg=Password+updated+successfully" in upd_resp.headers["location"]
        assert "ashtayodh_player_session" in upd_resp.cookies

        assert p_client_1.get("/player/dashboard").status_code == 200

        stale_dash = p_client_2.get("/player/dashboard", follow_redirects=False)
        assert stale_dash.status_code == 303
        assert stale_dash.headers["location"] == "/player/login"

        stale_post = p_client_2.post(
            "/player/password",
            data={"current_password": "9876502201", "new_password": "AnotherPass1", "csrf_token": "x"},
            follow_redirects=False,
        )
        assert stale_post.status_code == 303
        assert stale_post.headers["location"] == "/player/login"

        # 4. Admin Reset to Phone invalidates active custom-password player session cookies
        with TestClient(app) as p_client_3:
            assert (
                p_client_3.post(
                    "/player/login",
                    data={"roll_no": "23SESS01", "password": "StrongPass!2026"},
                    follow_redirects=False,
                ).status_code
                == 303
            )
            assert p_client_3.get("/player/dashboard").status_code == 200

            admin_csrf = _login_and_get_csrf(client)
            reset_resp = client.post(
                f"/admin/players/{reg_id}/regenerate-password",
                data={"csrf_token": admin_csrf},
                follow_redirects=False,
            )
            assert reset_resp.status_code == 303

            for active_client in (p_client_1, p_client_3):
                invalidated = active_client.get("/player/dashboard", follow_redirects=False)
                assert invalidated.status_code == 303
                assert invalidated.headers["location"] == "/player/login"

    # 5. Even phone -> phone Reset re-salts password_hash and invalidates prior session cookie
    with TestClient(app) as p_client_4:
        assert (
            p_client_4.post(
                "/player/login",
                data={"roll_no": "23SESS01", "password": "9876502201"},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert p_client_4.get("/player/dashboard").status_code == 200
        assert (
            client.post(
                f"/admin/players/{reg_id}/regenerate-password",
                data={"csrf_token": admin_csrf},
                follow_redirects=False,
            ).status_code
            == 303
        )
        after_resalt = p_client_4.get("/player/dashboard", follow_redirects=False)
        assert after_resalt.status_code == 303
        assert after_resalt.headers["location"] == "/player/login"

    # 6. Corrupt / empty password_hash in DB never raises 500 on login
    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23SESS01").one()
        acc.password_hash = "corrupt-not-argon2"
        db.commit()
    assert client.post("/player/login", data={"roll_no": "23SESS01", "password": "9876502201"}).status_code == 401

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23SESS01").one()
        acc.password_hash = ""
        db.commit()
    assert client.post("/player/login", data={"roll_no": "23SESS01", "password": "9876502201"}).status_code == 401


def test_rate_limiter_spoofed_ip_and_account_throttling(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    from starlette.requests import Request
    from backend.security import get_client_ip

    # 1. get_client_ip ignores spoofed X-Forwarded-For and ignores x-vercel-forwarded-for unless IS_VERCEL=True
    def _make_request(headers: list[tuple[bytes, bytes]], client_host: str | None) -> Request:
        scope = {
            "type": "http",
            "method": "POST",
            "path": "/player/login",
            "headers": headers,
        }
        if client_host is not None:
            scope["client"] = (client_host, 12345)
        return Request(scope)

    req_spoof = _make_request([(b"x-forwarded-for", b"1.2.3.4")], "198.51.100.42")
    assert get_client_ip(req_spoof) == "198.51.100.42"

    req_vercel = _make_request(
        [
            (b"x-forwarded-for", b"1.2.3.4"),
            (b"x-vercel-forwarded-for", b"203.0.113.7, 10.0.0.1"),
        ],
        "198.51.100.42",
    )
    monkeypatch.setattr("backend.security.IS_VERCEL", False)
    assert get_client_ip(req_vercel) == "198.51.100.42"
    monkeypatch.setattr("backend.security.IS_VERCEL", True)
    assert get_client_ip(req_vercel) == "203.0.113.7"
    assert get_client_ip(_make_request([], None)) == "unknown"

    # 2. End-to-end: rotating spoofed X-Forwarded-For does NOT bypass login_rate_limiter (12 attempts/IP)
    assert _register_player(client, roll_no="23RAT001", full_name="Rate One", phone="9876503101").status_code == 201
    for i in range(12):
        r = client.post(
            "/player/login",
            data={"roll_no": "23RAT001", "password": "wrong-password"},
            headers={"X-Forwarded-For": f"10.0.0.{i + 1}"},
        )
        assert r.status_code == 401
    throttled_spoof = client.post(
        "/player/login",
        data={"roll_no": "23RAT001", "password": "wrong-password"},
        headers={"X-Forwarded-For": "10.0.0.99"},
    )
    assert throttled_spoof.status_code == 429

    # 3. Distributed bad logins from other IPs do NOT globally lock out legitimate user at a different IP
    assert _register_player(client, roll_no="23RAT002", full_name="Rate Two", phone="9876503102").status_code == 201
    for i in range(15):
        r = client.post(
            "/player/login",
            data={"roll_no": "23RAT002", "password": "wrong-password"},
            headers={"x-vercel-forwarded-for": f"203.0.113.{i + 1}"},
        )
        assert r.status_code == 401
    with TestClient(app) as legit_client:
        legit_other_ip = legit_client.post(
            "/player/login",
            data={"roll_no": "23RAT002", "password": "9876503102"},
            headers={"x-vercel-forwarded-for": "203.0.113.16"},
            follow_redirects=False,
        )
        assert legit_other_ip.status_code == 303

    # 4. Distributed wrong-phone guessing on 2nd-event registration also triggers 429 after 15 attempts
    assert _register_player(client, roll_no="23RAT003", full_name="Rate Three", phone="9876503103").status_code == 201
    for i in range(15):
        r = client.post(
            "/player/register/kabaddi",
            data={
                "gender": "boys",
                "roll_no": "23RAT003",
                "full_name": "Rate Three",
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "phone": f"91111000{i:02d}",
                "player_spec": "Raider (Right/Left)",
            },
            files={"photo": ("23RAT003.png", _sample_png_bytes(), "image/png")},
            headers={"x-vercel-forwarded-for": f"198.51.100.{i + 1}"},
        )
        assert r.status_code == 403
    throttled_reg = client.post(
        "/player/register/kabaddi",
        data={
            "gender": "boys",
            "roll_no": "23RAT003",
            "full_name": "Rate Three",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "phone": "9876503103",
            "player_spec": "Raider (Right/Left)",
        },
        files={"photo": ("23RAT003.png", _sample_png_bytes(), "image/png")},
        headers={"x-vercel-forwarded-for": "198.51.100.16"},
    )
    assert throttled_reg.status_code == 429


def test_sync_team_leadership_captain_clear_and_manual_fallback_preservation(client: TestClient):
    from backend.models import PlayerRegistration, Team

    for idx, (roll, name) in enumerate(
        [
            ("23CAP101", "Captain Alpha"),
            ("23CAP102", "Captain Beta"),
            ("23CAP103", "Squad Gamma"),
        ],
        start=1,
    ):
        assert (
            _register_player(
                client,
                roll_no=roll,
                full_name=name,
                phone=f"987650410{idx}",
            ).status_code
            == 201
        )

    with SessionLocal() as db:
        reg_ids = {
            r.roll_no: r.id
            for r in db.query(PlayerRegistration)
            .filter(PlayerRegistration.roll_no.in_(["23CAP101", "23CAP102", "23CAP103"]))
            .all()
        }

    csrf = _login_and_get_csrf(client)
    cricket_ev = next(e for e in client.get("/api/events").json() if e["slug"] == "cricket")
    boys_teams = client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
    client.post(f"/admin/teams/{boys_teams[-1]['id']}/delete", data={"csrf_token": csrf}, follow_redirects=False)

    # Create team with manual fallback captain/vice_captain labels and no drafted captain
    create_resp = client.post(
        f"/admin/events/{cricket_ev['id']}/teams/create",
        data={
            "division": "boys",
            "name": "Leadership Check XI",
            "captain": "Coach Manual",
            "vice_captain": "Mentor Manual",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert create_resp.status_code == 303
    tid = next(
        t["id"]
        for t in client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
        if t["name"] == "Leadership Check XI"
    )

    # 1. Assigning & unassigning a regular player preserves manual fallback labels
    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP103']}/assign",
            data={"team_id": str(tid), "team_role": "player", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    stats_manual = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    assert stats_manual["captain"] == "Coach Manual"
    assert stats_manual["vice_captain"] == "Mentor Manual"

    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP103']}/assign",
            data={"team_id": "", "team_role": "player", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    stats_manual_after = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]
    assert stats_manual_after["captain"] == "Coach Manual"
    assert stats_manual_after["vice_captain"] == "Mentor Manual"

    # 2. Assigning Player A as Captain and then unassigning (team_id="") clears team.captain to ""
    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP101']}/assign",
            data={"team_id": str(tid), "team_role": "captain", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert (
        client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["captain"]
        == "Captain Alpha (23CAP101)"
    )

    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP101']}/assign",
            data={"team_id": "", "team_role": "player", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["captain"] == ""
    with SessionLocal() as db:
        assert db.get(Team, tid).captain == ""

    # 3. Assigning Player B as Captain and then deleting Player B clears team.captain to ""
    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP102']}/assign",
            data={"team_id": str(tid), "team_role": "captain", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert (
        client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["captain"]
        == "Captain Beta (23CAP102)"
    )

    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP102']}/delete",
            data={"csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["captain"] == ""
    with SessionLocal() as db:
        assert db.get(Team, tid).captain == ""

    # 4. Assigning Player C as Vice-Captain and deleting Player C clears team.vice_captain to ""
    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP103']}/assign",
            data={"team_id": str(tid), "team_role": "vice_captain", "csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert (
        client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["vice_captain"]
        == "Squad Gamma (23CAP103)"
    )
    assert (
        client.post(
            f"/admin/players/{reg_ids['23CAP103']}/delete",
            data={"csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["vice_captain"] == ""


def test_admin_hardening_finance_teams_players_and_ai_mode(client: TestClient):
    import json
    from urllib.parse import unquote_plus
    from backend.models import PlayerAccount, PlayerRegistration, Team

    csrf = _login_and_get_csrf(client)

    # 1. Finance bounds: admin_create_expense & admin_update_total_budget reject nan/inf/negative/>1e12
    fin_before = client.get("/api/finance").json()
    for bad_amt in ("nan", "inf", "-inf", "-1", "-0.01", "1000000000000.01", "1000000000001", "1e13"):
        bad_exp = client.post(
            "/admin/finance/create",
            data={
                "title": "Invalid Expense",
                "entry_type": "expense",
                "amount": bad_amt,
                "csrf_token": csrf,
            },
        )
        assert bad_exp.status_code == 400
    fin_after_exp = client.get("/api/finance").json()
    assert fin_after_exp["total_spent"] == pytest.approx(fin_before["total_spent"])
    assert len(fin_after_exp["expenses"]) == len(fin_before["expenses"])

    for over_budget in ("1000000000000.01", "1000000000001", "1e13"):
        bad_bud = client.post(
            "/admin/finance/budget",
            data={"total_budget": over_budget, "csrf_token": csrf},
        )
        assert bad_bud.status_code == 400
    assert client.get("/api/finance").json()["total_budget"] == pytest.approx(fin_before["total_budget"])

    # Exact 1e12 cap is accepted
    max_bud = client.post(
        "/admin/finance/budget",
        data={"total_budget": "1000000000000", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert max_bud.status_code == 303
    assert client.get("/api/finance").json()["total_budget"] == pytest.approx(1_000_000_000_000.0)

    # 2. admin_create_team rejects whitespace-only name with 400
    cricket_ev = next(e for e in client.get("/api/events").json() if e["slug"] == "cricket")
    for blank_name in ("   ", "\t\n  "):
        blank_resp = client.post(
            f"/admin/events/{cricket_ev['id']}/teams/create",
            data={"division": "boys", "name": blank_name, "csrf_token": csrf},
        )
        assert blank_resp.status_code == 400

    # 3. admin_create_team preserves replace_team_id & its stored images when new photo upload is invalid
    boys_teams = client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
    assert len(boys_teams) == 8
    replace_target = boys_teams[-1]
    target_id = replace_target["id"]

    upd_target = client.post(
        f"/admin/teams/{target_id}/update",
        data={"name": replace_target["name"], "csrf_token": csrf},
        files=[
            ("logo", ("target_logo.png", _sample_png_bytes((20, 40, 80)), "image/png")),
            ("photo", ("target_photo.png", _sample_png_bytes((80, 40, 20)), "image/png")),
        ],
        follow_redirects=False,
    )
    assert upd_target.status_code == 303

    target_stats = client.get(f"/api/events/cricket/teams/{target_id}/stats").json()["team"]
    with SessionLocal() as db:
        db_team = db.get(Team, target_id)
        target_photos = json.loads(db_team.photos_json or "[]")
    assert len(target_photos) == 1
    logo_rel = target_stats["logo_url"].removeprefix("/uploads/")
    photo_rel = target_photos[0].removeprefix("/uploads/")
    logo_file = storage_mod.UPLOAD_DIR / logo_rel
    photo_file = storage_mod.UPLOAD_DIR / photo_rel
    assert logo_file.is_file()
    assert photo_file.is_file()

    for bad_file in (
        ("corrupt.png", b"not-a-valid-png", "image/png"),
        ("payload.html", b"<script>alert(1)</script>", "text/html"),
    ):
        failed_replace = client.post(
            f"/admin/events/{cricket_ev['id']}/teams/create",
            data={
                "division": "boys",
                "name": "Failed Replacement XI",
                "replace_team_id": str(target_id),
                "csrf_token": csrf,
            },
            files={"photo": bad_file},
        )
        assert failed_replace.status_code == 400

    boys_after_fail = client.get("/api/events/cricket/bracket?division=boys").json()["teams"]
    assert any(t["id"] == target_id for t in boys_after_fail)
    assert all(t["name"] != "Failed Replacement XI" for t in boys_after_fail)
    assert logo_file.is_file()
    assert photo_file.is_file()
    with SessionLocal() as db:
        db_team_after = db.get(Team, target_id)
        assert db_team_after is not None
        assert db_team_after.logo_url == target_stats["logo_url"]
        assert json.loads(db_team_after.photos_json or "[]") == target_photos
    stats_page_after_fail = client.get(f"/events/cricket/teams/{target_id}/stats")
    assert stats_page_after_fail.status_code == 200
    assert target_stats["logo_url"] in stats_page_after_fail.text
    assert target_photos[0] in stats_page_after_fail.text

    # 4. Admin 1. Players Regenerate Password & Delete forms include hidden filters & no plaintext password in ?msg=
    assert (
        _register_player(
            client,
            roll_no="23FLT901",
            full_name="Filter Audit Player",
            phone="9876599901",
        ).status_code
        == 201
    )
    with SessionLocal() as db:
        flt_reg_id = db.query(PlayerRegistration).filter_by(roll_no="23FLT901").one().id

    players_html = client.get(
        f"/admin?section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23FLT901"
    ).text

    for action_path in (
        f"/admin/players/{flt_reg_id}/regenerate-password",
        f"/admin/players/{flt_reg_id}/delete",
    ):
        form_match = re.search(
            rf'<form[^>]*action="{re.escape(action_path)}"[^>]*>([\s\S]*?)</form>',
            players_html,
        )
        assert form_match is not None
        form_body = form_match.group(1)
        assert f'<input type="hidden" name="filter_event_id" value="{cricket_ev["id"]}" />' in form_body
        assert '<input type="hidden" name="filter_gender" value="boys" />' in form_body
        assert '<input type="hidden" name="filter_unassigned" value="1" />' in form_body
        assert '<input type="hidden" name="filter_q" value="23FLT901" />' in form_body

    # Regenerate password (phone reset): filter params preserved & phone password NOT leaked in ?msg=
    regen_phone = client.post(
        f"/admin/players/{flt_reg_id}/regenerate-password",
        data={
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23FLT901",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert regen_phone.status_code == 303
    loc_phone = regen_phone.headers["location"]
    assert f"section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23FLT901" in loc_phone
    assert "9876599901" not in loc_phone
    assert "9876599901" not in unquote_plus(loc_phone)

    # Regenerate password (ASH- fallback reset): filter params preserved & generated password NOT leaked in ?msg=
    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23FLT901").one()
        reg = db.get(PlayerRegistration, flt_reg_id)
        acc.phone = ""
        reg.phone = ""
        db.commit()

    regen_fallback = client.post(
        f"/admin/players/{flt_reg_id}/regenerate-password",
        data={
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23FLT901",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert regen_fallback.status_code == 303
    loc_fb = regen_fallback.headers["location"]
    assert f"section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23FLT901" in loc_fb
    with SessionLocal() as db:
        issued_pw = db.query(PlayerAccount).filter_by(roll_no="23FLT901").one().issued_password
        assert issued_pw.startswith("ASH-")
    assert issued_pw not in loc_fb
    assert issued_pw not in unquote_plus(loc_fb)
    assert "ASH-" not in unquote_plus(loc_fb)

    # Delete preserves filters
    del_flt = client.post(
        f"/admin/players/{flt_reg_id}/delete",
        data={
            "filter_event_id": str(cricket_ev["id"]),
            "filter_gender": "boys",
            "filter_unassigned": "1",
            "filter_q": "23FLT901",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert del_flt.status_code == 303
    assert (
        f"section=players&event_id={cricket_ev['id']}&gender=boys&unassigned=1&q=23FLT901"
        in del_flt.headers["location"]
    )
    with SessionLocal() as db:
        assert db.get(PlayerRegistration, flt_reg_id) is None

    # 5. Invalid AI enhance mode rejected with 400
    for bad_mode in ("invalid", "html", "admin"):
        ai_bad = client.post(
            "/admin/tabs/ai-enhance",
            json={
                "title": "Notice",
                "content": "Matches start at 9 AM.",
                "mode": bad_mode,
                "csrf_token": csrf,
            },
            headers={"Accept": "application/json"},
        )
        assert ai_bad.status_code == 400
        assert "Invalid AI enhance mode" in ai_bad.json()["detail"]


def test_multi_event_registration_max3_photo_reuse_and_unified_dashboard(client: TestClient):
    from backend.models import PlayerAccount, PlayerRegistration
    from backend.services import MAX_EVENTS_PER_PLAYER

    assert MAX_EVENTS_PER_PLAYER == 8

    # 1. Step 1 shows multi-event checkboxes and guards invalid/over-limit query combinations
    step1 = client.get("/player/register")
    assert step1.status_code == 200
    assert 'id="multiEventSelectForm"' in step1.text
    assert 'data-multi-event-check' in step1.text

    empty_multi = client.get("/player/register/multi", follow_redirects=False)
    assert empty_multi.status_code == 303
    assert empty_multi.headers["location"] == "/player/register"

    mixed_gender_multi = client.get("/player/register/multi?events=volleyball&events=throwball-tennikoit")
    assert mixed_gender_multi.status_code == 200
    assert "Boys-only and Girls-only" in mixed_gender_multi.text

    four_multi = client.get(
        "/player/register/multi?events=cricket&events=kabaddi&events=volleyball&events=badminton"
    )
    assert four_multi.status_code == 200
    assert "Maximum 3 events" not in four_multi.text
    assert 'name="spec_badminton"' in four_multi.text

    # 2. Student registers for 2 events (Cricket + Kabaddi) together in a single POST with ONE photo
    multi_form = client.get("/player/register/multi?gender=boys&events=cricket&events=kabaddi")
    assert multi_form.status_code == 200
    assert 'action="/player/register/multi"' in multi_form.text
    assert 'name="spec_cricket"' in multi_form.text
    assert 'name="spec_kabaddi"' in multi_form.text

    # Reject missing spec on one of the selected events
    bad_spec_multi = client.post(
        "/player/register/multi",
        data={
            "event_slugs": ["cricket", "kabaddi"],
            "gender": "boys",
            "roll_no": "23MLT801",
            "full_name": "Kiran Chowdary",
            "year": "B.Sc. 2nd Year",
            "department": "BSC-ANAESTHESIA",
            "phone": "9876508001",
            "spec_cricket": "All-Rounder",
            "spec_kabaddi": "",
        },
        files={"photo": ("kiran.png", _sample_png_bytes(), "image/png")},
    )
    assert bad_spec_multi.status_code == 400
    assert "Event Specification for Kabaddi" in bad_spec_multi.text

    ok_multi = client.post(
        "/player/register/multi",
        data={
            "event_slugs": ["cricket", "kabaddi"],
            "gender": "boys",
            "roll_no": "23mlt801",
            "full_name": "Kiran Chowdary",
            "year": "B.Sc. 2nd Year",
            "department": "BSC-ANAESTHESIA",
            "phone": "9876508001",
            "spec_cricket": "All-Rounder",
            "sec_cricket": "Middle Order",
            "spec_kabaddi": "Raider (Right/Left)",
            "sec_kabaddi": "Bonus Specialist",
        },
        files={"photo": ("kiran.png", _sample_png_bytes(), "image/png")},
    )
    assert ok_multi.status_code == 201
    assert "2 Events — You Are REGISTERED!" in ok_multi.text
    assert "All Registered Events Linked to Your Single Login (2 / 8)" in ok_multi.text
    assert "Register Another Event (2/8)" in ok_multi.text

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23MLT801").one()
        regs = db.query(PlayerRegistration).filter_by(account_id=acc.id).order_by(PlayerRegistration.id.asc()).all()
        assert len(regs) == 2
        assert {r.event.slug for r in regs} == {"cricket", "kabaddi"}
        shared_photo_url = regs[0].photo_url
        assert shared_photo_url.startswith("/uploads/players/")
        assert regs[1].photo_url == shared_photo_url
        shared_photo_file = storage_mod.UPLOAD_DIR / shared_photo_url.removeprefix("/uploads/")
        assert shared_photo_file.is_file()

    # Multi-event anti-takeover: unauthenticated attacker with wrong phone gets 403
    with TestClient(app) as attacker:
        att_resp = attacker.post(
            "/player/register/multi",
            data={
                "event_slugs": ["volleyball"],
                "gender": "boys",
                "roll_no": "23MLT801",
                "full_name": "Hijack Name",
                "year": "B.Sc. 2nd Year",
                "department": "BSC-ANAESTHESIA",
                "phone": "9998887776",
                "spec_volleyball": "Libero",
            },
            files={"photo": ("att.png", _sample_png_bytes(), "image/png")},
        )
        assert att_resp.status_code == 403

    # 3. Single login opens ONE unified Player Dashboard showing BOTH events
    with TestClient(app) as p_client:
        login_resp = p_client.post(
            "/player/login",
            data={"roll_no": "23MLT801", "password": "9876508001"},
            follow_redirects=False,
        )
        assert login_resp.status_code == 303
        assert login_resp.headers["location"] == "/player/dashboard"

        dash = p_client.get("/player/dashboard")
        assert dash.status_code == 200
        assert "Unified Player Account" in dash.text
        assert "All 2 of 8 allowed events appear here under one Roll Number" in dash.text
        assert "My Event Registrations &amp; Squads (2)" in dash.text
        assert "+ Register Another Event (2/8)" in dash.text
        assert "Cricket (Boys)" in dash.text
        assert "Kabaddi (Boys)" in dash.text
        assert "All-Rounder" in dash.text
        assert "Raider (Right/Left)" in dash.text
        assert 'href="/events/cricket"' in dash.text
        assert 'href="/events/kabaddi"' in dash.text

        # 4. Logged-in user opens Step 1 -> recognized header, 2/3 badge, Already Registered badges
        reg_step1_authed = p_client.get("/player/register")
        assert reg_step1_authed.status_code == 200
        assert "Signed in as <strong>Kiran Chowdary</strong>" in reg_step1_authed.text
        assert "<strong>2 / 8</strong> Events Registered" in reg_step1_authed.text
        assert len(re.findall(r"Already Registered\s*<span[^>]*>✓</span>", reg_step1_authed.text)) == 2

        # Logged-in Step 2 for 3rd event pre-fills profile + reuses saved photo without re-uploading!
        reg_ath_form = p_client.get("/player/register/athletics")
        assert reg_ath_form.status_code == 200
        assert 'value="23MLT801"' in reg_ath_form.text
        assert 'value="9876508001"' in reg_ath_form.text
        assert "Saved profile photo active" in reg_ath_form.text
        assert 'required' not in reg_ath_form.text.split('id="photo"')[1].split('>')[0]
        p_csrf = re.search(r'name="csrf_token"\s+value="([^"]+)"', reg_ath_form.text).group(1)

        ok_3rd = p_client.post(
            "/player/register/athletics",
            data={
                "csrf_token": p_csrf,
                "gender": "boys",
                "roll_no": "23MLT801",
                "full_name": "Kiran Chowdary",
                "year": "B.Sc. 2nd Year",
                "department": "BSC-ANAESTHESIA",
                "phone": "9876508001",
                "player_spec": "100m Run",
            },
        )
        assert ok_3rd.status_code == 201
        assert "All Registered Events Linked to Your Single Login (3 / 8)" in ok_3rd.text
        assert "Open My Dashboard (All 3 Events)" in ok_3rd.text

        # Unified dashboard now shows all 3 events + option to add more (up to 8)
        dash3 = p_client.get("/player/dashboard")
        assert dash3.status_code == 200
        assert "My Event Registrations &amp; Squads (3)" in dash3.text
        assert "+ Register Another Event (3/8)" in dash3.text
        assert "Athletics (Boys)" in dash3.text
        assert "100m Run" in dash3.text

        # 5. Registering a 4th event while logged in NOW succeeds cleanly (no 3-event cap)!
        ok_4th = p_client.post(
            "/player/register/chess",
            data={
                "csrf_token": p_csrf,
                "gender": "boys",
                "roll_no": "23MLT801",
                "full_name": "Kiran Chowdary",
                "year": "B.Sc. 2nd Year",
                "department": "BSC-ANAESTHESIA",
                "phone": "9876508001",
                "player_spec": "Rapid & Blitz Specialist",
            },
        )
        assert ok_4th.status_code == 201
        assert "All Registered Events Linked to Your Single Login (4 / 8)" in ok_4th.text

    # Unauthenticated 5th-event registration with matching phone also succeeds cleanly!
    ok_5th_multi = client.post(
        "/player/register/multi",
        data={
            "event_slugs": ["volleyball"],
            "gender": "boys",
            "roll_no": "23MLT801",
            "full_name": "Kiran Chowdary",
            "year": "B.Sc. 2nd Year",
            "department": "BSC-ANAESTHESIA",
            "phone": "9876508001",
            "spec_volleyball": "Libero",
        },
    )
    assert ok_5th_multi.status_code == 201
    assert "All Registered Events Linked to Your Single Login (5 / 8)" in ok_5th_multi.text

    # 6. Admin 1. Players displays '5 Events • 1 Login' and shared photo survives partial deletion!
    csrf = _login_and_get_csrf(client)
    adm_players = client.get("/admin?section=players&q=23MLT801")
    assert adm_players.status_code == 200
    assert "5 Events • 1 Login" in adm_players.text

    with SessionLocal() as db:
        kiran_regs = (
            db.query(PlayerRegistration)
            .filter_by(roll_no="23MLT801")
            .order_by(PlayerRegistration.id.asc())
            .all()
        )
        assert [r.photo_url for r in kiran_regs] == [shared_photo_url] * 5
        kiran_reg_ids = [r.id for r in kiran_regs]

    # Deleting 1st..4th registrations leaves shared photo file intact; deleting 5th removes it
    for rid in kiran_reg_ids[:-1]:
        assert (
            client.post(
                f"/admin/players/{rid}/delete",
                data={"csrf_token": csrf},
                follow_redirects=False,
            ).status_code
            == 303
        )
        assert shared_photo_file.is_file()
    assert (
        client.post(
            f"/admin/players/{kiran_reg_ids[-1]}/delete",
            data={"csrf_token": csrf},
            follow_redirects=False,
        ).status_code
        == 303
    )
    assert not shared_photo_file.exists()


def test_non_ascii_csrf_and_unicode_digit_phone_rejected(client: TestClient):
    from backend.security import verify_csrf

    assert verify_csrf({"csrf": "ascii-token"}, "\u096f\u00e9") is False

    csrf = _login_and_get_csrf(client)
    bad_form_csrf = client.post(
        "/admin/tabs/create",
        data={"title": "NonAscii", "csrf_token": "caf\u00e9\u096f"},
    )
    assert bad_form_csrf.status_code == 403

    bad_json_csrf = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Notice", "content": "Draft text", "csrf_token": "caf\u00e9\u096f"},
        headers={"Accept": "application/json"},
    )
    assert bad_json_csrf.status_code == 403

    bad_hdr_csrf = client.post(
        "/admin/tabs/ai-enhance",
        json={"title": "Notice", "content": "Draft text"},
        headers={"Accept": "application/json", "x-csrf-token": b"caf\xe9"},
    )
    assert bad_hdr_csrf.status_code == 403

    # Ensure valid CSRF still works after rejected non-ASCII tokens
    ok_tab = client.post(
        "/admin/tabs/create",
        data={"title": "Valid After NonAscii", "csrf_token": csrf},
        follow_redirects=False,
    )
    assert ok_tab.status_code == 303

    unicode_digits = "\u096f\u096e\u096d\u096c\u096b\u096a\u0969\u0968\u0967\u0966"
    fresh_unicode = _register_player(
        client,
        roll_no="23UNI001",
        full_name="Unicode Phone Fresh",
        phone=unicode_digits,
    )
    assert fresh_unicode.status_code == 400

    assert (
        _register_player(
            client,
            event_slug="cricket",
            roll_no="23UNI002",
            full_name="Unicode Phone Existing",
            phone="9876543210",
        ).status_code
        == 201
    )
    existing_unicode = _register_player(
        client,
        event_slug="kabaddi",
        roll_no="23UNI002",
        full_name="Unicode Phone Existing",
        phone=unicode_digits,
        player_spec="Raider (Right/Left)",
    )
    assert existing_unicode.status_code == 400


def test_custom_password_rejects_whitespace_only_and_edge_spaces(client: TestClient):
    from urllib.parse import unquote_plus
    from backend.models import PlayerAccount

    assert (
        _register_player(
            client,
            roll_no="23PWD001",
            full_name="Whitespace Guard",
            phone="9876509101",
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/player/login",
            data={"roll_no": "23PWD001", "password": "9876509101"},
            follow_redirects=False,
        ).status_code
        == 303
    )
    dash_html = client.get("/player/dashboard").text
    p_csrf = re.search(
        r'action="/player/password"[\s\S]*?name="csrf_token"\s+value="([^"]+)"',
        dash_html,
    ).group(1)

    for bad_pw in ("        ", "secret12 ", " secret12"):
        resp = client.post(
            "/player/password",
            data={"current_password": "9876509101", "new_password": bad_pw, "csrf_token": p_csrf},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert "error=" in resp.headers["location"]
        assert "blank or start/end with spaces" in unquote_plus(resp.headers["location"])

    with SessionLocal() as db:
        acc = db.query(PlayerAccount).filter_by(roll_no="23PWD001").one()
        assert acc.password_is_custom is False


def test_rate_limiter_proxy_hops_eviction_ip_login_and_registration(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    from starlette.requests import Request
    from backend.security import SlidingWindowRateLimiter, get_client_ip

    # 1. Right-to-left X-Forwarded-For parsing honors TRUSTED_PROXY_HOPS and ignores leftmost spoofed IP
    req = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/admin/login",
            "headers": [(b"x-forwarded-for", b"1.1.1.1, 2.2.2.2, 3.3.3.3")],
            "client": ("10.0.0.1", 12345),
        }
    )
    monkeypatch.setattr("backend.security.IS_VERCEL", False)
    monkeypatch.setattr("backend.security.TRUST_PROXY_HEADERS", True)
    monkeypatch.setattr("backend.security.TRUSTED_PROXY_HOPS", 1)
    assert get_client_ip(req) == "3.3.3.3"
    monkeypatch.setattr("backend.security.TRUSTED_PROXY_HOPS", 2)
    assert get_client_ip(req) == "2.2.2.2"

    # 2. _evict_if_full preserves actively blocked keys under dummy-key spraying
    limiter = SlidingWindowRateLimiter(max_requests=2, window_seconds=300, max_keys=4)
    assert limiter.check_and_record("victim") is True
    assert limiter.check_and_record("victim") is True
    assert limiter.is_limited("victim") is True
    for i in range(10):
        assert limiter.check_and_record(f"spray-{i}") is True
    assert limiter.is_limited("victim") is True
    assert limiter.check_and_record("victim") is False

    # 3. ip_login_rate_limiter throttles spraying distinct usernames & refunds on valid login
    monkeypatch.setattr("backend.security.TRUSTED_PROXY_HOPS", 1)
    spray_ip = "198.51.100.77"
    for _ in range(58):
        assert ip_login_rate_limiter.check_and_record(spray_ip) is True
    for i in range(2):
        r = client.post(
            "/admin/login",
            data={"username": f"nobody-{i}", "password": "wrong-password"},
            headers={"X-Forwarded-For": spray_ip},
        )
        assert r.status_code == 401
    blocked_spray = client.post(
        "/admin/login",
        data={"username": "nobody-final", "password": "wrong-password"},
        headers={"X-Forwarded-For": spray_ip},
    )
    assert blocked_spray.status_code == 429

    # Valid login refunds one hit via release_one
    refund_ip = "198.51.100.88"
    for _ in range(59):
        assert ip_login_rate_limiter.check_and_record(refund_ip) is True
    valid_login = client.post(
        "/admin/login",
        data={"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
        headers={"X-Forwarded-For": refund_ip},
        follow_redirects=False,
    )
    assert valid_login.status_code == 303
    bad_after_refund = client.post(
        "/admin/login",
        data={"username": "other-user", "password": "wrong-password"},
        headers={"X-Forwarded-For": refund_ip},
    )
    assert bad_after_refund.status_code == 401
    blocked_after_refund = client.post(
        "/admin/login",
        data={"username": "other-user-2", "password": "wrong-password"},
        headers={"X-Forwarded-For": refund_ip},
    )
    assert blocked_after_refund.status_code == 429

    # 4. registration_rate_limiter returns 429 after 20 unauthenticated registrations from one IP
    reg_ip = "203.0.113.55"
    for i in range(20):
        resp = client.post(
            "/player/register/cricket",
            data={
                "gender": "boys",
                "roll_no": f"23RLIM{i:02d}",
                "full_name": "Rate Limit Reg",
                "year": "B.Sc. 2nd Year",
                "department": "B.Sc. (MLT)",
                "phone": "123",  # triggers fast 400 after recording rate-limit hit
                "player_spec": "Right-Hand Batsman",
            },
            headers={"X-Forwarded-For": reg_ip},
        )
        assert resp.status_code == 400
    reg_throttled = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23RLIM99",
            "full_name": "Rate Limit Reg",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "phone": "9876543210",
            "player_spec": "Right-Hand Batsman",
        },
        headers={"X-Forwarded-For": reg_ip},
    )
    assert reg_throttled.status_code == 429


def test_sqlite_foreign_keys_team_delete_clears_match_slots_and_ghost_winners(client: TestClient):
    from sqlalchemy import text
    from backend.models import Match

    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1

    bracket = client.get("/api/events/cricket/bracket?division=boys").json()
    event_id = bracket["event"]["id"]
    r1_1 = next(m for m in bracket["matches"] if m["match_slot"] == "R1_1")
    target_team_id = r1_1["team1_id"]

    with SessionLocal() as db:
        by_slot = {
            m.match_slot: m
            for m in db.query(Match).filter_by(event_id=event_id, division="boys").all()
        }
        by_slot["R1_1"].winner_id = target_team_id
        by_slot["SF_1"].team1_id = target_team_id
        by_slot["SF_1"].winner_id = target_team_id
        by_slot["FINAL"].team1_id = target_team_id
        by_slot["FINAL"].winner_id = target_team_id
        db.commit()

    csrf = _login_and_get_csrf(client)
    del_resp = client.post(
        f"/admin/teams/{target_team_id}/delete",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert del_resp.status_code == 303

    with SessionLocal() as db:
        by_slot = {
            m.match_slot: m
            for m in db.query(Match).filter_by(event_id=event_id, division="boys").all()
        }
        assert by_slot["R1_1"].team1_id is None
        assert by_slot["R1_1"].winner_id is None
        for slot in ("SF_1", "SF_2", "FINAL"):
            assert by_slot[slot].team1_id != target_team_id
            assert by_slot[slot].team2_id != target_team_id
            assert by_slot[slot].winner_id != target_team_id
        assert by_slot["SF_1"].winner_id is None
        assert by_slot["FINAL"].winner_id is None


def test_upload_hardening_gif_animated_webp_and_transparent_png(client: TestClient):
    # 1. GIF bytes disguised as .png rejected with 400
    gif_buf = io.BytesIO()
    Image.new("RGB", (60, 60), color=(255, 0, 0)).save(gif_buf, format="GIF")
    gif_resp = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23IMG001",
            "full_name": "Gif Disguised",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "phone": "9876509201",
            "player_spec": "Right-Hand Batsman",
        },
        files={"photo": ("fake.png", gif_buf.getvalue(), "image/png")},
    )
    assert gif_resp.status_code == 400

    # 2. Animated WebP rejected with 400
    anim_buf = io.BytesIO()
    frame1 = Image.new("RGB", (60, 60), color=(255, 0, 0))
    frame2 = Image.new("RGB", (60, 60), color=(0, 0, 255))
    frame1.save(anim_buf, format="WEBP", save_all=True, append_images=[frame2], duration=100, loop=0)
    anim_resp = client.post(
        "/player/register/cricket",
        data={
            "gender": "boys",
            "roll_no": "23IMG002",
            "full_name": "Anim Webp",
            "year": "B.Sc. 2nd Year",
            "department": "B.Sc. (MLT)",
            "phone": "9876509202",
            "player_spec": "Right-Hand Batsman",
        },
        files={"photo": ("anim.webp", anim_buf.getvalue(), "image/webp")},
    )
    assert anim_resp.status_code == 400

    # 3. Transparent RGBA PNG logo preserves alpha channel when re-encoded to WebP
    rgba = Image.new("RGBA", (120, 120), color=(0, 0, 0, 0))
    for x in range(30, 90):
        for y in range(30, 90):
            rgba.putpixel((x, y), (144, 39, 36, 255))
    png_buf = io.BytesIO()
    rgba.save(png_buf, format="PNG")

    csrf = _login_and_get_csrf(client)
    team = client.get("/api/events/cricket/bracket?division=boys").json()["teams"][0]
    logo_resp = client.post(
        f"/admin/teams/{team['id']}/update",
        data={"name": team["name"], "csrf_token": csrf},
        files={"logo": ("alpha_logo.png", png_buf.getvalue(), "image/png")},
        follow_redirects=False,
    )
    assert logo_resp.status_code == 303
    logo_url = client.get(f"/api/events/cricket/teams/{team['id']}/stats").json()["team"]["logo_url"]
    logo_path = storage_mod.UPLOAD_DIR / logo_url.removeprefix("/uploads/")
    assert logo_path.is_file()
    with Image.open(logo_path) as stored:
        assert stored.format == "WEBP"
        assert "A" in stored.getbands()
        assert stored.convert("RGBA").getpixel((5, 5))[3] == 0
        assert stored.convert("RGBA").getpixel((60, 60))[3] == 255


def test_pdf_and_team_details_oversized_safety(client: TestClient):
    import json
    from backend.models import Event, Team, TeamStat
    from backend.pdf import build_team_stats_pdf

    csrf = _login_and_get_csrf(client)
    team = client.get("/api/events/cricket/bracket?division=boys").json()["teams"][0]
    tid = team["id"]

    # 1. details > 2000 chars is capped cleanly
    cap_resp = client.post(
        f"/admin/teams/{tid}/update",
        data={"name": team["name"], "details": "D" * 3000, "csrf_token": csrf},
        follow_redirects=False,
    )
    assert cap_resp.status_code == 303
    saved_details = client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["details"]
    assert len(saved_details) == 2000

    # 2. extra_json > 8000 chars returns 400
    over_extra = client.post(
        f"/admin/teams/{tid}/update",
        data={"name": team["name"], "extra_json": json.dumps({"k": "x" * 8100}), "csrf_token": csrf},
    )
    assert over_extra.status_code == 400

    # 3. Invalid-type or malformed extra_json degrades cleanly to {}
    for raw_extra in ("[1, 2, 3]", '"plain-str"', "42", "null", "{bad json"):
        resp = client.post(
            f"/admin/teams/{tid}/update",
            data={"name": team["name"], "extra_json": raw_extra, "csrf_token": csrf},
            follow_redirects=False,
        )
        assert resp.status_code == 303
        assert client.get(f"/api/events/cricket/teams/{tid}/stats").json()["team"]["extra"] == {}

    # 4. build_team_stats_pdf handles oversized unbroken details & extra_json without LayoutError
    with SessionLocal() as db:
        db_team = db.get(Team, tid)
        db_event = db.get(Event, db_team.event_id)
        db_team.details = "X" * 10000
        if not db_team.stats:
            db_team.stats = TeamStat(team_id=db_team.id)
        db_team.stats.extra_json = json.dumps({"note": "Y" * 10000})
        db.flush()
        pdf_bytes = build_team_stats_pdf(
            db_event,
            db_team,
            [{"team": db_team, "played": 1, "won": 1, "lost": 0, "points": 2}],
        )
        db.rollback()
    assert pdf_bytes.startswith(b"%PDF-")


def test_error_handlers_bare_303_static_404_and_security_headers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    # 1. Unauthenticated /admin returns bare 303 with empty body
    unauth = client.get("/admin", follow_redirects=False)
    assert unauth.status_code == 303
    assert unauth.headers["location"] == "/admin/login"
    assert unauth.content == b""

    # 2. Missing static asset returns plain text 404
    missing_css = client.get("/static/nonexistent-xyz.css")
    assert missing_css.status_code == 404
    assert "text/plain" in missing_css.headers["content-type"]
    assert missing_css.text == "Not found"

    # 3. Security headers on 500 response
    def _boom(_db):
        raise RuntimeError("boom")

    monkeypatch.setattr("backend.main.compute_finance_summary", _boom)
    with TestClient(app, raise_server_exceptions=False) as err_client:
        resp_500 = err_client.get("/api/finance")
    assert resp_500.status_code == 500
    for header in ("x-content-type-options", "x-frame-options", "content-security-policy"):
        assert header in resp_500.headers

    # 4. Security headers on 503 response when DB initialization fails
    def _db_down():
        raise RuntimeError("db unavailable")

    monkeypatch.setattr("backend.main._db_initialized", False)
    monkeypatch.setattr("backend.main._ensure_db_initialized", _db_down)
    resp_503 = client.get("/")
    assert resp_503.status_code == 503
    for header in ("x-content-type-options", "x-frame-options", "content-security-policy"):
        assert header in resp_503.headers


def test_ai_enhance_malformed_json_and_oversized_body(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    import anyio
    import httpx
    import backend.config as cfg
    from backend.ai_enhance import AIProviderError, enhance_tab_content

    class _MalformedResp:
        def __init__(self, body: dict):
            self.status_code = 200
            self._body = body

        def json(self):
            return self._body

    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "test-gemini")
    monkeypatch.setattr(cfg, "GROQ_API_KEY", "")
    monkeypatch.setattr(cfg, "OPENAI_API_KEY", "")

    async def _gemini_null_candidate(self, url, headers=None, json=None, **kwargs):
        return _MalformedResp({"candidates": [None]})

    monkeypatch.setattr(httpx.AsyncClient, "post", _gemini_null_candidate)
    with pytest.raises(AIProviderError):
        anyio.run(enhance_tab_content, "Notice", "Matches start at 9 AM.")

    monkeypatch.setattr(cfg, "GEMINI_API_KEY", "")
    monkeypatch.setattr(cfg, "GROQ_API_KEY", "test-groq")

    async def _openai_bad_content(self, url, headers=None, json=None, **kwargs):
        return _MalformedResp({"choices": [{"message": {"content": []}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", _openai_bad_content)
    with pytest.raises(AIProviderError):
        anyio.run(enhance_tab_content, "Notice", "Matches start at 9 AM.")

    # Oversized JSON body (>32 KB) to /admin/tabs/ai-enhance returns 413
    csrf = _login_and_get_csrf(client)
    oversized = b'{"csrf_token":"' + csrf.encode("ascii") + b'","content":"' + (b"x" * 33_000) + b'"}'
    resp_413 = client.post(
        "/admin/tabs/ai-enhance",
        content=oversized,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    assert resp_413.status_code == 413


def test_frontend_static_contract_smoke():
    root = Path(__file__).resolve().parent.parent
    modal_html = (root / "frontend" / "templates" / "partials" / "team_stats_modal.html").read_text(encoding="utf-8")
    base_html = (root / "frontend" / "templates" / "base.html").read_text(encoding="utf-8")
    app_js = (root / "frontend" / "static" / "js" / "app.js").read_text(encoding="utf-8")

    assert 'data-team-id="{{ row.team.id }}"' in modal_html
    assert "style.css?v=36" in base_html
    assert "app.js?v=25" in base_html
    assert "MAX_SERVER_SAFE_BYTES = 3_300_000" in app_js



