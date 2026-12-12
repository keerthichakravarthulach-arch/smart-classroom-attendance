"""Automated tests. Run with:  python -m unittest discover tests -v   (or: pytest)"""
import os
import re
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from werkzeug.security import generate_password_hash  # noqa: E402

from app import create_app  # noqa: E402
from app import attendance as att  # noqa: E402
from app.db import connect  # noqa: E402


class AttendanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.app = create_app({"DATABASE": os.path.join(self.tmp, "t.db"), "TESTING": True,
                               "PUBLIC_BASE_URL": "http://test.local"})
        con = connect(self.app.config["DATABASE"])
        pw = generate_password_hash("pw")
        con.execute("DELETE FROM users")  # remove the default admin created on first start
        con.execute("DELETE FROM sqlite_sequence WHERE name = 'users'")
        for u, r in [("teach", "teacher"), ("stud", "student"), ("other", "student"), ("admin", "admin")]:
            con.execute("INSERT INTO users(username,password_hash,full_name,role) VALUES (?,?,?,?)", (u, pw, u.title(), r))
        con.execute("INSERT INTO classrooms(name,capacity) VALUES ('R1', 30)")
        con.execute("INSERT INTO courses(code,title,teacher_id,classroom_id) VALUES ('C1','Course',1,1)")
        con.execute("INSERT INTO enrollments VALUES (1, 2)")  # stud enrolled, other not
        con.commit()
        con.close()
        self.client = self.app.test_client()

    def login(self, user):
        return self.client.post("/login", data={"username": user, "password": "pw"})

    def start(self, minutes=10):
        with self.app.app_context():
            return att.start_session(1, 1, minutes)

    # ---- core rules
    def test_valid_checkin_and_duplicate(self):
        sid = self.start()
        with self.app.app_context():
            s = att.get_session(sid)
            att.check_in(sid, 2, att.current_token(s))
            with self.assertRaisesRegex(att.CheckInError, "already"):
                att.check_in(sid, 2, att.current_token(s))

    def test_expired_session_rejected(self):
        sid = self.start()
        with self.app.app_context():
            s = att.get_session(sid)
            later = att.now().replace(year=att.now().year + 1)
            with self.assertRaisesRegex(att.CheckInError, "expired"):
                att.check_in(sid, 2, att.current_token(s), at=later)

    def test_closed_session_rejected(self):
        sid = self.start()
        with self.app.app_context():
            att.close_session(sid)
            s = att.get_session(sid)
            with self.assertRaisesRegex(att.CheckInError, "expired or been closed"):
                att.check_in(sid, 2, att.current_token(s))

    def test_wrong_or_old_token_rejected(self):
        sid = self.start()
        with self.app.app_context():
            s = att.get_session(sid)
            with self.assertRaisesRegex(att.CheckInError, "QR code has changed"):
                att.check_in(sid, 2, "000000000000")
            old = att.make_token(s["secret"], att._window() - 10)
            self.assertFalse(att.token_valid(s, old))
            prev = att.make_token(s["secret"], att._window() - 1)
            self.assertTrue(att.token_valid(s, prev))

    def test_not_enrolled_rejected(self):
        sid = self.start()
        with self.app.app_context():
            s = att.get_session(sid)
            with self.assertRaisesRegex(att.CheckInError, "not enrolled"):
                att.check_in(sid, 3, att.current_token(s))

    def test_percentages_and_low_flag(self):
        with self.app.app_context():
            for i in range(4):
                sid = att.start_session(1, 1, 10)
                if i < 2:
                    s = att.get_session(sid)
                    att.check_in(sid, 2, att.current_token(s))
            st = att.course_student_stats(1)[0]
            self.assertEqual(st["percent"], 50.0)
            self.assertTrue(st["low"])  # 50% < 75%

    def test_mismatch_warning(self):
        sid = self.start()
        with self.app.app_context():
            s = att.get_session(sid)
            att.check_in(sid, 2, att.current_token(s))
            con = connect(self.app.config["DATABASE"])
            con.execute("INSERT INTO occupancy(session_id, classroom_id, recorded_at, people) VALUES (?,?,?,?)",
                        (sid, 1, att.ts(att.now()), 12))
            con.commit()
            con.close()
            self.assertIn("camera counts about 12", att.session_summary(sid)["mismatch"])

    # ---- web flow
    def test_web_flow_teacher_qr_student_checkin(self):
        self.login("teach")
        r = self.client.post("/course/1/start")
        sid = int(r.headers["Location"].rstrip("/").split("/")[-1])
        self.assertEqual(self.client.get(f"/session/{sid}/qr.png").mimetype, "image/png")
        url = self.client.get(f"/session/{sid}/status.json").get_json()["checkin_url"]
        path = re.sub(r"^https?://[^/]+", "", url)
        self.client.get("/logout")
        self.assertEqual(self.client.get(path).status_code, 302)  # must log in first
        self.login("stud")
        self.assertIn(b"Check in now", self.client.get(path).data)
        self.assertIn(b"You are checked in", self.client.post(path).data)
        self.assertIn(b"already checked in", self.client.post(path).data)
        self.client.get("/logout")
        self.login("teach")
        d = self.client.get(f"/session/{sid}/status.json").get_json()
        self.assertEqual(d["summary"]["present"], 1)
        self.assertIn(b"Present", self.client.get(f"/reports/session/{sid}.csv").data)
        self.assertEqual(self.client.get("/reports/course/1/report.pdf").mimetype, "application/pdf")

    def test_student_cannot_open_teacher_pages(self):
        self.login("stud")
        self.assertEqual(self.client.get("/teacher").status_code, 403)
        self.assertEqual(self.client.get("/admin").status_code, 403)

    def test_all_pages_load(self):
        self.start()
        self.login("admin")
        for p in ["/admin", "/admin/users", "/admin/courses", "/admin/classrooms", "/admin/settings", "/analytics",
                  "/course/1", "/session/1", "/course/1/chart/trend.png", "/course/1/chart/occupancy.png",
                  "/course/1/chart/students.png", "/analytics/trend.png", "/reports/course/1/register.csv"]:
            self.assertEqual(self.client.get(p).status_code, 200, p)


