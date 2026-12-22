"""
gold_bill — ghi xuyên (write-through) + làm tươi + đối soát bảng `gold_bill` (apps/pos/models.GoldBill).

Nguyên tắc (GĐ chốt 08/09/2026): KK là sự thật. Mọi hàm ở đây NUỐT lỗi MySQL (log) — không bao giờ làm hỏng
một lượt bán chỉ vì bảng phụ. Dữ liệu chỉ KHBL có (emp_sup, tách tiền, bank, số lần in) được GIỮ khi làm tươi từ KK.
"""
import datetime
import logging

from django.db import transaction
from django.utils import timezone

from apps.pmv import gateway, money as M

from . import bill as B, cart, services as S
from .models import GoldBill, MoneyFlow

logger = logging.getLogger(__name__)


def _d(x):
    return M.tron_ngan(M.dec(x)) if x not in (None, "") else M.D0


def _ngay(v):
    s = cart._ngay_iso(v)
    try:
        return datetime.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _items_tu_g(g):
    return [{"ma": x["row"].get("ProductCode"), "ten": x["row"].get("ProductDesc"), "vang": x["row"].get("GoldCode"),
             "tl": str(x["row"].get("GoldReal") or ""), "hot": str(x["row"].get("DiamondWeight") or ""),
             "gia": str(x["row"].get("SellRate") or ""), "cong": str(x["row"].get("TaskPrice") or ""),
             "tien": str(x["tien"])} for x in g.get("ban", [])]


def _doi_tu_g(g):
    return [{"vang": x["row"].get("GoldCode"), "tl": str(x["row"].get("GoldWeight") or ""),
             "hot": str(x["row"].get("DiamondWeight") or ""), "gia": str(x["row"].get("BuyRate") or ""),
             "ngang": str(x["row"].get("DoiNgang")) == "1", "tien": str(x["tien"])} for x in g.get("doi", [])]


def upsert_tu_gio(g, *, status=None, is_del=None, user=None, nguon="KHBL", target=None):
    """Ghi/cập nhật dòng gold_bill từ GIỎ (dict cart) ngay sau khi KK đã nhận. Trả GoldBill hoặc None."""
    trn = (g.get("trn_id") or "").strip()
    if not trn:
        return None
    try:
        # Cùng TrnID có thể xuất hiện ở cả bản thử và KK. Dùng đúng đích
        # của lệnh vừa ghi, kể cả khi công tắc đổi trong lúc xử lý phiếu.
        target = target or gateway.dich_hien_tai()
        t = cart.tong_cua(g)
        pm = g.get("pay_method") or "cash"
        cash, ck = t.get("tien_mat", M.D0), t.get("tien_ck", M.D0)
        cust = g.get("cust") or {}
        d = {
            "bill_code": g.get("bill_code") or "", "trn_date": _ngay(g.get("ngay")) or datetime.date.today(),
            "trn_time": (g.get("gio") or "")[:8], "nguon": nguon,
            "emp_id": g.get("emp") or "", "emp_sup_id": g.get("emp_sup") or "",
            "cust_id": cust.get("id") or "", "cust_name": (cust.get("name") or "")[:200],
            "cust_phone": (cust.get("phone") or "")[:30],
            "tien_vang_moi": _d(t.get("vang_moi")), "tien_vang_cu": _d(t.get("vang_cu")),
            "tien_vang_them": _d(t.get("vang_them")), "tien_cong_them": _d(t.get("cong_them")),
            "tien_bot": _d(t.get("bot")), "tien_coc": _d(t.get("coc")), "tong": _d(t.get("khach_tra")),
            "pay_method": pm, "tien_mat": _d(cash),
            "tien_ck": _d(ck) if pm != "card" else M.D0, "tien_the": _d(ck) if pm == "card" else M.D0,
            "bank_id": g.get("bank_id") or "", "items": _items_tu_g(g), "doi": _doi_tu_g(g),
            "ma_sp": " ".join(str(x["row"].get("ProductCode") or "") for x in g.get("ban", [])),
            "kk_upd": g.get("upd") or "", "synced_at": timezone.now(),
        }
        if status:
            d["status"] = status
        elif g.get("status"):
            d["status"] = g["status"]
        if is_del is not None:
            d["is_del"] = bool(is_del)
        if user is not None and getattr(user, "username", ""):
            d["user_web"] = user.username
        from django.db.models import Sum
        from .models import MoneyFlowBankReceipt
        verified = None
        if target == "kk":
            verified = MoneyFlowBankReceipt.objects.filter(
                flow__source_system="KHBL", flow__source_id=trn, flow__direction="IN",
                status="applied",
            ).aggregate(n=Sum("amount"))["n"]
        if verified is not None and 0<=verified<=d['tong']:
            d.update(tien_mat=d['tong']-verified,tien_ck=verified,tien_the=M.D0,
                     pay_method='bank' if verified==d['tong'] else 'mixed')
        from . import money_flow as MF
        # 01/11/2026: KHÔNG GHI khi HĐ không đổi (bỏ qua synced_at — chỉ là dấu giờ ghi nhận). update_or_create
        # luôn save() ⇒ mỗi lượt đồng bộ ghi lại cả loạt HĐ y nguyên → binlog MySQL phình (ổ D đầy 31/10).
        cu = GoldBill.objects.filter(target=target, trn_id=trn).first()
        if cu and MF._khong_doi(cu, {k: v for k, v in d.items() if k != "synced_at"}):
            obj = cu
        else:
            obj, _ = GoldBill.objects.update_or_create(target=target, trn_id=trn, defaults=d)
        # 21/09/2026: HĐ lên trang mobile Tạo QR NGAY (money_flow), không chờ job — chỉ MySQL, sau khi commit.
        if target == "kk":
            transaction.on_commit(lambda: MF.project_now(trn, target=target))
        return obj
    except Exception:
        logger.exception("gold_bill: không ghi được %s (KK vẫn đúng, đối soát sẽ chữa)", trn)
        return None


