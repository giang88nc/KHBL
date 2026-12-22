from django.db import migrations


GOLD_NAMES = {
    '18K': '610', 'D18K': '610', '610': '610',
    '24K': '980', 'D24K': '980', '980': '980',
    'N9999': '9999', 'D9999': '9999', '9999': '9999',
}


def normalize_gold_names(apps, schema_editor):
    Item = apps.get_model('pos', 'MobileOrderItem')
    alias = schema_editor.connection.alias
    pending = []
    for item in Item.objects.using(alias).only('id', 'gold_code', 'gold_name').iterator(chunk_size=1000):
        code = (item.gold_code or '').strip().upper()
        name = GOLD_NAMES.get(code, code)
        if item.gold_name != name:
            item.gold_name = name
            pending.append(item)
        if len(pending) >= 1000:
            Item.objects.using(alias).bulk_update(pending, ['gold_name'])
            pending.clear()
    if pending:
        Item.objects.using(alias).bulk_update(pending, ['gold_name'])


class Migration(migrations.Migration):
    dependencies = [('pos', '0047_mobile_order_item_names')]

    operations = [migrations.RunPython(normalize_gold_names, migrations.RunPython.noop)]
