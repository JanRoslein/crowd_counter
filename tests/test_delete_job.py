"""Tests for removing an uploaded video track together with its analysis result."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import app as app_module
import app.tracking as app_tracking
import app.video as app_video
from app import create_app, db
from app.config import Config
from app.models import AnalysisJob, User
from app.storage import remove_file, remove_job_files
from app.tasks import process_video_job

RECT = [
    {"x": 0.1, "y": 0.1},
    {"x": 0.9, "y": 0.1},
    {"x": 0.9, "y": 0.9},
    {"x": 0.1, "y": 0.9},
]


@pytest.fixture()
def client(tmp_path):
    class TestConfig(Config):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'delete.sqlite'}"
        UPLOAD_DIR = str(tmp_path / "uploads")
        RESULT_DIR = str(tmp_path / "results")
        WEIGHTS_DIR = str(tmp_path / "weights")
        SECRET_KEY = "test"

    app = create_app(TestConfig)
    app.config.update(TESTING=True)
    with app.test_client() as test_client:
        test_client.app = app  # type: ignore[attr-defined]
        yield test_client


def _app(client):
    return client.app  # type: ignore[attr-defined]


def _login(client, username="alice", password="password123"):
    app = _app(client)
    with app.app_context():
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        user_id = user.id
    resp = client.post("/login", data={"username": username, "password": password})
    assert resp.status_code == 302
    return user_id


def _make_job(
    app,
    user_id,
    *,
    status="completed",
    stored="u1.mp4",
    normalized="u1_normalized.mp4",
    result_video="u1_result.mp4",
    result_json="u1_result.json",
    create_files=True,
):
    upload_dir = Path(app.config["UPLOAD_DIR"])
    result_dir = Path(app.config["RESULT_DIR"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    result_dir.mkdir(parents=True, exist_ok=True)

    if create_files:
        (upload_dir / stored).write_bytes(b"original")
        if normalized:
            (result_dir / normalized).write_bytes(b"normalized")
        if result_video:
            (result_dir / result_video).write_bytes(b"result")
        if result_json:
            (result_dir / result_json).write_text("{}")

    with app.app_context():
        job = AnalysisJob(
            user_id=user_id,
            original_filename="video.mp4",
            stored_filename=stored,
            normalized_filename=normalized,
            result_video_filename=result_video,
            result_json_filename=result_json,
            roi_json=json.dumps(RECT),
            status=status,
            progress=50,
        )
        db.session.add(job)
        db.session.commit()
        return job.id


def test_delete_job_removes_upload_results_and_record(client):
    app = _app(client)
    user_id = _login(client)
    job_id = _make_job(app, user_id)

    upload_dir = Path(app.config["UPLOAD_DIR"])
    result_dir = Path(app.config["RESULT_DIR"])
    paths = [
        upload_dir / "u1.mp4",
        result_dir / "u1_normalized.mp4",
        result_dir / "u1_result.mp4",
        result_dir / "u1_result.json",
    ]
    for p in paths:
        assert p.exists()

    resp = client.post(f"/jobs/{job_id}/delete", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/dashboard")

    with app.app_context():
        assert db.session.get(AnalysisJob, job_id) is None
    for p in paths:
        assert not p.exists(), p


def test_delete_job_ignores_missing_files_and_missing_optional_artifacts(client):
    app = _app(client)
    user_id = _login(client)
    job_id = _make_job(
        app,
        user_id,
        status="failed",
        normalized=None,
        result_video=None,
        result_json=None,
        create_files=False,  # nothing on disk
    )
    resp = client.post(f"/jobs/{job_id}/delete")
    assert resp.status_code == 302
    with app.app_context():
        assert db.session.get(AnalysisJob, job_id) is None


@pytest.mark.parametrize("status", ["queued", "processing", "normalizing", "analyzing", "failed", "completed"])
def test_delete_job_allowed_in_any_status(client, status):
    app = _app(client)
    user_id = _login(client)
    job_id = _make_job(app, user_id, status=status, stored=f"{status}.mp4", normalized=None, result_video=None, result_json=None)
    resp = client.post(f"/jobs/{job_id}/delete")
    assert resp.status_code == 302
    with app.app_context():
        assert db.session.get(AnalysisJob, job_id) is None
    assert not (Path(app.config["UPLOAD_DIR"]) / f"{status}.mp4").exists()


def test_delete_job_other_users_job_is_404_and_files_survive(client):
    app = _app(client)
    owner_id = _login(client, username="owner")
    job_id = _make_job(app, owner_id, stored="owned.mp4", normalized=None, result_video=None, result_json=None)

    client.post("/logout")
    _login(client, username="intruder")

    resp = client.post(f"/jobs/{job_id}/delete")
    assert resp.status_code == 404
    with app.app_context():
        assert db.session.get(AnalysisJob, job_id) is not None
    assert (Path(app.config["UPLOAD_DIR"]) / "owned.mp4").exists()


def test_delete_job_unknown_id_is_404(client):
    _login(client)
    resp = client.post("/jobs/424242/delete")
    assert resp.status_code == 404


def test_delete_job_requires_login(client):
    resp = client.post("/jobs/1/delete", follow_redirects=False)
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]


def test_remove_button_rendered_on_job_page_and_dashboard(client):
    app = _app(client)
    user_id = _login(client)
    job_id = _make_job(app, user_id, create_files=False)

    page = client.get(f"/jobs/{job_id}").data.decode()
    assert f"/jobs/{job_id}/delete" in page
    assert 'id="remove-job-btn"' in page
    assert "Remove video + results" in page
    # asks for confirmation before removing; attribute + JS are well-formed
    assert "onsubmit='return confirm(\"Remove this video" in page
    assert "This cannot be undone.\");'" in page

    dash = client.get("/dashboard").data.decode()
    assert f"/jobs/{job_id}/delete" in dash
    assert "Remove this video and its analysis results." in dash


def test_dashboard_remove_preserves_scroll_and_returns_to_current_view(client):
    app = _app(client)
    user_id = _login(client)
    _make_job(app, user_id, create_files=False)

    page = client.get("/dashboard?page=1").data.decode()
    assert "data-preserve-scroll" in page
    assert 'name="next" value="/dashboard?page=1"' in page

    resp = client.post(
        "/jobs/1/delete",
        data={"next": "/dashboard?page=1"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    location = resp.headers["Location"]
    assert location.endswith("/dashboard?page=1"), location


def test_delete_job_rejects_external_or_unsafe_next_url(client):
    app = _app(client)
    user_id = _login(client)
    _make_job(app, user_id, create_files=False)

    resp = client.post(
        "/jobs/1/delete",
        data={"next": "https://evil.example/steal"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    location = resp.headers["Location"]
    assert location.endswith("/dashboard"), location
    assert "evil.example" not in location


# ---------------------------------------------------------------- storage helpers
def test_remove_file_deletes_only_inside_directory(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.mp4").write_bytes(b"x")
    outside = tmp_path / "secret.txt"
    outside.write_text("s")

    assert remove_file(root, "a.mp4") is True
    assert not (root / "a.mp4").exists()
    assert remove_file(root, "a.mp4") is False      # already gone
    assert remove_file(root, None) is False
    assert remove_file(root, "") is False
    assert remove_file(root, "../secret.txt") is False
    assert outside.exists()
    assert remove_file(root, "sub/../../secret.txt") is False
    assert outside.exists()


def test_remove_job_files_collects_all_artifacts(tmp_path):
    upload = tmp_path / "uploads"
    result = tmp_path / "results"
    upload.mkdir(); result.mkdir()
    (upload / "x.mp4").write_bytes(b"x")
    (result / "x_normalized.mp4").write_bytes(b"x")
    (result / "x_result.mp4").write_bytes(b"x")
    (result / "x_result.json").write_text("{}")

    job = SimpleNamespace(
        stored_filename="x.mp4",
        normalized_filename="x_normalized.mp4",
        result_video_filename="x_result.mp4",
        result_json_filename="x_result.json",
    )
    assert remove_job_files(job, upload, result) == 4
    assert list(upload.iterdir()) == []
    assert list(result.iterdir()) == []


# ---------------------------------------------------------------- celery safety
def test_process_video_job_noop_when_job_already_removed(client, monkeypatch):
    flask_app = _app(client)
    monkeypatch.setattr(app_module, "create_app", lambda: flask_app)
    process_video_job(424242)  # must return silently, not raise


def test_process_video_job_deleted_mid_run_cleans_up_without_error(client, monkeypatch, tmp_path):
    flask_app = _app(client)
    monkeypatch.setattr(app_module, "create_app", lambda: flask_app)

    upload_dir = Path(flask_app.config["UPLOAD_DIR"]); upload_dir.mkdir(parents=True, exist_ok=True)
    result_dir = Path(flask_app.config["RESULT_DIR"]); result_dir.mkdir(parents=True, exist_ok=True)

    stored = "midrun.mp4"
    stem = Path(stored).stem
    input_path = upload_dir / stored
    input_path.write_bytes(b"original")
    normalized_path = result_dir / f"{stem}_normalized.mp4"
    output_video_path = result_dir / f"{stem}_result.mp4"
    output_json_path = result_dir / f"{stem}_result.json"

    with flask_app.app_context():
        user = User(username="worker")
        user.set_password("password123")
        db.session.add(user); db.session.commit()
        job = AnalysisJob(
            user_id=user.id,
            original_filename="midrun.mp4",
            stored_filename=stored,
            roi_json=json.dumps(RECT),
            status="queued",
            progress=0,
        )
        db.session.add(job); db.session.commit()
        job_id = job.id

    def fake_normalize(inp, out):
        Path(out).write_bytes(b"normalized")
        return True

    def fake_run_analysis(**kwargs):
        Path(kwargs["output_video_path"]).write_bytes(b"result")
        Path(kwargs["output_json_path"]).write_text("{}")
        # user pressed Remove while analysis was running
        j = db.session.get(AnalysisJob, job_id)
        db.session.delete(j)
        db.session.commit()
        return SimpleNamespace(unique_count=0, max_concurrent_in_area=0, frame_count=0, duration_seconds=0.0)

    monkeypatch.setattr(app_video, "normalize_to_mp4", fake_normalize)
    monkeypatch.setattr(app_tracking, "run_analysis", fake_run_analysis)

    process_video_job(job_id)  # must not raise

    with flask_app.app_context():
        assert db.session.get(AnalysisJob, job_id) is None
    for p in (input_path, normalized_path, output_video_path, output_json_path):
        assert not p.exists(), p


def test_process_video_job_failure_still_marks_failed_when_job_exists(client, monkeypatch):
    flask_app = _app(client)
    monkeypatch.setattr(app_module, "create_app", lambda: flask_app)

    upload_dir = Path(flask_app.config["UPLOAD_DIR"]); upload_dir.mkdir(parents=True, exist_ok=True)
    stored = "boom.mp4"
    (upload_dir / stored).write_bytes(b"x")

    with flask_app.app_context():
        user = User(username="worker2"); user.set_password("password123")
        db.session.add(user); db.session.commit()
        job = AnalysisJob(
            user_id=user.id,
            original_filename="boom.mp4",
            stored_filename=stored,
            roi_json=json.dumps(RECT),
            status="queued",
            progress=0,
        )
        db.session.add(job); db.session.commit()
        job_id = job.id

    def boom(inp, out):
        raise RuntimeError("ffmpeg exploded")

    monkeypatch.setattr(app_video, "normalize_to_mp4", boom)

    process_video_job(job_id)

    with flask_app.app_context():
        j = db.session.get(AnalysisJob, job_id)
        assert j is not None
        assert j.status == "failed"
        assert "ffmpeg exploded" in (j.error_message or "")
    # original upload is left in place when the job itself still exists
    assert (upload_dir / stored).exists()
