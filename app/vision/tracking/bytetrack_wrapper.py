from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import yaml
from ultralytics.trackers.byte_tracker import BYTETracker


class _TrackerResults:
    """
    Minimal results-like object for Ultralytics BYTETracker.
    """

    def __init__(self, xyxy: np.ndarray, conf: np.ndarray, cls: np.ndarray) -> None:
        self.xyxy = xyxy.astype(np.float32)
        self.conf = conf.astype(np.float32)
        self.cls = cls.astype(np.float32)

    @property
    def xywh(self) -> np.ndarray:
        if len(self.xyxy) == 0:
            return np.empty((0, 4), dtype=np.float32)

        x1 = self.xyxy[:, 0]
        y1 = self.xyxy[:, 1]
        x2 = self.xyxy[:, 2]
        y2 = self.xyxy[:, 3]

        w = x2 - x1
        h = y2 - y1
        cx = x1 + (w / 2.0)
        cy = y1 + (h / 2.0)

        return np.stack([cx, cy, w, h], axis=1).astype(np.float32)

    def __len__(self) -> int:
        return len(self.xyxy)

    def __getitem__(self, item) -> "_TrackerResults":
        return _TrackerResults(
            xyxy=self.xyxy[item],
            conf=self.conf[item],
            cls=self.cls[item],
        )


class ByteTrackWrapper:
    def __init__(self, tracker_config_path: str, frame_rate: int = 30) -> None:
        self.tracker_config_path = str(tracker_config_path)
        self.frame_rate = int(frame_rate)

        args = self._load_tracker_args(self.tracker_config_path)
        self.tracker = BYTETracker(args, frame_rate=self.frame_rate)

    def _load_tracker_args(self, tracker_config_path: str) -> SimpleNamespace:
        path = Path(tracker_config_path)

        if not path.exists():
            raise FileNotFoundError(f"ByteTrack config not found: {tracker_config_path}")

        with path.open("r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}

        args = {
            "tracker_type": cfg.get("tracker_type", "bytetrack"),
            "track_high_thresh": float(cfg.get("track_high_thresh", 0.25)),
            "track_low_thresh": float(cfg.get("track_low_thresh", 0.1)),
            "new_track_thresh": float(cfg.get("new_track_thresh", 0.25)),
            "track_buffer": int(cfg.get("track_buffer", 30)),
            "match_thresh": float(cfg.get("match_thresh", 0.8)),
            "fuse_score": bool(cfg.get("fuse_score", True)),
        }

        return SimpleNamespace(**args)

    def update(self, detections: list[dict], frame_shape) -> list[dict]:
        if not detections:
            return []

        xyxy = []
        conf = []
        cls = []

        for d in detections:
            xyxy.append([
                float(d["x1"]),
                float(d["y1"]),
                float(d["x2"]),
                float(d["y2"]),
            ])
            conf.append(float(d["confidence"]))
            cls.append(float(d.get("class_id", 0)))

        results = _TrackerResults(
            xyxy=np.asarray(xyxy, dtype=np.float32),
            conf=np.asarray(conf, dtype=np.float32),
            cls=np.asarray(cls, dtype=np.float32),
        )

        tracks = self.tracker.update(results, img=None)

        output = []
        for t in tracks:
            parsed = self._parse_track_row(t)
            if parsed is not None:
                output.append(parsed)

        return output

    def _parse_track_row(self, t) -> dict | None:
        """
        Support both:
        - object-style tracks with .tlbr / .track_id / .score
        - ndarray/list rows like [x1, y1, x2, y2, track_id, score, cls, ...]
        """
        # Object-style
        if hasattr(t, "tlbr"):
            x1, y1, x2, y2 = map(int, t.tlbr)
            return {
                "track_id": int(getattr(t, "track_id", -1)),
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "confidence": float(getattr(t, "score", 0.0)),
            }

        # ndarray / list style
        row = np.asarray(t).reshape(-1)
        if row.size < 5:
            return None

        x1 = int(row[0])
        y1 = int(row[1])
        x2 = int(row[2])
        y2 = int(row[3])

        # Most common Ultralytics/ByteTrack ndarray layout:
        # [x1, y1, x2, y2, track_id, score, cls, idx]
        track_id = int(row[4]) if row.size >= 5 else -1
        confidence = float(row[5]) if row.size >= 6 else 0.0

        return {
            "track_id": track_id,
            "x1": x1,
            "y1": y1,
            "x2": x2,
            "y2": y2,
            "confidence": confidence,
        }