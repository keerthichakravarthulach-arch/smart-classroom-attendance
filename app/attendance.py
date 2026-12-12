"""Core attendance logic: sessions, rotating QR tokens, check-in validation and statistics."""
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta

from app.db import execute, query, setting

FMT = "%Y-%m-%d %H:%M:%S"


def now():
    return datetime.now().replace(microsecond=0)


def ts(dt):
    return dt.strftime(FMT)


def parse(s):
    return datetime.strptime(s, FMT)


# ---------- sessions ----------
def start_session(course_id, teacher_id, minutes=None, classroom_id=None):
    minutes = minutes or setting("checkin_minutes", int)
    course = query("SELECT * FROM courses WHERE id = ?", (course_id,), one=True)
    start = now()
    return execute(
        "INSERT INTO sessions(course_id, classroom_id, started_at, expires_at, secret, created_by) VALUES (?,?,?,?,?,?)",
        (course_id, classroom_id or course["classroom_id"], ts(start), ts(start + timedelta(minutes=minutes)),
         secrets.token_hex(16), teacher_id))


def close_session(session_id):
    execute("UPDATE sessions SET closed_at = ? WHERE id = ? AND closed_at IS NULL", (ts(now()), session_id))


def extend_session(session_id, minutes=5):
    s = get_session(session_id)
    new_exp = max(parse(s["expires_at"]), now()) + timedelta(minutes=minutes)
    execute("UPDATE sessions SET expires_at = ?, closed_at = NULL WHERE id = ?", (ts(new_exp), session_id))


def get_session(session_id):
    return query("""SELECT s.*, c.code, c.title, c.teacher_id, r.name AS room
                    FROM sessions s JOIN courses c ON c.id = s.course_id
                    LEFT JOIN classrooms r ON r.id = s.classroom_id WHERE s.id = ?""", (session_id,), one=True)


def is_open(sess, at=None):
    at = at or now()
    return sess["closed_at"] is None and at <= parse(sess["expires_at"])