def danh_dau_xoa_ban(trn_id, *, target, bill_code, don_cho=False, cu=None):
    """KK đã xóa. Chỉ đổi cờ của đúng phiếu và dòng tiền, giữ nguyên món, tiền và chứng từ."""
    if not (trn_id or "").startswith("TRB"):
        return False
    try:
        qs = GoldBill.objects.filter(target=target, trn_id=trn_id, bill_kind="retail",
                                     bill_code=bill_code or "", is_del=False)
        if don_cho:
            qs = qs.filter(status=B.NHAP)
        if cu is not None:
            # Không ghi đè phiên bản mới hơn trong lúc job đang đọc KK.
            qs = qs.filter(pk=cu.pk, updated_at=cu.updated_at, status=cu.status)
        with transaction.atomic():
            now = timezone.now()
            if not qs.update(is_del=True, synced_at=now, updated_at=now):
                return False
            if target == "kk":
                MoneyFlow.objects.filter(
                    source_system="KHBL", service="RETAIL", source_type="gold_bill_retail",
                    source_id=trn_id, source_bill_code=bill_code or "", flow_role="settlement",
                ).exclude(is_void=True, payment_status=MoneyFlow.VOID).update(
                    is_void=True, payment_status=MoneyFlow.VOID, synced_at=now)
        return True
    except Exception:
        logger.exception("gold_bill: chưa ghi nhận xóa %s trên %s, chờ đối soát", trn_id, target)
        return False


