import hashlib
import json
import os
import uuid
from pathlib import Path

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_babel import gettext as _
from flask_login import current_user, login_required, login_user, logout_user
from werkzeug.utils import secure_filename

from . import db
from .i18n import (
    COOKIE_MAX_AGE_S,
    COOKIE_NAME,
    SESSION_KEY,
    normalize_locale,
    safe_next_url,
)
from .models import AnalysisJob, User
from .storage import remove_job_files

main_bp = Blueprint("main", __name__)


def _allowed_file(filename: str) -> bool:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return ext in current_app.config["ALLOWED_EXTENSIONS"]


def _parse_roi(raw: str):
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise ValueError(_("ROI data is not valid JSON.")) from exc
    if not isinstance(data, list) or len(data) != 4:
        raise ValueError(_("ROI must contain exactly 4 points."))
    points = []
    for p in data:
        if not isinstance(p, dict) or "x" not in p or "y" not in p:
            raise ValueError(_("Each ROI point must have x and y."))
        x = float(p["x"])
        y = float(p["y"])
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError(_("ROI coordinates must be between 0 and 1."))
        points.append({"x": x, "y": y})
    # reject degenerate/zero-area quads
    area = 0.0
    for i in range(4):
        j = (i + 1) % 4
        area += points[i]["x"] * points[j]["y"] - points[j]["x"] * points[i]["y"]
    if abs(area) < 1e-5:
        raise ValueError(_("ROI area is too small or points are collinear."))
    return points


@main_bp.route("/docs")
def docs():
    return render_template("docs.html")


@main_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""

        if len(username) < 3:
            flash(_("Username must be at least 3 characters."), "error")
        elif len(password) < 6:
            flash(_("Password must be at least 6 characters."), "error")
        elif password != confirm:
            flash(_("Passwords do not match."), "error")
        elif User.query.filter_by(username=username).first():
            flash(_("That username is already taken."), "error")
        else:
            user = User(username=username)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user)
            flash(_("Account created. Welcome."), "success")
            return redirect(url_for("main.dashboard"))
    return render_template("register.html")


@main_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user)
            next_url = safe_next_url(request.args.get("next"), url_for("main.dashboard"))
            return redirect(next_url)
        flash(_("Invalid username or password."), "error")
    return render_template("login.html")


@main_bp.route("/set-language", methods=["POST"])
def set_language():
    """Persist the UI language chosen in the navbar dropdown (session + cookie)."""
    lang = normalize_locale(request.form.get("lang"))
    if lang is None:
        abort(400)
    session[SESSION_KEY] = lang
    fallback = url_for("main.dashboard") if current_user.is_authenticated else url_for("main.index")
    resp = redirect(safe_next_url(request.form.get("next"), fallback))
    resp.set_cookie(COOKIE_NAME, lang, max_age=COOKIE_MAX_AGE_S, samesite="Lax", httponly=False)
    return resp


@main_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash(_("Signed out."), "success")
    return redirect(url_for("main.index"))


