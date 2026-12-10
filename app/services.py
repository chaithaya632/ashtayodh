import json
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.config import ADMIN_PASSWORD, ADMIN_USERNAME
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
from app.security import generate_random_player_password, hash_password

BRACKET_SLOTS = [
    ("round1", "R1_1"),
    ("round1", "R1_2"),
    ("round1", "R1_3"),
    ("round1", "R1_4"),
    ("semi", "SF_1"),
    ("semi", "SF_2"),
    ("final", "FINAL"),
]

DEFAULT_EVENTS = [
    ("Cricket", "cricket", "Eleveners • Boys & Girls Divisions", "8-team Boys & Girls Eleveners knockout Cricket tournament at the College Playground."),
    ("Kabaddi", "kabaddi", "Seveners • Boys & Girls Divisions", "High-intensity Boys & Girls Seveners Kabaddi knockout tournament."),
    ("Volleyball", "volleyball", "Sixers • Boys Division", "Boys Sixers knockout Volleyball championship on court."),
    ("Badminton", "badminton", "Singles & Doubles • Boys & Girls", "Boys & Girls Singles and Doubles Badminton knockout championship."),
    ("Carroms", "carroms", "Singles & Doubles • Boys & Girls", "Boys & Girls Singles and Doubles Carroms indoor knockout arena."),
    ("Chess", "chess", "Singles • Boys & Girls", "Boys & Girls Singles strategic Chess championship."),
    ("Throwball & Tennikoit", "throwball-tennikoit", "Throwball (Seveners) & Tennikoit (Singles & Doubles) • Girls", "Girls division featuring Throwball Seveners and Tennikoit Singles & Doubles."),
    ("Athletics", "athletics", "Track & Field • Runs, 4×100m Relay, Throws & Jumps", "Boys & Girls: 100m, 200m, 400m, 800m Runs, 4×100m Relay, Discus, Javelin, Shot Put & Long Jump."),
]

EVENT_GENDER_ELIGIBILITY: dict[str, tuple[str, ...]] = {
    "cricket": ("boys", "girls"),
    "kabaddi": ("boys", "girls"),
    "volleyball": ("boys",),
    "badminton": ("boys", "girls"),
    "carroms": ("boys", "girls"),
    "chess": ("boys", "girls"),
    "throwball-tennikoit": ("girls",),
    "athletics": ("boys", "girls"),
}

CIRCULAR_CATALOG_VERSION = "circular-2026-12-v3"


def allowed_divisions_for_event(event_slug: str) -> tuple[str, ...]:
    return EVENT_GENDER_ELIGIBILITY.get(event_slug, ("boys", "girls"))


def event_supports_gender(event_slug: str, gender: str) -> bool:
    clean = (gender or "").strip().lower()
    return clean in allowed_divisions_for_event(event_slug)


def normalize_division(division: str | None, event_slug: str | None = None) -> str:
    clean = (division or "").strip().lower()
    allowed = allowed_divisions_for_event(event_slug) if event_slug else ("boys", "girls")
    if clean in allowed:
        return clean
    return allowed[0]


YEAR_OPTIONS = [
    "B.Sc. 1st Year",
    "B.Sc. 2nd Year",
    "B.Sc. 3rd Year",
    "B.Sc. 4th Year",
    "Diploma 1st Year",
    "Diploma 2nd Year",
]
DEPARTMENT_OPTIONS = [
    "B.Sc. (MLT)",
    "B.Sc. / Diploma Allied & Healthcare",
    "Cardiology / Cathlab",
    "CT Surgery",
    "Anaesthesiology / Nephrology",
    "Ophthalmology / Neurology",
    "Radiology",
    "Anatomy / Physiology / English",
    "Microbiology / Pathology / Biochemistry",
    "SPM / Pharmacology / General Medicine",
    "General Surgery / Paediatrics / OB&GY",
]

