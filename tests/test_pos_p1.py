"""Kiểm tra gợi ý, đọc cọc và phản hồi từng phần của màn bán, không gọi PMV thật."""
import re
from unittest.mock import Mock, patch

from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory, SimpleTestCase
from django.urls import resolve

from apps.pos import ban_coc, cart, ck_tra_khach, don, services, views


class SalesSuggestionsTests(SimpleTestCase):
    def test_only_suggestions_skip_points_and_keep_params_and_order(self):
        c = Mock()
        with patch.object(services, "client", return_value=c):
            for query in ("1234", "Đỗ", "L'O", "09%", "090 123 4567", "123456789", "012345678901"):
                services.tim_khach(query)
                old, values = c.query.call_args.args
                services.tim_khach(query, suggestions=True)
                sql, args = c.query.call_args.args
                self.assertIn("I_DIEMTICHLUY", old)
                self.assertNotIn("I_DIEMTICHLUY", sql)
                self.assertIn("c.Active = '1' AND c.CustID <> ?", sql)
                self.assertEqual(args, values)
                self.assertEqual(sql.count("?"), len(args))
                self.assertTrue(sql.endswith("ORDER BY c.LastTradingDate DESC, c.CustName"))
                if query == "090 123 4567":
                    self.assertIn("SELECT TOP 1 p.CustID", sql)
                    self.assertIn("DATALENGTH(p.GhiChu3)>20", sql)
                    self.assertIn("DATALENGTH(p.Phone)>10", sql)
                    self.assertIn("ELSE 2 END, p.CustID", sql)
                if query == "1234":
                    self.assertEqual(sql.count(" LIKE "), 6)
                if query in ("L'O", "09%", "Đỗ"):
                    self.assertNotIn("CONVERT", sql)
            c.query.return_value = []
            services.khach_theo_id("CU1")
            self.assertIn("I_DIEMTICHLUY", c.query.call_args.args[0])
        c.call.assert_not_called()

    def test_qr_requires_matching_id_and_one_phone_selection(self):
        code = "012345678901"
        request = RequestFactory().get("/", {"q": code + "||QA|"})
        row = dict(CustID="CU1", CustName="QA", CMND=code, Phone="0900000000")
        for rows, auto in (([row], True), ([row, dict(row, CustID="CU2")], False),
                           ([dict(row, CMND="000000000000")], False),
                           ([dict(row, GhiChu3="0900000001")], False)):
            with patch.object(services, "tim_khach", return_value=rows) as lookup:
                result = views.ban_tim_khach(request).content.decode()
            lookup.assert_called_once_with(code, limit=50, suggestions=True)
            self.assertEqual('htmx.ajax("POST"' in result, auto)


