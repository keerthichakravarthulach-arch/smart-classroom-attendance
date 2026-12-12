"""Smart Classroom Attendance and Occupancy Analytics - Flask application."""
import os
import secrets
import socket

from flask import Flask

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lan_ip():
    """IP address of this computer on the local network, so phones can open the QR link."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def create_app(test_config=None):
    app = Flask(__name__)
    secret_file = os.path.join(ROOT, "instance", "secret_key.txt")
    os.makedirs(os.path.dirname(secret_file), exist_ok=True)
    if not os.path.exists(secret_file):
        with open(secret_file, "w") as f:
            f.write(secrets.token_hex(32))
    with open(secret_file) as f:
        secret_key = f.read().strip()
    app.config.update(
        SECRET_KEY=secret_key,
        DATABASE=os.environ.get("ATTENDANCE_DB", os.path.join(ROOT, "instance", "attendance.db")),
        COUNTER_MODEL=os.environ.get("COUNTER_MODEL", os.path.join(ROOT, "models", "head_yolov8n.onnx")),
        UPLOAD_DIR=os.path.join(ROOT, "data", "videos"),
        PUBLIC_BASE_URL=os.environ.get("PUBLIC_BASE_URL"),  # e.g. http://192.168.1.20:5000 (auto-detected if empty)
        PORT=int(os.environ.get("PORT", "5000")),
        MAX_CONTENT_LENGTH=1024 * 1024 * 1024,
        ROOT=ROOT,
    )
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.config["UPLOAD_DIR"], exist_ok=True)

    from app.db import close_db, init_db
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)

    from app import views
    app.register_blueprint(views.bp)
    from app import reports
    app.register_blueprint(reports.bp)

    @app.errorhandler(403)
    def forbidden(_e):
        """Explain which account is needed instead of a bare 'Forbidden' page (all tabs share one login)."""
        from flask import g, render_template, request, session
        names = {"admin": "an admin", "teacher": "a teacher", "student": "a student"}
        roles = getattr(g, "needed_roles", None)
        if roles:
            reason = "This page is for " + " or ".join(names[r] for r in roles) + "."
        else:
            reason = "This course or session belongs to another teacher."
        if request.path.startswith("/checkin/"):
            reason = "This is the student check-in page. Students open it by scanning the QR code on their own phone."
        if request.path.endswith((".json", ".png", ".jpg")):
            return "Forbidden: logged in as another user", 403
        return render_template("forbidden.html", reason=reason, user=session.get("user"),
                               back=request.full_path if request.query_string else request.path), 403

    @app.context_processor
    def inject():
        from flask import session
        return {"me": session.get("user"), "has_page": lambda endpoint: endpoint in app.view_functions}

    return app
