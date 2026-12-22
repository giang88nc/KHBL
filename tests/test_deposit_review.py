import datetime as dt
from copy import deepcopy
from unittest.mock import MagicMock

from django.test import SimpleTestCase
from apps.pos import deposit_review as review, deposit_workspace as W, deposit_tab_badges as badges
from apps.pos.deposit_lifecycle import project


class DepositReviewTests(SimpleTestCase):
    day = dt.date(2026, 12, 20)

    def setUp(self):
        self.c = MagicMock(target='kk')
        self.c.query.return_value = []

    def test_sandbox_verification_accounts_for_gold_and_deposit(self):
        from apps.pmv.management.commands.smoke_pmv_money import expected_payment
        source = dict(SellTotalAmount=13058000, BuyTotalAmount=0, Discount=0, TaskPriceAdd=0,
                      AddMoney=20000, TienCoc=30000)
        self.assertEqual(expected_payment(source), 13048000)
        self.assertEqual(expected_payment(dict(source, BuyTotalAmount=13500000)), -452000)

    def row(self, pk, progress='ready', codes=(), links=()):
        s = dict(headers=[dict(TrnID=pk, Status='P', TrnDate=self.day, CustID='C1',
                               TienCoc=500000, CashPay=500000, ShopID='1')],
                 direct_settlements={pk}, links=list(links), items={pk:[
                     dict(ProductCode=k, Mode='stock', ProductDesc='Món '+k) for k in codes]})
        before = deepcopy(s)
        row = W.prepare(s)[0]
        row.update(fulfilment=progress, promise_date=self.day)
        project(row)
        self.assertEqual(before, s)
        return row

    def test_possible_sale_is_display_only_with_strict_customer_day_and_money(self):
        r = self.row('T1', codes=['SP1','SP2','SP3'])
        sale = dict(ProductCode='SP1', CustID='C1', TrnDate=self.day, TienCoc=500000, BillCode='MATCH')
        self.c.query.return_value = [sale, dict(sale, CustID='C2', BillCode='OTHER'),
                                     dict(sale, TrnDate=self.day-dt.timedelta(days=1), BillCode='EARLY'),
                                     dict(sale, TienCoc=700000, BillCode='MORE')]
        stock = {'sp1':dict(Status='S'), 'sp2':dict(Status='O'), 'sp3':dict(Status='I')}
        review.annotate([r], self.c, products=stock)
        W.classify([r])
        self.assertIn('MATCH', r['review_warning'])
        self.assertIn('Đã xuất SP2', r['review_warning'])
        for text in ('OTHER','EARLY','MORE','SP3'):
            self.assertNotIn(text, r['review_warning'])
        self.assertFalse(r['can_apply'] or r['application_applied'] or r['needs_call'])
        self.assertEqual((r['fulfilment'],r['application_links'],r['TienCoc']),('ready',[],500000))
        self.assertEqual(badges.calculate([r], self.c)['stock'],2)
        self.c.query.assert_called_once()
        self.c.call.assert_not_called()

    def test_kpis_and_results_share_scope_including_historical_alerts(self):
        rows = [self.row('A'), self.row('B','applied'), self.row('C','cancelled'),
                self.row('D',codes=['SP1','SP2','MATCH3']), self.row('E')]
        rows[-1].update(money_status='pending', financial_warning=True)
        W.classify(review.annotate(rows,self.c,products={}),today=self.day+dt.timedelta(days=1))
        self.assertTrue(rows[0]['can_apply'])
        self.assertTrue(rows[1]['locked'] and rows[1]['history_warning'])
        self.assertEqual(W.summarize(rows)['confirmed_balance'],500000)
        self.assertEqual([r['TrnID'] for r in W.paginate(rows,{'tab':'all','progress':'cancelled'})['rows']],['C'])
        for key, expected in dict(pending=3, overdue=3, call=1, money=1, review=3).items():
            page=W.paginate(rows,dict(tab='all', quick=key, start=self.day, end=self.day))
            self.assertEqual(page['stats']['total'],expected,key)
            self.assertEqual(page['kpis'][key],expected,key)
        self.assertEqual(W.paginate(rows,dict(tab='ready',q='MATCH3'))['kpis']['review'],1)
        self.assertEqual(W.paginate(rows,dict(tab='all',start=self.day+dt.timedelta(days=1)))['kpis']['review'],0)

    def test_draft_and_orphan_are_reserved_and_cannot_be_applied_twice(self):
        for status in ('W', None):
            r=self.row('T1',links=[dict(kind='sell',DatCocID='T1',TrnID='B',Status=status)])
            review.annotate([r], self.c)
            self.assertTrue(r['locked'] and r['reminder_blocked'])
            self.assertEqual(bool(r['history_warning']), status is None)
            self.assertFalse(r['can_apply'] or r['application_applied'])

    def test_stock_checked_again_before_apply_custom_lines_are_exempt(self):
        custom = dict(Mode='new',ProductCode='Khách đặt')
        review.assert_available(self.c,[custom])
        self.c.query.assert_not_called()
        items=[custom,dict(Mode='stock',ProductCode='SP1')]
        for status in ['O','S',None]:
            with self.assertRaisesRegex(ValueError,'SP1'):
                review.assert_available(self.c,items,products={'sp1':dict(Status=status)})
        review.assert_available(self.c,items,products={'sp1':dict(Status='I')})
