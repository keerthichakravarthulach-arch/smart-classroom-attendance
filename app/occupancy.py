"""Background occupancy-counting jobs.

A teacher can start counting for a session from:
  - an uploaded video file
  - a sample video in data/videos/ (or the Mall test video)
  - a webcam / CCTV stream (camera index such as 0, or an RTSP/HTTP URL)
The job runs in a background thread and stores one reading every few seconds
in the occupancy table. The latest annotated frame is kept in memory for the
live preview on the session page.
"""
import os
import threading
from datetime import timedelta

from app.attendance import now, ts
from app.db import connect

PREVIEWS = {}          # session_id -> latest JPEG bytes
_STOP = {}             # job_id -> (session_id, threading.Event)


def list_models(root):
    d = os.path.join(root, "models")
    return [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".onnx")] if os.path.isdir(d) else []


def get_counter(model_path):
    """A YOLO counter for one job (every job gets its own network, so jobs can run at the same time)."""
    from vision.video_counter import load_counter
    return load_counter(model_path)


def list_sample_videos(root):
    vids = []
    for folder in (os.path.join(root, "data", "videos"),):
        if os.path.isdir(folder):
            for f in sorted(os.listdir(folder)):
                if f.lower().endswith((".mp4", ".avi", ".mov", ".mkv")):
                    vids.append(os.path.join(folder, f))
    return vids


def start_job(app, session_id, source, every_seconds=2.0, max_seconds=None, model_path=None):
    db_path = app.config["DATABASE"]
    model_path = model_path or app.config["COUNTER_MODEL"]
    con = connect(db_path)
    con.execute("UPDATE jobs SET status='stopped' WHERE session_id=? AND status='running'", (session_id,))
    stop_jobs(session_id)
    cur = con.execute("INSERT INTO jobs(session_id, source, status, started_at) VALUES (?,?,?,?)",
                      (session_id, str(source), "running", ts(now())))
    job_id = cur.lastrowid
    sess = con.execute("SELECT classroom_id FROM sessions WHERE id=?", (session_id,)).fetchone()
    con.commit()
    con.close()
    stop = threading.Event()
    _STOP[job_id] = (session_id, stop)
    src = int(source) if str(source).isdigit() else source
    live = not (isinstance(src, str) and os.path.isfile(src))
    t = threading.Thread(target=_run, args=(db_path, model_path, job_id, session_id, sess["classroom_id"], src, live,
                                            every_seconds, max_seconds, stop), daemon=True)
    t.start()
    return job_id


def stop_jobs(session_id):
    for sid, ev in list(_STOP.values()):
        if sid == session_id:
            ev.set()


def _run(db_path, model_path, job_id, session_id, classroom_id, src, live, every, max_seconds, stop):
    from vision.video_counter import process_video
    con = connect(db_path)
    start = now()
    n = [0]

    def on_reading(t, count):
        at = now() if live else start + timedelta(seconds=t)
        con.execute("INSERT INTO occupancy(session_id, classroom_id, recorded_at, people, source) VALUES (?,?,?,?,?)",
                    (session_id, classroom_id, ts(at), round(count, 2), "camera" if live else "video"))
        n[0] += 1
        con.execute("UPDATE jobs SET readings=? WHERE id=?", (n[0], job_id))
        con.commit()

    def on_preview(jpg):
        PREVIEWS[session_id] = jpg

    try:
        counter = get_counter(model_path)
        process_video(src, counter, every_seconds=every, on_reading=on_reading, on_preview=on_preview,
                      should_stop=stop.is_set, max_seconds=max_seconds)
        status, err = ("stopped" if stop.is_set() else "finished"), None
    except Exception as e:  # report the problem on the dashboard instead of crashing the server
        status, err = "error", str(e)
    con.execute("UPDATE jobs SET status=?, finished_at=?, error=? WHERE id=?", (status, ts(now()), err, job_id))
    con.commit()
    con.close()
    _STOP.pop(job_id, None)
