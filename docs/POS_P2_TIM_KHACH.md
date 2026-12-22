# Màn bán hàng · Tra cứu khách trên GIANG

Áp dụng riêng cho gợi ý nhập tay ở `/banle/ban-hang/` với đích KK. Migration `pos.0072_customer_search` chỉ tạo `customer_search` và `customer_search_state` trong MySQL KHBL. Không thêm cột hay chỉ mục vào PMV.

## Cách hoạt động

- Tác vụ nền kiểm tra KK mỗi 20 giây. Khi tín hiệu thay đổi hoặc đủ 15 phút, tác vụ đọc lại danh mục theo lô 500, so dấu vân tay từng dòng rồi chỉ ghi phần khác biệt. Không dùng ngày giao dịch để phát hiện chỉnh sửa. Tác vụ chỉ xuất bản sau khi kiểm số dòng và tín hiệu KK trước và sau. Lỗi giữa chừng sẽ rollback toàn bộ lượt cập nhật trên GIANG.
- Chỉ mục loại khách vãng lai. Ba cột số đã chuẩn hóa có chỉ mục riêng. Trường `terms` chứa sáu trường tìm gần đúng gốc của khách đang dùng, gồm ba số điện thoại, giấy tờ, tên và mã. Phân quyền và bảo vệ bản sao lưu tương ứng với dữ liệu khách hàng. Không lưu ảnh, địa chỉ, điểm, nội dung QR hay hóa đơn ở hai bảng này.
- Chỉ dùng GIANG để giới hạn danh sách CustID. KK lọc lại điều kiện, sắp xếp và trả thông tin hiển thị. QR, CMND/CCCD đầy đủ, số điện thoại trùng nhiều hồ sơ, đồng hạng ngày và tên, ký tự đặc biệt hoặc kết quả không chắc chắn dùng truy vấn P1. Gõ tên vẫn theo quy tắc dấu của KK.
- Tín hiệu DMV của SQL Server là dấu hiệu thay đổi, không phải nhật ký đầy đủ của từng khách. Nếu có thay đổi, có giao dịch ghi đang mở, lỗi chỉ mục hoặc quá 90 giây chưa kiểm tra nguồn, ứng dụng đọc trực tiếp KK. KK mất kết nối thì không dùng bản sao để xác nhận hồ sơ hay ghi phiếu.
- Khi chọn, đọc lại khách theo CustID trên PMV. Nếu hồ sơ ngừng dùng hoặc SĐT gợi ý đã thay đổi, yêu cầu chọn lại và giữ phiếu cũ. Vẫn cho phép nhập riêng SĐT trên phiếu.
- Giao diện chỉ tái sử dụng mẫu đã biên dịch khi nội dung tệp còn khớp. Không lưu HTML, dữ liệu khách, CSRF hoặc trạng thái thanh toán trong cache dùng chung. Danh sách tài khoản nhận được đọc một lần trong yêu cầu cần hiện ô chọn.

## Kiểm tra và xử lý sự cố

Xem tác vụ `Chỉ mục tìm khách KK trên GIANG` ở `logs/scheduler.log` và cảnh báo trong `logs/server.log`. Kiểm tra bằng câu lệnh chỉ đọc trên MySQL KHBL.

```sql
SELECT source, row_count, synced_at, checked_at,
       TIMESTAMPDIFF(SECOND, checked_at, NOW()) AS check_age_seconds,
       (SELECT COUNT(*) FROM customer_search) AS indexed_rows
FROM customer_search_state WHERE source='kk';
```

`synced_at` là lần so lại toàn bộ danh mục. `checked_at` là lần xác nhận nguồn gần nhất đã ghi nhận, thông thường cập nhật cách khoảng 40 giây. Nếu cần tạm bỏ chỉ mục, đặt `POS_CUSTOMER_SEARCH=False` trong cấu hình KHBL và nạp lại bằng `RESET_KHBL.bat` lúc quầy rảnh. Cờ này tắt cả đọc chỉ mục và job đồng bộ. Không cần xóa bảng hay sửa PMV. Đặt lại True để bật.

## Đo ngày 22/12/2026

So trước P2 với sau khi nạp P2, cùng 16 mẫu × 2 lượt bằng Django RequestFactory trên GIANG với dữ liệu KK trực tiếp. Đơn vị ms, trung vị tính cả dựng HTML và các lượt quay về P1, chưa bao gồm thời gian gõ, mạng từ quầy và hiển thị trên trình duyệt.

| Thao tác | P1 | P2 |
|---|---:|---:|
| Toàn bộ 32 lần gợi ý khách | 96,94 | 44,74 |
| Gõ 1, 3, 4, 6 hoặc 8 chữ số | 159,57 | 43,16 |
| SĐT chính, phụ, có dấu cách hoặc không thấy | 68,34 | 15,14 |
| Tên có dấu trong bộ mẫu | 212,48 | 59,39 |
| Mã khách trong bộ mẫu | 199,35 | 55,92 |
| CMND, CCCD và QR, đọc KK trực tiếp | 33,03 | 47,55 |
| Lọc nhân viên qua máy chủ, 3 mẫu × 2 | 2,23 | 0,78 |

Đo riêng 29 truy vấn số lấy từ lượt tìm thực tế trên LAN sau P1. Chạy lại trên máy chủ, xen kẽ bật và tắt chỉ mục trên cùng mã P2. Cả 29 phản hồi HTML khớp. Trung vị giảm từ 143,2 xuống 31,1 ms, P95 từ 196,8 xuống 68,2 ms. Đây là phép đo trên GIANG, chưa gồm độ trễ trình duyệt tại quầy.

Nhóm giấy tờ đi thẳng KK cho kết quả chậm hơn trong hai lượt đo chính. Kiểm tra bổ sung 18 cặp xen kẽ cách dựng gợi ý cũ và mới, trung vị lần lượt 48,0 và 53,6 ms. Không kết luận nhóm này đã nhanh hơn.

Khi chạy hai truy vấn cùng lúc, 36/36 kết quả khớp. Trung vị số ngắn 147,65 → 65,60 ms, số đầy đủ 66,10 → 20,20 ms. Hai lượt số ngắn P2 vượt 150 ms. Đo riêng phần dựng mảnh giao diện sau quét trên giỏ giả, loại giao dịch thật, 50 lần sau làm nóng cho kết quả 4,86 → 1,43 ms. Không suy ra thời gian toàn bộ quét hay thanh toán từ số liệu này.

Đối chiếu thêm 76 truy vấn P1 và P2 cạnh nhau, so thứ tự, từng SĐT gợi ý, thông tin hiển thị và quyết định tự chọn QR. Tất cả khớp. Tại thời điểm kiểm tra, 69.575 dòng chỉ mục đều khớp KK sau khi loại khách vãng lai. Giữ nguyên bộ đệm InnoDB 256 MiB của máy chủ dùng chung, giới hạn dữ liệu sao chép và đọc theo lô. Không chạy giao dịch thử trên quầy.
