import json
import logging
import math
import re
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session, selectinload

_logger = logging.getLogger(__name__)

from backend.config import ADMIN_PASSWORD, ADMIN_USERNAME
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
from backend.security import generate_random_player_password, hash_password, normalize_phone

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

BRACKET_DIVISIONS_BY_EVENT: dict[str, tuple[str, ...]] = {
    "cricket": ("boys", "girls"),
    "kabaddi": ("boys", "girls"),
    "volleyball": ("boys",),
    "badminton": ("boys_singles", "boys_doubles", "girls_singles", "girls_doubles"),
    "carroms": ("boys_singles", "boys_doubles", "girls"),
    "chess": ("boys", "girls"),
    "throwball-tennikoit": ("girls_throwball", "girls_tenn_sgl", "girls_tenn_dbl"),
    "athletics": ("boys", "girls"),
}

DIVISION_LABELS: dict[str, str] = {
    "boys": "Boys",
    "girls": "Girls",
    "boys_singles": "Boys Singles",
    "boys_doubles": "Boys Doubles",
    "girls_singles": "Girls Singles",
    "girls_doubles": "Girls Doubles",
    "girls_throwball": "Girls Throwball",
    "girls_tenn_sgl": "Tennikoit Singles",
    "girls_tenn_dbl": "Tennikoit Doubles",
}

DEFAULT_BATCH_SQUADS: tuple[str, ...] = (
    "2K22 MLT",
    "2K23 MLT",
    "2K24 MLT",
    "2K25 MLT",
    "2K23 AHS",
    "2K24 AHS",
    "2K25 AHS",
    "Diploma",
)

# Official Knockout Fixtures & Quarter-Final Pairings (10/12/26 Boys & Girls Schedule PDFs)
OFFICIAL_BRACKETS: dict[tuple[str, str], tuple[tuple[str, str, str], ...]] = {
    # Boys Schedule PDF (8 brackets)
    ("cricket", "boys"): (
        ("R1_1", "2K24 AHS", "Diploma"),
        ("R1_2", "2K23 AHS", "2K25 AHS"),
        ("R1_3", "2K25 MLT", "2K24 MLT"),
        ("R1_4", "2K23 MLT", "2K22 MLT"),
    ),
    ("volleyball", "boys"): (
        ("R1_1", "2K24 AHS", "2K24 MLT"),
        ("R1_2", "Diploma", "2K25 MLT"),
        ("R1_3", "2K25 AHS", "2K23 MLT"),
        ("R1_4", "2K22 MLT", "2K23 AHS"),
    ),
    ("kabaddi", "boys"): (
        ("R1_1", "2K23 AHS", "2K25 AHS"),
        ("R1_2", "Diploma", "2K23 MLT"),
        ("R1_3", "2K24 MLT", "2K25 MLT"),
        ("R1_4", "2K24 AHS", "2K22 MLT"),
    ),
    ("carroms", "boys_singles"): (
        ("R1_1", "2K23 AHS", "2K24 AHS"),
        ("R1_2", "2K25 AHS", "2K25 MLT"),
        ("R1_3", "2K22 MLT", "2K23 MLT"),
        ("R1_4", "Diploma", "2K24 MLT"),
    ),
    ("carroms", "boys_doubles"): (
        ("R1_1", "2K24 MLT", "2K24 AHS"),
        ("R1_2", "2K25 MLT", "2K23 AHS"),
        ("R1_3", "2K22 MLT", "2K25 AHS"),
        ("R1_4", "Diploma", "2K23 MLT"),
    ),
    ("chess", "boys"): (
        ("R1_1", "2K22 MLT", "2K24 AHS"),
        ("R1_2", "2K24 MLT", "Diploma"),
        ("R1_3", "2K23 AHS", "2K23 MLT"),
        ("R1_4", "2K25 MLT", "2K25 AHS"),
    ),
    ("badminton", "boys_singles"): (
        ("R1_1", "2K23 MLT", "2K25 AHS"),
        ("R1_2", "Diploma", "2K24 AHS"),
        ("R1_3", "2K24 MLT", "2K25 MLT"),
        ("R1_4", "2K23 AHS", "2K22 MLT"),
    ),
    ("badminton", "boys_doubles"): (
        ("R1_1", "2K23 AHS", "Diploma"),
        ("R1_2", "2K22 MLT", "2K25 AHS"),
        ("R1_3", "2K25 MLT", "2K23 MLT"),
        ("R1_4", "2K24 MLT", "2K24 AHS"),
    ),
    # Girls Schedule PDF (8 brackets; Girls Badminton Singles Slot #8 corrected to 2K24 AHS)
    ("cricket", "girls"): (
        ("R1_1", "2K24 MLT", "2K23 MLT"),
        ("R1_2", "2K22 MLT", "Diploma"),
        ("R1_3", "2K25 MLT", "2K25 AHS"),
        ("R1_4", "2K24 AHS", "2K23 AHS"),
    ),
    ("kabaddi", "girls"): (
        ("R1_1", "2K23 AHS", "2K25 MLT"),
        ("R1_2", "2K23 MLT", "2K22 MLT"),
        ("R1_3", "Diploma", "2K25 AHS"),
        ("R1_4", "2K24 MLT", "2K24 AHS"),
    ),
    ("badminton", "girls_singles"): (
        ("R1_1", "2K22 MLT", "2K25 MLT"),
        ("R1_2", "2K24 MLT", "Diploma"),
        ("R1_3", "2K23 AHS", "2K25 AHS"),
        ("R1_4", "2K23 MLT", "2K24 AHS"),
    ),
    ("badminton", "girls_doubles"): (
        ("R1_1", "2K24 AHS", "Diploma"),
        ("R1_2", "2K23 MLT", "2K24 MLT"),
        ("R1_3", "2K23 AHS", "2K25 MLT"),
        ("R1_4", "2K25 AHS", "2K22 MLT"),
    ),
    ("throwball-tennikoit", "girls_throwball"): (
        ("R1_1", "2K23 MLT", "2K22 MLT"),
        ("R1_2", "2K24 MLT", "2K25 MLT"),
        ("R1_3", "Diploma", "2K24 AHS"),
        ("R1_4", "2K25 AHS", "2K23 AHS"),
    ),
    ("throwball-tennikoit", "girls_tenn_sgl"): (
        ("R1_1", "2K22 MLT", "2K23 MLT"),
        ("R1_2", "2K24 MLT", "2K24 AHS"),
        ("R1_3", "Diploma", "2K25 MLT"),
        ("R1_4", "2K25 AHS", "2K23 AHS"),
    ),
    ("throwball-tennikoit", "girls_tenn_dbl"): (
        ("R1_1", "2K24 AHS", "2K25 AHS"),
        ("R1_2", "2K23 MLT", "2K24 MLT"),
        ("R1_3", "2K25 MLT", "Diploma"),
        ("R1_4", "2K22 MLT", "2K23 AHS"),
    ),
    ("chess", "girls"): (
        ("R1_1", "2K24 AHS", "2K23 MLT"),
        ("R1_2", "2K25 MLT", "2K22 MLT"),
        ("R1_3", "Diploma", "2K25 AHS"),
        ("R1_4", "2K24 MLT", "2K23 AHS"),
    ),
}

