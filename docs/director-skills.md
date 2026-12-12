# Skill đạo diễn cho ChatGPT

Thống nhất ngày 2026-12-08 giữa chủ kênh, ChatGPT và Claude. Giai đoạn 1 chỉ chuyển các hướng dẫn hiện có ra khỏi code,
không đổi một chữ nào ChatGPT nhận được.

## Ba vai

| Skill | Dùng ở | Nội dung (1.0.0; 1.1.0 và 1.2.0 xem các giai đoạn dưới) |
| --- | --- | --- |
| `scene-planner` | bước kịch bản (`providers.py`) | ảnh khung ngang, mỗi người một vẻ ngoài khác nhau, đa dạng góc máy và logic vật lý |
| `image-director` | duyệt ảnh sau Comfy (`scene_review.py`) | yêu cầu ChatGPT xem 4 ảnh một lượt, nói ảnh thể hiện gì và viết lại mô tả cho ảnh sai |
| `motion-director` | lời nhắc chuyển động H3 (`motion_clips.py`) | mỗi cảnh một hành động chính, một chuyển động máy, âm thanh |

Các file nằm trong `app/videostudio/skills/`:

```
skills/
  shared/landscape-frame.md            dùng chung, skill nào cần thì ghi "shared:" trong SKILL.md
  shared/attention-control.md          hợp đồng attention và dấu hiệu hỗ trợ từ 1.2.0
  scene-planner/SKILL.md               tên, phiên bản, mô tả + ghi chú cho người sửa
  scene-planner/references/*.md        đoạn chèn vào một yêu cầu lớn hơn
  image-director/requests/*.md         nguyên một yêu cầu
  motion-director/requests/*.md
```

Mỗi file được gửi đúng như viết; chỉ bỏ dấu xuống dòng cuối file. File trong `requests/` là chuỗi format của Python:
`{kind}`, `{title}`, `{scenes}`... do code điền, dấu ngoặc nhọn thật phải viết đôi `{{ }}`. Phần chữ sau front matter
của `SKILL.md` là ghi chú cho người, chưa gửi cho ChatGPT.

Mỗi yêu cầu vẫn gửi trong một cuộc chat ChatGPT mới (cdp_daemon), không giữ tab theo vai, không có lượt xác nhận vai.

## Mỗi video giữ bản của mình

- Lần đầu video cần một skill bất kỳ, `skill_loader.py` chép **cả ba** skill vào `<thư mục video>/director-skills/<tên>@<phiên bản>/`
  kèm `snapshot.json` ghi sha256 từng file.
- Video chạy tiếp, làm lại, hay bản sửa cảnh / bản dựng lại từ nó (scene editor, edit plan) đều đọc bản chép đó, không
  đọc bản mới trong repo. Vì vậy sửa skill không làm video đang dở viết lại lời nhắc H3 và làm lại clip.
- Bản chép bị sửa hoặc mất file thì được thay bằng bản trong repo, bản cũ để lại với tên `.…replaced-<thời điểm>`,
  `snapshot.json` ghi `"replaced"`. Không có thư mục video (hoặc không ghi được) thì dùng bản trong repo.
- Video làm trước giai đoạn 1 chưa có bản chép: lần chạy tới sẽ chép bản 1.0.0, nội dung giống hệt prompt cũ.

## Sửa một skill

1. Sửa file trong `skills/<tên>/`.
2. Tăng `version` trong `SKILL.md` của skill đó (ví dụ 1.0.0 → 1.1.0).
3. Chạy `app/tests/test_skill_loader.py`, cập nhật giả định phiên bản hiện hành nếu cần. Dấu vân tay 1.0.0 kiểm tra
   bản lưu trữ bất biến: không sửa dấu vân tay hay `skills/archive/` khi nâng skill hiện hành.
4. Chỉ video bắt đầu sau đó dùng văn bản mới.

## Giai đoạn 2 (phiên bản 1.1.0, làm ngày 2026-12-08)

