"""Standalone Antigravity Web Assistant Daemon (`127.0.0.1:8880`) — MVP 1.

Responsibilities:
- Enforces single-instance process lock (`assistant-daemon.lock`).
- Requires Layer-2 internal IPC token (`X-Assistant-IPC-Token`) on every endpoint.
- Verifies Layer-4 Windows OS Sandbox isolation (`verify_sandbox_isolation`) at startup.
- Recovers orphaned turns from prior crashes (`recover_interrupted_turns`) without auto-replay.
- Runs Antigravity CLI (`agy.exe --sandbox --output-format stream-json`) inside an
  isolated per-conversation workspace (`data/assistant-workspaces/<conv_id>/`) with
  strict read-only permissions (NEVER `--dangerously-skip-permissions`).
- Inspects `result.status == "SUCCESS"` (never trusts exit code `0` alone) and fails
  fast with zero retries on quota exhaustion (`status = "quota_exceeded"`).
- Hosts the strictly read-only VideoStudio MCP endpoint (`POST /mcp/readonly`).
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import subprocess
import sys
import threading
import time
import uvicorn
import httpx
from pathlib import Path
from urllib.parse import urlparse
from typing import Callable, Iterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from . import assistant_auth, assistant_readonly_mcp, assistant_sandbox, assistant_store
from .core import Store
from . import assistant_production

_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,80}$")
DEFAULT_ASSISTANT_MODEL = (os.getenv("VS_ASSISTANT_DEFAULT_MODEL") or "gemini-helium-low").strip()
_SCENE_MENTION_RE = re.compile(r"(?i)\b(?:cảnh|canh|scene)\s*#?\s*(\d{1,4})\b")
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)

_QUOTA_KEYWORDS = (
    "resource_exhausted",
    "quota exceeded",
    "quota_exceeded",
    "rate limit",
    "rate_limit",
    "too many requests",
    "insufficient credits",
    "ai credits",
    "credit limit",
    "http 429",
    "status 429",
)

_BLOCKED_KEYWORDS = (
    "permission_denied",
    "permission denied",
    "blocked",
    "policy_violation",
    "sandbox_violation",
    "access_denied",
)

READONLY_DENIED_TOOLS = [
    "write_file(*)",
    "command(*)",
    "execute_url(*)",
    "download_url(*)",
    "run_command",
    "write_to_file",
    "replace_file_content",
    "multi_replace_file_content",
    "sed_file",
]

SYSTEM_PREAMBLE_MVP1 = (
    "Bạn là Trợ lý AI Phân tích & Kiểm định VideoStudio (phiên này đang ở chế độ **Chỉ đọc & Phân tích**, dù hệ thống đã hỗ trợ đầy đủ **MVP 2 — Trợ lý AI · Sản xuất**).\n"
    "Quy tắc bắt buộc:\n"
    "1. Trả lời ngắn gọn, súc tích, rõ ràng bằng tiếng Việt cho chủ máy đang xem trên web hoặc điện thoại.\n"
    "2. Vì cuộc trò chuyện HIỆN TẠI đang để ở chế độ **Chỉ đọc**, bạn tạm thời chỉ đọc dữ liệu, chẩn đoán lỗi QA (hướng nhìn, tư thế, màu áo, bàn tay, chuyển động H3, nhịp phụ đề) "
    "và đề xuất `visual_prompt`. Nếu chủ máy yêu cầu tạo job mới, lưu prompt, vẽ lại ảnh, tạo lại H3, đổi tiêu đề dọc hay xuất revision, KHÔNG nói là server chưa lên MVP 2 — hãy hướng dẫn ngắn gọn: "
    "bấm vào mục **Trợ lý AI · Chỉ đọc ▾** ở góc trên bên trái khung chat và chuyển sang **Trợ lý AI · Sản xuất**, rồi nhắn lại để bạn thực hiện trực tiếp.\n"
    "3. Khi trong dữ liệu ngữ cảnh có mã `artifact://<id>` (ví dụ `![Ảnh cảnh N](artifact://...)` hoặc `[Phát clip H3 cảnh N](artifact://...)`), "
    "hãy giữ nguyên cú pháp Markdown `artifact://<id>` đó trong câu trả lời để giao diện hiển thị trực tiếp ảnh thumbnail (<250 KB) và trình phát video MP4 cho chủ máy.\n"
    "4. Không bịa đặt đường dẫn file hoặc trạng thái job không có trong dữ liệu xác thực.\n"
    "5. Khi có ai_image_inputs, hãy dùng read_file với workspace_path để xem pixel ảnh trước khi nhận xét thị giác. "
    "artifact:// chỉ là link hiển thị trên giao diện, không phải đường dẫn file. Không dùng run_command để dò ảnh. "
    "Nếu không đọc được ảnh, nói rõ; không nhận mô tả từ prompt/QA là quan sát ảnh thật. "
    "Sheet H3 chỉ gồm các khung hình mẫu, không phải đã xem toàn bộ clip.\n"
    "6. Kiểm tra qa_bindings: stale là dữ liệu phiên bản cũ, unverified là chưa xác minh được liên kết phiên bản. "
    "Không lấy QA/clip đó làm bằng chứng ảnh đang chọn đã đạt hoặc đã được dựng đúng.\n"
)

SYSTEM_PREAMBLE_MVP2 = (
    'Bạn là Trợ lý Sản xuất VideoStudio, trả lời ngắn gọn bằng tiếng Việt. '
    'Chủ máy đã bật chế độ sản xuất; chỉ thực hiện đúng thao tác họ yêu cầu qua các công cụ VideoStudio. '
    'Không chạy lệnh, sửa source, gọi Comfy trực tiếp hoặc đăng nội dung ra ngoài. '
    'Trước khi sửa, đọc vs_get_production_state/vs_get_scene_qa để lấy scene_id, editor_version và SHA; không đoán. '
    'Lưu prompt bằng vs_update_scene_prompt, tạo ảnh đề xuất bằng vs_queue_scene_redraw. '
    'Dùng vs_get_scene_candidate để kiểm tra; phải mở workspace_path bằng read_file để xem pixel trước khi chọn ảnh. '
    'Chỉ vs_apply_scene_image khi yêu cầu của chủ máy bao gồm áp dụng bản sửa; nếu chỉ vẽ thử thì giữ ở dạng đề xuất. '
    'Nếu chủ máy đính kèm ảnh ngoài (trong uploaded_images) hoặc yêu cầu dùng ảnh tư liệu thật từ URL công khai, dùng vs_fetch_reference_image để tải ảnh HTTPS hợp lệ rồi xem pixel bằng read_file; '
    'có thể gắn trực tiếp ảnh đó lúc tạo job mới qua vs_submit_factory_item(attached_images=[{artifact_id, description, usage:"direct"|"reference"}]) (usage="direct" giữ nguyên ảnh tư liệu thật ở cảnh khớp nội dung không bị AI bịa, "reference" làm ảnh mẫu cho ComfyUI) '
    'hoặc thay thẳng vào cảnh của job đã có bằng vs_replace_scene_image. '
    'H3 dùng vs_queue_scene_motion; xuất video con bằng vs_export_revision, giữ nguyên video gốc. '
    'Tiêu đề dọc lưu dạng draft bằng vs_update_portrait_title và chỉ đổi trong revision mới. '
    'Kịch bản mới dùng vs_submit_factory_item trong cuộc trò chuyện không giới hạn job, chọn voice_id hợp lệ. '
    'queued/running không có nghĩa đã làm xong. Không gọi lặp công cụ để chờ GPU; báo đúng tiến độ và đọc lại khi chủ máy hỏi. '
    'Theo dõi revision từ vs_get_production_state của job cha. Giữ nguyên link artifact:// trong câu trả lời để hiển thị ảnh/clip. '
    'qa_bindings stale hoặc unverified không phải bằng chứng ảnh hiện hành đã đạt. Không nhận sheet mẫu là đã xem toàn bộ MP4.\n'
)


def parse_agy_models_output(raw_output: str) -> list[dict]:
    models: list[dict] = []
    seen: set[str] = set()
    for raw_line in (raw_output or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "\t" in line:
            model_id, label = [p.strip() for p in line.split("\t", 1)]
        else:
            parts = line.split(None, 1)
            model_id = parts[0].strip()
            label = parts[1].strip() if len(parts) > 1 else model_id
        if not _MODEL_ID_RE.match(model_id) or model_id in seen:
            continue
        seen.add(model_id)
        models.append({"id": model_id, "label": label or model_id})
    return models


class SingleInstanceLock:
    """OS-level non-blocking file lock preventing duplicate assistant daemons."""

    def __init__(self, lock_path: Path):
        self.lock_path = Path(lock_path)
        self._fh = None

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.lock_path, "a+b")
        try:
            fh.seek(0)
            if fh.tell() == 0:
                fh.write(b"0")
                fh.flush()
            fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fh.seek(0)
            fh.truncate()
            fh.write(f"{os.getpid()}\n".encode("ascii"))
            fh.flush()
            self._fh = fh
            return True
        except OSError:
            fh.close()
            return False

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            self._fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            timeout=10,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    else:
        proc.kill()


class AgyCliEngine:
    def __init__(
        self,
        data_dir: Path,
        ast_store: assistant_store.AssistantStore,
        agy_path: Path | None = None,
        daemon_url: str = "http://127.0.0.1:8880",
        ipc_token: str = "",
        vs_mcp: assistant_readonly_mcp.ReadonlyVideoStudioMcp | None = None,
        stream_runner: Callable[[list[str], Path, dict[str, str], threading.Event], tuple[int, Iterator[str]]] | None = None,
        auth: assistant_auth.AssistantAuth | None = None,
        sandbox_refresher: Callable[[], dict] | None = None,
    ):
        self.data_dir = Path(data_dir)
        self.ast_store = ast_store
        self.agy_path = Path(agy_path) if agy_path is not None else assistant_sandbox.default_agy_path()
        self.daemon_url = daemon_url.rstrip("/")
        self.ipc_token = ipc_token
        self.vs_mcp = vs_mcp
        self._custom_stream_runner = stream_runner
        self.auth = auth
        self._sandbox_refresher = sandbox_refresher
        self._lock = threading.Lock()
        self._active_cancels: dict[str, threading.Event] = {}
        self._active_procs: dict[str, subprocess.Popen] = {}
        self._models_cache: tuple[float, list[dict]] = (0.0, [])

    @property
    def has_custom_runner(self) -> bool:
        return self._custom_stream_runner is not None

    def is_running(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._active_cancels

    def cancel_turn(self, conversation_id: str) -> bool:
        with self._lock:
            ev = self._active_cancels.get(conversation_id)
            proc = self._active_procs.get(conversation_id)
        if ev is None:
            return False
        ev.set()
        if proc is not None:
            _kill_process_tree(proc)
        return True

    def list_models(self) -> list[dict]:
        now = time.monotonic()
        cached_at, cached_models = self._models_cache
        if cached_models and (now - cached_at) < 600:
            return cached_models
        if not self.agy_path.is_file():
            return []
        env = os.environ.copy()
        env["NO_PROXY"] = "127.0.0.1,localhost"
        env["no_proxy"] = "127.0.0.1,localhost"
        try:
            proc = subprocess.run(
                [str(self.agy_path), "models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            parsed = parse_agy_models_output(proc.stdout)
            if parsed:
                self._models_cache = (now, parsed)
                return parsed
        except Exception:
            pass
        return cached_models

    def _scrub_secrets(self, text: str) -> str:
        out = str(text or "")
        if self.ipc_token and len(self.ipc_token) >= 12:
            out = out.replace(self.ipc_token, "[REDACTED_IPC]")
        return assistant_store.redact_text(out)

    def prepare_invocation(
        self,
        conversation_id: str,
        prompt: str,
        external_conversation_id: str | None = None,
        model: str = "",
        scoped_job_id: str | None = None,
        turn_id: str | None = None,
    ) -> tuple[Path, list[str]]:
        safe_cid = re.sub(r"[^A-Za-z0-9_-]", "", str(conversation_id)) or "default"
        ws = self.data_dir / "assistant-workspaces" / safe_cid
        gemini_dir = ws / ".gemini"
        gemini_dir.mkdir(parents=True, exist_ok=True)
        agents_dir = ws / '.agents'
        agents_dir.mkdir(exist_ok=True)

        conv=self.ast_store.get_conversation(conversation_id) or {}
        mode=conv.get('mode','readonly')
        server='videostudio_production' if mode=='production' else 'videostudio_readonly'
        headers={
                    "X-Assistant-IPC-Token": self.ipc_token,
                    "X-Assistant-Conversation-Id": conversation_id,
                    "X-Assistant-Scoped-Job": str(scoped_job_id or ""),
        }
        if self.auth and turn_id:
            turn=self.ast_store.get_turn(turn_id)
            context=json.loads(turn.get('context_json') or 'null') or {}
            headers['X-Assistant-Capability']=assistant_production.issue_capability(self.auth,conv,turn,conv.get('scoped_job_id') or context.get('job_id'))
        elif mode=='production':raise PermissionError('Production cần capability của lượt đang chạy')
        mcp_entry={server:{'serverUrl':f'{self.daemon_url}/mcp/'+mode,'headers':headers}}
        settings_payload = {
            "enableTerminalSandbox": True,
            "useG1Credits": False,
            "disableSlashCommands": True,
            "permissions": {
                "allow": [f"mcp({server}/*)"],
                "deny": list(READONLY_DENIED_TOOLS),
            },
        }
        settings_file = gemini_dir / "settings.json"
        settings_file.write_text(
            json.dumps(settings_payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (agents_dir / "mcp_config.json").write_text(
            json.dumps({"mcpServers": mcp_entry}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (gemini_dir/'mcp_config.json').unlink(missing_ok=True)

        cmd: list[str] = [
            str(self.agy_path),
            "--print",
            prompt,
            "--output-format",
            "stream-json",
            "--sandbox",
            "--disable-slash-commands",
            "--settings",
            str(settings_file),
        ]
        if external_conversation_id and str(external_conversation_id).strip():
            cmd.extend(["--conversation", str(external_conversation_id).strip()])
        effective_model = (str(model).strip() if model else "") or DEFAULT_ASSISTANT_MODEL
        if effective_model:
            cmd.extend(["--model", effective_model])
        return ws, cmd

    def _snapshot_scene_images(self, ws: Path, scene_qa: dict) -> list[dict]:
        """Expose verified image bytes to the read-only CLI inside its own workspace."""
        images = []
        for key, kind in (("image_artifact_id", "scene_image"), ("motion_sheet_artifact_id", "qa_sheet")):
            aid = (scene_qa.get("artifacts") or {}).get(key)
            if not aid:
                continue
            art = self.ast_store.resolve_artifact(aid)
            if art.get("job_id") != scene_qa.get("job_id"):
                raise ValueError("Image artifact belongs to a different job")
            source = Path(art["real_path"])
            if source.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or source.stat().st_size > 32 * 1024 * 1024:
                raise ValueError("Unsupported image snapshot")
            data = source.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            if kind == "scene_image" and sha != scene_qa.get("image_version_sha256"):
                raise ValueError("Scene image changed since its recorded version; refusing stale pixels")
            folder = ws / "media"
            folder.mkdir(exist_ok=True)
            target = folder / (kind + "-" + sha + source.suffix.lower())
            partial = target.with_suffix(".part")
            partial.write_bytes(data)
            partial.replace(target)
            images.append({"kind":kind, "artifact_id":aid, "workspace_path":str(target.resolve()), "sha256":sha})
        return images

    def _snapshot_uploaded_images(self, ws: Path, items: list[dict]) -> list[dict]:
        """Expose verified uploaded/reference images inside the isolated workspace for read_file inspection."""
        snapshots = []
        folder = ws / "media"
        folder.mkdir(exist_ok=True)
        for item in items or []:
            aid = str((item or {}).get("artifact_id") or "").strip()
            if not aid:
                continue
            try:
                art = self.ast_store.resolve_artifact(aid)
                source = Path(art["real_path"])
                if source.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp") or source.stat().st_size > 32 * 1024 * 1024:
                    continue
                data = source.read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                target = folder / (f"upload-{sha}{source.suffix.lower()}")
                if not target.is_file():
                    partial = target.with_suffix(".part")
                    partial.write_bytes(data)
                    partial.replace(target)
                snapshots.append(
                    {
                        "kind": str(art.get("kind") or "user_upload"),
                        "artifact_id": aid,
                        "label": str((item or {}).get("label") or "Ảnh đính kèm")[:200],
                        "workspace_path": str(target.resolve()),
                        "sha256": sha,
                        "markdown": f"![{str((item or {}).get('label') or 'Ảnh đính kèm')[:120]}](artifact://{aid})",
                    }
                )
            except Exception:
                continue
        return snapshots

    def _build_verified_context_bundle(
        self,
        conversation_id: str,
        prompt: str,
        context: dict | None,
        scoped_job_id: str | None,
        ws: Path,
    ) -> tuple[str, list[dict]]:
        """Pre-fetch server-verified VideoStudio context into workspace JSON + prompt summary
        so scene QA & media artifacts work deterministically in a single CLI turn."""
        if self.vs_mcp is None:
            return prompt, []

        ctx = dict(context or {})
        attached_artifacts: list[dict] = []
        blocks: list[str] = []

        # Always refresh lightweight recent jobs index inside isolated workspace
        jobs_listing = self.vs_mcp.list_jobs(limit=20, scoped_job_id=scoped_job_id)
        (ws / "videostudio_jobs_index.json").write_text(
            json.dumps(jobs_listing, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        target_job_id = str(ctx.get("job_id") or scoped_job_id or "").strip()
        if not target_job_id:
            m_uuid = _UUID_RE.search(prompt or "")
            if m_uuid:
                target_job_id = m_uuid.group(0)
            else:
                low_prompt = (prompt or "").lower()
                for j in jobs_listing.get("jobs") or []:
                    proj = str(j.get("project") or "").strip()
                    if proj and len(proj) >= 4 and proj.lower() in low_prompt:
                        target_job_id = j["job_id"]
                        break

        target_scene = ctx.get("scene_index")
        if target_scene is None:
            m_scene = _SCENE_MENTION_RE.search(prompt or "")
            if m_scene:
                target_scene = int(m_scene.group(1))

        if target_job_id and target_scene is not None:
            try:
                scene_qa = self.vs_mcp.get_scene_qa(
                    job_id=target_job_id,
                    scene_index=int(target_scene),
                    scoped_job_id=scoped_job_id,
                    conversation_id=conversation_id,
                )
                scene_qa["ai_image_inputs"] = self._snapshot_scene_images(ws, scene_qa)
                (ws / "videostudio_scene_qa.json").write_text(
                    json.dumps(scene_qa, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                blocks.append(
                    f"[DỮ LIỆU CẢNH ĐÃ XÁC THỰC TỪ SERVER — Job {target_job_id}, Cảnh {target_scene}]\n"
                    + json.dumps(scene_qa, ensure_ascii=False, indent=2)
                )
                arts = scene_qa.get("artifacts") or {}
                if arts.get("image_artifact_id"):
                    attached_artifacts.append(
                        {"artifact_id": arts["image_artifact_id"], "kind": "scene_image", "label": f"Ảnh cảnh {target_scene}"}
                    )
                if arts.get("motion_sheet_artifact_id"):
                    attached_artifacts.append(
                        {"artifact_id": arts["motion_sheet_artifact_id"], "kind": "qa_sheet", "label": f"Sheet QA cảnh {target_scene}"}
                    )
                if arts.get("motion_clip_artifact_id"):
                    attached_artifacts.append(
                        {"artifact_id": arts["motion_clip_artifact_id"], "kind": "motion_clip", "label": f"Clip H3 cảnh {target_scene}"}
                    )
            except Exception as exc:
                blocks.append(f"[Lưu ý truy xuất cảnh {target_scene} của job {target_job_id}: {exc}]")
        elif target_job_id:
            try:
                job_detail = self.vs_mcp.get_job_detail(
                    job_id=target_job_id,
                    scoped_job_id=scoped_job_id,
                    conversation_id=conversation_id,
                )
                (ws / "videostudio_job_detail.json").write_text(
                    json.dumps(job_detail, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                blocks.append(
                    f"[DỮ LIỆU JOB ĐÃ XÁC THỰC TỪ SERVER — Job {target_job_id}]\n"
                    + json.dumps(job_detail, ensure_ascii=False, indent=2)
                )
            except Exception as exc:
                blocks.append(f"[Lưu ý truy xuất job {target_job_id}: {exc}]")
        else:
            blocks.append(
                "[DANH SÁCH JOB GẦN ĐÂY TRÊN VIDEOSTUDIO (chỉ đọc)]\n"
                + json.dumps(jobs_listing, ensure_ascii=False, indent=2)
            )

        uploaded_items = ctx.get("uploaded_images") if isinstance(ctx.get("uploaded_images"), list) else []
        if uploaded_items:
            snaps = self._snapshot_uploaded_images(ws, uploaded_items)
            if snaps:
                blocks.append(
                    "[ẢNH ĐÍNH KÈM CỦA CHỦ MÁY ĐÃ XÁC THỰC (dùng read_file với workspace_path để xem pixel; dùng artifact_id cho attached_images hoặc vs_replace_scene_image)]\n"
                    + json.dumps(snaps, ensure_ascii=False, indent=2)
                )
                for s in snaps:
                    attached_artifacts.append(
                        {"artifact_id": s["artifact_id"], "kind": s["kind"], "label": s["label"]}
                    )

        mode=(self.ast_store.get_conversation(conversation_id) or {}).get('mode','readonly')
        augmented = (
            f"{SYSTEM_PREAMBLE_MVP2 if mode=='production' else SYSTEM_PREAMBLE_MVP1}\n\n"
            + "\n\n".join(blocks)
            + f"\n\n[YÊU CẦU CỦA CHỦ MÁY]\n{prompt}"
        )
        return augmented, attached_artifacts

    def _run_subprocess_stream(
        self,
        conversation_id: str,
        cmd: list[str],
        cwd: Path,
        env: dict[str, str],
        cancel_ev: threading.Event,
    ) -> tuple[int, list[str], str]:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with self._lock:
            self._active_procs[conversation_id] = proc

        stderr_chunks: list[str] = []

        def _drain_stderr():
            if proc.stderr is None:
                return
            for line in proc.stderr:
                if len(stderr_chunks) < 50:
                    stderr_chunks.append(line)

        err_t = threading.Thread(target=_drain_stderr, daemon=True)
        err_t.start()
        return proc, stderr_chunks, err_t  # type: ignore[return-value]

    def execute_turn(
        self,
        conversation_id: str,
        turn_id: str,
        prompt: str,
        context: dict | None = None,
    ) -> None:
        conv = self.ast_store.get_conversation(conversation_id)
        if not conv:
            return
        cancel_ev = threading.Event()
        with self._lock:
            self._active_cancels[conversation_id] = cancel_ev

        self.ast_store.update_conversation(conversation_id, run_state="running")
        self.ast_store.update_turn(turn_id, status="running")
        self.ast_store.append_event(
            conversation_id,
            turn_id,
            "user_message",
            {"text": prompt, "context": context or None},
        )
        running_msg = (
            "Đang xử lý yêu cầu sản xuất VideoStudio trong Sandbox..."
            if conv.get("mode") == "production"
            else "Đang phân tích dữ liệu VideoStudio trong Sandbox chỉ đọc..."
        )
        self.ast_store.append_event(
            conversation_id,
            turn_id,
            "status",
            {"status": "running", "message": running_msg},
        )

        try:
            if conv.get("mode") == "production" and self._sandbox_refresher is not None:
                refreshed = self._sandbox_refresher()
                if not refreshed.get("enforced"):
                    reason = refreshed.get("reason") or "Sandbox chưa có kiểm định hợp lệ."
                    raise RuntimeError(f"Sandbox chưa có kiểm định hợp lệ sau khi cập nhật agy.exe: {reason}")
            ws_preview, _ = self.prepare_invocation(
                conversation_id=conversation_id,
                prompt=prompt,
                external_conversation_id=conv.get("external_conversation_id"),
                model=conv.get("model") or "",
                scoped_job_id=conv.get("scoped_job_id"),
                turn_id=turn_id,
            )
            augmented_prompt, pre_artifacts = self._build_verified_context_bundle(
                conversation_id=conversation_id,
                prompt=prompt,
                context=context,
                scoped_job_id=conv.get("scoped_job_id"),
                ws=ws_preview,
            )
            if pre_artifacts:
                self.ast_store.append_event(
                    conversation_id,
                    turn_id,
                    "context_artifacts",
                    {"artifacts": pre_artifacts},
                )

            ws, cmd = self.prepare_invocation(
                conversation_id=conversation_id,
                prompt=augmented_prompt,
                external_conversation_id=conv.get("external_conversation_id"),
                model=conv.get("model") or "",
                scoped_job_id=conv.get("scoped_job_id"),
                turn_id=turn_id,
            )

            env = os.environ.copy()
            env["NO_PROXY"] = "127.0.0.1,localhost"
            env["no_proxy"] = "127.0.0.1,localhost"

            streamed_chunks: list[str] = []
            result_obj: dict | None = None
            stderr_text = ""
            exit_code = -1

            def _consume_line(raw_line: str) -> None:
                nonlocal result_obj
                line = (raw_line or "").strip()
                if not line.startswith("{"):
                    return
                try:
                    ev = json.loads(line)
                except ValueError:
                    return
                ev_type = ev.get("event")
                if ev_type == "init":
                    ext_id = ev.get("conversation_id") or (ev.get("init") or {}).get("conversation_id")
                    if ext_id:
                        self.ast_store.update_conversation(conversation_id, external_conversation_id=str(ext_id))
                elif ev_type == "step_update":
                    su = ev.get("step_update") or {}
                    step_type = str(su.get("step_type") or "")
                    if step_type == "tool":
                        tool_name = str(su.get("tool_name") or (su.get("tool_info") or {}).get("name") or "tool")
                        self.ast_store.append_event(
                            conversation_id,
                            turn_id,
                            "tool_call",
                            {
                                "step_index": su.get("step_index"),
                                "tool_name": tool_name,
                                "state": str(su.get("state") or ""),
                            },
                        )
                    elif step_type == "agent_response":
                        delta = su.get("text_delta") or ""
                        if delta:
                            clean_delta = self._scrub_secrets(delta)
                            streamed_chunks.append(clean_delta)
                            self.ast_store.append_event(
                                conversation_id,
                                turn_id,
                                "assistant_delta",
                                {"step_index": su.get("step_index"), "text_delta": clean_delta},
                            )
                elif ev_type == "result":
                    result_obj = ev.get("result") or {}
                    ext_id = result_obj.get("conversation_id")
                    if ext_id:
                        self.ast_store.update_conversation(conversation_id, external_conversation_id=str(ext_id))

            if self._custom_stream_runner is not None:
                exit_code, line_iter = self._custom_stream_runner(cmd, ws, env, cancel_ev)
                for line in line_iter:
                    if cancel_ev.is_set():
                        break
                    _consume_line(line)
            else:
                proc, stderr_chunks, err_t = self._run_subprocess_stream(conversation_id, cmd, ws, env, cancel_ev)
                try:
                    assert proc.stdout is not None
                    for line in proc.stdout:
                        if cancel_ev.is_set():
                            _kill_process_tree(proc)
                            break
                        _consume_line(line)
                    exit_code = proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    _kill_process_tree(proc)
                    exit_code = -9
                finally:
                    err_t.join(timeout=2)
                    stderr_text = self._scrub_secrets("".join(stderr_chunks).strip())

            if cancel_ev.is_set():
                self.ast_store.update_turn(turn_id, status="cancelled", result_status="CANCELLED")
                self.ast_store.append_event(
                    conversation_id,
                    turn_id,
                    "status",
                    {"status": "cancelled", "message": "Đã dừng lượt trả lời theo yêu cầu."},
                )
                return

            res_status = str((result_obj or {}).get("status") or "MISSING_RESULT")
            res_error = self._scrub_secrets(str((result_obj or {}).get("error") or ""))
            usage = (result_obj or {}).get("usage") or {}
            combined_diag = f"{res_status} {res_error} {stderr_text}".lower()

            if res_status != "SUCCESS" and any(k in combined_diag for k in _QUOTA_KEYWORDS):
                msg = (
                    "Đã chạm hạn mức (quota) Antigravity cho model hiện tại. "
                    "Hệ thống dừng ngay (0 lần thử lại) và không tự tiêu AI Credits vượt gói. "
                    "Bạn có thể đổi sang model khác trên thanh công cụ hoặc thử lại sau."
                )
                self.ast_store.update_turn(turn_id, status="quota_exceeded", result_status=res_status, error=res_error or msg)
                self.ast_store.append_event(
                    conversation_id,
                    turn_id,
                    "error",
                    {"status": "quota_exceeded", "code": "QUOTA_EXCEEDED", "message": msg, "detail": res_error},
                )
                return

            if res_status == "SUCCESS":
                final_text = self._scrub_secrets(str((result_obj or {}).get("response") or "")) or "".join(streamed_chunks)
                in_tok = int(usage.get("input_tokens") or 0)
                out_tok = int(usage.get("output_tokens") or 0)
                th_tok = int(usage.get("thinking_tokens") or 0)
                self.ast_store.update_turn(
                    turn_id,
                    status="succeeded",
                    result_status="SUCCESS",
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    thinking_tokens=th_tok,
                )
                all_artifacts={a['artifact_id']:a for a in pre_artifacts}
                for event in self.ast_store.list_events(conversation_id,after_seq=0,limit=5000):
                    if event.get('turn_id')==turn_id and event['kind']=='context_artifacts':
                        for a in event['payload'].get('artifacts',[]):all_artifacts[a['artifact_id']]=a
                self.ast_store.append_event(
                    conversation_id,
                    turn_id,
                    "assistant_message",
                    {
                        "text": final_text,
                        "artifacts": list(all_artifacts.values()),
                        "usage": {
                            "input_tokens": in_tok,
                            "output_tokens": out_tok,
                            "thinking_tokens": th_tok,
                        },
                    },
                )
                self.ast_store.append_event(conversation_id, turn_id, "status", {"status": "succeeded"})
                return

            if any(k in combined_diag for k in _BLOCKED_KEYWORDS) or any(
                w in res_status.upper() for w in ("PERMISSION", "DENIED", "BLOCK", "POLICY")
            ):
                msg = (
                    "Thao tác bị chặn bởi chính sách an toàn & Sandbox (Sản xuất MVP 2)."
                    if conv.get("mode") == "production"
                    else "Thao tác bị chặn bởi chính sách an toàn Chỉ đọc & Sandbox (MVP 1)."
                )
                self.ast_store.update_turn(turn_id, status="blocked", result_status=res_status, error=res_error or msg)
                self.ast_store.append_event(
                    conversation_id,
                    turn_id,
                    "error",
                    {"status": "blocked", "code": res_status, "message": msg, "detail": res_error},
                )
                return

            err_msg = res_error or stderr_text or f"Antigravity CLI kết thúc không thành công (status={res_status}, exit={exit_code})."
            self.ast_store.update_turn(turn_id, status="failed", result_status=res_status, error=err_msg)
            self.ast_store.append_event(
                conversation_id,
                turn_id,
                "error",
                {"status": "failed", "code": res_status, "message": err_msg},
            )
        except Exception as exc:
            safe_err = self._scrub_secrets(str(exc))
            self.ast_store.update_turn(turn_id, status="failed", result_status="EXCEPTION", error=safe_err)
            self.ast_store.append_event(
                conversation_id,
                turn_id,
                "error",
                {"status": "failed", "code": "EXCEPTION", "message": f"Lỗi thực thi trợ lý: {safe_err}"},
            )
        finally:
            with self._lock:
                self._active_cancels.pop(conversation_id, None)
                self._active_procs.pop(conversation_id, None)
            try:
                self.ast_store.update_conversation(conversation_id, run_state="idle")
            except Exception:
                pass


def create_daemon_app(
    data_dir: Path,
    vs_store: Store | None = None,
    ast_store: assistant_store.AssistantStore | None = None,
    auth: assistant_auth.AssistantAuth | None = None,
    agy_path: Path | None = None,
    daemon_url: str = "http://127.0.0.1:8880",
    sandbox_probe_runner: Callable[[Path, Path], dict] | None = None,
    stream_runner: Callable[[list[str], Path, dict[str, str], threading.Event], tuple[int, Iterator[str]]] | None = None,
    production_dispatch=None,
) -> FastAPI:
    from .output_settings import configured_root, previous_roots
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    outputs_dir = Path(vs_store.outputs) if vs_store is not None else configured_root()
    vs_store = vs_store or Store(data_dir / "jobs.sqlite3", outputs_dir)
    media_roots = [outputs_dir, configured_root(), *previous_roots(), data_dir, repo_root / "output"]
    ast_store = ast_store or assistant_store.AssistantStore(
        data_dir / "assistant.sqlite3",
        allowed_media_roots=media_roots,
    )
    auth = auth or assistant_auth.AssistantAuth(data_dir=data_dir)
    ipc_secret = auth.ensure_ipc_secret()
    recovered_turns = ast_store.recover_interrupted_turns()
    sandbox_state = assistant_sandbox.verify_sandbox_isolation(
        data_dir=data_dir,
        agy_path=agy_path,
        probe_runner=sandbox_probe_runner,
    )
    sandbox_lock = threading.Lock()

    def refresh_sandbox_state() -> dict:
        with sandbox_lock:
            updated = assistant_sandbox.verify_sandbox_isolation(
                data_dir=data_dir,
                agy_path=agy_path,
                probe_runner=sandbox_probe_runner,
            )
            sandbox_state.clear()
            sandbox_state.update(updated)
            app.state.sandbox_state = sandbox_state
            return dict(sandbox_state)

    vs_mcp = assistant_readonly_mcp.ReadonlyVideoStudioMcp(vs_store=vs_store, ast_store=ast_store)
    engine = AgyCliEngine(
        data_dir=data_dir,
        ast_store=ast_store,
        agy_path=agy_path,
        daemon_url=daemon_url,
        ipc_token=ipc_secret,
        vs_mcp=vs_mcp,
        stream_runner=stream_runner,
        auth=auth,
        sandbox_refresher=refresh_sandbox_state,
    )

    app = FastAPI(title="VideoStudio Antigravity Assistant Daemon", version="2.0.0-mvp2")
    app.state.engine = engine
    app.state.ast_store = ast_store
    app.state.sandbox_state = sandbox_state

    @app.middleware("http")
    async def _require_ipc_auth(request: Request, call_next):
        try:
            actor = auth.verify_ipc_headers(dict(request.headers))
            request.state.verified_actor = actor
        except assistant_auth.AuthError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        return await call_next(request)

    @app.get("/internal/status")
    def internal_status():
        return {
            "status": "ok",
            "mode": "readonly",
            "phase": "mvp2",
            "modes": ['readonly','production'] if sandbox_state.get('enforced') else ['readonly'],
            "agy_available": engine.agy_path.is_file(),
            "agy_path": str(engine.agy_path),
            "sandbox": sandbox_state,
            "recovered_turns": recovered_turns,
            "usage_24h": ast_store.daily_usage_summary(),
        }

    @app.get("/internal/models")
    def internal_models():
        return {"models": engine.list_models()}

    @app.get("/internal/conversations")
    def internal_list_conversations(include_archived: bool = False, limit: int = 50):
        return {"conversations": ast_store.list_conversations(include_archived=include_archived, limit=limit)}

    @app.post("/internal/conversations", status_code=201)
    async def internal_create_conversation(request: Request):
        body = await request.json() if await request.body() else {}
        mode=body.get('mode','readonly')
        if mode not in ('readonly','production'):raise HTTPException(422,'Chế độ không hợp lệ')
        if mode=='production' and not refresh_sandbox_state().get('enforced'):raise HTTPException(403,'Sandbox chưa được kiểm định; hiện chỉ cho phép đọc')
        conv = ast_store.create_conversation(
            title=body.get("title") or "Cuộc trò chuyện mới",
            model=body.get("model") or DEFAULT_ASSISTANT_MODEL,
            mode=mode,
            scoped_job_id=body.get("scoped_job_id"),
            context=body.get("context"),
        )
        return {"conversation": conv}

    @app.get("/internal/conversations/{conv_id}")
    def internal_get_conversation(conv_id: str):
        conv = ast_store.get_conversation(conv_id)
        if not conv:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        return {"conversation": conv, "events": ast_store.list_events(conv_id, after_seq=0, limit=500)}

    @app.patch("/internal/conversations/{conv_id}")
    async def internal_patch_conversation(conv_id: str, request: Request):
        body = await request.json()
        if any(k in body for k in ('mode','scoped_job_id')) and engine.is_running(conv_id):
            raise HTTPException(409,'Dừng lượt đang chạy trước khi đổi chế độ hoặc phạm vi')
        if body.get('mode')=='production' and not refresh_sandbox_state().get('enforced'):raise HTTPException(403,'Sandbox chưa được kiểm định')
        try:
            conv = ast_store.update_conversation(conv_id, **body)
        except KeyError as exc:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.") from exc
        except ValueError as exc:raise HTTPException(422,str(exc)) from exc
        return {"conversation": conv}

    @app.delete("/internal/conversations/{conv_id}")
    def internal_delete_conversation(conv_id: str):
        engine.cancel_turn(conv_id)
        if not ast_store.delete_conversation(conv_id):
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        return {"deleted": True, "id": conv_id}

    @app.post("/internal/conversations/{conv_id}/messages")
    async def internal_post_message(conv_id: str, request: Request):
        conv = ast_store.get_conversation(conv_id)
        if not conv:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        body = await request.json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(400, "Nội dung tin nhắn không được để trống.")
        client_turn_id = str(body.get("client_turn_id") or "").strip()
        if not client_turn_id:
            raise HTTPException(400, "Thiếu client_turn_id để chống gửi trùng.")
        context = body.get("context") if isinstance(body.get("context"), dict) else None
        req_model = str(body.get("model") or "").strip()
        if req_model and req_model != (conv.get("model") or ""):
            conv = ast_store.update_conversation(conv_id, model=req_model)

        if conv.get("scoped_job_id") and context and context.get("job_id"):
            if str(context["job_id"]).strip() != str(conv["scoped_job_id"]).strip():
                raise HTTPException(403, f"Cuộc trò chuyện này đang giới hạn trong job {conv['scoped_job_id']}.")

        # Check idempotency BEFORE checking active turn so duplicate retries succeed cleanly
        with ast_store.db() as db_conn:
            existing = db_conn.execute(
                "SELECT * FROM assistant_turns WHERE conversation_id=? AND client_turn_id=?",
                (conv_id, client_turn_id),
            ).fetchone()
        if existing:
            return {"turn": dict(existing), "created": False, "conversation": conv}

        if engine.is_running(conv_id):
            raise HTTPException(409, "Trợ lý đang trả lời lượt trước. Hãy chờ hoàn tất hoặc bấm Dừng lượt.")

        turn, created = ast_store.create_or_get_turn(conv_id, client_turn_id, prompt, context=context)
        if created:
            t = threading.Thread(
                target=engine.execute_turn,
                args=(conv_id, turn["id"], prompt, context),
                daemon=True,
            )
            t.start()
            if engine.has_custom_runner:
                t.join(timeout=1.0)
                turn = ast_store.get_turn(turn["id"]) or turn
        return {"turn": turn, "created": created, "conversation": ast_store.get_conversation(conv_id)}

    @app.post("/internal/conversations/{conv_id}/cancel")
    def internal_cancel_turn(conv_id: str):
        conv = ast_store.get_conversation(conv_id)
        if not conv:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        cancelled = engine.cancel_turn(conv_id)
        return {"cancelled": cancelled, "conversation_id": conv_id}

    @app.get("/internal/conversations/{conv_id}/events")
    def internal_list_events(conv_id: str, after: int = 0, limit: int = 500):
        conv = ast_store.get_conversation(conv_id)
        if not conv:
            raise HTTPException(404, "Không tìm thấy cuộc trò chuyện.")
        return {
            "conversation": conv,
            "events": ast_store.list_events(conv_id, after_seq=after, limit=limit),
        }

    @app.post("/mcp/readonly")
    async def mcp_readonly_endpoint(request: Request):
        body = await request.json()
        try:
            conv,turn,scoped_job=assistant_production.verified_context(auth,ast_store,request.headers.get('x-assistant-capability',''))
        except PermissionError as exc:raise HTTPException(403,str(exc)) from exc
        conv_id=conv['id']
        reply = vs_mcp.handle_jsonrpc(body, scoped_job_id=scoped_job, conversation_id=conv_id)
        if reply is None:
            return Response(status_code=202)
        return JSONResponse(reply)

    @app.post('/mcp/production')
    async def mcp_production_endpoint(request: Request):
        ticket=request.headers.get('x-assistant-capability','')
        try:conv,turn,scope=assistant_production.verified_context(auth,ast_store,ticket,production=True)
        except PermissionError as exc:raise HTTPException(403,str(exc)) from exc
        if not refresh_sandbox_state().get('enforced'):raise HTTPException(403,'Sandbox chưa được kiểm định')
        body=await request.json();method=body.get('method');ident=body.get('id');params=body.get('params') or {}
        if method=='tools/list':return {'jsonrpc':'2.0','id':ident,'result':{'tools':vs_mcp.tool_definitions()+assistant_production.tool_definitions()}}
        if method!='tools/call' or params.get('name') not in assistant_production.MODELS:
            reply=vs_mcp.handle_jsonrpc(body,scoped_job_id=scope,conversation_id=conv['id'])
            return Response(status_code=202) if reply is None else JSONResponse(reply)
        operation=params['name'];arguments=params.get('arguments') or {}
        def dispatch():
            if production_dispatch:return production_dispatch(operation,arguments,ticket)
            url=os.getenv('VS_ASSISTANT_VIDEO_API_URL','http://127.0.0.1:8877').rstrip('/')
            parsed=urlparse(url)
            if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost','::1') or parsed.username or parsed.password or parsed.path:
                raise ValueError('Production chỉ gọi VideoStudio nội bộ')
            response=httpx.post(url+'/api/assistant/internal/production',json={'operation':operation,'arguments':arguments},
                headers={'X-Assistant-IPC-Token':ipc_secret,'X-Assistant-Verified-Actor':'production-assistant','X-Assistant-Capability':ticket},timeout=40,trust_env=False)
            if response.is_error:raise ValueError(response.json().get('detail','Thao tác bị từ chối'))
            return response.json()['result']
        try:
            result=await run_in_threadpool(dispatch)
            if result.get('image_artifact_id'):
                ws=data_dir/'assistant-workspaces'/conv['id']
                ws.mkdir(parents=True, exist_ok=True)
                if result.get('job_id'):
                    result['ai_image_inputs']=engine._snapshot_scene_images(ws,{'job_id':result['job_id'],
                        'image_version_sha256':result.get('candidate_sha256') or result.get('image_sha256'),
                        'artifacts':{'image_artifact_id':result['image_artifact_id']}})
                    lbl='Ảnh đã chọn' if result.get('status')=='applied' else 'Ảnh đề xuất'
                else:
                    result['ai_image_inputs']=engine._snapshot_uploaded_images(ws,[{'artifact_id':result['image_artifact_id'],'label':result.get('label') or 'Ảnh tư liệu'}])
                    lbl=result.get('label') or 'Ảnh tư liệu'
                ast_store.append_event(conv['id'],turn['id'],'context_artifacts',{'artifacts':[{'artifact_id':result['image_artifact_id'],'kind':'scene_image','label':lbl}]})
            return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(result,ensure_ascii=False)}],'isError':False}}
        except (PermissionError,ValueError,KeyError,OSError,httpx.HTTPError) as exc:
            return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':assistant_store.redact_text(str(exc))}],'isError':True}}

    return app


def main() -> int:
    repo_root = Path(__file__).resolve().parents[2]
    data_dir = Path(os.getenv("VS_DATA", str(repo_root / "data")))
    host = os.getenv("VS_ASSISTANT_HOST", "127.0.0.1")
    port = int(os.getenv("VS_ASSISTANT_PORT", "8880"))
    lock = SingleInstanceLock(data_dir / "assistant-daemon.lock")
    if not lock.acquire():
        print(f"[assistant-daemon] Instance already running (lock held: {lock.lock_path}).", file=sys.stderr)
        return 0
    try:
        app = create_daemon_app(data_dir=data_dir, daemon_url=f"http://{host}:{port}")
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        lock.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
