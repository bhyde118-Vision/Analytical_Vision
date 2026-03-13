from __future__ import annotations

from typing import Any

from app.vision.detection.model_loader import load_yolo_model


class YoloDetector:
    def __init__(
        self,
        model_path: str,
        confidence_threshold: float = 0.25,
        device: str = "cpu",
        imgsz: int = 640,
        target: str = "human",
        min_area: int = 0,
        max_area: int = 999999999,
    ) -> None:
        self.model_path = model_path
        self.confidence_threshold = float(confidence_threshold)
        self.device = device
        self.imgsz = int(imgsz)
        self.target = target
        self.min_area = int(min_area)
        self.max_area = int(max_area)

        self.model = load_yolo_model(model_path)

        # COCO class 0 = person
        self.person_class_id = 0

    def detect(self, frame: Any) -> list[dict]:
        results = self.model.predict(
            source=frame,
            conf=self.confidence_threshold,
            device=self.device,
            imgsz=self.imgsz,
            verbose=False,
        )

        detections: list[dict] = []

        if not results:
            return detections

        result = results[0]
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            return detections

        for box in boxes:
            cls_id = int(box.cls[0].item()) if box.cls is not None else -1
            conf = float(box.conf[0].item()) if box.conf is not None else 0.0

            if self.target == "human" and cls_id != self.person_class_id:
                continue

            xyxy = box.xyxy[0].tolist()
            x1, y1, x2, y2 = [int(v) for v in xyxy]

            width = max(0, x2 - x1)
            height = max(0, y2 - y1)
            area = width * height

            if area < self.min_area:
                continue

            if area > self.max_area:
                continue

            detections.append(
                {
                    "class_id": cls_id,
                    "confidence": conf,
                    "x1": x1,
                    "y1": y1,
                    "x2": x2,
                    "y2": y2,
                    "width": width,
                    "height": height,
                    "area": area,
                    "label": "person" if cls_id == self.person_class_id else f"class_{cls_id}",
                }
            )

        return detections