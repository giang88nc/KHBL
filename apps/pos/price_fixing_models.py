"""Snapshots for reference-only gold fixes; separate from retail gold_prices."""
from django.db import models


class GoldReferenceSample(models.Model):
    day = models.DateField()
    slot = models.CharField(max_length=2)
    bucket = models.DateTimeField()
    quote_at = models.DateTimeField()
    bid = models.DecimalField(max_digits=15, decimal_places=6)
    ask = models.DecimalField(max_digits=15, decimal_places=6)
    fx = models.DecimalField(max_digits=15, decimal_places=6)
    coefficient = models.DecimalField(max_digits=9, decimal_places=6)
    sell = models.DecimalField(max_digits=22, decimal_places=6)

    class Meta:
        db_table = 'gold_reference_samples'
        constraints = [models.UniqueConstraint(fields=['day','slot','bucket'], name='gold_ref_sample_bucket')]
        indexes = [models.Index(fields=['day','slot','quote_at'], name='gold_ref_sample_window')]


class GoldReferenceFixing(models.Model):
    day = models.DateField()
    slot = models.CharField(max_length=2)
    closed_at = models.DateTimeField(db_index=True)
    quote_at = models.DateTimeField()
    usd = models.PositiveIntegerField()
    vnd_thousand = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=30)
    sample_count = models.PositiveIntegerField()
    basis = models.JSONField()

    class Meta:
        db_table = 'gold_reference_fixings'
        constraints = [models.UniqueConstraint(fields=['day','slot'], name='gold_ref_one_fix_per_slot')]


class GoldReferenceDay(models.Model):
    day = models.DateField(primary_key=True)
    count = models.PositiveBigIntegerField(default=0)
    source_counts = models.JSONField(default=dict)
    total = models.DecimalField(max_digits=30, decimal_places=6, default=0)
    minimum = models.DecimalField(max_digits=22, decimal_places=6, null=True)
    maximum = models.DecimalField(max_digits=22, decimal_places=6, null=True)
    average = models.DecimalField(max_digits=22, decimal_places=6, null=True)
    minimum_at = models.DateTimeField(null=True)
    maximum_at = models.DateTimeField(null=True)
    minimum_basis = models.JSONField(default=dict)
    maximum_basis = models.JSONField(default=dict)
    first_at = models.DateTimeField(null=True)
    last_at = models.DateTimeField(null=True)

    class Meta:
        db_table = 'gold_reference_days'


class GoldActualCoefficientDay(models.Model):
    """Daily observed actual premium; quote/FX/local revisions have an independent sample count."""
    day = models.DateField(primary_key=True)
    count = models.PositiveBigIntegerField(default=0)
    source_counts = models.JSONField(default=dict)
    total = models.DecimalField(max_digits=32, decimal_places=12, default=0)
    minimum = models.DecimalField(max_digits=26, decimal_places=12, null=True)
    maximum = models.DecimalField(max_digits=26, decimal_places=12, null=True)
    average = models.DecimalField(max_digits=26, decimal_places=12, null=True)
    minimum_at = models.DateTimeField(null=True)
    maximum_at = models.DateTimeField(null=True)
    minimum_basis = models.JSONField(default=dict)
    maximum_basis = models.JSONField(default=dict)
    first_at = models.DateTimeField(null=True)
    last_at = models.DateTimeField(null=True)
    last_quote_at = models.DateTimeField(null=True)
    last_signature = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        db_table = 'gold_actual_coefficient_days'


class GoldReferenceHourlyFixing(models.Model):
    """Immutable first valid Ask observed at each Vietnam hour boundary."""
    slot_at = models.DateTimeField(unique=True)
    quote_at = models.DateTimeField()
    recorded_at = models.DateTimeField()
    usd = models.DecimalField(max_digits=15, decimal_places=6)
    fx = models.DecimalField(max_digits=15, decimal_places=6)
    vnd_luong = models.DecimalField(max_digits=22, decimal_places=6)
    basis = models.JSONField(default=dict)

    class Meta:
        db_table = 'gold_reference_hourly_fixings'
