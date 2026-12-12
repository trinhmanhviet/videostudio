# VideoStudio Antigravity Web Assistant (MVP 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build MVP 1 (Read-Only Analyst & Media Inspection) of the Antigravity Web Assistant inside VideoStudio so the owner can inspect jobs, view scene images/H3 clips (`<= 250 KB` adaptive thumbnails + `206 Partial Content` streaming), and ask `agy.exe` (`--sandbox`, read-only) to diagnose QA issues directly from a mobile/desktop browser without Remote Desktop.

**Architecture:** `VideoStudio FastAPI (127.0.0.1:8877)` authenticates every `/api/assistant/*` request cryptographically (Cloudflare Access RS256 JWT with array `aud` support, or an explicit HMAC-signed Local Owner Session cookie bootstrapped from an NTFS-ACL-protected owner key file — zero unauthenticated loopback bypass), serves `/api/assistant/media/{artifact_id}` with symlink-resolved containment, and proxies chat/SSE over an `X-Assistant-IPC-Token`-authenticated channel to a single-instance `assistant_daemon.py (127.0.0.1:8880)` backed by `data/assistant.sqlite3`, an active Windows sandbox isolation probe, and a strictly read-only VideoStudio HTTP MCP endpoint consumed by `agy.exe --sandbox --output-format stream-json`.

**Tech Stack:** Python 3.12, FastAPI, SQLite3, `PyJWT` + `cryptography` (RS256 JWKS), Pillow (adaptive `<= 250 KB` JPEG compression), `httpx`, Windows `msvcrt` + `icacls`, Antigravity CLI (`agy.exe`), Vanilla JS / CSS SPA (`app/static/`).

---

## File Structure Map

- **Create `app/videostudio/assistant_auth.py`**: Cryptographic Cloudflare Access RS256 JWT verification (array `aud`), Local Owner Session cookie (`vs_assistant_session`) backed by NTFS-ACL-locked `data/assistant-owner.key`, CSRF token derivation/verification, and `data/assistant-ipc.secret` IPC authentication.
- **Create `app/videostudio/assistant_sandbox.py`**: Windows OS build check (`>= 26100`) and active canary isolation probe (`verify_sandbox_isolation`) verifying `--sandbox` blocks writes outside an allowed workspace; fail-closed read-only enforcement.
- **Create `app/videostudio/assistant_store.py`**: SQLite persistence (`data/assistant.sqlite3`) for conversations, idempotent turns (`client_turn_id`), monotonic `seq` events with sensitive-data redaction, artifact registry (`artifact_id` -> strict `resolve()`), quota usage ledger, and crash recovery (`interrupted` without auto-replay).
- **Create `app/videostudio/assistant_media.py`**: Adaptive JPEG thumbnail generator guaranteeing `<= 256_000` bytes and chunked (`64 KB`) HTTP `Range` (`206 Partial Content`) media streamer.
- **Create `app/videostudio/assistant_readonly_mcp.py`**: Strictly read-only JSON-RPC 2.0 HTTP MCP handler (`vs_list_jobs`, `vs_get_job_detail`, `vs_get_scene_qa`, `vs_get_service_logs`) plus server-side verification of `{job_id, scene_index}` context attachments.
- **Create `app/videostudio/assistant_daemon.py`**: Single-instance (`msvcrt.locking`) background HTTP server on `127.0.0.1:8880`, dynamic `agy.exe models` discovery, `AgyCliEngine` (`--sandbox`, read-only policy, `result.status == "SUCCESS"` check, fail-fast `quota_exceeded` with zero retry, process-tree turn cancel).
- **Create `app/videostudio/assistant_api.py`**: FastAPI router mounted at `/api/assistant/*` on `8877`, enforcing Layer-1 auth + CSRF, auto-starting `assistant_daemon.py` safely, proxying REST + SSE `/events?after={seq}`, and serving `/api/assistant/media/{artifact_id}`.
- **Create `app/scripts/start_assistant.ps1`**: Official background launcher for `assistant_daemon.py`.
- **Create `app/static/assistant-workspace.css` & `app/static/assistant-workspace.js`**: Full `Trợ lý AI` left-nav page + floating `🤖 Trợ lý` drawer across all pages + inline `artifact://<id>` thumbnails & `206` video player + local owner key login prompt.
- **Modify `app/videostudio/api.py`**, **`app/static/index.html`**, **`app/static/content-studio.js`**, **`app/static/studio-details.js`**: Minimal registration hooks mounting `register_assistant_routes`, the `Trợ lý AI` nav tab, and the `🤖 Hỏi Trợ lý AI về cảnh này` inspector button.
- **Create Tests**:
  - `app/tests/test_assistant_auth.py`
  - `app/tests/test_assistant_sandbox.py`
  - `app/tests/test_assistant_store.py`
  - `app/tests/test_assistant_media.py`
  - `app/tests/test_assistant_readonly_mcp.py`
  - `app/tests/test_assistant_daemon.py`
  - `app/tests/test_assistant_api.py`

