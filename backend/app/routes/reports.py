from flask import Blueprint, Response, jsonify, request
from app.services import (
    build_filtered_damage_query,
    generate_csv_report,
    generate_pdf_report,
)
from app.utils.security import require_roles

reports_bp = Blueprint("reports", __name__, url_prefix="/api/reports")


@reports_bp.get("/preview")
@require_roles("ADMIN", "INSPECTOR", "MAINTENANCE")
def preview_report():
    filters = {
        "severity": request.args.get("severity") or None,
        "damage_type": request.args.get("damage_type") or None,
        "status": request.args.get("status") or None,
        "road_name": request.args.get("road_name") or None,
        "date_from": request.args.get("date_from") or None,
        "date_to": request.args.get("date_to") or None,
    }
    damages = build_filtered_damage_query(filters).all()
    return jsonify(
        {
            "count": len(damages),
            "damages": [d.to_dict() for d in damages[:50]],
        }
    )


@reports_bp.get("/export")
@require_roles("ADMIN", "INSPECTOR", "MAINTENANCE")
def export_report():
    fmt = (request.args.get("format") or "pdf").strip().lower()
    title = (request.args.get("title") or "Road Infrastructure Condition Report").strip()
    filters = {
        "severity": request.args.get("severity") or None,
        "damage_type": request.args.get("damage_type") or None,
        "status": request.args.get("status") or None,
        "road_name": request.args.get("road_name") or None,
        "date_from": request.args.get("date_from") or None,
        "date_to": request.args.get("date_to") or None,
    }
    damages = build_filtered_damage_query(filters).all()

    if fmt == "csv":
        csv_text = generate_csv_report(damages)
        return Response(
            csv_text,
            mimetype="text/csv",
            headers={
                "Content-Disposition": "attachment; filename=roadsense_report.csv"
            },
        )
    if fmt == "pdf":
        pdf_bytes = generate_pdf_report(damages, title=title)
        return Response(
            pdf_bytes,
            mimetype="application/pdf",
            headers={
                "Content-Disposition": "attachment; filename=roadsense_report.pdf"
            },
        )
    return jsonify({"error": "Format must be 'pdf' or 'csv'."}), 400
