# Bàn giao cho Gemini — sửa các cảnh lỗi của “Kho báu của Satoshi”

## Trạng thái lúc bàn giao

Người dùng yêu cầu Codex nghỉ và bàn giao cho Gemini làm tiếp để tiết kiệm usage. **Chưa hoàn thành video sửa.** Không được báo là đã xong.

Đã dừng runner, giữ cờ `data/satoshi-repair-20261210/STOP`. Kiểm tra lúc **00:44:50 ngày 11/12/2026, giờ Việt Nam**:

- Không có tiến trình `repair.py` / `motion_and_export.py` chạy.
- ComfyUI không có prompt chạy hoặc chờ. Lượt cuối đã gọi giải phóng model/VRAM.
- Không có video job VideoStudio ở trạng thái queued/running/retrying theo `Store.list()` lúc kiểm tra.
- Parent editor có **0 active edits**. Chưa chọn ảnh mới vào video gốc.
- Chưa có revision job, chưa tạo H3 cho bản sửa, chưa render video mới.
- Có đủ **29 ảnh nháp hiện hành**, kèm các lần vẽ/sửa trước. Ảnh và video nguồn trên F: vẫn nguyên vẹn.

Snapshot đầy đủ, gồm SHA ảnh, checkpoint, review và lỗi từng cảnh: `data/satoshi-repair-20261210/gemini-handoff-state.json`. Log: `data/satoshi-repair-20261210/progress.log`.

## Người dùng muốn gì và các ràng buộc

Làm lại các cảnh sai của clip mới, nhất là hai người nói chuyện nhưng nhìn đi nơi khác, hoặc làm máy tính mà nhìn camera. Weber bị thương thì phải có máu nhìn thấy được, không phải áo sạch. Người dùng giao tự xử lý tới khi đạt, không muốn hỏi xin xác nhận liên tục.

- Ảnh/video nền **ngang 16:9**. Bản dọc thêm phần trên/dưới, không đổi prompt ảnh thành 9:16.
- Máu vừa phải: vết đỏ sẫm ở bụng dưới áo xanh nhạt, một ít trên bàn tay ép bụng; không vết thương hở chi tiết/nội tạng. Không cần dùng “sốt cà chua” thay thế.
- Giữ nhận diện nhân vật, thời lượng, giọng đọc, phụ đề, nhạc. Giữ 80 cảnh không thuộc phạm vi sửa.
- Weber ở sàn nhà tắm, tựa bồn tắm; áo khoác xanh ô-liu **treo trong tủ**, không mặc trên người. Cảnh 22 nhắc chiếc USB trong túi áo khoác này.
- Không ép mọi người nhìn nhau ở mọi lúc: ho, nhìn vết thương, theo tay chỉ áo khoác, đọc màn hình, ghi biên bản đều cần mục tiêu nhìn đúng hành động.
- Chỉ dùng **tab ChatGPT cuối mà người dùng giữ lại**, không mở thêm tab. Phải ở Chat, không phải Work. Tối đa **1 giây** tìm điều khiển mức suy nghĩ; có thì High, không có thì Send luôn. Không nghiên cứu UI này nữa.
- GPU tuần tự; không TTS và ảnh đồng thời. Không chạy benchmark GPU dài ngoài công việc thật.
- Repo có thay đổi của nhiều bên. Không reset/checkout toàn bộ hoặc commit lẫn các thư mục truyện không liên quan.

## Video và phạm vi sửa

Parent job: `f52dad01-3bd3-41ee-8a98-73c5178fa810`, completed/verified, 109 cảnh.

Source: `F:/Videos/kho-bau-cua-satoshi/data/f52dad01-3bd3-41ee-8a98-73c5178fa810`.

Video gốc:

- `F:/Videos/kho-bau-cua-satoshi/kho-bau-cua-satoshi_ngang.mp4`
- `F:/Videos/kho-bau-cua-satoshi/kho-bau-cua-satoshi_doc.mp4`

Các số sau là **1-based theo video gốc**:

`11,14,16,17,18,19,20,21,22,23,24,25,26,28,29,30,31,44,47,53,54,56,60,71,75,84,101,104,105`.

