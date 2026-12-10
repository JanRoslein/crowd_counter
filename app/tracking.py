import json
import subprocess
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


# ---------------------------------------------------------------------------
# Model cache: the Celery worker is a persistent single-process consumer, so
# keeping the loaded YOLO model avoids a ~1-3s disk load + GPU transfer per job.
# Keyed by resolved path; invalidated when the file's mtime changes.
# ---------------------------------------------------------------------------
_MODEL_CACHE: dict[str, tuple[float, object]] = {}


def _load_model(model_path: Path):
    from ultralytics import YOLO  # imported lazily so app can boot without model for non-worker paths

    key = str(model_path)
    mtime = model_path.stat().st_mtime
    cached = _MODEL_CACHE.get(key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    model = YOLO(key)
    _MODEL_CACHE.clear()  # keep at most one model resident (GPU memory)
    _MODEL_CACHE[key] = (mtime, model)
    return model


# ---------------------------------------------------------------------------
# Result video writer.
# Default: pipe raw BGR frames into ffmpeg and encode H.264 — browser-playable
# in Chrome/Firefox and ~8x smaller than the old cv2 "mp4v" output.
# Set RESULT_WRITER=cv2 to fall back to cv2.VideoWriter (debugging/A-B).
# ---------------------------------------------------------------------------
class _FFmpegPipeWriter:
    def __init__(self, out_path: Path, fps: float, width: int, height: int):
        from .video import pick_h264_encoder

        enc_name, enc_args = pick_h264_encoder()
        self._out_path = out_path
        self._proc = subprocess.Popen(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{width}x{height}", "-r", f"{fps:.6f}",
                "-i", "-",
                "-an",
                "-c:v", enc_name, *enc_args,
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(out_path),
            ],
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if self._proc.stdin is None or self._proc.stderr is None:
            raise RuntimeError("Failed to start ffmpeg encoder pipe.")
        self._stdin = self._proc.stdin
        self._stderr = self._proc.stderr
        self._width = width
        self._height = height

    def write(self, frame: np.ndarray) -> None:
        if frame.shape[:2] != (self._height, self._width):
            raise RuntimeError(
                f"Frame size {frame.shape[1]}x{frame.shape[0]} does not match expected "
                f"{self._width}x{self._height}; cannot pipe to ffmpeg."
            )
        self._stdin.write(np.ascontiguousarray(frame, dtype=np.uint8).tobytes())

    def release(self) -> None:
        proc = self._proc
        if proc.poll() is not None and proc.returncode != 0:
            err = (self._stderr.read() or b"").decode(errors="replace")
            raise RuntimeError(f"ffmpeg encoder failed: {err[-2000:]}")
        try:
            self._stdin.close()
        except BrokenPipeError:
            pass
        # stdin closed -> ffmpeg finishes and exits; drain stderr, then reap.
        # (communicate() is NOT usable here: it would flush the closed stdin.)
        stderr_data = self._stderr.read()
        try:
            rc = proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise RuntimeError("ffmpeg encoder timed out during finalization.")
        if rc != 0:
            err = (stderr_data or b"").decode(errors="replace")
            self._out_path.unlink(missing_ok=True)  # partial file without moov atom is unplayable
            raise RuntimeError(f"ffmpeg encoder failed (rc={rc}): {err[-2000:]}")
        if not self._out_path.exists() or self._out_path.stat().st_size == 0:
            self._out_path.unlink(missing_ok=True)
            raise RuntimeError("ffmpeg produced an empty output video.")


class _CV2Writer:
    """Legacy cv2.VideoWriter path (RESULT_WRITER=cv2). Output is mp4v — not browser-playable."""

    def __init__(self, out_path: Path, fps: float, width: int, height: int):
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        self._writer = cv2.VideoWriter(str(out_path), fourcc, fps, (width, height))
        if not self._writer.isOpened():
            raise RuntimeError("Could not create output video writer.")

    def write(self, frame: np.ndarray) -> None:
        self._writer.write(frame)

    def release(self) -> None:
        self._writer.release()


def _make_writer(out_path: Path, fps: float, width: int, height: int):
    import os

    if os.getenv("RESULT_WRITER", "ffmpeg").lower() == "cv2":
        return _CV2Writer(out_path, fps, width, height)
    return _FFmpegPipeWriter(out_path, fps, width, height)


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
    device: Optional[str] = None,
    half: bool = False,
    max_det: int = 300,
) -> AnalysisResult:
    """
    Run person detection+tracking and count distinct tracked people in the ROI.
    ROI is a polygon of 4 normalized points (x,y in [0,1]).
    Counting rule: ``unique_count`` counts distinct temporary track IDs whose
    bbox center has been inside the ROI in at least one processed frame;
    ``max_concurrent_in_area`` is peak valid tracked people inside in one frame.
    This is not an entry counter, identity matcher, or verified person count.

    imgsz: inference resolution; raise for tiny aerial/FPV subjects (e.g. 1280).
    person_classes: class ids treated as person; default [0, 1] matches the shipped
    VisDrone checkpoint (pedestrian=0, people=1). Must match the checkpoint's class map.
    device: torch device string for ultralytics (None = auto-detect).
    half: FP16 inference (CUDA only; negligible accuracy loss for counting).
    max_det: maximum detections retained per frame before tracking.
    """
    model_path_p = Path(model_path)
    if not model_path_p.exists():
        raise FileNotFoundError(
            f"YOLO weights not found at '{model_path}'. "
            "Download the model weights to the weights/ directory (see README)."
        )

    model = _load_model(model_path_p)

    # Metadata via ffprobe — ultralytics decodes the video itself with stream=True,
    # so we must NOT hold a second cv2.VideoCapture on the same file.
    from .video import video_metadata

    meta = video_metadata(str(video_path))
    if meta is None:
        raise RuntimeError("Could not probe normalized video for analysis (ffprobe failed).")

    fps = meta["fps"] or 25.0
    width = meta["width"]
    height = meta["height"]
    total_frames = meta["total_frames"] or 0
    duration = meta["duration"] or ((total_frames / fps) if fps > 0 else 0.0)

    polygon_px = np.array(
        [[p["x"] * width, p["y"] * height] for p in roi_points_norm], dtype=np.float32
    )

    out_path = Path(output_video_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    writer = _make_writer(out_path, fps, width, height)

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
            classes=person_classes if person_classes is not None else [0, 1],  # VisDrone pedestrian+people
            persist=True,
            verbose=False,
            device=device,
            half=half,
            max_det=max_det,
        )

        for result in results:
            frame = result.orig_img
            if frame is None:
                raise RuntimeError("Ultralytics returned a frameless result mid-stream.")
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

            if frame_idx % 10 == 0 or (total_frames and frame_idx == total_frames):
                per_frame.append({"frame": frame_idx, "unique_in_area": len(unique_ids), "in_area_now": in_area_now})

            if progress_cb and total_frames > 0 and frame_idx % 5 == 0:
                pct = min(99, int(frame_idx * 100 / total_frames))
                progress_cb(pct)

    finally:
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
        "max_det": max_det,
        "person_classes": person_classes if person_classes is not None else [0, 1],
        "device": device or "auto",
        "half": bool(half),
    }
    json_path = Path(output_json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(summary, indent=2))

    return result