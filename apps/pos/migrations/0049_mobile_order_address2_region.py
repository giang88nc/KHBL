from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0048_mobile_order_gold_names')]

    operations = [
        migrations.AddField(
            model_name='mobileordermetadata', name='address2',
            field=models.CharField(blank=True, default='', max_length=500),
        ),
        migrations.AddField(
            model_name='mobileordermetadata', name='region_name',
            field=models.CharField(blank=True, db_index=True, default='', max_length=80),
        ),
    ]
