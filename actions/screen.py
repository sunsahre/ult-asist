"""In-memory multi-monitor screenshot capture using mss and Pillow."""

from __future__ import annotations

import io

import mss
from PIL import Image


def capture_screenshot(monitor_index: int = 0, image_format: str = "PNG") -> io.BytesIO:
    """Capture a monitor (or full virtual desktop) into an in-memory buffer.

    Args:
        monitor_index: 0 for all monitors combined, or 1..N for a specific monitor.
            Falls back to 0 if the requested index is out of range.
        image_format: Target image format (e.g. "PNG", "JPEG").

    Returns:
        A rewound BytesIO stream with ``name`` set, never written to disk.
    """
    fmt_upper = image_format.strip().upper() or "PNG"
    pil_format = "JPEG" if fmt_upper == "JPG" else fmt_upper

    with mss.mss() as sct:
        monitors = sct.monitors
        # Monitor 0 represents the combined virtual desktop across all displays.
        safe_index = monitor_index if 0 <= monitor_index < len(monitors) else 0
        sct_img = sct.grab(monitors[safe_index])

    img = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")

    buf = io.BytesIO()
    if pil_format == "PNG":
        img.save(buf, format=pil_format, optimize=True)
    else:
        img.save(buf, format=pil_format)

    buf.seek(0)
    buf.name = f"screenshot.{fmt_upper.lower()}"
    return buf
