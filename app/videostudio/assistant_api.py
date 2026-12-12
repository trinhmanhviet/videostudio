"""FastAPI Router for `/api/assistant/*` on VideoStudio Web (`127.0.0.1:8877`).

Enforces:
- Layer-1 Authentication on every endpoint (RS256 Cloudflare Access JWT with array `aud`
  OR explicit HMAC-signed Local Owner Session cookie; zero unauthenticated loopback).
- Same-origin + `X-Assistant-CSRF` on all mutating endpoints.
- Layer-2 `X-Assistant-IPC-Token` when talking to Assistant Daemon (`127.0.0.1:8880`),
  with thread-safe auto-start if the daemon is not yet running.
- Layer-3 Artifact-ID media resolution (`<=250 KB` adaptive JPEG thumbnails & chunked
  HTTP `206 Partial Content` `Range` video streaming).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import assistant_auth, assistant_media, assistant_store
from .paths import DATA_ROOT


def register_assistant_routes(
    app: FastAPI,
    vs_store,
    data_dir: Path | None = None,
    auth: assistant_auth.AssistantAuth | None = None,
    ast_store: assistant_store.AssistantStore | None = None,
    daemon_transport=None,
    daemon_url: str | None = None,
    production_services: dict | None = None,
) -> None:
    resolved_data_dir = Path(data_dir) if data_dir is not None else Path(DATA_ROOT)
    resolved_data_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parents[2]
    app_root = Path(__file__).resolve().parents[1]
    outputs_dir = Path(vs_store.outputs)

    from .output_settings import configured_root, previous_roots
    auth = auth or assistant_auth.AssistantAuth(data_dir=resolved_data_dir)
    media_roots = [outputs_dir, configured_root(), *previous_roots(), resolved_data_dir, repo_root / "output"]
    ast_store = ast_store or assistant_store.AssistantStore(
        resolved_data_dir / "assistant.sqlite3",
        allowed_media_roots=media_roots,
    )
    target_daemon_url = (daemon_url or os.getenv("VS_ASSISTANT_URL", "http://127.0.0.1:8880")).rstrip("/")
    spawn_lock = threading.Lock()
    thumb_cache_dir = resolved_data_dir / "assistant-thumbs"
    production = None
    if production_services:
        from .assistant_production import ProductionService
        production = ProductionService(vs_store, ast_store, auth, **production_services)

    @app.post('/api/assistant/internal/production')
    async def assistant_production_action(request: Request):
        try:
            auth.verify_ipc_headers(dict(request.headers))
        except assistant_auth.AuthError as exc:
            return JSONResponse({'detail':exc.detail},status_code=exc.status_code)
        if production is None:
            return JSONResponse({'detail':'Dịch vụ sản xuất chưa được cấu hình'},status_code=503)
        body=await request.json()
        if not isinstance(body,dict) or set(body)!={'operation','arguments'}:
            return JSONResponse({'detail':'Chỉ nhận công cụ và tham số nghiệp vụ'},status_code=422)
        try:
            result=await run_in_threadpool(production.execute,request.headers.get('x-assistant-capability',''),body['operation'],body['arguments'])
            return {'result':result}
        except PermissionError as exc:return JSONResponse({'detail':str(exc)},status_code=403)
        except KeyError:return JSONResponse({'detail':'Không tìm thấy job, cảnh hoặc tác vụ'},status_code=404)
        except ValueError as exc:return JSONResponse({'detail':str(exc)},status_code=409)

    def _ipc_headers(actor: str) -> dict[str, str]:
        return {
            "X-Assistant-IPC-Token": auth.ensure_ipc_secret(),
            "X-Assistant-Verified-Actor": actor,
        }

    def _ensure_daemon_ready() -> None:
        if daemon_transport is not None:
            return
        headers = _ipc_headers("healthcheck")
        try:
            with httpx.Client(base_url=target_daemon_url, timeout=1.5, trust_env=False) as c:
                r = c.get("/internal/status", headers=headers)
                if r.status_code == 200:
                    return
        except Exception:
            pass

        with spawn_lock:
            try:
                with httpx.Client(base_url=target_daemon_url, timeout=1.5, trust_env=False) as c:
                    r = c.get("/internal/status", headers=headers)
                    if r.status_code == 200:
                        return
            except Exception:
                pass

            log_dir = resolved_data_dir / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            out_log = open(log_dir / "assistant.out.log", "a", encoding="utf-8")
            err_log = open(log_dir / "assistant.err.log", "a", encoding="utf-8")
            env = os.environ.copy()
            env["VS_DATA"] = str(resolved_data_dir)
            env["NO_PROXY"] = "127.0.0.1,localhost"
            env["no_proxy"] = "127.0.0.1,localhost"
            flags = 0
            if os.name == "nt":
                flags = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "DETACHED_PROCESS", 0)
                    | getattr(subprocess, "CREATE_NO_WINDOW", 0)
                )
            subprocess.Popen(
                [sys.executable, "-m", "videostudio.assistant_daemon"],
                cwd=str(app_root),
                env=env,
                stdout=out_log,
                stderr=err_log,
                creationflags=flags,
            )
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                time.sleep(0.25)
                try:
                    with httpx.Client(base_url=target_daemon_url, timeout=1.5, trust_env=False) as c:
                        r = c.get("/internal/status", headers=headers)
                        if r.status_code == 200:
                            return
                except Exception:
                    continue

    def _call_daemon(
        method: str,
        path: str,
        actor: str,
        json_body: dict | None = None,
        params: dict | None = None,
        timeout: float = 15.0,
    ) -> httpx.Response:
        headers = _ipc_headers(actor)
        if daemon_transport is not None:
            return daemon_transport.request(method, path, json=json_body, params=params, headers=headers)

        _ensure_daemon_ready()
        try:
            with httpx.Client(base_url=target_daemon_url, timeout=timeout, trust_env=False) as client:
                return client.request(method, path, json=json_body, params=params, headers=headers)
        except httpx.RequestError as exc:
            # Wait briefly and retry once if daemon is restarting
            _ensure_daemon_ready()
            try:
                with httpx.Client(base_url=target_daemon_url, timeout=timeout, trust_env=False) as client:
                    return client.request(method, path, json=json_body, params=params, headers=headers)
            except httpx.RequestError as exc2:
                raise HTTPException(503, f"Không kết nối được Assistant Daemon (8880): {exc2}") from exc

    def _relay_json(resp: httpx.Response) -> JSONResponse:
        try:
            payload = resp.json()
        except Exception:
            payload = {"detail": resp.text or f"Upstream HTTP {resp.status_code}"}
        return JSONResponse(payload, status_code=resp.status_code)

    def _authenticate_or_json(request: Request, require_csrf: bool | None = None):
        try:
            return auth.authenticate(request, require_csrf=require_csrf), None
        except assistant_auth.AuthError as exc:
            return None, JSONResponse(
                {"authenticated": False, "detail": exc.detail},
                status_code=exc.status_code,
            )

    @app.post("/api/assistant/auth/local")
    async def assistant_local_login(request: Request):
        origin = (request.headers.get("origin") or "").strip()
        host = (request.headers.get("host") or "").strip().lower()
        if origin and (urlparse(origin).netloc or "").strip().lower() != host:
            return JSONResponse({"authenticated": False, "detail": "Từ chối đăng nhập khác nguồn."}, status_code=403)
        body = await request.json() if await request.body() else {}
        try:
            cookie_val, csrf = auth.exchange_owner_key(str(body.get("owner_key") or ""))
        except assistant_auth.AuthError as exc:
            return JSONResponse({"authenticated": False, "detail": exc.detail}, status_code=exc.status_code)
        resp = JSONResponse(
            {
                "authenticated": True,
                "actor": "local-owner",
                "source": "local_session",
                "csrf_token": csrf,
            }
        )
        resp.set_cookie(
            key=assistant_auth.SESSION_COOKIE,
            value=cookie_val,
            max_age=assistant_auth.SESSION_TTL_SECONDS,
            httponly=True,
            samesite="strict",
            secure=(request.url.scheme == "https"),
            path="/",
        )
        return resp

    @app.post("/api/assistant/auth/logout")
    def assistant_local_logout(request: Request):
        _, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        resp = JSONResponse({"authenticated": False})
        resp.delete_cookie(key=assistant_auth.SESSION_COOKIE, path="/")
        return resp

    @app.get("/api/assistant/session")
    def assistant_session(request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        return {
            "authenticated": True,
            "actor": identity.actor,
            "source": identity.source,
            "csrf_token": identity.csrf_token,
            "owner_key_hint": "data/assistant-owner.key",
        }

    @app.get("/api/assistant/status")
    def assistant_status(request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon("GET", "/internal/status", actor=identity.actor)
        return _relay_json(resp)

    @app.get("/api/assistant/models")
    def assistant_models(request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon("GET", "/internal/models", actor=identity.actor, timeout=25.0)
        return _relay_json(resp)

    @app.post("/api/assistant/uploads", status_code=201)
    async def assistant_upload_image(request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        from urllib.parse import unquote
        from . import assistant_uploads
        ctype = (request.headers.get("content-type") or "").lower()
        label = unquote((request.headers.get("x-assistant-filename") or "").strip())
        conv_id = (request.headers.get("x-assistant-conversation-id") or "").strip() or None
        if ctype.startswith("multipart/form-data"):
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise HTTPException(400, "Thiếu tệp ảnh tải lên.")
            raw = await up.read()
            label = str(form.get("label") or getattr(up, "filename", "") or label or "Ảnh đính kèm")
            conv_id = str(form.get("conversation_id") or conv_id or "").strip() or None
        else:
            raw = await request.body()
            label = label or "Ảnh đính kèm"
        try:
            saved = await run_in_threadpool(
                assistant_uploads.save_uploaded_image,
                ast_store,
                resolved_data_dir,
                raw,
                label,
                "user_upload",
                conv_id,
            )
            return JSONResponse(saved, status_code=201)
        except ValueError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=422)
        except PermissionError as exc:
            return JSONResponse({"detail": str(exc)}, status_code=403)

    @app.get("/api/assistant/conversations")
    def assistant_list_conversations(request: Request, include_archived: bool = False, limit: int = 50):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon(
            "GET",
            "/internal/conversations",
            actor=identity.actor,
            params={"include_archived": include_archived, "limit": limit},
        )
        return _relay_json(resp)

    @app.post("/api/assistant/conversations")
    async def assistant_create_conversation(request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        body = await request.json() if await request.body() else {}
        resp = _call_daemon("POST", "/internal/conversations", actor=identity.actor, json_body=body)
        return _relay_json(resp)

    @app.get("/api/assistant/conversations/{conv_id}")
    def assistant_get_conversation(conv_id: str, request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon("GET", f"/internal/conversations/{conv_id}", actor=identity.actor)
        return _relay_json(resp)

    @app.patch("/api/assistant/conversations/{conv_id}")
    async def assistant_patch_conversation(conv_id: str, request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        body = await request.json()
        resp = _call_daemon("PATCH", f"/internal/conversations/{conv_id}", actor=identity.actor, json_body=body)
        return _relay_json(resp)

    @app.delete("/api/assistant/conversations/{conv_id}")
    def assistant_delete_conversation(conv_id: str, request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon("DELETE", f"/internal/conversations/{conv_id}", actor=identity.actor)
        return _relay_json(resp)

    @app.post("/api/assistant/conversations/{conv_id}/messages")
    async def assistant_send_message(conv_id: str, request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        body = await request.json()
        resp = _call_daemon(
            "POST",
            f"/internal/conversations/{conv_id}/messages",
            actor=identity.actor,
            json_body=body,
            timeout=25.0,
        )
        return _relay_json(resp)

    @app.post("/api/assistant/conversations/{conv_id}/cancel")
    def assistant_cancel_turn(conv_id: str, request: Request):
        identity, err = _authenticate_or_json(request, require_csrf=True)
        if err is not None:
            return err
        assert identity is not None
        resp = _call_daemon("POST", f"/internal/conversations/{conv_id}/cancel", actor=identity.actor)
        return _relay_json(resp)

    @app.get("/api/assistant/conversations/{conv_id}/events")
    async def assistant_events(conv_id: str, request: Request, after: int = 0, stream: int = 0):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None

        wants_sse = bool(stream) or ("text/event-stream" in (request.headers.get("accept") or "").lower())
        if not wants_sse:
            resp = _call_daemon(
                "GET",
                f"/internal/conversations/{conv_id}/events",
                actor=identity.actor,
                params={"after": after},
            )
            return _relay_json(resp)

        async def _sse_generator():
            cursor = int(after)
            ticks = 0
            last_state = None
            max_ticks = 240  # ~84s per connection; client reconnects automatically with after=cursor
            while ticks < max_ticks:
                if await request.is_disconnected():
                    break
                try:
                    resp = await asyncio.to_thread(
                        _call_daemon,
                        "GET",
                        f"/internal/conversations/{conv_id}/events",
                        identity.actor,
                        None,
                        {"after": cursor},
                        10.0,
                    )
                    if resp.status_code != 200:
                        yield f"event: error\ndata: {json.dumps({'status': resp.status_code})}\n\n"
                        break
                    data = resp.json()
                    events = data.get("events") or []
                    conv_meta = data.get("conversation") or {}
                    cur_state = conv_meta.get("run_state")
                    for ev in events:
                        cursor = max(cursor, int(ev["seq"]))
                        yield f"id: {ev['seq']}\nevent: assistant\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    if cur_state != last_state:
                        last_state = cur_state
                        yield f"event: run_state\ndata: {json.dumps({'run_state': cur_state, 'last_seq': cursor})}\n\n"
                    elif ticks % 25 == 0:
                        yield ": keepalive\n\n"
                except Exception as exc:
                    yield f"event: error\ndata: {json.dumps({'detail': str(exc)})}\n\n"
                    break
                ticks += 1
                await asyncio.sleep(0.35)

        return StreamingResponse(
            _sse_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/assistant/media/{artifact_id}")
    def assistant_serve_media(artifact_id: str, request: Request, variant: str = "raw"):
        identity, err = _authenticate_or_json(request, require_csrf=False)
        if err is not None:
            return err
        assert identity is not None
        try:
            art = ast_store.resolve_artifact(artifact_id)
        except KeyError:
            raise HTTPException(404, "Không tìm thấy tài nguyên media.")
        except PermissionError as exc:
            raise HTTPException(403, str(exc))

        real_path = Path(art["real_path"])
        mime = str(art.get("mime") or "application/octet-stream")

        if variant == "thumb" and mime.startswith("image/"):
            thumb = assistant_media.make_adaptive_thumbnail(
                source_path=real_path,
                cache_dir=thumb_cache_dir,
                max_bytes=assistant_media.MAX_THUMB_BYTES,
            )
            return FileResponse(
                thumb,
                media_type="image/jpeg",
                headers={"Cache-Control": "private, max-age=3600"},
            )

        file_size = real_path.stat().st_size
        range_hdr = request.headers.get("range")
        if range_hdr:
            try:
                start, end, length = assistant_media.parse_byte_range(range_hdr, file_size)
            except ValueError:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})
            return StreamingResponse(
                assistant_media.iter_file_range(real_path, start, end),
                status_code=206,
                media_type=mime,
                headers={
                    "Accept-Ranges": "bytes",
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Content-Length": str(length),
                    "Cache-Control": "private, max-age=3600",
                },
            )

        if file_size == 0:
            return Response(content=b"", media_type=mime, headers={"Accept-Ranges": "bytes", "Content-Length": "0"})
        return StreamingResponse(
            assistant_media.iter_file_range(real_path, 0, file_size - 1),
            status_code=200,
            media_type=mime,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
                "Cache-Control": "private, max-age=3600",
            },
        )
