# Thẻ phiếu mobile Online / Cưới / Khách gửi

Cập nhật 12/10/2026.

- Ba tab dùng chung `templates/pos/_mobile_online_card.html`; giữ cách hiển thị gọn của Khách gửi.
- Cập nhật thông tin và Xem nằm ở đầu thẻ Online/Cưới. Xem dùng popup Thông tin phiếu, món hàng và cập nhật địa chỉ theo quyền/điều kiện hiện có.
- Phiếu có Khách gửi hoặc đã giao hiển thị thêm nút Xác nhận, ngày gửi, số ngày, người/thời điểm xác nhận và icon ảnh chứng từ ở cả ba tab. Nút xác nhận phiếu đã giao bị khóa cho nhân viên không được cập nhật ngược.
- Tab Cưới giữ ngày cưới, ghi chú và trạng thái hình. Hình cưới nằm tại dòng thông tin cưới, chỉ hiện khi có ngày cưới đã qua và đã xác nhận chưa xin hình.
- Online/Cưới tiếp tục có bộ lọc thời gian/kênh/hình cưới/khu vực hiện có; thêm nút đổi Mới nhất/Cũ nhất. Quét mã chỉ điền input; nút Lọc mới tìm.
- Tất cả tab phân trang 100 phiếu; danh sách không tải BLOB ảnh. Popup ảnh tải khi được mở.
- Form chỉ gửi một `tab`; query thống kê/phân trang chỉ giữ bộ lọc của tab đang xem. Sau lưu, sự kiện `money-flow-reconciled` tải lại tab và bộ lọc hiện tại.
- Không thay đổi schema hoặc luồng UPSERT. Biên dịch cú pháp Python và template thành công; chưa chạy bộ test hoặc thao tác trên điện thoại thật trong lần cập nhật này.

## Xuất Excel thống kê

- Popup ∑ của cả ba tab có icon Excel: Tải về máy hoặc Chia sẻ.
- Route GET `stats/export.xlsx` yêu cầu đăng nhập và quyền xem CHUYEN_KHOAN như popup. Chỉ đọc dữ liệu thống kê MySQL, lấy toàn bộ kết quả theo bộ lọc, không giới hạn bởi phân trang.
- File có 5 sheet: Tổng quan, Loại vàng, Nhóm hàng, Khu vực - địa chỉ, Social; lưu số tiền/số lượng/trọng lượng dạng số, tách TL chỉ và g, kèm bộ lọc và thời điểm xuất.
- Chia sẻ trực tiếp dùng Web Share API khi HTTPS và `canShare({files})` chấp nhận XLSX. File được chuẩn bị sau khi mở icon; nút Chia sẻ gọi API trong lần chạm tiếp theo. Người dùng tự chọn Zalo trong menu hệ điều hành. HTTP hoặc trình duyệt không chia sẻ file: tải file rồi chia sẻ từ Tệp/Downloads.
- File chỉ giữ trong bộ nhớ tạo response và trong popup; không lưu ảnh/file lên SQL hoặc mở liên kết public. Response private/no-store. Tên/địa chỉ/từ khóa được ghi kiểu text để không trở thành công thức Excel.

## Mở phạm vi lọc MySQL (16/10/2026)

- Nguyên nhân cảnh báo d1/d2: input HTML đặt min=2026-10-01 và max=hôm nay; server còn chặn ngày trước 01/10/2026 và buộc cùng một tháng. Bỏ các chặn này ở bộ đọc và form. Chỉ yêu cầu ngày đúng định dạng và d1 <= d2; mặc định vẫn từ đầu tháng đến hôm nay.
- Base query của danh sách/∑/Excel không còn trn_date >= START_DATE. Online/Cưới lọc bất kỳ khoảng ngày hợp lệ, kể cả qua tháng/năm, theo dữ liệu đã có trong mobile_order_metadata. START_DATE của cơ chế nhập nguồn giữ nguyên; không nhập bù, không gọi KK/HIST khi lọc.
- Khách gửi bỏ cả cận 01/10/2026, cận tối đa 2 năm và cận đến hôm nay. Bỏ qua d1/d2/region cũ trên URL; giữ trạng thái Đang gửi (mặc định), Đã giao hoặc Tất cả. Tất cả gồm cả lịch sử giao nhận pickup_confirmed; số trên tab chỉ đếm Đang gửi ở mọi thời gian.
- ∑ dùng cùng tập phiếu MySQL với danh sách, không giới hạn theo phân trang. Nhãn ngày của file Excel Khách gửi lấy min/max thực tế của kết quả thay vì khoảng 2 năm giả định. Vẫn phân trang 100 phiếu, loại các phiếu nguồn đã xóa/hủy và chỉ tải ảnh chứng từ khi mở ảnh.
- Kiểm tra cú pháp Python/template; không chạy bộ test hoặc tạo/sửa dữ liệu đơn để thử.

## Mặc định hôm nay và chỉ phiếu đang gửi (16/10/2026)

- Online/Cưới mở lần đầu không có tham số ngày: d1=d2=hôm nay. Nếu người dùng đã chọn khoảng ngày, giữ đúng d1/d2 được gửi, vẫn cho phép qua tháng/năm và trước 01/10/2026.
- Khách gửi luôn lọc customer_hold=True và pickup_confirmed=False trên mọi thời gian MySQL. Thay bộ chọn Tất cả/Đã giao bằng nhãn Đang gửi; tham số hold_state=all hoặc delivered trên liên kết cũ cũng không lấy lại phiếu đã giao.
- Phạm vi dùng chung cho thẻ, số đếm, popup ∑ và Excel. Khi xác nhận đã giao thành công, cơ chế tải lại danh sách hiện có sẽ loại phiếu và tính lại tổng; dữ liệu/lịch sử giao nhận vẫn được giữ trong MySQL.
- Giữ phân trang 100 phiếu và các quyền cập nhật giao nhận hiện có. Kiểm tra cú pháp; không tạo hoặc đổi trạng thái phiếu thật để thử.

## Lọc tháng trong popup Thống kê (16/10/2026)

- Header popup có nút tháng trước, input month, nút tháng sau đặt ngay trước icon Excel. Mở lần đầu mặc định tháng hiện tại; đổi input hoặc bấm mũi tên sẽ tải lại riêng popup bằng HTMX, xử lý qua năm và tháng nhuận.
- `_stats_context` và Excel dùng cùng month=YYYY-MM, suy ra từ ngày đầu đến ngày cuối tháng theo trn_date. Giữ tab, kênh social/trạng thái hình cưới, khu vực và từ khóa. Bỏ ngày d1/d2 của danh sách khi tính tháng thống kê.
- Với Khách gửi, chỉ popup thống kê/Excel áp tháng cho phiếu đang gửi (customer_hold=True, pickup_confirmed=False); danh sách chính vẫn mọi thời gian. Không tải KK/HIST hoặc chỉ lấy một trang để tính thống kê.
- Link Excel chứa month và toàn bộ bộ lọc đã chuẩn hóa; file nhận đúng period_start/period_end, số liệu và tên tab đang xem. Khi đổi tháng, tạm khóa Excel/ẩn file cũ, thay toàn bộ popup rồi tạo lại file theo link mới. Giữ khả năng tải hoặc chia sẻ đã có.
- MobileSessionMiddleware cho phép route mobile_online_stats_excel như route thống kê; endpoint vẫn kiểm đăng nhập và quyền xem CHUYEN_KHOAN.
- Kiểm tra cú pháp Python/template/JS; không chạy bộ test hoặc tạo dữ liệu đơn để thử.
