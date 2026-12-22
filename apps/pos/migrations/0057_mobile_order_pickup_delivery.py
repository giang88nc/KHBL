from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0056_mobile_order_pickup_image')]
    operations = [
        migrations.AddField(model_name='mobileordermetadata', name='pickup_method', field=models.CharField(max_length=16, default='store')),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_fee_payer', field=models.CharField(max_length=12, default='shop')),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_employee_id', field=models.CharField(max_length=64, blank=True, default='')),
        migrations.AddField(model_name='mobileordermetadata', name='pickup_employee_name', field=models.CharField(max_length=255, blank=True, default='')),
    ]
