"""Build the local 2025 two-level province/ward list from NSO's XLS export.

Source: https://thongkehochiminh.nso.gov.vn/uploads/website/Danh%20m%E1%BB%A5c/
DANHMUCHANHCHINH_2025.v1%20%28quan%20tr%E1%BB%8Dng%29.xls
Usage: python scripts/build_vn_wards.py path/to/source.xls
Requires xlrd only while regenerating the static file.
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

import xlrd


def main(source):
    sheet = xlrd.open_workbook(source).sheet_by_name('Sau sáp nhập 01.7.2025')
    provinces = defaultdict(list)
    for index in range(1, sheet.nrows):
        name = str(sheet.cell_value(index, 1)).strip()
        province = str(sheet.cell_value(index, 4)).strip()
        province = province.removeprefix('Thành phố ').removeprefix('Tỉnh ')
        if name and province:
            provinces[province].append(name)
    if len(provinces) != 34 or sum(map(len, provinces.values())) != 3321:
        raise ValueError('Danh mục nguồn không đúng 34 tỉnh/TP và 3.321 xã/phường/đặc khu.')
    target = Path(__file__).resolve().parents[1] / 'static' / 'data' / 'vn_wards_2025.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(dict(sorted(provinces.items())), ensure_ascii=False,
                                 separators=(',', ':')), encoding='utf-8')
    print(f'{target}: {len(provinces)} tỉnh/TP, {sum(map(len, provinces.values()))} xã/phường/đặc khu')


if __name__ == '__main__':
    main(sys.argv[1])
