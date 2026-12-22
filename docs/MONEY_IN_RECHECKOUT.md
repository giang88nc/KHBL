# Sửa HĐ đã nhận chuyển khoản và thu thêm

## Phân bổ khi thanh toán lại

- Mở sửa trên KK gọi T_TILL_TXN_Del, đặt CashPay/CardPay về 0. Proc Upd giữ nguyên ngày/giờ lập.
- Sau khi lưu tổng mới, trước Complete, áp lại toàn bộ MoneyFlowBankReceipt trạng thái applied thuộc đúng TrnID/BillCode, không phụ thuộc lựa chọn cash/bank/mixed trên form.
- CardPay = tổng CK đã xác minh; CashPay = PayAmount mới trừ CardPay.
- Nếu CK vượt tổng mới, dừng chốt để đối soát. Nếu còn source write pending, chờ đồng bộ; không ghi đè tiền đang xử lý.
- Khoản ngân hàng đã nhận được giữ nguyên, không bỏ checked và không nhận lại lần thứ hai.

## QR thu thêm

- Kiểm tra trùng trong cùng HĐ, theo ngân hàng/tài khoản nhận và số tiền. Khác tài khoản hoặc số tiền không bị chặn bởi quy tắc trùng.
- Tất cả QR trùng trước đó phải success mới tạo thêm. Ready/superseded/cancelled chưa xác minh đều chặn và trả cảnh báo; không tạo bản ghi mới.
- QR mới có qr_key riêng (UUID), mặc dù payload VietQR có thể giống nhau.
- received_before lưu tổng CK của HĐ khi tạo; received_account_before lưu tổng đã nhận trên tài khoản/ngân hàng tương ứng.
- QR mới chỉ success khi có thêm số tiền applied trên đúng ngân hàng/tài khoản vượt mốc received_account_before đủ amount; tiền cũ không xác nhận QR mới.
- QR ready/superseded được đánh dấu success từ bằng chứng applied. QR cũ trước migration giữ cách kiểm mốc received_before; lịch sử success không sửa lại.
- Mỗi chứng từ có khóa bank_identity/notification_id chống nhận trùng, tổng CK được cộng dồn và không vượt tổng HĐ.

## Xác nhận tiền mặt

- Khi tổng hoặc phân bổ TM/CK thay đổi, xóa xác nhận tiền mặt trên money_flow ngay, đặt requires_confirmation.
- Job bổ sung KK không tự khôi phục xác nhận cũ. Người dùng lưu lại popup HĐ mới xác nhận lại phần tiền mặt hiện tại.
- Snapshot xác nhận mới ghi kèm expected_amount/cash_amount để việc đọc phát hiện phân bổ đã đổi.

## SQL

Migration 0055 thêm received_account_before (DECIMAL(18,3), NULL) vào money_flow_payment. NULL dùng cho lịch sử cũ. Không sửa bảng bank_notifications hoặc bằng chứng cũ khi nâng cấp.

Không thực hiện thanh toán thử trên dữ liệu thật trong lần triển khai này.
