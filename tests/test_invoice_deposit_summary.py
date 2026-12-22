from decimal import Decimal
from unittest.mock import patch
from django.test import SimpleTestCase
from django.template.loader import render_to_string
from apps.pos.services import tong_ngay, hoa_don_loc


class InvoiceDepositSummaryTests(SimpleTestCase):
    def test_flow_does_not_count_applied_deposit_twice(self):
        rows=[{'loai':'DAT','TrnID':'TDC1','IsDel':'0','Status':'P','SoTien':300000,'CashPay':200000,'CardPay':100000},
              {'loai':'BAN','TrnID':'B1','IsDel':'0','Status':'C','SoTien':700000,'TienCoc':300000,'CashPay':400000,'CardPay':300000},
              {'loai':'THAU','TrnID':'T1','IsDel':'0','Status':'C','SoTien':500000,'CashPay':-300000,'CardPay':-200000},
              {'loai':'BAN_DOI','TrnID':'B2','IsDel':'0','Status':'C','SoTien':-100000,'CashPay':-100000,'CardPay':0},
              {'loai':'DAT','TrnID':'D1','IsDel':'1','Status':'D','SoTien':900000,'CashPay':900000,'CardPay':0}]
        total=tong_ngay(rows)
        self.assertEqual(total['so_dat'],1)
        self.assertEqual(total['tien_dat'],300000)
        self.assertEqual(total['in_total'],1000000)
        self.assertEqual(total['in_tm'],600000)
        self.assertEqual(total['in_ck'],400000)
        self.assertEqual(total['out_total'],600000)
        self.assertEqual(total['out_tm'],400000)
        self.assertEqual(total['out_ck'],200000)

    def test_query_includes_deposits_with_date_parameters(self):
        with patch('apps.pos.services.PmvClient') as client:
            client.return_value.query.return_value=[]
            hoa_don_loc('2026-10-07','2026-10-07',loai='DAT',force_live=True)
            sql,args=client.return_value.query.call_args.args
            self.assertIn('FROM TRN_DATCOC d',sql)
            self.assertEqual(sql.count('?'),len(args))
            self.assertEqual(args[:6],('2026-10-07',)*6)
            self.assertIn('ISNULL(b.CashPay,0)',sql)

    def test_deposit_view_uses_deposit_popup(self):
        row={'loai':'DAT','TrnID':'TDC1','BillCode':'TDC1','IsDel':'0','Status':'P','SoTien':300000}
        html=render_to_string('pos/_hoa_don_bang.html',{'rows':[row],'tong':tong_ngay([row])})
        self.assertIn('/banle/dat-coc/TDC1/view/',html)
        self.assertIn('ĐẶT',html)
        self.assertNotIn('Admin · toàn quyền',html)
        self.assertNotIn('Hủy hóa đơn',html)
