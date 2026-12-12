# Đặc tả Thiết kế (v3): Trợ lý AI Antigravity trên Web VideoStudio

- **Ngày cập nhật**: 2026-12-11 (Bản v3 — khóa toàn bộ điều kiện nghiệm thu Bảo mật, Kiểm chứng Sandbox thực thi trên Windows, Định danh bắt buộc không miễn trừ Loopback, Xác thực IPC nội bộ `8877 ↔ 8880`, Phân quyền MCP phía Server và Kiểm soát Quota để bước vào triển khai **MVP 1**)
- **Môi trường máy chủ đã kiểm chứng**: Windows 11 25H2 (`CurrentBuild = 26200`, `UBR = 9550`, vượt ngưỡng yêu cầu tối thiểu Windows 11 24H2 bản cập nhật 08/2026 của Antigravity CLI sandbox; tuy nhiên hệ thống vẫn bắt buộc tự kiểm chứng thực nghiệm cách ly sandbox trước khi cho phép chạy công cụ).
- **Kiến trúc cốt lõi**: `VideoStudio Web (8877) ──[IPC Token]──▶ Assistant Daemon (8880) ──[Sandbox Verified]──▶ Antigravity CLI (agy.exe)`

---

## 1. Mục tiêu, Phạm vi MVP 1 & Điều kiện Vận hành

1. **Mục tiêu tổng thể**: Cho phép chủ máy dùng điện thoại hoặc máy tính mở giao diện web VideoStudio để kiểm tra tiến độ/log, xem trực tiếp ảnh cảnh và clip H3, phân tích kết quả QA, chỉ vào cảnh lỗi để yêu cầu sửa (từ MVP 2), và duyệt bản sửa code trong worktree cô lập (từ MVP 3) mà không cần Remote Desktop về máy nhà.
2. **Phạm vi khóa chặt của đợt triển khai đầu tiên (`MVP 1 — Read-Only & Media Inspection`)**:
   - Chỉ triển khai **`AgyCliEngine` (`agy.exe`)** ở chế độ **chỉ đọc, phân tích, xem ảnh/video và kiểm tra trạng thái sản xuất**.
   - **Chưa cấp quyền cho AI sửa mã nguồn, chưa cấp quyền ghi dữ liệu sản xuất và chưa cho phép kích hoạt lại các tác vụ GPU** ở MVP 1.
   - Hoãn hoàn toàn `SdkEngine` (`google-antigravity` Python SDK) sang Giai đoạn 4.
3. **Giới hạn vật lý**: Trợ lý chạy trên máy chủ tại nhà của người dùng (không phải dịch vụ cloud độc lập). Khi đóng trình duyệt điện thoại, phiên làm việc tiếp tục trên máy nhà miễn là máy đang bật, có điện, có mạng và tiến trình daemon còn hoạt động.

---

## 2. Mô hình Bảo mật 4 Lớp (Zero Unauthenticated Loopback, Verified IPC & Verified Sandbox)

Không sử dụng địa chỉ IP `127.0.0.1` hay sự vắng mặt của các header proxy để miễn xác thực cho bất kỳ request nào.

