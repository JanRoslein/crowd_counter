# Crowd Counter (FPV Drone Footage)

A Python/Flask web app for counting and tracking people in FPV drone video. Upload a video, mark a 4-point counting area, and the system detects and tracks people (YOLO + ByteTrack; optional BoT-SORT) and reports which unique temporary person tracks were observed inside the area.

Built for clear, operator-friendly use (police/officers): simple workflow, large controls, and an annotated result video.

## Features

- **Auth:** register / login / logout (Flask-Login, password hashing).
- **Video upload:** common formats accepted (`mp4`, `mov`, `avi`, `mkv`, `m4v`, `webm`). Backend normalizes uploads to a browser-safe H.264 MP4 with ffmpeg.
- **Area selection:** draw a **4-point polygon** on the video preview and drag points to adjust (rectangle quick-set included).
- **People detection + tracking:** YOLOv8m fine-tuned on VisDrone-DET (aerial/drone people) + ByteTrack multi-object tracking; optional BoT-SORT.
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
python scripts/download_weights.py          # visdrone-yolov8m.pt, the only shipped checkpoint
```

This saves `weights/visdrone-yolov8m.pt` (YOLOv8m fine-tuned on VisDrone-DET for aerial/drone
footage). The worker loads this file from disk. The script is dependency-free (plain urllib)
and verifies zip integrity of the checkpoint.

**Model choice / accuracy tuning (env vars only, no code changes):**
- `YOLO_MODEL_PATH` — detector weights. Default `weights/visdrone-yolov8m.pt`. COCO-trained
  checkpoints were removed: on FPV/aerial crowd footage they return ~2 person boxes/frame at
  `CONFIDENCE=0.25` and miss ~98% of visible people, while the VisDrone fine-tune recovers
  ~85% (measured with vision-model QA; see "Model choice" below).
- `PERSON_CLASSES` — class ids counted as person. Must match the checkpoint's class map:
  VisDrone uses `pedestrian=0`, `people=1` → default `0,1`.
- `IMG_SIZE` — inference resolution, default `1280` (the checkpoint was trained at 1280; FPV
  people are tiny and 640 loses most of them). ~3-4x compute vs 640.
- `CONFIDENCE` — detection threshold, default `0.25`: the verified operating point (~90% of
  boxes on real people, ~15% missed). Raising it to 0.5 buys precision but loses ~40% recall
  in dense clusters.
- `MAX_DET` — per-frame detection cap, default `500`; dense scenes produce ~250-350 boxes/frame
  at conf 0.25 and a 300 cap truncates them before tracking.
- `DEVICE` / `INFERENCE_HALF` — inference device (empty = auto) and FP16 on CUDA
  (~2x throughput, negligible accuracy loss for counting; default on).
- `RESULT_WRITER` — `ffmpeg` (default): annotated output is H.264 via an ffmpeg pipe,
  browser-playable and compact. `cv2`: legacy mp4v writer (debugging only).

Counts from FPV/aerial footage are assistive estimates only — verify critical numbers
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

### NVIDIA Blackwell + CUDA 13.*

`Dockerfile.cuda13` + `docker-compose.cuda13.yml` build a GPU image for NVIDIA
Blackwell GPUs on CUDA 13.* (PyTorch `cu130`, torch 2.12 + torchvision 0.27;
CUDA 13.0 base image). Targets include Blackwell data-center (B100/B200, GB200, GB300/B300) and
consumer / workstation Blackwell (RTX 50xx, RTX PRO Blackwell; `sm_120`).
Verify exact per-GPU kernel coverage with
`python -c "import torch; print(torch.cuda.get_arch_list())"`.

Requirements: NVIDIA Blackwell GPU, NVIDIA Container Toolkit, and a host
driver that supports CUDA 13.* (Linux R580+; check `nvidia-smi`). Verify GPU
injection with `docker run --gpus all nvidia/cuda:13.0.0-base-ubuntu22.04 nvidia-smi`.

```bash
cp .env.example .env   # set SECRET_KEY
docker compose -f docker-compose.cuda13.yml up --build
```

The worker uses `DEVICE=0` (first CUDA GPU), `INFERENCE_HALF=1` (FP16 on
Blackwell), `concurrency=1`, and reserves all NVIDIA GPUs; restrict visible
GPUs with `count: N` or `device_ids` in `docker-compose.cuda13.yml`. No CPU
wheels are installed; Blackwell needs a CUDA-13-capable driver, not just CUDA
toolkit on the host.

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

## Translations (i18n)

**Language switching.** A language dropdown in the navbar (and mobile menu) lists every supported
locale in its native name. Choice persists per user session + `cc_lang` preference cookie
(`SameSite=Lax`, no tracking); `POST /set-language` validates the locale and only allows same-site
relative redirects. **Selection precedence:** explicit choice > cookie > `Accept-Language` >
English. Untranslated strings **fall back to English per string**; incomplete locales keep working.

**Supported languages (36 incl. English source + 35 European; codes are Babel/POSIX):**
en (English), de (Deutsch), fr (Français), es (Español), it (Italiano), pt (Português), nl (Nederlands), pl (Polski), cs (Čeština), sk (Slovenčina), sl (Slovenščina), hr (Hrvatski), sr (Српски), mk (Македонски), bg (Български), el (Ελληνικά), hu (Magyar), ro (Română), fi (Suomi), sv (Svenska), da (Dansk), nb (Norsk bokmål), is (Íslenska), et (Eesti), lv (Latviešu), lt (Lietuvių), ga (Gaeilge), cy (Cymraeg), ca (Català), eu (Euskara), gl (Galego), mt (Malti), tr (Türkçe), uk (Українська), be (Беларуская), ru (Русский).

**Coverage.** All template content is wrapped in Flask-Babel `_()` / `{% trans %}` / `ngettext`:
all 8 templates, navbar/footer, page titles + meta + OG, form labels + placeholders + hints,
ARIA labels, buttons, flash messages, server-side validation messages, status labels, `/docs`,
privacy/terms, landing, dashboard + job views, and JS messages (`roi.js`, `job.js`, `site.js`)
injected as `window.I18N`, `window.APP_LOCALE`. Locale-aware `format_number`, `format_decimal`,
`format_percent`, `format_currency`, `format_date`, `format_datetime`, `format_timedelta` are
registered; pluralization uses `ngettext`; **no separate real-world identity, accuracy, or
evidence claims are added or weakened by translation.**

**Catalogs.** `messages.pot` + `translations/<code>/LC_MESSAGES/messages.po` (UTF-8; per-language
plural forms + headers); source msgids are English; `.po` files are committed, `.mo` files are
built at image build / test time (`pybabel compile`, output `.mo` git-ignored); restart web +
worker after recompiling.

**Translation status.** **German (`de`), French (`fr`), Spanish (`es`) are complete machine-assisted first-wave
drafts, not native-speaker- or domain-reviewed**; legal/terms pages render a disclaimer and
state that the English version controls in case of discrepancy. **Every other locale is
scaffolded with English fallback** until a reviewed translation is added. **Do not ship `fuzzy` entries**;
preserve placeholders (`%(name)s`, `%(id)s`, `%(n)s`, `%(x)s`, `{n}`, `<a href="%(repo)s">`,
`<code>`, `<strong>`; inside `{% trans %}` blocks, `{{ x }}` placeholders extract as `%(x)s`;
`{n}` is only for JS messages substituted in JavaScript, e.g. `Area: {n} / 4 points placed.`), don't
translate `Crowd Counter`, `CrowdCounter`, model/tracker names (YOLOv8m, VisDrone-DET, ByteTrack,
BoT-SORT, FPV), env vars, JSON keys, commands, file formats, URLs, counts/IDs, or machine-readable
status tokens; verify placeholders + plurals, layout at 390px + desktop, diacritics, disclaimers;
machine drafts require **native-speaker + police/public-safety domain review**, and
**legal/privacy/terms + responsible-use wording** needs professional + legal review per language;
where no verified translation exists, English remains correct. Longest-string German/Finnish/
Cyrillic/Greek checks recommended. **Pull requests** for new/improved locales welcome (community
translations); optional Weblate/Crowdin/POEditor hosting.

**Adding a language.** Add `code` + native name to `SUPPORTED_LOCALES` in `app/i18n.py`, run
`scripts/i18n_scaffold.sh`, fill `msgstr`s, run `scripts/i18n_update.sh`, verify tests +
rendered output. **Updating strings.** Change the English msgid in template/code, run
`scripts/i18n_update.sh`, update affected `msgstr`s (clear `fuzzy` after checking), recompile.

**Conda environment:** `conda activate crowd-counter`. **Scripts:**
```bash
bash scripts/i18n_update.sh      # pybabel extract + update + compile
bash scripts/i18n_scaffold.sh   # create translations/<locale>/LC_MESSAGES/messages.po
```
Equivalent direct commands:
```bash
pybabel extract -F babel.cfg -k _ -k gettext -k ngettext:1,2 -k pgettext -k npgettext \
  -k lazy_gettext -o messages.pot .
