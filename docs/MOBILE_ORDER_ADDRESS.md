# Chọn địa chỉ hai cấp trên Mobile

- Form HĐ và form cập nhật đơn dùng chung `mobile_order_area.js`.
- Chọn tỉnh trước: danh sách xã/phường/đặc khu chỉ lấy trong tỉnh đó.
- Chưa chọn tỉnh: tìm xã/phường/đặc khu trên cả nước, hỗ trợ nhập không dấu.
- Chọn tên duy nhất: tự điền tỉnh và khu vực.
- Tên trùng: danh sách tỉnh chỉ hiển thị các tỉnh có đúng tên đã chọn; người dùng chọn tỉnh để hoàn tất địa chỉ. Không giới hạn số tỉnh trùng tên.
- Sau khi chọn đủ địa chỉ, đổi tỉnh sẽ giữ xã nếu tên đó có trong tỉnh mới; nếu không thì xóa xã để chọn lại.
- Tìm kiếm bỏ dấu; nhận diện tên chính xác giữ dấu và loại đơn vị (Xã/Phường/Đặc khu), chuẩn hóa Unicode và khoảng trắng.
- Không tự thay địa chỉ đã lưu khi mở popup.

## Danh mục đang dùng

`static/data/vn_wards_2025.json` được tạo từ bảng NSO sau sáp nhập ngày 01/07/2025 (nguồn trong `scripts/build_vn_wards.py`). Đọc danh mục ngày 10/10/2026: 34 tỉnh/TP, 3.321 đơn vị, 243 tên đầy đủ trùng giữa các tỉnh sau chuẩn hóa Unicode và khoảng trắng.

Ví dụ: Phường An Bình — Cần Thơ, Gia Lai, Đồng Tháp; Phường An Hải — Hải Phòng, Đà Nẵng.

Đây là thống kê danh mục cục bộ; không khẳng định đã rà soát mọi thay đổi hành chính sau ngày ban hành danh mục.