Trong thư mục sửa, `images-0000.png` là cảnh gốc 11, `images-0001.png` là 14, v.v. **Không nhầm local index với số cảnh gốc.** Mapping chuẩn ở `data/satoshi-repair-20261210/scope.json`.

Cảnh Weber bị thương: `17–26,28,29,30,105`. Cảnh 16 phát hiện vệt máu dưới sàn, nhân vật tôi không bị thương và không ôm bụng mình.

## Code đã sửa

### Phần hướng nhìn từ các lượt trước (chưa commit)

Xem `docs/attention-control-verification-2026-12-10.md`, `docs/director-skills.md` và git diff để biết đầy đủ.

- Skills scene-planner/image-director/motion-director 1.2.0: mục tiêu chú ý theo từng người, modes `direct_gaze`, `task_attention`, `contextual`, `intentional_away`.
- `app/videostudio/attention.py`: kiểm tra contract/observations bằng code, không chỉ tin `ok=true`.
- `scene_review.py`: review gắn SHA + context; ảnh pass còn phải qua người quan sát độc lập, không nhận narration/intents/kết luận cũ. Tối đa 2 redraw tự động; uncertain không bị biến thành pass.
- `sequence_plan.py`, `video_review.py`: giữ contract sang motion; phân biệt drift, source mismatch và uncertain.
- `providers.py`, `cdp_daemon.py`: attachments, lane độc lập, response envelope dạng object, effort control optional 1 giây và chặn Work trước Send.
- Lưu archive 1.1.0 để video cũ giữ cache. **Không nâng toàn bộ parent 109 cảnh lên 1.2**, sẽ làm mất cache H3 của 80 cảnh không sửa.
- Bản trước các sửa đổi máu/appearance mới nhất từng chạy full suite **1419 tests pass**. Đây không phải kết quả full suite của trạng thái code hiện tại.

### Hai sửa đổi mới nhất trong lượt sửa Satoshi

1. `providers.py` trước có `NO_GORE='No blood, open wounds or exposed human remains.'`, luôn ghép vào prompt, tự mâu thuẫn với truyện. Đã đổi thành cấm gore chi tiết, cho phép máu vừa phải khi nội dung cần và không tự thêm thương tích.

2. Phát hiện reviewer không nhận phần mô tả ngoại hình: nó có thể duyệt ảnh người kể chuyện bị biến thành ông tóc bạc nếu các ảnh cùng batch đều sai. **Đã sửa `scene_review.py`**:
   - `review_context` thêm `appearance` từ phần giữa của `style | looks | scene` đối với skills attention mới.
   - Primary picture-review nhận `appearance` để kiểm tra tuổi/tóc/trang phục.
   - Appearance tham gia review key; `attention_beside` dựng lại cùng context, kể cả thiếu checkpoint.
   - Skills legacy không đổi context/cache.

Tests mới `app/tests/test_scene_identity_context.py`: trước sửa có 2 lỗi tái hiện thiếu appearance, sau sửa 3/3 pass. Các nhóm mới chạy sau sửa đều pass: identity context 3, attention 47, attention transport 10, scene review 12. Trước đó các nhóm injury prompt 2, comfy single frame 4, image provider routing 12, scene review 12 cũng pass. **Chưa chạy lại full suite sau sửa appearance.** `test_video_review.py` không tồn tại; lệnh đó chạy 0 tests, không được tính là đã kiểm tra.

Backend/CDP từng được restart để kích hoạt phần attention/effort/envelope trước đó. Backend hiện tại **chưa được restart sau hai thay đổi máu/appearance mới nhất**. Runner standalone import code mới; khi xong, dùng launcher chính thức restart lúc không có job active.

## Các runner và dữ liệu sửa

Thư mục: `data/satoshi-repair-20261210/` (dữ liệu này phần lớn bị gitignore).

