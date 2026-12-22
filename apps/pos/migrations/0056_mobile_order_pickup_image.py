from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0055_money_flow_qr_account_baseline')]
    operations = [migrations.AddField(
        model_name='mobileordermetadata', name='pickup_image',
        field=models.BinaryField(null=True, blank=True),
    )]
