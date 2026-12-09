"""
Delete analysis jobs (and their files) older than RETENTION_DAYS.

Fulfils the data-removal promise on the /privacy page and keeps uploads/,
results/ from growing forever. Safe to run repeatedly (idempotent).

Usage:
    python scripts/cleanup_expired.py            # delete expired jobs
    python scripts/cleanup_expired.py --dry-run  # list what would be deleted

Suggested cron (daily at 03:17):
    17 3 * * * cd /app && /usr/local/bin/python scripts/cleanup_expired.py >> /var/log/crowd-counter-cleanup.log 2>&1
"""
import argparse
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import create_app, db  # noqa: E402
from app.models import AnalysisJob  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Delete expired analysis jobs and their files.")
    parser.add_argument("--dry-run", action="store_true", help="Only list what would be deleted.")
    args = parser.parse_args()

    app = create_app()
    retention_days = int(os.getenv("RETENTION_DAYS", "30"))
    cutoff = datetime.utcnow() - timedelta(days=retention_days)

    upload_dir = Path(app.config["UPLOAD_DIR"])
    result_dir = Path(app.config["RESULT_DIR"])

    with app.app_context():
        expired = (
            AnalysisJob.query.filter(AnalysisJob.created_at < cutoff)
            .filter(AnalysisJob.status.in_(["completed", "failed", "cancelled"]))
            .all()
        )
        if not expired:
            print(f"No jobs older than {retention_days} days (cutoff {cutoff:%Y-%m-%d}).")
            return 0

        removed_files = 0
        for job in expired:
            files = [
                upload_dir / job.stored_filename,
                result_dir / (job.normalized_filename or ""),
                result_dir / (job.result_video_filename or ""),
                result_dir / (job.result_json_filename or ""),
            ]
            if args.dry_run:
                print(f"[dry-run] would delete job #{job.id} ({job.original_filename}, {job.status})")
                for f in files:
                    if f.name and f.exists():
                        print(f"          file: {f}")
                continue

            for f in files:
                if f.name and f.exists():
                    try:
                        f.unlink()
                        removed_files += 1
                    except OSError as exc:
                        print(f"WARN: could not delete {f}: {exc}", file=sys.stderr)
            db.session.delete(job)

        if args.dry_run:
            print(f"[dry-run] {len(expired)} job(s) would be deleted.")
            return 0

        db.session.commit()
        print(f"Deleted {len(expired)} expired job(s) and {removed_files} file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())