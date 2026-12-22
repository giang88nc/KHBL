from apps.pmv import gateway
from apps.pmv.models import PmvState, pmv_user_for_web_user
from django.core import signing

from . import services as S

# Nhãn phiên bản hiện ở chân trang — đổi khi lên giai đoạn mới
KHBL_VER = "GĐ0 · Track C"


def khbl(request):
    """Dữ liệu dùng chung mọi trang: tài khoản PMV gắn với user web, cờ khóa ghi,
    thông tin tiệm cho chân trang."""
    pu = None
    if getattr(request, "user", None) and request.user.is_authenticated:
        pu = pmv_user_for_web_user(request.user)
    try:
        tiem = S.thong_tin_tiem()
    except Exception:
        tiem = {}
    employee = request.session.get("mobile_employee") or {}
    employee_id = employee.get("id")
    if employee_id:
        camera_identity = {
            "key": "employee:" + str(employee_id),
            "employee_id": employee_id,
            "name": employee.get("full_name") or request.user.get_full_name() or "khach",
        }
    elif getattr(request, "user", None) and request.user.is_authenticated:
        camera_identity = {
            "key": "web:" + str(request.user.pk),
            "employee_id": None,
            "name": request.user.get_full_name() or request.user.get_username(),
        }
    else:
        camera_identity = None
    camera_module = next((module for prefix, module in (
        ("/banle/khach-hang/", "KHACH_HANG"),
        ("/banle/ban-hang/", "BAN_HANG"),
        ("/banle/thau-vao/", "THAU_VAO"),
        ("/banle/dat-coc/", "DAT_COC"),
    ) if request.path.startswith(prefix)), "")
    camera_gallery = None
    if camera_module and getattr(request, "user", None) and request.user.is_authenticated:
        camera_gallery = signing.dumps(
            {"user_id": request.user.pk, "module": camera_module},
            salt="camera-web-gallery",
        )
    return {
        "pmv_user": pu,
        "tiem": tiem,
        "khbl_ver": KHBL_VER,
        "write_lock": PmvState.get("pmv_write_lock") == "1",
        # Đích dữ liệu — băng cảnh báo trên đầu mọi trang, để không bao giờ nhầm
        # đang thao tác trên bản thử hay trên dữ liệu thật của tiệm.
        "pmv_dich": gateway.dich_hien_tai(),
        "pmv_dich_mo_ta": gateway.mo_ta_dich(),
        "pmv_ghi_kk": gateway.duoc_ghi_kk(),
        "quyen_muc": quyen_muc(getattr(request, "user", None)),
        "mobile_camera_owner": signing.dumps(camera_identity, salt="camera-owner") if camera_identity else "",
        "mobile_camera_gallery": camera_gallery or "",
    }


def quyen_muc(user):
    """Mục nào tài khoản được XEM — thanh menu chỉ vẽ những mục này (GĐ chốt 13/09/2026).

    Bảng danh mục + hàm kiểm nằm ở ``apps/pos/quyen.py``, dùng chung với các trang đích nên menu và
    trang không bao giờ lệch nhau: hiện trên menu tức là bấm vào mở được."""
    from . import quyen as Q

    return Q.cua_user(user)
