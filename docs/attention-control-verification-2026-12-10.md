# Nghiệm thu sửa hướng nhìn — 2026-12-10

Đã sửa và nạp vào dịch vụ VideoStudio đang chạy. API phản hồi tốt, kết nối ChatGPT xác thực lại bằng thao tác chỉ đọc. Chỉ giữ một tab ChatGPT; không gửi thêm câu hỏi khi kiểm tra dịch vụ. Bản Satoshi gốc không bị vẽ/dựng lại.

## Kết quả thực tế

- Ảnh dùng laptop: Qwen tạo thật, người dùng hướng vào màn hình, qua QA theo cảnh và quan sát độc lập.
- Ảnh đối thoại cuối: Qwen tạo thật ở góc nghiêng, hai người đối diện với hướng nhìn rõ; qua cả hai lượt QA ngay lần vẽ đầu.
- Clip H3 từ ảnh đối thoại cuối: 5,167 giây, 1344×768, 24 fps. Video QA: severity=none, attention_status=preserved, qa_approved=true, không cần retake. Đã giải mã toàn bộ bằng ffmpeg. QA thị giác xem bốn mẫu 0,0 / 1,7 / 3,4 / 5,1 giây; không khẳng định đã chứng minh liên tục mọi khung hình.
- Bản preview bỏ âm thanh H3; hash hình giải mã trùng clip đã duyệt, không mã hóa lại hình.
- Toàn bộ **1.419 test Python đạt**; log: `data/eyeline-investigation/full-tests-final-release.log`.

Ảnh và preview để xem:

- [Đối thoại](../data/eyeline-investigation/accepted/dialogue.png)
- [Làm việc với máy tính](../data/eyeline-investigation/accepted/computer.png)
- [Clip đối thoại](../data/eyeline-investigation/accepted/dialogue-preview.mp4)
- [Biên bản máy đọc được](../data/eyeline-investigation/accepted/verification.json)

## Thay đổi

Ba skill được nâng lên 1.2.0. Planner xác định người, mục tiêu chú ý và ngoại lệ; Image Director dàn vị trí/hướng đầu, tránh chỉ nói nhìn lên/nhìn xuống; QA quan sát thực tế theo từng người và code đối chiếu mục tiêu. PASS có người được xác nhận bằng một cuộc quan sát riêng không có lời đọc, ý định nhìn hay kết quả trước; cuộc này được tách scope thật ở transport. Dữ liệu trùng chỉ số, mâu thuẫn, thiếu bằng chứng không được duyệt.

Lỗi nhìn sai trong clip không được miễn dưới nhãn lỗi kỹ thuật nhỏ. Video QA phân biệt giữ đúng, lệch phát sinh, sai từ ảnh nguồn và chưa xác định; lỗi nguồn không được chữa bằng cách làm lại H3 mù quáng. Cache gắn cả ảnh, ý định, schema và fingerprint skill; trạng thái được truyền tới motion. Lỗi kết nối tạm thời cho phép kiểm định lại khi chạy tiếp, không ép vẽ lại ảnh.

Gói JSON của ChatGPT yêu cầu result là object trực tiếp, tránh escape lồng. Bản nháp theo mẫu cũ vẫn được tiếp tục nguyên văn. Quy tắc gửi theo yêu cầu chủ tài khoản: kiểm tra Chat, tìm điều khiển suy nghĩ tối đa một giây; thấy thì đặt High, không thấy thì gửi với mức hiện có. Work vẫn bị chặn.

## Các ca lỗi cũ

`data/eyeline-investigation/quality-case-replay.json` chạy lại **quan sát thật đã lưu**, không gọi mới model: cảnh 30,44,47,53,54 bị từ chối; cảnh 32 được duyệt; cảnh 18 đang ho được giữ uncertain thay vì kết án sai. Ý định của người quan sát cơn ho cho phép nhìn mặt hoặc bàn tay che miệng, không ép nhìn đúng mắt liên tục. Đây là một bộ ca chẩn đoán nhỏ, không phải bảo đảm độ chính xác trên mọi ảnh tương lai.

Lượt thử đối thoại đầu còn ánh nhìn hướng lên gây hiểu nhầm trong clip; không dùng làm kết quả nghiệm thu. Từ phát hiện đó đã siết bố cục đối thoại và tiêu chí video, rồi tạo lại cảnh cuối có góc nghiêng rõ. Các lượt thử lỗi/fallback được giữ trong thư mục dữ liệu để đối chiếu, không đưa vào Satoshi.

## Tương thích và phạm vi

Job cũ giữ snapshot và cache 1.1.0/1.0.0; bản gốc các skill được lưu trong archive. Bản sửa mới áp dụng khi tạo video mới. QA ảnh tập trung vào đường Comfy/Qwen; không tuyên bố đã bổ sung cùng vòng kiểm định cho mọi provider hoặc thao tác vẽ lại trong trình sửa cảnh. Không thay đổi luật biên tập truyện, giọng đọc hay chạy lại toàn video cũ.

Mã hiện ở working tree; các thay đổi có sẵn trước nhiệm vụ được giữ lại. Không push hoặc đưa lên dịch vụ bên ngoài.
