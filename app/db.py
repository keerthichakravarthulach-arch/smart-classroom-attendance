"""SQLite database (Python's built-in sqlite3, no extra install).

To move to PostgreSQL later, only this file needs to change.
"""
import os
import sqlite3

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'teacher', 'student')),
    student_no TEXT,
    email TEXT
);
CREATE TABLE IF NOT EXISTS classrooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 40,
    camera_source TEXT
);
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    teacher_id INTEGER REFERENCES users(id),
    classroom_id INTEGER REFERENCES classrooms(id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (course_id, student_id)
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL REFERENCES courses(id) ON DELETE CASCADE,
    classroom_id INTEGER REFERENCES classrooms(id),
    started_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    closed_at TEXT,
    secret TEXT NOT NULL,
    created_by INTEGER REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    checked_in_at TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'qr',
    ip TEXT,
    UNIQUE (session_id, student_id)
);
CREATE TABLE IF NOT EXISTS occupancy (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
    classroom_id INTEGER REFERENCES classrooms(id),
    recorded_at TEXT NOT NULL,
    people REAL NOT NULL,
    source TEXT
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    readings INTEGER DEFAULT 0,
    error TEXT
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_att_session ON attendance(session_id);
CREATE INDEX IF NOT EXISTS idx_occ_session ON occupancy(session_id);
CREATE INDEX IF NOT EXISTS idx_sessions_course ON sessions(course_id);
"""

DEFAULT_SETTINGS = {
    "low_attendance_threshold": "75",   # % below which a student is flagged
    "checkin_minutes": "10",            # how long a QR session stays open
    "qr_rotate_seconds": "30",          # QR code changes every N seconds
    "mismatch_tolerance": "3",          # allowed difference between check-ins and camera count
}


def connect(path):
    con = sqlite3.connect(path, detect_types=0, check_same_thread=False, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = connect(path)
    con.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        con.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    if not con.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        # first start: one administrator account (change the password after logging in)
        from werkzeug.security import generate_password_hash
        con.execute("INSERT INTO users(username, password_hash, full_name, role) VALUES (?, ?, ?, 'admin')",
                    ("admin", generate_password_hash("password123"), "Administrator"))
    con.commit()
    con.close()


def query(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def setting(key, cast=float):
    row = query("SELECT value FROM settings WHERE key = ?", (key,), one=True)
    return cast(row["value"] if row else DEFAULT_SETTINGS[key])
