"""
Download model weights to the local weights/ directory.

Usage:
    python scripts/download_weights.py            # fetch the default detector
    python scripts/download_weights.py --force    # re-download even if present

Weights are fetched with plain urllib (no ultralytics/cv2 import needed, so this
script works even before the app dependencies are installed). Each file is
verified as a valid zip archive (PyTorch .pt checkpoints are zips) and its size is
checked; incomplete downloads are retried.

Available weights:
    visdrone-yolov8m.pt  YOLOv8m fine-tuned on VisDrone-DET (aerial/drone footage,
                         tiny objects; trained at imgsz=1280). Classes:
                         pedestrian=0, people=1 -> PERSON_CLASSES=0,1.
                         Source: huggingface.co/dronefreak/visdrone-yolov8m (best.pt)
                         Check model + VisDrone licensing before operational use.

COCO-trained checkpoints (yolo11m/yolov8m) were removed on purpose: on FPV/aerial
crowd footage they return ~2 person boxes/frame at CONFIDENCE=0.25 and miss ~98% of
visible people (verified with vision-model QA), while this fine-tune recovers ~85%.
See README "Model choice" for the measured comparison.
"""
import argparse
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS_DIR = ROOT / "weights"

HF_VISDRONE_YOLOV8M = "https://huggingface.co/dronefreak/visdrone-yolov8m/resolve/main/best.pt"

# name -> (url, min_size_bytes)
WEIGHTS = {
    "visdrone-yolov8m.pt": (HF_VISDRONE_YOLOV8M, 30_000_000),
}

DEFAULT_WEIGHTS = ["visdrone-yolov8m.pt"]


def _is_valid_pt(path: Path) -> bool:
    """A .pt checkpoint is a zip archive; testzip() catches truncated transfers."""
    try:
        with zipfile.ZipFile(path) as zf:
            return zf.testzip() is None
    except (zipfile.BadZipFile, OSError):
        return False


def download(name: str, force: bool = False) -> int:
    url, min_size = WEIGHTS[name]
    dest = WEIGHTS_DIR / name

    if dest.exists() and not force:
        size = dest.stat().st_size
        if size >= min_size and _is_valid_pt(dest):
            print(f"OK {dest.name} already present ({size / 1e6:.1f} MB)")
            return 0
        print(f"{dest.name} is incomplete or corrupt — re-downloading...")

    WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    print(f"Downloading {name} from {url} ...")
    try:
        urllib.request.urlretrieve(url, tmp)
    except Exception as exc:  # noqa: BLE001 — report and continue with other weights
        print(f"ERROR downloading {name}: {exc}", file=sys.stderr)
        tmp.unlink(missing_ok=True)
        return 1

    size = tmp.stat().st_size
    if size < min_size or not _is_valid_pt(tmp):
        print(
            f"ERROR {name}: downloaded file invalid (size {size}, valid zip: "
            f"{_is_valid_pt(tmp)}). Keeping .part for retry.",
            file=sys.stderr,
        )
        return 1

    tmp.replace(dest)
    print(f"Saved {dest} ({size / 1e6:.1f} MB)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--all", action="store_true", help="fetch every available checkpoint")
    selection.add_argument("--only", choices=sorted(WEIGHTS), help="fetch only this checkpoint")
    parser.add_argument("--force", action="store_true", help="re-download even if present")
    args = parser.parse_args()

    if args.only:
        names = [args.only]
    elif args.all:
        names = list(WEIGHTS)
    else:
        names = DEFAULT_WEIGHTS
    rc = 0
    for name in names:
        rc |= download(name, force=args.force)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())