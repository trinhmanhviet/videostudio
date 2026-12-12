# MVP 2 — Trợ lý Sản xuất Video

Phạm vi theo đặc tả Antigravity v3, người dùng đã yêu cầu triển khai.

- Giữ chế độ chỉ đọc mặc định, thêm lựa chọn Sản xuất video trên giao diện chat hiện có.
- Công cụ hẹp: lưu prompt, xếp ảnh/H3, xem và chọn ảnh đề xuất, xuất revision, đổi tiêu đề dọc cho revision, thêm kịch bản vào ContentFactory.
- Daemon chỉ gọi cổng nghiệp vụ nội bộ có IPC + capability ký theo cuộc trò chuyện/lượt/phạm vi. Server kiểm tra lại mode, SHA, editor_version; chống gửi lặp bằng receipt của từng action.
- Dùng SceneImageJobs, SceneMotionJobs, SceneEditor và ContentFactory sẵn có. Không gọi Comfy trực tiếp, không thêm quyền terminal/sửa source.
- Sửa kết quả sandbox sai khi probe thất bại; production bị chặn nếu kiểm định không đạt.
- Test trên dữ liệu tạm, worker giả; không tạo lại video thật hay chạy GPU trong quá trình triển khai.
- Kích hoạt dịch vụ khi rỗi, kiểm tra chế độ và công cụ qua API/UI. Không báo queued là đã hoàn tất video.
