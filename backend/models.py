from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AdminUser(Base):
    __tablename__ = "admins"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SiteSetting(Base):
    __tablename__ = "site_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Tab(Base):
    __tablename__ = "tabs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    slug: Mapped[str] = mapped_column(String(90), unique=True, nullable=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_fixed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")


class Slide(Base):
    __tablename__ = "slides"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    caption: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class Expense(Base):
    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(20), nullable=False, default="expense")  # budget | expense
    amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    expense_date: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Event(Base):
    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(110), unique=True, nullable=False)
    subtitle: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    teams: Mapped[list["Team"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="Team.id"
    )
    matches: Mapped[list["Match"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="Match.id"
    )
    registrations: Mapped[list["PlayerRegistration"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", order_by="PlayerRegistration.id"
    )


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    division: Mapped[str] = mapped_column(String(16), nullable=False, default="boys")
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    captain: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    vice_captain: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    details: Mapped[str] = mapped_column(Text, nullable=False, default="")
    logo_url: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    photos_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")

    event: Mapped["Event"] = relationship(back_populates="teams")
    stats: Mapped["TeamStat | None"] = relationship(
        back_populates="team", uselist=False, cascade="all, delete-orphan"
    )
    players: Mapped[list["PlayerRegistration"]] = relationship(
        back_populates="team", order_by="PlayerRegistration.id"
    )


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        UniqueConstraint("event_id", "division", "match_slot", name="uq_match_event_div_slot"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=False, index=True)
    division: Mapped[str] = mapped_column(String(16), nullable=False, default="boys")
    round_name: Mapped[str] = mapped_column(String(20), nullable=False)  # round1 | semi | final
    match_slot: Mapped[str] = mapped_column(String(20), nullable=False)  # R1_1..R1_4, SF_1, SF_2, FINAL
    team1_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    team2_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)
    score: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    winner_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)

    event: Mapped["Event"] = relationship(back_populates="matches")


class TeamStat(Base):
    __tablename__ = "team_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), unique=True, nullable=False)
    played: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    won: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    lost: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extra_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")

    team: Mapped["Team"] = relationship(back_populates="stats")


class PlayerAccount(Base):
    __tablename__ = "player_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    roll_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    gender: Mapped[str] = mapped_column(String(16), nullable=False, default="boys")
    year: Mapped[str] = mapped_column(String(30), nullable=False)
    department: Mapped[str] = mapped_column(String(60), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    issued_password: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    password_is_custom: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    registrations: Mapped[list["PlayerRegistration"]] = relationship(
        back_populates="account", cascade="all, delete-orphan", order_by="PlayerRegistration.id"
    )


class PlayerRegistration(Base):
    __tablename__ = "player_registrations"
    __table_args__ = (UniqueConstraint("event_id", "roll_no", name="uq_player_event_roll"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("player_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[int] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), nullable=False
    )
    team_id: Mapped[int | None] = mapped_column(
        ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True
    )
    roll_no: Mapped[str] = mapped_column(String(40), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    gender: Mapped[str] = mapped_column(String(16), nullable=False, default="boys")
    year: Mapped[str] = mapped_column(String(30), nullable=False)
    department: Mapped[str] = mapped_column(String(60), nullable=False)
    phone: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    player_spec: Mapped[str] = mapped_column(String(120), nullable=False)
    secondary_spec: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    photo_url: Mapped[str] = mapped_column(String(500), nullable=False, default="", index=True)
    team_role: Mapped[str] = mapped_column(String(20), nullable=False, default="player")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    account: Mapped["PlayerAccount"] = relationship(back_populates="registrations")
    event: Mapped["Event"] = relationship(back_populates="registrations")
    team: Mapped["Team | None"] = relationship(back_populates="players")
