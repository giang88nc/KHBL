# Nguồn tham khảo trên trang Bảng giá

Cập nhật 16/10/2026.

- Thẻ Vàng miếng SJC: Mua/Bán đúng dòng Vàng SJC 1L, 10L, 1KG, đơn vị đ/lượng, kèm thời điểm SJC công bố và nhãn phiên cũ.
- Đối chiếu vàng: Kim Hạnh 2 / Mi Hồng / SJC. Mi Hồng và SJC mỗi nguồn có Mua/Bán/Chênh lệch riêng; chênh lệch bằng bán KH2 trừ bán nguồn, cùng đ/chỉ. Mi Hồng 999 tiếp tục là mốc đối chiếu 9999. SJC 9999 lấy Nữ trang 99,99%, 610 lấy Nữ trang 61%; 980 để trống, không suy diễn từ Nữ trang 99%. BTMC không còn là nguồn đang tải.
- Ngoại tệ: một tab, hai cột Vietcombank và Eximbank trên desktop; xếp dọc trên điện thoại. Mỗi ngân hàng giữ cột giá, thời gian công bố, chu kỳ và trạng thái nguồn độc lập.
- Giá vàng biến động: TradingView OANDA:XAUUSD + Bid/Ask OANDA, quy đổi thuần Eximbank Bán CK ×37,5 ÷31,1034768 ×hàm lượng 0,9999/0,999. Hiển thị 1.000đ/lượng, không cộng h_t, không dùng nhầm đồng/troy oz làm đồng/lượng. Bảng tham khảo bên phải vẫn áp dụng h_t theo quy ước đã xác nhận. Chi tiết: [WORLD_GOLD_PRICE_ANALYSIS.md](WORLD_GOLD_PRICE_ANALYSIS.md).

## Giá SJC

Trang nguồn https://sjc.com.vn/gia-vang-online. JavaScript công khai goldprice.js?v=3.0.1 dùng POST chỉ đọc https://sjc.com.vn/GoldPrice/Services/PriceService.ashx với method=GetCurrentGoldPricesByBranch, BranchId rỗng (trang mặc định). Phản hồi success/latestDate/data, chọn BranchName=Hồ Chí Minh và đúng tên sản phẩm. Dùng chuỗi Buy/Sell đã làm tròn giống trang nguồn, không lấy BuyValue/SellValue chưa làm tròn (đặc biệt nữ trang 61%). Giữ buy_luong/sell_luong cho thẻ, chia đúng 10 cho bảng đ/chỉ. Kiểm tra success, thời điểm không tương lai, mua≤bán, số hợp lệ và dòng trùng mâu thuẫn. Không tự thay vàng miếng nhỏ/nhẫn hoặc chi nhánh khác.

Cache thị trường 120 giây; namespace v3-sjc tách khỏi danh sách BTMC cũ. Mất kết nối giữ phiên tốt gần nhất tối đa 24 giờ và gắn nhãn lỗi; số liệu công bố cũ quá 60 phút có nhãn phiên cũ. Hiệu ứng giá tăng/giảm dựa trên giá nhận trước đó; dấu chênh lệch thể hiện riêng quan hệ bán KH2 so với từng nguồn. Đây là dịch vụ website công khai được quan sát, không phải cam kết API có SLA.

## Lấy ngoại tệ

Endpoint nội bộ: GET `/banle/bang-gia/fx-data/` và `/banle/bang-gia/exim-data/`, cùng yêu cầu quyền XEM danh mục BANG_GIA.

XML ghi rõ tối đa 1 request mỗi 5 phút. Máy chủ dùng FileBasedCache trong `runtime/fx-cache` và khóa file giữa các worker, cache kết quả/lỗi 300 giây. Nút tải lại chỉ kiểm tra phiên cache, không vượt giới hạn nguồn. `PRICE_FX_CACHE_DIR` có thể đổi vị trí cache trong settings. Nhiều máy chủ độc lập cần thay cache/lock bằng cơ chế dùng chung trước khi triển khai.

Tab Ngoại tệ tải cả hai ngân hàng khi mở: Vietcombank kiểm tra mỗi 5 phút, Eximbank mỗi 2 phút, khi trang đang hiện. Các nút tải lại và cảnh báo giữ độc lập trong từng cột. Khi lỗi giữ phiên gần nhất tối đa 24 giờ, luôn đánh dấu mất kết nối. Thời điểm công bố cách hiện tại hơn 24 giờ có cảnh báo phiên cũ dù mới lấy dữ liệu thành công. Phân biệt thời điểm công bố, lần đọc nguồn thành công và lần kiểm tra webapp.

Các nguồn thị trường chỉ đọc; không tham gia LƯU TẤT CẢ, LƯU từng loại, đồng bộ KK/Report.

## Nguồn chính thức

- https://www.vietcombank.com.vn/vi-VN/KHCN/Cong-cu-Tien-ich/Ty-gia
- https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx?b=10
- https://www.tradingview.com/widget-docs/widgets/charts/mini-chart/
- https://www.tradingview.com/widget-docs/faq/data/
- https://www.taiem.com.vn/

## Kiểm tra

`manage.py test tests.test_prices tests.test_price_market tests.test_price_fx --settings=config.settings.test_price_save --noinput`

Kiểm thử dùng SQLite riêng và mock nguồn; không ghi MySQL/MSSQL thật. Các trường hợp FX bao gồm số lẻ, thiếu giá, ngày tương lai, XML sai, phản hồi quá lớn, cache giữa instance, lỗi kết nối, lock bận và quyền GET. Giao diện đã kiểm tra ở 1440×900, 1366×768 và 390×844 với dữ liệu công khai thật và mô phỏng mất mạng/phiên cũ.
