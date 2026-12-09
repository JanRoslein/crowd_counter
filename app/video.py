"""Video metadata probing and browser-safe normalization helpers."""

import json
import os
import shutil
import subprocess
from pathlib import Path


def probe_video(path: str) -> dict:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return {"error": (proc.stderr or proc.stdout).strip()}
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"error": "Could not parse ffprobe output."}


def _first_video_stream(probe: dict):
    for s in probe.get("streams", []):
        if s.get("codec_type") == "video":
            return s
    return None


def video_metadata(path: str) -> dict | None:
    """Return {fps, width, height, total_frames, duration} or None if unavailable."""
    probe = probe_video(path)
    if "error" in probe:
        return None
    stream = _first_video_stream(probe)
    if not stream:
        return None

    # fps from avg_frame_rate ("num/den") or r_frame_rate fallback
    fps = 0.0
    for key in ("avg_frame_rate", "r_frame_rate"):
        val = stream.get(key) or ""
        if "/" in val:
            num, _, den = val.partition("/")
            try:
                n, d = float(num), float(den)
                if d > 0 and n > 0:
                    fps = n / d
                    break
            except ValueError:
                continue
        else:
            try:
                f = float(val)
                if f > 0:
                    fps = f
                    break
            except ValueError:
                continue

    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if not width or not height:
        return None

    total_frames = int(stream.get("nb_frames") or 0)
    duration = float(probe.get("format", {}).get("duration") or stream.get("duration") or 0.0)
    if not total_frames and fps > 0 and duration > 0:
        total_frames = int(round(duration * fps))
    if not duration and fps > 0 and total_frames:
        duration = total_frames / fps

    return {
        "fps": fps or 25.0,
        "width": width,
        "height": height,
        "total_frames": total_frames,
        "duration": duration,
    }


def is_browser_safe(path: str) -> bool:
    """True if the file can play in modern browsers without conversion:
    MP4 container + H.264 video + yuv420p + even dimensions."""
    probe = probe_video(path)
    if "error" in probe:
        return False
    stream = _first_video_stream(probe)
    if not stream:
        return False
    fmt = (probe.get("format", {}).get("format_name") or "").lower()
    containers = {f.strip() for f in fmt.split(",")}
    if not containers & {"mp4", "mov,mp4,m4a,3gp,3g2,mj2"}:
        return False
    if (stream.get("codec_name") or "").lower() != "h264":
        return False
    if (stream.get("pix_fmt") or "").lower() != "yuv420p":
        return False
    w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
    return bool(w and h and w % 2 == 0 and h % 2 == 0)


def _link_or_copy(src: str, dst: str) -> None:
    """Hardlink when possible (same filesystem), fall back to copy."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


_ENCODER_CACHE = None


def pick_h264_encoder() -> tuple[str, list[str]]:
    """
    Return (encoder_name, extra_args) for H.264 encoding, preferring libx264
    (Docker/Debian ffmpeg) and falling back to libopenh264 (conda-forge builds
    ship without libx264). Result is cached per process.
    """
    global _ENCODER_CACHE
    if _ENCODER_CACHE is not None:
        return _ENCODER_CACHE

    proc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    available = proc.stdout or ""
    candidates = [
        ("libx264", ["-preset", "veryfast", "-crf", "23"]),
        ("libopenh264", []),
    ]
    for name, args in candidates:
        if f" {name} " in available or available.rstrip().endswith(name):
            _ENCODER_CACHE = (name, args)
            return _ENCODER_CACHE
    raise RuntimeError(
        "No H.264 encoder available in ffmpeg (tried libx264, libopenh264). "
        "Install an ffmpeg build with libx264 (e.g. Debian's ffmpeg package)."
    )


def normalize_to_mp4(input_path: str, output_path: str) -> bool:
    """
    Normalize upload to a browser-friendly MP4 (H.264/AAC, yuv420p, faststart).

    If the input is already browser-safe (MP4 + H.264 + yuv420p + even dims),
    it is linked/copied instead of re-encoded — saves minutes on large clips.

    Returns True if a conversion was performed, False if skipped.
    """
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if is_browser_safe(input_path):
        _link_or_copy(input_path, str(out))
        return False

    enc_name, enc_args = pick_h264_encoder()
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-c:v",
        enc_name,
        *enc_args,
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        str(out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "ffmpeg failed").strip()
        # keep tail to avoid huge DB messages
        raise RuntimeError(err[-4000:])
    return True