EVENT_PLAYER_SPECS: dict[str, dict] = {
    "cricket": {
        "primary_label": "Cricket (Eleveners) Specialization",
        "primary_options": [
            "Right-Hand Batsman",
            "Left-Hand Batsman",
            "Right-Arm Fast/Medium Bowler",
            "Left-Arm Fast/Medium Bowler",
            "Right-Arm Spin Bowler",
            "Left-Arm Spin Bowler",
            "Batting All-Rounder",
            "Bowling All-Rounder",
            "Wicket-Keeper Batsman",
        ],
        "secondary_label": "Preferred Batting / Bowling Slot (Optional)",
        "secondary_placeholder": "e.g. Opening Batsman, Death Overs Bowler",
    },
    "kabaddi": {
        "primary_label": "Kabaddi (Seveners) Position",
        "primary_options": [
            "Raider (Right/Left)",
            "Left Corner Defender",
            "Right Corner Defender",
            "Left Cover Defender",
            "Right Cover Defender",
            "All-Rounder (Raid & Tackle)",
        ],
        "secondary_label": "Key Skill / Strength (Optional)",
        "secondary_placeholder": "e.g. Toe Touch, Ankle Hold, Do-or-Die Raider",
    },
    "volleyball": {
        "primary_label": "Volleyball (Sixers) Position",
        "primary_options": [
            "Setter",
            "Outside Hitter / Spiker",
            "Middle Blocker",
            "Opposite Hitter",
            "Libero",
            "Universal / All-Rounder",
        ],
        "secondary_label": "Serve Style / Reach Note (Optional)",
        "secondary_placeholder": "e.g. Jump Topspin Serve, Back-Row Defense",
    },
    "badminton": {
        "primary_label": "Badminton Category & Style",
        "primary_options": [
            "Singles Specialist",
            "Doubles Specialist",
            "Singles & Doubles All-Rounder",
            "Attacking Power Smasher",
            "Net & Drop Rally Player",
        ],
        "secondary_label": "Doubles Partner / Dominant Hand (Optional)",
        "secondary_placeholder": "e.g. Partner Roll No or Right-Handed",
    },
    "carroms": {
        "primary_label": "Carroms Category & Style",
        "primary_options": [
            "Singles Specialist",
            "Doubles Specialist",
            "Singles & Doubles Player",
            "Break & White-Slam Striker",
            "Defense & Queen Cover Specialist",
        ],
        "secondary_label": "Doubles Partner Name / Roll No (Optional)",
        "secondary_placeholder": "e.g. Partner Roll No for Doubles",
    },
    "chess": {
        "primary_label": "Chess (Singles) Play Style",
        "primary_options": [
            "Tactical Attacking Player",
            "Positional Strategist",
            "Opening Theory Specialist",
            "Endgame Specialist",
            "Rapid & Blitz Specialist",
        ],
        "secondary_label": "Rating / Experience Note (Optional)",
        "secondary_placeholder": "e.g. Inter-college participant, 10+0 Classical",
    },
    "throwball-tennikoit": {
        "primary_label": "Throwball / Tennikoit Category",
        "primary_options": [
            "Throwball (Seveners) — Front Row / Thrower",
            "Throwball (Seveners) — Back Row / Receiver",
            "Throwball (Seveners) — All-Rounder",
            "Tennikoit — Singles Specialist",
            "Tennikoit — Doubles Specialist",
        ],
        "secondary_label": "Doubles Partner / Position Note (Optional)",
        "secondary_placeholder": "e.g. Tennikoit Doubles Partner Roll No",
    },
    "athletics": {
        "primary_label": "Track & Field Event Discipline",
        "primary_options": [
            "100m Run",
            "200m Run",
            "400m Run",
            "800m Run",
            "4×100m Relay",
            "Discus Throw",
            "Javelin Throw",
            "Shot Put",
            "Long Jump",
        ],
        "secondary_label": "Personal Best / Second Event (Optional)",
        "secondary_placeholder": "e.g. Also participating in 4×100m Relay",
    },
}


def get_event_spec_config(event_slug: str) -> dict:
    return EVENT_PLAYER_SPECS.get(
        event_slug,
        {
            "primary_label": "Player Role / Specialization",
            "primary_options": ["Team Player", "Specialist Performer", "All-Rounder", "Reserve / Support"],
            "secondary_label": "Additional Skills (Optional)",
            "secondary_placeholder": "Enter relevant sports or stage specialization",
        },
    )


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(SiteSetting, key)
    return row.value if row else default


def set_setting(db: Session, key: str, value: str) -> None:
    row = db.get(SiteSetting, key)
    if row:
        row.value = value
    else:
        db.add(SiteSetting(key=key, value=value))


def is_finance_public(db: Session) -> bool:
    return get_setting(db, "finance_is_public", "true").lower() == "true"


