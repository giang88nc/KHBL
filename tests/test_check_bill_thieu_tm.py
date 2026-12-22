from decimal import Decimal
from unittest.mock import patch
import datetime as dt

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from apps.pos import check_bill as CB


class MissingCashTests(SimpleTestCase):
    def row(self, trn, cash, thu, **extra):
        return CB._dong(dict(TrnID=trn, BillCode=trn, CashPay=cash, ThuKhach=thu,
                            PayAmount=200, CardPay=20, EmpName="Nguyễn Văn An", **extra))

    def test_exact_filter_and_signed_difference(self):
        rows = [self.row("missing", 100, 60), self.row("extra", 100, 110),
                self.row("equal", 100, 100), self.row("zero", 0, 50),
                self.row("negative", -100, 0), self.row("null", None, 0)]
        report = CB.thieu_tien_mat(rows)
        self.assertEqual([r["trn_id"] for r in report["dong"]], ["missing", "extra"])
        self.assertEqual([r["thieu_tm"] for r in report["dong"]], [Decimal(-40), Decimal(10)])
        self.assertEqual((report["tong"], report["cash"], report["thu"]), (-30, 200, 170))
        self.assertEqual(report["thieu"], -40)
        self.assertEqual(report["tra_khach"], 10)
        self.assertEqual([r["trn_id"] for r in report["am"]["dong"]], ["missing"])
        self.assertEqual([r["trn_id"] for r in report["duong"]["dong"]], ["extra"])
        self.assertEqual(report["am"]["tong"], -40)
        self.assertEqual(report["duong"]["tong"], 10)
        self.assertEqual(report["tong"], report["thieu"] + report["tra_khach"])
        self.assertNotIn("thieu_tm", rows[0])

    def test_unrecorded_cash_and_deposit_use_normalized_thu_khach(self):
        rows = [self.row("retail", 100, None),
                self.row("deposit", 100, 0, source_type="DEPOSIT", Description='{"TienKhachTraThuc": 75}')]
        report = CB.thieu_tien_mat(rows)
        self.assertEqual(report["tong"], -125)
        self.assertEqual(report["so"], 2)

    def test_checked_invoice_is_included_and_popup_has_employee_and_totals(self):
        rows = [dict(self.row("HD1", 100, 70), da_kiem=True)]
        report = CB.thieu_tien_mat(rows)
        self.assertEqual(report["so"], 1)
        html = render_to_string("pos/_check_bill_thieu_tm.html", {"thieu_tm": report, "ngay": dt.date(2026, 10, 16)})
        for text in ("HD1", "Nguyễn Văn An", "THU KHÁCH", "CashPay", "CardPay", "−30", "16/10/2026", "TIỀN TRẢ KHÁCH"):
            self.assertIn(text, html)
        self.assertIn('aria-labelledby="cb-thieu-tm-title"', html)

    def test_each_popup_only_renders_its_sign_and_totals(self):
        report = CB.thieu_tien_mat([self.row("AM", 100, 60), self.row("DUONG", 100, 110)])
        for key, own, other, amount in (("am", "AM", "DUONG", "−40"), ("duong", "DUONG", "AM", "10")):
            html = render_to_string("pos/_check_bill_thieu_tm.html", {"thieu_tm": report[key]})
            self.assertIn('>' + own + '<', html)
            self.assertNotIn('>' + other + '<', html)
            self.assertIn(amount, html)
            self.assertEqual(report[key]["so"], 1)

    def test_empty_report_and_daily_report_integration(self):
        self.assertEqual(CB.thieu_tien_mat([])["tong"], Decimal(0))
        self.assertEqual(CB.thieu_tien_mat([])["thieu"], Decimal(0))
        self.assertEqual(CB.thieu_tien_mat([])["tra_khach"], Decimal(0))
        with patch.object(CB, "hd_trong_ngay", return_value=[self.row("HD1", 100, 60)]), \
             patch.object(CB, "ck_nhan", return_value={}), \
             patch.object(CB.CheckBill.objects, "filter") as query:
            query.return_value.order_by.return_value = []
            report = CB.bang_ngay(object(), dt.date(2026, 10, 16))
        self.assertEqual(report["thieu_tm"]["tong"], -40)
        self.assertEqual(len(report["thieu"]), 1)


class PawnMissingCashTests(SimpleTestCase):
    def session(self, id, cash, thu, **extra):
        return dict(id=id, ma="KH2261000001", nghiep_vu="Gia hạn", gio="10:30", nv="An",
                    tong=200, tien_mat=cash, ck=20, thu_khach=thu,
                    huy=extra.get("huy", False), ra_tien=extra.get("ra_tien", False))

    def test_incoming_only_split_by_sign_and_exclude_void_outgoing(self):
        report = CB.tien_mat_cam_do([
            self.session(1, 100, 60), self.session(2, 100, 120), self.session(3, 100, 100),
            self.session(4, 100, 0, huy=True), self.session(5, 100, None, ra_tien=True),
            self.session(6, 0, 50), self.session(7, 100, 10, ra_tien=True)])
        self.assertEqual(report["thieu"], -40)
        self.assertEqual(report["tra_khach"], 20)
        self.assertEqual([r["session_id"] for r in report["am"]["dong"]], [1])
        self.assertEqual([r["session_id"] for r in report["duong"]["dong"]], [2])

    def test_pawn_popup_identifies_session_and_employee(self):
        report = CB.tien_mat_cam_do([self.session(12, 100, 60)])
        html = render_to_string("pos/_check_bill_thieu_tm.html", {
            "thieu_tm": report["am"], "modal_id": "cb-cd-thieu-tm", "modal_pawn": True})
        for text in ('id="cb-cd-thieu-tm"', "MÃ PHIẾU / PHIÊN", "#12", "Gia hạn", "An", "1 phiên"):
            self.assertIn(text, html)
        self.assertNotIn("Gồm cả phiếu đã kiểm", html)
