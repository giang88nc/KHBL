"""Hồi quy đường đọc ảnh và đồng bộ hóa đơn bán. Không kết nối PMV."""
import datetime as dt
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.pos import cart, ck_tra_khach as CK, gold_bill as GB
from apps.pos.models import GoldBill, MoneyFlow, MoneyFlowBankReceipt, ThauAnhTam, ThauNhom


class ExchangePhotoLookupTests(TestCase):
    def setUp(self):
        self.req = SimpleNamespace(session=SimpleNamespace(session_key="test-sales"))
        self.invoice = {"trn_id": "TRB1"}

    def test_latest_including_multiple_ids_and_unchanged_json(self):
        old = ThauNhom.objects.create(nghiep_vu="doi", trn_ids=["TRB1"], anh_hinh1=b"old")
        old.refresh_from_db()
        self.assertEqual(old.doi_trn_id, "TRB1")
        group = ThauNhom.objects.create(nghiep_vu="doi", trn_ids=["TRB2", "TRB1"], anh_hinh2=b"new")
        for kind in ("thau", "camdo"):
            ThauNhom.objects.create(nghiep_vu=kind, trn_ids=["TRB1"], anh_hinh1=b"other")
        self.assertEqual(CK.nhom_doi("TRB1").pk, group.pk)
        self.assertEqual(CK.nhom_doi("TRB2").pk, group.pk)
        self.assertIsNone(CK.nhom_doi("trb1"))
        self.assertIsNone(CK.nhom_doi("TRB"))
        self.assertIsNone(CK.nhom_doi(""))
        ThauNhom.objects.filter(pk=group.pk).update(trn_ids=["TRB3"])
        self.assertEqual(CK.nhom_doi("TRB1").pk, old.pk)
        self.assertEqual(CK.nhom_doi("TRB3").pk, group.pk)
        self.assertIsNone(CK.nhom_doi("TRB2"))

    def test_only_flags_for_display_and_pending_image_has_priority(self):
        ThauNhom.objects.create(nghiep_vu="doi", trn_ids=["TRB1"], anh_hinh2=b"old")
        group = ThauNhom.objects.create(nghiep_vu="doi", trn_ids=["TRB1"],
                                        anh_hinh1=b"new", anh_hinh2=b"", anh_qr=b"qr")
        ThauAnhTam.objects.create(session_key="test-sales", slot="bhinh1", data=b"pending")
        ThauAnhTam.objects.create(session_key="another", slot="bhinh2", data=b"other")
        with self.assertNumQueries(2):
            result = CK.anh_o(self.req, self.invoice)
        self.assertTrue(result["bhinh1"]["tam"])
        self.assertNotIn("nhom=", result["bhinh1"]["src"])
        self.assertEqual(result["bhinh2"]["src"], "")
        self.assertIn(f"nhom={group.pk}&", result["bqr"]["src"])
        flags = CK.nhom_doi("TRB1", chi_co_anh=True)
        self.assertTrue(set(CK.SLOT_COT.values()).issubset(flags.get_deferred_fields()))
        self.assertEqual(CK.nhom_doi("TRB1").anh_hinh1, b"new")
        self.assertFalse(CK.anh_o(self.req, {"trn_id": "NONE"})["bqr"]["src"])


class RetailProjectionTests(TestCase):
    def setUp(self):
        self.g = cart._rong()
        self.g.update(trn_id="TRB-1", bill_code="B1", status="W", gio="10:00",
                      ban=[{"row": {"ProductCode": "SP-1"}, "tien": "1200000"}])

    @patch("apps.pmv.gateway.pmv_call", side_effect=AssertionError("Không ghi PMV"))
    @patch("apps.pmv.gateway.pmv_read", side_effect=AssertionError("Không đọc PMV"))
    def test_cart_commit_and_verified_receipts(self, read, write):
        with self.captureOnCommitCallbacks(execute=True):
            bill = GB.upsert_tu_gio(self.g, target="kk")
            self.assertFalse(MoneyFlow.objects.exists())
        flow = MoneyFlow.objects.get(source_id=self.g["trn_id"])
        self.assertEqual((bill.tong, flow.expected_amount, flow.cash_amount), (1200000, 1200000, 1200000))
        MoneyFlowBankReceipt.objects.create(flow=flow, notification_id=1, bank_identity="bank-1",
                                            amount=123456, status="applied")
        self.g["ban"].append({"row": {"ProductCode": "SP-2"}, "tien": "300000"})
        with self.captureOnCommitCallbacks(execute=True):
            revised = GB.upsert_tu_gio(self.g, target="kk")
        flow.refresh_from_db()
        self.assertEqual(revised.pk, bill.pk)
        self.assertEqual((revised.tong, revised.tien_mat, revised.tien_ck), (1500000, 1376544, 123456))
        self.assertEqual((flow.expected_amount, flow.cash_amount, flow.bank_amount), (1500000, 1376544, 123456))
        with CaptureQueriesContext(connection) as queries, self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(GB.upsert_tu_gio(self.g, target="kk").pk, bill.pk)
        self.assertFalse(any(q["sql"].startswith(("UPDATE", "INSERT", "DELETE")) for q in queries))
        read.assert_not_called()
        write.assert_not_called()

    def test_same_id_on_two_targets_does_not_overwrite_live_bill(self):
        live = GoldBill.objects.create(trn_id="TRB-1", target="kk", status="C", tong=10_000,
                                       trn_date=dt.date.today())
        with self.captureOnCommitCallbacks(execute=True), patch("apps.pos.money_flow.project_now") as project:
            sandbox = GB.upsert_tu_gio(self.g, target="sandbox")
            self.assertEqual(sandbox.target, "sandbox")
            self.assertNotEqual(live.pk, sandbox.pk)
            project.assert_not_called()
        client = SimpleNamespace(target="sandbox", query=lambda *args: [])
        self.assertEqual(GB.doi_soat_hom_nay(client)["xoa"], 1)
        live.refresh_from_db()
        self.assertEqual((live.tong, live.status, live.is_del), (10_000, "C", False))
        self.assertTrue(GoldBill.objects.get(pk=sandbox.pk).is_del)
