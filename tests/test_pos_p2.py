"""Tra cứu KK qua chỉ mục GIANG. Dùng SQLite cô lập và gateway giả."""
import datetime
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.sessions.backends.db import SessionStore
from django.db import DatabaseError
from django.template import Context, Engine
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.pos import cart, customer_search as cs, don, services, views


def customer(cid, phone="0900000001", second=None, third=None, active=1, position=1):
    return (cid, "A", "code", phone, second, third, "012345678901",
            datetime.datetime(2026, 9, 1), active, position)


@override_settings(POS_CUSTOMER_SEARCH=True)
class SyncTests(TestCase):
    def setUp(self):
        self.stream = self.enterContext(patch.object(cs.gateway, "pmv_read_stream"))
        self.marker = self.enterContext(patch.object(cs, "_marker", return_value="stamp"))
        self.read = self.enterContext(patch.object(cs, "_read"))
        self.enterContext(patch.object(cs.gateway, "pmv_call", side_effect=AssertionError("write")))

    def load(self, rows, count=None):
        self.stream.return_value = [rows[:1], rows[1:]]
        self.read.return_value = [{"n": len(rows) if count is None else count}]
        return cs._sync(force=True)

    def test_snapshot_delta_removal_and_primary_secondary_third(self):
        self.assertEqual(self.load([customer("B", "090 000.0001", "0900000002", "0900000003"),
                                    customer("A", "0900000004", active=0)]), "synced")
        self.assertIn("WITH (NOLOCK)", self.stream.call_args.args[0])
        self.assertEqual(self.stream.call_args.args[1], (services.WALK_IN,))
        for p in ("0900000001", "0900000002", "0900000003"):
            self.assertEqual(cs._candidate_ids(p, p, 25), ["B"])
        self.assertEqual(cs.CustomerSearch.objects.get(pk="A").terms, "")
        self.assertIn("090 000.0001", cs.CustomerSearch.objects.get(pk="B").terms)
        with patch.object(cs, "_publish", wraps=cs._publish) as publish:
            self.assertEqual(self.load([customer("B", "090 000.0001", "0900000002", "0900000003"),
                                        customer("A", "0900000004", active=0)]), "synced")
            publish.assert_not_called()
        self.assertEqual(self.load([customer("B", "0900000009")]), "synced")
        self.assertEqual(list(cs.CustomerSearch.objects.values_list("phone", flat=True)), ["0900000009"])
        self.assertEqual(cs.CustomerSearchState.objects.get().row_count, 1)
        self.assertEqual(cs._candidate_ids("0900000002", "0900000002", 25), [])

    def test_unknown_incomplete_duplicate_and_changed_snapshots_never_replace_previous(self):
        self.load([customer("A")])
        self.assertEqual(self.load([]), "retry")
        self.assertEqual(self.load([customer("B")], count=2), "retry")
        with self.assertRaises(ValueError):
            self.load([customer("B"), customer("B")])
        self.marker.side_effect = ["next", "another"]
        self.assertEqual(self.load([customer("B")]), "retry")
        self.assertEqual(cs.CustomerSearch.objects.get().pk, "A")
        self.assertEqual(cs.CustomerSearchState.objects.get().marker, "stamp")

    def test_duplicate_even_inactive_must_use_all_kk(self):
        self.load([customer("A", active=0), customer("B", "", "0900000001")])
        self.assertEqual(cs._candidate_ids("0900000001", "0900000001", 25), [])
        self.stream.reset_mock()
        self.assertEqual(cs._sync(force=False), "current")
        self.stream.assert_not_called()
        self.marker.return_value = None
        self.assertEqual(cs._sync(force=False), "busy")
        self.stream.assert_not_called()

    def test_bypass_stale_offline_or_changed_source(self):
        self.load([customer("A")])
        with patch.object(cs, "connection", Mock(vendor="mysql")):
            client = Mock(target="kk")
            self.assertEqual(cs.candidates(client, "0900000001", 25), ["A"])
            self.marker.return_value = "changed"
            self.assertIsNone(cs.candidates(client, "0900000001", 25))
            self.marker.side_effect = DatabaseError("offline")
            with self.assertLogs(cs.log, "WARNING"):
                self.assertIsNone(cs.candidates(client, "0900000001", 25))
            self.marker.reset_mock()
            cs.CustomerSearchState.objects.update(checked_at=timezone.now()-cs._MAX_AGE)
            self.assertIsNone(cs.candidates(client, "0900000001", 25))
            self.marker.assert_not_called()


