# Đặt hàng mobile: loại phiếu và thống kê

Cập nhật 13/10/2026 tại `/banle/mobile/orders/`.

- Bốn tab: Cọc mẫu (`stock`, phiếu Hàng sẵn), Hàng đặt (`ordering`), Thợ làm (`crafting`), Thống kê (`stats`). Phân loại bằng `deposit_operations.overlay` và `deposit_orders.order_kind`, giữ nguồn đặt/thợ qua sẵn sàng/hoàn thành như trang Đặt cọc.
- Dùng `deposit_workspace.read_snapshot/prepare/classify` cùng tiến độ MySQL/KK của desktop; không chỉ căn cứ trạng thái tiền cọc. Phiếu nguồn D cũ được chiếu Hủy. Có bộ lọc tìm phiếu/khách/SĐT/mã SP, Của tôi, tiến độ, lịch hẹn. Mã HĐ đầy đủ/ngắn dùng `bill_code_variants`. Lọc/đổi tab qua submit, không lọc khi gõ.
- Danh sách mỗi loại có phân trang 20 phiếu, ưu tiên công việc đang xử lý và quá hẹn. Popup chi tiết dùng cùng loại phiếu/tiến độ; chỉ đọc.
- Thống kê tiến độ đếm mỗi phiếu một lần và tách ba loại. Waiting/new gộp Phiếu mới, applied/delivered gộp Hoàn thành.
- Thống kê mã SP chỉ lấy phiếu đang xử lý, bỏ Hủy/Hoàn thành. Dùng `deposit_stock.prepare` đối chiếu T_PRODUCT/T_SECTION tại KK; nhóm theo GoldCode rồi section_name, không hiển thị SectionID. Mỗi ProductCode đếm duy nhất dù trùng phiếu; SL phiếu tổng đếm duy nhất, không cộng số phiếu các nhóm vì một phiếu có nhiều nhóm. Không đưa placeholder Khách đặt vào số mã SP.
- Phạm vi thống kê theo các bộ lọc đang chọn, trên toàn bộ kết quả. Tái sử dụng snapshot KK 30 giây; nút Lọc/làm mới ép đọc mới. Giữ giới hạn nguồn 20.000 phiếu/100.000 dòng, báo lỗi khi vượt hoặc nguồn lỗi, không báo số thiếu như kết quả thành công.
- Không thêm schema, ghi tiền, sửa trạng thái, hoặc lưu dữ liệu nghiệp vụ từ mobile trong thay đổi này. Chưa chạy test hoặc kiểm tra trên điện thoại thật.

## Điều chỉnh phạm vi danh sách và thống kê (13/10/2026)

- Ba tab danh sách bám tiến độ: Cọc mẫu = Sẵn sàng, Hàng đặt = Đang đặt, Thợ làm = Đang làm. Phiếu đặt/thợ chuyển sang Sẵn sàng sẽ xuất hiện ở Cọc mẫu; loại gốc vẫn giữ trong dữ liệu/popup. Danh sách không còn cho chọn tiến độ khác; server bỏ tham số tiến độ cũ để giữ đúng phạm vi.
- Thống kê chỉ nhận new/waiting, ordering, crafting và ready. Bảng phiếu có bốn dòng và tổng; bảng mã SP cũng dùng cùng tập phiếu. Không tính partial, shipping, unknown, Hủy hoặc Hoàn thành.
- Thống kê có thể lọc một trong bốn tiến độ. Đổi tab xóa bộ lọc tiến độ đang chọn để tránh giữ nhầm bộ lọc giữa các tab; số trên ba tab danh sách luôn theo tiến độ tương ứng và bộ lọc q/mine/due.
- Bảng nhóm vàng giữ GoldCode → section_name, số mã SP và số phiếu duy nhất. Theo bổ sung người dùng: các mã có trạng thái KK khác I hiện cảnh báo.

### Cảnh báo mã SP khác Status=I

