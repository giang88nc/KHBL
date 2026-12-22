"""Tái sử dụng bản biên dịch các mảnh bán hàng, vẫn kiểm tra nội dung khi F5."""
from django.template import Template, TemplateDoesNotExist
from django.template.loaders.filesystem import Loader as FileLoader


class Loader(FileLoader):
    fragments = frozenset({
        "pos/_ban_oob.html", "pos/_ban_info.html", "pos/_ban_ban.html", "pos/_ban_doi.html",
        "pos/_ban_doi_hinh_o.html", "pos/_ban_tong.html", "pos/_ban_foot.html",
        "pos/_ban_coc_ds.html", "pos/_ban_coc_nut.html", "pos/_khach_goiy.html",
        "pos/_nv_goiy.html", "partials/messages.html",
        # CHECK BILL (22/12/2026): khối số liệu + các mảnh mà mỗi lần quét đều vẽ
        "pos/_check_bill_so_lieu.html", "pos/_check_bill_kq.html", "pos/_check_bill_kpi_da.html",
        "pos/_check_bill_nhom.html", "pos/_check_bill_nhom_dau.html", "pos/_check_bill_nhom_dong.html",
        "pos/_check_bill_chan.html", "pos/_check_bill_ds_dong.html", "pos/_check_bill_quet_delta.html",
        "pos/_check_bill_thieu_tm.html",
    })

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._compiled = {}

    def get_template(self, template_name, skip=None):
        if template_name in self.fragments and not skip:
            for origin in self.get_template_sources(template_name):
                try:
                    source = self.get_contents(origin)
                except TemplateDoesNotExist:
                    continue
                cached = self._compiled.get(origin.name)
                if cached is not None and cached.source == source:
                    return cached
                compiled = Template(source, origin, template_name, self.engine)
                self._compiled[origin.name] = compiled
                return compiled
        return super().get_template(template_name, skip)

    def reset(self):
        self._compiled.clear()