@main_bp.route("/")
def index():
    return render_template("landing.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    page = request.args.get("page", 1, type=int)
    if page < 1:
        page = 1
    per_page = 20

    base_q = AnalysisJob.query.filter_by(user_id=current_user.id)
    pagination = base_q.order_by(AnalysisJob.created_at.desc()).paginate(
        page=page, per_page=per_page, error_out=False
    )

    # SQL-side aggregates instead of loading every row into Python.
    from sqlalchemy import case, func

    stats_row = (
        db.session.query(
            func.count(AnalysisJob.id),
            func.sum(case((AnalysisJob.status == "completed", 1), else_=0)),
            func.sum(
                case(
                    (
                        AnalysisJob.status.in_(["queued", "processing", "normalizing", "analyzing"]),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.coalesce(func.sum(AnalysisJob.unique_count), 0),
        )
        .filter(AnalysisJob.user_id == current_user.id)
        .one()
    )
    stats = {
        "total": stats_row[0],
        "completed": int(stats_row[1] or 0),
        "active": int(stats_row[2] or 0),
        # NOTE: sums unique_count across clips — the same person appearing in
        # several videos is counted multiple times (hence the relabeled UI text).
        "people": int(stats_row[3] or 0),
    }

    return render_template(
        "index.html",
        jobs=pagination.items,
        pagination=pagination,
        stats=stats,
        allowed_extensions=sorted(current_app.config["ALLOWED_EXTENSIONS"]),
        max_mb=current_app.config["MAX_CONTENT_LENGTH"] // (1024 * 1024),
    )


@main_bp.route("/upload", methods=["POST"])
@login_required
def upload():
    file = request.files.get("video")
    roi_raw = request.form.get("roi") or ""

    if not file or not file.filename:
        flash(_("Please choose a video file."), "error")
        return redirect(url_for("main.dashboard"))
    if not _allowed_file(file.filename):
        flash(_("Unsupported file type. Please upload a common video format (mp4/mov/avi/mkv/webm)."), "error")
        return redirect(url_for("main.dashboard"))
    try:
        roi_points = _parse_roi(roi_raw)
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("main.dashboard"))

    original = secure_filename(file.filename)
    ext = original.rsplit(".", 1)[-1].lower()
    stored = f"{uuid.uuid4().hex}.{ext}"
    upload_path = Path(current_app.config["UPLOAD_DIR"]) / stored
    file.save(upload_path)

    job = AnalysisJob(
        user_id=current_user.id,
        original_filename=original,
        stored_filename=stored,
        roi_json=json.dumps(roi_points),
        status="queued",
        progress=0,
    )
    db.session.add(job)
    db.session.commit()

    # Import here to avoid circular import at app startup
    from .tasks import process_video_job

    process_video_job.delay(job.id)

    flash(_("Video uploaded. Analysis has started."), "success")
    return redirect(url_for("main.job_detail", job_id=job.id))


@main_bp.route("/jobs/<int:job_id>")
@login_required
def job_detail(job_id: int):
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    roi = json.loads(job.roi_json)
    return render_template("job.html", job=job, roi=roi)


@main_bp.route("/jobs/<int:job_id>/delete", methods=["POST"])
@login_required
def delete_job(job_id: int):
    """Remove an uploaded video track together with its analysis result.

    Deletes the original upload, any normalized + annotated videos, the JSON
    report, and the database record. Only the owning user can remove a job;
    unknown or foreign job ids return 404. Missing files on disk are ignored.
    """
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    original_filename = job.original_filename

    upload_dir = Path(current_app.config["UPLOAD_DIR"])
    result_dir = Path(current_app.config["RESULT_DIR"])
    remove_job_files(job, upload_dir, result_dir)

    db.session.delete(job)
    db.session.commit()

    flash(_("Removed %(name)s and its analysis result.", name=original_filename), "success")
    next_url = safe_next_url(request.form.get("next"), url_for("main.dashboard"))
    return redirect(next_url)


@main_bp.route("/jobs/<int:job_id>/status")
@login_required
def job_status(job_id: int):
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    payload = {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "error_message": job.error_message,
        "unique_count": job.unique_count,
        "max_concurrent_in_area": job.max_concurrent_in_area,
        "result_video_url": url_for("main.job_result_video", job_id=job.id) if job.result_video_filename else None,
        "result_json_url": url_for("main.job_result_json", job_id=job.id) if job.result_json_filename else None,
        "completed": job.status in {"completed", "failed"},
    }
    # ETag from mutable fields so unchanged polls get a cheap 304.
    etag_src = f"{job.status}|{job.progress}|{job.updated_at.isoformat() if job.updated_at else ''}|{job.error_message or ''}"
    etag = f'"{hashlib.sha1(etag_src.encode()).hexdigest()[:16]}"'
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers={"ETag": etag})
    resp = jsonify(payload)
    resp.headers["ETag"] = etag
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@main_bp.route("/jobs/<int:job_id>/result/video")
@login_required
def job_result_video(job_id: int):
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    if not job.result_video_filename:
        return "Result not ready", 404
    return send_from_directory(current_app.config["RESULT_DIR"], job.result_video_filename, as_attachment=False)


@main_bp.route("/jobs/<int:job_id>/result/json")
@login_required
def job_result_json(job_id: int):
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    if not job.result_json_filename:
        return "Result not ready", 404
    return send_from_directory(current_app.config["RESULT_DIR"], job.result_json_filename, as_attachment=True)


@main_bp.route("/jobs/<int:job_id>/upload/video")
@login_required
def job_upload_video(job_id: int):
    # Serves the normalized (or original) video for preview in the UI
    job = AnalysisJob.query.filter_by(id=job_id, user_id=current_user.id).first_or_404()
    filename = job.normalized_filename or job.stored_filename
    directory = current_app.config["RESULT_DIR"] if job.normalized_filename else current_app.config["UPLOAD_DIR"]
    return send_from_directory(directory, filename, as_attachment=False)


@main_bp.route("/privacy")
def privacy():
    return render_template(
        "legal.html",
        kind="privacy",
        page_title=_("Privacy policy"),
        page_eyebrow=_("Privacy"),
        page_heading=_("Your footage stays yours."),
        page_intro=_(
            "Crowd Counter is designed for sensitive field footage. This page explains "
            "what the application stores, where it is processed, and how to remove it."
        ),
    )


@main_bp.route("/terms")
def terms():
    return render_template(
        "legal.html",
        kind="terms",
        page_title=_("Terms of use"),
        page_eyebrow=_("Terms"),
        page_heading=_("Careful tooling, clear expectations."),
        page_intro=_(
            "Crowd Counter is an assistive analysis tool. These terms describe acceptable "
            "use, ownership of uploaded footage, and the limits of automated counts."
        ),
    )


@main_bp.route("/robots.txt")
def robots_txt():
    body = "\n".join(
        [
            "User-agent: *",
            "Allow: /",
            "Disallow: /dashboard",
            "Disallow: /jobs/",
            f"Sitemap: {request.url_root.rstrip('/')}/sitemap.xml",
            "",
        ]
    )
    return Response(body, mimetype="text/plain")


@main_bp.route("/sitemap.xml")
def sitemap_xml():
    pages = ["main.index", "main.docs", "main.login", "main.register", "main.privacy", "main.terms"]
    urls = "\n".join(
        f"  <url><loc>{url_for(page, _external=True)}</loc></url>" for page in pages
    )
    body = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{urls}\n"
        "</urlset>\n"
    )
    return Response(body, mimetype="application/xml")
