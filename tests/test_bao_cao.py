from decimal import Decimal
from unittest.mock import patch

from django.test import SimpleTestCase, RequestFactory

from apps.pos import bao_cao as B


class MatrixTests(SimpleTestCase):
    def test_sales_age_mapping_merges_sjc_and_excludes_other_codes(self):
        rows = [{"nhom": "SJC", "ma": code, "mon": 1, "ly": "100", "tien": "1000"}
                for code in ("18K", "24K", "N9999", "SJC", "BK", "VT", "VBK")]
        m = B.ma_tran_vang_ban(rows)
        self.assertEqual(m["cot"], ["610", "980", "9999"])
        self.assertEqual(m["tong"], {"mon": 4, "chi": Decimal(4), "tien": Decimal(4000)})
        sjc = next(n for n in m["dong"] if n["ten"] == "SJC")
        self.assertEqual([o["mon"] for o in sjc["o"]], [1, 1, 2])
        self.assertEqual(sjc["o"][2]["tien"], Decimal(2000))
        for key in ("mon", "chi", "tien"):
            self.assertEqual(sum(n["tong"][key] for n in m["dong"]), m["tong"][key])
            self.assertEqual(sum(n[key] for n in m["tong_cot"]), m["tong"][key])

    def test_sales_keeps_requested_row_order_and_empty_groups(self):
        m = B.ma_tran_vang_ban([])
        self.assertEqual([n["ten"] for n in m["dong"]], list(B.NHOM_VANG_BAN))
        self.assertEqual(m["colspan"], 13)
        self.assertTrue(all(n["tong"]["mon"] == 0 for n in m["dong"]))

    def test_sales_keeps_unlisted_group_without_losing_totals(self):
        m = B.ma_tran_vang_ban([{"nhom": "Cặp", "ma": "18k", "mon": 2, "ly": "50", "tien": 250}])
        self.assertEqual(m["dong"][-1]["ten"], "Cặp")
        self.assertEqual(m["tong"]["mon"], 2)

    def test_sales_template_has_grouped_headers_and_all_metrics(self):
        from django.template.loader import render_to_string
        m = B.ma_tran_vang_ban([{"nhom": "SJC", "ma": "SJC", "mon": 2, "ly": "150", "tien": 100000}])
        html = render_to_string("pos/_bao_cao_vang_ban.html", {"m": m})
        self.assertEqual(html.count('colspan="3"'), 4)
        self.assertIn('rowspan="2"', html)
        for title in ("Vàng 610", "Vàng 980", "Vàng 9999", "TỔNG", "TL vàng", "T.Tiền", "1,500", "100.000"):
            self.assertIn(title, html)

    def test_duplicates_missing_groups_and_unknown_gold_keep_totals(self):
        rows = [
            {"nhom": "Bông", "ma": "18K", "mon": 2, "ly": "120.5", "tien": "123456"},
            {"nhom": "BÔNG", "ma": "18K", "mon": 1, "ly": "10", "tien": "200"},
            {"nhom": None, "ma": "X", "mon": 1, "ly": "35", "tien": "400"},
        ]
        m = B.ma_tran(rows, ["18K", "24K"])
        self.assertEqual(m["cot"], ["18K", "24K", "X"])
        self.assertEqual(len(m["dong"]), 2)
        self.assertEqual(m["tong"], {"mon": 4, "chi": Decimal("1.655"), "tien": Decimal("124056")})
        self.assertEqual(m["tong_cot"][1]["mon"], 0)
        for key in ("mon", "chi", "tien"):
            self.assertEqual(sum(n["tong"][key] for n in m["dong"]), m["tong"][key])
            self.assertEqual(sum(n[key] for n in m["tong_cot"]), m["tong"][key])

    def test_empty_period_keeps_catalog_columns(self):
        m = B.ma_tran([], ["18K", "24K"])
        self.assertEqual(m["colspan"], 4)
        self.assertEqual(m["dong"], [])
        self.assertEqual(m["tong"]["chi"], Decimal(0))

    def test_null_code_and_weight_do_not_drop_transaction(self):
        m = B.ma_tran([{"nhom": " ", "ma": None, "mon": 1, "ly": None, "tien": "-100"}], [])
        self.assertEqual(m["cot"], ["—"])
        self.assertEqual(m["dong"][0]["ten"], "Chưa xếp nhóm")
        self.assertEqual(m["tong"]["tien"], Decimal(-100))

    def test_queries_filter_completed_transactions_by_creation_date(self):
        class Reader:
            queries = []
            def query(self, sql, params=()):
                self.queries.append((sql, params))
                return []
        c = Reader()
        matrices = B.cac_ma_tran(c, "2026-10-01", "2026-10-08")
        self.assertEqual([m["id"] for m in matrices], ["ban", "de"])
        for sql, params in c.queries:
            self.assertIn("Status='C'", sql)
            self.assertIn("IsDel='0'", sql)
            self.assertIn("CreatedDate", sql)
            self.assertEqual(params, ("2026-10-01", "2026-10-09"))

    @patch.object(B, "duoc_xem", return_value=False)
    def test_report_denies_access_before_query(self, allowed):
        from django.core.exceptions import PermissionDenied
        request = RequestFactory().get("/banle/bao-cao/")
        request.user = object()
        with patch.object(B, "bao_cao_ma_tran") as query, self.assertRaises(PermissionDenied):
            B.trang(request)
        query.assert_not_called()