CIRCULAR_CATALOG_VERSION = "audit-fixes-2026-12-19-v11"

DEFAULT_TICKER_SETTINGS: dict[str, str] = {
    "ticker_badge_1": "LIVE",
    "ticker_text_1": (
        "Hover over Events in the menu bar and point at Cricket (or any event) "
        "to inspect its Transparent Tree Graph & Team Stats directly."
    ),
    "ticker_badge_2": "ASHTA ARENAS",
    "ticker_text_2": (
        "Click any of the 8 teams directly on the tree graph to view captain details, "
        "photos, rankings & downloadable PDF reports in place."
    ),
}


def allowed_divisions_for_event(event_slug: str) -> tuple[str, ...]:
    """Gender eligibility ('boys' / 'girls') used by Player Registration."""
    return EVENT_GENDER_ELIGIBILITY.get(event_slug, ("boys", "girls"))


def allowed_bracket_divisions_for_event(event_slug: str) -> tuple[str, ...]:
    """Bracket sub-divisions (including Singles/Doubles/Throwball/Tennikoit)."""
    return BRACKET_DIVISIONS_BY_EVENT.get(event_slug, ("boys", "girls"))


def division_gender(division: str | None) -> str:
    clean = (division or "").strip().lower()
    return "girls" if clean.startswith("girls") else "boys"


def division_label(division: str | None) -> str:
    clean = (division or "boys").strip().lower()
    return DIVISION_LABELS.get(clean, clean.replace("_", " ").title())


def event_supports_gender(event_slug: str, gender: str) -> bool:
    clean = (gender or "").strip().lower()
    return clean in allowed_divisions_for_event(event_slug)


def normalize_division(division: str | None, event_slug: str | None = None) -> str:
    clean = (division or "").strip().lower()
    allowed = allowed_divisions_for_event(event_slug) if event_slug else ("boys", "girls")
    if clean in allowed:
        return clean
    return allowed[0]


def normalize_bracket_division(division: str | None, event_slug: str | None = None) -> str:
    clean = (division or "").strip().lower()
    if event_slug:
        allowed = allowed_bracket_divisions_for_event(event_slug)
        if clean in allowed:
            return clean
        if clean in ("boys", "girls"):
            first_match = next((d for d in allowed if division_gender(d) == clean), None)
            if first_match:
                return first_match
        return allowed[0]
    if clean in DIVISION_LABELS:
        return clean
    return "boys"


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
    "BSC-ANAESTHESIA",
    "BSC-CARDIOLOGY",
    "BSC-PERFUSION",
    "BSC-NEUROLOGY",
    "BSC-OPTHALMOLOGY",
    "BSC-NEPHROLOGY",
    "BSC-IMAGINE",
    "Diploma Allied & Healthcare",
]