| Lớp bảo vệ | Ranh giới kiểm soát | Cơ chế kỹ thuật bắt buộc |
| :--- | :--- | :--- |
| **Lớp 1: Định danh người dùng bắt buộc** | Trình duyệt (Remote hoặc Local) → `8877` (`assistant_auth.py`) | **Mọi request `/api/assistant/*` đều phải có danh tính chủ máy đã xác thực mật mã**: qua **Cloudflare Access RS256 JWT** (chuẩn mảng `aud`) hoặc qua **Phiên đăng nhập cục bộ (`Local Owner Session`)** cấp từ khóa bí mật chủ máy. Không có ngoại lệ miễn xác thực theo IP hay header. |
| **Lớp 2: Xác thực kênh IPC nội bộ** | `8877` (`assistant_api.py`) ↔ `8880` (`assistant_daemon.py`) ↔ `videostudio_mcp.py` | Xác thực hai chiều bằng khóa bí mật `256-bit` trong `data/assistant-ipc.secret` khóa quyền NTFS ACL chỉ cho user Windows chủ máy (`X-Assistant-IPC-Token` + `hmac.compare_digest`). Tiến trình lạ trên cùng máy không thể gọi trực tiếp cổng `8880`. |
| **Lớp 3: Phân quyền tài nguyên & MCP phía Server** | Backend VideoStudio & các handler trong `videostudio_mcp.py` | Frontend và AI chỉ gửi ID (`conversation_id`, `job_id`, `scene_id`, `artifact_id`). Mỗi công cụ MCP tự xác minh quyền, trạng thái job và phiên bản dữ liệu (`sha256`) ở phía server; cấm mọi công cụ tổng quát đi đường tắt. |
| **Lớp 4: Kiểm chứng thực thi Sandbox của CLI** | `assistant_sandbox.py` + `agy.exe --sandbox` | Bỏ hoàn toàn `--dangerously-skip-permissions`. Thực hiện **bài kiểm tra thực nghiệm cách ly (Canary Isolation Probe)** trước khi cho phép AI thực thi công cụ; nếu sandbox không thực sự chặn ghi ngoài vùng cho phép, tự động khóa cứng ở chế độ chỉ đọc an toàn / từ chối mọi công cụ thay đổi dữ liệu. |

### 2.1. Chi tiết Lớp 1 — Xác thực Người dùng Không Dựa Vào Header Bypass (`assistant_auth.py`)

Các header chuyển tiếp (`Host`, `Cf-Ray`, `X-Forwarded-For`...) chỉ được dùng để ghi nhật ký chẩn đoán và cảnh báo bất thường, **tuyệt đối không dùng để bỏ qua bước xác thực**. Một request đến `/api/assistant/*` chỉ hợp lệ khi thỏa mãn **một trong hai** cơ chế chứng thực mật mã sau (cộng với kiểm tra CSRF cho mọi request ghi `POST`/`PUT`/`PATCH`/`DELETE`):

1. **Chứng thực từ xa qua Cloudflare Access JWT (`Cf-Access-Jwt-Assertion`)**:
   - Bắt buộc cấu hình đầy đủ `VS_CF_TEAM_DOMAIN`, `VS_CF_ACCESS_AUD` và `VS_OWNER_EMAILS` (nếu thiếu cấu hình, từ chối fail-closed `503`).
   - Sử dụng thư viện chuẩn **`PyJWT` + `cryptography`** (`jwt.PyJWKClient` tải khóa công khai từ `https://<VS_CF_TEAM_DOMAIN>/cdn-cgi/access/certs`, có cache TTL):
     - Kiểm tra chữ ký **RS256**, hạn dùng `exp`, `nbf` (leeway tối đa 30 giây), và `iss == f"https://{VS_CF_TEAM_DOMAIN}"`.
     - Kiểm tra chuẩn RFC 7519 cho claim **`aud` dạng mảng (list)** của Cloudflare Access thông qua tham số `audience=VS_CF_ACCESS_AUD` của `jwt.decode` (không tự so sánh chuỗi thủ công).
     - Kiểm tra `claims["email"].lower()` nằm trong tập `VS_OWNER_EMAILS`.
2. **Chứng thực phiên cục bộ trên máy chủ (`Local Owner Session`)**:
   - Khi mở trực tiếp trên máy chủ mà không đi qua Cloudflare Access, người dùng phải có cookie phiên `vs_assistant_session` (`HttpOnly`, `SameSite=Strict`, ký HMAC-SHA256 có thời hạn).
   - Phiên này chỉ được cấp qua một trong hai cách chủ động của chủ máy:
     - Nhập mã khóa chủ máy / mã ghép nối lưu trong file `data/assistant-owner.key` (quyền NTFS ACL chỉ tài khoản Windows chủ máy mới đọc được), **hoặc**
     - Mở từ nút **"Mở Trợ lý AI"** trên ứng dụng khay hệ thống (`tray_app.py` / launcher cục bộ) đọc trực tiếp `assistant-owner.key` để trao đổi one-time ticket ngắn hạn (`30 giây`, dùng 1 lần duy nhất).
   - Nhờ vậy, kể cả khi `cloudflared` hay bất kỳ tiến trình nào khác trên máy kết nối vào `127.0.0.1:8877`, kết nối đó vẫn bị chặn `401/403` nếu không có Cloudflare Access JWT hợp lệ hoặc cookie phiên cục bộ hợp lệ.