Tái sử dụng status/status_name đã đọc trong `deposit_stock.prepare`, không thêm lượt đọc sản phẩm. Trong nhóm vàng, các mã O/Đã xuất, S/Đã bán, trạng thái khác hoặc không tìm thấy mã đều có cảnh báo. Nhóm có cảnh báo tự mở danh sách mã, đưa mã cảnh báo lên đầu và hiện mã trạng thái/tên trạng thái. Có tổng số mã cảnh báo ở đầu bảng. Mã cảnh báo vẫn được tính vào tổng mã SP/phiếu, không bị loại để làm số liệu giảm.

## Chi tiết phiếu Thợ làm (13/10/2026)

- Popup chi tiết chung cho ba tab bổ sung nội dung yêu cầu rich text đã qua `deposit_requirements.clean`, mô tả/ghi chú KK và ghi chú MySQL (kể cả ghi chú đang chờ đồng bộ) qua `deposit_editing.entries`, ghi chú xử lý/thợ làm và thỏa thuận báo giá.
- Lấy header và toàn bộ món qua `deposits.header/lines`: thông tin khách, địa chỉ, ngày giờ, ngày hẹn, mã/tên món, loại vàng, SL, ni, TL tổng/hột/vàng, tiền công và tạm tính. Đơn vị/quy đổi và tính tiền tái sử dụng `deposit_editor.price_context/calculate` như popup desktop; không dùng đơn vị suy đoán khi thiếu bảng vàng.
- Hiện đủ bốn ô ảnh mẫu/thành phẩm, ô chưa lưu có nhãn Chưa có hình. Chạm ảnh mở viewer toàn màn hình; trình duyệt không hỗ trợ dialog mở ảnh ở tab mới. Chỉ xem ảnh đã lưu, không gọi camera.
- Route GET `mobile_order_photo` dùng login và cùng quyền xem mobile_orders, ép target KK; desktop giữ quyền DAT_COC. `deposit_photos.photo_response` dùng chung BLOB/ảnh legacy, mỗi request chỉ đọc ảnh được yêu cầu, response private/no-store.
- Không thay đổi schema hoặc ghi dữ liệu nghiệp vụ. Chưa kiểm tra trên điện thoại thật.

## Phiếu cọc trong Tạo QR: áp dụng từ 16/10/2026 19:14:34 (UTC+7)

- Giữ nguyên `money_flow.source_bill_code=TrnID` của phiếu cọc để không thay đổi nội dung chuyển khoản/đối soát. Metadata mobile đối chiếu đúng source_id/TrnID tại target KK, kiểm tra bill_kind=deposit, chấp nhận reference bằng TrnID hoặc BillCode thực; bán hàng vẫn kiểm tra BillCode.
- `DEPOSIT_MOBILE_FROM` là mốc cố định trong mobile_projection.py. Refresh và enrich nền loại các flow cọc tạo trước mốc; refresh còn kiểm ngày/giờ lập nguồn để không phục hồi phiếu cũ được nhập vào cache muộn. Không chạy backfill/migration dữ liệu; không đổi cửa sổ danh sách 1 giờ hoặc phạm vi tìm mã HĐ bán hàng.
- Phiếu mới được chiếu giờ lập/nhân viên/khách vào metadata như trước. Lưu BillCode hiển thị riêng trong mobile metadata; thẻ phiếu dùng nhãn này, QR vẫn dùng reference cũ.
- Popup HĐ cọc đọc theo TrnID và xác nhận identity. Đọc tiền thối theo cùng quy tắc, còn khi lưu vẫn truyền BillCode thực vừa đọc cho writer vốn kiểm cả TrnID, BillCode, stamp. Không thay đổi trường được phép ghi hoặc xử lý TM/CK/QR.
- Không tạo phiếu hoặc chuyển khoản thử trên dữ liệu thật. Chỉ kiểm tra cú pháp và nạp lại dịch vụ.
