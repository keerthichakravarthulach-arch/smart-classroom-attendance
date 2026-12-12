"""Run the YOLO people counter over a video file or a webcam.

Used by the web app (background occupancy jobs) and from the command line:
  python -m vision.video_counter --video data/videos/classroom_test.mp4 --out results/annotated.mp4
  python -m vision.video_counter --webcam 0
"""
import argparse
import os
import time

import cv2

from vision.yolo_counter import DEFAULT_MODEL, YoloCounter, draw_boxes


def load_counter(path=None, tiles=None):
    path = path or os.environ.get("COUNTER_MODEL") or DEFAULT_MODEL
    coco = "coco" in os.path.basename(path)               # the standard COCO model: count only class 0 (person)
    return YoloCounter(path, tiles=tiles if tiles is not None else int(os.environ.get("COUNTER_TILES", 2)),
                       class_id=0 if coco else None)


def process_video(source, counter, every_seconds=2.0, out_path=None, on_reading=None, on_preview=None,
                  should_stop=None, max_seconds=None, smooth=3):
    """Count people in a video.

    source         path to a video file, or an int / URL for a webcam or IP camera
    every_seconds  how often a frame is counted and a reading stored
    on_reading     callback(t_seconds, count) for every reading
    on_preview     callback(jpeg_bytes) with the latest annotated frame
    smooth         the stored count is the average of the last N readings (removes flicker)
    Returns a list of (t_seconds, count).
    """
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video source: {source}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 10.0
    if fps <= 0 or fps > 120:
        fps = 10.0
    live = not (isinstance(source, str) and os.path.isfile(source))
    start, frame_idx, next_t = time.time(), 0, 0.0
    readings, recent, writer = [], [], None
    while True:
        if should_stop and should_stop():
            break
        ok, frame = cap.read()
        if not ok:
            break
        t = (time.time() - start) if live else frame_idx / fps
        frame_idx += 1
        if max_seconds and t > max_seconds:
            break
        if t < next_t and not out_path:
            continue
        count, boxes = counter.count(frame)
        if t >= next_t:
            recent = (recent + [count])[-smooth:]
            smoothed = sum(recent) / len(recent)
            readings.append((round(t, 2), round(smoothed, 2)))
            if on_reading:
                on_reading(t, smoothed)
            if on_preview:
                ok2, jpg = cv2.imencode(".jpg", draw_boxes(frame, boxes, count), [cv2.IMWRITE_JPEG_QUALITY, 80])
                if ok2:
                    on_preview(jpg.tobytes())
            next_t += every_seconds
        if out_path:
            annotated = draw_boxes(frame, boxes, count)
            if writer is None:
                h, w = annotated.shape[:2]
                writer = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
            writer.write(annotated)
    cap.release()
    if writer is not None:
        writer.release()
    return readings


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video")
    ap.add_argument("--webcam", type=int)
    ap.add_argument("--model")
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--out")
    a = ap.parse_args()
    source = a.webcam if a.webcam is not None else a.video
    for t, c in process_video(source, load_counter(a.model), every_seconds=a.every, out_path=a.out,
                              on_reading=lambda t, c: print(f"{t:7.1f}s  {c:5.1f} people")):
        pass


if __name__ == "__main__":
    main()
