"""Durable SQLite persistence for the VideoStudio Antigravity Web Assistant.

Handles:
- Conversations (`assistant_conversations`)
- Idempotent turns (`assistant_turns` with `UNIQUE(conversation_id, client_turn_id)`)
- Monotonic event stream (`assistant_events` ordered by `seq`) with automatic
  redaction of credentials/JWTs/tokens and 64 KB payload bounding
- Server-registered media artifacts (`assistant_artifacts`) with strict symlink
  resolution (`Path.resolve(strict=True)`), root containment, and sensitive-file blocking
- Crash recovery (`recover_interrupted_turns` without auto-replaying side effects)
- Quota & token usage tracking
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

MAX_EVENT_BYTES = 64 * 1024

_REDACT_PATTERNS = [
    re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[A-Za-z0-9._\-+/=]+"),
    re.compile(r"(?i)(cf-access-jwt-assertion\s*[:=]\s*)[A-Za-z0-9._\-+/=]+"),
    re.compile(r"(?i)(x-assistant-ipc-token\s*[:=]\s*)[A-Za-z0-9._\-+/=]+"),
    re.compile(r"(?i)(refresh_token\s*[:=]\s*['\"]?)[^'\"\s,&}]+"),
    re.compile(r"(?i)(client_secret\s*[:=]\s*['\"]?)[^'\"\s,&}]+"),
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*['\"]?)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{6,}\b"),
]

_FORBIDDEN_FILENAMES = (
    ".sqlite3",
    ".sqlite",
    ".db",
    ".env",
    ".key",
    ".secret",
    ".pem",
    "credentials",
    "assistant-owner",
    "assistant-ipc",
)

ALLOWED_MEDIA_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".mp4",
    ".wav",
    ".mp3",
    ".txt",
    ".md",
    ".json",
    ".ass",
    ".srt",
}


def redact_text(value: str) -> str:
    out = str(value)
    for idx, pat in enumerate(_REDACT_PATTERNS):
        if idx == len(_REDACT_PATTERNS) - 1:
            out = pat.sub("[REDACTED_JWT]", out)
        else:
            out = pat.sub(r"\1[REDACTED]", out)
    return out


def sanitize_payload(obj):
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        sanitized = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(s in kl for s in ("password", "client_secret", "refresh_token", "ipc_token", "jwt_assertion", "api_key")):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_payload(v)
        return sanitized
    if isinstance(obj, list):
        return [sanitize_payload(x) for x in obj]
    return obj


class AssistantStore:
    def __init__(self, db_path: Path, allowed_media_roots: list[Path] | None = None):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.allowed_media_roots = [Path(p).resolve() for p in (allowed_media_roots or [])]
        self._init_schema()

    @contextmanager
    def db(self):
        with self._lock:
            conn = sqlite3.connect(str(self.db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self.db() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS assistant_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assistant_conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'readonly',
                    model TEXT NOT NULL DEFAULT '',
                    external_conversation_id TEXT,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    archived INTEGER NOT NULL DEFAULT 0,
                    run_state TEXT NOT NULL DEFAULT 'idle',
                    scoped_job_id TEXT,
                    context_json TEXT,
                    created REAL NOT NULL,
                    updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS assistant_turns (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL,
                    client_turn_id TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    context_json TEXT,
                    status TEXT NOT NULL DEFAULT 'queued',
                    result_status TEXT,
                    error TEXT,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    thinking_tokens INTEGER NOT NULL DEFAULT 0,
                    created REAL NOT NULL,
                    updated REAL NOT NULL,
                    UNIQUE(conversation_id, client_turn_id),
                    FOREIGN KEY(conversation_id) REFERENCES assistant_conversations(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS assistant_events (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created REAL NOT NULL,
                    FOREIGN KEY(conversation_id) REFERENCES assistant_conversations(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_assistant_events_conv_seq
                    ON assistant_events(conversation_id, seq);
                CREATE TABLE IF NOT EXISTS assistant_artifacts (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT,
                    job_id TEXT,
                    scene_id TEXT,
                    scene_index INTEGER,
                    kind TEXT NOT NULL,
                    real_path TEXT NOT NULL,
                    sha256 TEXT,
                    mime TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    created REAL NOT NULL
                );
                """
            )

    def get_setting(self, key: str, default=None):
        with self.db() as conn:
            row = conn.execute("SELECT value FROM assistant_settings WHERE key=?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_setting(self, key: str, value) -> None:
        with self.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO assistant_settings(key, value) VALUES(?, ?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def create_conversation(
        self,
        title: str = "Cuộc trò chuyện mới",
        model: str = "",
        mode: str = "readonly",
        scoped_job_id: str | None = None,
        context: dict | None = None,
    ) -> dict:
        now = time.time()
        cid = uuid.uuid4().hex
        clean_title = (str(title or "").strip() or "Cuộc trò chuyện mới")[:200]
        if mode not in ('readonly', 'production'):
            raise ValueError('Chế độ trợ lý không hợp lệ')
        safe_mode = mode
        with self.db() as conn:
            conn.execute(
                """INSERT INTO assistant_conversations
                   (id, title, mode, model, external_conversation_id, pinned, archived, run_state, scoped_job_id, context_json, created, updated)
                   VALUES (?, ?, ?, ?, NULL, 0, 0, 'idle', ?, ?, ?, ?)""",
                (
                    cid,
                    clean_title,
                    safe_mode,
                    str(model or "").strip(),
                    scoped_job_id,
                    json.dumps(context, ensure_ascii=False) if context else None,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM assistant_conversations WHERE id=?", (cid,)).fetchone()
        return self._conv_dict(row)

    def get_conversation(self, conv_id: str) -> dict | None:
        with self.db() as conn:
            row = conn.execute("SELECT * FROM assistant_conversations WHERE id=?", (conv_id,)).fetchone()
        return self._conv_dict(row) if row else None

    def list_conversations(self, include_archived: bool = False, limit: int = 50) -> list[dict]:
        where = "" if include_archived else "WHERE archived = 0"
        with self.db() as conn:
            rows = conn.execute(
                f"SELECT * FROM assistant_conversations {where} ORDER BY pinned DESC, updated DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [self._conv_dict(r) for r in rows]

    def update_conversation(self, conv_id: str, **fields) -> dict:
        allowed = {"title", "model", "mode", "external_conversation_id", "pinned", "archived", "run_state", "scoped_job_id", "context_json"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if 'mode' in updates and updates['mode'] not in ('readonly', 'production'):
            raise ValueError('Chế độ trợ lý không hợp lệ')
        if "title" in updates:
            updates["title"] = (str(updates["title"] or "").strip() or "Cuộc trò chuyện")[:200]
        if "pinned" in updates:
            updates["pinned"] = 1 if updates["pinned"] else 0
        if "archived" in updates:
            updates["archived"] = 1 if updates["archived"] else 0
        if "context_json" in updates and isinstance(updates["context_json"], dict):
            updates["context_json"] = json.dumps(updates["context_json"], ensure_ascii=False)
        updates["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in updates)
        with self.db() as conn:
            cur = conn.execute(
                f"UPDATE assistant_conversations SET {cols} WHERE id=?",
                (*updates.values(), conv_id),
            )
            if cur.rowcount == 0:
                raise KeyError(conv_id)
            row = conn.execute("SELECT * FROM assistant_conversations WHERE id=?", (conv_id,)).fetchone()
        return self._conv_dict(row)

    def delete_conversation(self, conv_id: str) -> bool:
        with self.db() as conn:
            cur = conn.execute("DELETE FROM assistant_conversations WHERE id=?", (conv_id,))
        return cur.rowcount > 0

    def create_or_get_turn(
        self,
        conv_id: str,
        client_turn_id: str,
        prompt: str,
        context: dict | None = None,
    ) -> tuple[dict, bool]:
        clean_client_id = str(client_turn_id or "").strip()
        if not clean_client_id or len(clean_client_id) > 128:
            raise ValueError("client_turn_id bắt buộc (tối đa 128 ký tự).")
        now = time.time()
        tid = uuid.uuid4().hex
        clean_prompt = redact_text(str(prompt or "").strip())
        ctx_str = json.dumps(sanitize_payload(context), ensure_ascii=False) if context else None
        with self.db() as conn:
            existing = conn.execute(
                "SELECT * FROM assistant_turns WHERE conversation_id=? AND client_turn_id=?",
                (conv_id, clean_client_id),
            ).fetchone()
            if existing:
                return dict(existing), False
            conn.execute(
                """INSERT INTO assistant_turns
                   (id, conversation_id, client_turn_id, prompt, context_json, status, created, updated)
                   VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)""",
                (tid, conv_id, clean_client_id, clean_prompt, ctx_str, now, now),
            )
            conn.execute("UPDATE assistant_conversations SET updated=? WHERE id=?", (now, conv_id))
            row = conn.execute("SELECT * FROM assistant_turns WHERE id=?", (tid,)).fetchone()
        return dict(row), True

    def get_turn(self, turn_id: str) -> dict | None:
        with self.db() as conn:
            row = conn.execute("SELECT * FROM assistant_turns WHERE id=?", (turn_id,)).fetchone()
        return dict(row) if row else None

    def update_turn(self, turn_id: str, **fields) -> dict:
        allowed = {"status", "result_status", "error", "input_tokens", "output_tokens", "thinking_tokens"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "error" in updates and updates["error"] is not None:
            updates["error"] = redact_text(str(updates["error"]))[:2000]
        updates["updated"] = time.time()
        cols = ", ".join(f"{k}=?" for k in updates)
        with self.db() as conn:
            conn.execute(f"UPDATE assistant_turns SET {cols} WHERE id=?", (*updates.values(), turn_id))
            row = conn.execute("SELECT * FROM assistant_turns WHERE id=?", (turn_id,)).fetchone()
        return dict(row)

    def recover_interrupted_turns(self) -> int:
        """Mark only still-running/queued turns from a crashed daemon as interrupted.
        Never touches completed/failed/quota_exceeded turns, and never replays them."""
        now = time.time()
        with self.db() as conn:
            affected = conn.execute(
                "SELECT id, conversation_id FROM assistant_turns WHERE status IN ('running', 'queued')"
            ).fetchall()
            if not affected:
                return 0
            conn.execute(
                "UPDATE assistant_turns SET status='interrupted', error='Phiên bị gián đoạn do dịch vụ/máy chủ khởi động lại (không tự chạy lại để an toàn).', updated=? WHERE status IN ('running', 'queued')",
                (now,),
            )
            conn.execute(
                "UPDATE assistant_conversations SET run_state='idle', updated=? WHERE run_state IN ('running', 'cancelling')",
                (now,),
            )
            for r in affected:
                payload = json.dumps(
                    {
                        "status": "interrupted",
                        "message": "Lượt chạy trước bị gián đoạn khi khởi động lại. Hệ thống không tự chạy lại để tránh lặp thao tác.",
                    },
                    ensure_ascii=False,
                )
                conn.execute(
                    "INSERT INTO assistant_events(conversation_id, turn_id, kind, payload, created) VALUES(?,?,?,?,?)",
                    (r["conversation_id"], r["id"], "status", payload, now),
                )
        return len(affected)

    def append_event(self, conv_id: str, turn_id: str, kind: str, payload: dict) -> dict:
        now = time.time()
        clean = sanitize_payload(payload or {})
        raw = json.dumps(clean, ensure_ascii=False)
        if len(raw.encode("utf-8")) > MAX_EVENT_BYTES:
            clean = {"truncated": True, "preview": raw[: MAX_EVENT_BYTES // 2] + "…"}
            raw = json.dumps(clean, ensure_ascii=False)
        with self.db() as conn:
            cur = conn.execute(
                "INSERT INTO assistant_events(conversation_id, turn_id, kind, payload, created) VALUES(?,?,?,?,?)",
                (conv_id, turn_id, kind, raw, now),
            )
            seq = cur.lastrowid
            conn.execute("UPDATE assistant_conversations SET updated=? WHERE id=?", (now, conv_id))
        return {"seq": seq, "conversation_id": conv_id, "turn_id": turn_id, "kind": kind, "payload": clean, "created": now}

    def list_events(self, conv_id: str, after_seq: int = 0, limit: int = 500) -> list[dict]:
        with self.db() as conn:
            rows = conn.execute(
                "SELECT * FROM assistant_events WHERE conversation_id=? AND seq>? ORDER BY seq ASC LIMIT ?",
                (conv_id, int(after_seq), max(1, min(int(limit), 2000))),
            ).fetchall()
        return [
            {
                "seq": r["seq"],
                "conversation_id": r["conversation_id"],
                "turn_id": r["turn_id"],
                "kind": r["kind"],
                "payload": json.loads(r["payload"]),
                "created": r["created"],
            }
            for r in rows
        ]

    def _validate_media_path(self, candidate: Path) -> Path:
        resolved = Path(candidate).resolve(strict=True)
        if not resolved.is_file():
            raise PermissionError("Tài nguyên không phải là tệp hợp lệ.")
        lower_name = resolved.name.lower()
        lower_full = str(resolved).lower()
        if any(bad in lower_name for bad in _FORBIDDEN_FILENAMES) or "\\.git\\" in lower_full or "/.git/" in lower_full:
            raise PermissionError("Từ chối truy cập tệp nhạy cảm hoặc hệ thống.")
        if resolved.suffix.lower() not in ALLOWED_MEDIA_SUFFIXES:
            raise PermissionError(f"Định dạng tệp {resolved.suffix} không nằm trong danh sách media cho phép.")
        if not any(resolved.is_relative_to(root) for root in self.allowed_media_roots):
            raise PermissionError("Đường dẫn tệp nằm ngoài vùng thư mục sản xuất được phép.")
        return resolved

    def register_artifact(
        self,
        real_path: Path,
        kind: str,
        mime: str,
        conversation_id: str | None = None,
        job_id: str | None = None,
        scene_id: str | None = None,
        scene_index: int | None = None,
    ) -> dict:
        resolved = self._validate_media_path(Path(real_path))
        st = resolved.stat()
        # Reuse existing artifact entry if identical path+mtime+size+job_id exists
        sig_seed = f"{resolved}:{st.st_size}:{st.st_mtime_ns}"
        quick_sha = hashlib.sha256(sig_seed.encode("utf-8")).hexdigest()
        with self.db() as conn:
            existing = conn.execute(
                "SELECT * FROM assistant_artifacts WHERE real_path=? AND sha256=? AND COALESCE(job_id,'')=COALESCE(?,'')",
                (str(resolved), quick_sha, job_id),
            ).fetchone()
            if existing:
                return dict(existing)
            aid = secrets.token_urlsafe(18)
            now = time.time()
            conn.execute(
                """INSERT INTO assistant_artifacts
                   (id, conversation_id, job_id, scene_id, scene_index, kind, real_path, sha256, mime, size, created)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (aid, conversation_id, job_id, scene_id, scene_index, kind, str(resolved), quick_sha, mime, st.st_size, now),
            )
            row = conn.execute("SELECT * FROM assistant_artifacts WHERE id=?", (aid,)).fetchone()
        return dict(row)

    def resolve_artifact(self, artifact_id: str) -> dict:
        with self.db() as conn:
            row = conn.execute("SELECT * FROM assistant_artifacts WHERE id=?", (str(artifact_id),)).fetchone()
        if not row:
            raise KeyError("Không tìm thấy artifact.")
        # Re-validate strict symlink containment on every read
        resolved = self._validate_media_path(Path(row["real_path"]))
        out = dict(row)
        out["real_path"] = str(resolved)
        return out

    def daily_usage_summary(self) -> dict:
        since = time.time() - 86400
        with self.db() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS turns,
                          COALESCE(SUM(input_tokens), 0) AS input_tokens,
                          COALESCE(SUM(output_tokens), 0) AS output_tokens,
                          COALESCE(SUM(thinking_tokens), 0) AS thinking_tokens
                   FROM assistant_turns WHERE created >= ?""",
                (since,),
            ).fetchone()
        return dict(row)

    @staticmethod
    def _conv_dict(row) -> dict:
        d = dict(row)
        d["pinned"] = bool(d.get("pinned"))
        d["archived"] = bool(d.get("archived"))
        d["context"] = json.loads(d["context_json"]) if d.get("context_json") else None
        return d