ChatGPT viết nội dung skill, Claude duyệt và viết code; toàn bộ trao đổi nằm ở `docs/director-skills-dialogue/`
(01–04: phía ảnh, hai vòng; 05–06: phía chuyển động, một vòng). Ghi công Serge Shima (CC BY 4.0) ở
`skills/shared/NOTICE.md`; file này không gửi cho ChatGPT.

Từ 1.1.0, file trong `requests/` dùng chỗ điền `<<tên>>` và dòng `@include SKILL.md` / `@include references/x.md` /
`@include shared/y.md`; phần chữ sau front matter của `SKILL.md` là lời giao vai gửi cho ChatGPT. Bản 1.0.0 giữ nguyên
chuỗi format cũ.

Chỉ video có skill 1.1.0 trở lên mới chạy luồng mới (`sequence_plan.py`, `video_review.py`). Video bắt đầu trước đó
(có `script.json`, `speech.json` hoặc `images.json` khi chép skill lần đầu) giữ bản lưu trữ 1.0.0 trong
`skills/archive/`, tức là luồng cũ y hệt.

**Ảnh (chỉ khi vẽ bằng ComfyUI):**
1. `visual-plan`: ChatGPT lập kế hoạch cả video, mỗi lần tối đa 30 cảnh, kèm các hàng đã lập trước đó. Mỗi cảnh có
   function, location, shot_size, camera_angle, people_count, characters, blocking, gaze, key_object, light, reason,
   exception_reason (từ vựng cố định trong `shared/vocabulary.md`).
2. Code kiểm tra: V1 không 3 cảnh liền cùng cỡ cảnh; V2 không cỡ cảnh nào quá 35% (video từ 8 cảnh); V3 cảnh đầu ở nơi
   mới phải extreme_wide, wide hoặc full (function "establish" không được miễn). Hàng có người mà blocking dưới 20 ký
   tự, giá trị lạ, thiếu hàng: bị trả về. Lý do ngoại lệ dưới 20 ký tự coi như không có. Các hàng bị gắn cờ gửi lại
   ChatGPT **một lần**; còn sót thì giữ nguyên và ghi vào nhật ký.
3. `picture-prompts`: 8–10 cảnh một tin, kèm hàng kế hoạch của cảnh liền trước và liền sau; lời cảnh thay phần "scene"
   trong "phong cách | ngoại hình | cảnh". Từ có gạch dưới (medium_close...) được đổi thành chữ thường.
4. `picture-review`: như trước, nay mỗi ảnh kèm hàng kế hoạch của nó.
Kế hoạch và lời cảnh lưu ở `<video>/visual-sequence-plan.json`. Lập kế hoạch hỏng thì ảnh vẽ theo lời của kịch bản
và **ghi luôn lựa chọn đó**, để video chạy tiếp không vẽ lại ảnh chỉ vì lần sau ChatGPT trả lời được.

**Chuyển động H3:**
1. `motion-plan`: cả video, chỉ chữ (hàng kế hoạch ảnh + "shows" ChatGPT đã thấy trong ảnh thật). camera_move là một
   trong static, push_in, slow_pan, slow_tilt, gentle_tracking, handheld; subject_motion: person, object, environment.
   M1 không 3 cảnh liền cùng chuyển động máy; M2 không chuyển động nào quá 35%. Sửa một lần như phía ảnh.
2. `motion-prompts`: 4 cảnh một tin, **đính kèm đúng khung hình đầu H3 nhận** (ảnh đã cắt theo khung video). Ảnh thật
   thắng kế hoạch khi hai bên khác nhau. "seconds" là số giây người xem thấy (cảnh ngắn hơn 5 s bị cắt, tối đa 10,1 s).
   Không còn câu âm thanh (H3 không dùng tiếng).
3. Kế hoạch ở `motion/motion-sequence-plan.json`, lời nhắc ở `motion/action-prompts.json` theo từng cảnh (khóa gồm
   khung hình đầu và hàng kế hoạch): bản sửa cảnh chỉ hỏi lại cảnh có ảnh đổi.
