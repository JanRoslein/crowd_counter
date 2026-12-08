from importlib import reload
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_custom_tracker_config_exists():
    tracker = REPO_ROOT / "trackers" / "bytetrack_person.yaml"
    assert tracker.exists()
    text = tracker.read_text()
    assert "tracker_type: bytetrack" in text
    # stock Ultralytics thresholds (0.5 / 0.6) silently drop person detections;
    # our shipped config lowers them so tracks can form on FPV drone footage.
    assert "track_high_thresh: 0.25" in text
    assert "new_track_thresh: 0.3" in text


def test_default_tracker_points_to_custom_config(monkeypatch):
    monkeypatch.delenv("TRACKER_CONFIG", raising=False)
    import app.config as config_mod

    reload(config_mod)
    tracker = Path(config_mod.Config.TRACKER_CONFIG)
    assert tracker.is_absolute()
    assert tracker == REPO_ROOT / "trackers" / "bytetrack_person.yaml"
    assert tracker.exists()

    # environment override still wins
    monkeypatch.setenv("TRACKER_CONFIG", "bytetrack.yaml")
    reload(config_mod)
    assert config_mod.Config.TRACKER_CONFIG == "bytetrack.yaml"
    reload(config_mod)  # restore


def test_run_analysis_default_tracker():
    from app.tracking import DEFAULT_TRACKER

    assert Path(DEFAULT_TRACKER) == REPO_ROOT / "trackers" / "bytetrack_person.yaml"
    assert Path(DEFAULT_TRACKER).exists()