def ensure_event_bracket_slots(
    db: Session, event_id: int, division: str = "boys"
) -> list[Match]:
    div = normalize_division(division)
    existing = {
        m.match_slot: m
        for m in db.scalars(
            select(Match).where(Match.event_id == event_id, Match.division == div)
        ).all()
    }
    created = False
    for round_name, slot in BRACKET_SLOTS:
        if slot not in existing:
            m = Match(event_id=event_id, division=div, round_name=round_name, match_slot=slot)
            db.add(m)
            existing[slot] = m
            created = True
    if created:
        db.flush()
    order_map = {slot: idx for idx, (_, slot) in enumerate(BRACKET_SLOTS)}
    return sorted(existing.values(), key=lambda m: order_map.get(m.match_slot, 99))


def sync_bracket_advancement(
    db: Session, event_id: int, division: str = "boys"
) -> list[Match]:
    """Propagate Round 1 -> Semi-finals -> Final winners for the chosen division."""
    matches = ensure_event_bracket_slots(db, event_id, division=division)
    by_slot = {m.match_slot: m for m in matches}

    def _valid_winner(match: Match) -> int | None:
        if match.winner_id and match.winner_id in (match.team1_id, match.team2_id):
            return match.winner_id
        match.winner_id = None
        return None

    for slot in ("R1_1", "R1_2", "R1_3", "R1_4"):
        _valid_winner(by_slot[slot])

    sf1 = by_slot["SF_1"]
    sf1.team1_id = by_slot["R1_1"].winner_id
    sf1.team2_id = by_slot["R1_2"].winner_id
    _valid_winner(sf1)

    sf2 = by_slot["SF_2"]
    sf2.team1_id = by_slot["R1_3"].winner_id
    sf2.team2_id = by_slot["R1_4"].winner_id
    _valid_winner(sf2)

    final_match = by_slot["FINAL"]
    final_match.team1_id = sf1.winner_id
    final_match.team2_id = sf2.winner_id
    _valid_winner(final_match)

    db.flush()
    return matches


def compute_finance_summary(db: Session) -> dict:
    entries = db.scalars(select(Expense).order_by(Expense.id.desc())).all()
    total_budget = sum(e.amount for e in entries if e.entry_type == "budget")
    total_spent = sum(e.amount for e in entries if e.entry_type != "budget")
    balance = total_budget - total_spent
    return {
        "total_budget": round(total_budget, 2),
        "total_spent": round(total_spent, 2),
        "balance": round(balance, 2),
        "entries": entries,
    }


def get_semi_final_team_ids_from_matches(matches: list[Match]) -> set[int]:
    ids: set[int] = set()
    for m in matches:
        if m.round_name not in ("semi", "final"):
            continue
        if m.team1_id:
            ids.add(m.team1_id)
        if m.team2_id:
            ids.add(m.team2_id)
        if m.winner_id:
            ids.add(m.winner_id)
    return ids


def get_semi_final_team_ids(
    db: Session, event_id: int, division: str | None = None
) -> set[int]:
    stmt = select(Match).where(
        Match.event_id == event_id, Match.round_name.in_(["semi", "final"])
    )
    if division:
        stmt = stmt.where(Match.division == normalize_division(division))
    matches = db.scalars(stmt).all()
    return get_semi_final_team_ids_from_matches(matches)


_ROLE_PRIORITY = {"captain": 0, "vice_captain": 1, "player": 2}


def sort_team_players(players) -> list[PlayerRegistration]:
    """Return squad members ordered Captain -> Vice-Captain -> Players."""
    if not players:
        return []
    return sorted(
        players,
        key=lambda p: (
            _ROLE_PRIORITY.get(getattr(p, "team_role", "player"), 2),
            (getattr(p, "full_name", "") or "").lower(),
            getattr(p, "id", 0) or 0,
        ),
    )


def compute_top_team_stats_from_teams(teams: list[Team]) -> list[dict]:
    rows = []
    for team in teams:
        st = team.stats
        played = st.played if st else 0
        won = st.won if st else 0
        lost = st.lost if st else 0
        points = st.points if st else 0
        extra = {}
        if st and st.extra_json:
            try:
                extra = json.loads(st.extra_json)
            except json.JSONDecodeError:
                extra = {}
        rows.append(
            {
                "team": team,
                "played": played,
                "won": won,
                "lost": lost,
                "points": points,
                "extra": extra,
                "players": sort_team_players(getattr(team, "players", None)),
            }
        )
    rows.sort(key=lambda r: (-r["points"], -r["won"], r["played"], r["team"].name.lower()))
    return rows