MAX_EVENTS_PER_PLAYER = 8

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
            "All-Rounder",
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
            "Singles & Doubles All-Rounder",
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
            "All-Rounder / Balanced Player",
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
            "Tennikoit — Singles & Doubles All-Rounder",
            "Throwball & Tennikoit — All-Rounder",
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
    div = normalize_bracket_division(division)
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

    def _assign_slot_teams(match: Match, t1_id: int | None, t2_id: int | None) -> None:
        if match.team1_id != t1_id or match.team2_id != t2_id:
            match.team1_id = t1_id
            match.team2_id = t2_id
            match.score = ""

    for slot in ("R1_1", "R1_2", "R1_3", "R1_4"):
        _valid_winner(by_slot[slot])

    sf1 = by_slot["SF_1"]
    _assign_slot_teams(sf1, by_slot["R1_1"].winner_id, by_slot["R1_2"].winner_id)
    _valid_winner(sf1)

    sf2 = by_slot["SF_2"]
    _assign_slot_teams(sf2, by_slot["R1_3"].winner_id, by_slot["R1_4"].winner_id)
    _valid_winner(sf2)

    final_match = by_slot["FINAL"]
    _assign_slot_teams(final_match, sf1.winner_id, sf2.winner_id)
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


def set_total_budget(db: Session, new_total: float) -> float:
    """Update budget entries so total sanctioned budget equals new_total."""
    if not math.isfinite(new_total) or new_total < 0 or new_total > 1_000_000_000_000:
        raise ValueError("Total budget must be a non-negative finite number up to 1,000,000,000,000.")
    target = round(float(new_total), 2)
    budget_entries = db.scalars(
        select(Expense)
        .where(Expense.entry_type == "budget")
        .order_by(Expense.id.asc())
    ).all()
    if not budget_entries:
        db.add(
            Expense(
                title="Total Sanctioned Festival Budget",
                entry_type="budget",
                amount=target,
                note="Set directly by Admin",
                expense_date="",
            )
        )
    elif len(budget_entries) == 1:
        budget_entries[0].amount = target
    else:
        other_sum = round(sum(e.amount for e in budget_entries[1:]), 2)
        if target >= other_sum:
            budget_entries[0].amount = round(target - other_sum, 2)
        else:
            budget_entries[0].title = "Total Sanctioned Festival Budget"
            budget_entries[0].amount = target
            budget_entries[0].note = "Updated directly by Admin"
            for extra_entry in budget_entries[1:]:
                db.delete(extra_entry)
    db.flush()
    return target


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
        stmt = stmt.where(Match.division == normalize_bracket_division(division))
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
        stmt = stmt.where(Team.division == normalize_bracket_division(division))
    teams = db.scalars(stmt.options(selectinload(Team.stats), selectinload(Team.players))).all()
    return compute_top_team_stats_from_teams(teams)


def _official_team_names_and_pairs(event_slug: str, div: str):
    pairings = OFFICIAL_BRACKETS.get((event_slug, div))
    if pairings:
        names = [team_name for _, t1, t2 in pairings for team_name in (t1, t2)]
        return names, pairings
    fallback_pairings = (
        ("R1_1", DEFAULT_BATCH_SQUADS[0], DEFAULT_BATCH_SQUADS[1]),
        ("R1_2", DEFAULT_BATCH_SQUADS[2], DEFAULT_BATCH_SQUADS[3]),
        ("R1_3", DEFAULT_BATCH_SQUADS[4], DEFAULT_BATCH_SQUADS[5]),
        ("R1_4", DEFAULT_BATCH_SQUADS[6], DEFAULT_BATCH_SQUADS[7]),
    )
    return list(DEFAULT_BATCH_SQUADS), fallback_pairings


def _seed_division_bracket(
    db: Session,
    event: Event,
    division: str,
    sample_scores: bool = False,
) -> list[Team]:
    """Seed 8 official batch teams + empty stats + 7 knockout bracket matches for a division."""
    div = normalize_bracket_division(division, event.slug)
    existing_teams = db.scalars(
        select(Team).where(Team.event_id == event.id, Team.division == div).order_by(Team.id)
    ).all()
    if existing_teams:
        ensure_event_bracket_slots(db, event.id, division=div)
        return existing_teams

    ordered_names, pairings = _official_team_names_and_pairs(event.slug, div)
    div_name = division_label(div)
    ev_teams: list[Team] = []
    by_name: dict[str, Team] = {}
    for batch_name in ordered_names:
        team = Team(
            event_id=event.id,
            division=div,
            name=batch_name,
            captain="",
            vice_captain="",
            details=f"Official {div_name} batch squad — {batch_name} ({event.name}).",
            photos_json="[]",
        )
        db.add(team)
        ev_teams.append(team)
        by_name[batch_name] = team
    db.flush()

    db.add_all(
        [
            TeamStat(
                team_id=team.id,
                played=0,
                won=0,
                lost=0,
                points=0,
                extra_json="{}",
            )
            for team in ev_teams
        ]
    )

    matches = ensure_event_bracket_slots(db, event.id, division=div)
    slot_map = {m.match_slot: m for m in matches}
    for slot, t1_name, t2_name in pairings:
        slot_map[slot].team1_id = by_name[t1_name].id
        slot_map[slot].team2_id = by_name[t2_name].id
    db.flush()
    return ev_teams


