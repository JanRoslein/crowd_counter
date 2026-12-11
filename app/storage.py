"""File-system helpers for removing per-job artifacts (uploads + results)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


def remove_path(path: Path) -> bool:
    """Best-effort unlink; returns True only if a file was removed.

    Missing files are not an error. OS errors are logged, not raised, so a
    stubborn file never blocks removing the rest of a job's artifacts.
    """
    try:
        Path(path).unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Could not delete %s: %s", path, exc)
        return False


def remove_file(directory: Path, filename: Optional[str]) -> bool:
    """Remove `filename` inside `directory`, refusing paths that escape it."""
    if not filename:
        return False
    root = Path(directory).resolve()
    try:
        target = (root / filename).resolve()
    except OSError:
        return False
    try:
        target.relative_to(root)
    except ValueError:
        logger.warning("Refusing to delete %s outside %s", target, root)
        return False
    return remove_path(target)


def remove_job_files(job, upload_dir: Path, result_dir: Path) -> int:
    """Remove original upload + normalized video + analysis outputs for `job`.

    Returns the number of files actually removed. `job` needs the attributes
    stored_filename / normalized_filename / result_video_filename /
    result_json_filename (AnalysisJob provides them).
    """
    targets = [
        (Path(upload_dir), getattr(job, "stored_filename", None)),
        (Path(result_dir), getattr(job, "normalized_filename", None)),
        (Path(result_dir), getattr(job, "result_video_filename", None)),
        (Path(result_dir), getattr(job, "result_json_filename", None)),
    ]
    removed = 0
    for directory, filename in targets:
        if remove_file(directory, filename):
            removed += 1
    return removed
