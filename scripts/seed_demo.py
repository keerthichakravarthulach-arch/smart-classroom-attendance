"""Fill the database with demo data: users, classrooms, courses, enrolments and
six weeks of past sessions with attendance and camera readings.

    python scripts/seed_demo.py           (adds demo data, keeps the database if it exists)
    python scripts/seed_demo.py --reset   (deletes the database first)

Logins created (password for everyone: password123)
    admin        admin
    teachers     t.mavro, t.lee
    students     s001 ... s045
"""
import argparse
import os
import random
import secrets
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from werkzeug.security import generate_password_hash  # noqa: E402

from app import create_app  # noqa: E402
from app.db import connect  # noqa: E402

FIRST = ["Aarav", "Maya", "Liam", "Sofia", "Noah", "Ava", "Ethan", "Zara", "Lucas", "Emma", "Omar", "Priya", "Daniel",
         "Chloe", "Ryan", "Aisha", "Leo", "Grace", "Arjun", "Mia", "Samuel", "Nora", "Hassan", "Ella", "Kevin", "Isla",
         "Ravi", "Lily", "Mateo", "Hana", "Adam", "Sara", "Victor", "Amara", "Jacob", "Leah", "Kenji", "Ruby", "Ali",
         "Julia", "Felix", "Anya", "Owen", "Ivy", "Marco"]
LAST = ["Patel", "Johnson", "Khan", "Garcia", "Smith", "Nguyen", "Brown", "Ali", "Martin", "Lopez", "Chen", "Reddy",
        "Wilson", "Kim", "Davis", "Hussain", "Clark", "Singh", "Lewis", "Ahmed", "Walker", "Rao", "Young", "Hill", "Scott"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--weeks", type=int, default=6)
    args = ap.parse_args()
    random.seed(7)
    app = create_app()
    path = app.config["DATABASE"]
    if args.reset and os.path.exists(path):
        con = connect(path)
        for t in ["occupancy", "attendance", "jobs", "sessions", "enrollments", "courses", "classrooms", "users"]:
            con.execute(f"DELETE FROM {t}")
        con.execute("DELETE FROM sqlite_sequence")
        con.commit()
        con.close()
    con = connect(path)
    pw = generate_password_hash("password123")

    def add_user(username, name, role, no=None):
        con.execute("INSERT OR IGNORE INTO users(username, password_hash, full_name, role, student_no, email) VALUES (?,?,?,?,?,?)",
                    (username, pw, name, role, no, f"{username}@university.edu"))
        return con.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]

    add_user("admin", "System Administrator", "admin")
    t1 = add_user("t.mavro", "Dr. S. Mavro", "teacher")
    t2 = add_user("t.lee", "Prof. Anna Lee", "teacher")
    students = [add_user(f"s{i:03d}", f"{FIRST[i - 1]} {random.choice(LAST)}", "student", f"2026{i:04d}") for i in range(1, 46)]

    rooms = {}
    for name, cap in [("Room A101", 45), ("Lab B204", 30), ("Hall C010", 80)]:
        con.execute("INSERT OR IGNORE INTO classrooms(name, capacity) VALUES (?,?)", (name, cap))
        rooms[name] = con.execute("SELECT id FROM classrooms WHERE name=?", (name,)).fetchone()["id"]
    courses = []
    for code, title, tid, room, members in [
        ("CS401", "Capstone Project", t1, "Room A101", students[:40]),
        ("CS320", "Database Systems", t1, "Lab B204", students[10:38]),
        ("CS210", "Web Development", t2, "Hall C010", students[5:45]),
    ]:
        con.execute("INSERT OR IGNORE INTO courses(code, title, teacher_id, classroom_id) VALUES (?,?,?,?)", (code, title, tid, rooms[room]))
        cid = con.execute("SELECT id FROM courses WHERE code=?", (code,)).fetchone()["id"]
        for s in members:
            con.execute("INSERT OR IGNORE INTO enrollments(course_id, student_id) VALUES (?,?)", (cid, s))
        courses.append((cid, members, rooms[room]))

    # each student gets a personal "habit" so some fall below the 75% threshold
    habit = {s: random.choice([0.97, 0.93, 0.9, 0.88, 0.85, 0.82, 0.78, 0.72, 0.6, 0.45]) for s in students}
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    start_day = today - timedelta(weeks=args.weeks)
    for ci, (cid, members, room) in enumerate(courses):
        days = [0, 2] if ci != 2 else [1, 3]  # Mon/Wed or Tue/Thu
        hour = [10, 13, 15][ci]
        d = start_day
        while d < today:
            if d.weekday() in days:
                t0 = d.replace(hour=hour)
                week_factor = 1.0 - 0.04 * ((d - start_day).days // 7 % 3)  # small dips over the weeks
                cur = con.execute("INSERT INTO sessions(course_id, classroom_id, started_at, expires_at, closed_at, secret, created_by) VALUES (?,?,?,?,?,?,?)",
                                  (cid, room, t0.strftime("%Y-%m-%d %H:%M:%S"), (t0 + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S"),
                                   (t0 + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S"), secrets.token_hex(16), t1 if ci < 2 else t2))
                sid = cur.lastrowid
                present = [s for s in members if random.random() < habit[s] * week_factor]
                for s in present:
                    at = t0 + timedelta(seconds=random.randint(20, 540))
                    con.execute("INSERT INTO attendance(session_id, student_id, checked_in_at, method) VALUES (?,?,?,?)",
                                (sid, s, at.strftime("%Y-%m-%d %H:%M:%S"), "qr"))
                # camera readings every 2 minutes for 60 minutes: students + teacher, some arrive late / leave early
                extra = random.choice([0, 0, 0, 1, -2, 3])  # occasional mismatch (proxy check-ins or no-shows)
                for k in range(31):
                    ramp = min(1.0, 0.55 + k * 0.1) if k < 5 else (0.93 if k > 27 else 1.0)
                    people = max(0, (len(present) + 1 + extra) * ramp + random.gauss(0, 1.2))
                    con.execute("INSERT INTO occupancy(session_id, classroom_id, recorded_at, people, source) VALUES (?,?,?,?,?)",
                                (sid, room, (t0 + timedelta(minutes=2 * k)).strftime("%Y-%m-%d %H:%M:%S"), round(people, 1), "demo"))
            d += timedelta(days=1)
    con.commit()
    n = con.execute("SELECT COUNT(*) n FROM sessions").fetchone()["n"]
    con.close()
    print(f"Demo data ready: {len(students)} students, {len(courses)} courses, {n} sessions.")
    print("Log in as admin / t.mavro / s001 with password: password123")


if __name__ == "__main__":
    main()
