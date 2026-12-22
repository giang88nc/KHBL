"""Danh sách tài khoản trên màn bán chỉ được đọc khi có ô chọn tài khoản nhận."""
from unittest.mock import patch

from django.template.loader import render_to_string
from django.test import RequestFactory, SimpleTestCase

from apps.pos import bill, cart, ck_tra_khach as CK, don, services, views, vietqr as QR


class SalesBankListTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().get("/banle/ban-hang/")
        self.g = cart._rong()
        self.g.update(trn_id="TEST", bill_code="TEST", status="W", pay_method="bank",
                      ban=[{"tien": "900000", "row": {}}])
        self.request.session = {cart.KEY: self.g}
        for obj, name, value in (
            (views, "_phien", {"user_id": "u", "till_id": "t"}),
            (services, "nhan_vien_ban", ([], 0)), (services, "loai_de", []),
            (don, "don_treo", []), (views, "_coc_sp", {}), (CK, "anh_o", {}),
            (CK, "qr_in_hien", (None, "")), (CK, "qr_in_tinh_trang", {"con_lai": None}),
            (CK, "bang_chung", []),
        ):
            self.enterContext(patch.object(obj, name, return_value=value))
        for name in ("pmv_read", "pmv_call"):
            self.enterContext(patch.object(views.gateway, name, side_effect=AssertionError(name)))
        self.banks = [{"id": 1}, {"id": 2, "bank_number": QR.DEFAULT_BANK_NUMBER},
                      {"id": 3, "type": "TK CTY"}, {"id": 4, "type": "cty"}]
        self.active = self.enterContext(patch.object(QR, "active_banks", return_value=self.banks))

    def total_html(self):
        ctx = views._ctx_pos(self.request)
        self.assertEqual(ctx["t"], cart.tong_cua(self.g))
        return render_to_string("pos/_ban_tong.html", ctx, request=self.request)

    def test_no_shop_accounts_for_cash_card_zero_or_outgoing_transfer(self):
        for method in ("cash", "card"):
            self.g["pay_method"] = method
            self.assertNotIn('name="bank_id"', self.total_html())
        self.g.update(pay_method="bank", ban=[])
        self.assertNotIn('name="bank_id"', self.total_html())
        self.g.update(doi=[{"tien": "900000", "row": {}}])
        self.assertIn('name="ck_bank"', self.total_html())
        self.active.assert_not_called()

    def test_one_fresh_read_per_form_and_unchanged_selection_order(self):
        for selected, banks, expected in (
            ("1", self.banks, 1), ("", self.banks, 3), ("", self.banks[:2], 2),
            ("", self.banks[:1], 1), ("", [], None),
        ):
            with self.subTest(selected=selected, expected=expected):
                self.active.reset_mock()
                self.active.return_value = banks
                self.g["bank_id"] = selected
                html = self.total_html()
                self.active.assert_called_once_with()
                if expected is None:
                    self.assertIn("chưa có TK nhận", html)
                else:
                    self.assertIn(f'<option value="{expected}" selected>', html)
                self.assertEqual(self.g["bank_id"], selected)

    def test_pending_does_not_ask_for_another_transfer_or_confirm_early(self):
        self.g.update(status=bill.CHOT_ROI)
        CK.qr_in_tinh_trang.return_value = {
            "pending": True, "da_nhan": 0, "con_lai": 900000,
            "ds": [{"pk": 1, "status": "ready", "amount": 900000, "checked": False}],
        }
        for cash in ("900000", "0"):
            with self.subTest(cash=cash):
                self.g["kk_tien"] = {"trn": "TEST", "cash": cash, "card": str(900000-int(cash)),
                                     "pay": "900000", "luc": "10:00"}
                html = self.total_html()
                self.assertIn("Đang đồng bộ chứng từ. Không chuyển lại tiền.", html)
                for wrong in ("ĐÃ XÁC NHẬN XONG", "chờ khách chuyển", "pg-ckin__qrbtn", "đã xác nhận trực tiếp"):
                    self.assertNotIn(wrong, html)
        CK.qr_in_hien.assert_not_called()

    def test_settled_invoice_shows_proof_then_reloads_accounts_if_reopened(self):
        self.g.update(status=bill.CHOT_ROI, kk_tien={
            "trn": "TEST", "cash": "0", "card": "900000", "pay": "900000", "luc": "10:00",
        })
        self.assertIn("ĐÃ XÁC NHẬN XONG", self.total_html())
        self.active.assert_not_called()
        self.g["kk_tien"].update(cash="100000", card="800000")
        self.assertIn('name="bank_id"', self.total_html())
        self.active.assert_called_once_with()

    def test_standalone_defaults_still_query_fresh_accounts(self):
        self.assertEqual(CK.tk_tiem_mac_dinh(), 3)
        self.active.return_value = self.banks[:2]
        self.assertEqual(CK.tk_tiem_mac_dinh(), 2)
        self.active.return_value = []
        self.assertIsNone(QR.default_bank_id())
        self.assertEqual(self.active.call_count, 3)