def _apply_official_bracket_migration(db: Session, event: Event, division: str) -> None:
    """Safely upgrade seeded placeholder teams & Round 1 pairs to official schedule PDFs."""
    from sqlalchemy.orm import selectinload

    div = normalize_bracket_division(division, event.slug)
    existing_teams = db.scalars(
        select(Team)
        .where(Team.event_id == event.id, Team.division == div)
        .options(selectinload(Team.stats), selectinload(Team.players))
        .order_by(Team.id)
    ).all()
    if not existing_teams:
        _seed_division_bracket(db, event, div)
        return

    ordered_names, pairings = _official_team_names_and_pairs(event.slug, div)
    div_name = division_label(div)
    by_name: dict[str, Team] = {tm.name: tm for tm in existing_teams if tm.name in ordered_names}
    reusable_placeholders = [
        tm
        for tm in existing_teams
        if tm.name not in ordered_names and not tm.players and not tm.logo_url
    ]

    for batch_name in ordered_names:
        if batch_name in by_name:
            continue
        if reusable_placeholders:
            tm = reusable_placeholders.pop(0)
            tm.name = batch_name
            if tm.captain.startswith("Captain "):
                tm.captain = ""
            if tm.vice_captain.startswith("Vice-Captain "):
                tm.vice_captain = ""
            tm.details = f"Official {div_name} batch squad — {batch_name} ({event.name})."
            if tm.stats:
                try:
                    extra = json.loads(tm.stats.extra_json or "{}")
                except json.JSONDecodeError:
                    extra = {}
                if (
                    isinstance(extra, dict)
                    and (
                        str(extra.get("Top Performer", "")).startswith("Player ")
                        or str(extra.get("Top Scorer", "")).startswith("Player ")
                        or (not tm.players and tm.stats.played <= 2 and tm.stats.won <= 2)
                    )
                ):
                    tm.stats.played = 0
                    tm.stats.won = 0
                    tm.stats.lost = 0
                    tm.stats.points = 0
                    tm.stats.extra_json = "{}"
            by_name[batch_name] = tm
        else:
            tm = Team(
                event_id=event.id,
                division=div,
                name=batch_name,
                captain="",
                vice_captain="",
                details=f"Official {div_name} batch squad — {batch_name} ({event.name}).",
                photos_json="[]",
            )
            db.add(tm)
            db.flush()
            db.add(TeamStat(team_id=tm.id, played=0, won=0, lost=0, points=0, extra_json="{}"))
            by_name[batch_name] = tm

    db.flush()
    matches = ensure_event_bracket_slots(db, event.id, division=div)
    slot_map = {m.match_slot: m for m in matches}
    demo_scores = {"", "164/4 vs 151/8", "178/5 vs 169/7"}
    has_custom_scores = any((m.score or "").strip() not in demo_scores for m in matches)
    if not has_custom_scores and all(m.team1_id is None or not any(tm.players for tm in existing_teams) for m in matches):
        for slot, t1_name, t2_name in pairings:
            slot_map[slot].team1_id = by_name[t1_name].id
            slot_map[slot].team2_id = by_name[t2_name].id
            slot_map[slot].score = ""
            slot_map[slot].winner_id = None
        for later_slot in ("SF_1", "SF_2", "FINAL"):
            slot_map[later_slot].team1_id = None
            slot_map[later_slot].team2_id = None
            slot_map[later_slot].score = ""
            slot_map[later_slot].winner_id = None
        sync_bracket_advancement(db, event.id, division=div)
    db.flush()


