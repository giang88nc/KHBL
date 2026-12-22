"""Durable, idempotent KHBL → KHKT day-close gold reconciliation."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
from decimal import Decimal
from django.conf import settings
from django.db import close_old_connections, transaction
from django.utils import timezone
from .models import DayCloseInventory

GOLD_MAP = {f'{source}_{group}': f'{dest}|{kind}'
            for source, kind in (('exchange', 'DOI_THU'), ('purchase', 'THAU'))
            for group, dest in (('18k', '18K'), ('24k', '24K'), ('bk', 'BK'))}


def queue_gold(record, changed, previous):
    if record.target != 'kk':
        return
    old_sync = previous.get('gold_sync') or {}
    values = dict(old_sync.get('values') or {})
    for key, destination in GOLD_MAP.items():
        if key not in changed:
            continue
        value = changed[key]
        if value is None and previous.get(key) is None and destination not in values:
            continue  # Unentered cells must not erase reconciliations owned by KHKT.
        if value is not None:
            value = Decimal(value)
            if not value.is_finite() or value < 0 or value > Decimal('9999999999.9999'):
                raise ValueError('Trọng lượng vàng dẻ vượt giới hạn Sổ dẻ KHKT.')
            value = format(value, 'f')
        values[destination] = value
    if not values or (values == old_sync.get('values') and old_sync.get('status') == 'synced'):
        return
    record.actual['gold_sync'] = dict(status='pending', values=values, revision=record.revision + 1,
                                      actor=record.updated_by, attempts=0, error='')


def send_gold(day, values, actor, revision, action='save'):
    root = Path(settings.KHKT_PROJECT_DIR)
    python = root / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    helper = Path(__file__).with_name('khkt_gold_bridge.py').resolve()
    if not python.is_file() or not (root / 'manage.py').is_file():
        raise RuntimeError('Không tìm thấy runtime KHKT để lưu Sổ dẻ.')
    # KHBL dotenv populates os.environ: never leak its DB_NAME/credentials into KHKT.
    runtime_keys = {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'APPDATA', 'LOCALAPPDATA',
                    'PROGRAMDATA', 'USERPROFILE', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'COMSPEC', 'PATHEXT'}
    env = {key: value for key, value in os.environ.items() if key.upper() in runtime_keys}
    env.update(DJANGO_SETTINGS_MODULE='config.settings.prod', PYTHONIOENCODING='utf-8')
    command = 'exec(open(' + repr(str(helper)) + ', encoding="utf-8").read())'
    result = subprocess.run([str(python), str(root / 'manage.py'), 'shell', '--no-imports', '-c', command],
                            cwd=str(root), env=env, input=json.dumps(dict(day=str(day), values=values, actor=actor,
                            revision=revision, action=action), ensure_ascii=False), encoding='utf-8',
                            capture_output=True, timeout=25,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    lines = [line for line in result.stdout.splitlines() if line.startswith('KHBL_GOLD_SYNC:')]
    if result.returncode or not lines:
        raise RuntimeError('KHKT chưa phản hồi lưu Sổ dẻ. Hệ thống sẽ tự thử lại.')
    response = json.loads(lines[-1].split(':', 1)[1])
    if not response.get('ok'):
        raise ValueError(response.get('error') or 'KHKT chưa lưu được Sổ dẻ.')
    if response.get('day') != str(day):
        raise RuntimeError('KHKT phản hồi sai ngày đối soát.')
    return response


def sync_gold_inventory(pk):
    # Lock the inventory while sending so an older retry cannot overwrite newer gold values.
    with transaction.atomic():
        record = DayCloseInventory.objects.select_for_update().get(pk=pk)
        state = dict(record.actual.get('gold_sync') or {})
        if state.get('status') != 'pending':
            return state
        try:
            response = send_gold(record.business_date, state['values'], state['actor'], state['revision'])
            state.update(status='synced', error='', synced_at=timezone.now().isoformat(), saved=response['saved'])
        except Exception as exc:
            state.update(status='pending', error=str(exc)[:1000], next_retry=(timezone.now() + dt.timedelta(minutes=1)).isoformat())
        state['attempts'] = int(state.get('attempts', 0)) + 1
        record.actual = dict(record.actual, gold_sync=state)
        record.save(update_fields=['actual'])
        return state


def sync_pending_gold():
    close_old_connections()
    try:
        pending = DayCloseInventory.objects.filter(target='kk', actual__gold_sync__status='pending').order_by('updated_at')
        for pk, actual in pending.values_list('pk', 'actual')[:10]:
            retry = actual['gold_sync'].get('next_retry')
            if retry and dt.datetime.fromisoformat(retry) > timezone.now():
                continue
            sync_gold_inventory(pk)
    finally:
        close_old_connections()
