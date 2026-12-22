from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0054_mobile_order_items_pending')]
    operations = [migrations.AddField(
        model_name='moneyflowpayment', name='received_account_before',
        field=models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True),
    )]
