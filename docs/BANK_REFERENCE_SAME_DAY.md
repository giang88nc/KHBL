# Nhận diện chứng từ IN trong ngày (07/10/2026)

- Nguồn chung: `ma_chung_tu_ck.nhan_dien`. `money_in.codes` gọi nguồn này, không còn regex nghiệp vụ riêng.
- HĐ/cọc: 12 số YYMMDD + 6 số thứ tự (hoặc dạng có gạch); phần ngày phải bằng ngày giao dịch ngân hàng.
- Số gắn vào tiền tố ngân hàng/ví (MOMO, FT, ZP...) được bỏ qua bằng `bo_so_dinh_chu`. Số độc lập có ngày khác cũng được bỏ qua.
- Cầm đồ: giữ mã 14 số YYMM + mã phiếu + mã phiên; mã không chứa ngày nên ngày được xác minh bằng phiên nguồn và thời gian ngân hàng. Cửa sổ 3 giờ của cầm đồ được giữ.
- Hóa đơn bán và QR dùng số chứng từ gốc của phiếu cọc chỉ nhận giao dịch đúng ngày chứng từ.
- Với cọc bổ sung, nhân viên cập nhật tổng cọc, tìm lại đúng mã TDC và có thể tạo QR mới cho số còn chờ. Hệ thống giữ nguyên TrnID và BillCode gốc. Mỗi QR bổ sung có mã 12 số theo ngày cấp, dùng dải 999999 về 900000, bỏ qua mã đã có và giữ chỗ bằng khóa duy nhất. Chỉ nhận mã QR số đúng ngày, từ lúc tạo QR, khớp ngân hàng và tài khoản.
- Với phiếu lập hoặc tăng cọc qua ô tổng mới, có thể chuyển nhiều lần bằng nội dung chứa mã phiếu TDC duy nhất, kể cả khác ngày, đến tài khoản đang bật. Luồng này dùng chung sổ biên nhận với QR. Phiếu cũ được tăng cọc chỉ bắt đầu dò theo mã từ ngày tăng, các biên nhận đã xác minh vẫn được cộng vào CK.
- Tiền đã xác minh được cộng dồn theo biên nhận duy nhất. Tổng cọc do nhân viên xác nhận. Khi đối soát, CardPay bằng tổng chuyển khoản đã khớp và CashPay bằng tổng cọc trừ CardPay. Có xung đột hoặc thiếu bằng chứng thì dừng, không tự sửa lịch sử.
- Giữ kiểm tra ngân hàng, tài khoản, số tiền, tổng nhận không vượt tổng phiếu, chứng từ đã dùng và chống ghi trùng.
- Nếu có hơn một mã chứng từ đủ điều kiện trong ngày: trạng thái review và thông báo rõ nguyên nhân, không hiện chờ ngân hàng vô hạn.
- Không thay đổi chức năng tìm mã HĐ mọi thời gian trong money-in.
- Ca 31756: nội dung có `150528383455` (MoMo / 28-05-2015) và `261007000121` (07-10-2026). Chỉ mã thứ hai đủ điều kiện với ngày ngân hàng 07-10-2026.