def lam_tuoi_tu_kk(trn_id, c=None, phieu=None):
    """Làm tươi 1 dòng từ KK (bill.doc): trạng thái, tiền, dòng hàng, mốc kk_upd. GIỮ emp_sup / tách tiền / bank /
    số lần in của KHBL. Đơn không còn trên KK → is_del=1."""
    try:
        if not trn_id.startswith("TRB"):
            return None
        c = c or S.client("doc_hoa_don")
        cu = GoldBill.all_objects.filter(target=c.target, trn_id=trn_id).only(
            "bill_kind", "bill_code", "updated_at", "kk_upd", "status", "is_del", "emp_sup_id",
            "pay_method", "bank_id", "tien_mat", "nguon").first()
        if cu and cu.bill_kind != "retail":
            return None
        phieu = phieu or B.doc(trn_id, c)
        if not phieu:
            # Proc _Get thiếu header chưa đủ để kết luận chứng từ đã bị xóa.
            if cu and not cu.is_del:
                rows = c.query("SELECT BillCode, IsDel FROM TRN_RT_BUYSELL WITH (NOLOCK) "
                               "WHERE TrnID=?", (trn_id,))
                da_xoa = not rows or (len(rows) == 1 and rows[0].get("IsDel") in ("1", 1)
                                       and rows[0].get("BillCode") == cu.bill_code)
                if da_xoa and danh_dau_xoa_ban(trn_id, target=c.target, bill_code=cu.bill_code, cu=cu):
                    cu.is_del = True
            return cu
        if phieu.get("trn_id") != trn_id or (
                cu and cu.bill_code and phieu.get("bill_code") and cu.bill_code != phieu["bill_code"]):
            logger.warning("gold_bill: bỏ qua %s trên %s do mã chứng từ không khớp", trn_id, c.target)
            return None
        if cu and cu.kk_upd == (phieu.get("upd") or "") and cu.status == phieu.get("status") and not cu.is_del:
            return cu                                          # không đổi gì
        g = cart.tu_phieu(phieu)
        if cu:                                                 # giữ phần chỉ KHBL có
            g["emp_sup"], g["pay_method"], g["bank_id"] = cu.emp_sup_id, cu.pay_method, cu.bank_id
            g["tien_mat"] = "" if cu.pay_method == "cash" else str(cu.tien_mat)
        return upsert_tu_gio(g, status=phieu.get("status"), is_del=False,
                            nguon=cu.nguon if cu else "PMV", target=c.target)
    except Exception:
        logger.exception("gold_bill: làm tươi %s lỗi", trn_id)
        return None


def lam_tuoi_ds(rows, c=None):
    """Làm tươi các dòng DANH SÁCH đang xem (rows từ bill.danh_sach): chỉ đụng dòng có mốc/status lệch hoặc chưa có."""
    try:
        ids = [r["TrnID"] for r in rows]
        c = c or S.client("doc_hoa_don")
        co = {b.trn_id: b for b in GoldBill.objects.filter(target=c.target, trn_id__in=ids)
              .only("trn_id", "status", "is_del")}
        n = 0
        for r in rows:
            b = co.get(r["TrnID"])
            if b and b.status == r.get("Status") and not b.is_del:
                continue
            if not b and r.get("Status") not in ("W", "C"):
                continue
            lam_tuoi_tu_kk(r["TrnID"], c)
            n += 1
        return n
    except Exception:
        logger.exception("gold_bill: làm tươi danh sách lỗi")
        return 0


def bo_phieu_da_xoa(rows):
    """Bỏ tombstone MySQL khỏi DS đọc từ kho lịch sử.

    Hóa đơn ngày cũ có thể bị xóa trên KK sau khi kho lịch sử đã chụp dữ liệu; khi đó
    bản lịch sử vẫn còn IsDel=0. ``gold_bill.is_del`` là dấu xóa đã đối chiếu từ KK.
    """
    rows=list(rows or [])
    ids=[str(r.get('TrnID') or '') for r in rows if r.get('TrnID')]
    if not ids:return rows
    deleted=set(GoldBill.objects.filter(target="kk",trn_id__in=ids,is_del=True).values_list('trn_id',flat=True))
    return [r for r in rows if str(r.get('TrnID') or '') not in deleted]