---

### Task 1: Layer 1 & Layer 2 Security (`assistant_auth.py`)

**Files:**
- Create: `app/videostudio/assistant_auth.py`
- Test: `app/tests/test_assistant_auth.py`

- [ ] **Step 1: Install `PyJWT` in `C:\Python312` and write failing auth tests**
  - Cover:
    1. Unauthenticated loopback request (even from `127.0.0.1` with `Host: 127.0.0.1` and no `Cf-*` headers) is **rejected (`401`)**.
    2. Cloudflare Access RS256 JWT with `aud` as a JSON array `["7db4..."]`, matching `iss`, valid `exp`, and allowed owner `email` passes; wrong `aud`, expired `exp`, wrong signature, or wrong `email` raises `403`.
    3. Local Owner Session: presenting valid owner key from `assistant-owner.key` issues a signed `vs_assistant_session` cookie + CSRF token; mutating requests without matching `X-Assistant-CSRF` or cross-origin `Origin` fail `403`.
    4. IPC token (`assistant-ipc.secret`): NTFS ACL removes broad group read permissions on Windows, and `verify_ipc_token` rejects missing/wrong tokens (`401`).
- [ ] **Step 2: Run `test_assistant_auth.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_auth.py`**
- [ ] **Step 4: Run `test_assistant_auth.py` to confirm GREEN pass**

---

### Task 2: Layer 4 Active Windows Sandbox Isolation Probe (`assistant_sandbox.py`)

**Files:**
- Create: `app/videostudio/assistant_sandbox.py`
- Test: `app/tests/test_assistant_sandbox.py`

- [ ] **Step 1: Write failing sandbox verification tests**
  - Cover:
    1. OS build below `26100` fails closed (`enforced=False`).
    2. Canary runner where outside-workspace canary file is untouched reports `enforced=True` and caches receipt keyed by `(os_build, agy_sha256)`.
    3. Canary runner where outside-workspace canary file gets modified (simulating CLI `--sandbox` silent no-op!) immediately fails closed (`enforced=False`, `mode="strict_readonly"`).
- [ ] **Step 2: Run `test_assistant_sandbox.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_sandbox.py`**
- [ ] **Step 4: Run `test_assistant_sandbox.py` to confirm GREEN pass**

---

### Task 3: Durable SQLite Store, Redaction, Artifacts & Recovery (`assistant_store.py`)

**Files:**
- Create: `app/videostudio/assistant_store.py`
- Test: `app/tests/test_assistant_store.py`

- [ ] **Step 1: Write failing store tests**
  - Cover:
    1. Conversation CRUD, `client_turn_id` idempotency (`UNIQUE(conversation_id, client_turn_id)` returns existing turn without duplicate creation).
    2. Monotonic `seq` event appending & `list_events(after_seq=...)` resumption.
    3. Automatic redaction of JWTs, `Bearer ...`, `refresh_token`, `client_secret`, and `X-Assistant-IPC-Token` before SQLite write.
    4. `recover_interrupted_turns()` marks `running` turns as `interrupted` while leaving `succeeded`/`failed`/`quota_exceeded` intact.
    5. Artifact registration & resolution: symlink or path outside allowed roots, or `.sqlite3`/`.env`/`secret` filenames raise `PermissionError`.
- [ ] **Step 2: Run `test_assistant_store.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_store.py`**
- [ ] **Step 4: Run `test_assistant_store.py` to confirm GREEN pass**

---

### Task 4: Adaptive `<= 250 KB` Thumbnails & HTTP `206 Range` Streaming (`assistant_media.py`)

**Files:**
- Create: `app/videostudio/assistant_media.py`
- Test: `app/tests/test_assistant_media.py`

- [ ] **Step 1: Write failing media tests**
  - Cover:
    1. High-entropy noisy 1920×1080 PNG (> 3 MB) compressed via `make_adaptive_thumbnail` produces valid JPEG strictly `<= 256_000` bytes and reuses cached file on repeat calls.
    2. `parse_byte_range("bytes=100-199", 1000)` returns `(100, 199, 100)`, open-ended `"bytes=900-"` returns `(900, 999, 100)`, invalid/unsatisfiable range raises `ValueError` (`416`), and chunk generator yields exact byte slice without reading whole file.
- [ ] **Step 2: Run `test_assistant_media.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_media.py`**
- [ ] **Step 4: Run `test_assistant_media.py` to confirm GREEN pass**

---

### Task 5: Server-Verified Read-Only VideoStudio MCP (`assistant_readonly_mcp.py`)

**Files:**
- Create: `app/videostudio/assistant_readonly_mcp.py`
- Test: `app/tests/test_assistant_readonly_mcp.py`

