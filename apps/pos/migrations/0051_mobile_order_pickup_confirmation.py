from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0050_mobile_order_three_regions')]

    operations = [
        migrations.AddField(
            model_name='mobileordermetadata',
            name='pickup_confirmed_by',
            field=models.CharField(max_length=150, blank=True, default=''),
        ),
        migrations.AddField(
            model_name='mobileordermetadata',
            name='pickup_confirmed_at',
            field=models.DateTimeField(null=True, blank=True),
        ),
    ]
