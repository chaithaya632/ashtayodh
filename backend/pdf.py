import io
import json
from datetime import datetime, timezone
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.models import Event, Team
from backend.services import division_label, sort_team_players


_MAX_PDF_CELL_CHARS = 1200


def _pdf_cell_text(value: object, max_chars: int = _MAX_PDF_CELL_CHARS) -> str:
    text = str(value if value is not None else "")
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return escape(text)


def build_team_stats_pdf(
    event: Event,
    team: Team,
    top_stats: list[dict],
) -> bytes:
    """Generate an escaped, database-backed PDF report of team and top-team stats."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"ASHTAYODH - {event.name} - {team.name} Statistics",
    )

    styles = getSampleStyleSheet()
    maroon = colors.HexColor("#581818")
    espresso = colors.HexColor("#281818")
    gold = colors.HexColor("#D8A858")
    ivory = colors.HexColor("#F8F5F0")
    sand = colors.HexColor("#E8D8C8")

    title_style = ParagraphStyle(
        "EpicTitle",
        parent=styles["Heading1"],
        fontName="Times-Bold",
        fontSize=20,
        textColor=maroon,
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "EpicSub",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=10,
        textColor=espresso,
        spaceAfter=12,
    )
    section_style = ParagraphStyle(
        "SectionTitle",
        parent=styles["Heading2"],
        fontName="Times-Bold",
        fontSize=13,
        textColor=maroon,
        spaceBefore=8,
        spaceAfter=6,
    )
    cell_style = ParagraphStyle(
        "TableCell",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=10.5,
        textColor=espresso,
    )

    story = [
        Paragraph("ASHTAYODH — NRI College Intra Mural Portal", title_style),
        Paragraph(
            f"Event: <b>{escape(event.name)} ({escape(division_label(team.division))})</b> &nbsp;|&nbsp; "
            f"Team: <b>{escape(team.name)}</b> &nbsp;|&nbsp; "
            f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            sub_style,
        ),
    ]

    # Table 1: Selected Team Statistics
    story.append(Paragraph(f"1. Team Statistics — {escape(team.name)}", section_style))
    st = team.stats
    played = st.played if st else 0
    won = st.won if st else 0
    lost = st.lost if st else 0
    points = st.points if st else 0
    extra_text = "-"
    if st and st.extra_json:
        try:
            extra_dict = json.loads(st.extra_json)
            if isinstance(extra_dict, dict) and extra_dict:
                extra_text = _pdf_cell_text(
                    ", ".join(f"{str(k)}: {str(v)}" for k, v in extra_dict.items())
                )
        except json.JSONDecodeError:
            extra_text = "-"

    team_rows = [
        ["Field", "Value"],
        ["Team Name", Paragraph(_pdf_cell_text(team.name), cell_style)],
        ["Category", Paragraph(_pdf_cell_text(division_label(team.division)), cell_style)],
        ["Captain", Paragraph(_pdf_cell_text(team.captain or "-"), cell_style)],
        ["Vice-Captain", Paragraph(_pdf_cell_text(team.vice_captain or "-"), cell_style)],
        ["Team Details", Paragraph(_pdf_cell_text(team.details or "-"), cell_style)],
        ["Squad Players", str(len(team.players))],
        ["Matches Played", str(played)],
        ["Won", str(won)],
        ["Lost", str(lost)],
        ["Points", str(points)],
        ["Additional Metrics", Paragraph(extra_text, cell_style)],
    ]
    t1 = Table(team_rows, colWidths=[52 * mm, 120 * mm])
    t1.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), maroon),
                ("TEXTCOLOR", (0, 0), (-1, 0), ivory),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("BACKGROUND", (0, 1), (-1, -1), ivory),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [ivory, sand]),
                ("TEXTCOLOR", (0, 1), (-1, -1), espresso),
                ("GRID", (0, 0), (-1, -1), 0.75, gold),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(t1)
    story.append(Spacer(1, 10 * mm))

    # Table 2: Top Team Statistics
    story.append(Paragraph(f"2. Top Team Statistics — {escape(event.name)}", section_style))
    top_rows = [["Rank", "Team Name", "Captain", "Played", "Won", "Lost", "Points"]]
    for idx, entry in enumerate(top_stats, start=1):
        row_team: Team = entry["team"]
        top_rows.append(
            [
                str(idx),
                Paragraph(_pdf_cell_text(row_team.name), cell_style),
                Paragraph(_pdf_cell_text(row_team.captain or "-"), cell_style),
                str(entry["played"]),
                str(entry["won"]),
                str(entry["lost"]),
                str(entry["points"]),
            ]
        )

    t2 = Table(top_rows, colWidths=[14 * mm, 52 * mm, 44 * mm, 16 * mm, 15 * mm, 15 * mm, 16 * mm])
    t2.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), maroon),
                ("TEXTCOLOR", (0, 0), (-1, 0), ivory),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [ivory, sand]),
                ("TEXTCOLOR", (0, 1), (-1, -1), espresso),
                ("ALIGN", (0, 0), (0, -1), "CENTER"),
                ("ALIGN", (3, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.75, gold),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(t2)

    if team.players:
        story.append(Spacer(1, 8 * mm))
        story.append(Paragraph(f"3. Registered Squad Roster — {escape(team.name)}", section_style))
        role_labels = {"captain": "Captain", "vice_captain": "Vice-Captain", "player": "Player"}
        squad_rows = [["Roll No", "Player Name", "Year / Dept", "Role", "Event Spec"]]
        for p in sort_team_players(team.players):
            squad_rows.append(
                [
                    Paragraph(_pdf_cell_text(p.roll_no), cell_style),
                    Paragraph(_pdf_cell_text(p.full_name), cell_style),
                    Paragraph(_pdf_cell_text(f"{p.year} • {p.department}"), cell_style),
                    Paragraph(_pdf_cell_text(role_labels.get(p.team_role, "Player")), cell_style),
                    Paragraph(_pdf_cell_text(p.player_spec), cell_style),
                ]
            )
        t3 = Table(squad_rows, colWidths=[28 * mm, 42 * mm, 32 * mm, 24 * mm, 46 * mm])
        t3.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), maroon),
                    ("TEXTCOLOR", (0, 0), (-1, 0), ivory),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [ivory, sand]),
                    ("TEXTCOLOR", (0, 1), (-1, -1), espresso),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("GRID", (0, 0), (-1, -1), 0.75, gold),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(t3)

    doc.build(story)
    return buf.getvalue()