def get_top_team_stats(
    db: Session, event_id: int, division: str | None = None
) -> list[dict]:
    from sqlalchemy.orm import selectinload

    stmt = select(Team).where(Team.event_id == event_id)
    if division:
        stmt = stmt.where(Team.division == normalize_division(division))
    teams = db.scalars(stmt.options(selectinload(Team.stats), selectinload(Team.players))).all()
    return compute_top_team_stats_from_teams(teams)


def _seed_division_bracket(
    db: Session,
    event: Event,
    division: str,
    sample_scores: bool = False,
) -> list[Team]:
    """Seed up to 8 teams + stats + 7 knockout bracket matches for a specific event division."""
    div = normalize_division(division, event.slug)
    existing_teams = db.scalars(
        select(Team).where(Team.event_id == event.id, Team.division == div).order_by(Team.id)
    ).all()
    if existing_teams:
        ensure_event_bracket_slots(db, event.id, division=div)
        return existing_teams

    dept_squads = [
        "MLT Warriors",
        "Cardiology Royals",
        "Radiology Titans",
        "Microbiology Strikers",
        "Cathlab Challengers",
        "Pathology Panthers",
        "Pharmacology Falcons",
        "Healthcare Spartans",
    ]
    div_label = "Boys" if div == "boys" else "Girls"
    ev_teams: list[Team] = []
    for t_idx, base_name in enumerate(dept_squads, start=1):
        team = Team(
            event_id=event.id,
            division=div,
            name=f"{base_name} ({div_label})",
            captain=f"Captain {t_idx} ({div_label})",
            details=f"Official {div_label} squad entry for {event.name} — NRI College Intra Mural Tournament.",
            photos_json="[]",
        )
        db.add(team)
        ev_teams.append(team)
    db.flush()

    stat_rows: list[TeamStat] = []
    for t_idx, team in enumerate(ev_teams, start=1):
        if sample_scores and div == "boys":
            won = 2 if t_idx in (1, 3) else (1 if t_idx in (5, 7) else 0)
            played = 2 if t_idx in (1, 3, 5, 7) else 1
            lost = played - won
            pts = won * 4
            extra = {"Net Run Rate": f"+{(0.45 + won * 0.6):.2f}", "Top Performer": f"Player {t_idx}A"}
        else:
            played, won, lost, pts, extra = 0, 0, 0, 0, {}
        stat_rows.append(
            TeamStat(
                team_id=team.id,
                played=played,
                won=won,
                lost=lost,
                points=pts,
                extra_json=json.dumps(extra),
            )
        )
    db.add_all(stat_rows)

    matches = ensure_event_bracket_slots(db, event.id, division=div)
    slot_map = {m.match_slot: m for m in matches}
    pairings = [("R1_1", 0, 1), ("R1_2", 2, 3), ("R1_3", 4, 5), ("R1_4", 6, 7)]
    for slot, i1, i2 in pairings:
        slot_map[slot].team1_id = ev_teams[i1].id
        slot_map[slot].team2_id = ev_teams[i2].id
        if sample_scores and div == "boys":
            slot_map[slot].winner_id = ev_teams[i1].id
            slot_map[slot].score = "164/4 vs 151/8"
    if sample_scores and div == "boys":
        slot_map["SF_1"].team1_id = ev_teams[0].id
        slot_map["SF_1"].team2_id = ev_teams[2].id
        slot_map["SF_1"].winner_id = ev_teams[0].id
        slot_map["SF_1"].score = "178/5 vs 169/7"
        slot_map["SF_2"].team1_id = ev_teams[4].id
        slot_map["SF_2"].team2_id = ev_teams[6].id
        slot_map["FINAL"].team1_id = ev_teams[0].id
    db.flush()
    return ev_teams


