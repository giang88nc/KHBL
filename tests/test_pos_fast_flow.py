"""Hồi quy đồng bộ dòng tiền sau thao tác trên phiếu bán. Chỉ chạy với DB kiểm."""
import datetime as dt
from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.pos import money_flow as MF
from apps.pos.models import GoldBill, MoneyFlow, MoneyFlowBankReceipt


class PosFastFlowTests(TestCase):
    def setUp(self):
        self.day = dt.date(2026, 11, 1)
        self.bill = GoldBill.objects.create(
            trn_id="TRB-FAST", target="kk", bill_code="B1", status="W",
            trn_date=self.day, trn_time="09:35", tong=900_000, tien_mat=900_000,
            cust_id="C1", cust_name="Khách thử", emp_id="NV1", employee_name="Nhân viên thử",
        )

    @patch("apps.pmv.gateway.pmv_read", side_effect=AssertionError("Chỉ đọc MySQL"))
    def test_project_exact_target_and_only_required_columns(self, pmv):
        GoldBill.objects.create(
            trn_id=self.bill.trn_id, target="sandbox", bill_code="B2", status="C",
            trn_date=self.day, tong=500_000, tien_mat=500_000, cust_name="Khách khác",
        )
        with CaptureQueriesContext(connection) as queries:
            MF.project_now(self.bill.trn_id, target="kk")
        bill_reads = [item["sql"] for item in queries
                      if item["sql"].startswith("SELECT") and "gold_bill" in item["sql"].split(" WHERE ")[0]]
        # Một lần đọc số tiền sau commit, một lần đọc thông tin nguồn khi làm mới mobile.
        self.assertEqual(len(bill_reads), 2)
        for sql in bill_reads:
            self.assertIn("target", sql.split(" WHERE ")[1])
            self.assertNotIn("anh_hinh", sql)
            self.assertNotIn("dc_photo", sql)
            self.assertNotIn("items", sql)
        flow = MoneyFlow.objects.get(source_id=self.bill.trn_id)
        self.assertEqual((flow.source_bill_code, flow.source_status, flow.expected_amount), ("B1", "W", 900_000))
        self.assertEqual(flow.customer_name, self.bill.cust_name)
        self.assertEqual(flow.source_snapshot["mobile"]["employee_pmv"], "NV1")
        pmv.assert_not_called()

    def test_projection_preserves_receipt_scope_and_exact_amounts(self):
        MF.project_now(self.bill.trn_id, target="kk")
        flow = MoneyFlow.objects.get(source_id=self.bill.trn_id)
        flow.cus_cash, flow.cus_change = 1_000_000, 100_000
        flow.source_snapshot["tender"] = {"exact": True, "change": "100000"}
        flow.save(update_fields=["cus_cash", "cus_change", "source_snapshot"])
        MF.project_now(self.bill.trn_id, target="kk")
        flow.refresh_from_db()
        self.assertEqual((flow.cus_cash, flow.cus_change), (1_000_000, 100_000))
        self.assertTrue(flow.source_snapshot["tender"]["exact"])
        other_role = MoneyFlow.objects.create(
            source_system="KHBL", source_type="gold_bill_retail", source_id=self.bill.trn_id,
            direction="OUT", service="RETAIL", flow_role="adjustment", business_date=self.day,
        )
        different_source = MoneyFlow.objects.create(
            source_system="KHCD", source_type="gold_bill_retail", source_id=self.bill.trn_id,
            direction="IN", service="RETAIL", business_date=self.day,
        )
        # Phép tính gốc lấy chứng từ applied theo hệ, loại nguồn, mã nguồn, không lọc vai trò.
        for n, (owner, amount, status) in enumerate([
            (flow, 210_123, "applied"), (other_role, 45_678, "applied"),
            (flow, 800_000, "pending"), (different_source, 700_000, "applied"),
        ], start=1):
            MoneyFlowBankReceipt.objects.create(
                flow=owner, notification_id=n, bank_identity=f"test-{n}", amount=amount, status=status,
            )
        MF.project_now(self.bill.trn_id, target="kk")
        flow.refresh_from_db()
        self.assertEqual((flow.bank_amount, flow.cash_amount, flow.payment_status), (255_801, 644_199, "partial"))
        self.assertEqual((flow.cus_cash, flow.cus_change), (0, 0))
        self.assertEqual(flow.source_snapshot["mobile"]["employee_name"], self.bill.employee_name)
        self.assertTrue(flow.source_snapshot["tender"]["requires_confirmation"])
        GoldBill.objects.filter(pk=self.bill.pk).update(tong=1_300_000, tien_mat=1_300_000)
        MF.project_now(self.bill.trn_id, target="kk")
        flow.refresh_from_db()
        self.assertEqual((flow.bank_amount, flow.cash_amount, flow.payment_status), (255_801, 1_044_199, "partial"))
        self.assertEqual(flow.source_snapshot["mobile"]["employee_name"], self.bill.employee_name)
        self.assertTrue(flow.source_snapshot["tender"]["requires_confirmation"])
        with CaptureQueriesContext(connection) as queries:
            MF.project_now(self.bill.trn_id, target="kk")
        self.assertFalse(any(q["sql"].startswith(("UPDATE", "INSERT", "DELETE")) for q in queries))

    def test_next_scan_updates_only_total_and_cash_on_waiting_bill(self):
        MF.project_now(self.bill.trn_id, target="kk")
        GoldBill.objects.filter(pk=self.bill.pk).update(tong=1_300_000, tien_mat=1_300_000)
        MF.project_now(self.bill.trn_id, target="kk")
        flow = MoneyFlow.objects.get(source_id=self.bill.trn_id)
        self.assertEqual((flow.expected_amount, flow.cash_amount), (1_300_000, 1_300_000))
        self.assertEqual((flow.source_status, flow.payment_status), ("W", "waiting"))
        self.assertTrue(flow.source_snapshot["tender"]["requires_confirmation"])
        self.assertEqual(flow.source_snapshot["mobile"]["employee_pmv"], self.bill.emp_id)
        with CaptureQueriesContext(connection) as queries:
            MF.project_now(self.bill.trn_id, target="kk")
        self.assertFalse(any(q["sql"].startswith(("UPDATE", "INSERT", "DELETE")) for q in queries))

    @patch("apps.pmv.gateway.pmv_read")
    def test_mobile_accepts_tender_only_when_cash_matches(self, read):
        from apps.pos.mobile_projection import enrich_from_kk, tender_of

        MF.project_now(self.bill.trn_id, target="kk")
        read.return_value = [dict(
            TrnID=self.bill.trn_id, BillCode=self.bill.bill_code, CustID=self.bill.cust_id,
            CustName=self.bill.cust_name, CashPay=900_000, CardPay=0, PayAmount=900_000,
            TienKhachTraThuc=1_000_000, TienTraLai=100_000,
        )]
        self.assertEqual(enrich_from_kk(trn_ids=[self.bill.trn_id]), 1)
        flow = MoneyFlow.objects.get(source_id=self.bill.trn_id)
        self.assertEqual(tender_of(flow), (100_000, True))
        flow.cash_amount = 0
        self.assertFalse(tender_of(flow)[1])

    def test_project_skips_unrelated_bills_and_keeps_broad_sync(self):
        other = GoldBill.objects.create(
            target="kk", trn_id="TRB-OTHER", bill_code="B2", trn_date=self.day,
            status="C", tong=-350_000, tien_mat=-100_000, tien_ck=-250_000,
        )
        MF.project_now(self.bill.trn_id, target="kk")
        self.assertFalse(MoneyFlow.objects.filter(source_id=other.trn_id).exists())
        self.assertEqual(MF.sync_gold_bills(self.day, self.day), 2)
        flow = MoneyFlow.objects.get(source_id=other.trn_id)
        self.assertEqual((flow.direction, flow.cash_amount, flow.bank_amount), ("OUT", 100_000, 250_000))

    def test_daily_sync_excludes_sandbox_retail_only(self):
        for code in (self.bill.trn_id, "TRB-TEST", "TBG-TEST"):
            GoldBill.objects.create(
                target="sandbox", trn_id=code, bill_code="TEST", trn_date=self.day,
                status="C", tong=12_000, tien_mat=12_000,
            )
        GoldBill.all_objects.create(
            target="sandbox", trn_id="TDC-TEST", bill_kind="deposit", trn_date=self.day,
            status="P", payment_plan={"cash": "2000"},
        )
        self.assertEqual(MF.sync_gold_bills(self.day, self.day), 3)
        self.assertEqual(
            set(MoneyFlow.objects.values_list("service", "source_id", "expected_amount")),
            {("RETAIL", self.bill.trn_id, 900_000), ("DEPOSIT", "TDC-TEST", 2_000),
             ("GOLD_BUY", "TBG-TEST", 12_000)},
        )