- `repair.py`: tạo/review ảnh, resume bằng checkpoint và receipt. Python phải là **`C:/Python312/python.exe`**; `python` mặc định thiếu aiohttp.
- `pictures/repair-job.json`, `pictures/repair-script.json`: job riêng, không phải source job thật trong DB.
- `pictures/visual-sequence-plan.json`: plan 29 local scenes, snapshot skills 1.2.0 riêng.
- `pictures/images-XXXX.png`, `.checkpoint.json`, `.review.json`, `.review-input.json`: ảnh hiện hành và dữ liệu thực tế.
- Các file `*-raw-0.png`, `*-edit-*.png`, `*-edit-v2-*.png`: giữ các lần trước để đối chiếu. Receipt Comfy đi kèm cho phép lấy lại ảnh đã submit mà không vẽ trùng.
- `face-references/`: crop mặt từ portrait gốc; không tạo portrait mới.
- `weber-preview.png`: chỉ ảnh xem trước; **không có nghĩa đã đạt QA**.
- `motion_and_export.py`: đã viết/compile/import thử, **chưa chạy end-to-end**. Đọc kỹ trước khi dùng.

Runner giữ `Store.lock` có heartbeat để các worker không chạy TTS/GPU song song. Lease hết sau 90 giây nếu process chết. Có STOP flag thì runner dừng, không tự resume.

Sandbox mặc định ở phiên Codex lỗi “cannot enforce split writable root sets”; đã dùng `require_escalated` cho exec. Không phải lỗi code dự án.

## Tình trạng ảnh: chú ý cache QA cũ

Cache hiện ghi 19 pass, 8 fail, 2 uncertain, nhưng **không được coi 19 pass này là kết quả cuối**:

- Tất cả review hiện tại được tạo bởi process nạp code **trước** khi thêm appearance. Cần chạy lại reviewer bằng code mới.
- Cảnh **24,25,26** nhìn bằng mắt thấy người kể chuyện bị già đi/tóc bạc/áo xanh dù cache cũ ghi pass. Cần sửa và kiểm tra nhận diện.
- Cảnh **44,54,60,71** đã đổi ảnh lần 2 nhưng review đang trỏ SHA ảnh lần trước. Chưa kiểm tra ảnh hiện hành.

Những điểm còn vướng rõ:

| Cảnh gốc | Local | Tình trạng |
|---|---:|---|
| 17 | 3 | Điện thoại vẫn trong tay nhân vật tôi; tay còn lại chạm bụng Weber. Plan mới đã chọn khoảnh khắc **sau khi Weber giật điện thoại**, Weber giữ điện thoại tay phải, tay trái ép bụng, nhân vật tôi để hai tay trống trên gối. Chưa có ảnh đúng plan mới. Checkpoint redraws vẫn 1; lần thử v2 từng lỗi VRAM 7225 MB < 8192 MB trước khi submit. |
| 19 | 5 | Ảnh v2 đã sửa được nhận diện người kể chuyện và có vẻ đúng gaze. Status uncertain vì Codex dừng khi observer đang trả lời; response đã lưu trong journal, có thể resume/review lại. |
| 22 | 8 | V2 có **3 người**, tay chỉ không rõ áo khoác, hướng nhìn sai. Redraws 2. |
| 29 | 14 | Tay nắm đọc thành nắm tay/hỗ trợ ngược vai, chưa rõ Weber túm cổ tay người kể. Redraws 2. |
| 30 | 15 | Tương tự: chưa đúng cổ tay; plan đang ép giữ nắm cổ tay trong một cảnh cảnh báo. Redraws 2. Có thể chọn close-up lời cảnh báo, tay ngoài khung, thay vì ép động tác tay không được nhắc lại trong narration. |
| 44 | 17 | V2 đã yêu cầu đổi laptop thành desktop + notification; chưa QA ảnh hiện hành. |
| 47 | 18 | Uncertain về hướng nhìn. Chú ý phân biệt laptop offline và màn hình nối mạng, không chỉ đổi tên target để duyệt ảnh sai. |
| 54 | 20 | V2 đã sửa màn hình thông báo, chưa QA. Không đòi Qwen viết đúng chữ; kiểm tra bố cục notification thay vì chỉ có chart. |
| 60 | 22 | Bản trước quấn băng nhầm tay ông khách thay vì người sơ mi trắng; hai người bảo vệ có attention chưa rõ. V2 chưa QA, xem thêm lỗi note v2 bên dưới. |
| 71 | 23 | Hai người cần cùng xem monitor. V2 chưa QA, xem thêm lỗi note v2 bên dưới. |

