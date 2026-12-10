# Crowd Counter (FPV Drone Footage)

A Python/Flask web app for counting and tracking people in FPV drone video. Upload a video, mark a 4-point counting area, and the system detects and tracks people (YOLO + ByteTrack; optional BoT-SORT) and reports which unique temporary person tracks were observed inside the area.

Built for clear, operator-friendly use (police/officers): simple workflow, large controls, and an annotated result video.

## Features

- **Auth:** register / login / logout (Flask-Login, password hashing).
- **Video upload:** common formats accepted (`mp4`, `mov`, `avi`, `mkv`, `m4v`, `webm`). Backend normalizes uploads to a browser-safe H.264 MP4 with ffmpeg.
- **Area selection:** draw a **4-point polygon** on the video preview and drag points to adjust (rectangle quick-set included).
- **People detection + tracking:** YOLO11m (person class, bbox) + ByteTrack multi-object tracking; optional BoT-SORT and VisDrone checkpoints.
- **Counting:** unique temporary person tracks observed inside the marked area (plus max concurrent in area); not verified identities or entry counts. Annotated result video and JSON report.
- **Stack:** Flask + Postgres + Redis + Celery worker. All Python.
- **Local weights:** model weights are stored in `weights/` and loaded from disk (no runtime download).

## Project layout

```
app/
  __init__.py        # app factory, db/login init
  config.py          # env config
  models.py          # User, AnalysisJob (Postgres)
  routes.py          # login/register/upload/job routes
  tasks.py           # Celery task (normalize + analyze)
  video.py           # ffmpeg normalize/probe
  tracking.py        # person detection + ByteTrack/BoT-SORT + ROI counting
  templates/         # Jinja UI
  static/            # CSS/JS (ROI canvas + polling)
scripts/download_weights.py
weights/             # local model weights (gitignored)
uploads/             # uploaded videos (gitignored)
results/             # normalized + annotated outputs (gitignored)
docker-compose.yml
Dockerfile
environment.yml
requirements.txt
```

## 1) Conda environment (local/dev)

```bash
conda env create -f environment.yml
conda activate crowd-counter
```

The env includes Python 3.11, ffmpeg, and the app dependencies. For GPU inference, install the appropriate PyTorch build for your CUDA version (see pytorch.org) after activating the env.

**CPU-only inference:** make sure a CPU PyTorch build is installed (no CUDA needed). Either create the env without GPU PyTorch and run:

```bash
conda activate crowd-counter
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt numpy==1.26.4
```

or simply rely on CPU execution — Ultralytics falls back to CPU when `torch.cuda.is_available()` is `False`. Uninstall `opencv-python` in favor of `opencv-python-headless` if both got installed. The pipeline runs on CPU; it is just slower (roughly 0.4 s/frame at 1440p on a typical 8-core machine).

## 2) Model weights (local)

Download the detector weights once into `weights/` (required before running analysis):

```bash
conda activate crowd-counter
python scripts/download_weights.py          # default: yolo11m.pt (COCO person)
python scripts/download_weights.py --all    # + VisDrone fine-tune for aerial footage
```

This saves `weights/yolo11m.pt` (Ultralytics YOLO11m, COCO person). The worker loads
this file from disk. The script is dependency-free (plain urllib) and verifies zip
integrity of each checkpoint.

**Model choice / accuracy tuning (env vars only, no code changes):**
- `YOLO_MODEL_PATH` — detector weights. Default `weights/yolo11m.pt`. For aerial/FPV
  footage with tiny people, use the VisDrone-fine-tuned `weights/visdrone-yolo11m.pt`
  (trained on VisDrone2019-DET; mAP@50 48.0 / F1 53.3 on that hard aerial benchmark).
- `PERSON_CLASSES` — class ids counted as person. COCO models: `0` (default). The
  VisDrone fine-tune has two person classes (`pedestrian=0`, `people=1`) → set `0,1`.
- `IMG_SIZE` — inference resolution, default `640`. Raise to `1280` for tiny top-down
  subjects (~3-4x slower, much better recall on small people).