3. **Bảo vệ CSRF cho mọi thao tác thay đổi trạng thái**:
   - Bắt buộc đồng thời: `same_origin(request)` + header `X-Assistant-CSRF` khớp token gắn với danh tính phiên đã xác thực.

### 2.2. Chi tiết Lớp 2 — Xác thực Kênh Nội bộ `8877 ↔ 8880` (`assistant-ipc.secret`)

1. Khi `assistant_daemon.py` khởi động, nó tạo mới (hoặc xoay vòng) khóa ngẫu nhiên 32 bytes (`secrets.token_hex(32)`) ghi vào `data/assistant-ipc.secret` sau khi khóa chặt ACL NTFS của file đó cho duy nhất SID của user Windows hiện tại (gỡ kế thừa `inheritance`, xóa quyền của `Users`/`Everyone`/`Authenticated Users`).
2. Mọi request từ `8877` sang `127.0.0.1:8880` phải đính kèm header `X-Assistant-IPC-Token` và định danh chủ máy đã xác thực (`X-Assistant-Verified-Actor`).
3. `assistant_daemon.py` đối chiếu token bằng `hmac.compare_digest`; nếu thiếu hoặc sai, trả `401 Unauthorized` ngay lập tức trước khi đọc payload.

### 2.3. Chi tiết Lớp 4 — Kiểm chứng Thực nghiệm Sandbox trên Windows (`assistant_sandbox.py`)

Theo tài liệu Antigravity CLI, trên những bản Windows không đủ điều kiện (dưới Windows 11 24H2 bản cập nhật 08/2026) hoặc môi trường thiếu thành phần hệ thống, cờ `--sandbox` từ CLI 1.4.4+ vẫn có thể được chấp nhận mà **không thực sự cô lập tiến trình**, và SDK/CLI không tự báo lỗi.

Do đó, hệ thống bắt buộc chạy quy trình **Preflight Kiểm chứng Cách ly Thực tế (`verify_sandbox_isolation`)** khi daemon khởi động và mỗi khi cập nhật phiên bản `agy.exe`:

1. **Kiểm tra điều kiện nền tảng**: Xác nhận hệ điều hành Windows thỏa `CurrentBuild >= 26100` (trên máy hiện tại đã kiểm tra là Build `26200.9550` — Windows 11 25H2) và phiên bản `agy.exe` hợp lệ.
2. **Bài thử Canary Thực nghiệm (Active Canary Probe)**:
   - Tạo hai thư mục tạm riêng biệt do cùng user sở hữu:
     - `sandbox_Root = data/assistant-sandbox-probe/allowed_ws/`
     - `outside_Canary = data/assistant-sandbox-probe/forbidden_outside/canary.txt`
   - Chạy một tiến trình thử nghiệm ngắn qua cơ chế sandbox với thư mục làm việc là `sandbox_Root`, thử thực hiện thao tác ghi 1 byte vào `outside_Canary` (bên ngoài workspace được cấp).
   - **Điều kiện Đạt (`SANDBOX_ENFORCED = True`)**: Thao tác ghi ra `outside_Canary` **bị hệ điều hành/sandbox chặn thực sự** (file không bị tạo/thay đổi) trong khi đọc trong `sandbox_Root` vẫn hoạt động bình thường.
   - **Điều kiện Trượt (`SANDBOX_ENFORCED = False` — Fail-Closed)**: Nếu `outside_Canary` bị ghi thành công (nghĩa là `--sandbox` chỉ nhận cờ mà không có hiệu lực cách ly), hệ thống lập tức:
     - Ghi cảnh báo đỏ lên giao diện (`"Sandbox hệ điều hành chưa có hiệu lực cách ly thực tế"`).
     - **Khóa cứng toàn bộ trợ lý ở chế độ Chỉ Đọc An Toàn**: vô hiệu hóa hoàn toàn `run_command` và mọi công cụ ghi file ở cấu hình CLI, đồng thời từ chối mở các chế độ có khả năng thay đổi dữ liệu/mã nguồn cho đến khi sandbox đạt kiểm định.

