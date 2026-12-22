from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies=[('pos','0068_gold_reference_hourly_fixing')]
    operations=[migrations.AddField(model_name='checkbill',name='source_type',
        field=models.CharField(max_length=10,default='RETAIL',choices=[('RETAIL','Hóa đơn'),('DEPOSIT','Cọc')]))]
