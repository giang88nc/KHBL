# Cập nhật địa chỉ khách từ popup Thông tin phiếu

- Nút và service dùng chung `customer_bridge.mobile_order_address_allowed`.
- Yêu cầu đăng nhập, đường dẫn mobile online và quyền xem/sửa `CHUYEN_KHOAN`; quản trị mobile được kiểm tra theo middleware hiện có.
- Không cấp thêm quyền danh mục `KHACH_HANG` cho tài khoản mobile.
- Service `save_mobile_order_address` chỉ nhận phiếu và token có chữ ký. Token gắn nhân viên, mã phiếu, CustID, địa chỉ mới và phiên bản hồ sơ KK, có hạn 30 phút.
- Đọc lại phiếu MySQL và đối chiếu token trước khi lưu. Không nhận form khách, CustID hoặc địa chỉ tùy ý từ trình duyệt.
- Địa chỉ trùng hoặc đã nằm trong địa chỉ KK đầy đủ: không cập nhật. Địa chỉ khác hoặc KK thiếu địa chỉ: cho phép theo điều kiện hiện hành.
- Tái sử dụng service UPSERT với khóa, kiểm định, biên nhận bền vững và stored procedure qua gateway. Endpoint sửa khách thông thường vẫn kiểm quyền `KHACH_HANG` như trước.
- Chỉ thông báo thành công khi service hoàn tất và đọc lại đúng địa chỉ trên KK.

Triển khai này không chạy thử cập nhật hồ sơ khách thật.
