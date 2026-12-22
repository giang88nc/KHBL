"""Phiên và lịch sử kiểm kê thuộc KHBL. Không thay đổi cấu trúc PMV."""
import uuid

from django.db import models
from django.utils import timezone


class StockCount(models.Model):
    target = models.CharField(max_length=10)
    name = models.CharField(max_length=120)
    gold = models.CharField(max_length=100, blank=True)
    group = models.CharField(max_length=255, blank=True)
    section = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.CharField(max_length=150)
    closed_at = models.DateTimeField(null=True)
    closed_by = models.CharField(max_length=150, blank=True)
    total = models.PositiveIntegerField()
    done = models.PositiveIntegerField(default=0)
    revision = models.PositiveIntegerField(default=0)
    epoch = models.UUIDField(default=uuid.uuid4)

    class Meta:
        db_table = 'stock_count'
        indexes = [models.Index(fields=['target', 'closed_at', 'id'], name='stock_count_state')]
        constraints = [
            models.CheckConstraint(condition=models.Q(done__lte=models.F('total')), name='stock_done_lte_total'),
        ]


class StockCountLine(models.Model):
    """Danh sách lúc mở phiên, kể cả khi sản phẩm rời kho hoặc chuyển quầy."""
    session = models.ForeignKey(StockCount, on_delete=models.PROTECT, related_name='lines')
    position = models.PositiveIntegerField()
    product_id = models.CharField(max_length=100)
    code = models.CharField(max_length=100)
    attributes = models.JSONField()
    checked_at = models.DateTimeField(null=True)
    checked_by = models.CharField(max_length=150, blank=True)

    class Meta:
        db_table = 'stock_count_line'
        constraints = [
            models.UniqueConstraint(fields=['session', 'code'], name='stock_count_code'),
            models.UniqueConstraint(fields=['session', 'position'], name='stock_count_position'),
        ]


class StockCountEvent(models.Model):
    """Nhật ký bổ sung theo mã, không xóa lần quét cũ khi kiểm lại."""
    target = models.CharField(max_length=10)
    session = models.ForeignKey(StockCount, null=True, on_delete=models.PROTECT)
    code = models.CharField(max_length=100)
    action = models.CharField(max_length=8, choices=(('scan', 'Đã kiểm'), ('reset', 'Kiểm lại')))
    at = models.DateTimeField(default=timezone.now)
    by = models.CharField(max_length=150)

    class Meta:
        db_table = 'stock_count_event'
        indexes = [models.Index(fields=['target', 'code', 'id'], name='stock_event_by_code')]
