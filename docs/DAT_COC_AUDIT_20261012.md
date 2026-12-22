# ĐẶT-CỌC — triển khai và kiểm tra 12/10/2026

Quy tắc được duyệt: tiến độ Đơn mới → Đang đặt hàng / Thợ đang làm → Sẵn sàng → Hoàn thành → Hủy; tiền Chờ đối soát / Đã thu / Đã hoàn; áp dụng Chưa áp dụng / Đã áp dụng / Hủy áp dụng. Desktop, khoảng cách 2–5px.

## Kết quả
- Ba badge độc lập trong danh sách và popup. Hủy tiến độ không đồng nghĩa đã hoàn tiền. Đã hoàn chỉ dựa kết quả hoàn tiền đã xác minh.
- TM mặc định Đã thu khi phiếu đã thu; CK khai báo chờ đối soát đến khi khớp. CK hỗn hợp đã phân bổ bởi money_flow_in_v2 được công nhận, không đòi toàn bộ cọc là CK.
- Trạng thái PMV và các giá trị metadata legacy được giữ để tương thích; applied hiển thị tiến độ Hoàn thành và badge Đã áp dụng riêng. Danh sách chọn tiến độ mới không cho tự đánh dấu applied hoặc tạo thêm trạng thái Đang giao. Phiếu cũ vẫn đọc được.
- Gỡ áp dụng đã xác minh ghi application_status=cancelled, về Sẵn sàng; không tự đảo tiền. Cơ chế kiểm tra áp dụng phía server, token phiên bản, nhật ký và khóa tiền tiếp tục được giữ.
- Lập map giao dịch/liên kết/giữ hàng một lần; bỏ duyệt toàn bộ dữ liệu mỗi phiếu. Metadata chỉ query các ID có trong snapshot.
- Job process_deposit_work không gọi send_due OA cũ nữa. ZNS hàng đặt theo sổ zalo_messages và bộ gửi hiện hữu; không tự gửi bất kỳ tin nào trong lượt QA. Các endpoint hàng đợi cũ vẫn giữ để tương thích/tra cứu, không xóa dữ liệu cũ.

## Đo read-only
Snapshot mới KK: 244,1ms; chuẩn bị 506 phiếu: 4,5ms; overlay + phân loại: 29,1ms; cache snapshot: 14,1ms. Một mẫu đo server, không phải p95 hoặc thời gian trình duyệt; không có đo trước/sau cùng tải để tuyên bố phần trăm tăng tốc.

Đối chiếu: 0 detail mồ côi; 0 phiếu P/C có TienCoc khác CashPay+CardPay; 0 phiếu liên kết nhiều HĐ không xóa; 0 thao tác tiền queued/running/uncertain. Truy vấn NOLOCK là ảnh chụp tham khảo, kiểm tra ghi vẫn đọc lại chứng từ thật.

132 kiểm thử thuộc lifecycle/workspace/operations/editing/completion/application/bank/validation/gateway/storage đạt. Fixture được cập nhật theo dịch vụ nhân viên đang dùng, RequestFactory session, nguồn zalo_messages và nhãn Hủy mới. Logs: logs/deposit-lifecycle-tests.log.

## Phạm vi chưa xác minh
- Chưa đo p95 tải đồng thời hoặc tốc độ trình duyệt đăng nhập; chưa kiểm tra trực quan bằng screenshot phiên người dùng.
- Chưa thay toàn bộ snapshot bằng SQL phân trang: lọc ngày hẹn hiện có phần ở metadata MySQL nên đẩy lọc sang ngày PMV sẽ làm sai DS. 506 phiếu đang xử lý dưới 0,3 giây server cho mẫu đo.
- Không có transaction xuyên MSSQL/MySQL. Các đường tiền có evidence và phục hồi; CRUD metadata/ảnh cần tiếp tục thiết kế outbox bền cho lỗi commit giữa hai DB, chưa được triển khai trong lượt này. Không tự sửa chứng từ khi chưa xác minh nguồn.

## Quy trình vận hành
1. Lưu phiếu mới: kiểm khách/nhân viên/ngày hẹn/SP/cọc; xác nhận đã nhận TM hoặc khai báo CK.
2. Cập nhật tiến độ + ghi chú; thao tác này không tự thu hoặc hoàn tiền.
3. Đối soát CK theo mã phiếu, phân bổ TM/CK trong tổng cọc cố định; chạy lại không cộng trùng.
4. Áp dụng chỉ phiếu đủ điều kiện; đọc lại server, kiểm cùng khách, sản phẩm và liên kết. Nhiều phiếu trên một HĐ được hỗ trợ.
5. Gỡ/hủy HĐ: xác minh liên kết đã tháo, badge Hủy áp dụng; tiến độ Sẵn sàng.
6. Hủy đặt: bắt buộc ghi chú mới; nếu hoàn tiền, thao tác hoàn riêng và đọc lại kết quả trước badge Đã hoàn.
