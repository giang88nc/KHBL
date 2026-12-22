"""Regression: a damaged shared cache must not wedge the price API/collector."""
import os
import pickle
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import zlib

from django.test import SimpleTestCase
from apps.pos.price_cache import PriceFileCache, signature


class PriceCacheTests(SimpleTestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.store = PriceFileCache(tmp.name, {'OPTIONS': {'MAX_ENTRIES': 30}})

    def test_corrupt_header_payload_and_expiry_are_cache_misses_then_recover(self):
        for raw in (b'\x00'*256, b'', pickle.dumps(None)+b'invalid zlib',
                    pickle.dumps(None)+zlib.compress(b'not pickle'), pickle.dumps('bad expiry')):
            with self.subTest(raw=raw[:20]):
                path = Path(self.store._key_to_file('quote'))
                path.write_bytes(raw)
                self.assertEqual(self.store.get('quote', 'missing'), 'missing')
                self.assertFalse(path.exists())
                self.store.set('quote', {'ask': '4174.15'}, 60)
                self.assertEqual(self.store.get('quote'), {'ask': '4174.15'})

    def test_replacement_preserves_readable_previous_snapshot_until_publish(self):
        self.store.set('quote', {'ask': '4174.15'}, 60)
        replace = os.replace
        observed = []
        def publish(source, target):
            observed.append(self.store.get('quote'))
            replace(source, target)
        with patch('apps.pos.price_cache.os.replace', side_effect=publish):
            self.store.set('quote', {'ask': '4175.15'}, 60)
        self.assertEqual(observed, [{'ask': '4174.15'}])
        self.assertEqual(self.store.get('quote'), {'ask': '4175.15'})

    def test_temporary_windows_reader_contention_retries_without_partial_copy(self):
        self.store.set('quote', 'old', 60)
        replace = os.replace
        attempts = []
        def publish(source, target):
            attempts.append(1)
            if len(attempts) == 1:
                raise PermissionError('sharing violation')
            replace(source, target)
        with patch('apps.pos.price_cache.os.replace', side_effect=publish), patch('apps.pos.price_cache.time.sleep'):
            self.store.set('quote', 'new', 60)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.store.get('quote'), 'new')

    def test_failed_publish_preserves_previous_and_cleans_temporary_file(self):
        self.store.set('quote', 'old', 60)
        with patch('apps.pos.price_cache.os.replace', side_effect=PermissionError), patch('apps.pos.price_cache.time.sleep'):
            with self.assertRaises(PermissionError):
                self.store.set('quote', 'new', 60)
        self.assertEqual(self.store.get('quote'), 'old')
        self.assertEqual(len(list(Path(self.store._dir).iterdir())), 1)

    def test_old_reader_does_not_discard_replacement_and_expired_entry_is_miss(self):
        path = Path(self.store._key_to_file('quote')); path.write_bytes(b'broken')
        observed = signature(path.stat())
        self.store.set('quote', 'new', 60)
        self.store._discard_snapshot(str(path), observed)
        self.assertEqual(self.store.get('quote'), 'new')
        self.store.set('expired', 'old', -1)
        self.assertFalse(self.store.has_key('expired'))