def doi_soat_hom_nay(c=None):
    """Job 60' (scheduler) — đối soát đơn HÔM NAY giữa KK và gold_bill: đơn mới từ PMVGoldRT, đổi trạng thái,
    xóa. Trả dict thống kê."""
    c = c or S.client("gold_bill_doi_soat")
    hom_nay = datetime.date.today().isoformat()
    # TRN_RT_BUYSELL không chứa phiếu thâu TBG hay cọc. Chụp danh sách cục bộ trước
    # để phiếu vừa tạo trong lúc đọc KK không bị xem nhầm là đơn đã xóa.
    co = {b.trn_id: b for b in GoldBill.objects.filter(
        target=c.target, bill_kind="retail", trn_id__startswith="TRB", trn_date=hom_nay,
    ).only("trn_id", "bill_code", "status", "is_del", "kk_upd", "updated_at")}
    kk = c.query("SELECT TrnID, BillCode, Status, IsDel, TrnDateTime_Upd FROM TRN_RT_BUYSELL WITH (NOLOCK) "
                 "WHERE TrnID LIKE 'TRB%' AND TrnDate >= CAST(? AS datetime) "
                 "AND TrnDate < DATEADD(day,1,CAST(? AS datetime))",
                 (hom_nay, hom_nay))
    tk = {"kk": len(kk), "moi": 0, "doi": 0, "xoa": 0}
    for r in kk:
        if not r["TrnID"].startswith("TRB"):
            continue
        b = co.pop(r["TrnID"], None)
        if r.get("IsDel") not in ("0", 0):
            if b and not b.is_del and r.get("IsDel") in ("1", 1):
                tk["xoa"] += danh_dau_xoa_ban(b.trn_id, target=c.target, bill_code=r.get("BillCode"), cu=b)
            continue
        if not b:
            if lam_tuoi_tu_kk(r["TrnID"], c):
                tk["moi"] += 1
        elif b.kk_upd != str(r.get("TrnDateTime_Upd") or "") or b.status != r.get("Status") or b.is_del:
            lam_tuoi_tu_kk(r["TrnID"], c)
            tk["doi"] += 1
    # Có thể phiếu đổi ngày hoặc danh sách NOLOCK sót dòng. Xác minh theo TrnID
    # không giới hạn ngày, gom theo lô để không gọi KK một lần cho mỗi phiếu.
    thieu = [b.trn_id for b in co.values() if not b.is_del]
    for i in range(0, len(thieu), 200):
        ids = thieu[i:i + 200]
        rows = c.query("SELECT TrnID FROM TRN_RT_BUYSELL WITH (NOLOCK) "
                       f"WHERE TrnID IN ({','.join('?' * len(ids))})", tuple(ids))
        con = {r["TrnID"] for r in rows}
        for trn in ids:
            if trn not in con:
                tk["xoa"] += danh_dau_xoa_ban(trn, target=c.target, bill_code=co[trn].bill_code, cu=co[trn])
    return tk


def emp_sup_cua(trn_id):
    b = GoldBill.objects.filter(target=gateway.dich_hien_tai(), trn_id=trn_id).only("emp_sup_id").first()
    return b.emp_sup_id if b else ""


def ten_nv(emp_id):
    if not emp_id:
        return ""
    return next((e["EmpName"] for e in S.nhan_vien_ban() if e["EmpID"] == emp_id), emp_id)


def thong_ke_ho_tro(trn_ids):
    """{emp_sup_id: {"ten", "so", "tong"}} cho các đơn đang xem (đơn C, không xóa) — giai đoạn GHI NHẬN."""
    out = {}
    for b in GoldBill.objects.filter(target=gateway.dich_hien_tai(), trn_id__in=list(trn_ids),
                                     is_del=False, status="C").exclude(emp_sup_id="").only("emp_sup_id", "tong"):
        x = out.setdefault(b.emp_sup_id, {"ten": ten_nv(b.emp_sup_id), "so": 0, "tong": M.D0})
        x["so"] += 1
        x["tong"] += M.dec(b.tong)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["tong"]))


def map_ho_tro(trn_ids):
    """{trn_id: tên NV hỗ trợ} cho cột HỖ TRỢ ở popup DANH SÁCH."""
    return {b.trn_id: ten_nv(b.emp_sup_id) for b in
            GoldBill.objects.filter(target=gateway.dich_hien_tai(), trn_id__in=list(trn_ids))
            .exclude(emp_sup_id="").only("trn_id", "emp_sup_id")}
