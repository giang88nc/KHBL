-- Reference schema for khj_bl. Apply Django migrations pos.0045–0048 in KHBL instead.
-- One row = one sold line of a classified bill. The bill header and address
-- live in mobile_order_metadata; deleting a classification removes its lines.

ALTER TABLE mobile_order_metadata
  ADD COLUMN province_name varchar(120) NOT NULL DEFAULT '',
  ADD COLUMN district_name varchar(120) NOT NULL DEFAULT '',
  ADD COLUMN ward_name varchar(120) NOT NULL DEFAULT '',
  ADD COLUMN area_verified tinyint(1) NOT NULL DEFAULT 0,
  ADD KEY mo_area_province_district (province_name, district_name);

CREATE TABLE mobile_order_items (
  id bigint NOT NULL AUTO_INCREMENT,
  trn_id varchar(64) NOT NULL,
  line_no int unsigned NOT NULL,
  bill_code varchar(40) NOT NULL,
  product_id varchar(55) NOT NULL DEFAULT '',
  product_code varchar(100) NOT NULL DEFAULT '',
  product_name varchar(500) NOT NULL DEFAULT '',
  gold_code varchar(20) NOT NULL DEFAULT '',
  gold_name varchar(255) NOT NULL DEFAULT '',
  section_id varchar(55) NOT NULL DEFAULT '',
  section_name varchar(500) NOT NULL DEFAULT '',
  group_id varchar(55) NOT NULL DEFAULT '',
  group_name varchar(300) NOT NULL DEFAULT '',
  price_unit varchar(3) NOT NULL DEFAULT 'L',
  quantity decimal(12,0) NOT NULL DEFAULT 0,
  total_weight_ly decimal(19,8) NOT NULL DEFAULT 0,
  gold_real_ly decimal(19,8) NOT NULL DEFAULT 0,
  diamond_weight_ly decimal(19,8) NOT NULL DEFAULT 0,
  sell_amount decimal(18,3) NOT NULL DEFAULT 0,
  synced_at datetime(6) NOT NULL,
  PRIMARY KEY (id),
  UNIQUE KEY mo_item_order_line_uniq (trn_id,line_no),
  KEY mo_item_bill_gold (bill_code,gold_code),
  KEY mo_item_section_gold (section_id,gold_code),
  KEY mo_item_group_gold (group_id,gold_code),
  CONSTRAINT mobile_order_items_order_fk FOREIGN KEY (trn_id)
    REFERENCES mobile_order_metadata (trn_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- gold_code keeps the KK source code. gold_name is the reporting class:
-- 18K/D18K/610 -> 610; 24K/D24K/980 -> 980;
-- N9999/D9999/9999 -> 9999. Unknown codes keep their own label.
-- Both the initial import and later line snapshots apply this mapping.
-- For a pre-existing installation without Django migrations, normalize old rows:
UPDATE mobile_order_items
SET gold_name = CASE UPPER(TRIM(gold_code))
  WHEN '18K' THEN '610' WHEN 'D18K' THEN '610' WHEN '610' THEN '610'
  WHEN '24K' THEN '980' WHEN 'D24K' THEN '980' WHEN '980' THEN '980'
  WHEN 'N9999' THEN '9999' WHEN 'D9999' THEN '9999' WHEN '9999' THEN '9999'
  ELSE UPPER(TRIM(gold_code)) END;

-- SL = SUM(quantity). PriceUnit L/M: TL in chỉ = SUM(total_weight_ly)/100;
-- PriceUnit G/K: source weight is already in grams; never mix the two units.
-- TT is gross sold-line SellAmount. It is NOT bill PayAmount, which may include
-- traded-in gold, discount or other bill-level adjustments.
SELECT i.bill_code, i.gold_code, i.gold_name, i.price_unit,
       SUM(i.quantity) AS sl,
       CASE WHEN i.price_unit IN ('G','K') THEN SUM(i.total_weight_ly)
            ELSE SUM(i.total_weight_ly)/100 END AS tl_theo_don_vi,
       CASE WHEN i.price_unit IN ('G','K') THEN SUM(i.gold_real_ly)
            ELSE SUM(i.gold_real_ly)/100 END AS vang_thuc_theo_don_vi,
       SUM(i.sell_amount) AS tt_ban
FROM mobile_order_items i
WHERE i.bill_code = ?
GROUP BY i.bill_code, i.gold_code, i.gold_name, i.price_unit;

SELECT i.bill_code, i.gold_name, i.section_name, i.price_unit,
       SUM(i.quantity) AS sl,
       CASE WHEN i.price_unit IN ('G','K') THEN SUM(i.total_weight_ly)
            ELSE SUM(i.total_weight_ly)/100 END AS tl_theo_don_vi,
       SUM(i.sell_amount) AS tt_ban
FROM mobile_order_items i
WHERE i.bill_code = ?
GROUP BY i.bill_code, i.gold_name, i.section_name, i.price_unit
ORDER BY i.gold_name, i.section_name;

-- One header per bill: regional bill count and PayAmount do not multiply by
-- the number of sold lines. Keep original address and two-level address apart.
SELECT COALESCE(NULLIF(region_name,''),'Chưa phân vùng') AS khu_vuc,
       address2, address, COUNT(*) AS so_bill, SUM(total) AS tong_thanh_toan
FROM mobile_order_metadata
WHERE source_deleted=0 AND source_status NOT IN ('D','VOID','CANCELLED')
GROUP BY khu_vuc, address2, address;