def sync_circular_catalog(db: Session) -> None:
    """Upgrade an existing database cleanly to match the Dec 2026 MLT & Allied Healthcare circular."""
    prev_version = get_setting(db, "catalog_version")
    if prev_version == CIRCULAR_CATALOG_VERSION:
        return
    if db.bind and not db.bind.dialect.name.startswith("sqlite"):
        db.execute(text("SET LOCAL lock_timeout = '2000'"))
        db.execute(text("SELECT pg_advisory_xact_lock(80417202)"))
        db.expire_all()
        prev_version = get_setting(db, "catalog_version")
        if prev_version == CIRCULAR_CATALOG_VERSION:
            return

    setting_updates = {
        "college_name": (
            {"NRI Institute of Technology", "NRI College of Medical Lab Technology"},
            "NRI College of Allied Health Care Sciences & Medical Laboratory Sciences",
        ),
        "festival_subtitle": (
            {"NRI College Cultural & Sports Epic • Events & Finance Portal"},
            "Intra Mural Tournament • Chinakakani, Guntur Dist. (A.P.)",
        ),
        "footer_address": (
            {
                "NRI College Campus, Agiripalli / Vijayawada Road, AP",
                "NRI College of Medical Lab Technology, Chinakakani, Guntur Dist., A.P.",
            },
            "NRI College of Allied Health Care Sciences & Medical Laboratory Sciences, Chinakakani, Guntur Dist., A.P.",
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

    # Migrate legacy flat divisions onto Singles / Throwball primary sub-brackets cleanly
    legacy_sub_map = {
        "badminton": {"boys": "boys_singles", "girls": "girls_singles"},
        "carroms": {"boys": "boys_singles"},
        "throwball-tennikoit": {"girls": "girls_throwball", "boys": "girls_throwball"},
    }
    for slug, mapping in legacy_sub_map.items():
        ev = by_slug.get(slug)
        if not ev:
            continue
        for old_div, target_div in mapping.items():
            has_target = db.scalars(
                select(Team.id).where(Team.event_id == ev.id, Team.division == target_div)
            ).first()
            if has_target:
                continue
            for tm in db.scalars(select(Team).where(Team.event_id == ev.id, Team.division == old_div)).all():
                tm.division = target_div
                if tm.name.startswith("Rana-Gatha"):
                    tm.name = tm.name.replace("Rana-Gatha", "Throwball & Tennikoit")
                elif tm.name.startswith("Nritya"):
                    tm.name = tm.name.replace("Nritya", "Carroms")
            for m in db.scalars(select(Match).where(Match.event_id == ev.id, Match.division == old_div)).all():
                m.division = target_div
        db.flush()

    # Apply all 16 official PDF schedules & batch squads across the 8 events
    for _, slug, _, _ in DEFAULT_EVENTS:
        ev = by_slug[slug]
        for div in allowed_bracket_divisions_for_event(slug):
            _apply_official_bracket_migration(db, ev, div)

    # Keep organizer text strictly in top header lockup, NEVER over Slide 1 image
    s1 = db.scalars(select(Slide).where(Slide.display_order == 1)).first()
    if s1 and (
        s1.title in ("CHILL BRO", "ASHTAYODH 2026 — Intra Mural Tournament", "ASHTAYODH 2026 — Grand Sports Fest")
        or (s1.caption or "").startswith("Event Organised by")
        or s1.caption
        in (
            "JUST CALM",
            "Eight Arenas of Valor, Culture & Heritage at NRI College",
            "NRI College of Medical Lab Technology & Allied Healthcare (Boys & Girls)",
            "Event by 2023 AHS & MLS at NRI College of Medical Lab Technology • Chinakakani, Guntur Dist. (A.P.)",
        )
    ):
        s1.title = "ASHTAYODH 2026 — Grand Sports Fest"
        s1.caption = ""
        s1.image_path = "/static/images/slide-1.jpg?v=2"

    # Remove seeded placeholder demo expenses ONLY when upgrading from pre-v8 catalogs
    if not prev_version or re.search(r"-v([1-7])$", prev_version):
        demo_expense_titles = (
            "College Management Festival Grant",
            "Alumni Cultural Sponsorship",
            "Main Arena Stage, Lighting & Sound",
            "Cricket Ground Turf & Match Kits",
            "Trophies, Medals & Certificates",
        )
        db.execute(delete(Expense).where(Expense.title.in_(demo_expense_titles)))

    # Ensure default marquee ticker settings exist without overwriting Admin edits
    for key, default_val in DEFAULT_TICKER_SETTINGS.items():
        if not db.get(SiteSetting, key):
            db.add(SiteSetting(key=key, value=default_val))

    # Sync player account passwords to normalized phone numbers (preserving custom passwords)
    sync_player_phone_passwords(db)

    # Migrate legacy default 'admin' account ID to configured ADMIN_USERNAME ('Charan')
    if ADMIN_USERNAME:
        has_target_admin = db.scalars(
            select(AdminUser).where(AdminUser.username == ADMIN_USERNAME)
        ).first()
        if not has_target_admin:
            legacy_admin = db.scalars(
                select(AdminUser).where(AdminUser.username == "admin")
            ).first()
            if legacy_admin:
                legacy_admin.username = ADMIN_USERNAME
            else:
                first_admin = db.scalars(select(AdminUser).order_by(AdminUser.id)).first()
                if first_admin:
                    first_admin.username = ADMIN_USERNAME

    set_setting(db, "catalog_version", CIRCULAR_CATALOG_VERSION)
    db.commit()


def seed_initial_data(db: Session) -> None:
    """Idempotent seed for initial admin, settings, fixed tabs, slides, finance, and 8 events."""
    if db.bind and not db.bind.dialect.name.startswith("sqlite"):
        db.execute(text("SET LOCAL lock_timeout = '2000'"))
        db.execute(text("SELECT pg_advisory_xact_lock(80417201)"))
    if not db.scalars(select(AdminUser)).first():
        db.add(
            AdminUser(
                username=ADMIN_USERNAME,
                password_hash=hash_password(ADMIN_PASSWORD),
            )
        )

    default_settings = {
        "finance_is_public": "true",
        "college_name": "NRI College of Allied Health Care Sciences & Medical Laboratory Sciences",
        "festival_title": "ASHTAYODH",
        "festival_subtitle": "Intra Mural Tournament • Chinakakani, Guntur Dist. (A.P.)",
        "footer_address": "NRI College of Allied Health Care Sciences & Medical Laboratory Sciences, Chinakakani, Guntur Dist., A.P.",
        "footer_phone": "+91 866 246 9666",
        "footer_email": "ashtayodh@nri-events.edu.in",
        **DEFAULT_TICKER_SETTINGS,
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
            ("ASHTAYODH 2026 — Grand Sports Fest", "", "/static/images/slide-1.jpg?v=2"),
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

    # No seeded demo expenses: production launches with a clean Rs 0.00 ledger ready for college records.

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
            for div in allowed_bracket_divisions_for_event(slug):
                _seed_division_bracket(db, ev, div, sample_scores=False)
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


def enable_rls_on_tables(
    db_engine: Engine,
    table_names: list[str] | tuple[str, ...],
    conn: Connection | None = None,
) -> None:
    """Enable PostgreSQL RLS one table per bounded transaction/savepoint to prevent multi-table DDL deadlocks."""
    if db_engine.url.drivername.startswith("sqlite") or not table_names:
        return
    allowed = set(APP_PUBLIC_TABLES)
    for tbl in sorted(set(table_names)):
        if tbl not in allowed:
            continue
        try:
            if conn is not None:
                with conn.begin_nested():
                    conn.execute(text("SET LOCAL lock_timeout = '2000'"))
                    conn.execute(text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY"))
            else:
                with db_engine.begin() as tx:
                    tx.execute(text("SET LOCAL lock_timeout = '2000'"))
                    tx.execute(text(f"ALTER TABLE public.{tbl} ENABLE ROW LEVEL SECURITY"))
        except Exception as exc:
            _logger.warning("Could not enable RLS on public.%s: %s", tbl, exc)


def ensure_schema_columns(db_engine: Engine, conn: Connection | None = None) -> None:
    """Safely add new columns, indexes, and enable PostgreSQL RLS on Supabase public tables."""
    inspector = inspect(conn) if conn is not None else inspect(db_engine)
    tables = set(inspector.get_table_names())
    is_sqlite = db_engine.url.drivername.startswith("sqlite")

    def _add_col_if_missing(table: str, existing_cols: set[str], col: str, ddl: str) -> None:
        if col in existing_cols:
            return
        if conn is not None:
            if not is_sqlite:
                conn.execute(text("SET LOCAL lock_timeout = '2000'"))
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))
        else:
            with db_engine.begin() as tx:
                if not is_sqlite:
                    tx.execute(text("SET LOCAL lock_timeout = '2000'"))
                tx.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))

    def _create_index_if_missing(index_name: str, table: str, cols_sql: str, unique: bool = False) -> None:
        if table not in tables:
            return
        kind = "UNIQUE INDEX" if unique else "INDEX"
        try:
            if conn is not None:
                with conn.begin_nested():
                    if not is_sqlite:
                        conn.execute(text("SET LOCAL lock_timeout = '2000'"))
                    conn.execute(text(f"CREATE {kind} IF NOT EXISTS {index_name} ON {table} ({cols_sql})"))
            else:
                with db_engine.begin() as tx:
                    if not is_sqlite:
                        tx.execute(text("SET LOCAL lock_timeout = '2000'"))
                    tx.execute(text(f"CREATE {kind} IF NOT EXISTS {index_name} ON {table} ({cols_sql})"))
        except Exception as exc:
            _logger.warning("Could not create index %s on %s: %s", index_name, table, exc)

    if "admins" in tables:
        admin_cols = {c["name"] for c in inspector.get_columns("admins")}
        _add_col_if_missing("admins", admin_cols, "session_version", "session_version INTEGER NOT NULL DEFAULT 1")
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
        _add_col_if_missing("player_accounts", acc_cols, "session_version", "session_version INTEGER NOT NULL DEFAULT 1")
    if "player_registrations" in tables:
        reg_cols = {c["name"] for c in inspector.get_columns("player_registrations")}
        _add_col_if_missing("player_registrations", reg_cols, "photo_url", "photo_url VARCHAR(500) NOT NULL DEFAULT ''")
        _add_col_if_missing("player_registrations", reg_cols, "gender", "gender VARCHAR(16) NOT NULL DEFAULT 'boys'")

    _create_index_if_missing("ix_teams_event_id", "teams", "event_id")
    _create_index_if_missing("ix_matches_event_id", "matches", "event_id")
    _create_index_if_missing("ix_matches_team1_id", "matches", "team1_id")
    _create_index_if_missing("ix_matches_team2_id", "matches", "team2_id")
    _create_index_if_missing("ix_matches_winner_id", "matches", "winner_id")
    _create_index_if_missing("ix_player_registrations_account_id", "player_registrations", "account_id")
    _create_index_if_missing("ix_player_registrations_team_id", "player_registrations", "team_id")
    _create_index_if_missing("ix_player_registrations_photo_url", "player_registrations", "photo_url")

    if "matches" in tables:
        existing_uqs = {uq.get("name") for uq in inspector.get_unique_constraints("matches")}
        existing_ixs = {ix.get("name") for ix in inspector.get_indexes("matches")}
        if "uq_match_event_div_slot" not in existing_uqs and "uq_match_event_div_slot" not in existing_ixs:
            _create_index_if_missing(
                "uq_match_event_div_slot",
                "matches",
                "event_id, division, match_slot",
                unique=True,
            )

    enable_rls_on_tables(db_engine, [tbl for tbl in APP_PUBLIC_TABLES if tbl in tables], conn=conn)


