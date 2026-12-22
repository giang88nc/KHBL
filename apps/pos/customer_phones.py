"""Ba số liên hệ của PMV; cùng quy tắc khi nhập, đối chiếu và tìm kiếm."""
import re

COLUMNS = ("Phone", "GhiChu2", "GhiChu3")
KEYS = ("phone", "phone2", "phone3")
SEPARATORS = (" ", ".", "(", ")", "-", "\t", "\r", "\n", "\u00a0")


def phone_key(value):
    return str(value or "").translate(str.maketrans("", "", "".join(SEPARATORS)))


def valid(value):
    return bool(re.fullmatch(r"[0-9]{10}", value))


def expression(column):
    for char in SEPARATORS:
        column = "REPLACE(" + column + ", '" + char + "', '')"
    return column


def exact_sql(alias=""):
    prefix = alias + "." if alias else ""
    return "(" + " OR ".join(expression(prefix + c) + "=?" for c in COLUMNS) + ")"


def values(row):
    return {phone_key(row.get(c)) for c in COLUMNS} - {""}


def _suggestion_key(column, digits):
    # Chỉ dùng để tìm đúng 9/10/12 chữ số ASCII. Cột ngắn hơn hoặc vừa đủ
    # không thể thành chuỗi đủ số nếu bỏ đi bất kỳ dấu phân cách nào.
    # DATALENGTH tính byte, kể cả dấu cách cuối. GhiChu2/3 là nvarchar(max).
    width = 2 if column.rsplit(".", 1)[-1] in ("GhiChu2", "GhiChu3") else 1
    return (f"(CASE WHEN DATALENGTH({column})>{digits * width} "
            f"THEN {expression(column)} ELSE {column} END)")


def search(q, alias="c", *, suggestions=False):
    """10 số: một hồ sơ cố định; CCCD đầy đủ: mọi dòng khớp; khác: tìm gần đúng."""
    number = phone_key(q)
    normalize = (lambda col: _suggestion_key(col, len(number))) if suggestions else expression
    if valid(number):
        # Không thay đổi khách cũ trùng số. Ưu tiên số chính, SĐT2, SĐT3 rồi CustID.
        order = ("CASE WHEN " + expression("p.Phone") + "=? THEN 0 WHEN "
                 + expression("p.GhiChu2") + "=? THEN 1 ELSE 2 END, p.CustID")
        match = "(" + " OR ".join(normalize("p." + col) + "=?" for col in COLUMNS) + ")"
        return (alias + ".CustID = (SELECT TOP 1 p.CustID FROM I_CUSTOMER p WITH (NOLOCK) "
                "WHERE p.CustID<>? AND " + match + " ORDER BY " + order + ")",
                ("CU0000000000000", number, number, number, number, number))
    if re.fullmatch(r"(?:[0-9]{9}|[0-9]{12})", number):
        return normalize(alias + ".CMND") + "=?", (number,)
    cols = (*COLUMNS, "CMND", "CustName", "CustCode")
    if suggestions and q.isascii() and q.isdigit() and len(q) <= 30:
        # Phone và CMND là varchar. Với chuỗi toàn số, giữ nguyên kiểu
        # của cột khi LIKE để SQL Server không đổi từng dòng sang Unicode.
        cols = ("Phone", "CMND", "CustName", "CustCode", "GhiChu2", "GhiChu3")
        return ("(" + " OR ".join(
            f"{alias}.{col} LIKE CONVERT(varchar(32),?)" if col in ("Phone", "CMND")
            else f"{alias}.{col} LIKE ?" for col in cols
        ) + ")", ("%" + q + "%",) * len(cols))
    return "(" + " OR ".join(alias + "." + c + " LIKE ?" for c in cols) + ")", ("%" + q + "%",) * len(cols)


def suggestion_rows(rows, query='', columns=('Phone', 'GhiChu2', 'GhiChu3')):
    """One choice per phone, matched phone first; never mutate customer records."""
    key=lambda value: str(value or '').translate(str.maketrans('', '', ' .()-\t\r\n\u00a0'))
    term=key(query)
    numeric=bool(term) and term.isascii() and term.isdigit()
    choices=[]
    for row in rows:
        seen=set()
        for column in columns:
            phone=key(row.get(column))
            if not phone or phone in seen: continue
            seen.add(phone)
            rank=0 if numeric and phone==term else 1 if numeric and term in phone else 2
            choices.append((rank, dict(row, selected_phone=phone)))
        if not seen: choices.append((2, dict(row, selected_phone='')))
    return [row for _,row in sorted(choices,key=lambda pair:pair[0])]
