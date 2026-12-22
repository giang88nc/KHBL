"""Kiểm dấu PCheck qua kết nối giả, không mở bất kỳ kết nối PMV nào."""
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.pmv import gateway as G
from apps.pmv.models import PmvState


class StockPCheckGatewayTests(SimpleTestCase):
    def setUp(self):
        self.cn = MagicMock()
        self.cur = self.cn.cursor.return_value
        self.cur.fetchone.return_value = None
        self.cur.rowcount = 1
        self.connect = self.enterContext(patch.object(G, '_connect_dich', return_value=self.cn))
        self.audit = self.enterContext(patch.object(G, '_audit'))
        self.gate = self.enterContext(patch.object(G, 'duoc_ghi_kk', return_value=False))
        self.lock = self.enterContext(patch.object(PmvState, 'get', return_value='0'))

    def updates(self):
        return [c.args for c in self.cur.execute.call_args_list if c.args[0].startswith('UPDATE')]

    def test_gates_before_connecting(self):
        for target in ('hist', 'kk', 'other'):
            with self.assertRaises(G.PmvBlocked):
                G.pmv_stock_pcheck(['A'], 'X', target=target)
        self.gate.return_value = True
        self.lock.return_value = '1'
        for target in ('kk', 'sandbox'):
            with self.assertRaises(G.PmvBlocked):
                G.pmv_stock_pcheck(['A'], 'X', target=target)
        self.connect.assert_not_called()

    def test_invalid_or_unconfirmed_list_never_connects(self):
        for codes, value, ids in [
            (['A'], 'Y', None), ([], 'X', None), ('A', 'X', None), (['A', 'B'], 'X', None),
            (['A '], 'X', None), (['Khách đặt'], 'X', None), (['A' * 101], 'X', None),
            (['A'], None, None), (['A'], None, {'B': '1'}), (['A'], None, {'A': ''}),
            (['A', 'a'], None, {'A': '1', 'a': '2'}),
        ]:
            with self.subTest(codes=codes, value=value), self.assertRaises(ValueError):
                G.pmv_stock_pcheck(codes, value, target='sandbox', expected_ids=ids)
        self.assertEqual(G.pmv_stock_pcheck([], None, target='sandbox'), [])
        self.connect.assert_not_called()

    def test_scan_only_updates_one_stock_marker_and_reads_it_back(self):
        self.cur.fetchall.side_effect = [[('P1', 'SP1', None)], [('P1', 'SP1', 'X')]]
        changed = G.pmv_stock_pcheck(['sp1'], 'X', target='sandbox', tag='inventory', expected_ids={'SP1': 'P1'})
        self.assertEqual(changed, ['SP1'])
        self.connect.assert_called_once_with('sandbox', autocommit=False, timeout=4)
        self.assertEqual(self.cn.timeout, 5)
        statements = [c.args for c in self.cur.execute.call_args_list]
        self.assertIn(('SET LOCK_TIMEOUT 3000',), statements)
        locked = [s for s in statements if 'UPDLOCK,HOLDLOCK' in s[0]]
        self.assertEqual(len(locked), 2)
        self.assertEqual(locked[0], locked[1])
        self.assertIn("WHERE Status='I' AND ProductCode IN (?)", locked[0][0])
        self.assertEqual(locked[0][1], ('sp1',))
        [(sql, params)] = self.updates()
        self.assertTrue(sql.startswith("UPDATE T_PRODUCT SET PCheck=? WHERE Status='I'"))
        self.assertIn('PCheck IS NULL', sql)
        self.assertIn('ProductID IN (', sql)
        self.assertEqual(params, ('X', 'P1'))
        self.cn.commit.assert_called_once()
        self.cn.rollback.assert_not_called()
        self.cn.close.assert_called_once()
        self.assertEqual(self.audit.call_args.args[:2], ('EXEC', 'inventory'))

    def test_second_scanner_under_lock_sees_already_checked(self):
        self.cur.fetchall.return_value = [('P1', 'SP1', 'X')]
        self.assertEqual(G.pmv_stock_pcheck(['SP1'], 'X', target='sandbox'), [])
        self.assertEqual(self.updates(), [])
        self.cn.commit.assert_called_once()

    def test_rejects_missing_sold_ambiguous_or_unexpected_flag(self):
        for rows in ([], [('P1', 'A', None), ('P2', 'A', None)], [('P1', 'B', None)], [('P1', 'A', 'Z')]):
            self.cur.fetchall.return_value = rows
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                G.pmv_stock_pcheck(['A'], 'X', target='sandbox')
        self.assertEqual(self.updates(), [])
        self.cn.commit.assert_not_called()
        self.assertEqual(self.cn.rollback.call_count, 4)

    def test_enabled_trigger_aborts_before_any_write(self):
        self.cur.fetchone.return_value = ('new_trigger',)
        with self.assertRaises(ValueError):
            G.pmv_stock_pcheck(['A'], 'X', target='sandbox')
        self.assertFalse(self.updates())
        self.cn.rollback.assert_called_once()

    def test_reset_rejects_changed_identity_or_marker(self):
        for row in (('P2', 'A', 'X'), ('P1', 'A', None), ('P1', 'A', 'Z')):
            self.cur.fetchall.return_value = [row]
            with self.subTest(row=row), self.assertRaises(ValueError):
                G.pmv_stock_pcheck(['A'], None, target='sandbox', expected_ids={'A': 'P1'})
        self.assertFalse(self.updates())
        self.cn.commit.assert_not_called()

    def test_reset_batch_only_updates_confirmed_stock_ids(self):
        self.cur.rowcount = 2
        self.cur.fetchall.side_effect = [
            [('P2', 'B', 'X'), ('P1', 'A', 'X')],
            [('P1', 'A', None), ('P2', 'B', None)],
        ]
        changed = G.pmv_stock_pcheck(['B', 'A'], None, target='sandbox', expected_ids={'A': 'P1', 'B': 'P2'})
        self.assertCountEqual(changed, ['A', 'B'])
        [(sql, params)] = self.updates()
        self.assertIn("SET PCheck=? WHERE Status='I' AND PCheck='X' AND ProductID IN (", sql)
        self.assertEqual(params, (None, 'P2', 'P1'))
        self.cn.commit.assert_called_once()

    def test_failed_readback_in_second_batch_rolls_back_all_501(self):
        ids = {f'SP{i:04}': f'P{i:04}' for i in range(501)}
        rows = [(pid, code, 'X') for code, pid in ids.items()]
        self.cur.fetchall.side_effect = [
            rows[:500], [(pid, code, None) for pid, code, _ in rows[:500]],
            rows[500:], [('P_Changed', 'SP0500', None)],
        ]
        def row_count(sql, *args):
            if sql.startswith('UPDATE'):
                self.cur.rowcount = len(args[0]) - 1
        self.cur.execute.side_effect = row_count
        with self.assertRaisesRegex(ValueError, 'xác minh'):
            G.pmv_stock_pcheck(list(ids), None, target='sandbox', expected_ids=ids)
        self.assertEqual([len(params) - 1 for _, params in self.updates()], [500, 1])
        self.cn.commit.assert_not_called()
        self.cn.rollback.assert_called_once()
        self.cn.close.assert_called_once()
        self.assertFalse(self.audit.call_args.kwargs['ok'])

    def test_failed_count_rolls_back(self):
        self.cur.fetchall.return_value = [('P1', 'A', '')]
        self.cur.rowcount = 0
        with self.assertRaisesRegex(ValueError, 'không khớp'):
            G.pmv_stock_pcheck(['A'], 'X', target='sandbox')
        self.cn.commit.assert_not_called()
        self.cn.rollback.assert_called_once()