Những điều chỉnh plan có chủ đích, hợp lý với narration đã lưu:

- Cảnh 18: ho sặc sụa, người nghe được nhìn mặt **hoặc phần bụng bị thương** của cùng Weber; mode contextual, target `weber_torso` được khai báo. Không ép nhìn mắt trong lúc bệnh nhân ho.
- Cảnh 101: thư ký được nhìn tablet **hoặc giấy ghi biên bản** trên bàn; target `clerk_notes` đã khai báo. Judge/witness vẫn phải hướng về nhau. Ảnh hiện tại của phiên điều trần trông hợp lý; không cần vẽ lại chỉ vì thư ký nhìn giấy thay vì tablet.
- Tất cả 29 attention contracts đã qua `attention.clean_plan` trước bàn giao.
- Đây là truyện hư cấu Singapore 2027. Nhân vật sơ mi trắng quấn tay là nhân vật hư cấu có mặt nhận diện cố định, không phải cứ chưa biết tên thì phải giấu mặt. Chỉ Satoshi bị yêu cầu không lộ danh tính. Cảnh 14/60 đã thêm context này vào moment để tránh false fail.

## Bài học từ các lần vẽ, và code mới nhất chưa được chạy

- Tạo mới bằng 2 portrait thường giữ đúng khuôn mặt nhưng hay sai gaze.
- Sửa bằng **1 ảnh cảnh** nhanh (~23 giây) nhưng Qwen làm người kể chuyện thành ông tóc bạc/áo xanh ở nhiều cảnh.
- Đã thêm portrait mặt người kể chuyện làm reference thứ 2 khi sửa cảnh nhiều người. Cảnh 19 v2 đã giữ lại được người tóc đen trẻ, nhưng cảnh 22 lại tạo thêm một người. Không coi cách này là đã giải quyết triệt để.
- Runner ban đầu có lỗi note “keep Weber at left” áp dụng nhầm cả cảnh nhiều người ngoài nhà tắm. **Đã sửa code nhưng chưa chạy lại**: note Weber chỉ dùng khi `char_002` có mặt. Method cho cảnh ngoài nhà tắm đổi sang `edit-v3` để không lấy lại receipt sai. Initial draw tự phát hiện checkpoint ngoài nhà tắm còn note `Keep Weber elderly` để làm lại cùng take bằng method đã sửa. Cần xem kỹ 60/71.
- `comfy_reference_portraits` cho các take v2 cũ có thể là `[]` dù thêm portrait thứ 2; code mới đã sửa ghi lại danh sách hash. `submitted_prompt` luôn ghi chuỗi thực gửi. Receipt/raw cũ vẫn giữ để audit.
- **Đừng tiếp tục quăng cùng prompt 2 người + tay phức tạp vô hạn**. Có thể đổi đạo diễn hình ảnh theo đúng narration: cảnh 22 làm insert tay chỉ áo khoác; cảnh 29 làm insert bàn tay túm cổ tay; cảnh 30 close-up hai mặt, tay ngoài khung. Đây chỉ là đề xuất, **chưa được làm hoặc lưu thành overrides**. Nếu đổi plan phải review lại theo contract mới; đừng đổi target/ok chỉ để hợp thức ảnh sai.
- Review tự động cap 2 redraw; 22/29/30 đã chạm cap. Muốn sửa tiếp cần một bản staging mới có lý do rõ ràng, giữ lịch sử và SHA; không âm thầm sửa review thành pass.

Ảnh đã kiểm tra tốt trong thí nghiệm trước (để tham khảo bố cục, không mặc định đạt tiêu chuẩn cache mới):