- `CONFIDENCE` — detection threshold. Default `0.25`.
- `DEVICE` / `INFERENCE_HALF` — inference device (empty = auto) and FP16 on CUDA
  (~2x throughput, negligible accuracy loss for counting; default on).
- `RESULT_WRITER` — `ffmpeg` (default): annotated output is H.264 via an ffmpeg pipe,
  browser-playable and compact. `cv2`: legacy mp4v writer (debugging only).

**Recommended settings per footage type (measured on this repo's test clips):**

| Footage | YOLO_MODEL_PATH | PERSON_CLASSES | CONFIDENCE | Notes |
|---|---|---|---|---|
| Normal / oblique aerial, people clearly visible | `weights/yolo11m.pt` (default) | `0` (default) | `0.25` (default) | ~22-32 fps @1080p on RTX 5070 Ti |
| Top-down / nadir drone, tiny people | `weights/visdrone-yolo11m.pt` | `0,1` | `0.7` | Precision-first: COCO models detect ~nothing here; at conf 0.7 every box is a real person (no false positives on cars/markings), but the count is a conservative lower bound, not a full census. Lower conf (0.25-0.5) raises recall but duplicates/ID-switching inflate unique counts badly in dense crowds. |

Counts from nadir FPV footage are assistive estimates only — verify critical numbers
manually (see Counting rule above).

## 3) Run with Docker (recommended: Flask + Postgres + Redis + worker)

1. Copy env file and set a real secret:

```bash
cp .env.example .env
# edit .env and set SECRET_KEY
```

2. Model weights are baked into the image at build time. To use your own weights,
   place them in `weights/` before building; otherwise the build downloads the
   official Ultralytics weights automatically.

3. Build and start:

```bash
docker compose up --build
```

Services:
- web: http://localhost:5000 (Flask/Gunicorn)
- worker: Celery worker (processes jobs)
- db: Postgres 16
- redis: Redis 7

Uploads and results are bind-mounted from the project folder. Model weights are
baked into the image, so the containers work without the host `weights/` folder.

## 4) Run locally without Docker (dev)

You still need Postgres + Redis running, and ffmpeg installed.

```bash
conda activate crowd-counter
cp .env.example .env
# set DATABASE_URL / REDIS_URL to your local services, set SECRET_KEY
python scripts/download_weights.py

# terminal 1 - web
flask --app wsgi:app run --debug

# terminal 2 - worker
celery -A app.tasks.celery worker --loglevel=info --concurrency=1
```

## Usage

1. Create an account and sign in.
2. Upload a drone video (mp4/mov/avi/mkv/webm). Tip: MP4 H.264 works best.
3. Mark the counting area by clicking 4 points on the preview (drag to adjust). Use "Use rectangle" for a quick start.
4. Click **Start analysis**. The job runs in the background (normalize -> detect/track -> count).
5. Open the job to see progress, the unique-people count, and the annotated video/report.

## Counting rule

- **Unique in area:** number of distinct temporary track IDs whose bounding-box center has been inside the marked polygon in at least one processed frame. Once inside, an ID remains counted for that job; leaving and re-entering does not add another count. It is **not** an entry count, verified identity, or count across jobs. People outside the selected area are ignored for counting (they are still shown in annotated output in grey); inside boxes without a temporary ID do not contribute.
- **Max in area at once:** peak number of valid tracked people inside the area in any single processed frame.
- **Area selection:** any 4-point polygon (not just a rectangle); points are normalized to the video frame, so ROI works at any resolution.
- **Tracker:** ByteTrack is the default, with shipped person-tuned `trackers/bytetrack_person.yaml`. Its thresholds (`track_high_thresh=0.25`, `new_track_thresh=0.3`, `track_low_thresh=0.1`, `track_buffer=60`, `fuse_score=false`) are lower than stock Ultralytics defaults for lower-confidence aerial people. `CONFIDENCE=0.25`. Override `TRACKER_CONFIG`.
- **Optional BoT-SORT:** shipped `trackers/botsort_person.yaml`, camera-motion compensation, no appearance ReID in the first comparison. Set `TRACKER_CONFIG=trackers/botsort_person.yaml` (Docker: `/app/trackers/botsort_person.yaml`); evaluate IDF1/HOTA, ID switches, false positives, runtime, and counting error before adopting it.
- **Dense scenes:** `MAX_DET` raises Ultralytics' per-frame detection cap (default 300; test e.g. 500); `IMG_SIZE` raises inference resolution (e.g. 1280). More boxes are not proof of better accuracy.
- Counts are assistive; verify critical numbers manually.

## Optional dense-aerial evaluation

A licensed, short aerial test clip is committed at `tests/fixtures/aerial_crowd/video.mp4`, with source and transformation details in `SOURCE.md`. **It has no verified per-person ground truth**, so it is a reproducible smoke test, not an accuracy benchmark.

A candidate evaluated on this clip is [`dronefreak/visdrone-yolov8m`](https://huggingface.co/dronefreak/visdrone-yolov8m), with ByteTrack and BoT-SORT. Fetch it with:

```bash
python scripts/download_weights.py --only visdrone-yolov8m.pt
```

Example overrides for a **held-out accuracy test**, not a recommendation to switch:

```dotenv
YOLO_MODEL_PATH=/app/weights/visdrone-yolov8m.pt
PERSON_CLASSES=0,1       # pedestrian + people; not vehicle classes
IMG_SIZE=1280
CONFIDENCE=0.25          # tune only on separate validation footage
IOU=0.45                 # tune separately
MAX_DET=500
TRACKER_CONFIG=/app/trackers/botsort_person.yaml
```

On one no-ground-truth smoke clip, full-frame output changed as follows (CPU, 4.13 s, 62 frames, `CONFIDENCE=.25`, `IOU=.45`, `IMG_SIZE`/`imgsz` as shown, `MAX_DET` as shown):

| Candidate | Unique | Max at once | Runtime |
|---|---:|---:|---:|
| YOLOv8m + ByteTrack, `imgsz=640`, `max_det=300`, classes `[0]` | 11 | 7 | 30.9 s |
| VisDrone YOLOv8m + ByteTrack, `imgsz=1280`, `max_det=500`, classes `[0,1]` | 849 | 430 | 117.6 s |
| VisDrone YOLOv8m + BoT-SORT, `imgsz=1280`, `max_det=500`, classes `[0,1]` | 981 | 438 | 128.4 s |

**More output boxes can be recovered people or false positives; BoT-SORT changes IDs; neither result proves better accuracy.** Evaluate TP/FP/FN, counting error, `unique_count`, `max_concurrent`, IDF1/HOTA, ID switches, runtime, false-positive rates, and disagreement against manually verified frames on scenes matching real use. Check **model and VisDrone licensing**, including noncommercial restrictions, before police/operational deployment. The current default model remains YOLO11m; no model switch is implied.

## Notes / limits

- The default model is YOLO11m (COCO `person`). For aerial/FPV footage with tiny people, use the VisDrone fine-tune (`YOLO_MODEL_PATH=weights/visdrone-yolo11m.pt`, `PERSON_CLASSES=0,1`) and/or raise `IMG_SIZE=1280`. For very dense crowds or unusual angles, consider a larger/fine-tuned model (swap the weights file and `YOLO_MODEL_PATH`).
- Processing time depends on video length/resolution and CPU/GPU. The worker runs with concurrency 1 by default.
- `MAX_CONTENT_LENGTH_MB` controls upload size (default 1024 MB).
- For GPU in Docker, use an NVIDIA base image / runtime and install the matching CUDA PyTorch wheels.
- **Retention:** uploads/results accumulate on disk. Run `python scripts/cleanup_expired.py` (add `--dry-run` to preview) on a schedule to delete jobs and their files older than `RETENTION_DAYS` (default 30). Example cron: `17 3 * * * cd /app && python scripts/cleanup_expired.py`.

## Security

- Set a strong `SECRET_KEY` in `.env`.
- Put the app behind HTTPS/reverse proxy in production.
- Uploaded videos may contain sensitive footage; protect the host and storage accordingly.
