"""CSV and PDF exports."""
import csv
import io

from flask import Blueprint, Response

from app import attendance as att
from app.db import query, setting
from app.views import login_required, own_course_or_admin, own_session_or_admin

bp = Blueprint("reports", __name__, url_prefix="/reports")


def csv_response(name, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@bp.route("/course/<int:cid>/students.csv")
@login_required("teacher", "admin")
def course_students_csv(cid):
    c = own_course_or_admin(cid)
    rows = [(s["student_no"], s["full_name"], s["email"], s["attended"], s["sessions"], s["percent"],
             "LOW" if s["low"] else "") for s in att.course_student_stats(cid)]
    return csv_response(f"{c['code']}_attendance_summary.csv",
                        ["student_no", "name", "email", "attended", "sessions", "percent", "flag"], rows)


@bp.route("/course/<int:cid>/register.csv")
@login_required("teacher", "admin")
def course_register_csv(cid):
    """Full register: one row per student, one column per session (P/A)."""
    c = own_course_or_admin(cid)
    sessions = list(reversed(att.course_sessions(cid)))
    present = {(r["session_id"], r["student_id"]) for r in query(
        "SELECT a.session_id, a.student_id FROM attendance a JOIN sessions s ON s.id=a.session_id WHERE s.course_id=?", (cid,))}
    rows = []
    for s in att.course_student_stats(cid):
        rows.append([s["student_no"], s["full_name"]] +
                    ["P" if (x["id"], s["id"]) in present else "A" for x in sessions] + [s["percent"]])
    return csv_response(f"{c['code']}_register.csv",
                        ["student_no", "name"] + [x["started_at"][:16] for x in sessions] + ["percent"], rows)


@bp.route("/session/<int:sid>.csv")
@login_required("teacher", "admin")
def session_csv(sid):
    s = own_session_or_admin(sid)
    rows = [(r["student_no"], r["full_name"], "Present" if r["checked_in_at"] else "Absent",
             r["checked_in_at"] or "", r["method"] or "") for r in att.session_roster(sid)]
    return csv_response(f"{s['code']}_session_{sid}.csv", ["student_no", "name", "status", "checked_in_at", "method"], rows)


@bp.route("/session/<int:sid>/occupancy.csv")
@login_required("teacher", "admin")
def occupancy_csv(sid):
    s = own_session_or_admin(sid)
    rows = [(r["recorded_at"], r["people"], r["source"]) for r in
            query("SELECT recorded_at, people, source FROM occupancy WHERE session_id=? ORDER BY recorded_at, id", (sid,))]
    return csv_response(f"{s['code']}_session_{sid}_occupancy.csv", ["recorded_at", "people", "source"], rows)


@bp.route("/course/<int:cid>/report.pdf")
@login_required("teacher", "admin")
def course_pdf(cid):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from app import charts

    c = own_course_or_admin(cid)
    stats = att.course_student_stats(cid)
    sessions = list(reversed(att.course_sessions(cid)))
    threshold = setting("low_attendance_threshold")
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm)
    story = [Paragraph(f"Attendance report: {c['code']} {c['title']}", styles["Title"]),
             Paragraph(f"Teacher: {c['teacher'] or '-'} &nbsp;&nbsp; Room: {c['room'] or '-'} &nbsp;&nbsp; "
                       f"Sessions: {len(sessions)} &nbsp;&nbsp; Students: {len(stats)} &nbsp;&nbsp; "
                       f"Low-attendance threshold: {threshold:.0f}%", styles["Normal"]),
             Spacer(1, 10)]
    trend = charts.attendance_trend([(s["started_at"], s["present"], s["enrolled"]) for s in sessions], "week")
    story += [Paragraph("Weekly attendance rate", styles["Heading3"]), Image(io.BytesIO(trend), width=16 * cm, height=6 * cm)]
    occ = charts.occupancy_by_session([(s["started_at"][5:16], s["camera_avg"], s["present"]) for s in sessions[-12:]])
    story += [Paragraph("QR check-ins vs camera count (last 12 sessions)", styles["Heading3"]),
              Image(io.BytesIO(occ), width=16 * cm, height=6 * cm), Spacer(1, 8)]
    data = [["Student no.", "Name", "Attended", "%", "Flag"]] + [
        [s["student_no"] or "", s["full_name"], f"{s['attended']}/{s['sessions']}", f"{s['percent']:.0f}",
         "LOW" if s["low"] else ""] for s in stats]
    t = Table(data, colWidths=[3 * cm, 7 * cm, 2.5 * cm, 1.5 * cm, 1.8 * cm], repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
             ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#d1d5db"))]
    for i, s in enumerate(stats, start=1):
        if s["low"]:
            style.append(("TEXTCOLOR", (4, i), (4, i), colors.HexColor("#dc2626")))
    t.setStyle(TableStyle(style))
    story += [Paragraph("Students", styles["Heading3"]), t]
    doc.build(story)
    return Response(buf.getvalue(), mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename={c['code']}_attendance_report.pdf"})
