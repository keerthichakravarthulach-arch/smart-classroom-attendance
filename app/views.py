"""All web pages: login, admin, teacher, student and check-in."""
import os
from functools import wraps

import cv2
from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from app import attendance as att
from app import occupancy
from app import charts
from app.db import execute, query, setting

bp = Blueprint("main", __name__)


# ------------------------------------------------------------------ helpers
def login_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            user = session.get("user")
            if not user:
                nxt = request.full_path if request.query_string else request.path
                return redirect(url_for("main.login", next=nxt))
            if roles and user["role"] not in roles:
                g.needed_roles = roles  # shown on the friendly "wrong account" page
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def me():
    return session.get("user")


def own_course_or_admin(course_id):
    c = query("""SELECT c.*, u.full_name AS teacher, r.name AS room FROM courses c
                 LEFT JOIN users u ON u.id = c.teacher_id LEFT JOIN classrooms r ON r.id = c.classroom_id
                 WHERE c.id = ?""", (course_id,), one=True)
    if c is None:
        abort(404)
    if me()["role"] != "admin" and c["teacher_id"] != me()["id"]:
        abort(403)
    return c


def own_session_or_admin(session_id):
    s = att.get_session(session_id)
    if s is None:
        abort(404)
    if me()["role"] != "admin" and s["teacher_id"] != me()["id"]:
        abort(403)
    return s


def png(data):
    return Response(data, mimetype="image/png", headers={"Cache-Control": "no-store"})


def base_url():
    cfg = current_app.config
    if cfg.get("PUBLIC_BASE_URL"):
        return cfg["PUBLIC_BASE_URL"].rstrip("/")
    host = request.host
    if host.startswith(("127.0.0.1", "localhost")):
        from app import lan_ip
        host = f"{lan_ip()}:{cfg['PORT']}"
    return f"{request.scheme}://{host}"


# ------------------------------------------------------------------ auth
@bp.route("/")
def index():
    u = me()
    if not u:
        return redirect(url_for("main.login"))
    target = {"admin": "main.admin_home", "teacher": "main.teacher_home", "student": "main.student_home"}[u["role"]]
    return redirect(url_for(target))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = query("SELECT * FROM users WHERE username = ?", (request.form["username"].strip().lower(),), one=True)
        if u and check_password_hash(u["password_hash"], request.form["password"]):
            session.clear()
            session["user"] = {"id": u["id"], "name": u["full_name"], "role": u["role"], "username": u["username"]}
            nxt = request.args.get("next")
            return redirect(nxt if nxt and nxt.startswith("/") else url_for("main.index"))
        flash("Wrong username or password.", "error")
    return render_template("login.html")


@bp.route("/logout")
def logout():
    session.clear()
    nxt = request.args.get("next")
    if nxt and nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(url_for("main.login", next=nxt))  # log in as someone else and come back to that page
    return redirect(url_for("main.login"))


# ------------------------------------------------------------------ admin
@bp.route("/admin")
@login_required("admin")
def admin_home():
    stats = {
        "students": query("SELECT COUNT(*) n FROM users WHERE role='student'", one=True)["n"],
        "teachers": query("SELECT COUNT(*) n FROM users WHERE role='teacher'", one=True)["n"],
        "courses": query("SELECT COUNT(*) n FROM courses", one=True)["n"],
        "sessions": query("SELECT COUNT(*) n FROM sessions", one=True)["n"],
    }
    courses = query("""SELECT c.*, u.full_name AS teacher, r.name AS room,
                              (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = c.id) AS students
                       FROM courses c LEFT JOIN users u ON u.id = c.teacher_id
                       LEFT JOIN classrooms r ON r.id = c.classroom_id ORDER BY c.code""")
    rates = {c["id"]: _course_rate(c["id"]) for c in courses}
    return render_template("admin_home.html", stats=stats, courses=courses, rates=rates)


def _course_rate(course_id):
    r = query("""SELECT SUM(p) p, SUM(e) e FROM (
                   SELECT (SELECT COUNT(*) FROM attendance a WHERE a.session_id = s.id) p,
                          (SELECT COUNT(*) FROM enrollments x WHERE x.course_id = s.course_id) e
                   FROM sessions s WHERE s.course_id = ?)""", (course_id,), one=True)
    return round(100 * r["p"] / r["e"], 1) if r and r["e"] else None


