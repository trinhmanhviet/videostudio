"""Layer-1 & Layer-2 security for the VideoStudio Antigravity Web Assistant.

- Zero unauthenticated loopback trust: every /api/assistant/* request must authenticate
  either via a cryptographically verified RS256 Cloudflare Access JWT (array `aud`)
  or via an explicit HMAC-signed Local Owner Session cookie issued from the
  NTFS-ACL-protected `assistant-owner.key` file.
- Mutating requests additionally require same-origin + matching `X-Assistant-CSRF`.
- Internal `8877 <-> 8880` daemon traffic requires `X-Assistant-IPC-Token` stored in
  NTFS-ACL-protected `assistant-ipc.secret`.
"""
from __future__ import annotations

import base64
import getpass
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

SESSION_COOKIE = "vs_assistant_session"
CSRF_HEADER = "x-assistant-csrf"
IPC_HEADER = "x-assistant-ipc-token"
ACTOR_HEADER = "x-assistant-verified-actor"

DEFAULT_CF_TEAM_DOMAIN = "aimultigen.cloudflareaccess.com"
DEFAULT_CF_ACCESS_AUD = "7db4c88e3c8d59a0188b8182965ab114b9e6f5d22b5543b8d9875610878884dc"
DEFAULT_OWNER_EMAIL = "rak.leather.1990@gmail.com"
SESSION_TTL_SECONDS = 14 * 24 * 3600


class AuthError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass(frozen=True)
class VerifiedIdentity:
    actor: str
    source: str  # "cloudflare_access" | "local_session"
    csrf_token: str


def _lock_windows_acl(path: Path) -> None:
    """Restrict file read/write to the current Windows user account only."""
    if os.name != "nt" or not path.exists():
        return
    user = os.environ.get("USERNAME") or getpass.getuser()
    domain = os.environ.get("USERDOMAIN")
    principal = f"{domain}\\{user}" if domain else user
    try:
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{principal}:(F)"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass


