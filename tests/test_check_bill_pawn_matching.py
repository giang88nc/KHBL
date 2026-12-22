import datetime as dt
from unittest.mock import patch
from types import SimpleNamespace
from django.test import SimpleTestCase
from apps.pos import check_bill as B


class PawnBankMatchingTests(SimpleTestCase):
    def payment(self, **changes):
        row = dict(id=8123, happened_at=dt.datetime(2026, 10, 16, 14, 9), operation_id=1,
                   employee_name="An", sku="KH22610021278", customer_snapshot={},
                   direction="OUT", ck=15000000, reconciliation_state="RECONCILED",
                   payment_ref="26100227908080", log_id=8080)
        return dict(row, **changes)

    def bank(self, **changes):
        return dict(dict(id=33571, direction="out", trans_amount=15000000,
                         ma_chung_tu="261016008080", transaction_time="2026-10-16 14:24:24", description=""), **changes)

    def run_report(self, payments, banks, logs=()):
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def execute(self, sql, params):
                rows = payments if sql.startswith("SELECT p.id") else banks if sql.startswith("SELECT id, direction") else logs
                self.rows = rows
                self.description = [(k,) for k in rows[0]] if rows else []
            def fetchall(self): return [tuple(r.values()) for r in self.rows]
        with patch.object(B, "connection", SimpleNamespace(cursor=Cursor)):
            return B.ck_cam_do(dt.date(2026, 10, 16))

    def test_actual_outgoing_reference_mismatch_matches_once(self):
        rows = self.run_report([self.payment()], [self.bank()])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["trang_thai"], "khop")
        self.assertEqual(rows[0]["ma_ct"], "261016008080")
        self.assertEqual(rows[0]["nhan"], 15000000)

    def test_different_amount_still_warns(self):
        rows = self.run_report([self.payment()], [self.bank(trans_amount=14000000)])
        self.assertEqual(rows[0]["trang_thai"], "lech")

    def test_no_bank_notification_still_waits(self):
        self.assertEqual(self.run_report([self.payment()], [])[0]["trang_thai"], "cho")

    def test_alias_does_not_apply_to_incoming(self):
        self.assertEqual(B.ma_ck_cam_do(self.payment(direction="IN")), {"26100227908080"})

    def test_fallback_checks_actual_bank_allocation_before_cash_warning(self):
        def log(ck):
            return dict(id=8080, operation_id=1, employee_name="An", sku="KH22610021278",
                        customer_snapshot={}, ck_in=0, ck_out=ck)
        self.assertEqual(self.run_report([], [self.bank()], [log(15000000)])[0]["trang_thai"], "khop")
        self.assertEqual(self.run_report([], [self.bank()], [log(0)])[0]["trang_thai"], "ghi_tm")


class PawnKpiTests(SimpleTestCase):
    def test_operations_cash_and_bank_directions_are_separate(self):
        def session(id, operation, total, cash, card, received, outgoing=False, void=False):
            return dict(id=id, ma=str(id), nghiep_vu=operation, gio="12:00", nv="An", tong=total,
                        tien_mat=cash, ck=card, thu_khach=received, ra_tien=outgoing, huy=void)
        rows = [session(1, "Cầm mới", 1000, 500, 500, None, True),
                session(2, "Cầm thêm", 200, 200, 0, None, True),
                session(3, "Gia hạn", 100, 40, 60, 50),
                session(4, "Trả bớt", 300, 300, 0, 0),
                session(5, "Chuộc đồ", 500, 0, 500, 0),
                session(6, "Báo mất", 25, 25, 0, 25),
                session(7, "Cầm mới", 9000, 9000, 0, None, True, True)]
        bank = [dict(nhan=560, ra_tien=False), dict(nhan=500, ra_tien=True),
                dict(nhan=0, ck=900, ra_tien=False)]
        totals = B.thong_ke_cam_do(rows, bank)
        self.assertEqual(totals["chi"], 1200)
        self.assertEqual(totals["thu"], 900)
        self.assertEqual(totals["tien_mat"], 365)
        self.assertEqual(totals["ck"], 560)
        self.assertEqual(totals["thu_khach"], 75)
        self.assertEqual(totals["thieu_tm"], -300)
        self.assertEqual((totals["ck_vao"], totals["ck_ra"], totals["ck_rong"]), (560, 500, 60))

    def test_empty_totals(self):
        self.assertTrue(all(v == 0 for v in B.thong_ke_cam_do([], []).values()))
