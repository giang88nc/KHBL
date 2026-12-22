# Camera HTTPS và tra cứu giá

## Điều tra nhiều ứng dụng LAN (11/10/2026)

- Người dùng báo đèn xanh xuất hiện cả KHBL :8102, CARE :1276 và Portal :8000 qua IP 192.168.1.6.
- Đã GET trực tiếp từ IP LAN bằng User-Agent iPhone: KHBL có camera=(), microphone=(); CARE có camera=(), microphone=(), geolocation=(), payment=(); Portal có camera=(), microphone=(), geolocation=() cùng quyền riêng cho LAN/WebAuthn. Đây là response chưa đăng nhập, không phải kiểm thử toàn bộ trang nghiệp vụ bằng phiên iPhone.
- Script đăng nhập tải qua LAN gồm mobile_app.js, mobile_faceid.js, care-auth.js và portal.js: SHA-256 khớp file source, không chứa lệnh getUserMedia/getDisplayMedia/khởi động decoder video. Rà soát toàn bộ static/template của Portal và CARE/Zalo cũng chưa thấy luồng live capture.
- Đọc cấu hình Nginx/Caddy: reverse proxy/ghép HTTP-TLS; không có body_filter/sub_filter hoặc script camera chèn vào response. LAN-proof Portal không mở camera.
- Trang đối chứng /static/mobile/camera-idle.txt trả HTTP 200, Content-Type text/plain, 350 byte; không JavaScript, iframe, video/audio, file input hay FaceID. Người dùng mở trực tiếp bằng Safari và xác nhận vẫn thấy đèn xanh.
- Kết luận giới hạn: code của tài liệu đang mở không cần tồn tại để hiện tượng xảy ra. Không còn cơ sở quy hiện tượng này cho mã dashboard/FaceID hoặc chỉ sửa thêm các webapp. Chưa xác định ứng dụng/phiên camera thực tế trên iPhone; cần tên chủ thể iOS ghi trong Trung tâm điều khiển (đang dùng hay vừa dùng), ảnh màn hình và cách mở link. Không khẳng định lỗi iOS hoặc Code Scanner khi chưa có bằng chứng thiết bị.

## Camera nghỉ trên dashboard/mobile (11/10/2026)

- Rà soát source dashboard, manifest, FaceID, script dùng chung và route LAN: không có lệnh getUserMedia tự chạy khi tải dashboard. FaceID dùng bridge + WebAuthn của KHJ; không có video/nhận diện khuôn mặt bằng webcam trong dashboard. Chưa tái hiện tín hiệu camera trên iPhone của người dùng nên chưa kết luận được tác vụ thực tế nào giữ camera ở thiết bị đó.
- Lỗ hổng đã tìm thấy trong source: filter scanner chỉ đóng theo pagehide, không theo visibilitychange/HTMX tháo form; camera khách trong khbl.js thiếu vòng đời ẩn trang và có thể giữ stream nếu video.play lỗi. Các luồng này được nối `camera_session.js` dùng chung, quản lý cả stream đã mở và yêu cầu đang chờ quyền. Dừng mọi track, bỏ srcObject và vô hiệu yêu cầu cũ khi rời trang, ẩn trang, swap HTMX hoặc tháo owner khỏi DOM. Không chạy observer hay request camera khi idle.
- Response HTML dưới /banle/mobile/ (trừ trang camera chuyên dụng) có `Permissions-Policy: camera=(), microphone=()`. Dashboard không được cấp live capture dù script vô tình yêu cầu. Metadata `khbl-camera-live=external` buộc QR filter đi qua cửa sổ HTTPS chuyên dụng, kể cả khi navigated bằng HTMX; không đổi luồng FaceID. Chụp native qua file input vẫn chỉ mở từ thao tác bấm của người dùng.
- Nav Camera không tạo sẵn input capture lúc load: tạo ngay trong lần bấm, xóa input sau change/cancel/pagehide. Nạp asset version mới để không dùng bản JavaScript cũ trong cache.
- Filter HTTPS dừng camera khi ẩn, quay lại phải bấm Mở camera quét mã. Camera Studio chỉ có stream khi tab Scan được chọn; tab Camera và ảnh preview không chạy video.
- Kiểm thử unit sử dụng stream giả và database SQLite trong bộ nhớ; không chứng minh đèn xanh đã tắt trên iPhone thật. Nếu đèn vẫn bật sau tải lại bản mới, cần đối chiếu tên ứng dụng trong iOS Control Center và debug phiên điện thoại; không quy lỗi FaceID hoặc iOS chỉ từ màu đèn.

## Scan trực tiếp và giao diện Studio (11/10/2026)

- Khung Scan ngang 16:9, hết chiều rộng điện thoại; góc khung sáng, vạch quét và hiệu ứng xác nhận xanh + âm báo khi giải mã thành công. Nhãn ghi đúng QR/Code 39/Code 128/Data Matrix… theo decoder. Scan liên tục sau khi thêm báo giá; giữ chống đọc lặp và kiểm tra mã SP trước lookup.
- `static/js/mobile_camera_live.js` dùng ZXing MultiFormat + QR, TRY_HARDER, BarcodeDetector khi có hỗ trợ. Xen kẽ toàn phần video đang hiển thị, dải barcode toàn ngang, xoay 90°, vùng QR trung tâm và tương phản. Tính vùng quét theo object-fit:cover để không đọc vùng nằm ngoài màn. Barcode trực tiếp cần hai lượt đọc trùng; giữ hai đầu và khoảng trắng của barcode, zoom mặc định 1×.
- Nếu chưa có mã sau 5 giây, gửi một ảnh khung thấy được (cạnh tối đa 1920, JPEG) qua shared photo-code service, không chạy thêm decoder ảnh trên điện thoại. Tối đa một request đang chạy và một lượt mỗi 10 giây; hủy/loại kết quả cũ khi rời tab, ẩn trang hoặc đã đọc mã mới. Không ghi SQL/lưu thư viện từ khung Scan.
- POST `camera/photos/` action=scan kiểm tra owner token, giới hạn 8 lượt/phút/owner, ảnh 2 MB/4 MP/cạnh 2000. Dùng ZXing-C++/OpenCV cùng pipeline ảnh, ngân sách 1,5 giây giữa các lượt (không phải hard timeout cho lệnh native). Hơn một instance trả cảnh báo, không chọn mã đầu tiên. Luồng prepare/lưu ảnh giữ ngân sách 6 giây.
- Tab Camera: CHỤP và icon 📁 cùng một hàng, nút lớn có nền/đổ bóng và hiệu ứng nhấn. Giữ nguyên thư viện ảnh, popup xem trước, tự check mã và Lưu ảnh.
- CSS/JS Studio được nhúng bởi view vì proxy public không phục vụ `/static` tùy ý. Không đổi domain, FaceID hay nguồn tra giá. Chưa thử camera trên điện thoại thật cho bản tinh chỉnh này.

## Chụp native và xem trước (11/10/2026)

- Nav Camera trên mobile mở input ảnh `capture=environment` ngay trong thao tác bấm, dùng camera gốc trên điện thoại. Không cần chuyển sang ngrok cho chức năng chụp ảnh; Tra cứu giá vẫn mở trang HTTPS ở tab Scan.
- Sau khi hệ điều hành trả ảnh, webapp mở popup toàn màn theo giao diện iPhone: nền đen, ảnh contain, Chụp lại bên trái và Lưu ảnh bên phải. Cancel camera native khi chụp lại giữ ảnh đang xem trước.
- Popup tự kiểm tra mã ngay khi mở theo `scan-qr-code-image`, không có chữ hướng dẫn chạm hoặc đang dò. Nút tròn giữ spinner xám đến khi hoàn tất; kết quả ghi loại thực tế như QR, Barcode · Code 39, 2D code · Data Matrix/PDF417/Aztec. Kết quả server được ưu tiên; nếu chỉ browser đọc được thì ghi rõ “chỉ thiết bị đọc được”. Không bắt buộc có mã mới được lưu.
- Bộ đọc browser dùng chung `static/js/photo_code_image.js`; server dùng `apps/pos/photo_codes.py` qua POST `camera/photos/` với `action=prepare` và token owner đã ký. Kiểm tra ảnh gốc trước nén, cache JPEG/thumbnail/kết quả theo owner + hash trong 5 phút. Trả token prepared đã ký và ràng buộc owner; khi Lưu chỉ gửi token + capture_id. Cache/token hết hạn thì tự tải lại ảnh, không nhận RAW do client khai báo.
- Lưu ảnh UPSERT theo `capture_id` UUID, kiểm tra đúng owner, thử lưu lại cùng ảnh không thêm bản trùng. JPEG/thumbnail lưu vào `mobile_camera_photos`; thời hạn 24h và thư viện chọn ảnh giữ luồng hiện có. Ảnh đầu vào tối đa 15 MB/25 MP, ảnh lưu tối đa cạnh 1920.
- Không lưu RAW do client tự khai: dùng kết quả server. Một mã bất kỳ (QR/barcode/2D) lưu text vào qr_text. Hơn một mã giữ multiple_qr, text rỗng và cảnh báo “Hơn 1 mã trên hình”; kể cả hai mã cùng nội dung ở hai vị trí. Không chọn tùy ý một mã cho form khách/ngân hàng.
- Tab Camera không mở getUserMedia; tab Scan mới mở stream. Stop hủy controls, dừng các track và bỏ srcObject; pagehide/ẩn trang dừng stream, quay lại Camera hoặc đóng xem trước không tự mở lại. Camera native do hệ điều hành quản lý; webapp không điều khiển tiến trình camera của các ứng dụng khác.
- Luồng này chưa kiểm thử bằng camera trên điện thoại thật.

### Quy tắc qr_text và tối ưu tốc độ (11/10/2026)

Theo yêu cầu mới, qr_text là RAW chung cho một mã đã giải mã: QR → readable, barcode → barcode_readable, 2D khác → matrix_readable, loại khác → code_readable. RAW rỗng/NULL → not_detected. Ngoại lệ nhiều mã: multiple_qr + RAW rỗng để cảnh báo, không chọn một mã. Migration 0059 chuẩn hóa trạng thái cũ có RAW rỗng; không thay ảnh hay tự đoán nội dung. API tên qr_text/photo_qr_text giữ tương thích; parser VietQR/CCCD vẫn xác thực nghiệp vụ và từ chối nội dung khác loại.

Điểm chậm đã xác định từ code: upload ảnh lần nữa khi Lưu; chờ Promise.allSettled cả decoder browser dù server đã xong; tiếp tục tìm QR sau khi barcode đã đọc được; purge SQL trên mỗi lượt GET thumbnail và đọc kèm JPEG đầy đủ. Bản mới: dừng lượt decode khi đã có mã ở bất kỳ định dạng, trả số instance đọc được; browser dự phòng bắt đầu sau 350 ms và dừng khi server hoàn tất; Lưu dùng prepared, không quét/nén lại. Thumbnail chỉ SELECT thumbnail, thư viện không SELECT RAW/BLOB; scheduler đảm nhiệm purge.

Server-Timing trả thời gian decode/encode cho prepare và db/total cho Lưu; không chứa ảnh hoặc RAW. Ảnh 12 MP giả lập cùng kịch bản trên máy: Code39 từ 0,63 s xuống 0,28 s; QR nhỏ khoảng 0,22 s. Đây là đo local, chưa phải tốc độ upload/máy iPhone thật.

## Camera Studio (05/10/2026)

- Scan hiện chỉ tra giá sản phẩm; bộ chọn loại mã được ẩn. Input/Tra giá/Chọn ảnh nằm cùng hàng.
- Clear xóa toàn bộ báo giá tạm; footer gồm tiền vàng, tiền công và tổng tiền. Giá vẫn làm mới tự động từ nguồn MySQL hiện tại.
- Khi đọc QR thành công: hiệu ứng xác nhận và âm báo ngắn. AudioContext được mở từ thao tác chạm tab Scan; âm thanh phụ thuộc quyền phát của trình duyệt và âm lượng thiết bị.
- QR nhỏ: ưu tiên camera sau 1920×1080, focus liên tục và zoom 1.5 khi hỗ trợ. ZXing QR reader đọc xen kẽ vùng trung tâm 70%/45% cạnh ngắn, thử lại toàn khung mỗi ba lượt; chu kỳ đọc 120 ms sau thất bại, 250 ms sau thành công. Không suy đoán hay sửa nội dung mã. Chống đọc trùng vẫn được giữ.
- Thông báo ảnh dùng icon QR: “Không đọc được QR trên hình ❌” hoặc “Xác nhận có mã QR trên hình ✔️”.

- Hai tab: Camera mặc định, Scan giữ luồng quét liên tục.
- Ảnh: chụp/chọn → kiểm tra QR bằng ZXing trên ảnh → xem trước → chụp lại hoặc lưu. Không đọc được QR không đồng nghĩa chắc chắn ảnh bị mờ.
- `mobile_camera_photos` lưu JPEG + thumbnail trong MySQL, tối đa 40 ảnh mỗi chủ sở hữu. Chuẩn hóa JPEG, bỏ EXIF, tối đa 1920 px và 5 MB đầu vào.
- Tên `ten_nv_hh_mm_ss.jpg`; ID UUID riêng tránh xung đột khi lưu cùng giây.
- 24 giờ tính từ lúc LƯU. API không trả ảnh hết hạn; scheduler xóa vật lý mỗi phút. Xóa × xóa ngay cả ảnh và thumbnail.
- Menu Camera đi qua `/banle/mobile/camera-open/` để phát token nhân viên có chữ ký và hạn 24h, không cần đăng nhập thêm trên ngrok. `user=` không được dùng để cấp quyền xem ảnh người khác.
- Link public trực tiếp có kho khách riêng theo token trên trình duyệt. Chọn ảnh từ kho nhân viên cần mở Camera qua menu app.
- `mobile_camera_picker.js` gắn nút “Ảnh Camera · 24h” vào các input ảnh đơn trong các trang dùng base.html, gồm form được HTMX tải thêm. Ảnh chọn được đưa vào input File và luồng lưu có sẵn. Không tự ghi ảnh vào hồ sơ khách/hóa đơn.
- Scan: Báo giá tạm gồm mã, tên, TL vàng, TL hột, đơn giá và công. Tổng tiền lấy từ công thức hiện tại, đã gồm công. Làm mới giá khi mở Scan/quay lại trang, mỗi 60 giây hoặc bấm ↻; mã không đọc được giá được đánh dấu và loại khỏi tổng. Báo giá vẫn lưu tạm trên trình duyệt 24h, tối đa 20 sản phẩm.
- DDL tham khảo: `docs/sql/mobile_camera_photos.sql`; triển khai bằng migration 0052.

- URL public: https://unopposable-parheliacal-waylon.ngrok-free.dev/banle/mobile/camera/
- Không cần đăng nhập lại trên Camera. `owner=` do menu app phát hành có chữ ký; `user=` đơn thuần không cấp quyền ảnh.
- Route public giới hạn đúng page, lookup và decoder.js trong `D:/PYTHON/KIMHANH/ops/caddy/Caddyfile`, proxy tới KHBL 8101; cookie không được chuyển tiếp.
- `/banle/mobile/` public và các API FaceID vẫn thuộc KHJ, giữ nguyên.
- Giá và công thức sử dụng `services.quet_ma`, bảng giá MySQL, quy tắc SJC và công thức Decimal hiện hành. Không ghi hóa đơn, giỏ hàng hoặc ERP.
- Trọng lượng KK theo ly được hiển thị chia 100 thành chỉ (PriceUnit L/M); PriceUnit G hiển thị gram.
- Hóa đơn: quét mã rồi mở trang money-in nội bộ, giữ yêu cầu đăng nhập tại đó.
- Lịch sử tối đa 20 mã trong 24 giờ, trên trình duyệt hiện tại; không phải nhật ký xác thực nhân viên.
- ZXing Browser 0.1.5 (MIT, kèm file LICENSE) được lưu trong static/vendor, phục vụ qua route Camera cùng origin. Không cần CDN khi vận hành.

## Kiểm tra

`venv/Scripts/python.exe manage.py test tests.test_mobile_camera tests.test_mobile_auth --settings=config.settings.test_prices`

Đã kiểm tra trên trình duyệt máy tính: public page, tra mã thật, đọc QR sản phẩm và Code 39 hóa đơn từ ảnh mẫu. Camera điện thoại cần kiểm tra riêng trên thiết bị thật:

1. Mở URL bằng Safari iPhone hoặc Chrome Android.
2. Trang tự yêu cầu mở camera sau; cấp quyền Camera nếu trình duyệt hỏi. Trang không thể tự thay quyền của Safari/Chrome. Nếu bị từ chối, cho phép trong cài đặt trình duyệt rồi chạm khung để thử lại.
3. Quét QR sản phẩm, đối chiếu giá với app bán hàng.
4. Chọn Hóa đơn và quét barcode GĐB; kiểm tra mã ngắn và liên kết nội bộ.
5. Sau khi đọc mã, camera tiếp tục quét; cùng mã được chống đọc lặp. Chạm khung để hiện hiệu ứng lấy nét; dùng focus liên tục nếu thiết bị hỗ trợ. Đổi tab ứng dụng và trở lại: camera dừng khi bị ẩn và tự mở lại khi trang hiện.
6. Kiểm tra từ chối quyền, nhập mã tay, ảnh không có mã, mất mạng.

Chỉnh Python cần nạp lại web KHBL; chỉnh route public cần reload Caddy KIMHANH. Không cần đổi ngrok hay luồng FaceID.
