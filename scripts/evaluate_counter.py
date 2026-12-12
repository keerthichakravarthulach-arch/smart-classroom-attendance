"""Measure how accurately the YOLO counter counts people.

    python scripts/evaluate_counter.py
Uses the validation images of SCUT-HEAD (data/scut_yolo/images/val, never used for training) and, if present,
the test frames of the Mall dataset (data/mall_dataset, frames 801-2000). Writes results/evaluation/:
summary.json, per_image.csv, scatter.png, examples.png
"""
import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from vision.yolo_counter import YoloCounter, draw_boxes  # noqa: E402

OUT = ROOT / "results" / "evaluation"


def iou(a, b):
    x1, y1 = np.maximum(a[0], b[:, 0]), np.maximum(a[1], b[:, 1])
    x2, y2 = np.minimum(a[2], b[:, 2]), np.minimum(a[3], b[:, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1]) - inter + 1e-9)


def match(pred, gt, thr=0.5):
    """Greedy matching: true positives, false positives, false negatives."""
    used = np.zeros(len(gt), bool); tp = 0
    for p in pred[np.argsort(-pred[:, 4])] if len(pred) else []:
        if not len(gt):
            break
        o = iou(p, gt); o[used] = 0
        j = int(o.argmax())
        if o[j] >= thr:
            used[j] = True; tp += 1
    return tp, len(pred) - tp, len(gt) - tp


def scut_val():
    for img in sorted((ROOT / "data" / "scut_yolo" / "images" / "val").glob("*.jpg")):
        lab = ROOT / "data" / "scut_yolo" / "labels" / "val" / (img.stem + ".txt")
        im = cv2.imread(str(img)); H, W = im.shape[:2]
        rows = [list(map(float, l.split()[1:])) for l in lab.read_text().splitlines() if l.strip()] if lab.exists() else []
        gt = np.array([[(x - w / 2) * W, (y - h / 2) * H, (x + w / 2) * W, (y + h / 2) * H] for x, y, w, h in rows]).reshape(-1, 4)
        yield img.name, ("A" if img.name.startswith("PartA") else "B"), im, gt


def mall_frames(step):
    root = ROOT / "data" / "mall_dataset"
    gtf = next(root.rglob("mall_gt.mat"), None) if root.exists() else None
    if not gtf:
        return
    from scipy.io import loadmat
    counts = loadmat(gtf)["count"].ravel()
    frames = sorted((gtf.parent / "frames").glob("*.jpg"))
    for i in range(800, min(2000, len(frames)), step):
        yield frames[i].name, "Mall", cv2.imread(str(frames[i])), int(counts[i])


def stats(err, truth):
    err, truth = np.array(err, float), np.array(truth, float)
    return {"images": int(len(err)), "mean_true": round(float(truth.mean()), 1), "MAE": round(float(np.abs(err).mean()), 2),
            "RMSE": round(float(np.sqrt((err ** 2).mean())), 2), "MAPE_%": round(float((np.abs(err) / np.maximum(truth, 1)).mean() * 100), 1),
            "bias": round(float(err.mean()), 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=str(ROOT / "models" / "head_yolov8n.onnx"))
    ap.add_argument("--coco", default=str(ROOT / "models" / "yolov8n_coco.onnx"))
    ap.add_argument("--mall-step", type=int, default=20)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    configs = [("head model, whole image", YoloCounter(a.model, tiles=1)), ("head model, 2x2 tiles", YoloCounter(a.model, tiles=2))]
    if os.path.exists(a.coco):
        configs.append(("COCO person model (baseline)", YoloCounter(a.coco, tiles=2, class_id=0)))
    rows, summary = [], {}
    for name, counter in configs:
        res = {"A": [[], [], []], "B": [[], [], []]}; det = {"A": [0, 0, 0], "B": [0, 0, 0]}; t0 = time.time(); n = 0
        for fname, part, im, gt in scut_val():
            boxes = counter.detect(im); n += 1
            res[part][0].append(len(boxes) - len(gt)); res[part][1].append(len(gt))
            if "COCO" not in name:
                tp, fp, fn = match(boxes, gt)
                d = det[part]; d[0] += tp; d[1] += fp; d[2] += fn
            rows.append([name, part, fname, len(gt), len(boxes)])
        speed = (time.time() - t0) / max(n, 1)
        summary[name] = {"seconds_per_image": round(speed, 3)}
        for part in ("A", "B"):
            if res[part][1]:
                s = stats(res[part][0], res[part][1])
                tp, fp, fn = det[part]
                if tp + fp:
                    s.update({"precision": round(tp / (tp + fp), 3), "recall": round(tp / max(tp + fn, 1), 3)})
                summary[name][f"SCUT Part {part} ({'classroom' if part == 'A' else 'internet'})"] = s
        mall = [[], []]
        for fname, part, im, truth in mall_frames(a.mall_step):
            c = len(counter.detect(im)); mall[0].append(c - truth); mall[1].append(truth)
            rows.append([name, "Mall", fname, truth, c])
        if mall[1]:
            summary[name]["Mall (shopping centre)"] = stats(*mall)
        print(name, json.dumps(summary[name], indent=1))
    json.dump(summary, open(OUT / "summary.json", "w"), indent=2)
    with open(OUT / "per_image.csv", "w", newline="") as f:
        w = csv.writer(f); w.writerow(["model", "dataset", "image", "true_count", "predicted_count"]); w.writerows(rows)

    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    best = configs[1][0]
    fig, ax = plt.subplots(1, 2, figsize=(10, 4))
    for i, part in enumerate(["A", "Mall"]):
        m = 1
        for model, color in [(best, "#7B1E3A"), (configs[-1][0], "#2E86AB")]:
            if part == "A" and model != best:
                continue
            pts = np.array([[r[3], r[4]] for r in rows if r[0] == model and r[1] == part])
            if len(pts):
                ax[i].scatter(pts[:, 0], pts[:, 1], s=14, alpha=0.6, color=color, label=model)
                m = max(m, pts.max() * 1.05)
        ax[i].plot([0, m], [0, m], "k--", lw=1)
        if part == "Mall":
            ax[i].legend(frameon=False, fontsize=8)
        ax[i].set(xlabel="True number of people", ylabel="Counted by YOLO", title="SCUT-HEAD classroom images" if part == "A" else "Mall video frames")
        ax[i].spines[["top", "right"]].set_visible(False)
    plt.tight_layout(); plt.savefig(OUT / "scatter.png", dpi=150); plt.close()

    ex = [x for x in scut_val() if x[1] == "A"]
    ex = sorted(ex, key=lambda x: len(x[3]))
    picks = [ex[len(ex) // 2], ex[int(len(ex) * 0.9)]]
    counter = configs[1][1]
    tiles = []
    for fname, part, im, gt in picks:
        b = counter.detect(im)
        v = draw_boxes(im, b, len(gt), label=f"YOLO {len(b)} / true")
        tiles.append(cv2.resize(v, (800, int(800 * v.shape[0] / v.shape[1]))))
    hmax = max(t.shape[0] for t in tiles)
    tiles = [cv2.copyMakeBorder(t, 0, hmax - t.shape[0], 0, 10, cv2.BORDER_CONSTANT, value=(255, 255, 255)) for t in tiles]
    cv2.imwrite(str(OUT / "examples.jpg"), np.hstack(tiles))
    print("Saved", OUT)


if __name__ == "__main__":
    main()