- `data/eyeline-investigation/accepted/dialogue.png`: hai mặt nhìn nhau đúng, nhưng Weber còn mặc áo khoác và chưa có máu. Không dùng nguyên xi cho bản sửa.
- `data/eyeline-investigation/accepted/computer.png`: nhìn laptop đúng, nhưng **đây là laptop**, đừng dùng cho cảnh cần desktop rồi bỏ qua sai vai trò thiết bị.
- `data/eyeline-investigation/accepted/dialogue-preview.mp4`: pilot H3 có gaze preserved trước thay đổi appearance.

## ChatGPT qua đúng cơ chế của tool, trong một tab

Helper đang dùng: `data/eyeline-investigation/tool_vision.py`, hàm async `ask(prompt, attachments, folder)`.

- Dùng `ChromeChatGPTBridge` + `RequestJournal` chính thức, không phải giao thức tự chế.
- Chọn target từ `data/eyeline-investigation/test-tab.json`.
- Chặn `Target.createTarget`; không đóng/mở tab khác.
- Shared journal: `data/eyeline-investigation/tool-pilot-requests.sqlite3`.
- Request scope độc lập theo hash prompt + SHA attachments; lưu `.answer.json`. Các prompt/response sửa Satoshi ở `data/satoshi-repair-20261210/asks/`.
- `isolated=True` phải giữ observer không nhận narration/intents/kết luận trước. Không thêm yêu cầu “hãy duyệt” vào observer.
- Nếu gặp draft cũ, dùng recovery protocol có receipt. Không xóa draft lạ của người dùng để vượt qua lỗi.
- Không dùng helper `native_vision.py` cũ cho request mới; nó chỉ còn hỗ trợ nhận diện/clear một số duplicate đã có bằng chứng completed.

## Cách tiếp tục và xuất video

1. Đọc snapshot state, xem ảnh thực tế và git diff. Đừng xóa các ảnh đã có.
2. Kiểm tra runner mới nhất, nhất là các case cap/identity/phone. Sau khi Gemini nhận việc, gỡ STOP rồi chạy bằng C:\Python312\python.exe. **Không tự resume Codex nữa.**
3. Reviewer mới sẽ đưa appearance vào request và làm cache cũ hết hiệu lực. Giữ các ảnh đúng, sửa các ảnh sai; đừng chỉ nhìn số pass cũ.
4. Khi mọi ảnh thật sự đạt, chuẩn bị motion + export bằng `motion_and_export.py` sau khi review script đó. Nó chưa chạy thực tế.

Thiết kế của script motion/export:

- Chuẩn hóa ảnh 1920×1080 RGB giống SceneEditor trước QA; chọn ảnh qua `SceneEditor.replace`, assert SHA không đổi so với ảnh đã duyệt.
- Tạo carrier riêng trên D:, giữ skills **1.1.0** và seeds parent để cache 80 cảnh nguyên vẹn. Chỉ 29 ảnh đổi sẽ cần prompt/clip mới; bổ sung contract 1.2 vào request thật để motion giữ gaze và máu.
- Video QA của 29 clip mới chạy qua local job skills 1.2, chỉ số local cần map đúng ra global khi retake.
- Giữ worker lease trong lúc export/copy cache để worker thường không nhặt child quá sớm.
- `SceneEditor.export` tạo child mới, copy soundtrack/subtitles/music/timing và cache gốc. Overlay clip mới đã QA, kiểm tra đủ 109 cache rồi nhả lease cho worker render.
- Đã kiểm tra **109/109 cache H3 gốc tồn tại** với identity theo workflow hiện tại ở đầu lượt làm việc; vẫn nên kiểm tra lại trước export.
- `publish_pair` chọn tên mới có hậu tố khi file gốc đã tồn tại, miễn không copy `video-name.txt` gốc vào child. Giữ nguyên hai video gốc.
- Sau render, kiểm tra cả ngang/dọc, decode, audio/timeline và các cảnh đổi. So sánh audio stream nếu cần chứng minh giữ soundtrack. Không báo xong chỉ vì đã enqueue.
- Sau cùng, restart đúng service của VideoStudio lúc idle để source sửa máu/appearance có hiệu lực trong app. Không restart lúc job đang chạy.

Code/ảnh sửa chưa commit. Dữ liệu truyện và `output/` trong git status không thuộc task; không đưa vào commit.
