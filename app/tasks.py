import json
import os
import time
from datetime import datetime
from pathlib import Path

from celery import Celery

from .config import Config

# Minimum seconds between progress commits during analysis (throttles DB writes;
# status transitions still commit immediately via set_progress).
PROGRESS_COMMIT_INTERVAL_S = float(os.getenv("PROGRESS_COMMIT_INTERVAL_S", "2.0"))


def make_celery() -> Celery:
    broker = os.getenv("CELERY_BROKER_URL", Config.CELERY_BROKER_URL)
    backend = os.getenv("CELERY_RESULT_BACKEND", Config.CELERY_RESULT_BACKEND)
    celery = Celery("crowd_counter", broker=broker, backend=backend)
    celery.conf.update(
        task_track_started=True,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="UTC",
        enable_utc=True,
    )
    return celery


celery = make_celery()


class JobDeleted(Exception):
    """The analysis job was removed (e.g. user pressed Remove); stop silently."""


@celery.task(name="app.tasks.process_video_job")
def process_video_job(job_id: int) -> None:
    # Import inside task to avoid side effects on import
    from . import create_app, db
    from .models import AnalysisJob
    from .storage import remove_path
    from .tracking import run_analysis
    from .video import normalize_to_mp4

    app = create_app()
    with app.app_context():
        job = db.session.get(AnalysisJob, job_id)
        if not job:
            return

        upload_dir = Path(app.config["UPLOAD_DIR"])
        result_dir = Path(app.config["RESULT_DIR"])
        upload_dir.mkdir(parents=True, exist_ok=True)
        result_dir.mkdir(parents=True, exist_ok=True)

        input_path = upload_dir / job.stored_filename
        normalized_name = f"{Path(job.stored_filename).stem}_normalized.mp4"
        normalized_path = result_dir / normalized_name
        output_video_name = f"{Path(job.stored_filename).stem}_result.mp4"
        output_json_name = f"{Path(job.stored_filename).stem}_result.json"
        output_video_path = result_dir / output_video_name
        output_json_path = result_dir / output_json_name

        def job_exists() -> bool:
            """Check the DB directly (not the session identity map) for the job row."""
            query = db.session.query(AnalysisJob.id).filter(AnalysisJob.id == job_id)
            return query.scalar() is not None

        def raise_if_deleted() -> None:
            if not job_exists():
                raise JobDeleted

        def remove_generated_files() -> None:
            """Drop artifacts this run created once the job itself is gone."""
            for path in (normalized_path, output_video_path, output_json_path, input_path):
                remove_path(path)

        def set_progress(progress: int, status: str = None):
            raise_if_deleted()
            job.progress = int(progress)
            if status:
                job.status = status
            db.session.commit()

        try:
            raise_if_deleted()
            job.status = "processing"
            job.progress = 1
            job.error_message = None
            db.session.commit()

            # Step 1: normalize video (skipped when upload is already browser-safe MP4/H.264)
            set_progress(5, "normalizing")
            converted = normalize_to_mp4(str(input_path), str(normalized_path))
            raise_if_deleted()
            job.normalized_filename = normalized_name
            db.session.commit()

            # Step 2: run detection+tracking+counting
            set_progress(10, "analyzing")
            roi_points = json.loads(job.roi_json)

            last_commit = {"t": time.monotonic(), "pct": job.progress}

            def on_progress(pct: int):
                # map 0-100 analysis progress into 10-95 overall; commit only when the
                # percent actually changed AND the throttle interval elapsed, to avoid
                # hammering Postgres with a commit every few frames.
                raise_if_deleted()
                overall = min(95, max(job.progress, 10 + int(pct * 0.85)))
                now = time.monotonic()
                if overall == last_commit["pct"] and now - last_commit["t"] < PROGRESS_COMMIT_INTERVAL_S:
                    return
                job.progress = overall
                db.session.commit()
                last_commit["t"] = now
                last_commit["pct"] = overall

            result = run_analysis(
                video_path=str(normalized_path),
                roi_points_norm=roi_points,
                output_video_path=str(output_video_path),
                output_json_path=str(output_json_path),
                model_path=app.config["YOLO_MODEL_PATH"],
                tracker=app.config["TRACKER_CONFIG"],
                conf=app.config["CONFIDENCE"],
                iou=app.config["IOU"],
                imgsz=app.config["IMG_SIZE"],
                person_classes=app.config["PERSON_CLASSES"],
                progress_cb=on_progress,
                device=app.config.get("DEVICE"),
                half=bool(app.config.get("INFERENCE_HALF")),
                max_det=int(app.config.get("MAX_DET", 300)),
            )

            raise_if_deleted()
            job.result_video_filename = output_video_name
            job.result_json_filename = output_json_name
            job.unique_count = result.unique_count
            job.max_concurrent_in_area = result.max_concurrent_in_area
            job.frame_count = result.frame_count
            job.duration_seconds = result.duration_seconds
            job.status = "completed"
            job.progress = 100
            job.completed_at = datetime.utcnow()
            db.session.commit()

        except JobDeleted:
            db.session.rollback()
            remove_generated_files()
            return
        except Exception as exc:
            db.session.rollback()
            if not job_exists():
                # Job was removed while processing; drop generated files, nothing to mark failed.
                remove_generated_files()
                return
            job = db.session.get(AnalysisJob, job_id)
            if job is None:
                remove_generated_files()
                return
            job.status = "failed"
            job.error_message = str(exc)[:4000]
            job.progress = min(job.progress or 0, 99)
            db.session.commit()