- [ ] **Step 1: Write failing MCP tests**
  - Cover:
    1. `tools/list` exposes ONLY read-only MVP 1 tools (`vs_list_jobs`, `vs_get_job_detail`, `vs_get_scene_qa`, `vs_get_service_logs`); zero mutating tools exist.
    2. `vs_get_scene_qa(job_id, scene_index)` verifies job & scene existence in `Store`, extracts `image_sha256`, Image QA 1.2 review (`qa_status`, `problems`, `observed_attention`), Video QA 1.2 verdict, and registers `artifact_id`s in `AssistantStore`.
    3. Scoped ticket restricted to `job_A` rejects `vs_get_scene_qa` on `job_B` with permission error.
- [ ] **Step 2: Run `test_assistant_readonly_mcp.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_readonly_mcp.py`**
- [ ] **Step 4: Run `test_assistant_readonly_mcp.py` to confirm GREEN pass**

---

### Task 6: Single-Instance Assistant Daemon & `AgyCliEngine` (`assistant_daemon.py`)

**Files:**
- Create: `app/videostudio/assistant_daemon.py`
- Create: `app/scripts/start_assistant.ps1`
- Test: `app/tests/test_assistant_daemon.py`

- [ ] **Step 1: Write failing daemon & engine tests**
  - Cover:
    1. Every command built by `AgyCliEngine` includes `--sandbox` and `--output-format stream-json`, and **never** includes `--dangerously-skip-permissions`.
    2. Exit code `0` with missing `result` or `result.status != "SUCCESS"` marks turn `blocked` / `failed` (never false `succeeded`).
    3. Quota / `429` / `RESOURCE_EXHAUSTED` output marks turn `quota_exceeded` immediately with **0 retries**.
    4. IPC auth middleware rejects requests to daemon without valid `X-Assistant-IPC-Token` (`401`).
    5. Dynamic model parser parses `agy.exe models` output into `{id, label}` list accurately.
- [ ] **Step 2: Run `test_assistant_daemon.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_daemon.py` and `app/scripts/start_assistant.ps1`**
- [ ] **Step 4: Run `test_assistant_daemon.py` to confirm GREEN pass**

---

### Task 7: FastAPI Proxy & Media Router on `8877` (`assistant_api.py` + `api.py`)

**Files:**
- Create: `app/videostudio/assistant_api.py`
- Modify: `app/videostudio/api.py`
- Test: `app/tests/test_assistant_api.py`

- [ ] **Step 1: Write failing FastAPI integration tests**
  - Cover:
    1. Unauthenticated `GET /api/assistant/conversations` from `127.0.0.1` returns `401`.
    2. `POST /api/assistant/auth/local` with valid `owner_key` sets `HttpOnly` `vs_assistant_session` cookie and returns `csrf_token`; subsequent `POST` without `X-Assistant-CSRF` returns `403`, with valid `X-Assistant-CSRF` succeeds (`200/201`).
    3. Valid RS256 Cloudflare Access JWT with array `aud` authenticates cleanly without local cookie.
    4. `GET /api/assistant/media/{artifact_id}?variant=thumb` returns `<= 250 KB` JPEG; `?variant=raw` with `Range: bytes=0-1023` returns `206 Partial Content` and `Content-Range`.
- [ ] **Step 2: Run `test_assistant_api.py` to confirm RED failure**
- [ ] **Step 3: Implement `app/videostudio/assistant_api.py` and register in `app/videostudio/api.py`**
- [ ] **Step 4: Run `test_assistant_api.py` to confirm GREEN pass**

---

### Task 8: Web & Mobile UI (`Trợ lý AI` Tab + Floating Drawer + Scene QA Button) & Live E2E Verification

**Files:**
- Create: `app/static/assistant-workspace.css`
- Create: `app/static/assistant-workspace.js`
- Modify: `app/static/index.html`
- Modify: `app/static/content-studio.js`
- Modify: `app/static/studio-details.js`

- [ ] **Step 1: Implement `assistant-workspace.css` and `assistant-workspace.js`**
  - Left-sidebar page `Trợ lý AI` + floating `🤖 Trợ lý` drawer button on all other pages.
  - Local owner key sign-in card when accessed via `127.0.0.1` without Cloudflare Access JWT (seamless zero-prompt login when accessed remotely via Cloudflare Access!).
  - Dynamic model selector, `Chỉ đọc & Phân tích (MVP 1)` + Sandbox Verified badge, SSE streaming with automatic `after=seq` resume, `Cancel Turn` button, inline `artifact://<id>` thumbnails (`<= 250 KB`) and `206` `<video>` player.
- [ ] **Step 2: Wire nav tab in `content-studio.js`, scripts/styles in `index.html`, and `🤖 Hỏi Trợ lý AI về cảnh này` in `studio-details.js`**
- [ ] **Step 3: Run full Python test suite + JS syntax check (`node --check`)**
- [ ] **Step 4: Restart VideoStudio (`start_cdp_server.ps1 -RestartOwnServer` while idle) & run live end-to-end verification against real `assistant_daemon.py` (`8880`) + real `agy.exe --sandbox` + real scene QA inspection**