def ensure_player_password(account: PlayerAccount, force_regenerate: bool = False) -> str | None:
    """Issue a player's normalized phone number as password (or random fallback if no phone)."""
    if not force_regenerate and account.password_hash:
        return None
    norm_phone = normalize_phone(account.phone)
    raw_password = norm_phone if 10 <= len(norm_phone) <= 15 else generate_random_player_password()
    account.password_hash = hash_password(raw_password)
    account.issued_password = raw_password
    account.password_is_custom = False
    return raw_password


def sync_player_phone_passwords(db: Session) -> None:
    """Ensure non-custom player accounts use their normalized phone number as login password."""
    accounts = db.scalars(
        select(PlayerAccount)
        .where(PlayerAccount.password_is_custom.is_(False))
        .options(selectinload(PlayerAccount.registrations))
    ).all()
    for account in accounts:
        candidates = [account.phone] + [
            reg.phone for reg in sorted(account.registrations, key=lambda r: r.id, reverse=True)
        ]
        norm_phone = next(
            (p for p in (normalize_phone(c) for c in candidates) if 10 <= len(p) <= 15),
            "",
        )
        if not norm_phone:
            continue
        if (
            account.phone != norm_phone
            or account.issued_password != norm_phone
            or not account.password_hash
        ):
            account.phone = norm_phone
            account.password_hash = hash_password(norm_phone)
            account.issued_password = norm_phone
    db.flush()


