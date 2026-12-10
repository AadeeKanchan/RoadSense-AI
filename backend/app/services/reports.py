"""Filtered CSV and PDF report generation using ReportLab."""

import csv
import io
from datetime import datetime, timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.graphics.charts.barcharts import VerticalBarChart
from app.models import Damage, Repair
from app.services.risk import compute_damage_risk
from app.services.settings_service import get_settings_dict


def build_filtered_damage_query(filters: dict):
    query = Damage.query
    if filters.get("severity"):
        sev = filters["severity"]
        query = query.filter(
            (Damage.reviewed_severity == sev)
            | ((Damage.reviewed_severity.is_(None)) & (Damage.initial_severity == sev))
        )
    if filters.get("damage_type"):
        query = query.filter(Damage.damage_type == filters["damage_type"])
    if filters.get("status"):
        query = query.filter(Damage.status == filters["status"])
    if filters.get("road_name"):
        like_term = f"%{filters['road_name'].strip()}%"
        query = query.filter(Damage.road_name.ilike(like_term))
    if filters.get("date_from"):
        try:
            dt_from = datetime.fromisoformat(filters["date_from"])
            query = query.filter(Damage.first_observed_at >= dt_from)
        except ValueError:
            pass
    if filters.get("date_to"):
        try:
            dt_to = datetime.fromisoformat(filters["date_to"])
            query = query.filter(Damage.first_observed_at <= dt_to)
        except ValueError:
            pass
    return query.order_by(Damage.last_observed_at.desc())


def generate_csv_report(damages: list[Damage]) -> str:
    settings = get_settings_dict()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Damage ID",
            "Type",
            "Road / Location",
            "Zone",
            "Latitude",
            "Longitude",
            "Initial Severity",
            "Reviewed Severity",
            "Status",
            "Observations",
            "Repair Attempts",
            "Recurrence Count",
            "Risk Score",
            "Risk Category",
            "First Observed",
            "Last Observed",
            "Sample Data",
        ]
    )
    for d in damages:
        risk = compute_damage_risk(d, settings)
        writer.writerow(
            [
                d.damage_code,
                d.damage_type,
                d.road_name or "",
                d.ward_or_zone or "",
                f"{d.latitude:.6f}",
                f"{d.longitude:.6f}",
                d.initial_severity,
                d.reviewed_severity or "",
                d.status,
                d.observations.count(),
                d.repair_attempts,
                d.recurrence_count,
                risk["risk_score"],
                risk["risk_category"],
                d.first_observed_at.strftime("%Y-%m-%d %H:%M") if d.first_observed_at else "",
                d.last_observed_at.strftime("%Y-%m-%d %H:%M") if d.last_observed_at else "",
                "Yes" if d.is_sample_data else "No",
            ]
        )
    return buf.getvalue()


