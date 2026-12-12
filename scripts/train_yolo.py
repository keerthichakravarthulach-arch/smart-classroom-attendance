"""Train the YOLOv8n head detector on the prepared SCUT-HEAD dataset and export it to ONNX.

Needs:  pip install ultralytics onnx onnxslim     (PyTorch is installed with ultralytics)
Run:    python scripts/train_yolo.py --epochs 30
Output: models/head_yolov8n.onnx (used by the app), runs/head/ (training curves, metrics)

On a laptop CPU one epoch takes about 4-5 minutes; on a GPU (e.g. Google Colab) less than a minute.
"""
import argparse
import json
import shutil
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("--epochs", type=int, default=30)
ap.add_argument("--imgsz", type=int, default=640)
ap.add_argument("--batch", type=int, default=8)
ap.add_argument("--device", default="cpu")
a = ap.parse_args()

data = ROOT / "data" / "scut_yolo" / "data.yaml"
model = YOLO("yolov8n.pt")                          # COCO pre-trained weights, fine-tuned for one class: head
model.train(data=str(data), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=a.device, workers=2,
            project=str(ROOT / "runs"), name="head", exist_ok=True, patience=10, plots=True)
best = YOLO(str(ROOT / "runs" / "head" / "weights" / "best.pt"))
m = best.val(data=str(data), imgsz=a.imgsz, device=a.device)
json.dump({"mAP50": float(m.box.map50), "mAP50_95": float(m.box.map), "precision": float(m.box.mp), "recall": float(m.box.mr)},
          open(ROOT / "models" / "head_metrics.json", "w"), indent=2)
shutil.copy(best.export(format="onnx", imgsz=a.imgsz, opset=12, simplify=True), ROOT / "models" / "head_yolov8n.onnx")
print("Saved models/head_yolov8n.onnx")
