"""Current two-level VN address choices for mobile order reporting."""

REGIONS = ('Miền Bắc', 'Miền Trung', 'Miền Nam')

# Province names match the NSO ward list effective 01/07/2025. Broad three-
# region suggestions are editable, including provinces merged across old areas.

PROVINCES = (
    ('Hà Nội', 'Miền Bắc'), ('Cao Bằng', 'Miền Bắc'),
    ('Tuyên Quang', 'Miền Bắc'), ('Điện Biên', 'Miền Bắc'),
    ('Lai Châu', 'Miền Bắc'), ('Sơn La', 'Miền Bắc'),
    ('Lào Cai', 'Miền Bắc'), ('Thái Nguyên', 'Miền Bắc'),
    ('Lạng Sơn', 'Miền Bắc'), ('Quảng Ninh', 'Miền Bắc'),
    ('Bắc Ninh', 'Miền Bắc'), ('Phú Thọ', 'Miền Bắc'),
    ('Hải Phòng', 'Miền Bắc'), ('Hưng Yên', 'Miền Bắc'),
    ('Ninh Bình', 'Miền Bắc'),
    ('Thanh Hóa', 'Miền Trung'), ('Nghệ An', 'Miền Trung'),
    ('Hà Tĩnh', 'Miền Trung'), ('Quảng Trị', 'Miền Trung'),
    ('Huế', 'Miền Trung'), ('Đà Nẵng', 'Miền Trung'),
    ('Quảng Ngãi', 'Miền Trung'), ('Gia Lai', 'Miền Trung'),
    ('Khánh Hòa', 'Miền Trung'), ('Đắk Lắk', 'Miền Trung'),
    ('Lâm Đồng', 'Miền Trung'),
    ('Đồng Nai', 'Miền Nam'), ('Hồ Chí Minh', 'Miền Nam'),
    ('Tây Ninh', 'Miền Nam'), ('Đồng Tháp', 'Miền Nam'),
    ('Vĩnh Long', 'Miền Nam'), ('An Giang', 'Miền Nam'),
    ('Cần Thơ', 'Miền Nam'), ('Cà Mau', 'Miền Nam'),
)


def area_choices():
    return {'region_choices': REGIONS, 'province_choices': PROVINCES}