def set_player_team_role(
    db: Session,
    reg: PlayerRegistration,
    team: Team | None,
    desired_role: str = "player",
    sync_leadership: bool = True,
) -> str | None:
    """Assign a registered player to a team, enforce unique Captain/Vice-Captain, and issue password."""
    old_team = reg.team
    role = desired_role if desired_role in ("player", "captain", "vice_captain") else "player"

    if team is None:
        reg.team_id = None
        reg.team_role = "player"
        db.flush()
        if sync_leadership and old_team:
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
    if sync_leadership:
        if old_team and old_team.id != team.id:
            sync_team_leadership(db, old_team)
        sync_team_leadership(db, team)
    return issued_now


_TRAILING_PAREN_RE = re.compile(r"\(([^()]{3,40})\)\s*$")


def _is_auto_leadership_string(value: str, known_rolls: set[str]) -> bool:
    match = _TRAILING_PAREN_RE.search(value or "")
    if not match:
        return False
    tag = match.group(1).strip().upper()
    if tag in known_rolls:
        return True
    return bool(re.fullmatch(r"[A-Z0-9-]{3,}", tag) and any(ch.isdigit() for ch in tag))


def sync_team_leadership(db: Session, team: Team) -> None:
    """Sync team.captain & team.vice_captain from assigned squad roles if present."""
    squad = db.scalars(
        select(PlayerRegistration).where(PlayerRegistration.team_id == team.id)
    ).all()
    cap = next((p for p in squad if p.team_role == "captain"), None)
    vcap = next((p for p in squad if p.team_role == "vice_captain"), None)

    known_rolls: set[str] = set()
    needs_roll_lookup = (
        (not cap and _TRAILING_PAREN_RE.search(team.captain or ""))
        or (not vcap and _TRAILING_PAREN_RE.search(team.vice_captain or ""))
    )
    if needs_roll_lookup:
        known_rolls = {
            (r or "").strip().upper()
            for r in db.scalars(
                select(PlayerRegistration.roll_no).where(PlayerRegistration.event_id == team.event_id)
            ).all()
            if r
        }

    if cap:
        team.captain = f"{cap.full_name} ({cap.roll_no})"[:100]
    elif _is_auto_leadership_string(team.captain or "", known_rolls):
        team.captain = ""
    if vcap:
        team.vice_captain = f"{vcap.full_name} ({vcap.roll_no})"[:100]
    elif _is_auto_leadership_string(team.vice_captain or "", known_rolls):
        team.vice_captain = ""
    db.flush()


