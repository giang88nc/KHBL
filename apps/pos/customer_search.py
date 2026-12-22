"""Chỉ mục tìm ứng viên KK cho ô gợi ý bán hàng. Không trả hồ sơ từ MySQL."""
import hashlib
import logging
import re
from datetime import timedelta

from django.conf import settings
from django.db import close_old_connections, connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.pmv import gateway
from . import customer_phones as phones
from .models import CustomerSearch, CustomerSearchState

log = logging.getLogger(__name__)
_SOURCE = "kk"
_BATCH = 500
_REFRESH = timedelta(minutes=15)
_MAX_AGE = timedelta(seconds=90)
_LOCK = "khbl.customer_search.kk"

# I_CUSTOMER không có updated_at. Không coi LastTradingDate là mốc đồng bộ.
# DMV chỉ là tín hiệu để bỏ qua chỉ mục khi có thay đổi/đang ghi. Đọc lại KK
# với chính điều kiện tìm kiếm của màn bán trước khi hiển thị bất kỳ dòng nào.
_MARKER_SQL = """
SELECT @@SERVERNAME AS host, DB_NAME() AS dbname, DB_ID() AS dbid, d.create_date AS started, i.user_updates, i.last_user_update, i.object_id
FROM sys.dm_db_index_usage_stats i WITH (NOLOCK) CROSS JOIN sys.databases d WITH (NOLOCK)
WHERE d.database_id=2 AND i.database_id=DB_ID() AND i.object_id=OBJECT_ID('dbo.I_CUSTOMER') AND i.index_id=1
AND NOT EXISTS (SELECT 1 FROM sys.dm_tran_database_transactions t WITH (NOLOCK)
                JOIN sys.dm_tran_active_transactions a WITH (NOLOCK) ON a.transaction_id=t.transaction_id
                WHERE t.database_id=DB_ID() AND a.transaction_type=1 AND t.database_transaction_log_record_count>0)
"""
_ROWS_SQL = """
SELECT CustID, CustName, CustCode, Phone, GhiChu2, GhiChu3, CMND, LastTradingDate,
       CASE WHEN Active='1' THEN 1 ELSE 0 END AS IsActive,
       DENSE_RANK() OVER (PARTITION BY LastTradingDate ORDER BY CustName) AS NameRank
FROM I_CUSTOMER WITH (NOLOCK)
WHERE CustID<>?
"""


def _read(sql, args=()):
    return gateway.pmv_read(sql, args, target=_SOURCE, tag="pos-customer-search",
                            timeout=3, query_timeout=4, audit=False)


def _marker():
    rows = _read(_MARKER_SQL)
    if len(rows) != 1 or rows[0]["user_updates"] is None:
        return None
    return hashlib.sha256(repr(("rank-v1", sorted(rows[0].items()))).encode()).hexdigest()


def _collect(walk_in, previous):
    # Lưu thứ tự do KK sắp cho từng ngày, không sắp tên theo collation MySQL.
    # Chỉ vị trí trong ngày bị tác động khi LastTradingDate thay đổi.
    pending = []
    count = 0
    seen = set()
    for batch in gateway.pmv_read_stream(_ROWS_SQL, (walk_in,), tag="pos-customer-search",
                                         target=_SOURCE, chunk=_BATCH, timeout=5, query_timeout=20):
        for cid, name, code, main, second, third, cmnd, traded, active, position in batch:
            if not cid or cid in seen:
                raise ValueError("Mã khách thiếu hoặc trùng khi đọc KK")
            seen.add(cid)
            count += 1
            # Cả hồ sơ ngừng dùng cũng tham gia TOP 1 khi tìm SĐT chính xác.
            # Không đưa hồ sơ đó vào LIKE, không ghép số qua ranh giới trường.
            fields = (main, second, third, cmnd, name, code)
            digest = hashlib.blake2b(repr((fields, traded, position, active)).encode(), digest_size=16).digest()
            if previous.pop(cid, None) == digest:
                continue
            numbers = [phones.phone_key(v) for v in fields[:3]]
            terms = "\x1f".join(v or "" for v in fields) if active else ""
            pending.append(CustomerSearch(
                cust_id=cid, terms=terms, fingerprint=digest, position=position,
                last_trading_date=timezone.make_aware(traded) if traded else None,
                **{k: v if phones.valid(v) else None for k, v in zip(phones.KEYS, numbers)},
            ))
        if len(pending) >= _BATCH:
            _publish(pending)
            pending.clear()
    if pending:
        _publish(pending)
    return count


def _publish(rows):
    CustomerSearch.objects.bulk_create(
        rows, batch_size=_BATCH, update_conflicts=True,
        unique_fields=["cust_id"] if connection.features.supports_update_conflicts_with_target else None,
        update_fields=[*phones.KEYS, "terms", "fingerprint", "position", "last_trading_date"],
    )


