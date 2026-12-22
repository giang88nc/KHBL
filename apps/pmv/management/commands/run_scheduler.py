"""Tiến trình scheduler RIÊNG (RESET_KHBL.bat / ops/vanhanh tự bật) — job khai ở config/scheduler.py.

KHÓA CHẠY ĐƠN (07/10/2026): tiến trình chiếm cổng 127.0.0.1:8109 suốt đời — bản thứ 2
(bật từ bất kỳ đâu, ở bất kỳ mức quyền nào) không chiếm được cổng thì THOÁT NGAY, không
bao giờ có 2 scheduler chạy job đôi (đối soát, ghi KK…). Tiến trình chết — kể cả bị giết
hay mất điện — Windows tự nhả cổng. Động cơ vận hành nhìn cổng này để biết scheduler sống.
Đổi cổng: KHBL_SCHEDULER_KHOA_CONG trong .env VÀ ops/vanhanh/cauhinh_khbl.ps1.

NHẬT KÝ XOAY VÒNG (22/12/2026): logs/scheduler.log từng là stdout do cmd `>>` của vanhanh.ps1
giữ suốt đời (không đổi tên được) → không xoay vòng, phình 8,9 GB. Khi biến môi trường
KHBL_SCHEDULER_LOG_XOAY=1 (đặt ở cauhinh_khbl.ps1, đồng thời chuyển cmd sang tệp khác), tiến trình
tự ghi logs/scheduler.log: sang ngày mới hoặc vượt trần dung lượng thì đổi tên vào logs/scheduler/
scheduler-YYYY-MM-DD[_HHMMSS].log, nén .gz ở luồng nền, giữ GIU_BAN bản mới nhất. Tệp đang ghi
lớn hơn 1 GB (tệp cũ chưa xử lý) → KHÔNG tiếp quản, ghi ra stdout như cũ.
"""
import datetime as dt
import gzip
import io
import logging
import os
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

from django.core.management.base import BaseCommand

KHOA_CONG = int(os.environ.get("KHBL_SCHEDULER_KHOA_CONG", "8109"))
GIU_BAN = 30                          # số bản .gz giữ lại trong logs/scheduler/
TRAN_BYTE = 100 * 1024 * 1024         # vượt trần trong ngày → xoay sớm (chặn log chạy loạn)
TEP_CU_QUA_LON = 1024 * 1024 * 1024   # tệp đang ghi > 1 GB = tệp cũ chưa xử lý → không đụng


