# Skill đạo diễn cho ChatGPT

Thống nhất ngày 2026-12-08 giữa chủ kênh, ChatGPT và Claude. Giai đoạn 1 chỉ chuyển các hướng dẫn hiện có ra khỏi code,
không đổi một chữ nào ChatGPT nhận được.

## Ba vai

| Skill | Dùng ở | Nội dung (phiên bản 1.0.0; 1.1.0 xem giai đoạn 2) |
| --- | --- | --- |
| `scene-planner` | bước kịch bản (`providers.py`) | ảnh khung ngang, mỗi người một vẻ ngoài khác nhau, đa dạng góc máy và logic vật lý |
| `image-director` | duyệt ảnh sau Comfy (`scene_review.py`) | yêu cầu ChatGPT xem 4 ảnh một lượt, nói ảnh thể hiện gì và viết lại mô tả cho ảnh sai |
| `motion-director` | lời nhắc chuyển động H3 (`motion_clips.py`) | mỗi cảnh một hành động chính, một chuyển động máy, âm thanh |

Các file nằm trong `app/videostudio/skills/`:

```
skills/
  shared/landscape-frame.md            dùng chung, skill nào cần thì ghi "shared:" trong SKILL.md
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
3. `app/tests/test_skill_loader.py` có dấu vân tay của các văn bản 1.0.0; test sẽ báo khác, cập nhật dấu vân tay mới.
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

## Giai đoạn 3 (chưa làm)

Pilot vài cảnh Satoshi / D.B. Cooper so 1.0.0 với 1.1.0 (tỉ lệ push-in, hành động có nghĩa, đồ vật tự mọc ra, mặt ổn
định, lỗi nặng và kết quả làm lại). Chỉ chạy GPU khi chủ kênh đồng ý.
