from django.test import SimpleTestCase
from apps.pos.deposit_requirements import clean

class RequirementsTests(SimpleTestCase):
    def test_formatting_newlines_and_icons_preserved(self):
        value='<p><b>Cặp nhẫn</b><br>💎 khắc tên</p><ul><li><u>Size 14</u></li></ul>'
        self.assertEqual(clean(value),value)
    def test_active_content_and_attributes_stripped(self):
        value='<script>alert(1)</script><p onclick="bad()"><strong style="color:red">Nội dung</strong><img src=x onerror=bad()></p><iframe>bad</iframe>'
        self.assertEqual(clean(value),'<p><strong>Nội dung</strong></p>')
    def test_length_limit_is_enforced(self):
        with self.assertRaises(ValueError):clean('a'*20001)
