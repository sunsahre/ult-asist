"""10-second screen recorder (MP4 via ffmpeg, animated GIF fallback via Pillow)."""

from __future__ import annotations

import importlib
import io
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import mss
from PIL import Image

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(slots=True)
class RecordingResult:
    """Encoded screen recording payload ready for Telegram or other channels."""

    data: bytes
    filename: str
    mime_type: str
    duration_seconds: float
    fps: int
    width: int
    height: int


def _find_ffmpeg() -> str | None:
    """Locate an ffmpeg binary on PATH or via optional imageio-ffmpeg."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        mod = importlib.import_module("imageio_ffmpeg")
        get_exe = getattr(mod, "get_ffmpeg_exe", None)
        if callable(get_exe):
            exe = get_exe()
            if isinstance(exe, str) and exe and Path(exe).exists():
                return exe
    except Exception:
        pass
    return None


def _compute_target_size(orig_w: int, orig_h: int, max_width: int) -> tuple[int, int]:
    """Scale dimensions to <= max_width while ensuring even values >= 2."""
    safe_w, safe_h = max(2, orig_w), max(2, orig_h)
    scale = min(1.0, max_width / safe_w)
    target_w = max(2, int(safe_w * scale))
    target_h = max(2, int(safe_h * scale))
    return max(2, target_w - (target_w % 2)), max(2, target_h - (target_h % 2))


def _capture_and_resize(
    sct: object,
    monitor: dict[str, int],
    max_width: int,
) -> Image.Image:
    """Capture one monitor frame via mss and return an evenly sized RGB Image."""
    raw = sct.grab(monitor)  # type: ignore[attr-defined]
    frame = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    target_w, target_h = _compute_target_size(frame.width, frame.height, max_width)
    if (target_w, target_h) != (frame.width, frame.height):
        frame = frame.resize((target_w, target_h), Image.Resampling.BILINEAR)
    return frame


def _encode_gif(frames: list[Image.Image], fps: int) -> bytes:
    """Encode a list of RGB frames into an optimized animated GIF."""
    buf = io.BytesIO()
    frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=max(20, int(1000 / fps)),
        loop=0,
        optimize=True,
    )
    return buf.getvalue()


def _start_ffmpeg_pipe(
    ffmpeg_exe: str,
    width: int,
    height: int,
    fps: int,
    output_path: Path,
) -> subprocess.Popen[bytes]:
    """Spawn headless ffmpeg process accepting raw rgb24 frames on stdin."""
    cmd = [
        ffmpeg_exe, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output_path),
    ]
    return subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )


def _sleep_frame_budget(start_ts: float, frame_index: int, frame_interval: float) -> None:
    """Sleep remaining monotonic frame budget to maintain steady FPS cadence."""
    remaining = start_ts + (frame_index + 1) * frame_interval - time.monotonic()
    if remaining > 0:
        time.sleep(remaining)


def _record_mp4(
    sct: object,
    monitor: dict[str, int],
    ffmpeg_exe: str,
    total_frames: int,
    frame_interval: float,
    fps: int,
    max_width: int,
) -> RecordingResult:
    """Stream captured raw frames directly into ffmpeg and return MP4 bytes."""
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
        tmp_path = Path(tmp.name)

    proc: subprocess.Popen[bytes] | None = None
    try:
        start_ts = time.monotonic()
        first_frame = _capture_and_resize(sct, monitor, max_width)
        width, height = first_frame.size
        proc = _start_ffmpeg_pipe(ffmpeg_exe, width, height, fps, tmp_path)
        assert proc.stdin is not None

        proc.stdin.write(first_frame.tobytes())
        _sleep_frame_budget(start_ts, 0, frame_interval)

        for idx in range(1, total_frames):
            frame = _capture_and_resize(sct, monitor, max_width)
            if frame.size != (width, height):
                frame = frame.resize((width, height), Image.Resampling.BILINEAR)
            proc.stdin.write(frame.tobytes())
            _sleep_frame_budget(start_ts, idx, frame_interval)

        proc.stdin.close()
        stderr_data = proc.stderr.read() if proc.stderr is not None else b""
        returncode = proc.wait(timeout=30)
        if returncode != 0:
            msg = stderr_data.decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"ffmpeg exited with code {returncode}: {msg}")

        elapsed = max(0.1, time.monotonic() - start_ts)
        return RecordingResult(
            data=tmp_path.read_bytes(),
            filename="screen_record.mp4",
            mime_type="video/mp4",
            duration_seconds=round(elapsed, 2),
            fps=fps,
            width=width,
            height=height,
        )
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        tmp_path.unlink(missing_ok=True)


def record_screen(
    duration_seconds: int = 10,
    fps: int = 10,
    monitor_index: int = 0,
    max_width: int = 1280,
) -> RecordingResult:
    """Record the desktop screen as MP4 (ffmpeg) or animated GIF (fallback)."""
    clamped_duration = max(3, min(30, int(duration_seconds)))
    clamped_fps = max(5, min(15, int(fps)))
    ffmpeg_exe = _find_ffmpeg()

    if ffmpeg_exe is None:
        clamped_fps = min(clamped_fps, 8)
        effective_max_width = max(320, min(max_width, 800))
    else:
        effective_max_width = max(320, max_width)

    total_frames = clamped_duration * clamped_fps
    frame_interval = 1.0 / clamped_fps

    with mss.mss() as sct:
        monitors = sct.monitors
        safe_idx = monitor_index if 0 <= monitor_index < len(monitors) else 0
        monitor = monitors[safe_idx]

        if ffmpeg_exe is not None:
            return _record_mp4(
                sct, monitor, ffmpeg_exe, total_frames,
                frame_interval, clamped_fps, effective_max_width,
            )

        gif_frames: list[Image.Image] = []
        start_ts = time.monotonic()
        for idx in range(total_frames):
            gif_frames.append(_capture_and_resize(sct, monitor, effective_max_width))
            _sleep_frame_budget(start_ts, idx, frame_interval)

        elapsed = max(0.1, time.monotonic() - start_ts)
        width, height = gif_frames[0].size
        return RecordingResult(
            data=_encode_gif(gif_frames, clamped_fps),
            filename="screen_record.gif",
            mime_type="image/gif",
            duration_seconds=round(elapsed, 2),
            fps=clamped_fps,
            width=width,
            height=height,
        )