class IncomingGoldTests(SimpleTestCase):
    def test_all_five_metrics_sum_sources_and_sjc_without_counting_dbk(self):
        doi = [{"ma": "D9999", "mon": 1, "tong_tl": 150, "hot": 20, "hao": 10, "vang": 120, "tien": 100},
               {"ma": "DSJC", "mon": 1, "tong_tl": 100, "hot": 0, "hao": 0, "vang": 100, "tien": 200},
               {"ma": "DBk", "mon": 1, "tong_tl": 50, "hot": 0, "hao": 0, "vang": 50, "tien": 999}]
        thau = [{"ma": "D9999", "mon": 1, "tong_tl": 80, "hot": 10, "hao": 5, "vang": 65, "tien": 300}]
        m = B.bang_de(doi, thau)
        n = m["dong"][2]
        self.assertEqual(n["tong"]["tong_tl"], Decimal("3.3"))
        self.assertEqual(n["tong"]["vang"], Decimal("2.85"))
        self.assertEqual(n["tong"]["tien"], Decimal(600))
        self.assertEqual(m["ngoai_bang"][0]["tong"]["tien"], Decimal(999))
        for k in B.DE_METRICS:
            self.assertEqual(n["tong"][k], n["doi"][k] + n["thau"][k])
            self.assertEqual(m["total"]["tong"][k], sum(r["tong"][k] for r in m["dong"]))
        self.assertEqual(n["tong"]["tong_tl"], n["tong"]["hot"] + n["tong"]["hao"] + n["tong"]["vang"])

    def test_empty_period_and_null_weights_render_fixed_three_rows(self):
        from django.template.loader import render_to_string
        m = B.bang_de([], [])
        self.assertEqual([n["ten"] for n in m["dong"]], ["Dẻ 610", "Dẻ 980", "Dẻ 9999"])
        self.assertEqual(m["ngoai_bang"], [])
        html = render_to_string("pos/_bao_cao_de.html", {"m": m})
        self.assertEqual(html.count('colspan="5"'), 3)
        for name in ("TL Tổng", "TL Hột", "TL Hao", "TL Vàng", "T.Tiền"):
            self.assertEqual(html.count('>' + name + '<'), 3)

    def test_dbk_annotation_is_conditional(self):
        from django.template.loader import render_to_string
        m = B.bang_de([], [{"ma": "DBk", "mon": 1, "vang": 100, "tien": 100000}])
        html = render_to_string("pos/_bao_cao_de.html", {"m": m})
        self.assertIn("Dẻ Bạch kim (DBk)", html)
        self.assertIn("ngoài tổng bảng", html)
        self.assertEqual(m["total"]["thau"]["tien"], 0)


class EmployeeReportTests(SimpleTestCase):
    def test_support_only_employees_and_totals(self):
        rows, total = B.gom_nhan_vien(
            [{"ma": "A", "ten": "A", "so": 3, "hh": Decimal(100)}],
            [{"ma": "B", "so": 2}], [{"ma": "A", "so": 1}],
            [{"ma": "B", "ten": "B", "so": 4}], {"A": "An", "B": "Bình"})
        self.assertEqual([r["ma"] for r in rows], ["A", "B"])
        self.assertEqual(rows[0]["ty_trong"], 100)
        self.assertEqual(rows[1]["hh"], 0)
        self.assertEqual(rows[1]["ht_tong"], 6)
        self.assertEqual(total, {"so": 3, "hh": Decimal(100), "ban_ht": 2, "thau_ht": 1, "cam_ht": 4, "ht_tong": 7})

    def test_empty_revenue_does_not_divide_by_zero(self):
        rows, total = B.gom_nhan_vien([], [], [], [{"ma": "C", "so": 1, "ten": "Cầm"}], {})
        self.assertEqual(rows[0]["ty_trong"], 0)
        self.assertEqual(total["hh"], 0)

    def test_multi_gold_receipt_counts_once_per_employee(self):
        rows = [{"TrnID": "1", "EmpID": "A"}, {"TrnID": "2", "EmpID": "A"},
                {"TrnID": "3", "EmpID": "A"}, {"TrnID": "4", "EmpID": "B"}]
        groups = [{"id": 10, "trn_ids": ["1", "2", "4"]}]
        counts = {n["ma"]: n["so"] for n in B.dem_thau_nhan_vien(rows, groups)}
        self.assertEqual(counts, {"A": 2, "B": 1})

    def test_employee_template_has_nine_columns_and_grouped_headers(self):
        from django.template.loader import render_to_string
        rows, total = B.gom_nhan_vien([], [{"ma": "B", "so": 2}], [], [], {"B": "Bình"})
        html = render_to_string("pos/_bao_cao_nhan_vien.html", {"bc": {"nv": rows, "nv_tong": total}})
        for title in ("NHÂN VIÊN", "BÁN HÀNG", "HỖ TRỢ", "HÓA ĐƠN", "DOANH SỐ", "TỈ LỆ", "THÂU", "CẦM"):
            self.assertIn(title, html)
        self.assertIn('colspan="4"', html)
        self.assertIn('colspan="3"', html)
