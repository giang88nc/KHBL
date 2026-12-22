# UPDATE phiếu ĐẶT-CỌC — 12/10/2026

## Nguồn dữ liệu
Sửa thông thường lưu tiến độ, ngày hẹn, NV, ghi chú mới và ảnh vào gold_bill trước, cùng intent DepositUpdateSync trong một transaction MySQL. Nguồn đọc web dùng metadata; Description/EmpID đồng bộ hẹp sang TRN_DATCOC cho mọi trạng thái. Không đổi tiền, Status, ShopID hoặc chi tiết. Gateway khóa dòng, kiểm thông tin cũ, giữ mốc zalo, kiểm nhân viên active và đọc lại trước commit. Ghi chú pending dùng bản đầy đủ để tránh trùng khi PMV đã commit nhưng phản hồi bị mất.

## Phục hồi
- Metadata: retry idempotent; nếu đã đúng thì không UPDATE lần nữa. Nếu PMV đã bị người khác sửa, giữ bản web và chuyển review, không ghi đè.
- Sửa mở khóa: lưu intent + ảnh trước lời gọi vendor. Ghi expected XML trước khi gửi. Phục hồi chỉ đọc header/chi tiết, so khớp mã/tên/loại/trọng lượng/công/size/SL/ghi chú, rồi áp metadata/ảnh. Không tự gọi lại thủ tục sửa sản phẩm hoặc tiền.
- pending/executing: job process_deposit_work kiểm tra sau ít nhất 60 giây. review: cần kiểm tra kết quả; nút Kiểm tra lại chạy kiểm tra cùng intent, không cưỡng bức ghi đè.
- Khóa active_key duy nhất target:TrnID chống hai intent chưa xong. Hoàn tất xóa dữ liệu ảnh khỏi outbox, ảnh đã nằm trong gold_bill. Nhật ký yêu cầu/hoàn tất ghi thêm.
- Chặn đồng bộ metadata khi có thao tác tiền active. Sửa thông tin không làm mất bằng chứng Đã hoàn; khóa lạc quan lúc ghi tiền vẫn giữ dấu phiên bản đầy đủ.
- Luồng tạo phiếu mới không đổi. Luồng UPDATE + xác nhận thu tiếp tục chạy chứng từ thu riêng sau khi UPDATE đã xác minh thành công.

## Popup desktop
Badge Tiến độ/Tiền/Áp dụng giữ riêng; bỏ dòng Chờ áp dụng lặp lại. Pending/review hiển thị ngắn, có Kiểm tra lại, tạm ẩn Lưu để không chồng UPDATE. Phản hồi phân biệt đã lưu web/chờ PMV và chưa xác minh full UPDATE. Khoảng cách 2–5px.

## Kiểm chứng
135 kiểm thử trên SQLite riêng và mock MSSQL đạt; gồm mất phản hồi, giữ ghi chú/ảnh, idempotency, xung đột nguồn, full readback không gọi proc, khóa duy nhất, hoàn tiền sau đổi metadata, sản phẩm/Passcode, áp dụng và đối soát. Không dùng phiếu thật để thử UPDATE.
Migration 0060/0061 chỉ thêm bảng outbox và khóa; đã kiểm plan/apply. Chưa kiểm tra trực quan trên phiên trình duyệt đăng nhập.