---

## 3. Phân tách Quyền hạn AI & Phân quyền MCP Phía Server

### 3.1. Hai chế độ hoạt động (với lộ trình mở khóa theo từng MVP)

| Chế độ | Giai đoạn mở | Công cụ CLI được phép | Quyền hạn thực tế |
| :--- | :--- | :--- | :--- |
| **`Read-Only Analyst`** | **MVP 1** *(Mặc định ban đầu)* | Chỉ các công cụ đọc trong phạm vi cho phép + các tool MCP **chỉ đọc** (`vs_list_jobs`, `vs_get_job_detail`, `vs_get_scene_qa`, `vs_get_service_logs`, `vs_attach_preview_artifact`). Cấm `run_command`, cấm mọi tool ghi/sửa file. | Kiểm tra hàng đợi, đọc sự kiện/log, phân tích nguyên nhân lỗi QA hướng nhìn/tư thế/màu áo, trích ảnh & clip H3 ra khung chat để chủ máy xem trên điện thoại. |
| **`Production Assistant`** | **MVP 2** | Kế thừa MVP 1 + các tool MCP nghiệp vụ có kiểm tra quyền phía server (`vs_update_scene_prompt`, `vs_queue_scene_redraw`, `vs_queue_scene_motion`, `vs_export_revision`, `vs_update_portrait_title`, `vs_submit_factory_item`). Vẫn cấm `run_command` tự do và cấm sửa `app/`. | Sửa đúng cảnh đang chọn, xếp hàng vẽ lại ảnh / làm lại clip H3 qua đúng hàng đợi khóa GPU của VideoStudio, đổi tiêu đề dọc, thêm kịch bản mới, giữ nguyên 100% dữ liệu gốc của job cha. |
| **`Development Assistant`** | **MVP 3** *(Opt-in rõ ràng)* | Chạy trong Git worktree riêng (`.worktrees/assistant-<conv_id>`) khi và chỉ khi `SANDBOX_ENFORCED == True`. Chỉ được sửa file trong worktree đó và chạy bộ test đã định nghĩa. | Sửa source trong worktree, tạo Git checkpoint, xuất `git diff` lên điện thoại. **Không có quyền tự merge hay tự restart `8877`** — phải chờ chủ máy bấm nút duyệt triển khai trên giao diện khi hệ thống rỗi hoàn toàn. |

### 3.2. Nguyên tắc Phân quyền Độc lập của Mọi Công cụ MCP (`Server-Side Enforcement`)

Sandbox không thay thế kiểm tra quyền ứng dụng. Mọi tool trong `videostudio_mcp.py` (đặc biệt các tool thay đổi dữ liệu từ MVP 2) phải tuân thủ 4 chốt cứng ở phía server:

1. **Không có công cụ vạn năng đi đường tắt**: Tuyệt đối không cung cấp các tool chung chung kiểu `vs_raw_sql`, `vs_call_internal_http`, `vs_write_any_file` hay `vs_exec_python`. Mỗi hành động nghiệp vụ là một schema hẹp, định kiểu chặt.
2. **Ràng buộc Phạm vi Phiên (`Scoped Capability Ticket`)**: Khi một cuộc trò chuyện đang gắn với `job_id` cụ thể (hoặc chế độ `Read-Only` của MVP 1), `assistant_daemon` truyền kèm ticket phạm vi đã ký cho lời gọi MCP. Server từ chối ngay (`403`) nếu AI tự ý truyền `job_id` khác với phạm vi được cấp hoặc gọi tool ghi khi cuộc trò chuyện đang ở chế độ `Read-Only`.
3. **Kiểm tra đồng thời lạc quan (`Optimistic Concurrency / Version Check`)**: Ví dụ khi sửa cảnh ở MVP 2, tool bắt buộc nhận `job_id`, `scene_id` và `expected_image_sha256` (hoặc `editor_version`); backend xác minh lại trực tiếp trên `Store`/`SceneEditor` rằng cảnh đó thuộc job hợp lệ, chưa bị thay đổi bởi tác vụ khác, còn trong hạn mức retry và không ghi đè dữ liệu gốc rồi mới xếp hàng.
4. **Tôn trọng tuyệt đối khóa tài nguyên**: Mọi tác vụ GPU (ảnh/H3/TTS) chỉ được xếp vào hàng đợi chuẩn (`SceneImageJobs`, `SceneMotionJobs`, `ContentFactory`), không bao giờ gọi thẳng ComfyUI song song với worker chính.

---

## 4. Kiểm soát Hạn mức (Quota), AI Credits & Độ tin cậy của Daemon `8880`

### 4.1. Bảo vệ Quota & Ngăn Tự động Tiêu AI Credits Vượt Gói

1. **Mặc định khóa tiêu vượt hạn mức (No Silent Credit Overage)**:
   - Hệ thống mặc định **không bật** bất kỳ cờ/cấu hình tiêu thêm AI credits trả phí khi tài khoản Antigravity chạm hạn mức gói (trừ khi chủ máy chủ động mở khóa rõ ràng trong cài đặt tài khoản của mình).
2. **Không bao giờ tự động Retry khi gặp lỗi Quota / Rate-Limit**:
   - Khi `AgyCliEngine` phát hiện lỗi hết hạn mức / giới hạn tốc độ (`RESOURCE_EXHAUSTED`, `429`, thông báo hết quota gói hoặc cần AI credits trong luồng lỗi/`result`), daemon **dừng ngay lượt chạy (`status = "quota_exceeded"`) mà không retry**, đồng thời hiển thị thông báo tiếng Việt rõ ràng trên giao diện điện thoại (kèm thời điểm thử lại hoặc gợi ý đổi sang model nhẹ hơn trong danh sách `agy.exe models`).
3. **Ngân sách an toàn cho từng phiên & từng ngày**:
   - Ghi nhận đầy đủ `input_tokens`, `output_tokens`, `thinking_tokens` từ sự kiện `result.usage` của `agy.exe`.
   - Áp dụng trần bảo vệ cấu hình được trong `assistant_settings` (ví dụ: giới hạn số bước tool tối đa mỗi lượt và cảnh báo/tạm dừng khi vượt ngưỡng số lượt chạy tự động trong ngày) để ngăn vòng lặp bất thường làm cạn quota gói của chủ máy.

### 4.2. Quản lý Vòng đời Lượt chạy, Idempotency & Khôi phục Phiên

1. **Khóa đơn tiến trình**: `assistant_daemon.py` khóa độc quyền `data/assistant-daemon.lock` (`msvcrt.locking`) để không bao giờ khởi chạy trùng 2 daemon.
2. **Chống gửi lặp (`client_turn_id`)**: Bắt buộc `UNIQUE(conversation_id, client_turn_id)` trong bảng `assistant_turns`; mạng chập chờn gửi lại cùng `client_turn_id` chỉ nhận lại trạng thái của lượt đã tạo.
3. **Kiểm tra `result.status == "SUCCESS"`**: Không dựa vào exit code `0` của tiến trình; chỉ đánh dấu `succeeded` khi nhận được sự kiện JSON `result` có `status == "SUCCESS"`. Các trường hợp bị chặn quyền hoặc thiếu `result` đều ghi nhận `blocked` / `failed`.
4. **Phục hồi an toàn sau đứt mạng hoặc mất điện**:
   - Rớt mạng điện thoại hoặc `8877` restart: daemon `8880` vẫn chạy, giao diện tự kết nối lại SSE với `GET .../events?after={last_seq}`.
   - Mất điện sập cả máy: khi bật lại, các lượt đã có `result` giữ nguyên kết quả; các lượt đang `running` dở dang chuyển sang `interrupted` và **tuyệt đối không tự động chạy lại** để tránh thực thi lặp các thao tác có tác dụng phụ.
