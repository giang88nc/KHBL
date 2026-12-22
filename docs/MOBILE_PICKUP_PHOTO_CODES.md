# Ảnh chứng từ giao nhận

## Luồng hiện hành (12/10/2026)

- Nút 📷 mở camera gốc của điện thoại qua file input `capture="environment"`.
- CHỤP → Sử dụng ảnh trên điện thoại → ảnh được gắn ngay vào ô Ảnh chứng từ giao nhận.
- Bỏ popup xem trước của webapp và mọi lượt quét QR/barcode trên ảnh giao nhận, gồm ảnh camera, thư viện và ảnh đã lưu. Đây là ngoại lệ theo yêu cầu mới của người dùng; các nơi quét mã khác tiếp tục dùng bộ đọc chung.
- Không tạo MediaStream hoặc chạy camera/quét mã ngầm trong form này.
- Nút 📁 và X vẫn chọn ảnh hoặc bỏ ảnh. Ảnh tối đa 15 MB; file được gửi cùng form khi XÁC NHẬN GIAO HÀNG. Vẫn cần ảnh và checkbox xác nhận nhân viên.
- Endpoint đọc mã dùng chung và Camera/Scan ở các nơi khác giữ nguyên.
- Đã kiểm tra cú pháp JavaScript/template; chưa thao tác trên điện thoại thật trong lần cập nhật này.

## Bộ đọc trước đây (tham khảo)


- Trình duyệt: dùng chung `static/js/photo_code_image.js` với Camera Studio; BarcodeDetector nếu có, rồi ZXing Browser QR và MultiFormat với TRY_HARDER. Thử ảnh toàn khung, vùng giữa, các vùng chồng nhau và tăng tương phản. Giới hạn kích thước canvas và nhường luồng UI giữa các lượt.
- Server: ZXing-C++ đọc ảnh gốc (xoay, thu nhỏ và đảo màu tự động), hỗ trợ các định dạng do phiên bản ZXing-C++ cài đặt cung cấp, gồm QR, Micro QR, rMQR, Code 39, Code 128, EAN/UPC, Data Matrix, PDF417 và Aztec.
- Các lượt bổ sung: grayscale, CLAHE, sharpen nhẹ, viền trắng, Otsu/adaptive threshold, phóng ảnh nhỏ; OpenCV QR đa mã, hiệu chỉnh phối cảnh và QR cong; vùng ảnh chồng nhau giữ nguyên độ phân giải.
- Một lượt ZXing tìm mọi định dạng và trả số instance đọc được. Dừng khi đã đọc được mã ở bất kỳ định dạng, tránh dò QR tiếp sau barcode; không cam kết liệt kê mọi mã khó đọc trong ảnh.

Endpoint POST `mobile_online_photo_codes` yêu cầu đăng nhập, quyền CHUYEN_KHOAN/can_view và CSRF. Tối đa 15 MB, 25 megapixel; xử lý không lưu thêm dữ liệu SQL. Ngân sách giữa các lượt là 6 giây (không ngắt một lệnh thư viện native đang chạy), phía browser timeout upload 20 giây. Không ghi ảnh/nội dung mã vào log ứng dụng.

## Trạng thái

- Xanh QR: có nội dung QR giải mã được, không chỉ có khung phát hiện.
- Xanh Mã: đọc được barcode hoặc mã 2D khác; không mô tả đó là QR.
- Đỏ: đã thử kiểm tra nhưng chưa đọc được mã; có thể do ảnh mờ, mã nhỏ hoặc mất cạnh.
- Xám: đang kiểm tra hoặc kiểm tra lỗi/chưa kết nối được server.

Kết quả cũ không được ghi đè ảnh mới. Popup xem trước và ảnh đã chọn dùng chung tác vụ theo File; không upload lại khi chấp nhận ảnh. Chỉ hiển thị trạng thái, không tự điền dữ liệu chứng từ từ mã.

Chưa kiểm thử trên điện thoại thật. Không có bộ đọc nào bảo đảm đọc ảnh mất nét hoặc mã thiếu dữ liệu.
