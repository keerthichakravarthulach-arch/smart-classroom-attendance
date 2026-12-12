"""People counting with YOLO.

The model is a YOLOv8n head detector trained on the SCUT-HEAD classroom dataset (scripts/train_yolo.py) and
exported to ONNX, so the application only needs OpenCV to run it (no PyTorch, no GPU).
Counting heads instead of whole bodies works better in a classroom, where students sit behind desks and hide
each other: usually the head is the only part the camera can see.

Small heads in the back rows are found more reliably with tiling: the image is cut into overlapping tiles,
each tile is run through the model, and the boxes are merged with non-maximum suppression.
"""
import os

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_MODEL = os.path.join(ROOT, "models", "head_yolov8n.onnx")


class YoloCounter:
    def __init__(self, model_path=DEFAULT_MODEL, conf=0.35, iou=0.45, imgsz=640, tiles=1, class_id=None):
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Model not found: {model_path}")
        self.net = cv2.dnn.readNetFromONNX(model_path)
        self.conf, self.iou, self.imgsz, self.tiles, self.class_id = conf, iou, imgsz, tiles, class_id
        self.model_name = os.path.basename(model_path)

    # ---------- one image (or tile) through the network
    def _infer(self, img):
        h, w = img.shape[:2]
        s = self.imgsz / max(h, w)
        nh, nw = int(round(h * s)), int(round(w * s))
        canvas = np.full((self.imgsz, self.imgsz, 3), 114, np.uint8)        # letterbox: keep the aspect ratio
        canvas[:nh, :nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
        blob = cv2.dnn.blobFromImage(canvas, 1 / 255.0, (self.imgsz, self.imgsz), swapRB=True, crop=False)
        self.net.setInput(blob)
        out = self.net.forward()                    # (1, 4 + classes, 8400)
        out = np.squeeze(out, 0).T                  # (8400, 4 + classes)
        scores = out[:, 4:]
        if self.class_id is not None:
            conf = scores[:, self.class_id]
        else:
            conf = scores.max(axis=1)
        keep = conf >= self.conf
        b, conf = out[keep, :4], conf[keep]
        x1 = (b[:, 0] - b[:, 2] / 2) / s
        y1 = (b[:, 1] - b[:, 3] / 2) / s
        x2 = (b[:, 0] + b[:, 2] / 2) / s
        y2 = (b[:, 1] + b[:, 3] / 2) / s
        return np.stack([x1, y1, x2, y2], 1), conf

    def detect(self, frame):
        """Returns an array of boxes [x1, y1, x2, y2, score] in frame pixels."""
        h, w = frame.shape[:2]
        boxes, scores = [], []
        if self.tiles <= 1:
            b, c = self._infer(frame)
            boxes.append(b); scores.append(c)
        else:
            n = self.tiles
            tw, th = int(w / n * 1.25), int(h / n * 1.25)            # 25 % overlap
            for i in range(n):
                for j in range(n):
                    x0 = min(int(i * w / n), w - tw) if n > 1 else 0
                    y0 = min(int(j * h / n), h - th) if n > 1 else 0
                    x0, y0 = max(0, x0), max(0, y0)
                    b, c = self._infer(frame[y0:y0 + th, x0:x0 + tw])
                    b[:, [0, 2]] += x0; b[:, [1, 3]] += y0
                    boxes.append(b); scores.append(c)
            b, c = self._infer(frame)                                # the full image catches large heads
            boxes.append(b); scores.append(c)
        boxes, scores = np.concatenate(boxes), np.concatenate(scores)
        if len(boxes) == 0:
            return np.zeros((0, 5), np.float32)
        xywh = np.stack([boxes[:, 0], boxes[:, 1], boxes[:, 2] - boxes[:, 0], boxes[:, 3] - boxes[:, 1]], 1)
        idx = cv2.dnn.NMSBoxes(xywh.tolist(), scores.tolist(), self.conf, self.iou)
        idx = np.array(idx).reshape(-1)
        out = np.concatenate([boxes[idx], scores[idx, None]], 1)
        out[:, [0, 2]] = out[:, [0, 2]].clip(0, w); out[:, [1, 3]] = out[:, [1, 3]].clip(0, h)
        return out.astype(np.float32)

    def count(self, frame):
        boxes = self.detect(frame)
        return len(boxes), boxes


def draw_boxes(frame, boxes, count, label="People"):
    """Boxes and the count on a copy of the frame (for the live preview and output videos)."""
    out = frame.copy()
    thick = max(1, frame.shape[1] // 600)
    for x1, y1, x2, y2, _ in boxes:
        cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), (60, 220, 60), thick)
    text = f"{label}: {count:.0f}"
    (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)
    cv2.rectangle(out, (10, 10), (24 + tw, 24 + th + 6), (20, 20, 20), -1)
    cv2.putText(out, text, (17, 20 + th), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2, cv2.LINE_AA)
    return out