# Single source of truth for the 2-member development team promotion across UI pages
DEVELOPER_TEAM: tuple[dict, ...] = (
    {
        "id": "talari-harsha",
        "name": "Talari Harsha Vardhan Babu",
        "role": "Founder • CRACKIT AI • Product Engineer • Generative AI",
        "badge": "★ Highlighted • Founder & Full-Stack Lead",
        "featured": True,
        "photo_url": "/static/images/harsha-profile.webp",
        "business_card_url": "/static/images/crackit-business-card.webp",
        "brand_name": "CRACKIT AI",
        "brand_tagline": "EST. 2024 • Intelligent Brand Architecture — Multidisciplinary Innovation",
        "location": "Hyderabad • Mumbai • Remote",
        "education": "B.Tech CSE (2022–2026) • JNTU Gurajada Vizianagaram (JNTUGV)",
        "summary": (
            "Founder of CRACKIT AI and full-stack AI/software engineer specializing in Generative AI, "
            "LLM integration, React.js, Python, Supabase PostgreSQL/Storage, and YOLOv8/OpenCV systems."
        ),
        "portfolio": "https://www.talariharsha.in/",
        "portfolio_label": "talariharsha.in",
        "brand_url": "https://crackit.talariharsha.in/",
        "brand_label": "crackit.talariharsha.in",
        "primary_links": (
            {"label": "CrackIt AI ↗", "url": "https://crackit.talariharsha.in/", "style": "btn-gold"},
            {"label": "Portfolio ↗", "url": "https://www.talariharsha.in/", "style": "btn-gold"},
        ),
        "email": "harshavardhantalari6@gmail.com",
        "phone": "+91 8309558941",
        "tel": "+918309558941",
        "github": "https://github.com/harshavardhantalari6-source",
        "linkedin": "https://www.linkedin.com/in/talari-harsha-vardhan-1176b7384",
        "skills": (
            "Python",
            "Java",
            "JavaScript (ES6+)",
            "React.js",
            "Supabase",
            "PostgreSQL / MySQL",
            "Gemini LLM APIs",
            "YOLOv8 & OpenCV",
        ),
        "highlights": (
            "CRACKIT AI (crackit.talariharsha.in) — Intelligent Brand Architecture, AI Prompt Design & Learning Platform",
            "Wildlife Population Intelligence System — Cloud-backed Supabase PostgreSQL, Storage & Gemini AI workflows",
            "SmartPark Vision — Real-time parking slot detection using YOLOv8, OpenCV & Flask",
            "Student Study Chatbot, Attendance & Alumni Management full-stack web platforms",
        ),
    },
    {
        "id": "medisetti-chaitanya",
        "name": "Medisetti Chaitanya Swamy",
        "role": "Application Security • Security Engineering • Secure API Development",
        "badge": "Co-Developer • AppSec & Backend",
        "featured": False,
        "photo_url": "/static/images/chaitanya-profile.webp",
        "business_card_url": "",
        "brand_name": "AppSec & Backend Engineering",
        "brand_tagline": "Hardened FastAPI • OWASP Top 10 • PostgreSQL RLS",
        "location": "Andhra Pradesh • India",
        "education": "B.Tech CSE (2024–2028) • Avanthi Institute of Engineering & Technology",
        "summary": (
            "Application security and backend engineer specializing in FastAPI, SQLAlchemy ORM, "
            "hardened REST APIs, Argon2 authentication, OWASP Top 10 defenses, and automated pytest security testing."
        ),
        "portfolio": "https://medisetti-chaitanya-swamy.vercel.app",
        "portfolio_label": "medisetti-chaitanya-swamy.vercel.app",
        "brand_url": "https://github.com/chaithaya632",
        "brand_label": "github.com/chaithaya632",
        "primary_links": (
            {"label": "Portfolio ↗", "url": "https://medisetti-chaitanya-swamy.vercel.app", "style": "btn-gold"},
            {"label": "GitHub ↗", "url": "https://github.com/chaithaya632", "style": "btn-maroon"},
        ),
        "email": "swamys50047@gmail.com",
        "phone": "+91 8978123879",
        "tel": "+918978123879",
        "github": "https://github.com/chaithaya632",
        "linkedin": "https://www.linkedin.com/in/chaitanya-swamy-medisetty-707427332",
        "skills": (
            "FastAPI & Python",
            "SQLAlchemy & PostgreSQL",
            "OWASP Top 10 & Burp Suite",
            "Argon2 & CSRF / CSP",
            "Next.js & TypeScript",
            "pytest & Docker",
            "Wireshark & Nmap",
        ),
        "highlights": (
            "ASHTAYODH — FastAPI, Supabase & ReportLab tournament portal with Argon2 & PostgreSQL RLS",
            "EMAILSHIELD INDIA — SIH 2026 Team Leader; AI-powered email forensics across 1,184 samples",
            "NEXUS (nexus-i) — Modular security assessment & pentest orchestration framework",
            "Avanthi Cricket Championship — Real-time auction portal (884/884 Vitest tests passing)",
        ),
    },
)