def sync_circular_catalog(db: Session) -> None:
    """Upgrade an existing database cleanly to match the Dec 2026 MLT & Allied Healthcare circular."""
    if get_setting(db, "catalog_version") == CIRCULAR_CATALOG_VERSION:
        return
    if db.bind and not db.bind.dialect.name.startswith("sqlite"):
        db.execute(text("SELECT pg_advisory_xact_lock(80417202)"))
        db.expire_all()
        if get_setting(db, "catalog_version") == CIRCULAR_CATALOG_VERSION:
            return

    setting_updates = {
        "college_name": (
            {"NRI Institute of Technology"},
            "NRI College of Medical Lab Technology",
        ),
        "festival_subtitle": (
            {"NRI College Cultural & Sports Epic • Events & Finance Portal"},
            "Intra Mural Tournament • Chinakakani, Guntur Dist. (A.P.)",
        ),
        "footer_address": (
            {"NRI College Campus, Agiripalli / Vijayawada Road, AP"},
            "NRI College of Medical Lab Technology, Chinakakani, Guntur Dist., A.P.",
        ),
    }
    for key, (old_defaults, new_val) in setting_updates.items():
        row = db.get(SiteSetting, key)
        if not row:
            db.add(SiteSetting(key=key, value=new_val))
        elif row.value in old_defaults:
            row.value = new_val

    sched_tab = db.scalars(select(Tab).where(Tab.slug == "schedule")).first()
    if sched_tab and "Main Amphitheatre" in sched_tab.content:
        sched_tab.content = (
            "Entries Close: 21-12-2026 at 5:00 PM (Para Medical Office / Online Portal)\n"
            "Fixtures Announced: 24-12-2026 at 5:00 PM (Dept. of Physical Education & Portal)\n"
            "Tournament Dates: 26-12-2026 to 30-12-2026 from 8:30 AM onwards (College Playground)\n"
            "Track & Field Entries: Taken directly at the time of competitions."
        )

    rules_tab = db.scalars(select(Tab).where(Tab.slug == "rules-honor")).first()
    if rules_tab and "Faculty & Student Organizing Council" in rules_tab.content:
        rules_tab.content = (
            "1. Open to all B.Sc. (MLT) and B.Sc. & Diploma Allied & Healthcare students (Boys & Girls divisions).\n"
            "2. Submit registrations on or before 21-12-2026 with clear player photo and valid college Roll Number.\n"
            "3. Boys Games: Cricket (11s), Kabaddi (7s), Volleyball (6s), Badminton (S&D), Carroms (S&D), Chess (Singles), Track & Field.\n"
            "4. Girls Games: Cricket (11s), Kabaddi (7s), Throwball (7s), Tennikoit (S&D), Badminton (S&D), Carroms (S&D), Chess (Singles), Track & Field.\n"
            "5. Physical Director & Umpire decisions are final."
        )

    # Remap legacy non-circular slugs onto the 8 circular events while preserving existing Cricket/Kabaddi/etc.
    slug_remaps = {
        "chaturanga-chess": "chess",
        "nritya-classical-dance": "carroms",
        "rana-gatha-theatre": "throwball-tennikoit",
    }
    all_events = db.scalars(select(Event).order_by(Event.display_order, Event.id)).all()
    by_slug = {ev.slug: ev for ev in all_events}
    for old_slug, new_slug in slug_remaps.items():
        if old_slug in by_slug and new_slug not in by_slug:
            ev = by_slug.pop(old_slug)
            ev.slug = new_slug
            by_slug[new_slug] = ev

    db.flush()
    for order, (name, slug, subtitle, desc) in enumerate(DEFAULT_EVENTS, start=1):
        ev = by_slug.get(slug)
        if not ev:
            ev = Event(
                name=name,
                slug=slug,
                subtitle=subtitle,
                description=desc,
                display_order=order,
            )
            db.add(ev)
            db.flush()
            by_slug[slug] = ev
        else:
            ev.name = name
            ev.subtitle = subtitle
            ev.description = desc
            ev.display_order = order

    db.flush()

    # Ensure single-gender Throwball & Tennikoit teams/matches sit cleanly under Girls division
    tt_ev = by_slug.get("throwball-tennikoit")
    if tt_ev:
        for tm in db.scalars(select(Team).where(Team.event_id == tt_ev.id)).all():
            tm.division = "girls"
            if tm.name.startswith("Rana-Gatha"):
                tm.name = tm.name.replace("Rana-Gatha", "Throwball & Tennikoit")
            tm.details = "Official Girls division squad for Throwball (Seveners) & Tennikoit (Singles & Doubles)."
        for m in db.scalars(select(Match).where(Match.event_id == tt_ev.id)).all():
            m.division = "girls"

    carroms_ev = by_slug.get("carroms")
    if carroms_ev:
        for tm in db.scalars(select(Team).where(Team.event_id == carroms_ev.id)).all():
            if tm.name.startswith("Nritya"):
                tm.name = tm.name.replace("Nritya", "Carroms")
                tm.details = "Official squad entry for Carroms (Singles & Doubles)."

    # Seed any missing Boys/Girls divisions across all 8 circular events
    for _, slug, _, _ in DEFAULT_EVENTS:
        ev = by_slug[slug]
        for div in allowed_divisions_for_event(slug):
            _seed_division_bracket(db, ev, div, sample_scores=(slug == "cricket"))

    # Update untouched Slide 1 caption to include 2023 AHS & MLS credit
    s1 = db.scalars(select(Slide).where(Slide.display_order == 1)).first()
    if s1 and s1.caption in (
        "Eight Arenas of Valor, Culture & Heritage at NRI College",
        "NRI College of Medical Lab Technology & Allied Healthcare (Boys & Girls)",
    ):
        s1.caption = "Event by 2023 AHS & MLS at NRI College of Medical Lab Technology • Chinakakani, Guntur Dist. (A.P.)"

    set_setting(db, "catalog_version", CIRCULAR_CATALOG_VERSION)
    db.commit()


