"""Chỉ giản lược HTML trả về sau khi đã đồng bộ và đọc lại dữ liệu của phiếu."""
import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder


_PARTIAL = {
    "ban_dat", "ban_quet", "ban_xoa", "ban_doi_them", "ban_doi_xoa",
    "ban_doi_tinh_lai", "ban_coc", "ban_anh_len", "ban_anh_xoa", "ban_ck_quet",
}


def _version(name, *values):
    data = json.dumps(values, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":"))
    return name + "-" + hashlib.blake2s(data.encode(), digest_size=12).hexdigest()


def prepare(request, ctx):
    """So với từng vùng thực sự có trên máy quầy, không dùng trạng thái chung giữa các tab.

    Header chỉ dùng chọn phần hiển thị, không truyền giá trị hoặc quyết định nghiệp vụ.
    Thiếu dấu phiên bản, lỗi, mở/chốt hoặc chuyển phiếu đều gửi lại các vùng của phiếu.
    """
    g, t = ctx["g"], ctx["t"]
    route = getattr(getattr(request, "resolver_match", None), "url_name", "")
    known = set(request.headers.get("X-Pos-Parts", "").split(","))
    partial = (route in _PARTIAL and not ctx.get("loi_phieu") and not ctx.get("scan_err")
               and not ctx.get("phieu_chot") and not ctx.get("dong_modal") and not ctx.get("in_html"))
    state = (g.get("trn_id"), g.get("bill_code"), g.get("status"), ctx["dang_sua"],
             ctx["ngay"], ctx["hom_nay"], ctx["khoa_ngay_cu"])
    pending = [(r.get("BillCode") or r.get("TrnID"), r.get("CreatedDate")) for r in ctx["treo"]]
    versions = {
        "staff": _version("staff", ctx["nvs"]),
        "info": _version("info", state, g.get("emp"), g.get("emp_sup"), ctx["ten_nv"],
                         ctx["ten_nv_sup"], g.get("cust"), pending),
        "ban": _version("ban", state, g["ban"], ctx["ma_du_kien"], ctx["coc_sp"],
                        ctx.get("scan_err"), ctx.get("scan_val")),
        "doi": _version("doi", state, g["doi"], ctx["loai_de"], ctx["hm_ngang"],
                        ctx["doi_ngang_ui"], ctx["anh_doi"]),
        "foot": _version("foot", state, ctx["co_don"], bool(g["doi"]), g.get("gio")),
        # Chỉ rút gọn vùng tổng khi trả tiền mặt. Thông tin đối soát, QR và ngân hàng
        # luôn dựng lại, kể cả khi số tiền không đổi.
        "tong": _version("tong", state, t, g.get("ghi_chu"), ctx["coc_ids"], ctx["coc_ds"],
                         ctx["coc_loi"], ctx.get("coc_mo")),
    }
    force = {"ban_quet": "ban", "ban_doi_them": "doi", "ban_coc": "tong",
             "ban_anh_len": "doi", "ban_anh_xoa": "doi"}.get(route)
    skip = {k: True for k, v in versions.items() if partial and v in known and k != force}
    if t["pay_method"] != "cash":
        skip.pop("tong", None)
    if route == "ban_dat":
        info = {"emp", "emp_sup", "cust_id", "document_phone"}
        if info.intersection(request.POST):
            skip.pop("info", None)
        # Cần trả cả giá trị sau chuẩn hóa khi sửa tiền hoặc ghi chú.
        if set(request.POST) - info - {"csrfmiddlewaretoken"}:
            skip.pop("tong", None)
    # Tab trước P1 không có #pos-staff. JSON cho tab mới nằm trong ban.html.
    if versions["staff"] in known or not request.headers.get("X-Pos-Parts"):
        skip["staff"] = True
    ctx.update(pos_v=versions, pos_skip=skip)