pybabel update -i messages.pot -d translations
pybabel compile -d translations
```

**Not translated:** generated/annotated result videos, JSON report keys and values, worker
`error_message`, database content, Celery logs, operator documentation (this README), tracker/model
output; uploaded content is never auto-translated. CSS layout uses wrapping; `dir="ltr"` today,
RTL-ready `dir` hooks; no extra CDN dependencies added for translations.

## Model choice (measured on FPV/aerial crowd footage)

Diagnosis of the original undercounting ("only a few people detected"): it was **model
performance, not a misconfigured threshold**. On a 2560x1440 FPV crowd clip (~200 visible
people per vision-model estimate), sampled-frame detection counts at `CONFIDENCE=0.25`:

| Detector | imgsz | boxes/frame (avg) | Vision-model QA |
|---|---:|---:|---|
| COCO YOLOv8m/YOLO11m, class `[0]` (old default) | 640 | ~2 | ~98% of people missed; the few boxes were on real people |
| COCO YOLOv8m, class `[0]` | 1280 | ~10 | still misses the dense crowd entirely |
| VisDrone YOLOv8m, classes `[0,1]` (current default) | 640 | ~120 | — |
| VisDrone YOLOv8m, classes `[0,1]` | 1280 | ~253 | ~90% of boxes on real people, ~15% missed |

Lowering `CONFIDENCE` on the COCO weights only adds low-confidence noise; raising it to 0.5
on VisDrone improves precision (~95%) but loses ~40% recall in dense clusters. Hence the
shipped defaults: VisDrone YOLOv8m, `PERSON_CLASSES=0,1`, `IMG_SIZE=1280`, `CONFIDENCE=0.25`,
`MAX_DET=500`.

The committed no-ground-truth clip also drove the earlier ByteTrack vs BoT-SORT comparison
(full-frame output, CPU):

| Candidate | Unique | Max at once | Runtime |
|---|---:|---:|---:|
| COCO YOLOv8m + ByteTrack, `imgsz=640`, `max_det=300`, classes `[0]` | 11 | 7 | 30.9 s |
| VisDrone YOLOv8m + ByteTrack, `imgsz=1280`, `max_det=500`, classes `[0,1]` | 849 | 430 | 117.6 s |
| VisDrone YOLOv8m + BoT-SORT, `imgsz=1280`, `max_det=500`, classes `[0,1]` | 981 | 438 | 128.4 s |

**These are no-ground-truth smoke numbers: more boxes can be recovered people or false
positives; BoT-SORT changes IDs; neither result proves better accuracy.** The committed test
clip (`tests/fixtures/aerial_crowd/video.mp4`, Pexels License) has **no verified per-person
ground truth**. Before operational use, evaluate TP/FP/FN, counting error, `unique_count`,
`max_concurrent`, IDF1/HOTA, ID switches, runtime and false-positive rates on manually
verified frames from scenes matching real use, and check **model + VisDrone licensing**
(including noncommercial restrictions) under your department's policy. Output remains
assistive; verify critical numbers against original footage.

Vision-model QA of the tracked FPV output (boxes + temporary IDs) found ~85% of boxes on real
people with a few false positives on parked vehicles, but also **duplicate tracks and ID churn
in dense clusters** (the same person held by two IDs; new IDs for already-tracked people in an
almost static scene). `unique_count` therefore over-counts fragmented people and should be read
as an assistive upper-bound-style estimate; `max_concurrent_in_area` is less affected. A ReID-
enabled tracker (BoT-SORT with appearance features) may reduce fragmentation but was not proven
better here and costs compute; evaluate before adopting.

Full-video validation on the same 2560x1440 FPV clip + ROI as the original undercounted job:
old config (COCO YOLOv8m @ `imgsz=640`, class `[0]`) → **14 unique / 2 max-concurrent**; new
defaults (VisDrone YOLOv8m @ `imgsz=1280`, classes `[0,1]`, `MAX_DET=500`) → **945 unique /
288 max-concurrent** in ~29 min on CPU. The order-of-magnitude increase matches the per-frame
detection sweep (~2 vs ~253 boxes/frame) and vision-model QA; it is not a ground-truth-verified
accuracy claim, but confirms the old config was missing most people while the new one recovers
them. Verify critical numbers against original footage before operational use.

## Notes / limits

- The default detector is the VisDrone-fine-tuned YOLOv8m (`weights/visdrone-yolov8m.pt`, classes `0,1`); COCO-trained checkpoints were removed after measured undercounting on aerial footage (~2 boxes/frame at conf 0.25 vs ~253 for VisDrone@1280).
- Processing time depends on video length/resolution and CPU/GPU. The worker runs with concurrency 1 by default.
- `MAX_CONTENT_LENGTH_MB` controls upload size (default 1024 MB).
- For GPU in Docker, use an NVIDIA base image / runtime and install the matching CUDA PyTorch wheels.
- **Retention:** uploads/results accumulate on disk. Run `python scripts/cleanup_expired.py` (add `--dry-run` to preview) on a schedule to delete jobs and their files older than `RETENTION_DAYS` (default 30). Example cron: `17 3 * * * cd /app && python scripts/cleanup_expired.py`.

## Security

- Set a strong `SECRET_KEY` in `.env`.
- Put the app behind HTTPS/reverse proxy in production.
- Uploaded videos may contain sensitive footage; protect the host and storage accordingly.