@bp.route("/admin/users", methods=["GET", "POST"])
@login_required("admin")
def admin_users():
    if request.method == "POST":
        f = request.form
        username = f["username"].strip().lower()
        if not username or not f["password"] or not f["full_name"].strip():
            flash("Username, full name and password are required.", "error")
        elif query("SELECT 1 FROM users WHERE username = ?", (username,), one=True):
            flash("That username already exists.", "error")
        else:
            execute("INSERT INTO users(username, password_hash, full_name, role, student_no, email) VALUES (?,?,?,?,?,?)",
                    (username, generate_password_hash(f["password"]), f["full_name"].strip(), f["role"],
                     f.get("student_no") or None, f.get("email") or None))
            flash(f"User {username} created.", "ok")
        return redirect(url_for("main.admin_users"))
    role = request.args.get("role", "")
    users = query("SELECT * FROM users" + (" WHERE role = ?" if role else "") + " ORDER BY role, full_name",
                  (role,) if role else ())
    return render_template("admin_users.html", users=users, role=role)


@bp.route("/admin/users/<int:uid>/delete", methods=["POST"])
@login_required("admin")
def admin_delete_user(uid):
    if uid == me()["id"]:
        flash("You cannot delete your own account.", "error")
    else:
        execute("UPDATE courses SET teacher_id = NULL WHERE teacher_id = ?", (uid,))
        execute("DELETE FROM users WHERE id = ?", (uid,))
        flash("User deleted.", "ok")
    return redirect(url_for("main.admin_users"))


@bp.route("/admin/classrooms", methods=["GET", "POST"])
@login_required("admin")
def admin_classrooms():
    if request.method == "POST":
        f = request.form
        execute("INSERT OR REPLACE INTO classrooms(id, name, capacity, camera_source) VALUES ((SELECT id FROM classrooms WHERE name=?),?,?,?)",
                (f["name"].strip(), f["name"].strip(), int(f.get("capacity") or 40), f.get("camera_source") or None))
        flash("Classroom saved.", "ok")
        return redirect(url_for("main.admin_classrooms"))
    return render_template("admin_classrooms.html", rooms=query("SELECT * FROM classrooms ORDER BY name"))


@bp.route("/admin/courses", methods=["GET", "POST"])
@login_required("admin")
def admin_courses():
    if request.method == "POST":
        f = request.form
        code = f["code"].strip().upper()
        if query("SELECT 1 FROM courses WHERE code = ?", (code,), one=True):
            flash("A course with that code already exists.", "error")
        else:
            execute("INSERT INTO courses(code, title, teacher_id, classroom_id) VALUES (?,?,?,?)",
                    (code, f["title"].strip(), f.get("teacher_id") or None, f.get("classroom_id") or None))
            flash(f"Course {code} created.", "ok")
        return redirect(url_for("main.admin_courses"))
    return render_template("admin_courses.html",
                           courses=query("""SELECT c.*, u.full_name teacher, r.name room,
                                            (SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) students
                                            FROM courses c LEFT JOIN users u ON u.id=c.teacher_id
                                            LEFT JOIN classrooms r ON r.id=c.classroom_id ORDER BY c.code"""),
                           teachers=query("SELECT * FROM users WHERE role='teacher' ORDER BY full_name"),
                           rooms=query("SELECT * FROM classrooms ORDER BY name"))


@bp.route("/admin/courses/<int:cid>/enroll", methods=["GET", "POST"])
@login_required("admin")
def admin_enroll(cid):
    course = own_course_or_admin(cid)
    if request.method == "POST":
        chosen = set(int(x) for x in request.form.getlist("students"))
        execute("DELETE FROM enrollments WHERE course_id = ?", (cid,))
        for sid in chosen:
            execute("INSERT INTO enrollments(course_id, student_id) VALUES (?,?)", (cid, sid))
        flash(f"{len(chosen)} students enrolled in {course['code']}.", "ok")
        return redirect(url_for("main.admin_courses"))
    students = query("""SELECT u.*, EXISTS(SELECT 1 FROM enrollments e WHERE e.course_id=? AND e.student_id=u.id) AS enrolled
                        FROM users u WHERE role='student' ORDER BY full_name""", (cid,))
    return render_template("admin_enroll.html", course=course, students=students)


