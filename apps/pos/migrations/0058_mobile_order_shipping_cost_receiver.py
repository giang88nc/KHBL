from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0057_mobile_order_pickup_delivery')]
    operations = [
        migrations.AddField(model_name='mobileordermetadata', name='pickup_fee_shop', field=models.DecimalField(max_digits=18, decimal_places=0, default=0)),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_fee_customer', field=models.DecimalField(max_digits=18, decimal_places=0, default=0)),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_fee_total', field=models.DecimalField(max_digits=18, decimal_places=0, default=0)),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_receiver_name', field=models.CharField(max_length=255, blank=True, default='')),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_receiver_phone', field=models.CharField(max_length=30, blank=True, default='')),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_receiver_address', field=models.CharField(max_length=500, blank=True, default='')),
    ]
