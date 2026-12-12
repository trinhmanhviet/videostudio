"""Validated image intake for the VideoStudio Web Assistant (uploads & public HTTPS references).

Security invariants:
- Accepts only still PNG/JPEG/WEBP images (`32..8192 px`, `<= 20 MP`, `<= 20 MB`) with
  Pillow decompression-bomb errors enabled.
- Public HTTPS reference fetching (`fetch_public_reference_image`) strictly enforces:
  * `https://` scheme only, no embedded credentials
  * DNS resolution on initial URL and EVERY redirect hop
  * Rejects loopback, private, link-local, multicast, reserved, or unspecified IPv4/IPv6
  * Streaming byte limit (`<= 20 MB`) before decoding
- Saves normalized still PNGs under `<data_dir>/assistant-uploads/<sha256>.png` and
  registers server-side `assistant_artifacts` IDs.
"""
from __future__ import annotations

import hashlib
import io
import ipaddress
import socket
import warnings
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MIN_IMAGE_SIDE = 32
MAX_IMAGE_SIDE = 8192
MAX_REDIRECTS = 5
FETCH_USER_AGENT = "VideoStudio-ReferenceFetcher/2.0 (+https://videostudio.multigen.store)"


def validate_and_normalize_image_bytes(raw: bytes) -> tuple[bytes, int, int]:
    """Validate raw image bytes and return normalized `(png_bytes, width, height)`."""
    if not isinstance(raw, (bytes, bytearray)) or not (1 <= len(raw) <= MAX_IMAGE_BYTES):
        raise ValueError("Ảnh phải có dung lượng từ 1 byte đến 20 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if im.format not in ("PNG", "JPEG", "WEBP") or getattr(im, "n_frames", 1) != 1:
                    raise ValueError("Chỉ hỗ trợ ảnh tĩnh định dạng PNG, JPEG hoặc WebP.")
                if min(im.size) < MIN_IMAGE_SIDE or max(im.size) > MAX_IMAGE_SIDE or (im.width * im.height) > MAX_IMAGE_PIXELS:
                    raise ValueError("Kích thước ảnh nằm ngoài giới hạn an toàn (32..8192 px, tối đa 20 MP).")
                im.load()
                im = ImageOps.exif_transpose(im).convert("RGBA")
                bg = Image.new("RGBA", im.size, "black")
                bg.alpha_composite(im)
                rgb = bg.convert("RGB")
                width, height = rgb.size
                buf = io.BytesIO()
                rgb.save(buf, format="PNG")
                return buf.getvalue(), width, height
    except ValueError:
        raise
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Tệp ảnh không hợp lệ hoặc bị hỏng.") from exc


def save_uploaded_image(
    ast_store,
    data_dir: Path,
    raw: bytes,
    label: str = "Ảnh đính kèm",
    kind: str = "user_upload",
    conversation_id: str | None = None,
) -> dict:
    png_bytes, width, height = validate_and_normalize_image_bytes(raw)
    sha = hashlib.sha256(png_bytes).hexdigest()
    folder = Path(data_dir) / "assistant-uploads"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{sha}.png"
    if not dest.is_file():
        tmp = dest.with_suffix(".part.png")
        tmp.write_bytes(png_bytes)
        tmp.replace(dest)
    art = ast_store.register_artifact(
        real_path=dest,
        kind=kind,
        mime="image/png",
        conversation_id=conversation_id,
    )
    clean_label = (str(label or "").strip() or "Ảnh đính kèm")[:200]
    return {
        "artifact_id": art["id"],
        "sha256": sha,
        "label": clean_label,
        "kind": kind,
        "width": width,
        "height": height,
        "size": len(png_bytes),
        "markdown": f"![{clean_label}](artifact://{art['id']})",
    }


def _check_public_https_url(url: str, resolver=None) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Chỉ cho phép URL ảnh công khai bắt đầu bằng https:// và không chứa thông tin đăng nhập.")
    host = parsed.hostname.strip().lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local") or host.endswith(".internal"):
        raise PermissionError("Từ chối truy cập địa chỉ nội bộ.")
    resolve_fn = resolver or socket.getaddrinfo
    try:
        infos = resolve_fn(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Không phân giải được tên miền {host}: {exc}") from exc
    if not infos:
        raise ValueError(f"Không tìm thấy địa chỉ IP cho {host}.")
    for item in infos:
        addr = item[4][0]
        ip = ipaddress.ip_address(addr)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise PermissionError(f"Từ chối truy cập địa chỉ IP nội bộ/không công khai ({addr}).")
    return raw


def fetch_public_reference_image(
    ast_store,
    data_dir: Path,
    url: str,
    description: str = "Ảnh tư liệu",
    conversation_id: str | None = None,
    resolver=None,
    http_client: httpx.Client | None = None,
) -> dict:
    current = _check_public_https_url(url, resolver=resolver)
    own_client = http_client is None
    client = http_client or httpx.Client(
        timeout=20.0,
        follow_redirects=False,
        headers={"User-Agent": FETCH_USER_AGENT, "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8"},
    )
    try:
        raw_bytes = bytearray()
        for _ in range(MAX_REDIRECTS + 1):
            with client.stream("GET", current) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        raise ValueError("Chuyển hướng không có địa chỉ đích.")
                    current = _check_public_https_url(urljoin(current, loc), resolver=resolver)
                    continue
                if resp.status_code != 200:
                    raise ValueError(f"Không tải được ảnh tư liệu (HTTP {resp.status_code}).")
                ctype = (resp.headers.get("content-type") or "").lower()
                if ctype and not (ctype.startswith("image/") or "octet-stream" in ctype):
                    raise ValueError(f"URL không trỏ trực tiếp tới tệp ảnh (Content-Type: {ctype}).")
                raw_bytes.clear()
                for chunk in resp.iter_bytes(65536):
                    raw_bytes.extend(chunk)
                    if len(raw_bytes) > MAX_IMAGE_BYTES:
                        raise ValueError("Tệp ảnh tư liệu vượt quá giới hạn 20 MB.")
                break
        else:
            raise ValueError("URL ảnh chuyển hướng quá nhiều lần.")
    finally:
        if own_client:
            client.close()

    saved = save_uploaded_image(
        ast_store=ast_store,
        data_dir=data_dir,
        raw=bytes(raw_bytes),
        label=description or "Ảnh tư liệu",
        kind="reference_image",
        conversation_id=conversation_id,
    )
    saved["source_url"] = current
    return saved