def giu_khoa_chay_don(cong):
    """Chiếm 127.0.0.1:<cong>. Trả socket (phải giữ tham chiếu tới hết đời tiến trình) hoặc
    None nếu đã có tiến trình khác giữ. Socket Python mặc định KHÔNG kế thừa sang tiến
    trình con (PEP 446)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        s.bind(("127.0.0.1", cong))
        s.listen(1)
    except OSError:
        s.close()
        return None
    return s


class TepLogXoayVong(io.TextIOBase):
    """Đối tượng thay sys.stdout + sys.stderr (giống `2>&1` cũ). An toàn đa luồng (job APScheduler
    chạy ở pool luồng). Chỉ đụng tệp đang ghi và các tệp scheduler-*.log[.gz] trong thư mục lưu."""

    def __init__(self, duong, thu_muc_luu, giu=GIU_BAN, tran=TRAN_BYTE):
        self._duong = Path(duong)
        self._luu = Path(thu_muc_luu)
        self._giu = giu
        self._tran = tran
        self._khoa = threading.RLock()
        self._khoa_nen = threading.Lock()
        self._hoan_den = 0.0  # đổi tên lỗi (tệp đang bị mở) → thử lại sau 5 phút
        self._luu.mkdir(parents=True, exist_ok=True)
        self._mo()
        self._nen_nen()  # dọn bản thô sót lại từ lần chạy trước (tắt giữa chừng)

    def _mo(self):
        self._f = open(self._duong, "a", encoding="utf-8", errors="replace", buffering=1)
        st = os.stat(self._duong)
        self._co = st.st_size
        # tệp còn nội dung của ngày cũ → lượt ghi đầu sẽ xoay nó vào đúng ngày của nó
        self._ngay = dt.date.fromtimestamp(st.st_mtime) if st.st_size else dt.date.today()

    def _xoay(self, hom_nay):
        if time.monotonic() < self._hoan_den:
            return
        self._f.close()
        # sang ngày: scheduler-YYYY-MM-DD.log · vượt trần: kèm giờ (scheduler-YYYY-MM-DD_HHMMSS.log)
        ten = f"scheduler-{self._ngay:%Y-%m-%d}" if hom_nay != self._ngay else \
            f"scheduler-{self._ngay:%Y-%m-%d}_{dt.datetime.now():%H%M%S}"
        dich = self._luu / f"{ten}.log"
        thu = 0
        while dich.exists() or Path(f"{dich}.gz").exists():  # os.replace ĐÈ tệp trùng tên → phải tránh
            thu += 1
            dich = self._luu / f"{ten}_{thu}.log"
        loi = None
        try:
            os.replace(self._duong, dich)
        except OSError as exc:
            loi = exc
            self._hoan_den = time.monotonic() + 300
        self._mo()
        if loi is None:
            self._ngay = hom_nay
            self._nen_nen()
        else:
            self._f.write(f"[nhật ký] không đổi tên được {self._duong} → {dich}: {loi} (thử lại sau 5 phút)\n")

    def _nen_nen(self):
        threading.Thread(target=self._nen_va_don, name="nen-log-scheduler", daemon=True).start()

    def _nen_va_don(self):
        with self._khoa_nen:
            try:
                for tam in self._luu.glob("scheduler-*.log.gz.tmp"):
                    tam.unlink()
                for tho in sorted(self._luu.glob("scheduler-*.log")):
                    tam = tho.with_name(tho.name + ".gz.tmp")
                    st = tho.stat()
                    with open(tho, "rb") as a, gzip.open(tam, "wb", compresslevel=6) as b:
                        shutil.copyfileobj(a, b, 1024 * 1024)
                    gz = tho.with_name(tho.name + ".gz")
                    os.replace(tam, gz)
                    os.utime(gz, (st.st_atime, st.st_mtime))  # giữ giờ ghi cuối của nội dung → dọn đúng bản cũ nhất
                    tho.unlink()
                cac_ban = sorted(self._luu.glob("scheduler-*.log.gz"),
                                 key=lambda p: (p.stat().st_mtime, p.name), reverse=True)  # tên = thứ tự thời gian khi trùng mtime
                for cu in cac_ban[self._giu:]:
                    cu.unlink()
            except Exception as exc:  # không bao giờ làm chết scheduler vì nén/dọn log
                self.write(f"[nhật ký] lỗi nén/dọn {self._luu}: {exc}\n")

    def write(self, s):
        if not isinstance(s, str):
            s = str(s)
        with self._khoa:
            hom_nay = dt.date.today()
            if hom_nay != self._ngay or self._co >= self._tran:
                self._xoay(hom_nay)
            n = self._f.write(s)
            self._co += len(s.encode("utf-8", "replace"))
            return n

    def flush(self):
        with self._khoa:
            self._f.flush()

    def writable(self):
        return True

    def isatty(self):
        return False

    def fileno(self):
        return self._f.fileno()

    def reconfigure(self, **kwargs):
        pass

    @property
    def encoding(self):
        return "utf-8"

    @property
    def errors(self):
        return "replace"


def tiep_quan_log(goc_log):
    """KHBL_SCHEDULER_LOG_XOAY=1 → chuyển stdout/stderr + handler logging (đang trỏ stdout/stderr)
    sang TepLogXoayVong. Trả đối tượng hoặc None (không bật / tệp cũ quá lớn)."""
    if os.environ.get("KHBL_SCHEDULER_LOG_XOAY", "") != "1":
        return None
    song = Path(goc_log) / "scheduler.log"
    if song.exists() and song.stat().st_size > TEP_CU_QUA_LON:
        print(f"[nhật ký] {song} đang {song.stat().st_size / 1024 ** 3:.1f} GB (tệp cũ chưa xử lý) — KHÔNG "
              "tiếp quản, vẫn ghi stdout. Chuyển tệp cũ đi rồi RESET_KHBL để bật xoay vòng.", flush=True)
        return None
    tep = TepLogXoayVong(song, Path(goc_log) / "scheduler")
    cu = {id(sys.stdout), id(sys.stderr), id(sys.__stdout__), id(sys.__stderr__)}
    sys.stdout = sys.stderr = tep
    cac_logger = [logging.getLogger()] + [
        lg for lg in logging.Logger.manager.loggerDict.values() if isinstance(lg, logging.Logger)]
    for lg in cac_logger:
        for h in lg.handlers:
            if isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler) \
                    and id(h.stream) in cu:
                h.setStream(tep)
    return tep


class Command(BaseCommand):
    help = "Chạy APScheduler (BlockingScheduler) cho job nền KHBL"

    def handle(self, *args, **opts):
        # Bài học KHJ: chữ Việt ra stdout bị redirect → cp1252 crash âm thầm
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(errors="replace")
            except Exception:
                pass
        self._khoa = giu_khoa_chay_don(KHOA_CONG)
        if self._khoa is None:
            self.stderr.write(
                f"Đã có scheduler KHBL khác đang chạy (giữ cổng khóa 127.0.0.1:{KHOA_CONG}) "
                "— THOÁT, không chạy bản thứ 2."
            )
            return
        # Bớt ồn: bỏ dòng "Running job …" (mỗi lượt job 15–30s đều in, ~5 MB/ngày); giữ dòng
        # "executed successfully" — KHJ scripts/kiem_sau_khoi_dong.ps1 đếm dòng này để bắt scheduler trùng.
        logging.getLogger("apscheduler.executors.default").addFilter(
            lambda r: not str(r.msg).startswith("Running job"))
        from django.conf import settings

        tep = tiep_quan_log(Path(settings.BASE_DIR) / "logs")
        if tep is not None:
            print(f"[nhật ký] xoay vòng {tep._duong} → {tep._luu / 'scheduler-YYYY-MM-DD.log.gz'} "
                  f"(sang ngày hoặc vượt {TRAN_BYTE // 1024 ** 2} MB; giữ {GIU_BAN} bản).", flush=True)
        from config.scheduler import start

        start()