@bp.route("/admin/settings", methods=["GET", "POST"])
@login_required("admin")
def admin_settings():
    keys = ["low_attendance_threshold", "checkin_minutes", "qr_rotate_seconds", "mismatch_tolerance"]
    if request.method == "POST":
        for k in keys:
            v = request.form.get(k, "").strip()
            if v.replace(".", "", 1).isdigit():
                execute("UPDATE settings SET value = ? WHERE key = ?", (v, k))
        flash("Settings saved.", "ok")
        return redirect(url_for("main.admin_settings"))
    return render_template("admin_settings.html", values={k: setting(k, str) for k in keys})


# ------------------------------------------------------------------ teacher
@bp.route("/teacher")
@login_required("teacher", "admin")
def teacher_home():
    courses = query("""SELECT c.*, r.name room, (SELECT COUNT(*) FROM enrollments e WHERE e.course_id=c.id) students,
                              (SELECT COUNT(*) FROM sessions s WHERE s.course_id=c.id) sessions
                       FROM courses c LEFT JOIN classrooms r ON r.id=c.classroom_id
                       WHERE c.teacher_id = ? ORDER BY c.code""", (me()["id"],))
    open_sessions = query("""SELECT s.*, c.code FROM sessions s JOIN courses c ON c.id=s.course_id
                             WHERE c.teacher_id=? AND s.closed_at IS NULL AND s.expires_at > ?""",
                          (me()["id"], att.ts(att.now())))
    low = {c["id"]: sum(1 for s in att.course_student_stats(c["id"]) if s["low"]) for c in courses}
    rates = {c["id"]: _course_rate(c["id"]) for c in courses}
    return render_template("teacher_home.html", courses=courses, open_sessions=open_sessions, low=low, rates=rates)


@bp.route("/course/<int:cid>")
@login_required("teacher", "admin")
def course_page(cid):
    course = own_course_or_admin(cid)
    stats = att.course_student_stats(cid)
    return render_template("course.html", course=course, stats=stats, sessions=att.course_sessions(cid),
                           threshold=setting("low_attendance_threshold"),
                           period=request.args.get("period", "week"), now_str=att.ts(att.now()))


@bp.route("/course/<int:cid>/start", methods=["POST"])
@login_required("teacher", "admin")
def start_session(cid):
    own_course_or_admin(cid)
    minutes = int(request.form.get("minutes") or setting("checkin_minutes", int))
    sid = att.start_session(cid, me()["id"], minutes)
    return redirect(url_for("main.session_page", sid=sid))


@bp.route("/session/<int:sid>")
@login_required("teacher", "admin")
def session_page(sid):
    s = own_session_or_admin(sid)
    job = query("SELECT * FROM jobs WHERE session_id=? ORDER BY id DESC LIMIT 1", (sid,), one=True)
    room = query("SELECT * FROM classrooms WHERE id=?", (s["classroom_id"],), one=True) if s["classroom_id"] else None
    videos = occupancy.list_sample_videos(current_app.config["ROOT"])
    models = [(m, os.path.basename(m)) for m in occupancy.list_models(current_app.config["ROOT"])]
    return render_template("session.html", s=s, job=job, room=room, models=models,
                           videos=[(v, os.path.relpath(v, current_app.config["ROOT"])) for v in videos],
                           checkin_base=base_url())


