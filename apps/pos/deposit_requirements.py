"""Nội dung yêu cầu dạng rich text gọn; chỉ lưu markup định dạng an toàn."""
from html import escape
from html.parser import HTMLParser

class Cleaner(HTMLParser):
    allowed={'p','div','br','strong','b','em','i','u','ul','ol','li','blockquote'}
    blocked={'script','style','iframe','svg','math','object','embed','template'}
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in self.blocked:self.skip+=1
        elif not self.skip and tag in self.allowed:self.parts.append('<'+tag+'>')
    def handle_endtag(self,tag):
        if tag in self.blocked:self.skip=max(0,self.skip-1)
        elif not self.skip and tag in self.allowed and tag!='br':self.parts.append('</'+tag+'>')
    def handle_startendtag(self,tag,attrs):
        if tag in self.allowed and not self.skip:self.parts.append('<'+tag+'>')
    def handle_data(self,data):
        if not self.skip:self.parts.append(escape(data,quote=False))

def clean(value):
    value=str(value or '')
    if len(value)>20000:raise ValueError('Nội dung yêu cầu tối đa 20.000 ký tự.')
    parser=Cleaner();parser.feed(value);parser.close()
    result=''.join(parser.parts).strip()
    if len(result)>20000:raise ValueError('Nội dung yêu cầu tối đa 20.000 ký tự.')
    return result


TEMPLATES = {
    'pair':'<p>Đặt 2 nhẫn giống y mẫu:</p><p>Yêu cầu:</p><p>Ni:</p><p>khắc tên:</p>',
    'other':'<p>Yêu cầu:</p>',
}


def flags(data):
    enabled=bool(data.get('RequirementsEnabled'))
    return {'requirements_enabled':enabled,'requirements_template':data.get('RequirementsTemplate') or 'pair',
            'document_type':'order' if enabled else 'deposit'}


class TextSummary(HTMLParser):
    def __init__(self):super().__init__(convert_charrefs=True);self.parts=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('p','div','br','li','ul','ol'):self.parts.append(' ')
    def handle_endtag(self,tag):
        if tag in ('p','div','li'):self.parts.append(' ')
    def handle_data(self,data):self.parts.append(data)


def summary(value):
    parser=TextSummary();parser.feed(clean(value));parser.close()
    return ' '.join(''.join(parser.parts).split())
