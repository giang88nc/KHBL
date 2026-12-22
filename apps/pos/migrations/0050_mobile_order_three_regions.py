from django.db import migrations


def to_three_regions(apps, schema_editor):
    Order = apps.get_model('pos', 'MobileOrderMetadata')
    manager = Order.objects.using(schema_editor.connection.alias)
    for old in ('Đông Bắc', 'Tây Bắc', 'Đồng bằng sông Hồng'):
        manager.filter(region_name=old).update(region_name='Miền Bắc')
    for old in ('Bắc Trung Bộ', 'Nam Trung Bộ', 'Tây Nguyên'):
        manager.filter(region_name=old).update(region_name='Miền Trung')
    for old in ('Đông Nam Bộ', 'Đồng bằng sông Cửu Long'):
        manager.filter(region_name=old).update(region_name='Miền Nam')


class Migration(migrations.Migration):
    dependencies = [('pos', '0049_mobile_order_address2_region')]
    operations = [migrations.RunPython(to_three_regions, migrations.RunPython.noop)]
