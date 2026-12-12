# MemeStudio: ba pilot để chủ máy nghiệm thu

Trạng thái: đã sửa compiler/anchor và render A/B thật; chưa bật cho sản xuất tự động, chưa có owner acceptance. Code đang ở working tree, chưa commit.

Cập nhật sau phản hồi chủ máy: đánh giá FALL ở lượt 6 đã bỏ sót đầu rời thân. Đã bỏ screen-y lift dư, đặt lại anchor cằm của lie_back vào vai để che mẩu cổ trắng trên cả 5 trang phục, đồng bộ công cụ preview/import và chỉnh khung hình tránh cắt đầu. Test mới tái hiện cả lỗi tách anchor và lộ cổ trước sửa, sau sửa đạt; 9 test pose và 3 test cue renderer đạt. Đã render lại clip ngã và kiểm tra frame chuyển tiếp, frame nằm, cùng snapshot hướng mirror. Lượt 9 ChatGPT không còn thấy mẩu cổ trắng ở frame mới; đây vẫn là review hỗ trợ, không thay owner acceptance. Clip riêng mới: `data/meme-upgrade-20261212/pilots/fall-head-fixed.mp4`; video so sánh cập nhật: `data/meme-upgrade-20261212/pilots/meme-upgrade-comparison-v2.mp4`.

## Xem kết quả

[Video so sánh khoảng 21 giây](../data/meme-upgrade-20261212/pilots/meme-upgrade-comparison.mp4): A ở trên, B ở dưới, âm thanh của B. Ba đoạn lần lượt là chạm màn hình, giật mình ngã và chạy/trao cốc. Các bản riêng nằm trong `data/meme-upgrade-20261212/pilots/{press,fall,cup}/{a,b}/preview.mp4`.

A dùng bản compiler lưu trước sửa; B dùng bản sửa. Cùng HyperFrames 0.9.10, asset, lời đọc/WAV, FPS và tình huống. B thay choreography/timing/camera theo khả năng mới. A/B không phải hai bản của cả tập cũ.

Video nguồn “Chiếc loa thông minh báo đời” thuộc renderer legacy `meme-render-v3`, job `7cee3a3c-46f1-413d-9c9d-fb8b12366d3e`. Bản sao đối chiếu đã kiểm MD5 `4f776b6862ce02ba4b4efd064eb028d0`; không ghi đè DB/video nguồn. Bốn đoạn đã xem kỹ: 54.80s rơi thìa không có thìa; 107.92s rút điện không có thao tác/phích phù hợp; 117.68s chạy không rõ đang mang loa; 141.84s vật được gọi là búa không đọc ra búa. Không quy những lỗi legacy này cho HyperFrames nếu chưa có fixture tái hiện.

## Thay đổi thực tế

- Thêm `compiler_version: "meme-cues-v1"`, một `cue` tùy chọn mỗi beat. `cue.at` tính theo WAV đo thật. Chỉ tách các trạng thái thị giác; không lặp narration/audio/caption.
- Press: người giữ đưa điện thoại ra, đối tác chạm bằng đầu ngón tay thật; một click tại contact, chime sau 0.16s, mặt phản ứng sau 0.24s; màn hình chớp rồi tay rút lại.
- Transfer: hai bàn tay gặp nhau, đổi owner tại cue, người đưa rút tay, người nhận mang cốc về phía mình. Patch giữ các đạo cụ không liên quan.
- Fall: có nguồn chuông và dấu hiệu hình ảnh trước phản ứng, mất thăng bằng trước cue tiếp đất, impact tại cue, giữ pose nằm. Tiếp đất dùng snap pose kiểu meme.
- Vật cầm có layer gắn vào anchor của sprite, độc lập với armR bị ẩn. Thêm anchor tay cho sprite chạy áo bà ba nâu đã dùng trong pilot. Không tuyên bố mọi pose/trang phục đều cầm vật được.
- Validator báo thiếu target, sprite, attachment hoặc staging chưa hỗ trợ. Bản cue không âm thầm đổi run thành stand hay vật được ôm thành vật dưới sàn. Job không có compiler mới giữ cách xử lý cũ.

Giới hạn có chủ ý: press mới hỗ trợ màn hình smartphone do một đối tác đứng cầm; transfer cần hai người đứng và đạo cụ cầm được; chưa hỗ trợ ôm chiếc loa lớn khi chạy hoặc bấm một thiết bị bất kỳ trên sàn. Các trường hợp này cần asset/staging phù hợp, không được coi là đã làm được. Chưa thay engine hoặc đưa thư viện/model mới vào production.

## Kiểm chứng và phản biện

Đã trao đổi sáu lượt với ChatGPT qua kênh chat native của VideoStudio, tái sử dụng tab Chrome riêng của chủ máy. Lượt 4 bác cả ba bản B đầu; lượt 5 chấp nhận hình ảnh trao cốc; lượt 6 xác nhận blocker thị giác của press/fall đã xử lý và đề nghị chuyển chủ máy xem/nghe. ChatGPT nhận contact sheets từ MP4 thật, không trực tiếp nghe video.

Các WAV nguồn A/B giống nhau theo SHA256. Ba MP4 B là 1080×1920, 30 FPS, có audio. Giải mã audio MP4, trừ narration đã biết rồi đối chiếu waveform SFX: tương quan press ≈0.986, fall ≈0.999; lag tốt nhất 0ms trong phạm vi kiểm ±100ms. Cảnh trao cốc không thêm SFX. Đây là đo đồng bộ kỹ thuật, không phải đánh giá cảm nhận âm thanh.

Kiểm tra cuối: `C:/Python312/python.exe -m unittest discover -s tests -p 'test_meme*.py'` từ `app/`: 108 tests đạt. `git diff --check` sạch. Không chạy lại toàn bộ suite ngoài phạm vi meme.

Receipt/hash: `data/meme-upgrade-20261212/pilots/manifest.json`; media QA: `data/meme-upgrade-20261212/pilot-qa.json`; prompt/answer các lượt: `data/meme-upgrade-20261212/review-0*.{txt,answer.json}`. Khung hình sát cue: `data/scene-review/meme-upgrade-20261212/`.

[Khảo sát sáu repo và license](meme-upgrade-repo-audit-2026-12-12.md) đã hoàn tất. Chưa có bằng chứng cần thay renderer.

## Cổng tiếp theo

Chủ máy xem ba clip thật để đánh giá độ dễ hiểu, nhịp và chất hài. Theo mục 7.B của tài liệu yêu cầu, AI review không thay owner acceptance. Vì vậy chưa đổi mặc định của writer, chưa triển khai hàng loạt. Nếu được chấp nhận mới nối hợp đồng cue vào bước viết/chuyển thể của job mới; nếu chưa đạt, sửa đúng đoạn có timestamp.
