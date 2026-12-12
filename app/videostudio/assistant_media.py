"""Adaptive <=250 KB thumbnail generator and HTTP 206 Partial Content streamer."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Iterator

from PIL import Image

MAX_THUMB_BYTES = 256_000
DEFAULT_CHUNK_SIZE = 64 * 1024
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

_ADAPTIVE_LADDER = (
    (1280, 84),
    (1024, 74),
    (800, 64),
    (640, 52),
    (480, 42),
    (360, 32),
    (240, 24),
)


def make_adaptive_thumbnail(
    source_path: Path,
    cache_dir: Path,
    max_bytes: int = MAX_THUMB_BYTES,
) -> Path:
    src = Path(source_path).resolve(strict=True)
    st = src.stat()
    cache_key = hashlib.sha256(f"{src}:{st.st_size}:{st.st_mtime_ns}:{max_bytes}".encode("utf-8")).hexdigest()[:32]
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / f"{cache_key}.jpg"
    if dest.is_file() and 0 < dest.stat().st_size <= max_bytes:
        return dest

    with Image.open(src) as orig:
        rgb = orig.convert("RGB")
        best_bytes = b""
        for max_dim, quality in _ADAPTIVE_LADDER:
            working = rgb.copy()
            working.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            working.save(buf, format="JPEG", quality=quality, optimize=True)
            candidate = buf.getvalue()
            best_bytes = candidate
            if len(candidate) <= max_bytes:
                break

    tmp = dest.with_suffix(".tmp.jpg")
    tmp.write_bytes(best_bytes)
    tmp.replace(dest)
    return dest


def parse_byte_range(range_header: str, file_size: int) -> tuple[int, int, int]:
    """Parse HTTP `Range: bytes=start-end` against `file_size`.
    Returns `(start, end_inclusive, content_length)` or raises `ValueError` (HTTP 416)."""
    if file_size <= 0:
        raise ValueError("Empty file cannot satisfy byte range.")
    m = _RANGE_RE.match(str(range_header or "").strip())
    if not m:
        raise ValueError("Unsupported or malformed Range header.")
    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        raise ValueError("Empty byte range.")

    if not start_s:
        # Suffix range: bytes=-N
        suffix = int(end_s)
        if suffix <= 0:
            raise ValueError("Invalid suffix byte range.")
        start = max(0, file_size - suffix)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else (file_size - 1)
        if start >= file_size or start > end:
            raise ValueError("Byte range not satisfiable.")
        end = min(end, file_size - 1)

    return start, end, (end - start + 1)


def iter_file_range(
    path: Path,
    start: int,
    end: int,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> Iterator[bytes]:
    remaining = end - start + 1
    with open(path, "rb") as f:
        f.seek(start)
        while remaining > 0:
            chunk = f.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
