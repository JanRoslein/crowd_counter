"""
Download the YOLOv8m person-detection weights to the local weights/ directory.

Usage:
    python scripts/download_weights.py

This downloads the official Ultralytics YOLOv8m pretrained weights once and stores
them locally so the app never needs to download models at runtime.
"""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS_DIR = ROOT / "weights"
DEST = WEIGHTS_DIR / "yolov8m.pt"


def main():
    WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
    if DEST.exists() and DEST.stat().st_size > 10_000_000:
        print(f"Weights already present: {DEST} ({DEST.stat().st_size / 1e6:.1f} MB)")
        return 0

    print("Downloading YOLOv8m weights (one-time)...")
    try:
        from ultralytics import YOLO

        model = YOLO("yolov8m.pt")  # downloads to cache if needed
        # ultralytics stores the file in cwd or cache; find and copy
        candidate = Path("yolov8m.pt")
        if candidate.exists():
            shutil.move(str(candidate), str(DEST))
        else:
            # fallback: export reference by saving
            import urllib.request

            url = "https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8m.pt"
            print(f"Fetching from {url} ...")
            urllib.request.urlretrieve(url, DEST)
    except Exception as exc:
        print(f"Automatic download via ultralytics failed: {exc}")
        print("Trying direct download...")
        import urllib.request

        url = "https://github.com/ultralytics/assets/releases/download/v8.2.0/yolov8m.pt"
        urllib.request.urlretrieve(url, DEST)

    if not DEST.exists() or DEST.stat().st_size < 10_000_000:
        print("ERROR: weight file missing or too small.", file=sys.stderr)
        return 1

    print(f"Saved: {DEST} ({DEST.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