class CounterTests(unittest.TestCase):
    MODEL = os.path.join(ROOT, "models", "head_yolov8n.onnx")
    VAL = os.path.join(ROOT, "data", "scut_yolo", "images", "val")

    @unittest.skipUnless(os.path.exists(MODEL), "YOLO model not found")
    def test_counter_on_synthetic_image(self):
        import numpy as np
        from vision.yolo_counter import YoloCounter
        n, boxes = YoloCounter(self.MODEL).count(np.full((480, 640, 3), 128, np.uint8))
        self.assertEqual(n, 0)                       # an empty grey image has no heads
        self.assertEqual(boxes.shape[1], 5)

    @unittest.skipUnless(os.path.exists(MODEL) and os.path.isdir(VAL), "model or SCUT-HEAD validation images not prepared")
    def test_counter_accuracy_on_classroom_images(self):
        import cv2
        from vision.yolo_counter import YoloCounter
        counter = YoloCounter(self.MODEL, tiles=2)
        errors = []
        for name in sorted(os.listdir(self.VAL))[:12]:
            lab = os.path.join(ROOT, "data", "scut_yolo", "labels", "val", os.path.splitext(name)[0] + ".txt")
            with open(lab) as fh:
                truth = len([l for l in fh.read().splitlines() if l.strip()])
            errors.append(abs(len(counter.detect(cv2.imread(os.path.join(self.VAL, name)))) - truth) / max(truth, 1))
        self.assertLess(sum(errors) / len(errors), MAX_RELATIVE_ERROR)

    @unittest.skipUnless(os.path.exists(MODEL) and os.path.exists(os.path.join(ROOT, "data", "videos", "classroom_test.mp4")), "test video not prepared")
    def test_video_counting(self):
        from vision.video_counter import load_counter, process_video
        readings = process_video(os.path.join(ROOT, "data", "videos", "classroom_test.mp4"), load_counter(self.MODEL),
                                 every_seconds=4, max_seconds=12)
        self.assertGreaterEqual(len(readings), 3)
        self.assertTrue(all(c > 0 for _, c in readings))


MAX_RELATIVE_ERROR = 0.20


if __name__ == "__main__":
    unittest.main()
