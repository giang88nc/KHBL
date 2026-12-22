# Bảng giá tham khảo — biến động trong ngày và luồng giá mỗi giây

Cập nhật 16/10/2026. Phần giá chốt theo ba khung giờ đã đổi thành BIẾN ĐỘNG TRONG NGÀY; nhãn GIÁ CHỐT mới cạnh Eximbank chỉ giá đóng cửa phiên trước của nguồn XAU. Dừng job chốt ba khung giờ; giữ nguyên bảng mẫu/chốt cũ để bảo toàn lịch sử.



## CHỐT giờ đổi sang giá trong nước có hệ số tại lúc chốt (16/10/2026)

Dòng CHỐT lưu giá 9999 trong nước theo Ask ×USD bán Eximbank ×37,5 ÷31,1034768 ×(1+h_t), với h_t=0,02 ×(1−chp) dùng trực tiếp trị số nguồn theo quy ước đã xác nhận. Hệ số lấy tự động từ quote đang chốt, không lấy trạng thái input của trình duyệt. Thiếu chp hợp lệ thì không ghi hệ số 0,02 dự phòng thành một phiên đã chốt.

Mỗi mốc lưu cố định cả USD, FX, VNĐ trong nước và JSON: chp/h_t, base_coefficient, coefficient_policy, base_vnd_luong quy đổi thuần, last/previous_close/ch và các đồng hồ nguồn. Các tick/FX/hệ số nhập sau đó không sửa phiên đã lưu. conversion_policy=domestic-9999-chp:v2; cache trạng thái giờ được tách phiên bản. Không cần thay schema JSON đang có.

Bản ghi 18:00 ngày 16/10/2026 cũ có Ask 4174,310 và FX 26.060 nhưng không lưu chp/h_t. Người dùng xác nhận bỏ qua tính lại mốc cũ, áp dụng đúng từ phiên tiếp theo. Giữ nguyên dữ liệu 18:00 và đánh dấu rõ “thuần” trên dòng giá; tooltip giải thích thiếu hệ số lịch sử. Không dùng hệ số hiện tại tính ngược. Các phiên mới hiển thị giá trong nước đ/lượng; tooltip chỉ rõ chp/h_t đã chốt. Chênh USD vẫn so giữa hai mốc; chênh VNĐ chỉ so khi hai phiên cùng loại/cùng chính sách hệ số để không gọi phần đổi công thức là biến động thị trường. Quy đổi thuần Previous close và tab Giá vàng biến động không thay đổi.

## Tab Giá vàng biến động: quy đổi thuần theo lượng (16/10/2026)

Chart vẫn OANDA:XAUUSD. API thêm pure_rows cho 9999/999: Bid/Ask ×USD bán Eximbank ×37,5 ÷31,1034768 ×hàm lượng (0,9999 / 0,999), giữ Decimal tới bước làm tròn cuối; hiển thị x1.000đ/lượng. Pure_rows độc lập hoàn toàn với h_t và chế độ auto/manual của thẻ tham khảo. API spot cũ (VNĐ/troy oz) được giữ để tương thích nhưng không còn làm dòng giá hiển thị ở tab này. Đơn vị/formula/caption/tooltip cập nhật đồng nhất, vẫn giữ cảnh báo dữ liệu cũ và tự nối lại nguồn.

Thẻ tham khảo nổi được giới hạn trong vùng niêm yết, vẫn sát cạnh phải khi xem bảng giá; khi cuộn vùng .khbl-page xuống thị trường, đáy thẻ dừng trước footer.price-bottom để không che các cột SJC, ngoại tệ hoặc bảng quy đổi. Mobile giữ thẻ trong luồng trang. Phiên kiểm thử tổng sau tích hợp SJC/pure_rows: 175 ca đạt; đã đối chiếu dữ liệu thật SJC, hai ngân hàng và pure_rows với tính toán từ Bid/Ask, kiểm tra desktop/mobile và biểu đồ tải thành công.

## Dòng CHỐT mỗi giờ trong phần thông tin tỷ giá (16/10/2026)

Thêm một dòng ngay dưới USD/TG đóng cửa phiên trước: CHỐT {HH:00} · TG {Ask USD/oz} ⇌ {VNĐ/lượng}. Giá USD hiển thị 3 số lẻ đồng nhất với OANDA, VNĐ làm tròn 1.000đ/lượng nhưng hiển thị đầy đủ đồng (đ/L), như dòng quy đổi Previous close. Đây là phép quy đổi thuần Ask ×tỷ giá USD bán Eximbank ×37,5 ÷31,1034768, không cộng h_t. Tooltip ghi rõ ngày/mốc giờ, thời điểm thực nhận Ask, thời điểm lưu, tỷ giá và phương pháp quy đổi.

GoldReferenceHourlyFixing / MySQL gold_reference_hourly_fixings (migration pos.0068) lưu riêng slot_at duy nhất, quote_at, recorded_at, USD Ask, tỷ giá, VNĐ chưa làm tròn và nguồn gốc JSON. Collector gold-intraday kiểm tra mỗi giây, không phụ thuộc trang đang mở. Mỗi giờ theo Asia/Ho_Chi_Minh, lấy tick hợp lệ đầu tiên trong phút HH:00:00–HH:00:59; quote phải thực nhận từ sau mốc và không cũ quá 30 giây, chart clock còn hợp lệ, FX dùng được, thị trường chưa đóng. Không dùng quote trước mốc dù mới vài giây, không ghi bù giá đến muộn, không ghi đè một mốc đã chốt. Khóa duy nhất ở DB chống ghi trùng giữa tiến trình; cache chỉ giảm truy vấn, không thay thế lưu bền.

