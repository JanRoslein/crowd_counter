import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TRACKER = str(REPO_ROOT / "trackers" / "bytetrack_person.yaml")


@dataclass
class AnalysisResult:
    unique_count: int
    max_concurrent_in_area: int
    frame_count: int
    duration_seconds: float
    output_video: str
    output_json: str


def _point_in_polygon(point, polygon: np.ndarray) -> bool:
    # polygon: Nx2 float32
    return cv2.pointPolygonTest(polygon, (float(point[0]), float(point[1])), False) >= 0


def _draw_roi(frame, polygon_px: np.ndarray):
    # OpenCV drawing functions require int32 pixel coordinates; polygon_px is float32.
    pts = np.round(polygon_px).astype(np.int32).reshape((-1, 1, 2))
    overlay = frame.copy()
    cv2.fillPoly(overlay, [pts], (0, 120, 255))
    cv2.addWeighted(overlay, 0.18, frame, 0.82, 0, frame)
    cv2.polylines(frame, [pts], isClosed=True, color=(0, 165, 255), thickness=2)
    for i, (x, y) in enumerate(polygon_px):
        cv2.circle(frame, (int(x), int(y)), 5, (0, 165, 255), -1)
        cv2.putText(frame, str(i + 1), (int(x) + 6, int(y) - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)


def run_analysis(
    video_path: str,
    roi_points_norm: List[dict],
    output_video_path: str,
    output_json_path: str,
    model_path: str,
    tracker: str = DEFAULT_TRACKER,
    conf: float = 0.25,
    iou: float = 0.45,
    imgsz: int = 640,
    person_classes: Optional[List[int]] = None,
    progress_cb: Optional[Callable[[int], None]] = None,
) -> AnalysisResult:
    """
    Run person detection+tracking and count unique people entering the ROI.
    ROI is a polygon of 4 normalized points (x,y in [0,1]).
    Counting rule: a track is counted once when its bbox center enters the ROI.

    imgsz: inference resolution; raise for tiny aerial/FPV subjects (e.g. 1280).
    person_classes: class ids treated as person (COCO: [0]; VisDrone fine-tunes: [0, 1]).
    """
    from ultralytics import YOLO  # imported lazily so app can boot without model for non-worker paths

    model_path_p = Path(model_path)
    if not model_path_p.exists():
        raise FileNotFoundError(
            f"YOLO weights not found at '{model_path}'. "
            "Download the model weights to the weights/ directory (see README)."
        )

    model = YOLO(str(model_path_p))

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError("Could not open normalized video for analysis.")

    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    duration = (total_frames / fps) if fps > 0 else 0.0

    polygon_px = np.array(
        [[p["x"] * width, p["y"] * height] for p in roi_points_norm], dtype=np.float32
    )

    out_path = Path(output_video_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(out_path), fourcc, fps, (width, height))
    if not writer.isOpened():
        cap.release()
        raise RuntimeError("Could not create output video writer.")

    unique_ids = set()
    max_concurrent = 0
    frame_idx = 0
    per_frame = []

    try:
        # stream=True keeps memory bounded
        results = model.track(
            source=str(video_path),
            stream=True,
            tracker=tracker,
            conf=conf,
            iou=iou,
            imgsz=imgsz,
            classes=person_classes if person_classes is not None else [0],  # person
            persist=True,
            verbose=False,
        )

        for result in results:
            frame = result.orig_img
            if frame is None:
                # fallback read (shouldn't happen with ultralytics stream)
                ok, frame = cap.read()
                if not ok:
                    break
            frame_idx += 1
            in_area_now = 0

            boxes = result.boxes
            if boxes is not None and len(boxes) > 0:
                xyxy = boxes.xyxy.cpu().numpy()
                ids = boxes.id.cpu().numpy().astype(int) if boxes.id is not None else np.array([-1] * len(xyxy))
                confs = boxes.conf.cpu().numpy() if boxes.conf is not None else np.zeros(len(xyxy))

                for (x1, y1, x2, y2), tid, c in zip(xyxy, ids, confs):
                    x1i, y1i, x2i, y2i = map(int, [x1, y1, x2, y2])
                    cx = (x1 + x2) / 2.0
                    cy = (y1 + y2) / 2.0
                    inside = _point_in_polygon((cx, cy), polygon_px)
                    if inside and tid != -1:
                        unique_ids.add(int(tid))
                        in_area_now += 1

                    color = (0, 200, 0) if inside else (180, 180, 180)
                    cv2.rectangle(frame, (x1i, y1i), (x2i, y2i), color, 2)
                    label = f"ID {tid}" if tid != -1 else "person"
                    label += f" {c:.2f}"
                    cv2.putText(frame, label, (x1i, max(20, y1i - 7)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
                    cv2.circle(frame, (int(cx), int(cy)), 3, color, -1)

            max_concurrent = max(max_concurrent, in_area_now)

            _draw_roi(frame, polygon_px)
            # HUD
            hud_lines = [
                f"Unique in area: {len(unique_ids)}",
                f"In area now: {in_area_now}",
                f"Frame: {frame_idx}/{total_frames or '?'}",
            ]
            y = 28
            for line in hud_lines:
                cv2.putText(frame, line, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 3, cv2.LINE_AA)
                cv2.putText(frame, line, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
                y += 30

            writer.write(frame)

            if frame_idx % 10 == 0 or frame_idx == total_frames:
                per_frame.append({"frame": frame_idx, "unique_in_area": len(unique_ids), "in_area_now": in_area_now})

            if progress_cb and total_frames > 0 and frame_idx % 5 == 0:
                pct = min(99, int(frame_idx * 100 / total_frames))
                progress_cb(pct)

    finally:
        cap.release()
        writer.release()

    result = AnalysisResult(
        unique_count=len(unique_ids),
        max_concurrent_in_area=max_concurrent,
        frame_count=frame_idx,
        duration_seconds=duration,
        output_video=str(out_path),
        output_json=str(output_json_path),
    )

    summary = {
        "unique_count": result.unique_count,
        "max_concurrent_in_area": result.max_concurrent_in_area,
        "frame_count": result.frame_count,
        "duration_seconds": result.duration_seconds,
        "fps": fps,
        "roi_points_norm": roi_points_norm,
        "samples": per_frame,
        "model_path": str(model_path),
        "tracker": tracker,
        "confidence": conf,
        "iou": iou,
        "imgsz": imgsz,
        "person_classes": person_classes if person_classes is not None else [0],
    }
    json_path = Path(output_json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(summary, indent=2))

    return result