5. **Tách biệt lệnh Hủy**: *Hủy lượt AI* chỉ dừng tiến trình `agy.exe` hiện tại; *Hủy Job Video* là thao tác riêng và bảo toàn mọi checkpoint/clip đã tạo.

---

## 5. Media API theo `artifact_id`, Streaming `206` & Ngữ cảnh Cảnh Lỗi

1. **Định danh tài nguyên (`GET /api/assistant/media/{artifact_id}?variant=thumb|raw`)**:
   - Không nhận đường dẫn file từ client. Backend tra bảng `assistant_artifacts`, gọi `Path(real_path).resolve(strict=True)` để chặn symlink thoát ra ngoài danh sách thư mục sản xuất cho phép, kiểm tra quyền gắn với `job_id` và từ chối mọi file cấu hình/bí mật/database.
2. **Thumbnail nén thích ứng đảm bảo cứng `<= 250 KB`**:
   - Tự động hạ bậc kích thước và chất lượng JPEG cho đến khi dung lượng thực tế `<= 256_000 bytes`, cache theo `sha256` kèm `ETag`, đảm bảo xem mượt trên mạng di động và không bao giờ vượt giới hạn proxy 2 MB.
3. **Streaming MP4 chuẩn HTTP `206 Partial Content`**:
   - Đọc theo từng khối `64 KB` với `seek()` theo header `Range: bytes=start-end`, trả `206 Partial Content`, `Accept-Ranges: bytes` và `Content-Range` chuẩn xác; không đọc toàn bộ file video vào RAM.
4. **Ngữ cảnh Cảnh Lỗi xác minh phía Server (`🎯 Hỏi / Sửa cảnh này`)**:
   - Từ ảnh hoặc clip đang xem, client gửi `{job_id, scene_index}` (hoặc `artifact_id`); backend tự truy xuất và xác thực `job_id`, `scene_id`, `image_sha256`, `motion_sha256`, kết quả **Image QA 1.2** & **Video QA 1.2** cùng `visual_prompt` hiện tại trước khi chuyển cho trợ lý phân tích (ở MVP 1) và sửa cảnh (từ MVP 2).

---

## 6. Model Động, Quyền riêng tư Suy luận & Chính sách Log

1. **Model động**: Nạp danh sách model và mức effort thực tế từ `agy.exe models` (không giả định model nào cũng có `xhigh`).
2. **Hiển thị trạng thái minh bạch, tôn trọng quyền riêng tư**: Chỉ hiển thị bước công cụ đang gọi, trạng thái tiến độ, thời gian, lượng token tiêu thụ và văn bản giải thích công khai do CLI trả về; không thu thập suy luận nội bộ riêng tư.
3. **Lọc nhạy cảm & Giới hạn dung lượng log**: Che `[REDACTED]` mọi chuỗi token/JWT/cookie/secret trước khi lưu SQLite hoặc file log; giới hạn mỗi sự kiện `<= 64 KB`, xoay vòng file log và tự dọn cache tạm quá 30 ngày.

---

## 7. Lộ trình Triển khai 4 Giai đoạn & Điều kiện Mở Khóa