API world-data.hourly chỉ đọc hai mốc đã lưu gần nhất, trả chênh USD và VNĐ độc lập. So với mốc trước: ↑ xanh / ↓ đỏ / → trung tính; tooltip chỉ rõ thời điểm mốc so sánh khi có khoảng giờ thiếu. Giá giữ cố định trong giờ; mốc mới có hiệu ứng xác nhận và chuyển số nhẹ, tôn trọng reduced-motion. Mốc đầu không bịa chênh lệch. Chưa có bản ghi thì hiện CHỐT {giờ kế tiếp} · Chờ mốc giờ; vào phút đầu giờ hiện Đang chờ giá. Nếu đã có mốc nhưng thiếu giờ hiện tại, giữ mốc thật gần nhất và đánh dấu trong tooltip. Không tính lại hay xóa lịch sử cũ, không ghi gold_prices hoặc KK.

Kiểm chứng: 170 kiểm thử đạt (gồm 13 ca chốt giờ: biên thời gian, UTC/VN qua nửa đêm, nguồn cũ/tương lai/đóng phiên, không ghi đè, thu nền, API độc lập h_t và hướng USD/VNĐ khác nhau). UI dữ liệu mẫu được kiểm tra ở 1440px (thẻ rộng 270px) và 390px, không tràn dòng; ảnh hourly-ui-qa-* được đánh dấu dữ liệu mẫu, không phải lịch sử thật.

## Hiện hành: dùng trực tiếp trị số chp nguồn (16/10/2026)

Theo quy ước mới nhất đã xác nhận, nguồn hiển thị +0,32% thì đầu vào công thức là chp=0,32 (giữ nguyên trị số nguồn), không đổi thành 0,0032. h_t=0,02 ×(1−chp); do đó +0,32 → 0,013600, −0,32 → 0,026400, 0 → 0,020000. Đây là quy ước hệ số của bảng tham khảo. Giá 9999 mua/bán = Bid/Ask ×tỷ giá USD bán Eximbank ×37,5 ÷31,1034768 ×(1+h_t). Vàng 999 giữ tỷ lệ hàm lượng trên giá 9999 chưa làm tròn.

Loại bỏ bước Decimal.scaleb(-2) khỏi thuật toán. Chp nguồn/nhãn % không bị sửa; h_t hiển thị trong input, tính giá trên web và bộ ghi MIN/MAX nền dùng cùng quy ước. Giữ các kiểm tra nguồn/tỷ giá và giới hạn hệ số hiện có. Policy mới chp-direct-base-0.02:v2 được lưu tại cực trị; thay namespace cache bảng/last-good để không dùng kết quả cũ. Mẫu lịch sử đã ghi không được tính lại hoặc xóa. Các phần chuẩn hóa chp/100 dưới đây mô tả cách cũ đã được thay thế bởi mục này.

## Lịch sử: chuẩn hóa phần trăm khi tính h_t (16/10/2026)

Công thức hiển thị và áp dụng: h_t = 0,02 × (1 − chp), trong đó chp ở dạng tỷ lệ: +0,32% = +0,0032, nên h_t = 0,019936. Feed OANDA trả chp dưới dạng số điểm phần trăm (0.32); máy chủ chuyển đúng một lần sang tỷ lệ bằng Decimal.scaleb(-2), rồi mới đưa vào công thức. Giữ nguyên chp nguồn để hiển thị +0,32% và đối chiếu; không dùng trực tiếp 0,32 làm tỷ lệ và không chia tỷ lệ thêm lần nữa. Cách viết này tương đương toán học với chp_nguồn/100 trước đó, không làm thay đổi kết quả cho cùng một bộ dữ liệu. USD vẫn dùng giá bán Eximbank, Bid/Ask và h_t cùng cập nhật theo nguồn, không cố định chp ở +0,32%.

## Lịch sử: đổi về Eximbank Bán CK, giữ hệ số chp cũ (16/10/2026)

Theo điều chỉnh mới nhất, giữ h_t = 0,02 × (1 − chp/100), nhưng đổi tỷ giá quy đổi từ mua tiền mặt sang USD bán chuyển khoản Eximbank (TTSELLRT), hiện 26.060 VNĐ/USD. Tỷ giá vẫn lấy phiên Hội sở mới nhất, không hardcode 26.060 và không fallback sang mua USD. 9999 = Bid/Ask × tỷ giá bán USD ×37,5 ÷31,1034768 ×(1+h_t); 999 giữ tỷ lệ hàm lượng 0,999/0,9999 trên giá chưa làm tròn. Hiển thị x1.000đ/lượng.

UI, quy đổi Previous close, hai chênh lệch, hệ số thực và bộ ghi nền dùng chung tỷ giá bán mới; h_t trong input và cơ chế bật/tắt tự động không đổi. Tách cache bảng/tỷ giá/last-good khỏi lần dùng giá mua trước đó để tránh lấy lại kết quả cũ. Mẫu lịch sử cũ giữ nguyên; mẫu mới tiếp tục lưu tỷ giá, trường TTSELLRT, chp và chính sách hệ số tại MIN/MAX. Phần mua tiền mặt dưới đây ghi lại chính sách đã thay thế.

## Lịch sử: Eximbank mua tiền mặt và hệ số chp (16/10/2026)

Thay chính sách EMA trước đây bằng h cố định 0,02 và h_t = 0,02 × (1 − chp/100). chp là số điểm phần trăm OANDA cung cấp (12 là +12%, −21 là −21%), không lấy ch USD hoặc tự suy ra từ Bid/Ask. Ví dụ +12% → 0,017600; −21% → 0,024200; −0,43% → 0,020086. Hệ số áp dụng làm tròn 6 số lẻ, hiển thị trực tiếp trong input và dùng chung cho web lẫn collector nền; không cần đợi chuỗi EMA hay áp giới hạn EMA 1–3% cũ. Auto luôn dùng h gốc 0,02; bỏ chọn auto vẫn trở về 0,02 và cho nhập thủ công. Nếu thiếu chp hợp lệ, báo rõ tạm dùng hệ số gốc; nguồn giá/tỷ giá cũ vẫn dừng quy đổi như trước.

Tỷ giá chọn CSHBUYRT của đúng USD (50-100), Eximbank Hội sở, phiên công bố mới nhất. Đối chiếu API chính thức phiên 27 ngày 16/10/2026: mua tiền mặt 25.670, mua CK 25.700, bán 26.060 VNĐ/USD. 25.670 là giá nguồn tại lúc kiểm tra, không hardcode; không chọn USD mệnh giá nhỏ, không lấy trung bình hoặc tự fallback sang mua CK/bán. Tab ngoại tệ giữ nguyên mọi dòng/cột của ngân hàng.

x_mua/bán = OANDA Bid/Ask × tỷ giá mua USD × 37,5 ÷ 31,1034768 (VNĐ/lượng). 9999 = x × (1+h_t); 999 = giá 9999 chưa làm tròn × 0,999/0,9999. Chỉ làm tròn kết quả cuối, hiển thị x1.000đ/lượng. Quy đổi thuần Previous close và hệ số thực cũng dùng cùng tỷ giá mua mới, không cộng h_t vào mẫu số hệ số thực.

Đổi namespace cache tỷ giá và bảng đã tính để không dùng lại tỷ giá bán/EMA cũ. Mẫu nền mới lưu chp, coefficient_policy và fx_basis/fx_field/fx_variant trong JSON cực trị; lịch sử/cực trị/trung bình đã ghi không bị tính lại hay xóa. Ngày đổi chính sách có thể gồm các mẫu từ cả hai cách tính. Các phần EMA/Bán CK phía dưới là lịch sử triển khai đã được thay thế bởi mục này. Không ghi hay đồng bộ giá giao dịch gold_prices/KK từ bảng tham khảo.

## Nguồn hiện hành: OANDA:XAUUSD qua TradingView (16/10/2026)

Theo yêu cầu chuyển nguồn chính và bỏ Kitco, bộ thu chỉ còn price_oanda.py; gỡ adapter Kitco và không có fallback sang nguồn khác. Chart TradingView nhỏ/lớn cùng OANDA:XAUUSD. Cache quote, last-good, board và chuỗi EMA có namespace xau:oanda riêng, không lấy lại cache Kitco hoặc Swissquote. Lịch sử MySQL đã ghi trước đó vẫn giữ nguyên nguồn gốc, mẫu mới cộng source_counts OANDA; không cần migration mới.

Nguồn website ẩn danh đã kiểm tra: wss://data.tradingview.com/socket.io/websocket?from=symbols/OANDA-XAUUSD/, origin TradingView. Không tài khoản/token/cookie. Giữ một WebSocket ở collector nền, đăng ký quote session với Bid/Ask, lp/lp_time, prev_close_price, open_price/high_price/low_price, ch/chp, current_session, update_mode và currency_code. Ghép các qsd delta vào state; phản hồi heartbeat; frame bị chia/gộp được giải mã theo độ dài. Giá và thông tin phiên giữ đúng nguồn, không tự tái tạo High/Low bằng các tick đã thu.

Previous close lấy trực tiếp prev_close_price; ch/chp giữ nguyên, đối chiếu ch = lp - prev_close_price (dung sai 0,005 USD) và chp = ch / prev_close_price *100 (dung sai 0,011 điểm phần trăm do nguồn làm tròn). Không áp dụng công thức Bid-ch cho OANDA. API quote trả previous_close/open/high/low/last/ch/chp/change_basis=last. Không nhận feed delayed, sai currency, số không hữu hạn, spread/range sai, timestamp tương lai hoặc lp_time lùi. Các trường phiên cập nhật riêng có thể lệch tạm thời lúc rollover: chờ state đồng nhất và giữ snapshot tốt trước đó, không xuất số ghép sai.

Bid/Ask không có timestamp sàn riêng trong luồng quan sát. published_at/bid_ask_observed_at là thời điểm thực nhận delta Bid/Ask, timestamp_basis=bid_ask_observed. chart_at giữ lp_time chính nguồn. Heartbeat, đọc cache hoặc gói chỉ thay lp không đổi giờ Bid/Ask. Kiểm tra cả hai đồng hồ không quá 30 giây trước khi quy đổi/ghi thống kê; giá source cũ không được làm mới bằng thời gian poll. JSON basis tại MIN/MAX lưu thêm timestamp_basis/chart_at để đối chiếu. UI phân biệt ĐÓNG PHIÊN khi current_session báo closed/out_of_session; tuổi giá và lỗi nguồn vẫn hiển thị rõ. Sau 45 giây thiếu frame hoặc thiếu snapshot hợp lệ trong phiên mở, đóng socket để nối lại với backoff sẵn có. Không reset socket đang đóng phiên nếu heartbeat còn hoạt động.

UI thu gọn: tỷ giá/đóng cửa một dòng; ba ô MỞ/THẤP/CAO; Bid/Ask và ch/chp theo giá chart; 9999/999; MIN/MAX/trung bình; hệ số xu hướng; hệ số thực; hai chênh lệch. Chuyển ghi chú công thức, thời điểm tỷ giá/KH2 và thông tin thuật toán vào tooltip, ẩn ghi chú trạng thái bình thường; lỗi nhập và cảnh báo giá cũ vẫn hiện. Lịch sử, bộ lọc, đơn vị x1.000đ/lượng và công thức đã duyệt giữ nguyên.

Giao thức này là luồng website, không phải API dữ liệu có SLA/cam kết hỗ trợ; bộ thu kiểm tra hợp đồng dữ liệu và dùng last-good cùng cảnh báo thay vì phát giá giả khi nguồn thay đổi. Các phần mô tả Swissquote/Kitco bên dưới là lịch sử triển khai.


## Lịch sử chuyển nguồn Kitco trước OANDA (16/10/2026)

Theo lựa chọn chuyển toàn bộ dòng USD sang một nguồn đủ dữ liệu, Kitco AU/USD spot thay Swissquote AT/standard cho Bid/Ask, quy đổi tham khảo, hệ số xu hướng, hệ số thực và mẫu thống kê nền. Biểu đồ TradingView vẫn ghi rõ SWISSQUOTE:XAUUSD, là một biểu đồ đối chiếu riêng; không lấy giá/ch/chp của chart trộn vào dòng USD Kitco. Các phần Swissquote phía dưới mô tả lịch sử triển khai trước lần chuyển nguồn này.

Nguồn chính thức: https://www.kitco.com/charts/gold. Luồng WebSocket công khai của website là wss://zeus-ws.kitco.com/ws/v1, sau bước nhận cookie truy cập ẩn danh qua zeus-auth.kitco.com/v1/anon/ws-token. Không dùng tài khoản khách, không lưu/log cookie hay token. Subscription một AU/USD, protocol v1, các trường theo thứ tự chữ cái: [timestamp giây, ask, bid, change, change_pct, prev_close]. Dùng websocket-client 1.9.0, một kết nối giữ lâu trong thread collector; không mở kết nối theo từng trình duyệt. Đây là giao thức website quan sát được, không phải API có cam kết SLA; kiểm tra schema/version và ngừng nhận mẫu khi hợp đồng thay đổi.

`ch = Bid − prev_close`; `chp = ch / prev_close × 100`; `GIÁ CHỐT = Bid − ch`. Kitco dùng Bid làm cơ sở biến động phiên. Không trừ ch vào Ask; không dùng tick đầu ngày của webapp hay giá chốt niêm yết tại quầy làm đóng cửa phiên thế giới. Khi các trường wire cập nhật lệch một phần tick, giữ prev_close nguồn cung cấp và chuẩn hóa ch/chp theo cùng Bid; lưu thêm upstream_ch/upstream_chp để đối chiếu. Bỏ snapshot nếu ch lệch quá 2 USD hoặc chp lệch quá 0,1 điểm phần trăm so với phép kiểm tra; giá/spread/timestamp không hợp lệ cũng bị loại. UI ch USD/oz và chp % ở ngay dưới hai giá USD, xanh lá/đỏ theo dấu tăng/giảm (0 trung tính), tooltip ghi rõ cơ sở Bid. GIÁ CHỐT cùng hàng USD Eximbank, đơn vị USD/oz trong tooltip.

Collector và web kiểm tra mỗi giây; nguồn ẩn danh quan sát thực tế phát tick khoảng 10 giây/lần. Không tạo tick giả khi nguồn đứng giá. Timeout ngắn giữ đúng frame/timestamp gần nhất; quá 40 giây không có frame hợp lệ thì dựng lại kết nối, có backoff khi lỗi. Mốc dữ liệu cũ 30 giây, last-good và API chỉ đọc cache được giữ nguyên. Cache Kitco có namespace riêng để không trộn quote/EMA/cache tốt Swissquote cũ.

Migration pos.0067_gold_day_source_counts bổ sung source_counts cho cả hai thống kê ngày. Không tính lại, xóa hay đổi mẫu cũ; bản ghi cũ không có nguồn được xác định là Swissquote. Mẫu mới lưu nguồn trong basis MIN/MAX và cộng số mẫu theo nguồn. Lịch sử hiển thị nguồn bên dưới ngày, tooltip số mẫu; ngày chuyển nguồn ghi cả Swissquote + Kitco, và API trả nguồn tại từng cực trị. Trung bình ngày chuyển nguồn là tổng các mẫu thực đã thu của cả hai nguồn, được đánh dấu rõ.


## MIN, MAX và trung bình

- Bộ thu nền chạy cả ngày, không cần mở trình duyệt. Dữ liệu thống kê: giá bán tham khảo 9999, hệ số tự động có gốc 0,02 theo chính sách máy chủ. Tùy chỉnh thủ công trên một trình duyệt không sửa thống kê chung.
- Mỗi quote nguồn hợp lệ còn mới được ghi nhận tối đa một lần theo timestamp. Bỏ mẫu trùng, timestamp lùi/tương lai, mẫu lỗi hoặc cũ quá 30 giây, FX không còn dùng được.
- MIN/MAX so sánh giá VNĐ/lượng gốc đã chuẩn hóa 6 số lẻ theo độ chính xác DB. Chỉ cập nhật giá và giờ khi thật sự thấp/cao hơn; bằng giá giữ thời điểm đầu tiên. Lưu cả Ask, tỷ giá và hệ số ở hai mốc.
- Trung bình là trung bình cộng các mẫu nguồn đã ghi nhận, không phải (MIN+MAX)/2. Lưu MIN, MAX, average, count và total để đối chiếu và tiếp tục sau khi khởi động lại.
- MySQL gold_reference_days, khóa chính day, migration pos.0065_gold_reference_day. Transaction và select_for_update chống cộng mẫu trùng hoặc mất cập nhật. Tách ngày theo timestamp nguồn tại Asia/Ho_Chi_Minh; ngày mới khởi tạo độc lập và giữ ngày cũ.
- UI ghi rõ giờ MIN/MAX, số mẫu và thời điểm bắt đầu quan sát. Không suy diễn dữ liệu trước thời điểm bộ thu hoạt động. Hiển thị giá vàng làm tròn x1.000đ/lượng.

## Khắc phục mất kết nối và tạm dừng

Đã tái hiện ConnectionResetError/WinError10054 từ endpoint Swissquote bằng urllib, curl và http.client. Luồng cũ mở TLS theo từng lần và để request web chờ nguồn; một lỗi nguồn lập tức làm toàn bảng mất giá.

- HTTPSConnection giữ HTTP keep-alive trong thread nguồn; đứt socket thì đóng và dựng lại, thử lại có giới hạn. Kiểm tra profile AT/standard, Bid/Ask và timestamp như trước.
- Scheduler (đã có khóa một tiến trình cổng 8109) mở ba luồng daemon riêng: XAU mỗi giây, Eximbank riêng, ghi thống kê riêng. DB hoặc ngân hàng chậm không khóa luồng XAU.
- Collector force refresh mỗi vòng để TTL cache không vô tình làm nguồn chỉ chạy hai giây một lần. Thất bại liên tiếp tự backoff 2–15 giây; hạn chế log lặp tối đa một cảnh báo nguồn/phút.
- API world-data chỉ đọc cache chung, không mở kết nối tới nguồn. Các trình duyệt poll 1 giây, không làm tăng số lần gọi Swissquote.
- Mất kết nối ngắn vẫn dùng quote thực gần nhất khi tuổi nguồn <=30s, gắn ĐANG NỐI LẠI. Nguồn lâu hơn hiển thị GIÁ CŨ + tuổi dữ liệu; giữ số gần nhất, không giả lập tick, không ghi mẫu cũ vào thống kê. Giữ riêng bản giá tốt để reload trong lúc nguồn lỗi vẫn đọc được.
- Tuổi nguồn tính theo checked_at máy chủ và elapsed monotonic trên trình duyệt, tránh báo cũ giả do lệch đồng hồ thiết bị. HTTP trang lỗi không tự biến quote nguồn thành một quote lỗi mới.
- Tỷ giá bán Eximbank chính thức gần nhất còn trong 24 giờ vẫn usable khi một lần đọc ngân hàng lỗi, đồng thời đánh dấu degraded. Quá hạn hoặc chưa có tỷ giá thì không quy đổi; không tự thay bằng VCB.
- Đo 20 chu kỳ thật: 18 phản hồi thành công, 13 quote timestamp riêng, 2 reset phía nguồn; tuổi quote thành công tối đa 2,25 giây, latency trung bình 0,25 giây. Kết nối ngoài vẫn có thể gián đoạn; UI phân biệt nguồn cũ với số mới, không cam kết nguồn công khai cung cấp mọi tick hay luôn hoạt động.

## Công thức và chênh lệch

Giữ công thức đã xác nhận: x=Bid/Ask×Eximbank Bán CK÷31,1034768×37,5 (VNĐ/lượng). 9999 tham khảo=x×(1+k). 999=giá 9999 chưa làm tròn×0,999/0,9999. UI x1.000đ/lượng, HALF_UP từ giá gốc. k tự động dựa EMA XAU 60/300 giây, giới hạn ±0,01 quanh 0,02; không suy đoán đó là premium thực đo của toàn Việt Nam.

Hai phép so sánh cùng giá BÁN và đơn vị VNĐ/lượng:
1. Tham khảo − giá TG: giá bán tham khảo 9999 trừ giá nền x (Ask quy đổi chưa cộng k).
2. Kim Hạnh 2 − tham khảo: giá bán 9999 đang lưu tại KH2 (đ/chỉ ×10) trừ giá bán tham khảo.

Hiển thị chênh x1.000đ/lượng và phần trăm, dấu âm/dương; giá TG dùng tỷ giá bán Eximbank. Nguồn KH2 đọc từ gold_prices hiện hành, cache 5 giây. Không ghi gold_prices, KK hoặc PMV Report. Cache board v10 ngăn trả hợp đồng v9 cũ.

## Kiểm thử

`manage.py test tests.test_prices tests.test_price_market tests.test_price_fx tests.test_price_exim tests.test_price_world tests.test_price_fixing tests.test_price_intraday --settings=config.settings.test_price_save --noinput`

110 kiểm thử SQLite/mocks bao gồm transport reuse/reset, fast API không chờ nguồn, transient grace, snapshot tốt để reload, cadence force refresh, MIN/MAX/giờ/trung bình lưu bền vững, chống trùng/lùi, qua nửa đêm, hai chênh lệch, tương thích lịch sử và hồi quy bảng giá. UI 1440/1366/1200/390: không cắt số, cập nhật MIN/MAX, hai phép chênh, mất kết nối/giá cũ/reload/phục hồi; chặn POST nghiệp vụ khi QA.


## Lịch sử biến động theo ngày

Nút LỊCH SỬ cạnh BIẾN ĐỘNG TRONG NGÀY mở popup riêng, không lẫn lịch sử niêm yết tại quầy. Mặc định 30 ngày gần nhất theo giờ Việt Nam; lọc khoảng ngày bao gồm cả hai đầu, nút Hôm nay, 30 ngày có dữ liệu/trang, mới nhất trước. Mỗi ngày hiển thị MIN/MAX và giờ đạt từng mốc, trung bình, số mẫu, mẫu đầu → mẫu cuối. Khoảng đầu/cuối không khẳng định dữ liệu liên tục ở giữa. Ngày không có mẫu không được tự tạo; ngày đang diễn ra đọc số mới khi mở lại hoặc bấm Lọc.

API GET /banle/bang-gia/intraday-history-data/?d1=YYYY-MM-DD&d2=YYYY-MM-DD&page=1 chỉ đọc gold_reference_days, kiểm quyền BANG_GIA, kiểm định ngày và phân trang; không gọi nguồn, không tính lại giá bằng tỷ giá/hệ số hiện tại. Giá lưu sáu số lẻ VNĐ/lượng chỉ làm tròn khi trả UI x1.000đ/lượng. Không cần migration mới.

Điều kiện vận hành: máy chủ bật, tiến trình run_scheduler của KHBL đang chạy, mạng tới nguồn XAU và Eximbank hoạt động, MySQL truy cập được. Collector khởi động cùng scheduler, không phụ thuộc tab, tài khoản đang xem hoặc request web. Tắt máy/dừng scheduler hoặc mất dữ liệu hợp lệ thì không ghi nhận được khoảng đó; mở trang sau đó không khôi phục các tick đã bỏ lỡ. Khởi động lại tiếp tục bản ghi trong ngày từ MySQL. Chu kỳ mục tiêu một giây không có nghĩa nguồn luôn phát quote mới mỗi giây; thống kê chỉ đại diện các mẫu hợp lệ thực sự thu được.

Kiểm thử sau khi thêm lịch sử: 116 test SQLite/mocks qua. QA popup trên 1440/1366/1200/390px: lọc ngày, Hôm nay, phân trang, ngày đảo ngược, dữ liệu rỗng, lỗi máy chủ và thử lại, Escape/đóng, tách riêng lịch sử niêm yết; không có lỗi JavaScript hay request ghi dữ liệu.


## Tách hệ số xu hướng và hệ số chênh lệch thực tế

- **Hệ số điều chỉnh theo xu hướng TG**: giữ nguyên đầu vào gốc 0,02 và EMA XAU 60/300 giây, mặc định tự động, giới hạn 1–3% khi gốc là 2%. Đây là hệ số dùng tính bảng giá tham khảo, có thể bỏ chọn tự động để nhập thủ công. UI hiển thị cả hệ số và phần trăm áp dụng.
- **Hệ số chênh lệch thực tế**: chỉ số đối chiếu chỉ đọc, `k_thực = giá bán KH2 9999 / giá TG quy đổi thuần - 1`. KH2 lấy `khj_bl.gold_prices`, dòng 9999 hiện hành, giá bán VNĐ/chỉ nhân 10. TG dùng Ask XAU/USD × Eximbank Bán CK ÷31,1034768 ×37,5 (VNĐ/lượng), tính giá gốc chưa làm tròn và chưa cộng hệ số xu hướng. Không dùng giá tham khảo đã điều chỉnh làm mẫu số, không áp giới hạn 1–3% cho hệ số thực.
- API world-data bổ sung `actual_coefficient`: hệ số 6 số lẻ, phần trăm 4 số lẻ, trạng thái, hai giá đầu vào gốc/hiển thị và thời điểm KH2/XAU/FX. Đúng 0 vẫn hiển thị 0; âm giữ dấu âm. Khi thiếu/không hợp lệ giá KH2 hoặc TG/FX không dùng được, không trả hệ số giả. Giá TG cũ được đánh dấu chờ nguồn; giá KH2 hiện hành vẫn được hiển thị cùng thời điểm niêm yết.
- UI tách thành hai khối, ghi rõ hệ số xu hướng áp dụng cho giá tham khảo; hệ số thực chỉ đối chiếu KH2/TG. Đổi checkbox hoặc giá trị hệ số xu hướng không tác động hệ số thực. Số liệu biến động trong ngày vẫn dùng chính sách hệ số xu hướng tự động của máy chủ.
- Polling world-data mỗi giây cập nhật hệ số thực theo XAU/FX; nguồn KH2 đọc cache 5 giây. Lưu giá tại quầy sẽ xóa cache này ngay sau commit để lượt đọc kế tiếp dùng giá mới. Không có thao tác ghi bảng giá/KK từ việc tính hoặc xem hệ số.

Kiểm thử sau khi tách hệ số: 122 test SQLite/mocks qua, gồm tính theo Ask chưa làm tròn, không phụ thuộc hệ số xu hướng/chế độ, dấu âm/0, không giới hạn hệ số thực, thiếu giá/nguồn cũ và xóa cache sau khi lưu giá KH2. QA 1440/1366/1200/390px: hai nhãn, hai giá đầu vào, đổi hệ số thủ công không đổi hệ số thực, nguồn lỗi/khôi phục, không cắt số; không lỗi JavaScript và không gửi request ghi nghiệp vụ.


## Lịch sử hệ số thực và USD tại MIN/MAX

Migration pos.0066_gold_actual_coefficient_day tạo riêng MySQL `gold_actual_coefficient_days`, không thay đổi bảng giá/giao dịch hay tính lại thống kê cũ. Dùng chung phép đo tại price_actual.measure cho API và scheduler, độc lập hệ số xu hướng và thao tác trình duyệt.

Bộ thu mỗi giây ghi hai thống kê: GoldReferenceDay giữ nguyên giá bán tham khảo theo chính sách xu hướng tự động; GoldActualCoefficientDay ghi hệ số thực `(KH2 bán 9999 ×10)/(Ask ×Eximbank Bán CK ÷31,1034768 ×37,5)−1`. Tính trên giá gốc, chuẩn hóa hệ số lưu DB 12 số lẻ; total/count cho trung bình cộng, MIN/MAX so sánh trước làm tròn hiển thị 6 số lẻ (và phần trăm). Không ghi mẫu lỗi, XAU cũ quá 30 giây, quote tương lai/lùi, FX không dùng được hay thiếu giá KH2. Nguồn KH2 dùng cache chung 5 giây, được xóa sau lưu giá.

Chữ ký mẫu gồm timestamp XAU, Ask, tỷ giá và giá KH2 đã chuẩn hóa; trùng toàn bộ thì bỏ qua. Cùng quote còn mới nhưng KH2 hoặc FX đổi vẫn ghi nhận, không đợi tick XAU tiếp theo. Đổi hệ số xu hướng trên trình duyệt không làm thay đổi lịch sử hệ số thực. Transaction + khóa dòng ngày chống cập nhật đè; lưu last_signature/last_quote_at để tiếp tục an toàn sau khi khởi động lại. Trung bình là trung bình các mẫu đầu vào được nhận, không phải trung bình theo thời gian hay (MIN+MAX)/2.

Ngày hệ số thực và giờ cực trị dùng **thời điểm bộ thu quan sát tại Việt Nam**, vì KH2/FX có thể thay đổi trong lúc timestamp quote đứng yên. Mỗi cực trị lưu full basis: Ask USD/oz gốc, tỷ giá/giờ FX, giá bán KH2/giờ niêm yết, giá TG quy đổi, hệ số, giờ quote và giờ quan sát. Giá USD đi kèm là tại cực trị của hệ số, không nhất thiết là MIN/MAX riêng của XAU. Bằng hệ số thì giữ mốc đầu tiên. Lịch sử hệ số thực bắt đầu từ lúc bộ thu mới được bật, không bù bằng giá hiện tại vào ngày cũ.

API intraday-history-data thêm `metric=reference|actual`, mặc định reference; bộ lọc ngày/30 bản ghi/phân trang/quyền BANG_GIA dùng chung, thống kê số ngày theo đúng chỉ tiêu được chọn. Popup có hai tab và nút LỊCH SỬ ngay tại khối hệ số thực. Lịch sử giá tham khảo nay cũng trả Ask USD/oz từ minimum_basis/maximum_basis đã lưu từ trước, không tính lại USD tại các mốc cũ. Thiếu USD ở bản ghi cũ thì ghi rõ chưa lưu.

132 test qua; thêm hồi quy trung bình/cực trị và USD tương ứng, thay đổi KH2/FX cùng quote, chống lặp/lùi, giá âm/0, qua nửa đêm, lọc/phân trang riêng và scheduler ghi cả hai chỉ tiêu mà không có request trình duyệt. QA 1440/1366/1200/390px qua: hai tab, mở trực tiếp hệ số thực, đổi tab nhanh/phím mũi tên, ngày, phân trang, lỗi/thử lại, USD/giờ cực trị và bố cục mobile; không có request ghi khi QA.

Kiểm tra chuyển nguồn: kiểm thử Kitco wire contract, Bid/Ask/ch/chp/đóng cửa cùng cơ sở, giá âm/dương/0, xử lý frame lỗi/tương lai, giữ socket, timeout/reconnect và bảo vệ cookie trong lỗi; hồi quy quy đổi và lịch sử hai nguồn. QA sticker 1440/1366/1200/390px: cùng một dòng tỷ giá/đóng cửa, không tràn/cắt số, ch/chp đủ dấu và màu, thiếu dữ liệu hiện dấu gạch; không phát request ghi nghiệp vụ.

Áp dụng 16/10/2026 07:12: migration 0067 qua, 142 test qua, RESET_KHBL báo OK cả Web/Caddy/Scheduler/Giám sát. Xác minh trên trang thật: Bid/Ask Kitco, ch/chp, GIÁ CHỐT cùng hàng Eximbank; MySQL source_counts Kitco tiếp tục tăng cho cả hai thống kê ngày.

## Kiểm tra OANDA công khai, không tài khoản/token — 16/10/2026 07:43 VN

Kết quả thực nghiệm: lấy được đủ dữ liệu OANDA:XAUUSD qua luồng website TradingView ẩn danh, không gửi lệnh set_auth_token, không dùng cookie hay tài khoản. Đây không phải OANDA v20 API; gọi v20 candles không Authorization trả HTTP 401. Các trang marketing www.oanda.com bị lỗi DNS từ máy hiện tại, do đó không kết luận mọi trang public trực tiếp OANDA đều không có dữ liệu.

