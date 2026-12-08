# Crowd Counter (FPV Drone Footage)

A Python/Flask web app for counting and tracking people in FPV drone video. Upload a video, mark a 4-point counting area, and the system detects and tracks people (YOLOv8 + ByteTrack) and reports how many unique people entered the area.

Built for clear, operator-friendly use (police/officers): simple workflow, large controls, and an annotated result video.

## Features

- **Auth:** register / login / logout (Flask-Login, password hashing).
- **Video upload:** common formats accepted (`mp4`, `mov`, `avi`, `mkv`, `m4v`, `webm`). Backend normalizes uploads to a browser-safe H.264 MP4 with ffmpeg.
- **Area selection:** draw a **4-point polygon** on the video preview and drag points to adjust (rectangle quick-set included).
- **People detection + tracking:** YOLOv8m (person class, bbox) + ByteTrack multi-object tracking.
- **Counting:** unique people whose track enters the marked area (plus max concurrent in area). Annotated result video and JSON report.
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
  tracking.py        # YOLOv8 + ByteTrack + ROI counting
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

## 2) Model weights (local)

Download the detector weights once into `weights/` (required before running analysis):

```bash
conda activate crowd-counter
python scripts/download_weights.py
```

This saves `weights/yolov8m.pt` (Ultralytics YOLOv8m, COCO person). The worker loads this file from disk.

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

- **Unique in area:** a person track is counted once when its center point enters the marked polygon (first entry). This avoids double-counting the same person.
- **Max in area at once:** peak number of tracked people inside the area in a single frame.
- Counts are assistive; verify critical numbers manually.

## Notes / limits

- The default model is YOLOv8m (COCO `person`). For very dense crowds or unusual angles, consider a larger/fine-tuned model (swap the weights file and `YOLO_MODEL_PATH`).
- Processing time depends on video length/resolution and CPU/GPU. The worker runs with concurrency 1 by default.
- `MAX_CONTENT_LENGTH_MB` controls upload size (default 1024 MB).
- For GPU in Docker, use an NVIDIA base image / runtime and install the matching CUDA PyTorch wheels.

## Security

- Set a strong `SECRET_KEY` in `.env`.
- Put the app behind HTTPS/reverse proxy in production.
- Uploaded videos may contain sensitive footage; protect the host and storage accordingly.