def seed_initial_data(db: Session) -> None:
    """Idempotent seed for initial admin, settings, fixed tabs, slides, finance, and 8 events."""
    if not db.scalars(select(AdminUser)).first():
        db.add(
            AdminUser(
                username=ADMIN_USERNAME,
                password_hash=hash_password(ADMIN_PASSWORD),
            )
        )

    default_settings = {
        "finance_is_public": "true",
        "college_name": "NRI College of Medical Lab Technology",
        "festival_title": "ASHTAYODH",
        "festival_subtitle": "Intra Mural Tournament • Chinakakani, Guntur Dist. (A.P.)",
        "footer_address": "NRI College of Medical Lab Technology, Chinakakani, Guntur Dist., A.P.",
        "footer_phone": "+91 866 246 9666",
        "footer_email": "ashtayodh@nri-events.edu.in",
    }
    for k, v in default_settings.items():
        if not db.get(SiteSetting, k):
            db.add(SiteSetting(key=k, value=v))

    if not db.scalars(select(Tab)).first():
        db.add_all(
            [
                Tab(
                    title="Finance",
                    slug="finance",
                    display_order=1,
                    is_fixed=True,
                    is_public=True,
                    content="Festival budget allocation and transparent expenditure ledger.",
                ),
                Tab(
                    title="Events",
                    slug="events",
                    display_order=2,
                    is_fixed=True,
                    is_public=True,
                    content="Eight flagship arenas of ASHTAYODH featuring knockout brackets and team stats.",
                ),
                Tab(
                    title="Schedule",
                    slug="schedule",
                    display_order=3,
                    is_fixed=False,
                    is_public=True,
                    content="Entries Close: 21-12-2026 at 5:00 PM (Para Medical Office / Online Portal)\nFixtures Announced: 24-12-2026 at 5:00 PM (Dept. of Physical Education & Portal)\nTournament Dates: 26-12-2026 to 30-12-2026 from 8:30 AM onwards (College Playground)\nTrack & Field Entries: Taken directly at the time of competitions.",
                ),
                Tab(
                    title="Rules & Honor",
                    slug="rules-honor",
                    display_order=4,
                    is_fixed=False,
                    is_public=True,
                    content="1. Open to all B.Sc. (MLT) and B.Sc. & Diploma Allied & Healthcare students (Boys & Girls divisions).\n2. Submit registrations on or before 21-12-2026 with clear player photo and valid college Roll Number.\n3. Boys Games: Cricket (11s), Kabaddi (7s), Volleyball (6s), Badminton (S&D), Carroms (S&D), Chess (Singles), Track & Field.\n4. Girls Games: Cricket (11s), Kabaddi (7s), Throwball (7s), Tennikoit (S&D), Badminton (S&D), Carroms (S&D), Chess (Singles), Track & Field.\n5. Physical Director & Umpire decisions are final.",
                ),
            ]
        )

    if not db.scalars(select(Slide)).first():
        seed_slides = [
            ("ASHTAYODH 2026 — Intra Mural Tournament", "Event by 2023 AHS & MLS at NRI College of Medical Lab Technology • Chinakakani, Guntur Dist. (A.P.)", "/static/images/slide-1.jpg"),
            ("Cricket & Kabaddi Championship", "Eleveners Cricket & Seveners Kabaddi Boys & Girls Arenas", "/static/images/slide-2.jpg"),
            ("Girls Throwball & Tennikoit", "Dedicated Girls Arenas: Throwball Seveners & Tennikoit Singles/Doubles", "/static/images/slide-3.jpg"),
            ("Chess, Carroms & Badminton", "Singles & Doubles Tactical & Indoor Championship Arenas", "/static/images/slide-4.jpg"),
            ("Volleyball Sixers & Athletics", "Track Runs (100m–800m), 4×100m Relay, Discus, Javelin, Shot Put & Long Jump", "/static/images/slide-5.jpg"),
            ("Fixtures, Team Logos & Live Stats", "26-12-2026 to 30-12-2026 • Fixtures Released 24-12-2026", "/static/images/slide-6.jpg"),
        ]
        for idx, (title, caption, path) in enumerate(seed_slides, start=1):
            db.add(Slide(title=title, caption=caption, image_path=path, display_order=idx, active=True))
    else:
        # Upgrade starter SVG placeholders to generated museum paintings if still using starter SVGs
        for idx in range(1, 7):
            old_svg = f"/static/images/slide-{idx}.svg"
            for row in db.scalars(select(Slide).where(Slide.image_path == old_svg)).all():
                row.image_path = f"/static/images/slide-{idx}.jpg"

    if not db.scalars(select(Expense)).first():
        db.add_all(
            [
                Expense(title="College Management Festival Grant", entry_type="budget", amount=500000.0, note="Main sanctioned budget for ASHTAYODH", expense_date="2026-12-01"),
                Expense(title="Alumni Cultural Sponsorship", entry_type="budget", amount=150000.0, note="Contribution towards stage & awards", expense_date="2026-12-03"),
                Expense(title="Main Arena Stage, Lighting & Sound", entry_type="expense", amount=145000.0, note="Cultural epic backdrop & audio rig", expense_date="2026-12-05"),
                Expense(title="Cricket Ground Turf & Match Kits", entry_type="expense", amount=62000.0, note="Balls, stumps, scoreboard & refreshments", expense_date="2026-12-06"),
                Expense(title="Trophies, Medals & Certificates", entry_type="expense", amount=48500.0, note="Gold-finish shields for 8 events", expense_date="2026-12-07"),
            ]
        )

    if not db.scalars(select(Event)).first():
        for order, (name, slug, subtitle, desc) in enumerate(DEFAULT_EVENTS, start=1):
            ev = Event(
                name=name,
                slug=slug,
                subtitle=subtitle,
                description=desc,
                display_order=order,
            )
            db.add(ev)
            db.flush()
            for div in allowed_divisions_for_event(slug):
                _seed_division_bracket(db, ev, div, sample_scores=(order == 1))
        set_setting(db, "catalog_version", CIRCULAR_CATALOG_VERSION)

    db.commit()


