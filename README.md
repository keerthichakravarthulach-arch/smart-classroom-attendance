# Smart Classroom Attendance and Occupancy Analytics
Capstone Project 2026 · Team: Sai Venkat Athikam, Keerthi Chakravarthula, Ranjith kumar Lagu · Instructor: Stephanos Mavromoustakos

A web system that records **who is present** with time-limited **QR check-in** and measures **how many people are
in the room** with a camera and a **YOLO** detector, then shows both on dashboards with charts, warnings and reports.

- Attendance = QR check-in on the student's phone (names). No face recognition.
- Occupancy = people counting with YOLOv8n (a head detector trained on the SCUT-HEAD classroom dataset), from a
  recorded video, an uploaded video or a live camera.
- The two are compared: if 40 students checked in but the camera sees 28 people, the teacher gets a warning.

## Quick start (Windows)
1. Install Python 3.10+ from python.org (tick **"Add python.exe to PATH"**).
2. Optional: put `mall_dataset.zip` and the SCUT-HEAD `.tar` in your **Downloads** folder (used for the test videos
   and the evaluation).
3. Double-click **setup.bat** (once, 5–10 minutes): installs the packages, prepares the datasets and test videos,
   and creates demo users, courses and six weeks of attendance.
4. Double-click **run.bat** → http://localhost:5000 opens. Phones on the same Wi-Fi use the address shown in the window.

| Role | Username | Password |
|---|---|---|
| Admin | admin | password123 |
| Teacher | t.mavro (or t.lee) | password123 |
| Student | s001 … s045 | password123 |

## How to use
- **Teacher:** My courses → *Start attendance* → the QR code appears (it changes every 30 s). Students scan it and
  confirm on their phone. *Start counting* runs the YOLO counter on a video or camera; the live preview shows every
  detected head, and the number is compared with the check-ins.
- **Student:** scans the QR code, logs in once on the phone, confirms; sees own attendance per course.
- **Admin:** users, classrooms, courses and enrolments, settings (QR interval, check-in time, low-attendance
  threshold), analytics for all courses.
- **Reports:** course PDF report, CSV registers per course or session, occupancy CSV.

## The people counter (YOLO)
- Model: YOLOv8n fine-tuned on SCUT-HEAD (850 training / 150 validation images, one class: *head*), exported to
  ONNX and run with OpenCV – no PyTorch or GPU needed in the app (`models/head_yolov8n.onnx`).
- Small heads in the back rows: the image is processed in overlapping tiles (2×2) plus the full image, and the boxes
  are merged with non-maximum suppression.
- Train again: `pip install -r requirements-train.txt`, `python scripts/prepare_dataset.py --tar <scut.tar>`,
  `python scripts/train_yolo.py --epochs 30`
- Measure the accuracy: `python scripts/evaluate_counter.py` → `results/evaluation/`
- Count a video from the command line: `python -m vision.video_counter --video data/videos/classroom_test.mp4`

## Project structure
```
run.py                     starts the web app
app/__init__.py            Flask application
app/db.py                  SQLite database (users, courses, sessions, attendance, occupancy, jobs, settings)
app/attendance.py          sessions, rotating QR tokens, check-in rules, statistics
app/occupancy.py           background counting jobs (video / camera)
app/views.py               all pages (admin, teacher, student, check-in)
app/charts.py              charts (matplotlib)
app/reports.py             PDF and CSV reports
vision/yolo_counter.py     YOLO (ONNX) head detector with tiling
vision/video_counter.py    counts people in a video or camera stream
scripts/                   dataset preparation, training, evaluation, test videos, demo data
models/                    trained YOLO models (ONNX)
results/                   training curves and counting accuracy (evaluation)
docs/database_schema.sql   database design
database/attendance_demo.db ready-made demo database (SQLite)
notebooks/                 Week 1 dataset exploration (EDA) notebook
tests/                     automated tests
```

## Results
| Test set | True people (avg) | Mean error | Error % |
|---|---|---|---|
| SCUT-HEAD classroom images (71, never used in training) | 38.3 | 2.6 people | 9.3 % |
| SCUT-HEAD other scenes (79) | 18.8 | 3.2 people | 21.5 % |
Detector on the validation set: precision 0.909, recall 0.841, mAP50 0.906. The head model is made for classroom
cameras; on the Mall overhead shopping-centre camera it misses most people (details in results/evaluation).

## Database
- Engine: SQLite, one file. The design is in `docs/database_schema.sql`.
- `database/attendance_demo.db` is a ready-made copy with demo data only (48 demo users, 3 courses, 36 sessions,
  947 check-ins, occupancy counts). Passwords are stored as hashes; all demo logins use `password123` (table above).
- Use it instead of running the seed script: copy it to `instance\attendance.db`, or start the app with
  `set ATTENDANCE_DB=database\attendance_demo.db` then `python run.py`. Dates are those of the day it was made;
  `python scripts/seed_demo.py --reset` makes fresh data up to today.
- Open it with any SQLite viewer (e.g. DB Browser for SQLite) to inspect the tables.

## Week 1 notebook
`notebooks/Week1_Dataset_EDA.ipynb`: dataset download, exploratory data analysis and preprocessing of the Mall and
SCUT-HEAD datasets.

## Tests
`test.bat` (or `python -m unittest discover tests -v`).
