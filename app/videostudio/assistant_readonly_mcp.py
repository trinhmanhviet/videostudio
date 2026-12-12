"""Strictly Read-Only VideoStudio MCP Server for MVP 1.

Exposes zero mutating tools. Every read tool verifies job existence and optional
scoped-job restrictions directly against `Store` / `SceneEditor` on the server
side, redacts sensitive log fields, and registers safe `artifact_id` tokens for
inline `<250 KB` thumbnails and `206 Partial Content` MP4 playback.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .assistant_store import AssistantStore, sanitize_payload
from .scene_editor import SceneEditor


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class ReadonlyVideoStudioMcp:
    def __init__(self, vs_store, ast_store: AssistantStore):
        self.vs_store = vs_store
        self.ast_store = ast_store
        self.editor = SceneEditor(vs_store)

    def _check_scope(self, job_id: str, scoped_job_id: str | None) -> None:
        if scoped_job_id and str(scoped_job_id).strip() and str(job_id).strip() != str(scoped_job_id).strip():
            raise PermissionError(f"Phiên hiện tại chỉ được phép truy cập job {scoped_job_id}.")

    def list_jobs(self, limit: int = 15, state: str | None = None, scoped_job_id: str | None = None) -> dict:
        items = self.vs_store.list()
        if scoped_job_id:
            items = [j for j in items if j["id"] == scoped_job_id]
        if state:
            items = [j for j in items if j.get("state") == state]
        lim = max(1, min(int(limit or 15), 50))
        summary = []
        for j in items[:lim]:
            req = j.get("request") or {}
            summary.append(
                {
                    "job_id": j["id"],
                    "project": req.get("project") or j.get("project") or "",
                    "state": j.get("state"),
                    "stage": j.get("stage"),
                    "progress": j.get("progress"),
                    "voice_id": req.get("voice_id"),
                    "motion_mode": req.get("motion_mode"),
                    "error": j.get("error"),
                    "updated": j.get("updated"),
                }
            )
        return {"count": len(summary), "jobs": summary}

    def get_job_detail(self, job_id: str, scoped_job_id: str | None = None, conversation_id: str | None = None) -> dict:
        self._check_scope(job_id, scoped_job_id)
        job = self.vs_store.get(job_id)
        if not job:
            raise KeyError(f"Không tìm thấy job {job_id}")
        cp = job.get("checkpoints") or {}
        req = job.get("request") or {}
        img_scenes = (cp.get("images") or {}).get("scenes") or []
        script_scenes = (cp.get("script") or {}).get("scenes") or []
        events = [
            {"seq": e.get("seq"), "stage": e.get("stage"), "event": e.get("event"), "detail": e.get("detail")}
            for e in (job.get("events") or [])[-20:]
        ]
        drive_rows = []
        with self.vs_store.db() as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='drive_files'").fetchone():
                for r in db.execute(
                    "SELECT kind, size, duration, web_link, trashed FROM drive_files WHERE job_id=? ORDER BY kind",
                    (job_id,),
                ).fetchall():
                    drive_rows.append(dict(r))

        final_artifacts = {}
        render_cp = cp.get("render") or {}
        for key, kind in (("video_ngang", "final_video"), ("video", "final_video")):
            vp = render_cp.get(key)
            if vp and Path(vp).is_file():
                try:
                    art = self.ast_store.register_artifact(
                        real_path=Path(vp),
                        kind=kind,
                        mime="video/mp4",
                        conversation_id=conversation_id,
                        job_id=job_id,
                    )
                    final_artifacts[key] = art["id"]
                except PermissionError:
                    pass

        return sanitize_payload(
            {
                "job_id": job["id"],
                "project": req.get("project") or "",
                "state": job.get("state"),
                "stage": job.get("stage"),
                "error": job.get("error"),
                "scene_count": len(img_scenes) or len(script_scenes),
                "short_title": render_cp.get("short_title"),
                "verify": cp.get("verify"),
                "drive_files": drive_rows,
                "final_video_artifacts": final_artifacts,
                "recent_events": events,
            }
        )

    def get_scene_qa(
        self,
        job_id: str,
        scene_index: int,
        scoped_job_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict:
        """`scene_index` is 1-based (matching VideoStudio UI: Cảnh 1..N)."""
        self._check_scope(job_id, scoped_job_id)
        job = self.vs_store.get(job_id)
        if not job:
            raise KeyError(f"Không tìm thấy job {job_id}")
        idx0 = int(scene_index) - 1
        cp = job.get("checkpoints") or {}
        script_scenes = (cp.get("script") or {}).get("scenes") or []
        img_scenes = (cp.get("images") or {}).get("scenes") or []
        total = max(len(script_scenes), len(img_scenes))
        if idx0 < 0 or idx0 >= total:
            raise ValueError(f"Cảnh {scene_index} nằm ngoài phạm vi (1..{total}).")

        s_script = script_scenes[idx0] if idx0 < len(script_scenes) else {}
        s_img = img_scenes[idx0] if idx0 < len(img_scenes) else {}
        scene_id = s_img.get("scene_id") or s_script.get("scene_id") or f"scene-{idx0:04d}"

        # Prefer active SceneEditor view if initialized so edits are reflected accurately
        img_path_str = s_img.get("path")
        img_sha = None
        editor_version = None
        try:
            ed_view = self.editor.view(job_id)
            if ed_view and idx0 < len(ed_view.get("scenes") or []):
                ed_row = ed_view["scenes"][idx0]
                scene_id = ed_row['scene_id']
                editor_version = ed_view['version']
                img_path_str = ed_row.get("image_path") or img_path_str
                img_sha = ed_row.get("image_sha256")
        except Exception:
            pass

        img_path = Path(img_path_str) if img_path_str else None
        if img_path and img_path.is_file() and not img_sha:
            img_sha = _sha256_file(img_path)

        image_qa = None
        if img_path:
            rev_path = img_path.with_suffix(".review.json")
            if rev_path.is_file():
                try:
                    image_qa = json.loads(rev_path.read_text(encoding="utf-8"))
                except Exception:
                    image_qa = None

        # Locate motion clip + Video QA (.qa.json & .sheet.jpg)
        clip_path = Path(s_img["motion_clip"]) if s_img.get("motion_clip") else None
        job_out = Path(job["output"])
        motion_dir = job_out / "motion"
        if (not clip_path or not clip_path.is_file()) and motion_dir.is_dir():
            candidates = sorted(motion_dir.glob(f"scene-{idx0:04d}-*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            if candidates:
                clip_path = candidates[0]

        video_qa = None
        sheet_path = None
        motion_sha = None
        if clip_path and clip_path.is_file():
            motion_sha = _sha256_file(clip_path)
            qa_p = clip_path.with_suffix(".qa.json")
            if qa_p.is_file():
                try:
                    video_qa = json.loads(qa_p.read_text(encoding="utf-8"))
                except Exception:
                    video_qa = None
            sh_p = clip_path.with_suffix(".sheet.jpg")
            if sh_p.is_file():
                sheet_path = sh_p

        def binding(record, expected):
            if not record:
                return "missing"
            sha = record.get("sha256")
            return "unverified" if not sha or not expected else "current" if sha == expected else "stale"

        motion_receipt = {}
        if clip_path and clip_path.is_file():
            try:
                motion_receipt = json.loads(clip_path.with_suffix(".json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        source_image_sha = motion_receipt.get("image_sha256")
        qa_bindings = {
            "image_qa": binding(image_qa, img_sha),
            "video_qa": binding(video_qa, motion_sha),
            "motion_input": ("missing" if not motion_sha else "unverified" if not source_image_sha else "current" if source_image_sha == img_sha else "stale"),
        }

        artifacts = {
            "image_artifact_id": None,
            "motion_sheet_artifact_id": None,
            "motion_clip_artifact_id": None,
        }
        if img_path and img_path.is_file():
            try:
                art = self.ast_store.register_artifact(
                    real_path=img_path,
                    kind="scene_image",
                    mime="image/png" if img_path.suffix.lower() == ".png" else "image/jpeg",
                    conversation_id=conversation_id,
                    job_id=job_id,
                    scene_id=scene_id,
                    scene_index=int(scene_index),
                )
                artifacts["image_artifact_id"] = art["id"]
            except PermissionError:
                pass
        if sheet_path and sheet_path.is_file():
            try:
                art = self.ast_store.register_artifact(
                    real_path=sheet_path,
                    kind="qa_sheet",
                    mime="image/jpeg",
                    conversation_id=conversation_id,
                    job_id=job_id,
                    scene_id=scene_id,
                    scene_index=int(scene_index),
                )
                artifacts["motion_sheet_artifact_id"] = art["id"]
            except PermissionError:
                pass
        if clip_path and clip_path.is_file():
            try:
                art = self.ast_store.register_artifact(
                    real_path=clip_path,
                    kind="motion_clip",
                    mime="video/mp4",
                    conversation_id=conversation_id,
                    job_id=job_id,
                    scene_id=scene_id,
                    scene_index=int(scene_index),
                )
                artifacts["motion_clip_artifact_id"] = art["id"]
            except PermissionError:
                pass

        neighbors = {}
        if idx0 > 0 and idx0 - 1 < len(script_scenes):
            neighbors["previous_scene"] = {
                "scene_index": idx0,
                "narration": script_scenes[idx0 - 1].get("narration"),
                "visual_prompt": script_scenes[idx0 - 1].get("visual_prompt"),
            }
        if idx0 + 1 < len(script_scenes):
            neighbors["next_scene"] = {
                "scene_index": idx0 + 2,
                "narration": script_scenes[idx0 + 1].get("narration"),
                "visual_prompt": script_scenes[idx0 + 1].get("visual_prompt"),
            }

        embed_hints = []
        if artifacts["image_artifact_id"]:
            embed_hints.append(f"![Ảnh cảnh {scene_index}](artifact://{artifacts['image_artifact_id']})")
        if artifacts["motion_sheet_artifact_id"]:
            embed_hints.append(f"![Sheet chuyển động cảnh {scene_index}](artifact://{artifacts['motion_sheet_artifact_id']})")
        if artifacts["motion_clip_artifact_id"]:
            embed_hints.append(f"[Phát clip H3 cảnh {scene_index}](artifact://{artifacts['motion_clip_artifact_id']})")

        return sanitize_payload(
            {
                "job_id": job_id,
                "project": (job.get("request") or {}).get("project") or "",
                "scene_index": int(scene_index),
                "scene_id": scene_id,
                "editor_version": editor_version,
                "duration_seconds": s_img.get("duration"),
                "narration": s_script.get("narration") or "",
                "visual_prompt": s_script.get("visual_prompt") or "",
                "image_version_sha256": img_sha,
                "motion_version_sha256": motion_sha,
                "image_qa": image_qa,
                "video_qa": video_qa,
                "qa_bindings": qa_bindings,
                "neighbors": neighbors,
                "artifacts": artifacts,
                "markdown_embed_links": embed_hints,
            }
        )

    def get_service_logs(self, limit: int = 30) -> dict:
        lim = max(1, min(int(limit or 30), 100))
        with self.vs_store.db() as db:
            events = [dict(r) for r in db.execute("SELECT * FROM events ORDER BY seq DESC LIMIT ?", (lim,)).fetchall()]
        return sanitize_payload({"recent_events": events})

    def tool_definitions(self) -> list[dict]:
        return [
            {
                "name": "vs_list_jobs",
                "description": "Liệt kê danh sách các job video gần đây và trạng thái hàng đợi của VideoStudio (chỉ đọc).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "description": "Số lượng job tối đa (1..50)."},
                        "state": {"type": "string", "description": "Lọc theo trạng thái (running, queued, failed, completed, cancelled)."},
                    },
                },
            },
            {
                "name": "vs_get_job_detail",
                "description": "Xem thông tin chi tiết, tiến độ từng bước, sự kiện gần nhất và link Google Drive của một job video.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"job_id": {"type": "string", "description": "UUID của job video."}},
                    "required": ["job_id"],
                },
            },
            {
                "name": "vs_get_scene_qa",
                "description": "Truy xuất dữ liệu đã xác thực của một cảnh cụ thể (1-based scene_index): lời thoại, visual_prompt, kết quả Image QA 1.2, Video QA 1.2 và nhận mã artifact://<id> để nhúng ảnh/clip trực tiếp vào khung chat cho chủ máy xem trên điện thoại.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "job_id": {"type": "string", "description": "UUID của job video."},
                        "scene_index": {"type": "integer", "description": "Số thứ tự cảnh (bắt đầu từ 1)."},
                    },
                    "required": ["job_id", "scene_index"],
                },
            },
            {
                "name": "vs_get_service_logs",
                "description": "Đọc nhật ký sự kiện hệ thống gần nhất của VideoStudio (đã ẩn thông tin nhạy cảm).",
                "inputSchema": {
                    "type": "object",
                    "properties": {"limit": {"type": "integer", "description": "Số dòng sự kiện tối đa (1..100)."}},
                },
            },
        ]

    def handle_jsonrpc(
        self,
        body: dict,
        scoped_job_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict | None:
        method = body.get("method")
        req_id = body.get("id")
        params = body.get("params") or {}

        if method == "notifications/initialized" or req_id is None:
            return None
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "videostudio-readonly-mcp", "version": "1.0.0"},
                },
            }
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": self.tool_definitions()}}
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            try:
                if name == "vs_list_jobs":
                    out = self.list_jobs(
                        limit=args.get("limit", 15),
                        state=args.get("state"),
                        scoped_job_id=scoped_job_id,
                    )
                elif name == "vs_get_job_detail":
                    out = self.get_job_detail(
                        job_id=str(args["job_id"]),
                        scoped_job_id=scoped_job_id,
                        conversation_id=conversation_id,
                    )
                elif name == "vs_get_scene_qa":
                    out = self.get_scene_qa(
                        job_id=str(args["job_id"]),
                        scene_index=int(args["scene_index"]),
                        scoped_job_id=scoped_job_id,
                        conversation_id=conversation_id,
                    )
                elif name == "vs_get_service_logs":
                    out = self.get_service_logs(limit=args.get("limit", 30))
                else:
                    raise PermissionError(f"Công cụ '{name}' không được phép trong chế độ Read-Only MVP 1.")
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                        "isError": False,
                    },
                }
            except Exception as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"Error: {exc}"}],
                        "isError": True,
                    },
                }
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }
