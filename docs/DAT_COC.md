# Trang ĐẶT-CỌC

## Hướng dẫn vận hành hiện tại

1. Danh sách đọc chung một bản dữ liệu KK trong tối đa 30 giây. Bấm **Làm mới** để đọc lại. Kiểm tra kho và chứng từ dùng dữ liệu mới trước khi cấn cọc.
2. Nhập **Tiền cọc** một lần. Khi lưu, tổng mặc định là tiền mặt. Muốn tăng cọc, mở khóa bằng Passcode rồi nhập tổng mới hoặc bấm **Thu thêm**. Hệ thống cộng dồn CK đã xác minh, tiền mặt bằng tổng cọc trừ CK. Ví dụ đã nhận CK 1.000.000 ₫, nâng tổng lên 1.500.000 ₫ thì tạm tính TM 500.000 ₫. Khi khớp thêm 500.000 ₫ CK, TM về 0 ₫.
   - Có thể [tạo QR bổ sung trên cùng phiếu](BANK_REFERENCE_SAME_DAY.md) hoặc chuyển vào tài khoản đang bật với nội dung có đúng một mã phiếu TDC. Tác vụ `reconcile_pawn_in --apply` theo dõi phiếu lập bằng ô tổng mới và phiếu cũ được tăng cọc từ ngày tăng. Mã QR số vẫn theo ngày phát hành. Kiểm tra nhật ký đối soát khi có nhiều mã, thiếu bằng chứng hoặc CK vượt tổng.
3. **Cần xác minh** gồm cả phiếu đã kết thúc. Đối chiếu trạng thái kho, chứng từ thu và liên kết hóa đơn. Hóa đơn trùng khách, mã hàng và tiền cọc, lập từ ngày đặt trở đi, chỉ là gợi ý. Không tự cấn, sửa hoặc mở lại phiếu lịch sử. Phiếu đã dùng hoặc đang liên kết hóa đơn chỉ cho xem và in. Gỡ liên kết có xác nhận hoặc xóa hóa đơn đúng quy trình mới trả phiếu về Sẵn sàng.
4. Bấm bộ đếm để xem đúng các phiếu trong phạm vi tìm kiếm. Ngày lọc là ngày hẹn. Tab **Đã áp dụng** gồm cả phiếu hoàn thành không có hóa đơn, xếp theo ngày sử dụng gần nhất. Bộ đếm **Mã có sẵn** đếm mã riêng biệt đã bán hoặc xuất khỏi KK trong nhóm phiếu đang theo dõi.
5. Popup hiển thị phần CK đã xác minh và còn chờ. Khi đang lưu, chờ phản hồi trước khi đóng. Nếu hệ thống chưa xác định kết quả ghi, kiểm tra đồng bộ trên phiếu trước khi thao tác tiếp.
6. Kiểm hàng theo mã phiếu. Món đặt riêng không có mã KK được ghi nhận theo lần quét. Clear All chỉ xóa các dấu kiểm trong danh sách. Tab **THÔNG BÁO** giám sát lịch gửi. Khi lập lịch mới, hệ thống kiểm tra lại phiếu, loại phiếu nghi vấn và tránh gửi trùng.

7. Quét **Hàng mẫu** trên dòng hàng đặt. Mã còn trong kho KK và chưa được giữ trên phiếu khác sẽ tự chọn **Giữ mẫu**. Lưu phiếu để ghi nhận. Tab **Đang giữ mẫu** ưu tiên mẫu cần trả, kể cả phiếu đã hủy. Bấm mã phiếu để xem hoặc **Trả kho** sau khi nhận lại mẫu thật. Dấu giữ mẫu tách riêng với kiểm kê và không làm thay đổi tồn kho.

## Nhật ký các phiên bản từ 11/09/2026

Các ghi chú bên dưới ghi nhận quy trình theo từng thời điểm. Khi có khác biệt, dùng hướng dẫn hiện tại ở trên.

Đường dẫn: `/banle/dat-coc/`. Django + HTMX, icon SVG riêng trên topbar;
thêm/xem/sửa/xóa đều qua popup, thông báo toast, giữ bộ lọc khi làm mới.

- Bốn tab: DANH SÁCH (toàn bộ), Hàng sẵn sàng (R), Đã giao (C), Chưa giao (W/R/P).
- Nội dung chính là bảng phiếu gọn, XEM/SỬA cuối dòng; tóm tắt khách, món, nguồn hàng, lịch hẹn, cọc, nhân viên và ghi chú.
- Phân trang 30 phiếu; DANH SÁCH mặc định mới nhất, Chưa giao/Hàng sẵn sàng ưu tiên công việc; Đã giao dùng ngày giao được xác nhận (thiếu ngày để trống, thứ tự phụ theo ngày lập).
- Bộ lọc Của tôi theo liên kết nhân viên PMV, nguồn hàng, việc tới hạn, phiếu hủy và hàng cần kiểm tra. Bộ đếm nhanh theo phạm vi tìm/ngày/nguồn/người, không cộng chồng Chưa giao và Hàng sẵn sàng.
- Phiếu mới bắt buộc ít nhất một dòng hàng và tiền cọc lớn hơn 0; lưu là xác nhận đã thu.
- Nguồn hàng theo từng dòng: Có sẵn trong kho / Đặt mới. Tra cứu `T_PRODUCT.Status=I`, tự điền mã, tên, vàng, trọng lượng và ni; kiểm tra lại hàng tồn khi thêm mã vào phiếu.
- Từ 12/09/2026: `TRN_DATCOC_DT.ProductDesc` lưu JSON một cặp `{ "mã SP": "tên SP" }`; hàng đặt dùng khóa `Khách đặt`. `Notes` chỉ lưu ghi chú. Vẫn đọc được dữ liệu cũ `SP:`/`MA_DAT:`; chuyển sang JSON khi ghi lại phiếu qua proc.
- Quyền `DAT_COC` trong Hệ thống → Người dùng: Xem, Tạo/sửa, Hủy/xóa.
  Superuser có quyền sẵn; tài khoản khác cần được quản trị viên phân quyền.

## Nghiệp vụ

Theo appMobile đã khảo sát ở lượt bổ sung: W = Đang chờ, R = Hàng sẵn sàng,
C = Đã giao khách, D = Đã hủy. Phiếu cọc vendor có P = đã thanh toán chưa sử
dụng; W = lưu tạm; C = đã sử dụng vào hóa đơn. Trang đặt hàng dùng nhãn giao hàng;
phân biệt nguồn appMobile bằng TrnID TRC và ShopID trống khi xử lý trọng lượng.

CRUD chỉ dành cho phiếu W theo đúng điều kiện của `TRN_DATCOC_Upd/Del`.
Phiếu đã ghi CashPay/CardPay không cho sửa đè tiền cọc hoặc xóa cứng; kiểm cả ở máy chủ.
Từ 12/09/2026, lưu mới thực hiện xác nhận thu tiền / chốt sổ quỹ. Các nghiệp vụ thanh toán,
hoàn cọc, nhận hàng không được giả lập bằng cách cập nhật Status trực tiếp.

Ghi qua `TRN_DATCOC_Ins`, `TRN_DATCOC_Upd`, `TRN_DATCOC_Del` trong gateway.
Theo công tắc đích chung của ứng dụng (KK/sandbox), giữ khóa ghi và chốt KK.
Popup ký đích/mốc dữ liệu; gửi lại sau khi đổi đích hay sửa ngoài PMV bị chặn.
Token một lần lưu dạng SHA-256 trong MySQL, tránh tạo trùng nếu gửi lặp.
Kết quả chưa chắc chắn sẽ giữ token đã gửi và yêu cầu kiểm tra danh sách.

Tiền cọc/tiền công truyền nguyên đơn vị trong bảng (đồng); Decimal, không float.
TL đọc theo phép chia `dbo.fun_GetHS()` của `TRN_DATCOC_Get`; Ins/Upd nhân
ngược với vàng WeightUnit=L. TL vàng dự kiến được giữ riêng (phiếu cũ có thể
chỉ có GoldWeight, không có tổng TL); bỏ trống thì tự tính TotalWeight − DiamondWeight.
Mỗi món bắt buộc mã vàng hợp lệ vì vendor INNER JOIN I_GOLD khi chèn chi tiết.
Phiếu appMobile (TRC, ShopID trống) lưu trực tiếp trọng lượng theo chỉ/gram;
khi sửa qua vendor cần bù hệ số để không đổi trọng lượng đang lưu. Không chỉ
dựa vào prefix vì vendor có thể sinh cùng tiền tố TRC.

## Áp dụng trang mẫu localhost:5000

Đã đọc UI danh sách/chi tiết và source tham chiếu (chỉ đọc):
`D:/PYTHON/BANLE_V5/app/templates/stock/_order.html` và
`D:/PYTHON/BANLE_V5/app/domain/stock.py`.

- Thiết kế mới thay thẻ phiếu và hai tab cũ bằng bốn tab trạng thái và bảng danh sách.
- Dòng phiếu có khách/SĐT, nhân viên, ghi chú liên hệ, món, tiền cọc và ngày hẹn.
- Tổng phiếu / tổng cọc / Quá hẹn theo bộ lọc; lọc ngày hẹn
  hôm nay, trong 2 ngày tới, chưa có ngày; phiếu C/D không tính quá hẹn.
- Popup thêm/sửa tách ngày hẹn, ghi chú và tổng tiền tạm tính; đóng gói tương
  thích `HEN:YYYY-MM-DD | ghi chú | tổng tiền`. Đọc được định dạng cũ và ngày
  hẹn trong UserID_Upd; KHBL giữ cột người cập nhật đúng nghĩa khi ghi qua proc.
- Popup xem hiển thị TM/CK-thẻ đã ghi, nhắc khi chưa phân bổ đủ tổng cọc,
  và có nút In phiếu (bố cục A5, chỉ in nội dung phiếu đang xem).

App mẫu ghi trực tiếp bảng, cho tự chọn W/R/C/D và không chạy chuỗi sổ quỹ PMV.
KHBL giữ CRUD qua proc và điều kiện W. Đợt này áp dụng tra cứu/tiến độ, thông tin
lịch hẹn và phiếu in; không chuyển cách ghi bảng trần, QR thu cọc hay thao tác
giao/hủy trạng thái của app mẫu sang KHBL.

## Kiểm chứng

- So source ba proc CRUD: KK và sandbox giống nhau.
- Sandbox: tạo một phiếu/món có Unicode và ký tự XML, kiểm tiền và TL;
  sửa tiền/số lượng, từ chối mốc cũ, xóa phiếu và chi tiết thử.
- `python -X utf8 manage.py test tests.test_deposits tests.test_user_access --settings=config.settings.test_prices`
- UI chạy tại localhost: bốn tab, popup tạo/chi tiết, thêm dòng, tra cứu hàng sẵn, topbar.
- Đối chiếu KK cùng khoảng 13/06–11/09/2026: 58 chưa giao = 25 chờ + 33 sẵn
  sàng, khớp trang mẫu; lọc quá hẹn ra 29 phiếu (10 chờ + 19 sẵn sàng).

Migration PMV 0010 thêm lựa chọn quyền; POS 0015–0016 thêm bảng token chống
gửi trùng. Không thay schema trên KK.

## Nâng cấp theo quyết định ngày 11/09/2026

GĐ xác nhận: không cần chặn app khác; tự đối soát và thực hiện nghiệp vụ tiền;
thêm THÔNG BÁO với danh sách từng ngày, sửa/xóa, mẫu OA chưa duyệt và lịch gửi.

### Vận hành phiếu

- Năm tab: DANH SÁCH / Hàng sẵn sàng / Đã giao / Chưa giao / THÔNG BÁO.
- Popup từ nút XEM: tiến độ từng món (sẵn sàng/đã giao/giao một phần), liên hệ,
  phân công, nhắc lại, ngày hẹn mới, giá tạm tính/chốt giá, giữ/giải phóng hàng và hủy đặt hàng.
- Giữ hàng chỉ trong KHBL; màn bán KHBL kiểm tra trước lưu/chốt. Không khóa PMVGoldRT/appMobile.
  Cần kiểm tra lại kho khi bàn giao, vì ứng dụng khác vẫn có thể bán hàng.
- MySQL lưu tiến độ, vị trí giữ hàng, ngày hẹn ban đầu, ngày giao thực tế và nhật ký chỉ ghi thêm.
  Các khóa đều gồm đích KK/bản thử. Token và phiên bản chống gửi lặp/ghi đè thay đổi của người khác.
- Thay chi tiết món làm mất hiệu lực tiến độ cũ, yêu cầu xác nhận lại. Phiếu nguồn đã giao/hủy
  không được khôi phục nhắc từ trạng thái KHBL cũ. Không giảm số lượng đã giao để thay cho chứng từ trả hàng.
- Danh sách ưu tiên quá hẹn, tới lịch gọi, hẹn hôm nay; lọc nguồn hàng/người phụ trách/ngày lập/ngày hẹn.
- Báo cáo công việc, tuổi phiếu tồn, theo nhân viên, giao đúng hẹn (chỉ các phiếu đủ dữ liệu),
  số dư có chứng từ; CSV theo bộ lọc, chống công thức và giữ số tiền Decimal.
- Snapshot có thời điểm, cache riêng đích 30 giây: bốn truy vấn theo lô cho header, món,
  quỹ và liên kết hóa đơn; không nhân tổng cọc theo số món. Vượt trần dữ liệu thì báo lỗi.

### Thu, hoàn và cấn cọc

- Quyền `DAT_COC.can_approve`, tài khoản đã liên kết PMV/két; vẫn chịu gateway/chốt ghi/khóa hệ thống.
- Thu toàn bộ cọc trên phiếu vendor W chưa có phân bổ/quỹ:
  `TRN_DATCOC_Complete → gateway ghi trực tiếp tiền trên phiếu → T_TILL_TXN_Proc`.
  Khi có CK, gateway gọi nhánh TDC của `TRN_TILL_TXN_Upd` trong cùng transaction để quỹ bằng tiền mặt; không dùng `CARDPAY_Ins`.
  Kiểm tra chi tiết VND, dấu cộng, số tiền không NULL và đúng tiền mặt trước khi Proc vào két.
- Hoàn toàn bộ: `T_TILL_TXN_Del` loại TDC, `p_Type='0'`; giữ phiếu và lịch sử, dùng đúng két đã thu,
  đúng phân bổ TM/CK. Đọc lại phải W, CashPay/CardPay=0 và không còn giao dịch quỹ.
- CK: chỉ ghép duy nhất mã TrnID/BillCode nguyên vẹn + số tiền + chiều in/out trong 3 ngày kể từ
  ngày lập yêu cầu. Không ghép chỉ vì bằng tiền. Khóa bản ghi ngân hàng, đánh dấu `is_check` và
  khóa chứng từ duy nhất trong cùng giao dịch MySQL trước khi gọi PMV. Đây là ghi nhận chứng từ,
  không phải API chuyển tiền ngân hàng. Người dùng xác nhận phần tiền mặt thực thu/hoàn.
- Lập yêu cầu bền trước khi ghi, giữ khóa khi không rõ kết quả, không tự lặp lại thu/chi.
  Yêu cầu chờ chưa ghi có thể hủy; quá 3 ngày hoặc quyền/két thay đổi chuyển cần kiểm tra.
- Cấn toàn bộ vào hóa đơn cùng khách đang W, TienCoc và PayAmount đã khớp, chưa có liên kết khác:
  `TRN_RT_BUYSELL_DatCoc_Ins`. Không ghi đè danh sách phiếu cọc. Chỉ coi đã sử dụng khi hóa đơn C.
  Màn bán kiểm tra liên kết cọc trước sửa/chốt. Khóa chứng từ theo cả phiếu cọc và hóa đơn.
- Sửa lỗi vendor Ins không nhận TienCoc: với hóa đơn mới có cọc, gọi Upd ngay sau Ins rồi
  xác minh cả TienCoc và PayAmount. Đã chạy qua luồng cấn/chốt/hủy trên sandbox.
- Cọc cũ appMobile thiếu chứng từ quỹ không tự thu lại hay tạo số dư đầu kỳ. Nhãn Chưa đối soát
  giữ nguyên dù CashPay+CardPay bằng tổng cọc. Số dư xác minh cần header/quỹ/chi tiết/liên kết khớp.
- **Hoàn một phần chưa bật:** đã hỏi GĐ cách xử lý vì proc hiện tại chỉ đảo toàn bộ cọc;
  không tự thay bằng hoàn toàn bộ rồi lập phiếu mới khi chưa được duyệt.

### Thông báo OA

- Hai mẫu nháp ban đầu: báo hàng sẵn sàng, nhắc lịch nhận hàng. Có thể thay nội dung và mã mẫu.
- Danh sách theo ngày, trạng thái, tên/SĐT/phiếu; soạn hàng loạt các phiếu đủ điều kiện,
  chống trùng phiếu/ngày/mẫu. Nội dung hiển thị chỉ là bản xem trước theo biến của mẫu.
- Sửa tin qua các ô tên khách, mã phiếu, ngày hẹn, tiền cọc, cửa hàng. Xóa chỉ hủy khỏi lịch,
  vẫn tra được lịch sử. Mẫu chưa duyệt vẫn lưu lịch nhưng ở Chờ duyệt mẫu OA.
- Chỉ kiểm tra duyệt khi OA trả template ENABLE. Sửa mẫu tăng phiên bản và bỏ xác nhận cũ.
  Khi mẫu được duyệt lại, cần mở tin và lên lịch lại; không tự gửi bù các lịch cũ.
- Biến môi trường máy chủ `DATCOC_OA_ACCESS_TOKEN` (mặc định rỗng), mã template và ánh xạ
  tên tham số OA trong popup quản lý mẫu. Không lưu token vào trình duyệt/repository.
- Gửi theo lịch 08:00–trước 21:00, bỏ lịch quá 2 giờ. Trước gửi kiểm tra lại quyền người lập,
  mẫu, trạng thái phiếu, tiến độ, SĐT, ngày hẹn. Chỉ gửi ở đích KK; bản thử không gửi ra ngoài.
- OA trả msg_id = **OA đã nhận tin**, chưa phải xác nhận khách đã đọc/nhận. Mất kết nối sau khi
  bắt đầu gửi hoặc worker gián đoạn chuyển Chưa rõ kết quả; tra tracking_id, không tự phát lại.
- Command `manage.py process_deposit_work`; scheduler gọi mỗi phút. Danh sách thông báo cập nhật
  mỗi 30 giây. Chưa có token/mẫu được duyệt thì không gọi API gửi.
- API chính thức: https://docs.zaloplatforms.com/docs/ZBS/quan-ly-template/template-api/api-lay-thong-tin-chi-tiet-template
  và https://stc-developers.zdn.vn/docs/v2/zbs-template-message/gui-tin-template-qua-sdt/api-gui-tin-qua-sdt/api-gui-tin

### Triển khai và kiểm chứng đợt này

- Migration POS 0017–0019 cho vận hành, tin nhắn, mẫu nháp và khóa thao tác tiền. Không đổi schema PMV.
- Kiểm thử: `manage.py test tests.test_deposits tests.test_deposit_workspace tests.test_deposit_operations tests.test_user_access --settings=config.settings.test_prices`.
- `manage.py smoke_datcoc_money --bank 0`, `--bank 250`, `--bank 1000`: thu 1.000,
  kiểm két chỉ tăng phần TM, cấn vào hóa đơn, chốt → số dư cọc 0, mở lại/xóa hóa đơn,
  hoàn cọc → về đúng số dư ban đầu. Dọn phiếu/hàng thử; nhật ký vendor được giữ.
- Source 5 proc tiền KK và sandbox giống nhau. Backup COPY_ONLY + VERIFY:
  `D:\KHJ_PMV_BACKUP\DATCOC_BEFORE_20260911_100542.bak` trên KK trước thêm allowlist.
- Lần smoke đầu phát hiện lỗi tham số chuỗi rỗng gây NULL trên két bản thử. Đã sửa tham số,
  phục hồi đúng dòng két thử theo số dư chụp trước (259.563.371.000), kiểm công thức
  OpenBal+InFlow−OutFlow=TillBal và dọn phiếu thử còn sót. Khôi phục hạ tầng giới hạn
  đúng sandbox/đúng dòng kiểm thử; không sửa trực tiếp dữ liệu nghiệp vụ KK.
- Không dùng thử bằng phiếu/tiền thật và chưa gửi thông báo tới khách. Giao diện OA kiểm bằng
  fixture riêng; kiểm tra trong phiên thật cần người dùng đăng nhập lại.

### Popup thêm / sửa phiếu — 11/09/2026

- Bốn phần: khách hàng (tìm theo tên/SĐT/CCCD hoặc quét QR), thông tin đặt, danh sách món, tổng tiền. Nút + mở popup khách hàng dùng chung; đóng/lưu khách không mất phiếu đang soạn. Địa chỉ lấy từ hồ sơ khách, nhân viên chỉ chọn một lần.
- Hai nút + Hàng sẵn / + Hàng đặt luôn thêm dòng. Hàng đặt dùng mã `Khách đặt` trong JSON ProductDesc; không tạo giữ kho hoặc cảnh báo trùng tồn cho mã mẫu. Notes chỉ còn ghi chú nếu có.
- Popup hiển thị TL chỉ hoặc gram thống nhất. Phiếu PMV chuyển qua hệ số gốc khi đọc/ghi; phiếu appMobile giữ cách quy đổi riêng. Tổng TL được tính từ TL vàng + TL hột. Mã hàng sẵn được kiểm lại tồn trước lưu.
- Tạm tính được tính lại ở máy chủ bằng Decimal từ giá đã ký, SL và TL vàng; làm tròn qua công thức tiền chung. Trình duyệt dùng BigInt cho phần xem trước. Giá / quy cách làm tròn được giữ trên phiếu, thiếu giá hiển thị rõ, không lấy 0 làm giá thay thế. Chỉnh tạm tính làm giá chốt cũ trở về tham khảo.
- Cọc tiền mặt + cọc chuyển khoản = tổng cọc. Lưu phiếu mới xác nhận đã nhận tiền và gọi luồng thu; CK được đối soát sau. Khoản đã ghi tiền không được đổi phân bổ qua popup sửa. Ngày đặt lấy ngày tạo PMV; giao hàng đổi qua Tiến độ món.
- Migration 0020 chỉ thêm pricing/payment_plan vào MySQL. Giá ký và token thao tác kiểm đích/phiên bản, không ghi lặp khi kết quả chưa rõ.
- Kiểm thử: 72 ca về đặt cọc, vận hành, giá/tổng tiền và quyền; fixture trình duyệt thật kiểm thêm dòng, tra kho, dropdown, popup khách lồng, tiền, xóa dòng và bố cục điện thoại. `manage.py smoke_datcoc_editor` đã tạo/sửa/xóa phiếu trên sandbox qua proc, khớp TL 8 số lẻ, không sinh quỹ.

### Tinh gọn dòng món, ảnh và giao diện tím — 11/09/2026

- RowSP một dòng: mã, tên, loại, TL vàng, size, công, tạm tính. Hàng đặt dùng mã cố định Khách đặt; mỗi món mới SL=1. SL/TL hột/ghi chú của dữ liệu cũ được giữ để không mất lịch sử; không còn ô sửa ghi chú dòng.
- Hàng sẵn tra đúng mã (hỗ trợ máy quét gõ phím + Enter), tự hiện và khóa tên/loại/TL/size/công. Máy chủ lấy lại thông tin từ kho trước lưu, không nhận nội dung sản phẩm do trình duyệt sửa. Công kho đổi nghìn đồng về đồng.
- Tiền nhập/hiện theo Việt Nam: 1.000.000; hỗ trợ phần lẻ bằng dấu phẩy, máy chủ nhận Decimal chính xác.
- 2 hình mẫu + 2 hình thành phẩm, nút Chụp dùng camera và Chọn từ thiết bị, xem lớn, bỏ/thay ảnh. Ảnh JPEG/PNG/WebP tối đa 10 MB, chuẩn hóa JPEG bỏ metadata, lưu riêng media/datcoc. Đọc ảnh qua quyền DAT_COC và đích KK/bản thử; không public thư mục ảnh.
- Ảnh đã chọn giữ lại khi popup báo lỗi. Nút Cập nhật hình mẫu / thành phẩm trong XEM cho phép bổ sung ảnh cả khi phiếu đã thu cọc, không gọi proc sửa tiền. Migration 0021 thêm photos vào trạng thái MySQL.
- Giao diện trang, popup, nút và tab tông tím; cảnh báo/trạng thái vẫn có màu riêng. RowSP không xuống dòng, màn hẹp cuộn ngang.
- 76 kiểm thử đã qua; trình duyệt kiểm mã đúng/khóa ô, tiền định dạng, dòng thẳng hàng, bốn ảnh, upload giữ khi lỗi, camera giả lập và giao diện điện thoại.

### Ghi chú JSON, hẹn nhanh và tình trạng — 11/09/2026

- Khi tạo/sửa phiếu, `TRN_DATCOC.Description` lưu JSON gọn: `{"notes":[{"date":"2026-09-11","text":"Khách chốt cọc"}],"promise":"2026-09-18","estimate":"12500000"}`. Danh sách cho phép nhiều ghi chú trong cùng ngày; ngày hẹn và tạm tính là khóa tùy chọn.
- Vẫn đọc ghi chú văn bản và định dạng `HEN:` cũ; chuyển sang JSON khi lưu phiếu, không ghi lại hàng loạt dữ liệu KK. Ghi chú cũ chưa xác định ngày dùng `date:null`, hiển thị “Ghi chú cũ”. Object ISO-ngày:text cũng đọc được.
- Ô ghi chú + Thêm (hoặc Enter) thêm dòng theo ngày hiện tại tại cửa hàng. X bỏ từng dòng trong bản đang soạn; chỉ cập nhật cơ sở dữ liệu khi lưu phiếu. Nội dung chưa bấm Thêm được đưa vào danh sách khi lưu, không bị mất hoặc lặp.
- Cột Description là nvarchar(max), nhưng tham số vendor Ins/Upd vẫn là nvarchar(500). Máy chủ kiểm tra tối đa 500 đơn vị UTF-16 cho toàn bộ JSON trước gọi proc, báo lỗi để rút gọn, không cắt mất nội dung. Không thay schema/proc vendor.
- Nút + cạnh ngày hẹn mở chọn 7/10/20/30 ngày tính từ hôm nay; vẫn có thể chọn ngày thủ công. Tình trạng nằm cuối hàng Khách hàng / Thông tin đặt / Tình trạng, hiển thị riêng tiến độ và trạng thái phiếu/tiền cọc; cập nhật giao hàng qua Tiến độ món.
- 79 kiểm thử đã qua. Trình duyệt kiểm thêm/xóa ghi chú cùng ngày, ghi chú đang nhập khi lưu, hẹn +7 ngày, Escape, popup khách lồng và bố cục ba phần. Smoke sandbox tạo/đọc/sửa JSON qua proc, xóa một ghi chú, đổi ngày hẹn và dọn phiếu thử; không phát sinh quỹ.

### Tiến độ trong popup Sửa và Passcode — 11/09/2026

- Tình trạng có select Đơn mới / Đang đặt hàng / Thợ đang làm / Hàng sẵn sàng / Đang giao / Đã hủy (hoàn hoặc không hoàn) / Hoàn thành. Hiển thị tổng số sản phẩm theo SL và tổng cọc; nhãn Đã áp dụng phiếu chỉ hiện sau xác minh liên kết hóa đơn đã chốt, khách và tiền khớp.
- Hoàn thành cập nhật đủ số món đã giao và giải phóng giữ hàng KHBL. Không giảm số đã giao hoặc mở lại đơn đã kết thúc bằng thay tiến độ. Đã hủy dừng nhắc hẹn, giải phóng giữ hàng và hủy yêu cầu thu còn chờ. Các bước này không tự ghi sổ quỹ hay hóa đơn.
- Chọn hủy hoàn tiền: lưu yêu cầu hoàn, hiện chờ hoàn cọc trên danh sách; mở popup hoàn cọc nếu người dùng có quyền duyệt. Chỉ ghi nhận đã hoàn khi chứng từ được đối soát. Không hoàn tiền chỉ ghi chính sách xử lý, không biến khoản cọc thành doanh thu.
- Sửa trực tiếp: tiến độ, ngày hẹn, thêm ghi chú, hình ảnh, nhân viên. Ghi chú đã lưu không được sửa/xóa, kể cả sau Passcode; ghi chú mới đang soạn vẫn bỏ được. Máy chủ kiểm tra toàn bộ tiền tố lịch sử và ấn định ngày ghi chú mới.
- Khách hàng, món, cọc dự kiến mặc định khóa bằng fieldset. Mở sửa dùng Passcode chung (chống dò), cấp token 10 phút ràng buộc người dùng, phiên, đích và phiên bản phiếu. POST không có token hợp lệ không thể đổi trường được bảo vệ. Ghi nhật ký cập nhật, không lưu Passcode.
- Proc TRN_DATCOC_Upd chỉ nhận W: phiếu đã khóa PMV vẫn cho sửa thông tin theo dõi qua trạng thái KHBL; ghi chú mới nằm trong extra_notes và được ghép ở XEM/SỬA/danh sách. Không mở lại chứng từ để sửa metadata. Phiếu W có yêu cầu tiền đang xử lý, liên kết hóa đơn hoặc đã hoàn cọc cũng dùng phần vận hành riêng để không làm lệch dấu đối soát. Khi W đủ điều kiện, ghi chú/hẹn/nhân viên lưu qua proc với chi tiết món nguyên gốc.
- Migration 0022 thêm extra_notes và cancellation_policy tại MySQL, không đổi bảng/proc PMV. Trọng lượng hiển thị ba số lẻ (0,800), giữ giá trị chính xác cho tính tiền và lưu; sửa thông tin theo dõi không làm tròn dữ liệu gốc.
- 88 kiểm thử đã qua; trình duyệt kiểm khóa/mở bằng Passcode, trạng thái, lịch sử ghi chú, số tiền, ba số lẻ nhưng gửi đủ độ chính xác và bố cục điện thoại. Smoke sandbox tạo/sửa qua proc, đổi ngày hẹn với chi tiết nguyên gốc, khớp trọng lượng 8 số lẻ/tiền cọc và dọn phiếu thử; không phát sinh quỹ.

### Chọn phiếu cọc trong màn Bán hàng

- Tooltip từng phiếu: `✓ Mã SP: Tên SP`; hàng sẵn thiếu trong giỏ: `⚠️ Mã SP: chưa có trong danh sách.` Không còn dòng tiêu đề đối chiếu.
- Chỉ cần thiếu một mã hàng sẵn thì khóa cả phiếu. Mã lấy từ JSON ProductDesc (hỗ trợ `SP:` cũ). Hàng đặt khóa `Khách đặt` (hoặc `MA_DAT:` cũ) được dùng; phiếu trộn hai nguồn vẫn phải có đủ mã hàng sẵn trong đơn bán. Phiếu cọc không kèm món giữ cách dùng cũ.
- Kiểm tra mã chính xác, không phân biệt hoa/thường; kết quả đối chiếu tính theo giỏ hiện tại, không lưu chung vào cache khách. Đọc lại chi tiết khi bấm chọn, trước lưu/thanh toán và đối chiếu với chi tiết hóa đơn SQL trước gắn cọc. Phiếu đã chọn rồi bị thiếu hàng không thể thanh toán; người bán thêm lại hàng hoặc gỡ cọc.
- `tests.test_ban_coc_matching`: 8 ca kiểm tra phiếu thiếu một mã, hàng đặt, phiếu trộn, HTML disabled/escape, POST giả và chặn trước ghi hóa đơn/chứng từ. Fixture smoke áp tiền dùng hàng đặt để kiểm luồng miễn đối chiếu mã kho.

### Đối soát trước áp cọc — 11/09/2026

- GĐ chốt dùng chuẩn PMV: phiếu mới lấy `TDC` do `TRN_DATCOC_Ins → SYS_CodeMasters_Gen` cấp; `ShopID` theo tài khoản PMV. Không sinh `TRC` riêng, không đổi khóa phiếu cũ. `TRN_DATCOC_DT.TrnID` liên kết đúng phiếu chính; mỗi món có `TrnDTID` riêng.
- Giao diện dùng `TrnID` làm mã phiếu chính; `BillCode` giữ nguyên là số chứng từ cọc. Số hóa đơn áp dụng lấy từ `TRN_RT_BUYSELL_DatCoc → TRN_RT_BUYSELL.BillCode`, hiển thị riêng ở danh sách, popup và CSV. Có thể tìm theo số hóa đơn liên kết.
- Một hóa đơn dùng nhiều phiếu cọc; tổng cấn là tổng các phiếu được liên kết, không nhân theo số món. Tiền cọc đã thu được giữ nguyên chứng từ/ngày thu, kể cả tháng trước. Hóa đơn chỉ thu phần còn lại; không ghi thu cọc lần nữa. Bài sandbox đọc lại số chứng từ/ngày thu/quỹ cọc trước–sau và xác nhận quỹ hóa đơn đúng phần còn lại.

- `deposit_application.check` dùng chung khi chọn, liên kết và chốt: đúng khách, tiền không âm và khớp chứng từ quỹ đã P, cọc P, chưa hủy/hoàn hoặc dùng cho hóa đơn bán/đổi khác. Cọc W/R cũ phải đối soát nguồn tiền, không tự thu lại hoặc đổi trạng thái để vượt kiểm tra. Hàng đặt chỉ miễn đối chiếu mã sản phẩm.
- Vendor `TRN_RT_BUYSELL_Complete` trên KK/sandbox bắt buộc cọc P, rồi chuyển cọc C. Bấm lại hóa đơn C chỉ xác minh/hoàn tất bước két còn thiếu; không gọi Complete lần nữa. Đọc lại cả mã hàng, tiền và quỹ trước khi đánh dấu đã sử dụng.
- Thao tác `apply` ở MySQL chuyển `running → linked → done`. `linked` nghĩa là liên kết hóa đơn nháp, chưa phải đã sử dụng. Hóa đơn chốt và quỹ P mới giải phóng khóa thao tác và đánh dấu hoàn thành. Danh sách báo cáo cộng toàn bộ phiếu cọc của cùng hóa đơn.
- Lưu mã hóa đơn ngay khi vendor cấp mã, trước bước cập nhật tiền cọc. Yêu cầu tạo hóa đơn có cọc được giữ bền; mất phản hồi Ins thì dừng tạo lại để đối soát.
- Chứng từ cọc có nút gỡ toàn bộ liên kết khỏi hóa đơn W chưa phát sinh quỹ. Popup ký snapshot hóa đơn/liên kết; gỡ qua proc vendor rồi tính lại PayAmount bằng luồng cập nhật hóa đơn. Gián đoạn giữ bằng chứng và chặn chốt, không thu/hoàn tự động. Khi phục hồi xong cần nạp lại hóa đơn từ danh sách.
- Scheduler chỉ đọc PMV khi phục hồi thao tác liên kết đang dở; không phát lại bước tiền chưa rõ kết quả. Nhánh đối soát CK sau thu được phép điều chỉnh phân bổ theo luồng riêng bên dưới. Phiếu cũ thiếu chứng từ phải xác minh riêng, không tự thu lại.
- Kiểm thử: `tests.test_deposit_application` cùng matching/operations/workspace/editor/editing; `smoke_ban_coc` trên sandbox kiểm chưa thu, nhiều cọc, bấm lại, phục hồi bản nháp, chốt lặp và cọc dư, dọn dữ liệu thử. Không đổi schema hoặc stored procedure PMV.

## Lưu chi tiết JSON và trạng thái trong gold_bill — 12/09/2026

- KK giữ `TRN_DATCOC` là phiếu tổng và `TRN_DATCOC_DT` là chi tiết; proc vendor gắn cùng `TrnID`, cấp tiền tố `TDC`. ProductDesc JSON được kiểm giới hạn 500 đơn vị UTF-16 trước khi ghi. Không thêm cột ProductCode vào KK.
- `gold_bill.bill_kind='deposit'`, khóa `(target,trn_id)`, giữ tiến độ từng món/phiếu, ngày hẹn, nhân viên, giá chốt/tạm tính, phân bổ dự kiến, lịch liên hệ và ghi chú bổ sung. `DepositOrderState` là proxy trên bảng này. Manager hóa đơn bán loại cọc để tránh cộng doanh số hoặc đánh dấu xóa nhầm khi đối soát bán.
- Bốn ảnh nằm trong BLOB `dc_photo_sample1/2`, `dc_photo_finished1/2`; endpoint kiểm quyền và trả ảnh riêng tư. Migration chuyển ảnh cũ nếu tệp còn tồn tại, giữ nguyên tệp nguồn. Danh sách không tải BLOB.
- Migration 0024/0025 đã chuyển 3 trạng thái cọc. Bảng `pos_depositorderstate` giữ nguyên làm bản đối chiếu, runtime không ghi tiếp vào đó. 1.927 dòng hóa đơn bán và toàn bộ bảng giá được đối chiếu giữ nguyên lúc chuyển đổi. Bản sao trước chuyển: `logs/deposit-storage-before-20260912-165639.json`.
- Kiểm thử: 112 bài unit/integration, sandbox CRUD ProductDesc JSON + đọc lại Notes/TrnID + xóa sạch phiếu thử. Trang danh sách chạy được sau nâng cấp.
- Quy tắc “Lưu phiếu = đã thu tiền” đã triển khai theo xác nhận nhân viên và đối soát CK sau, xem mục tiếp theo. Không tự thu lại các phiếu cũ chỉ có TienCoc nhưng thiếu chứng từ quỹ.

## Lưu xác nhận thu và đối soát CK sau — 12/09/2026 17:15

- Phiếu mới luôn thực hiện thu cọc khi bấm **Lưu & xác nhận đã thu**. Nhân viên có quyền lập phiếu và liên kết cửa hàng/két PMV; số tiền phải > 0. Mặc định nhập tiền mặt; nếu NV đã xác nhận CK có thể nhập phân bổ ngay, không phải chờ ngân hàng. Sửa thông tin phiếu đã thu không thu lại. Phiếu cũ W chỉ thu khi NV chọn thao tác thu riêng.
- Luồng thu (đính chính theo GĐ): `TRN_DATCOC_Complete → gateway.pmv_deposit_money → T_TILL_TXN_Proc`. Ghi trực tiếp `CashPay`, `CardPay`, `TienCoc = CashPay + CardPay`; Status vẫn do PMV quản lý. Không gọi `CARDPAY_Ins` cho cọc. Token dùng một lần và active_key giữ bền khi kết quả chưa rõ.
- Scheduler 1 phút gọi `deposit_bank.process_bank` cho phiếu có `payment_plan.reconcile_enabled`. Tìm tiền vào chưa dùng, từ ngày tạo phiếu đến hiện tại, `description LIKE %TrnID%`, không phân biệt hoa thường. Chấp nhận mã dính liền nội dung khác. Không lấy số hóa đơn bán hoặc chỉ khớp số tiền.
- Tổng cọc giữ cố định: CK là tổng các giao dịch ngân hàng duy nhất đã khớp, TM = tổng cọc − CK. Nếu đã nhập CK thủ công thì giữ ít nhất phần NV đã xác nhận, báo khớp một phần cho tới khi đủ bằng chứng. CK không phải khoản tự động thu thêm.
- Mỗi ID ngân hàng chỉ dùng một lần, kiểm cả nghiệp vụ bán/thâu và Operation.bank_key. Claim ngân hàng + Operation trong transaction MySQL; lưu fingerprint chứng từ. Ngân hàng UPSERT làm đổi chứng từ đã dùng → báo kiểm tra, không tự đảo quỹ. Không sửa bill_code_raw. Chạy lại không gọi CARDPAY lần nữa nếu phân bổ đã đúng.
- Khi cần chuyển tiền mặt sang CK: chỉ tự sửa phiếu P chưa liên kết, cùng ngày, cấu hình PMV không cấp lại BillCode khi chốt. Qua `T_TILL_TXN_Del Type=0` để đảo phần quỹ cũ, kiểm W/quỹ rỗng, rồi chốt lại đúng phân bổ. Giữ TrnID/BillCode/ngày/tổng/khách/cửa hàng; kiểm số dư két trên sandbox. Các proc là nhiều bước: mất phản hồi giữa chừng → uncertain, giữ khóa/bằng chứng, không phát lại hoặc cho áp phiếu đang dở.
- Phiếu ngày trước hoặc đã gắn hóa đơn, nếu phải đổi số tiền TM/CK thì hiện **CK cần kiểm tra**. Nếu phân bổ đã đúng, chỉ bổ sung bằng chứng CK được phép mà không sửa quỹ. CK vượt tổng, nội dung chứa nhiều mã, tiền bị thay đổi bên PMV cũng báo kiểm tra; không tự tăng tổng hay làm tiền mặt âm.
- Báo trạng thái CK trên danh sách và trong Chứng từ cọc. Bộ lọc Đối soát cọc lấy cả lỗi CK; dữ liệu vẫn ở gold_bill, nhật ký thao tác tiền ở DepositMoneyOperation/DepositEvent.
- Kiểm chứng: 120 tests pass; `smoke_datcoc_bank` trên sandbox thu 1.000.000 TM → CK 300.000 → 600.000 → 1.000.000 → chạy lại, quỹ đúng từng bước và InFlow/OutFlow/TillBal trở về ban đầu khi dọn. Backup COPY_ONLY đã VERIFY: `D:\KHJ_PMV_BACKUP\PMV_BANLE_KH2_before_dc_bank_20260912_171407.bak` trên KK.


## Bỏ CARDPAY_Ins, giữ tổng cọc cố định — 12/09/2026

- GĐ xác nhận lại: tổng cọc 1.000.000, ngân hàng khớp 300.000 → CashPay=700.000, CardPay=300.000, TienCoc=1.000.000. Không cộng CK thành khoản thu thêm. Mặc định lúc lưu CashPay=TienCoc, CardPay=0; giữ hỗ trợ NV nhập phân bổ đã nhận như trước.
- Ngoại lệ ghi trực tiếp được GĐ cho phép, chỉ qua gateway chuyên biệt, không có SQL tùy ý. Khóa và đối chiếu phiếu, không có liên kết hóa đơn, quỹ U bằng tổng cọc, tiền chưa phân bổ. Ghi ba cột tiền và mốc cập nhật; khi có CK, gọi cố định `TRN_TILL_TXN_Upd(TDC,TDC)` trong cùng transaction rồi kiểm lại quỹ bằng tiền mặt trước commit. Lỗi rollback cả phần phiếu/quỹ U; chốt ghi KK, khóa hệ thống, audit vẫn giữ.
- Đối soát sau vẫn theo cơ chế đã duyệt: tập ID ngân hàng duy nhất, TM=tổng−CK; không đổi tổng, không dùng CK hai lần. Muốn sửa phân bổ quỹ đã P thì dùng proc đảo quỹ Type=0 → Complete → gateway phân bổ trực tiếp → chốt két. Gián đoạn giữ khóa không phát lại; phiếu ngày trước/đã gắn HĐ/CK vượt tổng cần kiểm tra. Không tác động CARDPAY của bán/thâu.

- Xác minh bản cập nhật: 129 tests qua; smoke đối soát 1 triệu lần lượt CK 300.000/600.000/1.000.000 và gọi lại giữ nguyên tổng, két đúng rồi dọn trả số dư ban đầu. Smoke áp hai phiếu TM/CK vào một hóa đơn qua; chỉ thu phần còn lại. Source ba proc liên quan KK/sandbox khớp. Backup COPY_ONLY + VERIFY: `D:\KHJ_PMV_BACKUP\PMV_BANLE_KH2_before_dc_direct_20260912_172656.bak`. Web và scheduler KHBL đã nạp bản này.


## Bắt lỗi thêm/sửa phiếu — 12/09/2026

- Ngày hẹn và khách hàng bắt buộc; nhân viên chỉ chọn từ T_EMPLOYEE.Active=1, mã ngoài danh sách bị từ chối khi POST (kể cả sửa thông tin không cần Passcode).
- Hàng sẵn kiểm mã/tình trạng kho và lấy lại thông tin từ kho. Hàng đặt bắt buộc tên, loại vàng và TL vàng lớn hơn 0, không suy TL vàng từ tổng TL để lách trường bỏ trống.
- Tổng tiền mặt + CK phải lớn hơn 100.000₫ (đúng 100.000 bị từ chối). Máy chủ tính lại tổng từ hai phần tiền kể cả POST thiếu editor_version; không nhận tổng giả gửi lên. Giữ kiểm số âm, trống và không phải số.
- Lỗi tại ô/row, ngày hẹn/tên/TL có dấu bắt buộc; kiểm nhanh khách/TL/tiền trên trình duyệt. Dòng đã bỏ không còn chặn required của trình duyệt. Không đổi quỹ hoặc đối soát banking.
- 136 tests qua; kiểm popup thật: 100.000 báo lỗi, 100.001 hết lỗi ngưỡng tiền; đóng popup không lưu phiếu thử. Web/scheduler KHBL đã nạp bản mới, JS có phiên bản cache mới.


## Hoàn thành đặt/áp dụng và popup XEM — 12/09/2026

- Tiến độ `delivered` hiển thị **Hoàn thành - đặt**, `applied` hiển thị **Hoàn thành - áp dụng** trong gold_bill. Cả hai thuộc nhóm Đã giao/đã hoàn thành, không phát sinh nhắc hẹn công việc còn mở.
- `deposit_application.finish` chỉ xác nhận áp dụng sau khi hóa đơn C, quỹ P và cọc/liên kết đọc lại khớp. `deposit_completion.sync` cập nhật trạng thái MySQL; không ghi tiền PMV. Chọn “Hoàn thành - áp dụng” thủ công không vượt kiểm chứng hóa đơn.
- Gỡ liên kết sau phục hồi hóa đơn nháp hoặc xóa HĐ thành công gọi `after_detach`, đọc lại phiếu rồi chuyển hoàn thành - đặt. Scheduler kiểm cả các lượt apply đã done và phiếu hoàn thành để nhận thay đổi từ PMV desktop; lỗi chứng từ giữ trạng thái cần kiểm tra, không tự thu/hoàn. Áp lại cùng HĐ vẫn cập nhật được, không bị event token cũ bỏ qua.
- Phiếu đã áp dụng vẫn XEM/SỬA ngày hẹn, ghi chú mới, ảnh và nhân viên. Khách/món/tiền vẫn được bảo vệ, trạng thái áp dụng không thể đổi tay khi HĐ còn sử dụng cọc. Muốn xóa phiếu phải gỡ áp dụng theo luồng HĐ trước.
- Bỏ dc-document-identity và dc-edit-access khỏi popup; mã phiếu nằm ở tiêu đề, nút mở sửa Passcode gọn vẫn giữ khi được phép. XEM dùng bố cục khách/đặt/tình trạng, bảng món 7 cột, tổng vàng/tiền, bốn ảnh; thao tác phụ trong “Thao tác khác”. Bỏ các diễn giải thừa, giữ nguyên nội dung ghi chú khách. Dấu “ĐÃ ÁP DỤNG” có hiệu ứng đóng dấu, tôn trọng prefers-reduced-motion, kèm số hóa đơn.
- 143 tests qua. Smoke PMV sandbox xác nhận áp nhiều cọc, gỡ, áp lại, xóa hóa đơn đưa phiếu về hoàn thành - đặt mà tiền cọc vẫn nguyên; dọn dữ liệu thử. Kiểm popup thật XEM/SỬA, tiền và trọng lượng khớp, hai lựa chọn hoàn thành đúng. Backup COPY_ONLY + VERIFY: `D:\KHJ_PMV_BACKUP\PMV_BANLE_KH2_before_dc_completion_20260912_183019.bak`. Đã cập nhật web/scheduler KHBL.

## Mẫu in phiếu cọc — 12/09/2026

- Nút In phiếu từ popup XEM mở tab xem trước `view/?print=1`, khổ A5 dọc. Người dùng bấm In phiếu trong bản xem trước mới gọi hộp thoại in; không tự in khi tải trang.
- Mẫu tương tự Mobile: thương hiệu, mã TDC, QR mã phiếu, khách/nhân viên/ngày hẹn, bảng món, TL ba số lẻ, tiền mặt/CK/tổng cọc, ghi chú và ký nhận. Dấu đã áp dụng đi kèm số hóa đơn nếu có.
- Dùng chung dữ liệu/quyền của popup XEM. QR SVG sinh nội bộ bằng segno, không gửi mã phiếu tới dịch vụ ngoài; response private/no-store. CSS riêng ẩn thanh công cụ khi in, lặp đầu bảng và tránh tách dòng sản phẩm.
- Kiểm thử: 12 bài test_deposit_editing đạt, gồm preview, dữ liệu và không tự gọi in. Đã mở bản xem trước TDC260900000006 trên trình duyệt, kiểm tiền/chi tiết/QR; chưa gửi lệnh in giấy.

## Phiếu cọc in lên Giấy đảm bảo — 12/09/2026

- Dùng nền GĐB in sẵn static/img/gdb-a5-blank.jpg (148×210 mm) để xem trước. Khi in bỏ nền hoàn toàn, chừa logo/tiêu đề/lưu ý/chữ ký có sẵn. Kế thừa đúng cấu hình máy in _in từ gdb_layout (khổ, canh, dx/dy, tỷ lệ); không sửa mẫu hóa đơn bán.
- Phần giao khách: PHIẾU ĐẶT CỌC, mã/QR, khách, ngày đặt/hẹn, bảng món, tổng cọc và bằng chữ, nhân viên. Phần tiệm giữ có hai cột dùng chung một partial và cùng dữ liệu; chừa logo dưới bên trái.
- JS căn vùng in trước khi mở nút In. Phiếu nhiều món/ghi chú dài được chia tờ, đánh số trang; hai bản tiệm giữ giống nhau trên từng tờ. Tổng tiền ghi rõ tổng cọc cả phiếu. Chỉ gọi print khi người dùng bấm; không in tự động.
- 12 kiểm thử Django đạt. QA trình duyệt headless: hai món vừa một tờ; 16 món và ghi chú đủ dữ liệu, không tràn vùng; ghi chú dài được chia không mất ký tự; hai cột giống nhau; chế độ in không còn nền. scripts/check_deposit_gdb_print.py + .cjs, ảnh tại logs/deposit-print-qa/. Không in giấy thật để thử.

## Mẫu in theo hai ảnh tham chiếu — 13/09/2026

- Giao khách theo Untitled 2332.png: QR trái, khung đen và chữ trắng PHIẾU ĐẶT HÀNG + mã phiếu; khách/SĐT che chỉ còn 4 số cuối/địa chỉ bên trái, ngày đặt/hẹn/cọc bên phải. Bảng #, [mã] tên, vàng, size, TL 3 lẻ; ký khách/nhân viên và dải đen nhắc giữ phiếu.
- Tiệm giữ theo Untitled 2335.png: QR trái, mã phiếu/khách/SĐT đầy đủ/ngày đặt và hẹn bên phải, từng món gọn tên + GoldCode + TL. Hai cột dùng chung partial, cùng dữ liệu.
- Các trường không có trong ảnh (tạm tính, phân tích TM/CK, ghi chú, bằng chữ) không đưa lên mẫu này. Dữ liệu phiếu gốc giữ nguyên. Tiếp tục căn vùng GĐB in sẵn, cấu hình máy in đang dùng, xem trước và phân trang an toàn; chỉ hiện số trang khi nhiều tờ.
- 12 kiểm thử đạt; QA Chromium: 3 món/1 tờ, 16 món không mất dòng, hai bản tiệm giống nhau, SĐT giao khách đã che và tiệm giữ đủ; nền giấy không in, các dải đen/chữ trắng vẫn hiện khi in. Ảnh QA logs/deposit-print-qa/ink-only.png.

## Một phiếu một trang và cấu hình CỌC riêng — 13/09/2026

- Bỏ nhãn ký Khách hàng/Nhân viên. Tên NV giao khách nằm dưới dải nhắc giữ phiếu. Hai bản tiệm giữ thêm Cọc dưới ngày đặt/hẹn và tên NV cố định cuối mỗi cột.
- Thay phân trang bằng đúng một tờ 148×210 mm. Bảng món tự thu nhỏ trong vùng cấu hình, tối đa còn 60%; nếu vẫn tràn hoặc khối vượt giấy thì khóa In, không bỏ dòng. Kiểm lại trước khi in; nền giấy chỉ dùng xem trước. Khổ thực tế máy in phải phù hợp tờ GĐB (A5, hoặc tờ lớn hơn theo cấu hình).
- Hệ thống → Mẫu in CỌC `/he-thong/mau-in-coc/`: xem mẫu hoặc nhập mã phiếu thật, kéo thả/chỉnh tọa độ %, kích thước/cỡ chữ của sáu khối, chỉnh khổ/căn/lệch/tỷ lệ máy in, Mặc định/In thử/Lưu mẫu. Mặc định chỉ đổi bản xem trước cho đến khi bấm Lưu.
- Lưu tại `PmvState.deposit_print_layout`, độc lập `gdb_layout`; lần đầu kế thừa riêng cấu hình máy in GĐB. Kiểm số hữu hạn/giới hạn và khối nằm trên giấy. Quyền HE_THONG can_view để xem, can_edit để lưu; preview cùng origin được nhúng, vẫn giữ quyền XEM phiếu thật.
- 16 kiểm thử SQLite đạt; Chromium kiểm PDF A5 đúng một trang, hai bản giống nhau, vị trí NV/cọc, khóa phiếu 16/100 dòng mà vẫn giữ đủ dòng, cập nhật preview/lưu/reset. Không gửi lệnh in giấy và không ghi dữ liệu tài chính trong QA.

## Cho tràn bản xem trước, chỉ in trang 1 — 13/09/2026

- Theo yêu cầu mới, bỏ khóa In khi nội dung tràn vùng. Tiếp tục thu gọn bảng; nếu vẫn dư thì chia các dòng sản phẩm sang trang tiếp theo trong bản xem trước, cả giao khách và hai bản tiệm giữ cùng nhóm món.
- CSS in ẩn mọi trang tiếp theo, chỉ gửi trang đầu; phần vượt vùng trang đầu cũng được cắt tại vùng in. Hiện rõ “Chỉ in trang 1; phần từ trang 2 không được in.” Nút In thử ở cấu hình vẫn hoạt động khi tràn. Không ép người dùng chỉnh lại cỡ chữ trước khi in.
- QA Chromium: phiếu 16 món xem trước 2 trang; 100 món xem trước 10 trang, giữ đủ dòng. Cả hai cho bấm In và PDF kết quả chỉ có 1 trang. Mẫu thường vẫn 1 trang, hai bản tiệm giữ giống nhau; kiểm chỉnh cấu hình tạo tràn vẫn bật In thử.

## NV tự cập nhật tiến độ, điều kiện áp dụng cọc — 13/09/2026

- Đổi tiến độ trong SỬA lưu metadata gold_bill, không gọi thu/hoàn hoặc ghi lại chi tiết PMV. Bỏ khóa đảo tiến độ kết thúc/đã giao một phần; có thể mở lại phiếu đã hủy/hoàn thành. Bản Mobile đã đóng nhận quyết định mới của NV, vẫn phát hiện thay đổi nguồn phát sinh sau đó.
- Chuyển sang Hủy hoàn cọc/không hoàn cọc, kể cả đổi giữa hai chính sách, bắt buộc ghi chú mới. Giữ ghi chú cũ; popup Hủy đặt hàng cũng lưu lý do vào lịch sử ghi chú và chính sách riêng. Không tự mở popup hoàn tiền. Nhãn “Đã hủy - hoàn cọc” / “Đã hủy - không hoàn cọc” thể hiện lựa chọn NV; chứng từ tiền được đối soát riêng, không suy ra đã thực chi từ nhãn tiến độ.
- Hàng sẵn sàng = đã chuẩn bị xong. Hoàn thành - đặt = kết thúc theo dõi (quá hạn lâu/không liên hệ/khách bỏ cọc...); chọn trạng thái này không tự tăng số món đã giao. Phiếu đã kết thúc không giữ mã kho để chặn bán tiếp.
- Chỉ `ready` hoặc `delivered` đủ điều kiện tiến độ để áp cọc mới/lên hóa đơn nháp. Kiểm lại ở máy chủ khi chọn, liên kết và chốt, cùng điều kiện nguồn tiền/khách/mã hàng/liên kết vốn có. Đọc lại hóa đơn đã chốt cùng liên kết vẫn idempotent để phục hồi `applied`; không tái áp sang hóa đơn khác.
- Hoàn thành - áp dụng tự đồng bộ từ hóa đơn; không chọn tay để tạo áp dụng giả. Hủy thanh toán, xóa hóa đơn hoặc gỡ cọc thành công cập nhật về Hàng sẵn sàng, xóa mốc hoàn thành và số món đã giao; giữ tổng cọc và chứng từ cọc. Tiến trình nền vẫn phục hồi trường hợp đồng bộ gián đoạn.
- 153 kiểm thử đặt cọc/quỹ/đối soát trong SQLite đạt. Không phát sinh phiếu hoặc giao dịch PMV thật trong quá trình kiểm thử. Bộ test CK sửa thời điểm mẫu để không nằm ở tương lai khi chạy trước 10 giờ sáng.


## 13/09/2026 — Danh sách và gợi ý nhắc OA

- Tab DANH SÁCH chỉ phiếu chưa hủy / chưa hoàn thành; Phiếu mới theo tiến độ Đơn mới (waiting/new), không giới hạn ngày lập; Đang đặt = ordering + crafting; Hàng sẵn sàng = ready. Báo cáo vẫn tra cứu toàn bộ lịch sử theo bộ lọc.
- THÔNG BÁO tách gợi ý và hàng đợi đã soạn. Gợi ý gồm hàng sẵn sàng hoặc đến/quá hẹn. Mốc tham chiếu đầu = hẹn + 7 ngày; sau một lần OA xác nhận, lần kế tiếp không sớm hơn cả hẹn + 7 và lần gửi trước + 7 ngày. Không tự gửi vì xuất hiện trong gợi ý.
- X bỏ gợi ý theo target + phiếu + ngày đang xem, + tìm/thêm các phiếu còn mở. Các thao tác này chỉ ghi DepositEvent, không xóa phiếu hay đổi quỹ. Tin đang chờ / đang gửi / chưa rõ kết quả không được gợi ý lại. Phiếu đã gửi trong ngày cũng không gợi ý lại.
- Chọn tối đa 200 phiếu, một mẫu OA, giờ chung tùy chọn; Xem trước từng tin -> xác nhận lưu/lên lịch. Máy chủ xác thực lại phiếu, SĐT, nội dung, phiên bản mẫu. Mẫu chưa duyệt giữ waiting_template. Duyệt mẫu không tự phát lại lịch cũ: cần lên lịch lại.
- Description.zalo là mốc của lần nhắc tiếp theo, ví dụ {"zalo":{"2026-09-20":"nhắc lần 2"}}. Lịch sử tin sent trong MySQL mới là bằng chứng OA đã xác nhận. Không tăng số lần cho bản soạn / lỗi / uncertain.
- Sau gửi thành công, outbox reminder_zalo giữ mốc trong MySQL; job tiếp theo đồng bộ Description qua gateway cố định (chỉ Description + TrnDateTime_Upd), giữ ghi chú / thông tin JSON cũ và giới hạn 500 UTF-16 units. Không gọi TRN_DATCOC_Upd hay thủ tục quỹ. Không mở kênh SQL tùy ý.
- Lỗi kết nối / Description đầy: giữ outbox, thử đồng bộ lại sau 1 giờ, tuyệt đối không gửi lại OA. CRUD phiếu giữ khóa zalo hiện có. Không sửa các phiếu thật hoặc gửi OA trong kiểm thử triển khai.
- Hồi quy: 172 tests ĐẶT-CỌC / đối chiếu mã hàng trên SQLite; provider và gateway ghi được mock trong các test mới. UI kiểm tra tab Phiếu mới, danh sách gợi ý, chọn nhiều phiếu và popup + trên bản chạy.


### 13/09/2026 — Khoảng ngày hẹn trên tab phiếu

DANH SÁCH / Phiếu mới / Đang đặt / Hàng sẵn sàng dùng start–end để lọc promise_date, bao gồm hai đầu mút. Bỏ trống cả hai không giới hạn ngày (bao gồm phiếu chưa hẹn); một đầu trống là khoảng mở. Phiếu mới lấy mọi phiếu trạng thái Đơn mới (waiting/new), sau đó lọc thêm ngày hẹn. Chuyển tab không xóa khoảng ngày. Bộ lọc Công việc / Nguồn hàng / Của tôi nằm trực tiếp trên thanh lọc. Tab THÔNG BÁO giữ bộ lọc lịch gửi riêng; báo cáo giữ lọc ngày lập qua date_field=created. Kiểm tra 80 tests liên quan đạt.


### 13/09/2026 — Sửa Phiếu mới theo tiến độ

Yêu cầu mới thay quy tắc theo ngày lập: tab new lấy waiting + new (cùng nhãn Đơn mới), kể cả phiếu cũ từ Mobile và webapp. Không lấy phiếu đã chuyển tiến độ khác dù lập hôm nay. Đối chiếu thực tế không bộ lọc: Danh sách 75 = Đơn mới 33 + Đang đặt 1 + Hàng sẵn sàng 41; 51 kiểm thử liên quan đạt, gồm ma trận toàn bộ tiến độ và khoảng ngày hẹn trên cả 4 tab. THÔNG BÁO dùng logic gợi ý riêng.


### 07/10/2026 — Thu gọn giao diện danh sách

Khoảng cách trang / header / filter / footer / bảng 2–5px. Bảng phiếu tách Tiến độ, Ngày hẹn, Đối soát và Chứng từ/Hóa đơn thành cột riêng (10 cột); từng ô có tối đa 2 dòng 16px, ellipsis với title giữ nội dung dài, XEM/SỬA/XÓA ở cột cuối cố định. Mã chứng từ và các liên kết hóa đơn vẫn hiển thị, không bỏ dữ liệu. Dòng phiếu khoảng 40–41px; màn nhỏ cuộn ngang trong bảng, footer thu gọn riêng trang Đặt cọc. Kiểm tra bố cục bằng 30 phiếu giả có nội dung dài/nhiều liên kết ở 1280px và 390px, kiểm tra trạng thái rỗng; 25 tests.test_deposits đạt. Không sửa logic phiếu hoặc dữ liệu thật.


### 07/10/2026 — Tab THÔNG BÁO: sổ ZNS hàng đặt
- Đọc trực tiếp `khj_bl.zalo_messages`, nguồn `source_type=khbl_deposit` (nhãn hàng đặt); không dùng hàng đợi DepositMessage cũ.
- d1/d2 mặc định hôm nay; lọc ngày tạo tin theo giờ Việt Nam, bao gồm cả ngày cuối. Trống một đầu là khoảng mở; trống cả hai xem tất cả. Trạng thái mặc định tất cả, bao gồm tin hủy. Tìm mã phiếu hoặc SĐT.
- Bảng tối đa hai dòng mỗi ô, spacing 2–5px; badge từng trạng thái ZNS; XEM tái sử dụng thẻ tin đang có. Soạn/tạo SMS tiếp tục dùng popup GỬI SMS.
- Kiểm thử mới 4/4 qua; bộ SMS cũ 8/9 qua, một fixture thiếu request.session trong context processor, không liên quan truy vấn mới.

- Cập nhật: THÔNG BÁO là màn giám sát lịch gửi, d1/d2 lọc `scheduled_at` (không theo ngày tạo). Trạng thái kết hợp bộ nhãn chuẩn với mọi giá trị thực tế của `zalo_messages.status` nguồn hàng đặt; input `key` tìm mã phiếu/SĐT; nút Cập nhật giữ bộ lọc và trang đang xem.

### 07/10/2026 — Phiếu ĐẶT trong HÓA ĐƠN
- `hoa_don_loc` UNION thêm TRN_DATCOC theo cùng nguồn KK/HIST và ngày tạo phiếu, cùng bộ lọc nhân viên/khách/loại/trạng thái. TrnID là số phiếu cọc; BillCode liên kết không thay mã phiếu.
- KPI ĐẶT: SL và tổng TienCoc phiếu không hủy; tổng SL bao gồm ĐẶT.
- Ghi chú KPI: tiền vào/ra, tách CashPay/CardPay của các chứng từ đã thu/chi. THÂU và hóa đơn âm là tiền ra; hóa đơn chỉ tính tiền sau trừ cọc, không cộng TienCoc lần nữa. Phiếu nháp/hủy không tính dòng tiền. Đây là thống kê chứng từ theo bộ lọc, không phải sổ hoàn cọc hoặc giao dịch ngân hàng.
- Nút Xem ĐẶT mở popup phiếu cọc, không đi vào thao tác hủy hóa đơn bán/thâu.
- Truy vấn read-only KK ngày 07/10 trả 165 dòng gồm 3 DAT. 3 kiểm thử mới đạt; bộ invoice_display cũ 5/6 đạt, một fixture thiếu request.session. Giới hạn TOP500 hiện hữu vẫn áp dụng.


### 12/10/2026 — Ba trạng thái độc lập và rà soát hiệu năng
Xem `DAT_COC_AUDIT_20261012.md` cho quy tắc đã duyệt, đo read-only, kiểm thử, phạm vi và quy trình. UI desktop 2–5px; không thêm chế độ mobile.


### 12/10/2026 — UPDATE có phục hồi
Xem `DAT_COC_UPDATE_SYNC_20261012.md`: nguồn metadata thống nhất, gateway thông tin hẹp, intent/ảnh bền cho UPDATE, readback phục hồi và popup phản hồi rõ trạng thái. Phạm vi outbox là sửa phiếu; luồng tạo mới không đổi.


### 12/10/2026 — Tab Đã áp dụng / filter Tiến độ
- Tab applied trước notifications, chỉ phiếu được xác nhận áp dụng hoặc có trạng thái cọc C + liên kết HĐ đã chốt. Không dựa riêng fulfilment legacy applied.
- Filter progress thay Công việc trên UI; ánh xạ waiting/new thành Đơn mới, applied thành Hoàn thành. Lọc trong phạm vi tab; ngày hẹn start/end vẫn áp dụng. quick cũ giữ hidden để các badge KPI giữ hành vi.
- Chuyển tab/reset xóa progress để không mang điều kiện mâu thuẫn sang tab mới. 42 test workspace/deposits đạt.


### 12/10/2026 — Hoàn thành = đã sử dụng; xác nhận HĐ nhận cả IN v2
- Theo quy tắc mới: tab Đã áp dụng gồm delivered/applied và phiếu có bằng chứng áp dụng HĐ đã xác nhận. Hoàn thành không có HĐ: badge Đã sử dụng; có HĐ đã xác nhận: Đã áp dụng + mã HĐ. Không gán HĐ cho phiếu chỉ hoàn thành thủ công.
- Snapshot bổ sung bằng chứng IN v2 theo lô (flow + source_write applied khớp tổng/TM/CK + tổng bank_receipts applied). W.prepare dùng nguồn này hoặc quỹ két để xác nhận áp dụng, vẫn giữ đối chiếu khách/tổng liên kết/trạng thái và xác nhận quỹ HĐ.
- Chỉ phiếu Sẵn sàng còn được chọn áp dụng mới; Hoàn thành là đã dùng, chặn dùng lại ở server và ẩn nút cấn trong popup. Đọc lại HĐ đã chốt vẫn idempotent. NV chủ động đổi tiến độ theo quyền hiện hữu; không sửa chứng từ/tiền.
- Đối chiếu read-only: 425 phiếu trong tab, 40 có HĐ xác nhận, 385 hoàn thành không có HĐ; 0 badge Chưa áp dụng và 0 trường hợp chờ xác minh trong tab ở lần đo. 9 phiếu IN v2 trước đây sai badge đã được nhận đúng.


### 12/10/2026 — Ngày giờ và Thanh toán trên DS
- Dòng dưới Tiến độ thay tỷ lệ món bằng thời điểm cập nhật (nhật ký thay đổi thực hoặc TrnDateTime_Upd PMV, lấy mới nhất); không dùng updated_at do job polling có thể thay thời điểm dù phiếu không đổi.
- Phiếu/ngày giờ đặt hiển thị TrnDate + TrnTime. Thanh toán ghi Đã thu TM/CK/TM + CK theo CashPay/CardPay; CK chưa khớp vẫn Chờ đối soát CK. Dòng dưới hiển thị phân bổ TM/CK, chi tiết đối soát trong tooltip. Giữ hai dòng/ô và spacing 2–5px.


### 12/10/2026 — Theo dõi và màu dòng phụ
- Cột Phụ trách / Theo dõi thay tên việc tiếp theo. Dòng phụ: ngày/timestamp tím, SĐT xanh dương, đã thu/HĐ xác nhận xanh lá, chờ đối soát/cần liên hệ vàng nâu, quá hẹn/nhắc lại đỏ, thông tin lịch sử xám. Hover nhẹ, giữ 2 dòng và spacing 2–5px, tắt transition nếu prefers-reduced-motion.
- Read-only kiểm tra 1 shipping: TRC260913000001, nhật ký NV ready→shipping 27/09/2026; PMV W, chưa liên kết HĐ. Không tự đổi phiếu thật sang hoàn thành.


### 12/10/2026 — Mã có sẵn / lịch gửi / popup UPSERT
- Tab stock giữa Hàng sẵn sàng và Đã áp dụng; mỗi mã stock có một dòng, loại bỏ Khách đặt. Hiển thị trạng thái trực tiếp T_PRODUCT KK theo lô tối đa 500 mã/truy vấn; không dùng cache kho. I Trong kho / O Đã xuất / S Đã bán; mã thiếu đánh dấu rõ. Có filter I/O/S, ngày hẹn/tiến độ, tìm mã/phiếu/khách, nhiều phiếu chung mã có menu XEM.
- Theo dõi đọc zalo_messages nguồn khbl_deposit, chỉ sent/delivered/seen. Hiện ngày sent_at và Nhắc lần n (nhacN lấy mức ghi trên tin; tin sẵn sàng dùng số tin thành công). Không dùng Description.zalo hoặc scheduled_at để giả làm ngày đã gửi. Không có tin: Chưa có tin đã gửi. Lịch gọi lại đến hạn vẫn ưu tiên.
- Popup UPSERT spacing 2–6px ở body/header/footer, các section, form, row sản phẩm, totals, ảnh/ghi chú; không giảm kích thước ảnh hoặc thêm chế độ mobile.
- Kiểm tra read-only: 180 mã có sẵn trong các phiếu; trang đầu I=3/O=9/S=18; server khoảng 439ms cho mẫu đo. 27 phiếu có tin đã gửi. Không tạo/sửa phiếu, hàng hoặc gửi tin trong QA.


### Mã có sẵn: mã hoàn thành trở lại kho (12/10/2026)
- Kho KK đổi nhãn thành Trạng thái; mở tab và Đặt lại mặc định I. Chọn Tất cả vẫn giữ lựa chọn rỗng.
- Mã I liên quan phiếu Hoàn thành (delivered/applied) hiển thị đỏ gạch ngang, Chưa đặt / lịch sử khi không có phiếu còn hoạt động giữ mã.
- Đối chiếu phiếu hoạt động trước bộ lọc ngày/tiến độ; tránh xem mã là tự do chỉ vì phiếu đang giữ bị ẩn. Ưu tiên phiếu hoạt động khi mã có nhiều phiếu.
- Chỉ thay hiển thị; không UPDATE T_PRODUCT hay tiền cọc. Kiểm thử 27 test stock/workspace và node --check đạt.


### Mã có sẵn: danh sách và thống kê desktop (12/10/2026)
- Hai cột 60% danh sách / 40% thống kê; cuộn riêng, khoảng cách 3–5px; danh sách 50 mã mỗi trang.
- Thống kê theo GoldCode và nhóm hàng I_PRODUCT_GROUP qua T_PRODUCT.GroupID, đọc cùng truy vấn trạng thái KK.
- Tính trên toàn bộ kết quả đã lọc trước phân trang, mỗi mã SP duy nhất tính một lần. Có tổng SL, số đang đặt và số hoàn thành đã trả kho; không cộng trùng do nhiều phiếu cùng mã.
- 29 test stock/workspace đạt, join thực tế KK thành công; không thay đổi phiếu hoặc tồn kho.


### Thống kê chi tiết Section (12/10/2026)
- Bảng nhóm tổng được thay bằng chi tiết theo T_PRODUCT.SectionID, lấy tên từ T_SECTION.SectionName. Ví dụ BÔNG 18K / BÔNG 24K / BÔNG 9999.
- Gom theo ID, không gom nhầm các section trùng tên; sắp xếp theo SectionName rồi ID. Hover tên xem SectionID; dữ liệu thiếu khu vực hiển thị Chưa phân khu.
- Giữ thống kê loại vàng, số đang đặt / trả kho, tổng toàn bộ kết quả lọc trước phân trang 50 SP; bố cục 60/40 giữ nguyên.
- 31 kiểm thử đạt; truy vấn KK thực tế xác nhận thành công, không ghi dữ liệu nghiệp vụ.

- Cập nhật thứ tự chi tiết: GoldCode → SectionName → SectionID; nhóm theo GoldCode + SectionID để không gộp khác loại vàng. Hiển thị GoldCode cùng tên section (12/10/2026).


### Popup Kiểm hàng (12/10/2026)
- Nút Kiểm hàng trước Gửi SMS. Máy quét barcode/QR nhập mã + Enter, hoặc nhập tay; hàng đợi quét liên tiếp, không thêm trùng.
- Endpoint GET có quyền DAT_COC/can_view, đọc đúng mã trong các phiếu đặt và tồn kho KK, không giới hạn trạng thái I hay bộ lọc danh sách. Mã không có trên phiếu/KK không thêm; lỗi kết nối và timeout báo rõ.
- Hiển thị sản phẩm, vàng/Section, trạng thái KK, phiếu/tiến độ. X bỏ một dòng khỏi danh sách kiểm; chỉ tồn tại trong popup, không ghi/xóa SP, phiếu hoặc thay tiến độ.
- Dùng quy tắc kiểm tra mã thật của scan-qr-code-image; luồng máy quét bàn phím không yêu cầu bộ giải mã ảnh.
- 34 kiểm thử stock/workspace và node --check đạt.


### Kiểm hàng theo mã PHIẾU (12/10/2026, thay luồng scan SP)
- Quét mã phiếu → đọc header/chi tiết trực tiếp KK → đánh dấu checked tất cả món trong phiếu, gồm món Khách đặt. DS popup hiển thị đủ mã/tên/vàng/size/phiếu/checked; không tự xác nhận xuất kho/giao hàng/tiến độ.
- Checked lưu MySQL DepositStockCheck theo target + TrnID, khóa fingerprint từng TrnDTID và nội dung chi tiết. Món bị đổi mã/tên/loại/SL/size/note không kế thừa dấu kiểm cũ. GET chỉ đọc, POST xác thực DAT_COC/can_edit + CSRF mới ghi; nhật ký DepositEvent cho check/uncheck/clear.
- X bỏ dấu checked của một món, vẫn giữ món trong DS phiếu. Footer Clear All bỏ dấu kiểm tất cả phiếu hiện có trong DS popup; không xóa SP, phiếu, tiền cọc hoặc checked phiếu ngoài DS này.
- Đếm checked/tổng SP, badge và nền xanh; hàng đợi quét phiếu liên tiếp; quét lại cùng phiếu tải các món hiện tại và checked lại. Không có ghi PMV.
- Migration 0062_deposit_stock_check tạo bảng độc lập; 39 kiểm thử và node --check đạt.


### Kiểm hàng dùng dấu KK.PCheck (12/10/2026, thay nguồn checked MySQL)
- Theo yêu cầu trực tiếp của GĐ: scan phiếu đặt → mã SP thực có trong phiếu → gateway ghi T_PRODUCT.PCheck='X'. X từng món / Clear All danh sách hiện tại ghi PCheck=NULL. Món Khách đặt không có T_PRODUCT nên không đánh checked.
- Checked là dấu chung theo ProductCode trên KK; gỡ một mã sẽ phản ánh mọi phiếu có mã đó. Cột Đã kiểm trong Mã có sẵn đọc trực tiếp PCheck=X (✔️), còn lại –; mutation xong refresh danh sách.
- Gateway pmv_product_pcheck chỉ nhận X/NULL, danh sách mã cụ thể tối đa 10.000, chốt PMV_GHI_KK + pmv_write_lock, transaction khóa mã, update theo ProductID, đọc lại trước commit; lỗi rollback toàn bộ. Không UPDATE Status, TL, Check_SL, tiền hoặc tiến độ.
- Khảo sát KK: PCheck varchar(1) nullable, T_PRODUCT không có trigger. Proc T_PRODUCT_Upd_CheckProductCode_API còn sửa Check_SL và giới hạn loại SP, không đáp ứng yêu cầu chỉ ghi PCheck; dùng gateway phạm vi nhỏ được GĐ yêu cầu trực tiếp. Không nới pmv_read/admin allowlist.
- Checked MySQL DepositStockCheck cũ không còn là nguồn đọc/ghi; giữ bảng cũ, không tự chuyển dấu kiểm sang KK. MySQL chỉ lưu nhật ký hành động.
- Sandbox đã kiểm chứng X → NULL, so sánh Status/TL/GoldCode/SectionID/Check_SL nguyên trạng, khôi phục bản ghi ban đầu. 42 kiểm thử đạt; không ghi KK thật để QA.


### Tải lại danh sách đã kiểm khi mở popup (12/10/2026)
- Popup tự gọi GET đã-kiểm, đọc trực tiếp KK: mã SP có PCheck=X và xuất hiện trong TRN_DATCOC_DT có phiếu chính TRN_DATCOC. Không lấy các mã kiểm kho không thuộc phiếu đặt; không lọc tiến độ/ngày của tab bên ngoài.
- Giữ liên kết từng món với phiếu/khách, khóa món đồng nhất để X reset đúng SP. Mở popup chỉ đọc, không UPDATE PCheck. Tải xong mới thực hiện thao tác quét đang chờ, tránh đè trạng thái mới bằng dữ liệu tải cũ.
- Clear All hoạt động với cả phiếu tải lại và phiếu vừa quét. DS ID gửi bằng JSON trong một trường để không vượt giới hạn số field khi có nhiều phiếu; server vẫn phân giải SP từ phiếu.
- 45 kiểm thử stock/workspace/check đạt, node --check đạt.


### Sửa Clear All theo đúng mã đang hiển thị (12/10/2026)
- Lỗi cũ: backend mở rộng từ phiếu trong DS sang tất cả mã của phiếu; mã cũ ngoài DS không còn trên KK làm gateway rollback toàn lượt.
- Mới: UI gửi các cặp phiếu/mã SP đang hiển thị. Backend kiểm chứng cặp thuộc TRN_DATCOC_DT, chỉ đưa chính các mã đó về PCheck=NULL qua gateway, không thêm mã khác từ phiếu.
- Thành công KK mới xóa toàn bộ dòng/phiếu trong popup, về 0/0 và refresh cột Đã kiểm; lỗi giữ DS và báo lý do. Client cũ gửi receipt_ids bị từ chối, yêu cầu tải lại trang thay vì báo thành công sai.
- 47 kiểm thử, gồm mã thiếu ngoài DS, mã không thuộc phiếu, payload sai và rollback gateway. Không thực hiện bulk-clear KK thật khi QA.


### Popup Sửa: mở khóa món và nội dung yêu cầu (12/10/2026)
- Nút 🔓 Sửa chuyển vào đầu hàng nút mục 03, trước Hàng sẵn. Dùng legend đầu của fieldset để nút PASSCODE vẫn nhận click khi phần món đang disabled; Hàng sẵn/Hàng đặt có disabled riêng đến khi grant hợp lệ.
- Grant cũ vẫn ràng buộc user/session/token/phiếu và hết hạn 10 phút. Sau mở khóa bật khách/điện thoại/DS món/Requirements; thêm/xóa món theo luồng full UPDATE vendor + outbox hiện có. Giữ khóa PMV Status!=W và tài chính đã ghi; đang chờ GĐ chốt semantics điều chỉnh cọc đã thu hay chứng từ chênh lệch, chưa bỏ guard tiền.
- Mục 04 Nội dung phiếu đặt chia 3 cột đều: tổng vàng / nội dung yêu cầu / tiền cọc. Spacing 2–6px desktop. Popup XEM cũng hiển thị nội dung yêu cầu trong bố cục tương ứng.
- Rich text: xuống dòng, đậm/nghiêng/gạch chân, danh sách số/chấm, biểu tượng. Lưu gold_bill.requirements_html tối đa 20.000 ký tự, không lẫn lịch sử Description của KK. Paste văn bản thuần; server chỉ giữ tag định dạng, bỏ script/thuộc tính/ảnh/iframe; không render HTML POST chưa làm sạch.
- Field bị khóa trong sửa thường; mở PASSCODE mới thay nội dung. Nội dung được giữ trong intent full UPDATE để phục hồi sau mất kết nối. Lập phiếu mới lưu cùng state.
- Migration 0063 thêm TextField DEFAULT rỗng; 55 kiểm thử editing/outbox/deposits/requirements đạt, JS syntax đạt.


### Full edit theo PASSCODE riêng và cọc bổ sung (12/10/2026)
- Mọi tài khoản có quyền xem DAT_COC có thể mở popup Sửa và nhận grant full bằng PASSCODE riêng, kể cả can_edit=False. Chưa có mã riêng thì hướng dẫn đặt mã; không dùng passcode chung/env. Grant vẫn ràng user/session/form/phiếu, hạn 10 phút. Sửa thường không grant vẫn cần can_edit; thêm/xóa phiếu giữ quyền cũ.
- Gateway pmv_deposit_full_update khóa header, kiểm snapshot, trigger, quỹ và liên kết. Gọi TRN_DATCOC_Upd vendor trong transaction, đưa W tạm nội bộ và trả trạng thái ban đầu W/R/P/C trước commit. Xác minh tiền/Status; lỗi rollback cả nội dung và tiền. Không mở full với D/hủy, không thay tiền/khách khi đang áp dụng hóa đơn.
- Phiếu trực tiếp không có quỹ PMV: cho tăng tổng cọc; giữ CardPay đã đối soát, khoản tăng mặc định vào CashPay chờ CK xác minh theo quy tắc cố định tổng trước đây. Không giảm tiền đã thu hay CK đã xác nhận; giảm cọc dùng hoàn riêng.
- Thêm ＋ Thu thêm: nhập khoản TM/CK mới rồi cộng vào tổng lũy kế của form, Lưu mới ghi. Giữ declared_bank để khoản CK dự kiến không mất khi mở lại; Requirements/full DT vẫn qua outbox.
- UPDATE và tiền trong cùng transaction KK; intent có full_tender, đọc lại CashPay/CardPay trước đồng bộ state, proof tiền mặt của khoản bổ sung được giữ cùng transaction MySQL. Không tạo BankReceipt giả; chỉ công nhận CK bằng chứng thật.
- Dòng tiền DEPOSIT dùng TrnID làm mã nội dung CK, snapshot/allocate khóa TrnID thay vì BillCode có thể đã gắn HĐ hoặc NULL. Một phiếu có nhiều BankReceipt, lấy tổng, chống dùng trùng notification/identity. Cho đối soát nhiều ngày cho phiếu trực tiếp; Retail/KHCD giữ giới hạn riêng.
- Nếu phiếu có quỹ PMV cũ, tăng tổng bị chặn trước tạo intent; đang chờ GĐ chốt ghi quỹ khoản tăng theo ngày thu hay chỉ đổi tiền trên phiếu. CK khác ngày của quỹ cũ cũng giữ chặn để không lệch quỹ. Nhận thêm quyết định sẽ nối nốt, không tự đảo quỹ cũ.
- 111 kiểm thử phần full/outbox/deposits/stock/check và CK cọc + retail allocate đạt. Sandbox R full/vendor/tăng tiền và cumulative allocate theo TrnID đã thử rollback, header/DT nguyên trạng. Không chỉnh tiền phiếu thật để QA.
- Bộ test QR-history rộng còn lỗi fixture/tình trạng cũ (duplicate QR, context DB và nhận dạng mã lịch sử); không sửa các phần ngoài phạm vi. File logs/deposit-full-add-tests.log giữ kết quả, không gọi đó là bộ đạt.


### Chốt bổ sung cọc và CK qua nhiều ngày (12/10/2026)

- Quyết định mới thay thế mục chờ chốt sổ quỹ cũ ở trên: phiếu chưa liên kết HĐ PMV được sửa full bằng PASSCODE riêng và tăng tổng cọc. Không đổi chứng từ hoặc sổ quỹ lịch sử; ghi trực tiếp tổng/phân bổ trên TRN_DATCOC theo luồng IN v2 đã chốt.
- Có liên kết TRN_RT_BUYSELL_DatCoc hoặc TRN_RT_CHANGE_DatCoc: khóa sửa toàn phiếu, mở khóa và ghi phân bổ CK. Kiểm tra lại dưới khóa MSSQL trước khi ghi để chặn biểu mẫu cũ mở trước lúc áp dụng HĐ.
- Ví dụ: CardPay đã xác minh 1.000.000; thu bổ sung 500.000 → TienCoc 1.500.000, giữ CardPay 1.000.000 và CashPay 500.000 trong khi chờ CK. Khi nhận chứng từ mới 500.000 có cùng mã TDC: CardPay 1.500.000, CashPay 0. Các giao dịch cũ không tính lại.
- Job reconcile_pawn_in tiếp tục quét phiếu cọc ngày cũ còn CashPay > 0 dù QR đã success. Hóa đơn bán/cầm đồ giữ cửa sổ cũ. Tổng CK vượt TienCoc vẫn đưa kiểm tra, không tự tăng tổng phiếu.
- Chuyển bằng chứng bank_reconcile cũ khi có operation done, fingerprint ngân hàng nguyên vẹn, is_check và tổng bằng chứng khớp CardPay. Không suy đoán tiền đã nhận từ riêng số CardPay. Phiếu thiếu/hỏng bằng chứng yêu cầu đối chiếu, không giảm tiền CK cũ.
- Khi full update, chuyển quyền đối soát sang IN v2 và tắt reconcile_enabled của bộ cũ. QR cũ cùng mã phiếu và tài khoản nhận vẫn được dùng để đối soát khoản mới.
- Kiểm chứng sandbox: vendor UPDATE và phân bổ theo TrnID chạy transaction rollback, header/DT/sổ quỹ gốc còn nguyên; không sửa tiền production để kiểm thử.


### Bộ lọc popup GỬI SMS (12/10/2026)

Tiến độ luôn ready/Hàng sẵn sàng. Mức nhắc mặc định Tất cả, gồm san_sang/nhac1/nhac2/nhac3 theo xet_lich; lọc từng mức bằng so khớp chính xác mức đang tới hạn. Loại phiếu vừa có tin còn hiệu lực trong 10 ngày hoặc đã xử lý mức cao nhất hiện tại. Bỏ bộ lọc ngày đặt và lựa chọn tiến độ khác; tham số cũ không mở rộng phạm vi. Tìm theo mã phiếu, khách, SĐT; giữ mức nhắc khi tạo/xóa tin. Khi tạo kiểm tra lại tiến độ/mức đang tới hạn. Khoảng cách popup 2–5px; 13 kiểm thử lịch nhắc, filter, render và xếp hàng đạt trên SQLite riêng, không gửi tin thật.

Chốt mốc ngày hẹn của SMS: Thông báo sẵn sàng chỉ khi 0 <= today - PromiseDate < 10. Nhắc 1: 10–19; Nhắc 2: 20–29; Nhắc 3: >=30. Phiếu ngày hẹn > today hiện badge Chưa đến ngày hẹn, nền đỏ nhạt trong Tất cả, vẫn cho chọn tạo SMS chủ động ở mức san_sang nếu tiến độ ready và SĐT hợp lệ. Bộ lọc mức san_sang vẫn chỉ lấy 0–9 ngày; thao tác gửi trước hẹn vẫn kiểm chống trùng và giới hạn 10 ngày. Thiếu ngày hẹn không đề xuất. Quy tắc ẩn sau tin/chống trùng giữ nguyên. 15 kiểm thử SMS đạt, gồm mốc -1/0/9/10/19/20/29/30 và render trạng thái chưa đến hẹn.


### Loại phiếu và tự sẵn sàng khi lập mới (12/10/2026)

Phiếu mới có toàn bộ món Mode=stock tự chọn Progress=ready ở UI và server trước khi lưu. Phiếu có ít nhất một món đặt (JSON ProductDesc có mã Khách đặt) là phiếu đặt; loại mặc định Đặt hàng, tiến độ crafting phân loại Thợ làm, ordering phân loại Đặt hàng. Giữ nguồn công việc gần nhất trong gold_bill.payment_plan.order_kind qua bước ready/delivered/applied và qua outbox sửa full; không thay bill_kind=deposit. Phiếu cũ chưa có khóa dùng audit create/edit_info/progress gần nhất đặt/thợ theo lô, không sửa dữ liệu cũ hàng loạt. Toàn hàng stock luôn loại Hàng sẵn dù trước đó từng đi qua thợ. DS CHỌN trong popup GỬI SMS thêm cột Loại ngay trước Hẹn. Không thay thuật toán ngày hẹn/mức nhắc/đối soát tiền.


### UPSERT: header món và mẫu yêu cầu (13/10/2026)

Danh sách món có một header sticky trong vùng cuộn desktop; nhãn của từng input vẫn giữ cho accessibility nhưng ẩn thị giác. Hàng sẵn: nút/nền xanh; hàng đặt: nút/nền vàng cam. Khoảng cách 2–5px. Không đổi truy vấn xác minh mã/tính tiền.

Nội dung yêu cầu có checkbox bật nhập/lưu, radio Nhẫn cặp/Khác. Mẫu Nhẫn cặp: Đặt 2 nhẫn giống y mẫu / Yêu cầu / Ni / khắc tên; mẫu Khác: Yêu cầu. Dùng rich text đã sanitize; bỏ checkbox thì server xóa nội dung khỏi giá trị lưu, không tin riêng việc khóa input ở trình duyệt. Phiếu cũ sửa checkbox/mẫu/nội dung phải qua PASSCODE như sửa full. Editor phiên cũ không có requirements_version=2 vẫn được tương thích.

Cờ requirements_enabled/requirements_template/document_type nằm trong gold_bill.payment_plan, nội dung trong requirements_html. Có món hàng đặt hoặc bật yêu cầu thì document_type=order; toàn hàng sẵn và không bật yêu cầu là deposit (Phiếu cọc). Loại Đặt hàng/Thợ làm giữ nguồn tiến độ gần nhất. Toàn hàng sẵn có bật yêu cầu không tự ép sang ready khi lập mới. Cờ được mang qua outbox UPDATE cùng ảnh/nội dung, không thêm bảng/cột PMV.

Tinh chỉnh UPSERT 13/10: nhãn tiến độ new/waiting đổi Phiếu mới. Loại vàng hàng đặt mới chọn 610/980/9999 nhưng value lưu PMV giữ 18K/24K/N9999; mã khác từ hàng kho/phiếu cũ giữ nguyên. Bỏ hướng dẫn Bấm + Hàng sẵn hoặc + Hàng đặt để thêm món. Checkbox yêu cầu sát tiêu đề, radio Nhẫn cặp chọn sẵn khi lập mới; vẫn giữ mẫu đã lưu của phiếu cũ.

Tab Mã có sẵn mặc định progress=open: waiting/new, ordering, crafting, ready (Phiếu mới/Đang đặt/Thợ làm/Sẵn sàng). Danh sách mã và thống kê cùng dùng tập mã sau lọc tiến độ/ngày hẹn/kho/từ khóa; thống kê toàn bộ kết quả trước phân trang. Đang giao/giao một phần/hoàn thành/đã áp dụng/hủy loại khỏi mặc định. Chuyển tab hoặc Đặt lại tự chọn open và kho I. Lựa chọn tiến độ khác/Tất cả rõ ràng vẫn xem được lịch sử; giữ phép đối chiếu toàn bộ mã đang giữ để không trả kho nhầm.

Chốt mới tab Mã có sẵn: inventory mặc định rỗng/Tất cả (thay mặc định I trước đó), khi chuyển tab hoặc Đặt lại. Giữ nhóm tiến độ open bốn mức. Cả bảng mã và thống kê cùng lọc kho I/O/S trước phân trang. Tiến độ có badge CSS theo khóa new/ordering/crafting/ready và các trạng thái lịch sử; tooltip kèm tiến độ mọi phiếu nếu mã có nhiều tham chiếu.


### Phiếu in: mô tả hàng đặt và lưu ý khách (13/10/2026)

Phần giao khách có khối Mô tả hàng đặt từ requirements_html đã sanitize nếu có và khối LƯU Ý theo đúng văn bản GĐ cung cấp (hiệu lực 30 ngày từ ngày lập, quá hạn không tiếp tục giao dịch không hoàn cọc; giá trị hàng hóa theo thực tế lúc hoàn tất). Hai khối đặt trước footer.customer-reminder, cấu hình độc lập trong Mẫu in CỌC. Bản tiệm giữ thêm mô tả plain text một dòng, ellipsis nếu dài, ngay trước footer.store-employee ở cả hai cột.

Cấu hình cũ chưa có hai khối được bổ sung khi đọc: thu ngắn vùng bảng món để dành chỗ mới, dời reminder/employee xuống dưới lưu ý. Không ghi đè cấu hình MySQL khi chỉ mở in. Preview giữ thu gọn bảng/phân trang và chỉ in trang 1 như đã chốt; mô tả/lưu ý cũng thu chữ nếu cần. Nội dung quá dài vẫn theo giới hạn vùng in hiện có và có thể chỉnh trong Mẫu in CỌC.

Chốt mô tả bản tiệm: cho wrap tối đa 2 dòng, ellipsis nếu quá dài. Mô tả giao khách dùng đúng --dc-font từ cấu hình requirements.fs; bỏ tự zoom thu chữ riêng khối này (nguyên nhân tăng size bị co lại). Khi nội dung vượt chiều cao khung mô tả, preview vẫn cảnh báo như cũ và cho in trang 1; có thể chỉnh chiều cao khối trong Mẫu in CỌC. Khối Lưu ý giữ auto-fit.

### Dấu kiểm theo mã phiếu (13/10/2026)
- Bảng Phiếu khách đã đặt hiện ✔️ xanh cạnh mã phiếu khi quét Kiểm hàng thành công; chưa quét để trống.
- Ghi nhận riêng trên DepositStockCheck (đích KK), sau khi gateway xác minh PCheck=X cho đủ mã hàng sẵn. Không suy từ PCheck của phiếu khác.
- Bỏ kiểm/Clear All vô hiệu dấu của các phiếu liên quan; đổi danh sách mã, tên, loại vàng, size hoặc số lượng cần quét lại.
- Tra dấu kiểm bằng một truy vấn cho trang danh sách đang hiển thị; không phát sinh ghi MSSQL khi xem bảng.
- 62 kiểm thử tập trung đạt; không tạo hay cập nhật phiếu PMV thật trong kiểm thử.

### Tab Đã áp dụng — ngày sử dụng (19/10/2026)
- Phiếu Đã sử dụng không có liên kết HĐ: dòng phụ hiện ngày giờ hoàn thành (delivered_at), thiếu ngày ghi rõ Chưa có ngày sử dụng. Không lấy ngày lập thay ngày sử dụng.
- Đã áp dụng: lấy ngày giờ HĐ chốt từ TRN_RT_BUYSELL.TrnDate/TrnTime qua liên kết; giữ mã HĐ.
- Tab Đã áp dụng xếp mốc sử dụng/áp dụng giảm dần trước phân trang; thiếu mốc xuống cuối. Các tab khác giữ thứ tự cũ.
- 56 kiểm thử lifecycle/workspace/deposits đạt; không ghi dữ liệu PMV trong kiểm thử.

### Badge trên tab (19/10/2026)
- Phiếu mới: tổng phiếu tiến độ waiting/new, chưa áp dụng.
- Mã có sẵn: số mã riêng biệt có T_PRODUCT.Status S/O thuộc các phiếu mới/đang đặt/thợ làm/sẵn sàng chưa áp dụng; loại hàng đặt và không đếm trùng mã trên nhiều phiếu.
- Số đếm toàn bộ phạm vi, không phụ thuộc filter hay phân trang; dùng chung trên tab thông báo. Cache 30 giây theo đích, Làm mới bỏ cache, invalidate workspace xóa cache badge. Lỗi đọc không bịa số 0.
- 68 kiểm thử badge/stock/workspace/deposits đạt.

### Hàng mẫu giao thợ và ảnh phiếu

- Mỗi món Khách đặt có nhiều dòng mẫu. Dòng tham khảo có thể chỉ có ảnh. Giữ mẫu và Đã trả cần mã SP. Mẫu không tham gia tính tiền, số món, kiểm hàng bán hoặc đối chiếu hóa đơn.
- KHBL lưu từng mẫu ở `gold_bill.pricing.lines[].samples[]` với mã SP, tên, vàng, trọng lượng, đơn vị, trạng thái và UID. `pricing.held_codes` chứa mã đang giữ. Dấu này độc lập với `T_PRODUCT.PCheck`, không thay đổi trạng thái KK hay số lượng tồn. Clear All chỉ xóa dấu kiểm hàng.
- Chuyển Sẵn sàng hoặc Hủy khi còn mẫu sẽ nhắc nhận lại. Nhân viên mở Xem phiếu, chọn Trả kho, kiểm tra mã và xác nhận từng mẫu. Nếu chưa nhận lại thì đóng popup, mã vẫn hiện trong Mã có sẵn và Kiểm hàng.
- Mỗi dòng mẫu có hai ảnh, cả phiếu có ba ảnh thành phẩm. Ảnh cũ của phiếu giữ riêng. Ảnh mới giữ kích thước điểm ảnh sau khi xoay theo EXIF và mã hóa JPEG. Sao lưu cùng lúc MySQL và thư mục riêng `media/datcoc/` (ảnh theo UID và thành phẩm thứ ba). Chỉ phục vụ ảnh qua route có kiểm quyền.