4. Lập kế hoạch hỏng: vẫn xem ảnh thật và viết lời nhắc, chỉ là không theo kế hoạch; nhật ký ghi rõ.

**Video QA** (sau khi H3 làm xong các clip, chỉ khi xuất cả video):
1. ffmpeg trên CPU soát từng khung: khung đen (blackdetect), hình đứng (freezedetect), giật cảnh (scdet).
2. Mỗi clip một tờ 2×2 (đầu, 1/3, 2/3, cuối; hoặc quanh chỗ bị gắn cờ đầu tiên), ghi số giây trên mỗi ô, lưu cạnh clip
   (`*.sheet.jpg`).
3. `video-review`: ChatGPT xem 4 tờ một tin, trả none / minor / severe. Lỗi nặng: làm lại clip **một lần** (ghi vào
   `motion/overrides.json` như khi chủ kênh bấm làm lại: lời nhắc đơn giản hơn, seed mới), rồi xem lại để ghi nhật ký.
   Clip đã làm lại (kể cả do chủ kênh) không bị làm lại thêm. Lỗi nhỏ chỉ ghi lại. Kết luận lưu ở `*.qa.json`.
4. Tắt bằng `"video_review": false` trong yêu cầu video.

## Giai đoạn 3: attention (phiên bản 1.2.0, ngày 2026-12-10)

Cả ba skill cùng lên 1.2.0 và khai báo `attention-control` trong front matter `shared`. Hợp đồng tích hợp bật theo
sự hiện diện của **`shared/attention-control.md` trong skill của video**, không suy đoán chỉ từ số phiên bản. Snapshot
1.1.0 hợp lệ vẫn dùng file cũ và không bị buộc có schema attention hay lượt recheck mới; 1.0.0 trong archive giữ nguyên.
Snapshot bị hỏng vẫn theo cơ chế thay bản hiện có của loader. Chỉ video mới dùng bộ 1.2.0 trong repo.

**Lập ảnh và staging:**

- Giữ `gaze`; thêm `attention_targets=[{id,type,description,position}]` với `type` là person / screen / object /
  environment. ID ổn định trong cảnh; người xuất hiện lại dùng Character Bible ID, extra được nhận diện rõ có thể
  dùng `extra_<n>`. `camera` là đích quan sát dựng sẵn, không thêm vào catalog và không chọn ngầm làm mặc định.
- `attention_intents=[{character_id,target_id,mode,reason,allowed_target_ids:[]}]` có đúng một hàng cho mỗi nhân vật
  nhìn thấy được liệt kê. Không bỏ nhân vật hoặc để intent rỗng để né QA. Cảnh không người có cả hai mảng rỗng.
- `direct_gaze` cần mắt nhìn rõ; `task_attention` có thể được chứng minh bằng đầu/thân và tương tác, kể cả góc qua
  vai hoặc nghiêng không thấy mắt. `contextual` và `intentional_away` cần lý do cụ thể từ lời kể, ít nhất 20 ký tự, và các đích thay thế
  được phép. Với `intentional_away`, `target_id` là đích tránh nhìn, `allowed_target_ids` là các đích thay thế.
- Chuyển intent thành vị trí người–đích, hướng thân/đầu/mắt rõ ràng. Làm việc với máy tính thường dùng góc qua vai
  hoặc nghiêng để người hướng về màn hình, tránh yêu cầu đồng thời chính diện cả mặt và mặt màn hình. Hội thoại
  thường hướng về bạn nói; ho, đau, chỉ tay hoặc làm việc khác chỉ là ngoại lệ khi lời kể có căn cứ cụ thể.
- Quy tắc kịch bản được gửi thực sự nằm ở `scene-planner/references/shot-variety.md`; chỉ sửa role trong SKILL.md
  không thay đổi yêu cầu kịch bản. Các request phía ảnh và chuyển động include trực tiếp hợp đồng dùng chung.

**Picture QA có giới hạn:**

