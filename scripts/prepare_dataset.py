"""Convert the SCUT-HEAD download (Dataset Ninja, Supervisely format) into a YOLO dataset.

    python scripts/prepare_dataset.py --tar "C:\\Users\\you\\Downloads\\scut-head.tar"
    python scripts/prepare_dataset.py --root data/scut_head          (already extracted)

Output: data/scut_yolo/images/{train,val}, data/scut_yolo/labels/{train,val}, data/scut_yolo/data.yaml
Each label line: "0 x_centre y_centre width height" (values 0-1). 85 % of the images are used for training,
15 % for validation (fixed random seed, so the split is always the same).
"""
import argparse
import json
import os
import random
import shutil
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "scut_yolo"


def extract(tar_path, dest):
    """Extract everything that arrived completely (works with a cut-off download)."""
    n = 0
    with tarfile.open(tar_path, "r:*", ignore_zeros=True) as t:
        try:
            for m in t:
                if m.isfile() and ".." not in m.name:
                    t.extract(m, dest, set_attrs=False)
                    n += 1
        except (tarfile.ReadError, EOFError, OSError) as e:
            print("Archive ends early (incomplete download):", e)
    print(n, "files extracted")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tar")
    ap.add_argument("--root", default=str(ROOT / "data" / "scut_head"))
    ap.add_argument("--val", type=float, default=0.15)
    a = ap.parse_args()
    root = Path(a.root)
    if a.tar:
        extract(a.tar, root)
    pairs = []
    for ann in root.rglob("ann/*.json"):
        img = ann.parent.parent / "img" / ann.name[:-5]
        if img.exists():
            try:
                pairs.append((img, json.loads(ann.read_text(encoding="utf-8"))))
            except json.JSONDecodeError:
                pass
    pairs.sort(key=lambda p: p[0].name)
    random.Random(42).shuffle(pairs)
    nval = int(len(pairs) * a.val)
    shutil.rmtree(OUT, ignore_errors=True)
    stats = {"train": 0, "val": 0, "heads": 0}
    for split, subset in (("val", pairs[:nval]), ("train", pairs[nval:])):
        (OUT / "images" / split).mkdir(parents=True, exist_ok=True)
        (OUT / "labels" / split).mkdir(parents=True, exist_ok=True)
        for img, a_ in subset:
            W, H = a_["size"]["width"], a_["size"]["height"]
            lines = []
            for o in a_["objects"]:
                (x1, y1), (x2, y2) = o["points"]["exterior"]
                x1, x2 = sorted((max(0, x1), min(W, x2))); y1, y2 = sorted((max(0, y1), min(H, y2)))
                if x2 - x1 >= 2 and y2 - y1 >= 2:
                    lines.append(f"0 {(x1 + x2) / 2 / W:.6f} {(y1 + y2) / 2 / H:.6f} {(x2 - x1) / W:.6f} {(y2 - y1) / H:.6f}")
            shutil.copy(img, OUT / "images" / split / img.name)
            (OUT / "labels" / split / (img.stem + ".txt")).write_text("\n".join(lines))
            stats[split] += 1; stats["heads"] += len(lines)
    (OUT / "data.yaml").write_text(f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n  0: head\n")
    print(f"YOLO dataset ready: {stats['train']} training images, {stats['val']} validation images, {stats['heads']} heads -> {OUT}")


if __name__ == "__main__":
    main()