def _severity_chart_drawing(severity_counts: dict[str, int]) -> Drawing:
    drawing = Drawing(420, 130)
    chart = VerticalBarChart()
    chart.x = 35
    chart.y = 22
    chart.height = 85
    chart.width = 360
    labels = ["Low", "Moderate", "High", "Critical"]
    values = [severity_counts.get(k, 0) for k in labels]
    chart.data = [values]
    chart.categoryAxis.categoryNames = labels
    chart.categoryAxis.labels.fontSize = 8
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = max(max(values) + 2, 5)
    chart.valueAxis.valueStep = max(1, (max(values) + 2) // 4)
    chart.valueAxis.labels.fontSize = 8
    chart.bars[0].fillColor = colors.HexColor("#27272A")
    drawing.add(String(35, 115, "Severity Distribution", fontSize=9, fillColor=colors.HexColor("#09090B")))
    drawing.add(chart)
    return drawing


def generate_pdf_report(damages: list[Damage], title: str = "Road Infrastructure Condition Report") -> bytes:
    settings = get_settings_dict()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RSTitle",
        parent=styles["Heading1"],
        fontSize=16,
        textColor=colors.HexColor("#09090B"),
        spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        "RSMeta",
        parent=styles["Normal"],
        fontSize=9,
        textColor=colors.HexColor("#52525B"),
        spaceAfter=10,
    )
    section_style = ParagraphStyle(
        "RSSection",
        parent=styles["Heading2"],
        fontSize=11,
        textColor=colors.HexColor("#09090B"),
        spaceBefore=10,
        spaceAfter=6,
    )

    story = []
    story.append(Paragraph("RoadSense AI", meta_style))
    story.append(Paragraph(title, title_style))
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story.append(
        Paragraph(
            f"Generated: {generated_at} &nbsp;|&nbsp; Records Included: {len(damages)}",
            meta_style,
        )
    )

    # Compute summary stats from actual filtered records
    severity_counts = {"Low": 0, "Moderate": 0, "High": 0, "Critical": 0}
    recurring_count = 0
    repaired_count = 0
    risk_rows = []
    for d in damages:
        sev = d.effective_severity
        severity_counts[sev] = severity_counts.get(sev, 0) + 1
        if d.recurrence_count > 0 or d.status == "Recurring":
            recurring_count += 1
        if d.status in ("Repaired", "Monitoring"):
            repaired_count += 1
        risk_rows.append((d, compute_damage_risk(d, settings)))

    summary_data = [
        ["Total Defects", "Critical", "High", "Moderate / Low", "Repaired / Monitoring", "Recurring"],
        [
            str(len(damages)),
            str(severity_counts["Critical"]),
            str(severity_counts["High"]),
            f"{severity_counts['Moderate']} / {severity_counts['Low']}",
            str(repaired_count),
            str(recurring_count),
        ],
    ]
    summary_table = Table(summary_data, colWidths=[42 * mm] * 6)
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#18181B")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FAFAFA")),
                ("FONTSIZE", (0, 0), (-1, 0), 8),
                ("FONTSIZE", (0, 1), (-1, 1), 10),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E4E4E7")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 8))

    if damages:
        story.append(_severity_chart_drawing(severity_counts))
        story.append(Spacer(1, 6))

    story.append(Paragraph("Damage Inventory & Risk Prioritization", section_style))

    if not damages:
        story.append(Paragraph("No damage records match the selected report filters.", meta_style))
    else:
        table_data = [
            [
                "Damage ID",
                "Type",
                "Road / Location",
                "Severity",
                "Status",
                "Obs.",
                "Rec.",
                "Risk",
                "Last Observed",
            ]
        ]
        for d, risk in sorted(risk_rows, key=lambda x: -x[1]["risk_score"]):
            table_data.append(
                [
                    d.damage_code,
                    d.damage_type,
                    (d.road_name or f"{d.latitude:.4f}, {d.longitude:.4f}")[:34],
                    d.effective_severity,
                    d.status,
                    str(d.observations.count()),
                    str(d.recurrence_count),
                    f"{risk['risk_score']} ({risk['risk_category'].replace(' Risk', '')})",
                    d.last_observed_at.strftime("%Y-%m-%d") if d.last_observed_at else "-",
                ]
            )
        inv_table = Table(
            table_data,
            colWidths=[24 * mm, 34 * mm, 52 * mm, 22 * mm, 30 * mm, 14 * mm, 14 * mm, 34 * mm, 26 * mm],
            repeatRows=1,
        )
        inv_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#18181B")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FAFAFA")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E4E4E7")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F4F5")]),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(inv_table)

    # Recent repairs section
    damage_ids = [d.id for d in damages]
    repairs = (
        Repair.query.filter(Repair.damage_id.in_(damage_ids))
        .order_by(Repair.created_at.desc())
        .limit(20)
        .all()
        if damage_ids
        else []
    )
    if repairs:
        story.append(Paragraph("Recent Repair & Verification History", section_style))
        rep_data = [["Damage ID", "Repair Status", "System Check", "Verification Status", "Date"]]
        for r in repairs:
            rep_data.append(
                [
                    r.damage.damage_code if r.damage else str(r.damage_id),
                    r.repair_status,
                    r.system_recommendation,
                    r.verification_status,
                    r.created_at.strftime("%Y-%m-%d") if r.created_at else "-",
                ]
            )
        rep_table = Table(rep_data, colWidths=[32 * mm, 38 * mm, 48 * mm, 54 * mm, 30 * mm], repeatRows=1)
        rep_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#18181B")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#FAFAFA")),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E4E4E7")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(rep_table)

    doc.build(story)
    return buf.getvalue()
