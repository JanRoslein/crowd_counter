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
    YOLO_MODEL_PATH = os.getenv("YOLO_MODEL_PATH", str(BASE_DIR / "weights" / "yolov8m.pt"))
    TRACKER_CONFIG = os.getenv("TRACKER_CONFIG", str(BASE_DIR / "trackers" / "bytetrack_person.yaml"))
    CONFIDENCE = float(os.getenv("CONFIDENCE", "0.25"))
    IOU = float(os.getenv("IOU", "0.45"))