class SearchTests(SimpleTestCase):
    def test_safe_bypass(self):
        with patch.object(cs, "connection", Mock(vendor="mysql")), patch.object(cs, "_marker") as probe:
            for target, query, limit in (("sandbox", "09", 25), ("hist", "09", 25),
                                         ("kk", "123456789", 25), ("kk", "012345678901", 25),
                                         ("kk", "0900000000", 50), ("kk", "09%", 25),
                                         ("kk", "abc_d", 25), ("kk", "[a-z]", 25)):
                self.assertIsNone(cs.candidates(Mock(target=target), query, limit))
            with override_settings(POS_CUSTOMER_SEARCH=False):
                self.assertIsNone(cs.candidates(Mock(target="kk"), "0900000000", 25))
            probe.assert_not_called()

    def test_ties_inside_and_at_boundary_use_original_order_on_kk(self):
        with patch.object(cs, "connection") as conn:
            cursor = conn.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [("A", 1, 1), ("B", 1, 1), ("C", 1, 2)]
            self.assertEqual(cs._candidate_ids("09", "09", 2), [])
            cursor.fetchall.return_value = [("A", 1, 1), ("B", 1, 2), ("C", 1, 2)]
            self.assertEqual(cs._candidate_ids("09", "09", 2), [])
            cursor.fetchall.return_value = [("A", 1, 1), ("B", 1, 2), ("C", 0, 2)]
            self.assertEqual(cs._candidate_ids("09", "09", 2), ["A", "B"])

    def test_kk_returns_live_row_or_retries_original_query(self):
        c = Mock(target="kk")
        live = {"CustID": "A", "CustName": "A", "GhiChu3": "0900000001"}
        with patch.object(services, "client", return_value=c), patch.object(cs, "candidates", return_value=["A"]):
            c.query.return_value = [live]
            self.assertEqual(services.tim_khach("090 000 0001", suggestions=True), [live])
            sql, args = c.query.call_args.args
            self.assertIn("c.CustID IN (CONVERT(varchar(15),?))", sql)
            self.assertIn("c.Active = '1'", sql)
            self.assertIn("c.GhiChu3", sql)
            self.assertEqual(args, (services.WALK_IN, "A", *["0900000001"] * 3))
            c.query.side_effect = [[], [live]]
            self.assertEqual(services.tim_khach("0900000001", suggestions=True), [live])
            self.assertIn("SELECT TOP 1 p.CustID", c.query.call_args.args[0])
            c.query.side_effect = [[], [live]]
            self.assertEqual(services.tim_khach("A", suggestions=True), [live])
            self.assertNotIn(" IN (", c.query.call_args.args[0])
        c.call.assert_not_called()

    def test_invalid_choice_keeps_original_cart_without_sync(self):
        request = RequestFactory().post("/banle/ban-hang/dat/",
                                        {"cust_id": "A", "document_phone": "0900000001"})
        request.session = SessionStore()
        request.session[cart.KEY] = dict(cart._rong(), cust={"id": "OLD"})
        with patch.object(views, "_dang_khoa", return_value=False), patch.object(don, "dong_bo") as sync, \
                patch.object(views, "_ctx_pos", side_effect=lambda req, ctx: ctx), \
                patch.object(views, "render", side_effect=lambda req, name, ctx: ctx), \
                patch.object(services, "khach_theo_id") as lookup:
            for row in (None, dict(CustID="A", Phone="0900000002", Active="1"),
                        dict(CustID="A", Phone="0900000001", Active="0")):
                lookup.return_value = row
                self.assertIn("loi_phieu", views.ban_dat(request))
                self.assertEqual(cart.get(request)["cust"], {"id": "OLD"})
            sync.assert_not_called()


class TemplateTests(SimpleTestCase):
    def test_only_compilation_cached_edits_and_context_stay_live(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "pos", "_ban_ban.html")
            path.parent.mkdir()
            path.write_text("{{ customer }}", encoding="utf-8")
            engine = Engine(dirs=[d], loaders=["config.pos_templates.Loader"])
            template = engine.get_template("pos/_ban_ban.html")
            self.assertIs(template, engine.get_template("pos/_ban_ban.html"))
            self.assertEqual(template.render(Context({"customer": "A"})), "A")
            self.assertEqual(template.render(Context({"customer": "B"})), "B")
            path.write_text("{{ document }}", encoding="utf-8")
            updated = engine.get_template("pos/_ban_ban.html")
            self.assertEqual(updated.render(Context({"document": "C"})), "C")
            engine.template_loaders[0].reset()
            self.assertIsNot(updated, engine.get_template("pos/_ban_ban.html"))