APP_PUBLIC_TABLES: tuple[str, ...] = (
    "admins",
    "events",
    "expenses",
    "matches",
    "player_accounts",
    "player_registrations",
    "site_settings",
    "slides",
    "tabs",
    "team_stats",
    "teams",
)


def enable_rls_on_tables(db_engine: Engine, table_names: list[str] | tuple[str, ...]) -> None:
    """Enable PostgreSQL RLS one table per autocommit statement to prevent multi-table DDL deadlocks."""
    if db_engine.url.drivername.startswith("sqlite") or not table_names:
        return
    allowed = set(APP_PUBLIC_TABLES)
    for tbl in sorted(set(table_names)):
        if tbl not in allowed:
            continue
        try:
            with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(text("SET lock_timeout = '2000'"))
                conn.execute(text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY"))
        except Exception:
            # Another worker holds a concurrent lock or RLS already toggled; safe to skip until next check
            pass


def ensure_schema_columns(db_engine: Engine) -> None:
    """Safely add new columns and enable PostgreSQL RLS on Supabase public tables."""
    inspector = inspect(db_engine)
    tables = set(inspector.get_table_names())
    is_sqlite = db_engine.url.drivername.startswith("sqlite")

    def _add_col_if_missing(table: str, existing_cols: set[str], col: str, ddl: str) -> None:
        if col in existing_cols:
            return
        with db_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            if not is_sqlite:
                conn.execute(text("SET lock_timeout = '2000'"))
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))

    if "teams" in tables:
        team_cols = {c["name"] for c in inspector.get_columns("teams")}
        _add_col_if_missing("teams", team_cols, "vice_captain", "vice_captain VARCHAR(100) NOT NULL DEFAULT ''")
        _add_col_if_missing("teams", team_cols, "division", "division VARCHAR(16) NOT NULL DEFAULT 'boys'")
        _add_col_if_missing("teams", team_cols, "logo_url", "logo_url VARCHAR(500) NOT NULL DEFAULT ''")
    if "matches" in tables:
        match_cols = {c["name"] for c in inspector.get_columns("matches")}
        _add_col_if_missing("matches", match_cols, "division", "division VARCHAR(16) NOT NULL DEFAULT 'boys'")
    if "player_accounts" in tables:
        acc_cols = {c["name"] for c in inspector.get_columns("player_accounts")}
        _add_col_if_missing("player_accounts", acc_cols, "gender", "gender VARCHAR(16) NOT NULL DEFAULT 'boys'")
    if "player_registrations" in tables:
        reg_cols = {c["name"] for c in inspector.get_columns("player_registrations")}
        _add_col_if_missing("player_registrations", reg_cols, "photo_url", "photo_url VARCHAR(500) NOT NULL DEFAULT ''")
        _add_col_if_missing("player_registrations", reg_cols, "gender", "gender VARCHAR(16) NOT NULL DEFAULT 'boys'")
    enable_rls_on_tables(db_engine, [tbl for tbl in APP_PUBLIC_TABLES if tbl in tables])