class SalesPartsTests(SimpleTestCase):
    def setUp(self):
        self.cart = cart._rong()
        self.cart.update(trn_id="TRB1", status="W", bill_code="TEST",
                         ban=[dict(tien="900000", row=dict(ProductCode="SP1", GoldCode="18K", GoldReal="10", PriceUnit="L"))])
        self.staff = [{"EmpID": "1", "EmpName": "An"}]
        self.img = {k: {"slot": k, "src": ""} for k in ("bhinh1", "bhinh2", "bqr")}
        for obj, key, value in (
            (views, "_phien", dict(user_id="u", till_id="k")), (services, "nhan_vien_ban", (self.staff, 240)),
            (services, "loai_de", []), (views.QR, "active_banks", []), (views.QR, "default_bank_id", ""),
            (don, "don_treo", []), (ck_tra_khach, "anh_o", self.img), (ck_tra_khach, "tk_tiem_mac_dinh", ""),
            (views, "_coc_sp", {}),
        ):
            self.enterContext(patch.object(obj, key, return_value=value))
        self.sync = self.enterContext(patch.object(don, "dong_bo", return_value=None))
        for name in ("pmv_call", "pmv_read"):
            self.enterContext(patch.object(views.gateway, name, side_effect=AssertionError(name)))
        self.versions = "initial"
        self.versions = ",".join(re.findall('data-pos-v="([^"]+)"', self.run_oob("dat/")))
        self.sync.reset_mock()

    def req(self, path, data=None):
        r = RequestFactory().post("/banle/ban-hang/" + path, data or {}, HTTP_X_POS_PARTS=self.versions)
        r.resolver_match = resolve(r.path)
        r.session = SessionStore()
        r.session[cart.KEY] = self.cart
        return r

    def run_oob(self, path, fields=None, extra=None):
        return views._pos_oob(self.req(path, fields), extra).content.decode()

    def parts(self, html):
        self.assertIn('id="toast-root"', html)
        self.assertIn('id="pos-in"', html)
        return set(re.findall('id="pos-(info|ban|doi|tong|foot|staff)"', html))

    def test_staff_change_uses_existing_save_and_refreshes_only_info(self):
        r = self.req("dat/", {"emp": "1"})
        result = views.ban_dat(r).content.decode()
        self.sync.assert_called_once_with(r)
        self.assertEqual(self.parts(result), {"info"})
        self.assertIn('data-exclude-id="1"', result)
        self.assertEqual(cart.get(r)["emp"], "1")

    def test_total_scan_exchange_price_and_photo_dependencies(self):
        self.cart["bot"] = "3000"
        self.assertEqual(self.parts(self.run_oob("dat/", {"bot": "3000"})), {"tong"})
        self.cart["ban"].append(dict(tien="500000", row=dict(ProductCode="SP2", GoldCode="18K", GoldReal="40", PriceUnit="L")))
        self.assertEqual(self.parts(self.run_oob("quet/")), {"ban", "doi", "tong"})
        self.cart["ban"].pop()
        self.cart["bot"] = "0"
        self.img["bhinh1"]["src"] = "/image?v=2"
        self.assertEqual(self.parts(self.run_oob("anh/len/")), {"doi"})
        self.img["bhinh1"]["src"] = ""
        with patch.object(services, "loai_de", return_value=[{"GoldCode": "D18K", "BuyRate": 5000}]):
            self.assertIn("doi", self.parts(self.run_oob("dat/")))

    def test_full_response_on_errors_checkout_other_bill_and_legacy_client(self):
        full = {"info", "ban", "doi", "tong", "foot"}
        for path in ("thanh-toan/", "mo/", "moi/"):
            self.assertEqual(self.parts(self.run_oob(path)), full)
        self.sync.return_value = "Lỗi giả lập"
        self.assertEqual(self.parts(self.run_oob("dat/")), full)
        self.sync.return_value = None
        self.cart["trn_id"] = "TRB2"
        self.assertEqual(self.parts(self.run_oob("dat/")), full)
        self.versions = ""
        self.assertEqual(self.parts(self.run_oob("dat/")), full)

    def test_reloads_full_customer_and_keeps_choice_of_secondary_phone(self):
        row = dict(CustID="CU1", CustCode="A", CustName="QA", Phone="0900000000", GhiChu2="0911111111", Diem=15)
        r = self.req("dat/", {"cust_id": "CU1", "document_phone": "0911111111"})
        with patch.object(services, "khach_theo_id", return_value=row) as lookup, \
                patch.object(services, "client", return_value=Mock(target="kk")), \
                patch.object(ban_coc, "phieu_cho", return_value=[]):
            result = views.ban_dat(r).content.decode()
        lookup.assert_called_once_with("CU1")
        self.assertIn("info", self.parts(result))
        self.assertEqual(cart.get(r)["cust"]["phone"], "0911111111")
        self.assertEqual(cart.get(r)["cust"]["diem"], "15")

    def test_deposit_open_reuses_only_display_read_in_same_request(self):
        self.cart["cust"] = {"id": "CU1", "name": "An"}
        with patch.object(services, "client", return_value=Mock(target="kk")), \
                patch.object(ban_coc, "phieu_cho", return_value=[]) as lookup:
            for i in (1, 2):
                result = views.ban_coc(self.req("coc/", {"mo": "1"})).content.decode()
                self.assertIn("tong", self.parts(result))
                self.assertEqual(lookup.call_count, i)
