"""Hủy phiếu bán và đối soát cục bộ. Mọi tương tác PMV đều dùng dữ liệu giả."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.contrib.sessions.backends.signed_cookies import SessionStore
from django.db import DatabaseError
from django.test import RequestFactory, TestCase

from apps.pos import cart, don, gold_bill as GB, views
from apps.pos.models import GoldBill, MoneyFlow, MoneyFlowBankReceipt


class DraftRepairTests(TestCase):
    def setUp(self):
        self.today = dt.date.today()
        self.kk = SimpleNamespace(target="kk", query=Mock(return_value=[]))
        self.enterContext(patch.object(don.S, "client", return_value=self.kk))
        self.enterContext(patch.object(don, "phien", return_value={"user_id": "TEST"}))
        self.huy = self.enterContext(patch.object(don.B, "huy", return_value=True))
        self.bill = self.make_bill("TRB1")
        self.flow = self.make_flow(self.bill)
        self.req = SimpleNamespace(session=SessionStore())
        g = cart._rong()
        g.update(trn_id=self.bill.trn_id, bill_code=self.bill.bill_code, status="W")
        cart.save(self.req, g)
        cart.them_ban(self.req, 120000, {"ProductCode": "SP1"})
        g.update(_fp=don.van_tay(g), _fp_kk=don.van_tay_kk(g))
        cart.xoa_ban(self.req, "SP1")

    def make_bill(self, trn_id, **kw):
        return GoldBill.all_objects.create(
            trn_id=trn_id, bill_code="B-" + trn_id, trn_date=self.today,
            tong=120000, items=[{"ma": "SP1"}], so_lan_in=2, **kw)

    def make_flow(self, bill, **kw):
        return MoneyFlow.objects.create(
            source_id=bill.trn_id, source_bill_code=bill.bill_code, service="RETAIL",
            source_type="gold_bill_retail", direction="IN", source_status=bill.status,
            expected_amount=120000, cash_amount=119900, bank_amount=100,
            business_date=self.today, source_snapshot={"tender": {"exact": True}}, **kw)

    def assert_deleted(self, expected):
        self.bill.refresh_from_db()
        self.flow.refresh_from_db()
        self.assertEqual(self.bill.is_del, expected)
        self.assertEqual(self.flow.is_void, expected)
        self.assertEqual(self.flow.payment_status, "void" if expected else "waiting")

    def test_last_product_closes_only_its_flow_preserving_evidence(self):
        other = self.make_flow(self.bill, flow_role="other")
        receipt = MoneyFlowBankReceipt.objects.create(
            flow=self.flow, notification_id=1, bank_identity="test", amount=100)
        self.assertIsNone(don.dong_bo(self.req))
        self.assertIsNone(don.dong_bo(self.req))
        self.huy.assert_called_once_with("TRB1", user_id="TEST", c=self.kk)
        self.assertEqual(cart.get(self.req)["trn_id"], "")
        self.assert_deleted(True)
        self.assertEqual((self.bill.tong, self.bill.items, self.bill.so_lan_in), (120000, [{"ma": "SP1"}], 2))
        self.assertEqual((self.flow.cash_amount, self.flow.bank_amount), (119900, 100))
        self.assertEqual(self.flow.source_snapshot, {"tender": {"exact": True}})
        receipt.refresh_from_db()
        self.assertEqual((receipt.amount, receipt.status), (100, "applied"))
        other.refresh_from_db()
        self.assertFalse(other.is_void)

    def test_already_missing_on_kk(self):
        self.huy.return_value = False
        self.assertIsNone(don.dong_bo(self.req))
        self.assert_deleted(True)

    def test_removing_last_exchange_line(self):
        cart.them_doi(self.req, 120000, {"GoldCode": "D18K", "TotalGoldWeight": 1})
        g = cart.get(self.req)
        g.update(_fp=don.van_tay(g), _fp_kk=don.van_tay_kk(g))
        cart.xoa_doi(self.req, 0)
        self.assertIsNone(don.dong_bo(self.req))
        self.assert_deleted(True)

    def test_failed_delete_keeps_draft_and_flow(self):
        self.huy.side_effect = RuntimeError("KK từ chối")
        self.assertIn("KK từ chối", don.dong_bo(self.req))
        self.assertEqual(cart.get(self.req)["trn_id"], "TRB1")
        self.assert_deleted(False)

    def test_local_failure_rolls_back_both_flags_without_retrying_pmv(self):
        with patch.object(MoneyFlow.objects, "filter", side_effect=DatabaseError("test")), \
                self.assertLogs(GB.logger, level="ERROR"):
            self.assertIsNone(don.dong_bo(self.req))
        self.assert_deleted(False)
        self.assertEqual(cart.get(self.req)["trn_id"], "")
        self.assertIsNone(don.dong_bo(self.req))
        self.huy.assert_called_once()

    def test_wrong_target_bill_code_or_draft_status(self):
        sandbox = self.make_bill("TRB1", target="sandbox")
        self.kk.target = "sandbox"
        self.assertIsNone(don.dong_bo(self.req))
        sandbox.refresh_from_db()
        self.assertTrue(sandbox.is_del)
        self.assertFalse(GB.danh_dau_xoa_ban("TRB1", target="kk", bill_code="OLD"))
        GoldBill.objects.filter(pk=self.bill.pk).update(status="C")
        self.assertFalse(GB.danh_dau_xoa_ban("TRB1", target="kk", bill_code=self.bill.bill_code, don_cho=True))
        self.assert_deleted(False)
        self.assertTrue(GB.danh_dau_xoa_ban("TRB1", target="kk", bill_code=self.bill.bill_code))
        self.assert_deleted(True)

    def test_admin_only_voids_on_bill_delete_not_reopen(self):
        GoldBill.objects.filter(pk=self.bill.pk).update(status="C")
        header = {"TrnID": "TRB1", "BillCode": self.bill.bill_code, "IsDel": "0", "Status": "C"}
        self.enterContext(patch.object(views, "_passcode_dung", return_value=True))
        self.enterContext(patch.object(views, "_co_fullcontrol_hoa_don", return_value=True))
        self.enterContext(patch.object(views, "_phien", return_value={"user_id": "TEST"}))
        self.enterContext(patch.object(views, "_doc_hd_kk", return_value=(self.kk, header, "TRN_RT_BUYSELL")))
        self.enterContext(patch.object(views.B, "mo_lai"))
        for action in ("thanh_toan", "hoa_don"):
            req = RequestFactory().post("/banle/hoa-don/huy/", {
                "trn_id": "TRB1", "loai": "BAN_DOI", "action": action, "passcode": "test"})
            self.assertEqual(views.hoa_don_huy(req).status_code, 204)
            self.assert_deleted(action == "hoa_don")
        self.huy.assert_called_once()

    def test_job_only_reconciles_retail_buy_sell_for_its_target(self):
        others = [self.make_bill("TBG1"), self.make_bill("TRB2", bill_kind="deposit"),
                  self.make_bill("TRB3", bill_kind="other"), self.make_bill("TRB1", target="sandbox")]
        self.assertEqual(GB.doi_soat_hom_nay(self.kk)["xoa"], 1)
        self.assert_deleted(True)
        self.assertEqual(self.kk.query.call_args.args[1], ("TRB1",))
        self.assertEqual(GB.doi_soat_hom_nay(self.kk)["xoa"], 0)
        for other in others:
            other.refresh_from_db()
            self.assertFalse(other.is_del)

    def test_moved_to_another_date_is_not_deleted(self):
        self.kk.query.side_effect = [[], [{"TrnID": "TRB1"}]]
        self.assertEqual(GB.doi_soat_hom_nay(self.kk)["xoa"], 0)
        self.assert_deleted(False)

    def test_failed_verification_does_not_delete(self):
        self.kk.query.side_effect = [[], TimeoutError("KK")]
        with self.assertRaises(TimeoutError):
            GB.doi_soat_hom_nay(self.kk)
        self.assert_deleted(False)

    @patch.object(don.B, "doc", return_value=None)
    def test_single_refresh_confirms_missing_header_and_excludes_nonretail(self, doc):
        self.make_bill("TRB2", bill_kind="deposit")
        for trn in ("TBG1", "TRB2"):
            self.assertIsNone(GB.lam_tuoi_tu_kk(trn, self.kk))
        doc.assert_not_called()
        self.kk.query.side_effect = [[{"IsDel": "0"}], [], []]
        self.assertFalse(GB.lam_tuoi_tu_kk("TRB1", self.kk).is_del)
        self.assert_deleted(False)
        self.assertTrue(GB.lam_tuoi_tu_kk("TRB1", self.kk).is_del)
        self.assert_deleted(True)

    def test_refresh_preserves_existing_record_on_id_or_bill_code_mismatch(self):
        with self.assertLogs(GB.logger, level="WARNING"):
            for row in ({"trn_id": "TRB2"}, {"trn_id": "TRB1", "bill_code": "DIFFERENT"}):
                self.assertIsNone(GB.lam_tuoi_tu_kk("TRB1", self.kk, phieu=row))
        self.assert_deleted(False)

    def test_explicit_deletion_requires_matching_identity_and_flag(self):
        row = {"TrnID": "TRB1", "BillCode": self.bill.bill_code}
        self.kk.query.side_effect = [[dict(row, IsDel=None)], [dict(row, IsDel=1, BillCode="OLD")],
                                     [dict(row, IsDel="1")]]
        for expected in (False, False, True):
            self.assertEqual(GB.doi_soat_hom_nay(self.kk)["xoa"], int(expected))
            self.assert_deleted(expected)

    def test_job_never_deletes_rows_created_or_updated_during_read(self):
        def concurrent_sales(*args):
            self.make_bill("TRB2")
            self.bill.status = "C"
            self.bill.save()
            return []

        self.kk.query.side_effect = lambda sql, params: concurrent_sales() if "TrnDate >=" in sql else []
        self.assertEqual(GB.doi_soat_hom_nay(self.kk)["xoa"], 0)
        self.assert_deleted(False)
        self.assertFalse(GoldBill.objects.get(trn_id="TRB2").is_del)