- Giữ `index`, `ok`, `shows`, `problems`, `fixed_prompt`; thêm
  `observed_attention=[{character_id,observed_target_id,evidence_basis,consistency,evidence}]`.
  `observed_target_id` là ID catalog / `camera` / null; `evidence_basis` là eyes / head_body / interaction / none;
  `consistency` là aligned / misaligned / uncertain; `evidence` là sự thật ngắn bằng tiếng Anh về ảnh.
- `description_consistency` là consistent / conflicting / uncertain, tự đối chiếu quan sát với `shows`;
  `attention_complete` là tự kiểm tra phủ đủ người, code tự tính lại. Code đối chiếu ID, chứng cứ và độ đầy đủ để
  kết luận pass / fail / uncertain; `ok=true` không được ghi đè mâu thuẫn hoặc chứng cứ thiếu.
- Không coi prompt là ảnh thật. Nhìn camera khi đang làm việc là lỗi dù ảnh đẹp. Tay chạm bàn phím không chứng
  minh chú ý vào màn hình khi đầu/mắt hướng khác. Mắt nhỏ hoặc khuất tự nó không phải lỗi: direct_gaze thiếu chứng
  cứ là uncertain, task_attention vẫn có thể có đủ chứng cứ đầu/thân.
- `requests/attention-recheck.md` dành cho **một lượt xem lại có mục tiêu** khi quan sát thiếu hoặc tự mâu thuẫn;
  dùng nguyên batch ảnh đính kèm ban đầu. Các chỗ điền là `kind`, `title`, `count`, `scenes`, `original_reviews`.
  `scenes` chỉ rõ vị trí ảnh ban đầu, index và kế hoạch mong đợi; `original_reviews` là danh sách có index,
  needs_recheck, problems và quan sát trước đó. Trả đầy đủ hàng QA cho các cảnh được chỉ định.
  Đây là xem lại chứng cứ, không phải vẽ lại mù. Uncertain không kích hoạt vòng GPU vô hạn.
- Giữ tối đa hai lượt vẽ lại ảnh. Cảnh chưa đạt vẫn có trạng thái non-pass trong bản nháp; không thêm cửa duyệt tay
  hoặc chặn xuất video.

**Chuyển động và Video QA:** dữ liệu cảnh mang kế hoạch attention, quan sát ảnh thật và trạng thái QA đã tính.
Chuyển động giữ attention đã được duyệt; nếu ảnh gốc còn lỗi hoặc chưa chắc, mô tả trung thực tư thế/hướng nhìn
thật, chọn hành động có thể bắt đầu từ đó. Không dùng H3 để sửa ảnh gốc bằng xoay đầu. Video QA kiểm tra attention
drift bằng cùng chứng cứ và ngoại lệ từ lời kể, phân biệt lỗi mới với lỗi đã có ở khung đầu. Chỉ lỗi drift rõ, làm
hỏng hành động chính mới có thể là severe theo ngưỡng hiện hành; giữ tối đa một lượt làm lại clip.

## Pilot (chưa chạy)

Pilot vài cảnh Satoshi / D.B. Cooper so các phiên bản (tỉ lệ push-in, hành động có nghĩa, attention đúng đích,
đồ vật tự mọc ra, mặt ổn định, lỗi nặng và kết quả làm lại). Chỉ chạy GPU khi chủ kênh đồng ý.

### Kiểm định video theo hướng nhìn

Từ 1.2.0, Video QA ghi riêng attention_status (preserved, drift, source_mismatch, uncertain) và bằng chứng. Drift không được miễn vì severity=minor; nguồn sai từ đầu được gắn needs_source_review thay vì làm lại H3 mù quáng. qa_approved yêu cầu nguồn đạt và attention_status=preserved. Bố cục đối thoại phải xác định hướng đầu đến khuôn mặt người đối diện; tránh chỉ ghi nhìn lên/nhìn xuống khi chênh lệch độ cao gây hiểu nhầm là nhìn trần nhà.
