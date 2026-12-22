"""Recoverable price snapshots with atomic publication across Windows processes."""
import logging
import os
import pickle
import tempfile
import time
import zlib

from django.core.cache.backends.base import DEFAULT_TIMEOUT
from django.core.cache.backends.filebased import FileBasedCache

logger = logging.getLogger(__name__)
CORRUPT = (pickle.UnpicklingError, EOFError, zlib.error, ValueError, TypeError, OverflowError)


def signature(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class PriceFileCache(FileBasedCache):
    def _discard_snapshot(self, path, observed):
        # A failed reader must not delete a newer snapshot from the collector.
        try:
            if observed is not None and signature(os.stat(path)) == observed:
                self._delete(path)
        except OSError:
            pass  # Another reader may still have it open on Windows; retry next read.

    def get(self, key, default=None, version=None):
        path = self._key_to_file(key, version)
        observed = None
        try:
            with open(path, 'rb') as stream:
                observed = signature(os.fstat(stream.fileno()))
                expiry = pickle.load(stream)
                expired = expiry is not None and expiry < time.time()
                if not expired:
                    return pickle.loads(zlib.decompress(stream.read()))
        except FileNotFoundError:
            return default
        except CORRUPT:
            logger.warning('Cache gia hong; tu lay lai snapshot: %s', key)
        self._discard_snapshot(path, observed)
        return default

    def has_key(self, key, version=None):
        missing = object()
        return self.get(key, missing, version) is not missing

    def set(self, key, value, timeout=DEFAULT_TIMEOUT, version=None):
        self._createdir()
        path = self._key_to_file(key, version)
        self._cull()
        fd, temporary = tempfile.mkstemp(dir=self._dir)
        try:
            with os.fdopen(fd, 'wb') as stream:
                self._write_content(stream, timeout, value)
            # Django's file_move_safe can fall back to truncating/copying the target
            # on Windows. Readers must see either complete snapshot, never a prefix.
            for attempt in range(4):
                try:
                    os.replace(temporary, path)
                    return
                except PermissionError:
                    if attempt == 3:
                        raise
                    time.sleep(.01 * (attempt + 1))
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
