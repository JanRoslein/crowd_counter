import json
from pathlib import Path

import yaml

from app.tracking import run_analysis

ROOT = Path(__file__).resolve().parent.parent


def test_botsort_person_tracker_is_conservative_and_motion_aware():
    config = yaml.safe_load((ROOT / "trackers/botsort_person.yaml").read_text())

    assert config["tracker_type"] == "botsort"
    assert config["gmc_method"] == "sparseOptFlow"
    assert config["with_reid"] is False
    assert config["track_high_thresh"] == 0.25
    assert config["track_low_thresh"] == 0.1
    assert config["new_track_thresh"] == 0.3
    assert config["track_buffer"] == 60


def test_docker_compose_honors_model_selection_with_clean_checkout_fallback():
    for compose_file in [
        "docker-compose.yml",
        "docker-compose.cpu.yml",
        "docker-compose.cuda.yml",
    ]:
        source = (ROOT / compose_file).read_text()
        hardcoded = "YOLO_MODEL_PATH: /app/weights/yolov8m.pt"
        overridable = "YOLO_MODEL_PATH: ${YOLO_MODEL_PATH:-/app/weights/visdrone-yolov8m.pt}"
        assert hardcoded not in source
        assert "yolo11m" not in source
        assert overridable in source


def test_only_the_visdrone_checkpoint_is_available():
    from scripts.download_weights import WEIGHTS

    assert set(WEIGHTS) == {"visdrone-yolov8m.pt"}  # COCO checkpoints removed on purpose
    url, minimum_size = WEIGHTS["visdrone-yolov8m.pt"]
    assert url == "https://huggingface.co/dronefreak/visdrone-yolov8m/resolve/main/best.pt"
    assert minimum_size > 0


def test_config_defaults_target_the_visdrone_checkpoint():
    src = (ROOT / "app/config.py").read_text()
    for var, needle in [
        ("YOLO_MODEL_PATH", "visdrone-yolov8m.pt"),
        ("PERSON_CLASSES", '"0,1"'),
        ("IMG_SIZE", '"1280"'),
        ("MAX_DET", '"500"'),
    ]:
        line = next(l for l in src.splitlines() if var + " =" in l and "os.getenv" in l)
        assert needle in line, f"{var} default does not contain {needle}"


def test_aerial_crowd_test_video_and_source_are_committed():
    fixture = ROOT / "tests/fixtures/aerial_crowd"
    video = fixture / "video.mp4"
    source = (fixture / "SOURCE.md").read_text()

    assert video.is_file()
    assert video.stat().st_size > 100_000
    assert "https://www.pexels.com/video/aerial-view-of-large-crowd-in-urban-square-gathering-36929764/" in source
    assert "Pexels License" in source
    assert "no verified per-person ground truth" in source


def test_run_analysis_forwards_max_det_and_records_it(monkeypatch, tmp_path):
    import app.tracking as tracking
    import app.video as video

    captured = {}

    class FakeModel:
        def track(self, **kwargs):
            captured.update(kwargs)
            return []

    class FakeWriter:
        def release(self):
            pass

    model_path = tmp_path / "model.pt"
    model_path.write_bytes(b"test")
    output_json = tmp_path / "result.json"

    monkeypatch.setattr(tracking, "_load_model", lambda _path: FakeModel())
    monkeypatch.setattr(tracking, "_make_writer", lambda *_args, **_kwargs: FakeWriter())
    monkeypatch.setattr(
        video,
        "video_metadata",
        lambda _path: {
            "fps": 15.0,
            "width": 1080,
            "height": 1920,
            "total_frames": 0,
            "duration": 0.0,
        },
    )

    result = run_analysis(
        video_path=str(tmp_path / "input.mp4"),
        roi_points_norm=[
            {"x": 0.0, "y": 0.0},
            {"x": 1.0, "y": 0.0},
            {"x": 1.0, "y": 1.0},
            {"x": 0.0, "y": 1.0},
        ],
        output_video_path=str(tmp_path / "result.mp4"),
        output_json_path=str(output_json),
        model_path=str(model_path),
        max_det=500,
    )

    assert captured["max_det"] == 500
    summary = json.loads(output_json.read_text())
    assert summary["max_det"] == 500
    assert result.unique_count == 0
    assert result.max_concurrent_in_area == 0