@bp.route("/session/<int:sid>/qr.png")
@login_required("teacher", "admin")
def session_qr(sid):
    s = own_session_or_admin(sid)
    url = f"{base_url()}{url_for('main.checkin', sid=sid, token=att.current_token(s))}"
    qr = cv2.QRCodeEncoder.create().encode(url)
    qr = cv2.copyMakeBorder(qr, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
    qr = cv2.resize(qr, (qr.shape[1] * 12, qr.shape[0] * 12), interpolation=cv2.INTER_NEAREST)
    ok, buf = cv2.imencode(".png", qr)
    return png(buf.tobytes())


@bp.route("/session/<int:sid>/status.json")
@login_required("teacher", "admin")
def session_status(sid):
    s = own_session_or_admin(sid)
    summary = att.session_summary(sid)
    roster = [{"id": r["id"], "name": r["full_name"], "no": r["student_no"], "time": (r["checked_in_at"] or "")[11:19],
               "method": r["method"]} for r in att.session_roster(sid)]
    job = query("SELECT status, readings, error FROM jobs WHERE session_id=? ORDER BY id DESC LIMIT 1", (sid,), one=True)
    remaining = max(0, int((att.parse(s["expires_at"]) - att.now()).total_seconds())) if summary["open"] else 0
    return jsonify(summary=summary, roster=roster, remaining=remaining,
                   token=att.current_token(s), rotate_in=att.seconds_to_next_rotation(),
                   checkin_url=f"{base_url()}{url_for('main.checkin', sid=sid, token=att.current_token(s))}",
                   job=dict(job) if job else None, has_preview=sid in occupancy.PREVIEWS,
                   )


@bp.route("/session/<int:sid>/close", methods=["POST"])
@login_required("teacher", "admin")
def session_close(sid):
    own_session_or_admin(sid)
    att.close_session(sid)
    flash("Check-in closed.", "ok")
    return redirect(url_for("main.session_page", sid=sid))


@bp.route("/session/<int:sid>/extend", methods=["POST"])
@login_required("teacher", "admin")
def session_extend(sid):
    own_session_or_admin(sid)
    att.extend_session(sid, int(request.form.get("minutes") or 5))
    return redirect(url_for("main.session_page", sid=sid))


@bp.route("/session/<int:sid>/mark", methods=["POST"])
@login_required("teacher", "admin")
def session_mark(sid):
    own_session_or_admin(sid)
    att.manual_mark(sid, int(request.form["student_id"]), request.form.get("present") == "1")
    return redirect(url_for("main.session_page", sid=sid) + "#roster")


@bp.route("/session/<int:sid>/count", methods=["POST"])
@login_required("teacher", "admin")
def session_count(sid):
    own_session_or_admin(sid)
    src = request.form.get("source_type")
    if src == "upload":
        f = request.files.get("video")
        if not f or not f.filename:
            flash("Choose a video file to upload.", "error")
            return redirect(url_for("main.session_page", sid=sid))
        path = os.path.join(current_app.config["UPLOAD_DIR"], secure_filename(f.filename))
        f.save(path)
        source = path
    elif src == "sample":
        source = request.form.get("sample")
        allowed = occupancy.list_sample_videos(current_app.config["ROOT"])
        if source not in allowed:
            abort(400)
    else:
        source = (request.form.get("camera") or "0").strip()
    every = float(request.form.get("every") or 2)
    model = request.form.get("model")
    if model not in occupancy.list_models(current_app.config["ROOT"]):
        model = None
    occupancy.start_job(current_app._get_current_object(), sid, source, every_seconds=every, model_path=model)
    flash("Occupancy counting started.", "ok")
    return redirect(url_for("main.session_page", sid=sid))


@bp.route("/session/<int:sid>/count/stop", methods=["POST"])
@login_required("teacher", "admin")
def session_count_stop(sid):
    own_session_or_admin(sid)
    occupancy.stop_jobs(sid)
    return redirect(url_for("main.session_page", sid=sid))


@bp.route("/session/<int:sid>/preview.jpg")
@login_required("teacher", "admin")
def session_preview(sid):
    own_session_or_admin(sid)
    data = occupancy.PREVIEWS.get(sid)
    if not data:
        abort(404)
    return Response(data, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@bp.route("/session/<int:sid>/occupancy.png")
@login_required("teacher", "admin")
def session_occupancy_chart(sid):
    own_session_or_admin(sid)
    rows = [(r["recorded_at"], r["people"]) for r in
            query("SELECT recorded_at, people FROM occupancy WHERE session_id=? ORDER BY recorded_at, id", (sid,))]
    present = query("SELECT COUNT(*) n FROM attendance WHERE session_id=?", (sid,), one=True)["n"]
    return png(charts.occupancy_timeline(rows, present))


@bp.route("/course/<int:cid>/chart/<kind>.png")
@login_required("teacher", "admin")
def course_chart(cid, kind):
    own_course_or_admin(cid)
    sessions = list(reversed(att.course_sessions(cid)))
    if kind == "trend":
        rows = [(s["started_at"], s["present"], s["enrolled"]) for s in sessions]
        return png(charts.attendance_trend(rows, request.args.get("period", "week")))
    if kind == "occupancy":
        rows = [(s["started_at"][5:16], s["camera_avg"], s["present"]) for s in sessions[-12:]]
        return png(charts.occupancy_by_session(rows))
    if kind == "students":
        return png(charts.student_distribution([s["percent"] for s in att.course_student_stats(cid)],
                                               setting("low_attendance_threshold")))
    abort(404)


@bp.route("/analytics")
@login_required("teacher", "admin")
def analytics():
    where = "" if me()["role"] == "admin" else " WHERE c.teacher_id = ?"
    args = () if me()["role"] == "admin" else (me()["id"],)
    courses = query("SELECT c.id, c.code, c.title FROM courses c" + where + " ORDER BY c.code", args)
    period = request.args.get("period", "week")
    rows = []
    for c in courses:
        st = att.course_student_stats(c["id"])
        rows.append({"course": c, "rate": _course_rate(c["id"]), "low": [s for s in st if s["low"]],
                     "sessions": len(att.course_sessions(c["id"]))})
    return render_template("analytics.html", rows=rows, period=period)


@bp.route("/analytics/trend.png")
@login_required("teacher", "admin")
def analytics_trend():
    where = "" if me()["role"] == "admin" else " WHERE c.teacher_id = ?"
    args = () if me()["role"] == "admin" else (me()["id"],)
    rows = query("""SELECT s.started_at, (SELECT COUNT(*) FROM attendance a WHERE a.session_id=s.id) p,
                           (SELECT COUNT(*) FROM enrollments e WHERE e.course_id=s.course_id) e
                    FROM sessions s JOIN courses c ON c.id=s.course_id""" + where, args)
    return png(charts.attendance_trend([(r["started_at"], r["p"], r["e"]) for r in rows],
                                       request.args.get("period", "week")))




# ------------------------------------------------------------------ student
@bp.route("/student")
@login_required("student")
def student_home():
    history = query("""SELECT s.started_at, c.code, c.title, a.checked_in_at, a.method FROM sessions s
                       JOIN courses c ON c.id = s.course_id JOIN enrollments e ON e.course_id = c.id AND e.student_id = ?
                       LEFT JOIN attendance a ON a.session_id = s.id AND a.student_id = ?
                       ORDER BY s.started_at DESC LIMIT 30""", (me()["id"], me()["id"]))
    return render_template("student_home.html", stats=att.student_course_stats(me()["id"]), history=history,
                           threshold=setting("low_attendance_threshold"))


@bp.route("/checkin/<int:sid>/<token>", methods=["GET", "POST"])
@login_required("student")
def checkin(sid, token):
    """Scanning the QR code opens this page. A valid scan gives the student a 2-minute ticket to confirm."""
    import time
    s = att.get_session(sid)
    if s is None:
        abort(404)
    if request.method == "POST":
        ticket = session.get("ticket") or {}
        has_ticket = ticket.get("sid") == sid and ticket.get("exp", 0) > time.time()
        try:
            att.check_in(sid, me()["id"], token, ip=request.remote_addr, token_already_checked=has_ticket)
            session.pop("ticket", None)
            return render_template("checkin.html", s=s, done=True, time=att.ts(att.now())[11:16])
        except att.CheckInError as e:
            return render_template("checkin.html", s=s, error=str(e))
    if query("SELECT 1 FROM attendance WHERE session_id=? AND student_id=?", (sid, me()["id"]), one=True):
        return render_template("checkin.html", s=s, error="You have already checked in for this session.")
    if not att.is_open(s):
        return render_template("checkin.html", s=s, error="This attendance session has expired or been closed.")
    if not query("SELECT 1 FROM enrollments WHERE course_id=? AND student_id=?", (s["course_id"], me()["id"]), one=True):
        return render_template("checkin.html", s=s, error="You are not enrolled in this course.")
    if not att.token_valid(s, token):
        return render_template("checkin.html", s=s, error="This QR code has changed. Please scan the code currently on the screen.")
    session["ticket"] = {"sid": sid, "exp": time.time() + 120}
    return render_template("checkin.html", s=s, token=token)