def _sync(force):
    from .services import WALK_IN
    stamp = _marker()
    if not stamp:
        return "busy"
    now = timezone.now()
    state = CustomerSearchState.objects.filter(pk=_SOURCE).first()
    if (not force and state and state.marker == stamp
            and timedelta(0) <= now - state.synced_at < _REFRESH):
        if now - state.checked_at >= _MAX_AGE / 3:
            state.checked_at = now
            state.save(update_fields=["checked_at"])
        return "current"

    previous = dict(CustomerSearch.objects.values_list("cust_id", "fingerprint").iterator(chunk_size=2000))
    with transaction.atomic():
        count = _collect(WALK_IN, previous)
        actual = _read("SELECT COUNT(*) AS n FROM I_CUSTOMER WITH (NOLOCK) WHERE CustID<>?", (WALK_IN,))
        if not count or count != actual[0]["n"] or _marker() != stamp:
            transaction.set_rollback(True)
            return "retry"
        obsolete = list(previous)
        for i in range(0, len(obsolete), _BATCH):
            CustomerSearch.objects.filter(pk__in=obsolete[i:i + _BATCH]).delete()
        if CustomerSearch.objects.count() != count:
            raise ValueError("Số dòng chỉ mục khách không khớp KK")
        now = timezone.now()
        CustomerSearchState.objects.update_or_create(
            source=_SOURCE, defaults=dict(marker=stamp, row_count=count, synced_at=now, checked_at=now))
    return "synced"


def sync(*, force=False):
    """Chỉ chạy từ scheduler hoặc khi khởi tạo. Không đồng bộ trên request."""
    if not settings.POS_CUSTOMER_SEARCH or connection.vendor != "mysql" or gateway.dich_hien_tai() != _SOURCE:
        return "disabled"
    with connection.cursor() as cursor:
        cursor.execute("SELECT GET_LOCK(%s,0)", [_LOCK])
        if cursor.fetchone()[0] != 1:
            return "busy"
        try:
            return _sync(force)
        finally:
            cursor.execute("SELECT RELEASE_LOCK(%s)", [_LOCK])


def scheduled_sync():
    close_old_connections()
    try:
        sync()
    except Exception as exc:
        # Không đưa thông tin khách hoặc câu lệnh có tham số vào log.
        log.warning("Không đồng bộ được chỉ mục khách KK (%s)", type(exc).__name__)
    finally:
        close_old_connections()


def _candidate_ids(query, number, limit):
    if phones.valid(number):
        # Giữ TOP 1 trên toàn KK khi số trùng, kể cả hồ sơ không hoạt động.
        ids = CustomerSearch.objects.filter(
            Q(phone=number) | Q(phone2=number) | Q(phone3=number)
        ).values_list("cust_id", flat=True)[:2]
        return list(ids) if len(ids) == 1 else []
    # Tìm tập ứng viên rộng cho tên, KK quyết định LIKE có dấu. Nếu có
    # bất kỳ dòng nào không khớp, thực hiện lại truy vấn P1 trên toàn KK.
    digits = query.isascii() and query.isdigit()
    if digits:
        where = "LOCATE(CAST(%s AS BINARY), CAST(terms AS BINARY)) > 0"
    else:
        where = "LOCATE(%s, terms COLLATE utf8mb4_0900_ai_ci) > 0"
    # LIMIT trên chỉ mục ngày có thể gây 70k lượt đọc ngẫu nhiên với dãy
    # hiếm. Chỉ dò theo ngày khi gõ ít số, còn lại đọc tuần tự bảng gọn.
    hint = "" if digits and len(query) <= 2 else "IGNORE INDEX (cust_search_order)"
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT cust_id, last_trading_date, position FROM customer_search {hint} WHERE {where} "
            "ORDER BY last_trading_date DESC, position LIMIT %s", [query, limit + 1])
        rows = cursor.fetchall()
    # KK không có khóa sắp phụ khi trùng ngày và tên. Không tự chọn thứ tự
    # hoặc cắt ngang nhóm đồng hạng ở biên TOP 25.
    if any(a[1:] == b[1:] for a, b in zip(rows, rows[1:])):
        return []
    return [row[0] for row in rows[:limit]]


def candidates(client, query, limit):
    """None = tìm trên toàn bộ KK. Chỉ dùng cho gợi ý nhập tay."""
    if (not settings.POS_CUSTOMER_SEARCH or client.target != _SOURCE or connection.vendor != "mysql"
            or limit != 25 or len(query) > 64 or any(ch in query for ch in "%_[]|'")
            or not query.isprintable()):
        return None
    number = phones.phone_key(query)
    if re.fullmatch(r"(?:[0-9]{9}|[0-9]{12})", number):
        return None
    try:
        state = CustomerSearchState.objects.filter(pk=_SOURCE).first()
        if not state or not state.row_count or not timedelta(0) <= timezone.now() - state.checked_at < _MAX_AGE:
            return None
        ids = _candidate_ids(query, number, limit)
        if not ids or state.marker != _marker():
            return None
        return ids
    except Exception as exc:
        log.warning("Bỏ qua chỉ mục khách, tra trực tiếp KK (%s)", type(exc).__name__)
        return None