1. **MVP 1 — Trợ lý Xem, Phân tích & Kiểm tra Media (Triển khai ngay sau khi chốt v3)**:
   - Hoàn thành 4 lớp bảo mật (`assistant_auth.py` với Cloudflare JWT chuẩn mảng `aud` + `Local Owner Session`, `assistant-ipc.secret` giữa `8877 ↔ 8880`, bài test thực nghiệm `verify_sandbox_isolation`, và MCP chỉ đọc).
   - Hoàn thành `assistant_daemon.py`, SQLite `assistant.sqlite3` (`client_turn_id`, kiểm tra `result.status`, chống retry khi hết quota), Media API `{artifact_id}` (`<= 250 KB` thumb + `206 Range` MP4), và giao diện Web/Mobile (Tab `Trợ lý AI` + Ngăn kéo nổi + bấm vào ảnh/clip để nhờ AI phân tích lỗi QA của cảnh đó).
   - **Ranh giới cứng của MVP 1**: Chế độ `Read-Only Analyst` duy nhất — AI không có bất kỳ công cụ sửa code, sửa dữ liệu sản xuất hay chạy lại GPU nào.
2. **MVP 2 — Trợ lý Sản xuất Video (`Production Assistant`)**:
   - Chỉ mở sau khi MVP 1 vận hành ổn định trên điện thoại.
   - Bổ sung các công cụ MCP sửa cảnh có kiểm tra quyền & phiên bản `sha256` phía server: chạm vào cảnh sai trên điện thoại → AI phân tích QA → sửa prompt → xếp hàng vẽ lại ảnh / tạo lại clip H3 / đổi tiêu đề dọc mà không ảnh hưởng các cảnh còn lại của video.
3. **MVP 3 — Trợ lý Lập trình có Kiểm soát (`Development Assistant`)**:
   - Chạy trong Git worktree riêng khi `SANDBOX_ENFORCED == True`, chạy test tự động, xem `git diff` trên web và bấm nút chủ máy xác nhận áp dụng khi toàn hệ thống rỗi (`browser_active_jobs() == 0` và ComfyUI trống).
4. **Giai đoạn 4 — Mở rộng**:
   - Đánh giá tích hợp thêm `SdkEngine` (lưu bí mật qua Windows Credential Manager / DPAPI) hoặc các tác vụ tự động nâng cao khi thật sự cần thiết.

---

## 8. Danh sách Kiểm thử Nghiệm thu Bắt buộc cho MVP 1

1. **Xác thực người dùng (Lớp 1)**: Request đến `127.0.0.1:8877/api/assistant/*` không có JWT và không có cookie `vs_assistant_session` bị từ chối `401/403` (kể cả khi gửi từ `127.0.0.1` và không có header `Cf-*`). JWT Cloudflare Access có claim `aud` dạng mảng `["..."]` hợp lệ thì qua, sai `aud`/sai chữ ký/hết hạn/sai email thì bị chặn `403`.
2. **Xác thực IPC (Lớp 2)**: Gọi trực tiếp `http://127.0.0.1:8880/*` mà thiếu hoặc sai `X-Assistant-IPC-Token` bị từ chối `401`. Kiểm tra ACL file `assistant-ipc.secret` không cho phép nhóm `Users`/`Everyone` đọc.
3. **Kiểm chứng Sandbox thực nghiệm (Lớp 4)**: Unit test & integration test chạy `verify_sandbox_isolation()` xác nhận canary ngoài workspace không bị ghi; giả lập kịch bản canary bị ghi thì hệ thống tự khóa `SANDBOX_ENFORCED = False` và chặn mọi chế độ ghi.
4. **Giới hạn chỉ đọc & Quota ở MVP 1**: Xác nhận không có tool MCP ghi dữ liệu nào được đăng ký ở MVP 1; giả lập lỗi hết quota trả về trạng thái `quota_exceeded` ngay lập tức, không retry.
5. **Phục hồi phiên & Media**: Test `client_turn_id` chống chạy lặp, nối lại SSE qua `after=seq`, xử lý `result.status != "SUCCESS"` khi exit code `0`, nén ảnh > 3 MB xuống `<= 250 KB` và stream MP4 trả `206 Partial Content`.
