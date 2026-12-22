import uuid


from django.conf import settings
from django.db import models
from django.db.models.fields.json import KT
from django.utils import timezone


class MobileEmployeeIdentity(models.Model):
    employee_id = models.PositiveBigIntegerField(unique=True, help_text='ID nhân viên KHJ, không phải EmpID PMV')
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    enabled = models.BooleanField(default=True)
    mobile_only = models.BooleanField(default=True)
    employee_pmv = models.CharField(max_length=55, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'mobile_employee_identity'
        verbose_name = 'Liên kết Face ID KHJ'


class DepositSubmission(models.Model):
    """Giữ token một lần trước khi gửi lệnh PMV; không tự gửi lại khi mất phản hồi."""
    token = models.CharField(max_length=64, unique=True)
    completed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class BankReconcileState(models.Model):
    """Dấu vết đối soát và giữ chỗ TrnID qua các lần UPSERT ngân hàng."""
    notification_id = models.BigIntegerField(primary_key=True)
    trn_id = models.CharField(max_length=15, unique=True, null=True, blank=True)
    fingerprint = models.CharField(max_length=64, default="")
    status = models.CharField(max_length=24, default="pending")
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(null=True, blank=True)
    message = models.CharField(max_length=255, default="")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "bank_reconcile_state"


class ThauPaymentLink(models.Model):
    """Bank evidence, retained after revocation; unique active bank transaction."""
    order_key = models.CharField(max_length=64, db_index=True)
    trn_ids = models.JSONField(default=list)
    notification_id = models.BigIntegerField(db_index=True)
    active_notification_id = models.BigIntegerField(unique=True, null=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    snapshot = models.JSONField(default=dict)
    bank_snapshot = models.JSONField(default=dict)
    mode = models.CharField(max_length=10)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    username = models.CharField(max_length=150, default='')
    reason = models.CharField(max_length=500, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True)
    revoked_by = models.CharField(max_length=150, default='')
    revoke_reason = models.CharField(max_length=500, default='')

    class Meta:
        db_table = 'thau_payment_link'


class PriceDisplay(models.Model):
    gold_type = models.CharField(max_length=50, unique=True)
    pinned = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=1)
    unit = models.CharField(max_length=10, blank=True, default="")

    class Meta:
        db_table = "gold_price_display"
        ordering = ["position", "gold_type"]


class UnlockPasscode(models.Model):
    """Kho passcode cũ, chỉ giữ để migration sang ``auth_user.passcode``.

    Từ PMV 0008 passcode mặc định nằm ngay trên tài khoản web (auth_user), nên
    runtime không còn đọc hoặc ghi bảng này. Bảng được giữ nguyên để không mất dữ
    liệu cũ và để các bản sao DB có thể nâng cấp an toàn.
    """

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="unlock_passcode")
    hash = models.CharField("Passcode (băm)", max_length=128)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="+")

    class Meta:
        db_table = "unlock_passcodes"

    def kiem(self, ma):
        from django.contrib.auth.hashers import check_password
        return bool(ma) and check_password(ma, self.hash)

    def dat(self, ma, boi=None):
        from django.contrib.auth.hashers import make_password
        self.hash = make_password(ma)
        self.updated_by = boi
        self.save()


class BillAudit(models.Model):
    """NHẬT KÝ hóa đơn — APPEND-ONLY (GĐ chốt 07/09/2026): mọi hành động lên đơn ĐÃ CHỐT (sửa đơn /
    hủy thanh toán / hủy hóa đơn) + chốt + in đều ghi 1 dòng kèm ẢNH CHỤP đơn TRƯỚC khi đổi.
    Model TỪ CHỐI update/delete (save chỉ khi chưa có pk; delete raise) — sửa chỉ được bằng tay trong DB,
    không có đường nào từ web."""

    CHOT, SUA, HUY_TT, HUY_HD, IN = "CHOT", "SUA", "HUY_TT", "HUY_HD", "IN"
    TEN = {CHOT: "Thanh toán & chốt", SUA: "Sửa đơn (về nháp)", HUY_TT: "Hủy thanh toán",
           HUY_HD: "Hủy hóa đơn", IN: "In giấy đảm bảo"}

    trn_id = models.CharField(max_length=20, db_index=True)
    bill_code = models.CharField(max_length=30, blank=True, default="")
    action = models.CharField(max_length=10)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    username = models.CharField(max_length=150, blank=True, default="")   # giữ tên dù user bị xóa
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    before = models.JSONField(default=dict, blank=True)     # ảnh chụp đơn TRƯỚC hành động
    note = models.CharField(max_length=300, blank=True, default="")
    version = models.PositiveIntegerField(default=0)        # lần in thứ mấy (action=IN)

    class Meta:
        db_table = "bill_audit"
        ordering = ["-created_at", "-id"]

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("bill_audit là nhật ký chỉ ghi thêm — không sửa được")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("bill_audit là nhật ký chỉ ghi thêm — không xóa được")

    @property
    def ten(self):
        return self.TEN.get(self.action, self.action)


class RetailBillManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().exclude(bill_kind='deposit').defer(
            'dc_photo_sample1', 'dc_photo_sample2', 'dc_photo_finished1', 'dc_photo_finished2')


class DepositBillManager(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(bill_kind='deposit').defer(
            'dc_photo_sample1', 'dc_photo_sample2', 'dc_photo_finished1', 'dc_photo_finished2',
            'anh_cccd1', 'anh_cccd2', 'anh_hinh1', 'anh_hinh2', 'anh_qr')


class GoldBill(models.Model):
    """`gold_bill` — 1 dòng/chứng từ, khóa target + TrnID; bill_kind tách bán và cọc.
    objects chỉ lấy hóa đơn bán; DepositOrderState lấy cọc. KHÔNG phải bản sao KK (HIST đã có):
    vai trò = (1) dữ liệu KK KHÔNG có chỗ: NV HỖ TRỢ, tách tiền mặt/CK/thẻ, TK ngân hàng, số lần in, user web;
    (2) tra cứu/thống kê nhanh không đụng KK; (3) `items`/`doi` = ẢNH CHỤP dòng hàng để hiển thị, không phải sự thật.
    KK vẫn là sự thật: ghi SAU khi KK OK (write-through), MySQL lỗi → log, không chặn bán; làm tươi khi xem +
    job đối soát 60'. Chỉ áp dụng từ ngày bật (không backfill). Đơn KK xóa → is_del=1 (không xóa dòng)."""

    objects = RetailBillManager()
    all_objects = models.Manager()
    bill_kind = models.CharField(max_length=12, default='retail', db_index=True)
    target = models.CharField(max_length=10, default='kk')
    trn_id = models.CharField(max_length=20)
    bill_code = models.CharField(max_length=30, blank=True, default="", db_index=True)
    trn_date = models.DateField(null=True, blank=True, db_index=True)
    trn_time = models.CharField(max_length=8, blank=True, default="")
    nguon = models.CharField(max_length=8, default="KHBL")           # KHBL (web) / PMV (đối soát thấy)
    emp_id = models.CharField(max_length=20, blank=True, default="", db_index=True)
    emp_sup_id = models.CharField("NV hỗ trợ", max_length=20, blank=True, default="", db_index=True)
    cust_id = models.CharField(max_length=20, blank=True, default="")
    cust_name = models.CharField(max_length=200, blank=True, default="")
    cust_phone = models.CharField(max_length=30, blank=True, default="")
    user_web = models.CharField(max_length=150, blank=True, default="")
    tien_vang_moi = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_vang_cu = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_vang_them = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_cong_them = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_bot = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_coc = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tong = models.DecimalField("Khách trả (PayAmount)", max_digits=18, decimal_places=0, default=0)
    pay_method = models.CharField(max_length=8, default="cash")     # cash / bank / card
    tien_mat = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_ck = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    tien_the = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    bank_id = models.CharField(max_length=20, blank=True, default="")
    items = models.JSONField(default=list, blank=True)               # ảnh chụp món bán
    doi = models.JSONField(default=list, blank=True)                 # ảnh chụp dẻ (ngang/thâu)
    ma_sp = models.TextField(blank=True, default="")                 # "MA1 MA2 …" để LIKE
    status = models.CharField(max_length=2, default="W", db_index=True)   # W / C
    is_del = models.BooleanField(default=False)
    kk_upd = models.CharField("TrnDateTime_Upd lúc đồng bộ", max_length=40, blank=True, default="")
    so_lan_in = models.PositiveIntegerField(default=0)
    synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # ẢNH CHUYỂN KHOẢN phiếu THÂU (08/09/2026 tối, GĐ chốt lưu ở gold_bill): JPEG đã nén, gắn vào dòng TrnID ĐẦU của nhóm
    anh_cccd1 = models.BinaryField("CCCD mặt trước", null=True, blank=True, editable=False)
    anh_cccd2 = models.BinaryField("CCCD mặt sau", null=True, blank=True, editable=False)
    anh_hinh1 = models.BinaryField("Hình 1", null=True, blank=True, editable=False)
    anh_hinh2 = models.BinaryField("Hình 2", null=True, blank=True, editable=False)
    anh_qr = models.BinaryField("QR chuyển khoản", null=True, blank=True, editable=False)

    # Thông tin vận hành phiếu cọc; dùng chung gold_bill, không cộng vào doanh số bán.
    version = models.PositiveIntegerField(default=0)
    original_promise = models.DateField(null=True, blank=True)
    promise = models.DateField(null=True, blank=True)
    employee_id = models.CharField(max_length=20, blank=True)
    employee_name = models.CharField(max_length=200, blank=True)
    fulfilment = models.CharField(max_length=20, blank=True)
    item_signature = models.CharField(max_length=64, blank=True)
    next_contact = models.DateTimeField(null=True, blank=True, db_index=True)
    last_contact = models.DateTimeField(null=True, blank=True)
    contacted = models.BooleanField(null=True)
    note = models.CharField(max_length=1000, blank=True)
    ready_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    quote_status = models.CharField(max_length=12, default='estimate')
    quote_amount = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    requirements_html = models.TextField(blank=True, default="", db_default="")
    quote_terms = models.CharField(max_length=1000, blank=True)
    pricing = models.JSONField(default=dict)
    payment_plan = models.JSONField(default=dict)
    photos = models.JSONField(default=dict)
    dc_photo_sample1 = models.BinaryField(null=True, blank=True, editable=False)
    dc_photo_sample2 = models.BinaryField(null=True, blank=True, editable=False)
    dc_photo_finished1 = models.BinaryField(null=True, blank=True, editable=False)
    dc_photo_finished2 = models.BinaryField(null=True, blank=True, editable=False)
    extra_notes = models.JSONField(default=list)
    cancellation_policy = models.CharField(max_length=10, blank=True)


    class Meta:
        db_table = "gold_bill"
        constraints = [models.UniqueConstraint(fields=["target", "trn_id"], name="gold_bill_target_trn")]
        ordering = ["-trn_date", "-trn_time"]


class DepositOrderState(GoldBill):
    """API trạng thái cọc cũ; dữ liệu thực tế nằm trong gold_bill."""
    objects = DepositBillManager()

    class Meta:
        proxy = True
        ordering = ['-updated_at']

    def save(self, *args, **kwargs):
        self.bill_kind = 'deposit'
        self.nguon = 'KHBL'
        super().save(*args, **kwargs)
        # 21/09/2026: phiếu cọc lên trang mobile Tạo QR NGAY (money_flow) — chỉ MySQL, sau khi commit.
        from django.db import transaction
        from . import money_flow as MF
        trn = self.trn_id
        transaction.on_commit(lambda: MF.project_now(trn))


class PriceBatch(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    target = models.CharField(max_length=10)
    payload = models.JSONField(default=list)
    status = models.CharField(max_length=20, default="pending")
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    synced_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "gold_price_batches"
        ordering = ["-created_at"]


class ThauAnhTam(models.Model):
    """Ảnh phiếu thâu ĐANG NHẬP (chưa thanh toán) — giữ theo session, mỗi slot 1 dòng; THANH TOÁN xong chuyển sang
    gold_bill.anh_* rồi xóa. Dọn dòng quá 2 ngày khi mở phiếu mới."""

    session_key = models.CharField(max_length=40, db_index=True)
    slot = models.CharField(max_length=10)                 # cccd1 · cccd2 · hinh1 · hinh2 · qr
    data = models.BinaryField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "thau_anh_tam"
        unique_together = [("session_key", "slot")]


class ThauNhom(models.Model):
    """NHÓM phiếu thâu web (08/09/2026 tối, GĐ chốt): PMVGoldRT chỉ Ins 1 dòng/1 phiếu → web cho nhiều dòng cùng 1 khách,
    mỗi dòng = 1 TRN_RT_BUYGOLD, cả nhóm chốt chung CompleteMore 'A@B@'. Bảng này giữ danh sách TrnID của nhóm để mở lại /
    in 1 tờ 110mm + phần app-only KK không giữ (kiểu giá từng dòng, cách thanh toán)."""

    # NGHIỆP VỤ của nhóm (GĐ chốt 19/09/2026): nhóm không còn riêng phiếu thâu mà là "một lần TIỆM CHUYỂN KHOẢN
    # CHO KHÁCH" — thau = phiếu thâu (trn_ids là TRN_RT_BUYGOLD) · doi = hóa đơn BÁN-ĐỔI dư tiền tiệm trả khách
    # (trn_ids là 1 TrnID TRN_RT_BUYSELL) · camdo / khac để dành. Đối soát CK đọc cột này để biết mỗi nhóm thuộc
    # loại nào. ⚠ Không nhầm với cột `kieu` bên dưới — `kieu` là KIỂU GIÁ TỪNG DÒNG thâu, đã có từ trước.
    THAU, DOI, CAMDO, KHAC = "thau", "doi", "camdo", "khac"
    NGHIEP_VU = [(THAU, "Thâu vào"), (DOI, "Bán đổi dư"), (CAMDO, "Cầm đồ"), (KHAC, "Khác")]
    # db_default: cột mang DEFAULT ngay trong MySQL — khoảng giữa migrate và RESET, tiến trình web cũ (chưa biết
    # cột này) vẫn tạo nhóm thâu được; thiếu nó INSERT sẽ hỏng SAU khi KK đã chốt phiếu.
    nghiep_vu = models.CharField("Nghiệp vụ", max_length=10, choices=NGHIEP_VU, default=THAU, db_default=THAU,
                                 db_index=True)
    trn_ids = models.JSONField("Các TrnID TRN_RT_BUYGOLD", default=list)
    # MySQL tự lập khóa từ JSON, kể cả khi ứng dụng cũ vẫn đang ghi.
    # Nhóm nhiều mã để NULL để vẫn tìm được mọi mã theo JSON gốc.
    doi_trn_id = models.GeneratedField(
        expression=models.Case(
            models.When(nghiep_vu="doi", trn_ids__1__isnull=True, then=KT("trn_ids__0")),
            output_field=models.CharField(max_length=64),
        ),
        output_field=models.CharField(max_length=64), db_persist=False, null=True,
    )
    bill_codes = models.JSONField("Số phiếu KK", default=list)
    kieu = models.JSONField("Kiểu giá từng dòng (thau/ban)", default=list)
    cust_id = models.CharField(max_length=15, blank=True, default="")
    cust_name = models.CharField(max_length=200, blank=True, default="")
    emp_id = models.CharField(max_length=15, blank=True, default="")
    pay_method = models.CharField(max_length=10, default="cash")
    tien_mat = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    tien_ck = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    bu = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    bot = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    ghi_chu = models.CharField(max_length=300, blank=True, default="")
    # thông tin CHUYỂN KHOẢN cho khách (08/09 tối): ngân hàng (mã/BIN) · số TK · nội dung (mặc định = mã phiếu)
    ck_bank = models.CharField(max_length=12, blank=True, default="")
    ck_stk = models.CharField(max_length=40, blank=True, default="")
    ck_nd = models.CharField(max_length=60, blank=True, default="")
    ck_ten = models.CharField("Tên chủ TK", max_length=100, blank=True, default="")
    # ẢNH CỦA NHÓM ĐƠN (GĐ chốt 09/09/2026 — "dọn sang nhà mới" từ gold_bill.anh_*): Hình 1 · Hình 2 · QR chuyển khoản.
    # CCCD KHÔNG ở đây — thuộc hồ sơ KHÁCH (I_CUSTOMER trên máy KK + file media/cccd/ trên máy chủ).
    anh_hinh1 = models.BinaryField("Hình 1", null=True, blank=True, editable=False)
    anh_hinh2 = models.BinaryField("Hình 2", null=True, blank=True, editable=False)
    anh_qr = models.BinaryField("QR chuyển khoản", null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        db_table = "thau_nhom"
        indexes = [
            models.Index(fields=["nghiep_vu", "doi_trn_id", "id"], name="thau_doi_trn_latest"),
        ]
        ordering = ["-id"]
        verbose_name = "Nhóm phiếu thâu"
        verbose_name_plural = "Nhóm phiếu thâu"

    def __str__(self):
        return f"Thâu #{self.pk} {', '.join(self.bill_codes or self.trn_ids)}"


class MoneyFlow(models.Model):
    """Sổ đọc tổng hợp IN/OUT, không thay thế chứng từ nguồn.

    Giai đoạn 1 chỉ đồng bộ bản chiếu từ các bảng nghiệp vụ KHBL; không có
    đường ghi ngược PMV/KHCD. ``source_*`` là khóa truy vết, còn trạng thái
    thanh toán được tách khỏi trạng thái phiếu để không coi C = đã đối soát.
    """

    IN, OUT = "IN", "OUT"
    DIRECTIONS = [(IN, "Khách trả"), (OUT, "Trả khách")]
    WAITING, RECORDED, PARTIAL, CONFIRMED, REVIEW, VOID = (
        "waiting", "recorded", "partial", "confirmed", "review", "void")
    PAYMENT_STATUSES = [
        (WAITING, "Chờ ghi nhận"), (RECORDED, "Nguồn đã ghi"),
        (PARTIAL, "Khớp một phần"), (CONFIRMED, "Đã xác minh"),
        (REVIEW, "Cần kiểm tra"), (VOID, "Không còn hiệu lực"),
    ]

    direction = models.CharField(max_length=3, choices=DIRECTIONS, db_index=True)
    service = models.CharField(max_length=20, db_index=True)
    source_system = models.CharField(max_length=12, default="KHBL")
    source_type = models.CharField(max_length=30)
    source_id = models.CharField(max_length=64)
    source_group_id = models.CharField(max_length=64, blank=True, default="")
    source_bill_code = models.CharField(max_length=40, blank=True, default="", db_index=True)
    source_trn_ids = models.JSONField(default=list, blank=True)
    flow_role = models.CharField(max_length=20, default="settlement")
    customer_id = models.CharField(max_length=30, blank=True, default="")
    customer_name = models.CharField(max_length=200, blank=True, default="")
    expected_amount = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    cash_amount = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    bank_amount = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    # 2 cột GĐ đã thêm tay trên khj_bl (tiền khách đưa / tiền thừa trả khách) — khai vào model 23/09/2026, migration --fake
    cus_cash = models.DecimalField('Tiền mặt khách đưa', max_digits=18, decimal_places=3, default=0)
    cus_change = models.DecimalField('Tiền thừa trả khách', max_digits=18, decimal_places=3, default=0)
    business_date = models.DateField(db_index=True)
    source_status = models.CharField(max_length=20, blank=True, default="")
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUSES, default=WAITING, db_index=True)
    is_void = models.BooleanField(default=False)
    source_snapshot = models.JSONField(default=dict, blank=True)
    synced_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "money_flow"
        ordering = ["-business_date", "-id"]
        constraints = [models.UniqueConstraint(
            fields=["source_system", "service", "source_type", "source_id", "flow_role"],
            name="money_flow_source_role")]
        indexes = [
            models.Index(fields=["direction", "business_date"], name="money_flow_dir_day"),
            models.Index(fields=["service", "business_date"], name="money_flow_svc_day"),
            models.Index(fields=["source_system", "source_id"], name="money_flow_system_id"),
        ]


class MoneyFlowPayment(models.Model):
    """Chỉ dẫn thu/chi GĐ2 gắn với một dòng tiền nguồn.

    Bảng này chỉ lưu lựa chọn phương thức và dữ liệu tạo QR; không ghi ngược
    chứng từ KHBL/KHCD và cũng không tự coi một QR đã tạo là tiền đã khớp.
    """

    CASH, BANK = "CASH", "BANK"
    METHODS = [(CASH, "Tiền mặt"), (BANK, "Chuyển khoản")]
    READY, CANCELLED, SUCCESS, SUPERSEDED = "ready", "cancelled", "success", "superseded"
    STATUSES = [(READY, "Sẵn sàng thanh toán"), (CANCELLED, "Đã hủy"), (SUCCESS, "Đã xác minh"), (SUPERSEDED, "Đã thay thế")]

    flow = models.ForeignKey(MoneyFlow, on_delete=models.CASCADE, related_name="payment_instructions", null=True, blank=True)
    origin = models.CharField(max_length=16, default='business', db_index=True)
    qr_category = models.CharField(max_length=2, blank=True, default='')
    standalone_reference = models.CharField(max_length=16, unique=True, null=True, blank=True)
    note = models.CharField(max_length=500, blank=True, default='')
    received_before = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    received_account_before = models.DecimalField(max_digits=18, decimal_places=3, null=True, blank=True)
    qr_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    active_key = models.CharField(max_length=80, unique=True, null=True, blank=True)
    method = models.CharField(max_length=8, choices=METHODS)
    amount = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    bank_code = models.CharField(max_length=20, blank=True, default="")
    bank_name = models.CharField(max_length=120, blank=True, default="")
    bank_account = models.CharField(max_length=40, blank=True, default="")
    bank_owner = models.CharField(max_length=160, blank=True, default="")
    transfer_content = models.CharField(max_length=100, blank=True, default="")
    qr_payload = models.TextField(blank=True, default="")
    status = models.CharField(max_length=12, choices=STATUSES, default=READY, db_index=True)
    created_by = models.CharField(max_length=150, blank=True, default="")
    updated_by = models.CharField(max_length=150, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "money_flow_payment"
        ordering = ["-updated_at", "-id"]

class MoneyFlowBankReceipt(models.Model):
    """Immutable evidence, committed atomically with MySQL source allocation."""
    flow = models.ForeignKey(MoneyFlow, on_delete=models.PROTECT, related_name='bank_receipts', null=True, blank=True)
    payment = models.ForeignKey(MoneyFlowPayment, on_delete=models.PROTECT, related_name='standalone_receipts', null=True, blank=True)
    notification_id = models.BigIntegerField(unique=True)
    bank_identity = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2)
    bill_code = models.CharField(max_length=40, blank=True, default='', db_index=True)
    direction = models.CharField(max_length=3, default='IN')
    source_system = models.CharField(max_length=12, blank=True, default='')
    bank_account = models.CharField(max_length=100, blank=True, default='')
    bank_ref = models.CharField(max_length=100, blank=True, default='')
    status = models.CharField(max_length=12, default='applied', db_index=True)
    evidence = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'money_flow_bank_receipt'


class MoneyFlowSourceWrite(models.Model):
    """Durable intent before MSSQL commit; retry by setting totals, never incrementing."""
    flow = models.ForeignKey(MoneyFlow, on_delete=models.PROTECT)
    active_key = models.CharField(max_length=80, unique=True, null=True)
    status = models.CharField(max_length=12, default='pending', db_index=True)
    expected = models.JSONField(default=dict)
    total = models.DecimalField(max_digits=18, decimal_places=3)
    bank = models.DecimalField(max_digits=18, decimal_places=3)
    cash = models.DecimalField(max_digits=18, decimal_places=3)
    error = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'money_flow_source_write'


from .deposit_models import (DepositStockCheck, DepositUpdateSync, DepositEvent, DepositStockHold, DepositMoneyOperation,
                             DepositMessageTemplate, DepositMessage)  # noqa: E402,F401
from .customer_sync_models import CustomerSyncReceipt  # noqa: E402,F401
from .customer_bridge_models import CustomerBridgeReceipt  # noqa: E402,F401


class DocumentContact(models.Model):
    source_type = models.CharField(max_length=32)
    source_id = models.CharField(max_length=100)
    document_code = models.CharField(max_length=100, blank=True)
    cust_id = models.CharField(max_length=55, blank=True)
    customer_name = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.CharField(max_length=150, blank=True)

    class Meta:
        db_table = 'document_contacts'
        constraints = [models.UniqueConstraint(fields=['source_type', 'source_id'], name='document_contact_source_uniq')]


class DocumentContactWrite(models.Model):
    """Durable intent across MySQL/MSSQL; never replay a financial procedure."""
    token = models.CharField(max_length=64, unique=True)
    source_type = models.CharField(max_length=32)
    source_id = models.CharField(max_length=100, blank=True)
    target = models.CharField(max_length=32)
    snapshot = models.JSONField(default=dict)
    status = models.CharField(max_length=16, default='pending')
    active_key = models.CharField(max_length=180, unique=True, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'document_contact_writes'
        indexes = [models.Index(fields=['source_type','source_id','status'],name='contact_write_source_idx')]


class MobileOrderMetadata(models.Model):
    items_sync_pending = models.BooleanField(default=False, db_index=True)
    """Local searchable projection and operational annotations for mobile retail orders."""
    trn_id = models.CharField(max_length=64, primary_key=True)
    bill_code = models.CharField(max_length=40, db_index=True)
    trn_date = models.DateField(db_index=True)
    trn_time = models.CharField(max_length=8, blank=True, default='')
    customer_id = models.CharField(max_length=55, blank=True, default='')
    customer_name = models.CharField(max_length=255, blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    address = models.CharField(max_length=500, blank=True, default='')
    address2 = models.CharField(max_length=500, blank=True, default='')
    region_name = models.CharField(max_length=80, blank=True, default='', db_index=True)
    province_name = models.CharField(max_length=120, blank=True, default='')
    district_name = models.CharField(max_length=120, blank=True, default='')
    ward_name = models.CharField(max_length=120, blank=True, default='')
    area_verified = models.BooleanField(default=False)
    employee_id = models.CharField(max_length=55, blank=True, default='')
    employee_name = models.CharField(max_length=255, blank=True, default='')
    total = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    channel = models.CharField(max_length=12, default='store', db_index=True)
    social = models.CharField(max_length=20, blank=True, default='')
    customer_hold = models.BooleanField(default=False, db_index=True)
    customer_hold_note = models.CharField(max_length=1000, blank=True, default='')
    pickup_confirmed = models.BooleanField(default=False, db_index=True)
    pickup_reason = models.CharField(max_length=500, blank=True, default='')
    pickup_image = models.BinaryField(null=True, blank=True)
    pickup_method = models.CharField(max_length=16, default='store')
    pickup_fee_payer = models.CharField(max_length=12, default='shop')
    pickup_fee_shop = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    pickup_fee_customer = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    pickup_fee_total = models.DecimalField(max_digits=18, decimal_places=0, default=0)
    pickup_receiver_name = models.CharField(max_length=255, blank=True, default='')
    pickup_receiver_phone = models.CharField(max_length=30, blank=True, default='')
    pickup_receiver_address = models.CharField(max_length=500, blank=True, default='')
    pickup_employee_id = models.CharField(max_length=64, blank=True, default='')
    pickup_employee_name = models.CharField(max_length=255, blank=True, default='')
    pickup_confirmed_by = models.CharField(max_length=150, blank=True, default='')
    pickup_confirmed_at = models.DateTimeField(null=True, blank=True)
    wedding = models.BooleanField(default=False, db_index=True)
    wedding_date = models.DateField(null=True, blank=True, db_index=True)
    wedding_note = models.CharField(max_length=2000, blank=True, default='')
    wedding_photo_requested = models.BooleanField(null=True, blank=True, db_index=True)
    wedding_photo_reason = models.CharField(max_length=500, blank=True, default='')
    source_status = models.CharField(max_length=20, blank=True, default='')
    source_deleted = models.BooleanField(default=False)
    updated_by = models.CharField(max_length=150, blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def wedding_photo_action_due(self):
        return (self.wedding and self.wedding_date is not None
                and self.wedding_date < timezone.localdate()
                and self.wedding_photo_requested is False)

    @property
    def wedding_photo_status_label(self):
        if self.wedding_photo_requested is True:
            return 'Đã xin hình'
        if self.wedding_photo_requested is False:
            return 'Chưa xin hình'
        return 'Chưa xác nhận hình'

    class Meta:
        db_table = 'mobile_order_metadata'
        indexes = [
            models.Index(fields=['channel','trn_date'], name='mo_channel_day'),
            models.Index(fields=['wedding','wedding_date'], name='mo_wedding_day'),
            models.Index(fields=['customer_hold','trn_date'], name='mo_hold_day'),
            models.Index(fields=['province_name','district_name'], name='mo_area_province_district'),
        ]


class MobileOrderItem(models.Model):
    """One sold line from a tracked bill, snapshotted for MySQL-only reporting."""
    order = models.ForeignKey(MobileOrderMetadata, db_column='trn_id', to_field='trn_id',
                              related_name='items', on_delete=models.CASCADE)
    line_no = models.PositiveIntegerField()
    bill_code = models.CharField(max_length=40, db_index=True)
    product_id = models.CharField(max_length=55, blank=True, default='')
    product_code = models.CharField(max_length=100, blank=True, default='')
    product_name = models.CharField(max_length=500, blank=True, default='')
    gold_code = models.CharField(max_length=20, blank=True, default='')
    gold_name = models.CharField(max_length=255, blank=True, default='')
    section_id = models.CharField(max_length=55, blank=True, default='')
    section_name = models.CharField(max_length=500, blank=True, default='')
    group_id = models.CharField(max_length=55, blank=True, default='')
    group_name = models.CharField(max_length=300, blank=True, default='')
    price_unit = models.CharField(max_length=3, blank=True, default='L')
    quantity = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    total_weight_ly = models.DecimalField(max_digits=19, decimal_places=8, default=0)
    gold_real_ly = models.DecimalField(max_digits=19, decimal_places=8, default=0)
    diamond_weight_ly = models.DecimalField(max_digits=19, decimal_places=8, default=0)
    sell_amount = models.DecimalField(max_digits=18, decimal_places=3, default=0)
    synced_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'mobile_order_items'
        constraints = [models.UniqueConstraint(fields=['order','line_no'], name='mo_item_order_line_uniq')]
        indexes = [
            models.Index(fields=['bill_code','gold_code'], name='mo_item_bill_gold'),
            models.Index(fields=['section_id','gold_code'], name='mo_item_section_gold'),
            models.Index(fields=['group_id','gold_code'], name='mo_item_group_gold'),
        ]
class MobileCameraPhoto(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner_key = models.CharField(max_length=80, db_index=True)
    employee_id = models.PositiveBigIntegerField(null=True, blank=True)
    employee_name = models.CharField(max_length=150)
    filename = models.CharField(max_length=200)
    jpeg = models.BinaryField()
    thumbnail = models.BinaryField()
    byte_size = models.PositiveIntegerField()
    qr_state = models.CharField(max_length=20, default='not_detected')
    # Legacy column name: RAW of one decoded QR/barcode/2D code (11/10/2026).
    qr_text = models.CharField(max_length=8192, blank=True, default='')
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        db_table = 'mobile_camera_photos'
        indexes = [models.Index(fields=['owner_key', 'expires_at'], name='mc_photo_owner_exp')]


class DayCloseInventory(models.Model):
    business_date = models.DateField()
    target = models.CharField(max_length=10)
    actual = models.JSONField(default=dict)
    book_snapshot = models.JSONField(default=dict)
    revision = models.PositiveIntegerField(default=0)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'day_close_inventory'
        constraints = [models.UniqueConstraint(fields=['business_date', 'target'], name='day_close_date_target')]


from .check_bill_models import CheckBill  # noqa: E402,F401  CHECK BILL V2 (21/09/2026)
from .check_gold_models import GoldCheckEntry, GoldCheckMoc  # noqa: E402,F401  CHECK GOLD V4 (23/09/2026)
from .check_stock_models import StockCount, StockCountLine, StockCountEvent  # noqa: E402,F401

from .price_fixing_models import GoldReferenceSample, GoldReferenceFixing, GoldReferenceDay, GoldActualCoefficientDay, GoldReferenceHourlyFixing  # noqa: E402,F401


class CustomerSearch(models.Model):
    """Chỉ mục ứng viên KK. Không dùng làm hồ sơ khách hoặc nguồn ghi phiếu."""
    cust_id = models.CharField(max_length=15, primary_key=True)
    phone = models.CharField(max_length=10, null=True, db_index=True)
    phone2 = models.CharField(max_length=10, null=True, db_index=True)
    phone3 = models.CharField(max_length=10, null=True, db_index=True)
    # Sáu cột LIKE gốc, phân cách để không khớp nhầm hai trường liền nhau.
    terms = models.TextField()
    last_trading_date = models.DateTimeField(null=True)
    position = models.PositiveIntegerField()
    fingerprint = models.BinaryField(max_length=16)

    class Meta:
        db_table = "customer_search"
        indexes = [models.Index(fields=["-last_trading_date", "position"], name="cust_search_order")]


class CustomerSearchState(models.Model):
    source = models.CharField(max_length=12, primary_key=True)
    marker = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField()
    synced_at = models.DateTimeField()
    checked_at = models.DateTimeField()

    class Meta:
        db_table = "customer_search_state"
