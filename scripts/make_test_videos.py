"""Create test videos for the occupancy counter (data/videos/):
  classroom_test.mp4  SCUT-HEAD validation classroom images, 4 seconds each (with true counts in classroom_test.csv)
  mall_test.mp4       Mall test frames 801-2000 as a 10 fps video
    python scripts/make_test_videos.py
"""
import csv
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "videos"
OUT.mkdir(parents=True, exist_ok=True)
W, H, FPS = 1280, 720, 10

imgs = sorted((ROOT / "data" / "scut_yolo" / "images" / "val").glob("PartA*.jpg"))[:30]
if imgs:
    vw = cv2.VideoWriter(str(OUT / "classroom_test.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    with open(OUT / "classroom_test.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["second_from", "second_to", "image", "true_count"])
        for i, p in enumerate(imgs):
            im = cv2.imread(str(p)); h, w0 = im.shape[:2]; s = min(W / w0, H / h)
            canvas = np.zeros((H, W, 3), np.uint8)
            r = cv2.resize(im, (int(w0 * s), int(h * s)))
            y, x = (H - r.shape[0]) // 2, (W - r.shape[1]) // 2
            canvas[y:y + r.shape[0], x:x + r.shape[1]] = r
            for _ in range(4 * FPS):
                vw.write(canvas)
            lab = ROOT / "data" / "scut_yolo" / "labels" / "val" / (p.stem + ".txt")
            w.writerow([i * 4, i * 4 + 4, p.name, len([l for l in lab.read_text().splitlines() if l.strip()])])
    vw.release()
    print("Saved", OUT / "classroom_test.mp4")

mall = next((ROOT / "data" / "mall_dataset").rglob("frames"), None) if (ROOT / "data" / "mall_dataset").exists() else None
if mall:
    frames = sorted(mall.glob("*.jpg"))[800:2000]
    vw = cv2.VideoWriter(str(OUT / "mall_test.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (640, 480))
    for p in frames:
        vw.write(cv2.imread(str(p)))
    vw.release()
    print("Saved", OUT / "mall_test.mp4")