WebSocket dùng data.tradingview.com/socket.io/websocket (from=symbols/OANDA-XAUUSD/); quote_create_session, quote_set_fields và quote_add_symbols(session, symbol), không truyền object flags vì giao thức hiện tại trả invalid_parameters cho dạng đó. Nhận qsd status ok, update_mode=streaming, current_session=market. Đủ bid/ask, prev_close_price, open_price, high_price, low_price, ch/chp, lp và lp_time. Gói qsd là delta; phải merge vào state, không xóa các trường không xuất hiện ở gói mới. Heartbeat được phản hồi theo frame. Không quan sát được bid_time/ask_time trong lần thử; timestamp của lp không được dùng để giả định giờ riêng của Bid/Ask.

Lần quan sát đầu 32,1 giây: 14 cập nhật Bid/Ask, khoảng cách trung vị 2,320 giây, lớn nhất 4,080 giây; 19 cập nhật lp, trung vị 2,055 giây. Hai lần kết nối lại độc lập khoảng 10 giây/lần đều đủ trường, Bid/Ask trung vị 2,166 và 2,048 giây. Đây là kiểm tra ngắn, chưa phải đo uptime 24 giờ, chuyển phiên hay cuối tuần. Không coi số này là SLA hay nhịp cố định mỗi giây.

Snapshot cuối có lp_time 07:43:47+07:00: Bid 4154.010, Ask 4154.360, lp 4154.225, prev_close_price 4170.695, Open 4170.220, High 4172.600, Low 4151.785, ch -16.470, chp -0.39%. Kiểm tra lp - ch = 4170.695 chính xác theo Decimal. ch/chp theo lp của chart; không dùng Bid - ch hay Ask - ch làm previous close. Ưu tiên prev_close_price trực tiếp; lp-ch chỉ là kiểm tra/fallback. Các trường có thể được phát ở các gói khác nhau; cần giữ giờ quan sát riêng cho Bid/Ask và lp.

Screener công khai /cfd/scan cũng trả Bid/Ask, close/open/high/low/change/change_abs cho OANDA:XAUUSD, nhưng snapshot có thể cập nhật các trường không cùng thời điểm, không dùng để khẳng định realtime đồng bộ. Luồng WebSocket phù hợp hơn cho thử nghiệm. Đây là giao thức website không được TradingView công bố như API dữ liệu có cam kết hỗ trợ; FAQ chính thức vẫn ghi không cung cấp API lấy dữ liệu. Cần tách adapter, theo dõi tuổi từng nhóm dữ liệu, giữ cache nguồn tốt, nối lại có backoff và phân biệt đóng phiên/lỗi mạng nếu được chọn để tích hợp. Không trộn trường phiên Kitco với OANDA.

Probe chỉ đọc: scripts/probe_oanda_public.py. Bằng chứng máy đọc được: runtime/oanda-public-verification.json, gồm snapshot, các delta thực nhận, tần suất, xác minh hai lần kết nối lại, snapshot screener và HTTP 401 của OANDA v20. Không sửa app, không ghi DB, không restart dịch vụ; nguồn vận hành vẫn Kitco.

Áp dụng OANDA 16/10/2026 07:56: RESET_KHBL báo OK cả bốn dịch vụ. 150 test SQLite/mocks qua; migration check không thiếu thay đổi. QA 1440/1366/1200/390px qua, sticker 590px desktop/608px mobile, không tràn/cắt số, đủ trường và đúng symbol chart nhỏ/lớn, lỗi nhập/stale/đóng phiên vẫn hiện; không phát request ghi nghiệp vụ khi QA. Luồng thực 18 giây nhận 10 snapshot Bid/Ask khác thời điểm và nối lại thành công sau đóng socket thử. Xác minh trang thật: Previous close/Open/High/Low/ch/chp OANDA, chart iframe OANDA có giá lp cùng bộ thu; source_counts OANDA tăng ở cả hai thống kê nền, số mẫu Kitco giữ nguyên từ lúc chuyển nguồn.

UI tinh gọn bổ sung 16/10/2026: dòng đầu đổi thành USD: {Eximbank bán CK} · TG: {previous close OANDA} ⇌ {VNĐ/lượng}. Giá VNĐ = previous close × tỷ giá ×37,5÷31,1034768, quy đổi thuần không hệ số, làm tròn 1.000đ và hiển thị đầy đủ đ/L. Các khối Open/Low/High và hệ số thực được ẩn ở sticker, dữ liệu nguồn/bộ thu/lịch sử vẫn giữ. Hai chênh lệch gộp thành một dòng CL · TK−TG {giá trị} · KH2−TK {giá trị}; tên đầy đủ, đơn vị x1.000đ/lượng và phần trăm nằm trong tooltip. QA 1440/1366/1200/390px: không tràn, cùng một dòng; so với Decimal backend ra 130.990.000 khi tỷ giá 26.050 và 131.091.000 khi 26.070, không phụ thuộc hệ số xu hướng, thiếu tỷ giá hiện dấu gạch. Popup lịch sử hệ số thực vẫn truy cập qua tab trong LỊCH SỬ. Xác nhận trên trang thật; chỉ cập nhật template/CSS/JS qua LIVE_EDIT, không reset dịch vụ.
