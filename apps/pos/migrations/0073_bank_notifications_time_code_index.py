"""2 chỉ mục cho bank_notifications (GĐ duyệt 22/12/2026 — Đợt 1 tối ưu CHECK BILL).

- transaction_time: mọi truy vấn "trong ngày" (CHECK BILL dò phiếu / dò cầm đồ, Chốt ngày, thâu, …) đang quét
  cả bảng ~48 nghìn dòng; đo trên bản sao tạm: 14–26 ms → 0,3–0,4 ms.
- bill_code_raw: truy vấn cũ của trang mobile/CHECK BILL (receipts_by_flow) lọc theo cột này: 17–76 ms → ~1 ms.

Chỉ MySQL (bảng webhook có sẵn, không do Django quản). Tạo trực tuyến ALGORITHM=INPLACE, LOCK=NONE — bảng vẫn
đọc/ghi bình thường; chờ khóa siêu dữ liệu tối đa 10 giây rồi báo lỗi (không xếp hàng chặn webhook).
Chạy được nhiều lần: chỉ mục đã có thì bỏ qua.
"""
from django.db import migrations

CHI_MUC = (('khbl_bn_transaction_time', 'transaction_time'), ('khbl_bn_bill_code_raw', 'bill_code_raw'))


def _co_san(cur):
    cur.execute("SELECT DISTINCT index_name FROM information_schema.statistics "
                "WHERE table_schema = DATABASE() AND table_name = 'bank_notifications'")
    return {r[0] for r in cur.fetchall()}


def them(apps, schema_editor):
    if schema_editor.connection.vendor != 'mysql':
        return
    with schema_editor.connection.cursor() as cur:
        thieu = [(ten, cot) for ten, cot in CHI_MUC if ten not in _co_san(cur)]
        if not thieu:
            return
        cur.execute('SET SESSION lock_wait_timeout = 10')
        cur.execute('ALTER TABLE bank_notifications '
                    + ', '.join(f'ADD INDEX {ten} ({cot})' for ten, cot in thieu)
                    + ', ALGORITHM=INPLACE, LOCK=NONE')


def bo(apps, schema_editor):
    if schema_editor.connection.vendor != 'mysql':
        return
    with schema_editor.connection.cursor() as cur:
        co = [ten for ten, _ in CHI_MUC if ten in _co_san(cur)]
        if co:
            cur.execute('SET SESSION lock_wait_timeout = 10')
            cur.execute('ALTER TABLE bank_notifications ' + ', '.join(f'DROP INDEX {ten}' for ten in co)
                        + ', ALGORITHM=INPLACE, LOCK=NONE')


class Migration(migrations.Migration):
    dependencies = [('pos', '0072_customer_search')]
    operations = [migrations.RunPython(them, bo)]