# ---------- rotating QR token ----------
def _window(t=None, rotate=None):
    rotate = rotate or setting("qr_rotate_seconds", int)
    return int((t or time.time()) // rotate)


def make_token(secret, window):
    return hmac.new(secret.encode(), str(window).encode(), hashlib.sha256).hexdigest()[:12]


def current_token(sess, t=None, rotate=None):
    return make_token(sess["secret"], _window(t, rotate))


def token_valid(sess, token, t=None, rotate=None, grace_windows=3):
    """Accept the current QR code and the last few (grace period for logging in on a slow phone)."""
    w = _window(t, rotate)
    return any(hmac.compare_digest(str(token), make_token(sess["secret"], w - k)) for k in range(grace_windows))


def seconds_to_next_rotation(t=None, rotate=None):
    rotate = rotate or setting("qr_rotate_seconds", int)
    t = t or time.time()
    return int(rotate - (t % rotate))


# ---------- check-in ----------
class CheckInError(Exception):
    pass


def check_in(session_id, student_id, token, ip=None, at=None, token_already_checked=False):
    """Validate and record a QR check-in. Raises CheckInError with a user-friendly message."""
    sess = get_session(session_id)
    if sess is None:
        raise CheckInError("This attendance session does not exist.")
    if not is_open(sess, at):
        raise CheckInError("This attendance session has expired or been closed.")
    if not token_already_checked and not token_valid(sess, token):
        raise CheckInError("This QR code has changed. Please scan the code currently on the screen.")
    enrolled = query("SELECT 1 FROM enrollments WHERE course_id = ? AND student_id = ?",
                     (sess["course_id"], student_id), one=True)
    if not enrolled:
        raise CheckInError("You are not enrolled in this course.")
    if query("SELECT 1 FROM attendance WHERE session_id = ? AND student_id = ?", (session_id, student_id), one=True):
        raise CheckInError("You have already checked in for this session.")
    execute("INSERT INTO attendance(session_id, student_id, checked_in_at, method, ip) VALUES (?,?,?,?,?)",
            (session_id, student_id, ts(at or now()), "qr", ip))
    return sess


def manual_mark(session_id, student_id, present=True):
    if present:
        execute("INSERT OR IGNORE INTO attendance(session_id, student_id, checked_in_at, method) VALUES (?,?,?, 'manual')",
                (session_id, student_id, ts(now())))
    else:
        execute("DELETE FROM attendance WHERE session_id = ? AND student_id = ?", (session_id, student_id))


# ---------- statistics ----------
def session_roster(session_id):
    sess = get_session(session_id)
    return query("""SELECT u.id, u.full_name, u.student_no, a.checked_in_at, a.method
                    FROM enrollments e JOIN users u ON u.id = e.student_id
                    LEFT JOIN attendance a ON a.student_id = u.id AND a.session_id = ?
                    WHERE e.course_id = ? ORDER BY a.checked_in_at IS NULL, u.full_name""",
                 (session_id, sess["course_id"]))


def latest_occupancy(session_id):
    return query("SELECT people, recorded_at FROM occupancy WHERE session_id = ? ORDER BY recorded_at DESC, id DESC LIMIT 1",
                 (session_id,), one=True)


def session_summary(session_id):
    sess = get_session(session_id)
    enrolled = query("SELECT COUNT(*) n FROM enrollments WHERE course_id = ?", (sess["course_id"],), one=True)["n"]
    present = query("SELECT COUNT(*) n FROM attendance WHERE session_id = ?", (session_id,), one=True)["n"]
    occ = query("SELECT AVG(people) avg, MAX(people) peak, COUNT(*) n FROM occupancy WHERE session_id = ?",
                (session_id,), one=True)
    latest = latest_occupancy(session_id)
    tol = setting("mismatch_tolerance")
    camera = round(latest["people"]) if latest else None
    mismatch = None
    if camera is not None:
        diff = present - camera
        if diff > tol:
            mismatch = f"{present} students checked in but the camera counts about {camera} people. Some check-ins may be from outside the room."
        elif -diff > tol + 1:  # +1 allows for the teacher being in the room
            mismatch = f"The camera counts about {camera} people but only {present} students checked in. Some students may not have checked in."
    return {"enrolled": enrolled, "present": present, "absent": enrolled - present,
            "rate": round(100 * present / enrolled, 1) if enrolled else 0.0,
            "camera_now": camera, "camera_avg": round(occ["avg"], 1) if occ["avg"] is not None else None,
            "camera_peak": round(occ["peak"]) if occ["peak"] is not None else None,
            "readings": occ["n"], "mismatch": mismatch, "open": is_open(sess)}


def course_student_stats(course_id):
    """Attendance % per student for a course, with low-attendance flag."""
    threshold = setting("low_attendance_threshold")
    total = query("SELECT COUNT(*) n FROM sessions WHERE course_id = ?", (course_id,), one=True)["n"]
    rows = query("""SELECT u.id, u.full_name, u.student_no, u.email,
                           (SELECT COUNT(*) FROM attendance a JOIN sessions s ON s.id = a.session_id
                            WHERE s.course_id = e.course_id AND a.student_id = u.id) AS attended
                    FROM enrollments e JOIN users u ON u.id = e.student_id
                    WHERE e.course_id = ? ORDER BY u.full_name""", (course_id,))
    out = []
    for r in rows:
        pct = round(100 * r["attended"] / total, 1) if total else 0.0
        out.append({**dict(r), "sessions": total, "percent": pct, "low": total > 0 and pct < threshold})
    return out


def student_course_stats(student_id):
    threshold = setting("low_attendance_threshold")
    rows = query("""SELECT c.id, c.code, c.title,
                           (SELECT COUNT(*) FROM sessions s WHERE s.course_id = c.id) AS sessions,
                           (SELECT COUNT(*) FROM attendance a JOIN sessions s ON s.id = a.session_id
                            WHERE s.course_id = c.id AND a.student_id = ?) AS attended
                    FROM enrollments e JOIN courses c ON c.id = e.course_id
                    WHERE e.student_id = ? ORDER BY c.code""", (student_id, student_id))
    out = []
    for r in rows:
        pct = round(100 * r["attended"] / r["sessions"], 1) if r["sessions"] else 0.0
        out.append({**dict(r), "percent": pct, "low": r["sessions"] > 0 and pct < threshold})
    return out


def course_sessions(course_id):
    return query("""SELECT s.*, r.name AS room,
                           (SELECT COUNT(*) FROM attendance a WHERE a.session_id = s.id) AS present,
                           (SELECT COUNT(*) FROM enrollments e WHERE e.course_id = s.course_id) AS enrolled,
                           (SELECT ROUND(AVG(people), 1) FROM occupancy o WHERE o.session_id = s.id) AS camera_avg
                    FROM sessions s LEFT JOIN classrooms r ON r.id = s.classroom_id
                    WHERE s.course_id = ? ORDER BY s.started_at DESC""", (course_id,))