def ensure_player_password(account: PlayerAccount, force_regenerate: bool = False) -> str | None:
    """Issue a system-generated random password once a player joins a team (or when admin resets)."""
    if not force_regenerate and account.password_hash:
        return None
    raw_password = generate_random_player_password()
    account.password_hash = hash_password(raw_password)
    account.issued_password = raw_password
    account.password_is_custom = False
    return raw_password


def set_player_team_role(
    db: Session,
    reg: PlayerRegistration,
    team: Team | None,
    desired_role: str = "player",
) -> str | None:
    """Assign a registered player to a team, enforce unique Captain/Vice-Captain, and issue password."""
    old_team = reg.team
    role = desired_role if desired_role in ("player", "captain", "vice_captain") else "player"

    if team is None:
        reg.team_id = None
        reg.team_role = "player"
        db.flush()
        if old_team:
            sync_team_leadership(db, old_team)
        return None

    if role in ("captain", "vice_captain"):
        existing_peers = db.scalars(
            select(PlayerRegistration).where(
                PlayerRegistration.team_id == team.id,
                PlayerRegistration.team_role == role,
                PlayerRegistration.id != reg.id,
            )
        ).all()
        for peer in existing_peers:
            peer.team_role = "player"

    reg.team_id = team.id
    reg.team_role = role
    issued_now = ensure_player_password(reg.account, force_regenerate=False)
    db.flush()
    if old_team and old_team.id != team.id:
        sync_team_leadership(db, old_team)
    sync_team_leadership(db, team)
    return issued_now


def sync_team_leadership(db: Session, team: Team) -> None:
    """Sync team.captain & team.vice_captain from assigned squad roles if present."""
    squad = db.scalars(
        select(PlayerRegistration).where(PlayerRegistration.team_id == team.id)
    ).all()
    cap = next((p for p in squad if p.team_role == "captain"), None)
    vcap = next((p for p in squad if p.team_role == "vice_captain"), None)
    if cap:
        team.captain = f"{cap.full_name} ({cap.roll_no})"
    elif squad and any(f"({p.roll_no})" in team.captain for p in squad):
        team.captain = ""
    if vcap:
        team.vice_captain = f"{vcap.full_name} ({vcap.roll_no})"
    else:
        team.vice_captain = ""
    db.flush()
