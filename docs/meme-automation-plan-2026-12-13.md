# Tự động hóa dàn cảnh meme

Mục tiêu: job bình thường tự lập dàn cảnh, dùng asset dùng chung, dựng và kiểm tra khung hình; không gọi script riêng cho Hỏa Diệm Chân Nhân. Chủ máy tự sửa PNG phụ kiện và lưu lại qua trang Nhân vật.

- Giữ pipeline, ChatGPT, ComfyUI và HyperFrames hiện có; không thêm dịch vụ hay framework.
- Một bước đạo diễn sau kịch bản: chỉ trả dữ liệu đã kiểm tra, khóa lời đọc/giọng/tạo hình. Hợp đồng dùng cue, FX và bảy cách dựng hữu hạn: giường, ghế–nồi, bể, cửa, rơm, uống, bật dậy.
- Renderer xử lý quan hệ đầu–thân–vật và bố trí theo metadata; không nhận JavaScript/HTML từ AI và không có nhánh theo tên truyện/chỉ số cảnh.
- Thiếu đạo cụ thật sự hiển thị: tra cache/kho trước; tạo bằng ComfyUI trong stage GPU trước TTS rồi lưu dùng lại. Không sinh lại từng cảnh hoặc chạy đồng thời với TTS.
- Khung hình thử từ chính episode: ChatGPT xem và sửa một lượt có giới hạn; không thay lời hay bỏ sự kiện. Lưu cảnh báo nếu review không xác nhận được, không tự nhận người dùng đã nghiệm thu.
- Trang Nhân vật: tải đúng PNG, nạp PNG đã sửa thành phiên bản mới, xem trước rồi dùng nút Lưu nhân vật. Không tự sửa râu hoặc ghi đè ảnh gốc.

Kiểm chứng: test hợp đồng và resume; API lưu/nạp phụ kiện; chạy qua adapter thật với câu chuyện mới và Hỏa Diệm, dùng WAV cache hợp lệ khi giữ lời. Soát ảnh thật và MP4; báo rõ giới hạn còn lại.
