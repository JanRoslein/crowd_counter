import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production")

    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://crowd:crowd@db:5432/crowd_counter",
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
    CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
    CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL)

    UPLOAD_DIR = os.getenv("UPLOAD_DIR", str(BASE_DIR / "uploads"))
    RESULT_DIR = os.getenv("RESULT_DIR", str(BASE_DIR / "results"))
    WEIGHTS_DIR = os.getenv("WEIGHTS_DIR", str(BASE_DIR / "weights"))

    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH_MB", "1024")) * 1024 * 1024
    ALLOWED_EXTENSIONS = {"mp4", "mov", "avi", "mkv", "m4v", "webm"}

    # Model
    # Default detector: YOLOv8m fine-tuned on VisDrone-DET (aerial/drone footage, tiny
    # people). Measured on FPV crowd footage at CONFIDENCE=0.25/IMG_SIZE=1280: ~85% of
    # visible people detected (~90% of boxes on real people) vs ~2% recall for COCO-
    # trained weights, which miss the dense crowd entirely. See README "Model choice".
    YOLO_MODEL_PATH = os.getenv("YOLO_MODEL_PATH", str(BASE_DIR / "weights" / "visdrone-yolov8m.pt"))
    TRACKER_CONFIG = os.getenv("TRACKER_CONFIG", str(BASE_DIR / "trackers" / "bytetrack_person.yaml"))
    CONFIDENCE = float(os.getenv("CONFIDENCE", "0.25"))
    IOU = float(os.getenv("IOU", "0.45"))
    # Maximum detections retained per frame. Dense aerial scenes produce ~250-350 person
    # boxes/frame at CONFIDENCE=0.25; a 300 cap silently truncates them before tracking,
    # so the default is 500.
    MAX_DET = int(os.getenv("MAX_DET", "500"))
    # Inference resolution. The VisDrone checkpoint was trained at imgsz=1280 and FPV
    # people are tiny; 640 loses most of them (measured). ~3-4x compute vs 640.
    IMG_SIZE = int(os.getenv("IMG_SIZE", "1280"))
    # Class ids treated as "person". Must match the checkpoint's class map: the VisDrone
    # fine-tune uses pedestrian=0, people=1 (its vehicle classes are not people).
    PERSON_CLASSES = [int(c) for c in os.getenv("PERSON_CLASSES", "0,1").split(",") if c.strip()]

    # Inference device: "" = ultralytics auto-detect; e.g. "0" (cuda:0), "cpu".
    DEVICE = os.getenv("DEVICE", "") or None
    # FP16 inference on CUDA (~2x throughput, negligible accuracy loss for counting).
    INFERENCE_HALF = os.getenv("INFERENCE_HALF", "1") not in ("0", "", "false", "False")

    # Result video encoding: "ffmpeg" (H.264 pipe, browser-playable) or "cv2" (legacy mp4v).
    RESULT_WRITER = os.getenv("RESULT_WRITER", "ffmpeg")

    # Retention: jobs (and their files) older than this are deleted by
    # scripts/cleanup_expired.py (run via cron/systemd timer; see README).
    RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "30"))
