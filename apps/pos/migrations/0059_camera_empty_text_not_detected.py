from django.db import migrations
from django.db.models import Q


def normalize_empty_text(apps,schema_editor):
    photo=apps.get_model('pos','MobileCameraPhoto')
    # Multiple-code ambiguity remains explicit; all other empty/NULL RAW is not detected.
    photo.objects.using(schema_editor.connection.alias).filter(
        Q(qr_text='')|Q(qr_text__isnull=True)).exclude(qr_state='multiple_qr').update(qr_state='not_detected')


class Migration(migrations.Migration):
    dependencies=[('pos','0058_mobile_order_shipping_cost_receiver')]
    operations=[migrations.RunPython(normalize_empty_text,migrations.RunPython.noop)]
