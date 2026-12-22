"""TUẦN TỰ HÓA mọi thao tác lên GIỎ (phiếu đang làm) của cùng một phiên đăng nhập — 05/10/2026.

Giỏ nằm trong Django session theo kiểu đọc → sửa → ghi cả cục. Hai request cùng phiên chạy chồng nhau (quét liên
tiếp, 2 tab, vừa quét vừa bấm bớt…) thì request ghi sau đè mất phần của request ghi trước — món vừa quét biến
mất mà không báo gì. Decorator này cho mỗi phiên đúng MỘT thao tác chạy tại một thời điểm.

⚠ Session đã được middleware nạp TRƯỚC khi view chạy (AuthenticationMiddleware đọc `request.session`), nên đợi
được khóa rồi vẫn phải NẠP LẠI session — nếu không thao tác đến sau vẫn sửa trên bản cũ.

Khóa dùng `cache.add` (nguyên tử). Web chạy một tiến trình waitress nên cache mặc định trong bộ nhớ là đủ; hết hạn
tự nhả sau KHOA_TOI_DA giây phòng khi tiến trình chết giữa chừng."""
import functools
import time

from django.core.cache import cache
from django.http import HttpResponse

KHOA_TOI_DA = 60          # giây — chỉ để khóa không treo mãi nếu tiến trình chết
CHO_TOI_DA = 20           # giây — đợi thao tác trước xong; quá hạn thì báo bận, KHÔNG chạy chồng
BUOC = 0.05


def _key(request):
    sk = request.session.session_key
    return f"khbl:gio:{sk}" if sk else ""


def nap_lai_session(request):
    """Bỏ bản session đã nạp sẵn để lần truy cập kế tiếp đọc lại từ kho lưu."""
    s = request.session
    if hasattr(s, "_session_cache"):
        try:
            del s._session_cache
        except AttributeError:
            pass


MSG_BAN = "Máy đang xử lý thao tác trước trên phiếu này — chờ vài giây rồi bấm lại."


def tao(khi_ban=None):
    """Trả decorator `tuan_tu`. `khi_ban(request)` dựng response khi đợi quá CHO_TOI_DA giây (htmx KHÔNG swap
    mã 4xx nên view nên trả mảnh OOB có toast); không truyền thì trả 409 chữ thường."""
    def tuan_tu(view):
        @functools.wraps(view)
        def _w(request, *a, **kw):
            key = _key(request)
            if not key:
                return view(request, *a, **kw)
            han = time.monotonic() + CHO_TOI_DA
            while not cache.add(key, 1, KHOA_TOI_DA):
                if time.monotonic() >= han:
                    if khi_ban:
                        return khi_ban(request)
                    return HttpResponse(MSG_BAN, status=409, content_type="text/plain; charset=utf-8")
                time.sleep(BUOC)
            try:
                nap_lai_session(request)
                return view(request, *a, **kw)
            finally:
                cache.delete(key)
        return _w
    return tuan_tu
