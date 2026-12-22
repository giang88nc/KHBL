from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('pos', '0066_gold_actual_coefficient_day')]
    operations = [
        migrations.AddField(model_name='goldreferenceday', name='source_counts', field=models.JSONField(default=dict)),
        migrations.AddField(model_name='goldactualcoefficientday', name='source_counts', field=models.JSONField(default=dict)),
    ]