def _write_secret_file(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(value, encoding="utf-8")
    _lock_windows_acl(tmp)
    tmp.replace(path)
    _lock_windows_acl(path)


class AssistantAuth:
    def __init__(
        self,
        data_dir: Path,
        cf_team_domain: str | None = None,
        cf_access_aud: str | None = None,
        owner_emails: set[str] | None = None,
        public_key_resolver: Callable[[str], object] | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cf_team_domain = (
            cf_team_domain
            if cf_team_domain is not None
            else os.getenv("VS_CF_TEAM_DOMAIN", DEFAULT_CF_TEAM_DOMAIN)
        ).strip().lower()
        self.cf_access_aud = (
            cf_access_aud
            if cf_access_aud is not None
            else os.getenv("VS_CF_ACCESS_AUD", DEFAULT_CF_ACCESS_AUD)
        ).strip()
        if owner_emails is not None:
            self.owner_emails = {e.strip().lower() for e in owner_emails if e.strip()}
        else:
            raw = os.getenv("VS_OWNER_EMAILS", "").strip()
            owner_file = self.data_dir / "assistant-owner-emails.json"
            if raw:
                self.owner_emails = {e.strip().lower() for e in raw.split(",") if e.strip()}
            elif owner_file.is_file():
                try:
                    configured = json.loads(owner_file.read_text(encoding="utf-8"))
                    if not isinstance(configured, list) or not configured or any(not isinstance(e, str) or not e.strip() for e in configured):
                        raise ValueError("Expected a nonempty list of owner emails")
                    self.owner_emails = {e.strip().lower() for e in configured}
                except (OSError, ValueError) as exc:
                    raise AuthError(503, "Cấu hình assistant-owner-emails.json không hợp lệ.") from exc
            else:
                self.owner_emails = {e.strip().lower() for e in DEFAULT_OWNER_EMAIL.split(",") if e.strip()}
        self._public_key_resolver = public_key_resolver
        self._jwks_lock = threading.Lock()
        self._jwks_cache: dict[str, object] = {}
        self._jwks_fetched_at = 0.0

        self.owner_key_path = self.data_dir / "assistant-owner.key"
        self.signing_key_path = self.data_dir / "assistant-session-signing.key"
        self.ipc_secret_path = self.data_dir / "assistant-ipc.secret"
        self._ensure_local_keys()

    def _ensure_local_keys(self) -> None:
        if not self.owner_key_path.is_file():
            _write_secret_file(self.owner_key_path, secrets.token_urlsafe(32))
        else:
            _lock_windows_acl(self.owner_key_path)
        if not self.signing_key_path.is_file():
            _write_secret_file(self.signing_key_path, secrets.token_hex(32))
        else:
            _lock_windows_acl(self.signing_key_path)

    def read_owner_key(self) -> str:
        self._ensure_local_keys()
        return self.owner_key_path.read_text(encoding="utf-8").strip()

    def _signing_secret(self) -> bytes:
        self._ensure_local_keys()
        return self.signing_key_path.read_text(encoding="utf-8").strip().encode("utf-8")

    def ensure_ipc_secret(self) -> str:
        if self.ipc_secret_path.is_file():
            val = self.ipc_secret_path.read_text(encoding="utf-8").strip()
            if len(val) == 64:
                _lock_windows_acl(self.ipc_secret_path)
                return val
        val = secrets.token_hex(32)
        _write_secret_file(self.ipc_secret_path, val)
        return val

    def verify_ipc_headers(self, headers: dict[str, str]) -> str:
        lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        provided = lower.get(IPC_HEADER, "")
        expected = self.ensure_ipc_secret()
        if not provided or not hmac.compare_digest(provided, expected):
            raise AuthError(401, "Invalid or missing internal IPC authentication token")
        return lower.get(ACTOR_HEADER, "owner")

    def csrf_for_actor(self, actor: str, nonce: str) -> str:
        msg = f"csrf:{actor}:{nonce}".encode("utf-8")
        return hmac.new(self._signing_secret(), msg, hashlib.sha256).hexdigest()

    def exchange_owner_key(self, candidate: str) -> tuple[str, str]:
        expected = self.read_owner_key()
        clean = str(candidate or "").strip()
        if not clean or not hmac.compare_digest(clean, expected):
            raise AuthError(403, "Mã khóa chủ máy không đúng (xem tại data/assistant-owner.key).")
        now = int(time.time())
        nonce = secrets.token_hex(16)
        payload = {"actor": "local-owner", "iat": now, "exp": now + SESSION_TTL_SECONDS, "nonce": nonce}
        raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
        sig = hmac.new(self._signing_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
        cookie_value = f"{raw}.{sig}"
        return cookie_value, self.csrf_for_actor("local-owner", nonce)

    def _verify_session_cookie(self, cookie_value: str) -> VerifiedIdentity:
        parts = str(cookie_value or "").split(".")
        if len(parts) != 2:
            raise AuthError(401, "Phiên cục bộ không hợp lệ.")
        raw, sig = parts
        expected_sig = hmac.new(self._signing_secret(), raw.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            raise AuthError(401, "Chữ ký phiên cục bộ không hợp lệ.")
        pad = "=" * (-len(raw) % 4)
        try:
            data = json.loads(base64.urlsafe_b64decode(raw + pad).decode("utf-8"))
        except Exception as exc:
            raise AuthError(401, "Dữ liệu phiên cục bộ bị hỏng.") from exc
        if int(data.get("exp", 0)) < int(time.time()):
            raise AuthError(401, "Phiên đăng nhập cục bộ đã hết hạn.")
        actor = str(data.get("actor") or "local-owner")
        nonce = str(data.get("nonce") or "")
        if not nonce:
            raise AuthError(401, "Thiếu nonce phiên cục bộ.")
        return VerifiedIdentity(actor=actor, source="local_session", csrf_token=self.csrf_for_actor(actor, nonce))

    def _resolve_cf_public_key(self, kid: str):
        if self._public_key_resolver is not None:
            return self._public_key_resolver(kid)
        now = time.monotonic()
        with self._jwks_lock:
            if kid in self._jwks_cache and (now - self._jwks_fetched_at) < 3600:
                return self._jwks_cache[kid]
        certs_url = f"https://{self.cf_team_domain}/cdn-cgi/access/certs"
        try:
            resp = httpx.get(certs_url, timeout=10.0)
            resp.raise_for_status()
            keys = resp.json().get("keys") or []
        except Exception as exc:
            raise AuthError(503, f"Không tải được khóa JWKS Cloudflare Access: {exc}") from exc
        parsed: dict[str, object] = {}
        for jwk_item in keys:
            k_id = jwk_item.get("kid")
            if k_id and jwk_item.get("kty") == "RSA":
                parsed[k_id] = RSAAlgorithm.from_jwk(json.dumps(jwk_item))
        with self._jwks_lock:
            self._jwks_cache = parsed
            self._jwks_fetched_at = now
        return parsed.get(kid)

    def _verify_cloudflare_jwt(self, token: str) -> VerifiedIdentity:
        if not (self.cf_team_domain and self.cf_access_aud and self.owner_emails):
            raise AuthError(503, "Chưa cấu hình đầy đủ Cloudflare Access (TEAM_DOMAIN, AUD, OWNER_EMAILS).")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise AuthError(403, "Header JWT Cloudflare Access không hợp lệ.") from exc
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise AuthError(403, "Thuật toán hoặc kid của JWT Cloudflare Access không hợp lệ.")
        pub_key = self._resolve_cf_public_key(str(header["kid"]))
        if pub_key is None:
            raise AuthError(403, "Không tìm thấy khóa công khai khớp với kid của JWT Cloudflare Access.")
        try:
            claims = jwt.decode(
                token,
                key=pub_key,
                algorithms=["RS256"],
                audience=self.cf_access_aud,
                issuer=f"https://{self.cf_team_domain}",
                leeway=30,
                options={"require": ["exp", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            raise AuthError(403, f"Xác thực JWT Cloudflare Access thất bại: {exc}") from exc
        email = str(claims.get("email") or "").strip().lower()
        if not email or email not in self.owner_emails:
            raise AuthError(403, "Tài khoản Cloudflare Access không nằm trong danh sách chủ máy được phép.")
        nonce = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
        return VerifiedIdentity(actor=email, source="cloudflare_access", csrf_token=self.csrf_for_actor(email, nonce))

    def _verify_same_origin_and_csrf(self, request, identity: VerifiedIdentity) -> None:
        headers = {str(k).lower(): str(v) for k, v in (request.headers or {}).items()}
        host = headers.get("host", "").strip().lower()
        origin = headers.get("origin", "").strip()
        if origin:
            parsed = urlparse(origin)
            if (parsed.netloc or "").strip().lower() != host:
                raise AuthError(403, "Từ chối yêu cầu ghi khác nguồn (cross-origin).")
        sec_site = headers.get("sec-fetch-site", "").strip().lower()
        if sec_site and sec_site not in ("same-origin", "none"):
            raise AuthError(403, "Sec-Fetch-Site không thuộc cùng nguồn.")
        provided_csrf = headers.get(CSRF_HEADER, "").strip()
        if not provided_csrf or not hmac.compare_digest(provided_csrf, identity.csrf_token):
            raise AuthError(403, "Thiếu hoặc sai mã chống giả mạo yêu cầu (X-Assistant-CSRF).")

    def authenticate(self, request, require_csrf: bool | None = None) -> VerifiedIdentity:
        headers = {str(k).lower(): str(v) for k, v in (request.headers or {}).items()}
        cookies = request.cookies or {}
        cf_jwt = headers.get("cf-access-jwt-assertion", "").strip()
        session_cookie = cookies.get(SESSION_COOKIE, "").strip()

        if cf_jwt:
            identity = self._verify_cloudflare_jwt(cf_jwt)
        elif session_cookie:
            identity = self._verify_session_cookie(session_cookie)
        else:
            raise AuthError(
                401,
                "Yêu cầu xác thực chủ máy (đăng nhập qua Cloudflare Access hoặc nhập khóa chủ máy data/assistant-owner.key).",
            )

        need_csrf = (
            require_csrf
            if require_csrf is not None
            else str(getattr(request, "method", "GET")).upper() in ("POST", "PUT", "PATCH", "DELETE")
        )
        if need_csrf:
            self._verify_same_origin_and_csrf(request, identity)
        return identity
