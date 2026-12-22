-- Registry for appMobile online / wedding / customer-hold orders.
-- Reference DDL. In KHBL apply Django migrations pos.0044–0050 instead of running this by hand.
-- For permanent handover images, also apply pos.0056 (mobile_order_pickup_image.sql).
CREATE TABLE IF NOT EXISTS mobile_order_metadata (
  trn_id varchar(64) NOT NULL,
  bill_code varchar(40) NOT NULL,
  trn_date date NOT NULL,
  trn_time varchar(8) NOT NULL DEFAULT '',
  customer_id varchar(55) NOT NULL DEFAULT '',
  customer_name varchar(255) NOT NULL DEFAULT '',
  phone varchar(30) NOT NULL DEFAULT '',
  address varchar(500) NOT NULL DEFAULT '',
  address2 varchar(500) NOT NULL DEFAULT '',
  region_name varchar(80) NOT NULL DEFAULT '',
  province_name varchar(120) NOT NULL DEFAULT '',
  district_name varchar(120) NOT NULL DEFAULT '',
  ward_name varchar(120) NOT NULL DEFAULT '',
  area_verified tinyint(1) NOT NULL DEFAULT 0,
  employee_id varchar(55) NOT NULL DEFAULT '',
  employee_name varchar(255) NOT NULL DEFAULT '',
  total decimal(18,3) NOT NULL DEFAULT 0,
  channel varchar(12) NOT NULL DEFAULT 'store',
  social varchar(20) NOT NULL DEFAULT '',
  customer_hold tinyint(1) NOT NULL DEFAULT 0,
  customer_hold_note varchar(1000) NOT NULL DEFAULT '',
  pickup_confirmed tinyint(1) NOT NULL DEFAULT 0,
  pickup_reason varchar(500) NOT NULL DEFAULT '',
  wedding tinyint(1) NOT NULL DEFAULT 0,
  wedding_date date NULL,
  wedding_note varchar(2000) NOT NULL DEFAULT '',
  wedding_photo_requested tinyint(1) NULL,
  wedding_photo_reason varchar(500) NOT NULL DEFAULT '',
  source_status varchar(20) NOT NULL DEFAULT '',
  source_deleted tinyint(1) NOT NULL DEFAULT 0,
  updated_by varchar(150) NOT NULL DEFAULT '',
  updated_at datetime(6) NOT NULL,
  created_at datetime(6) NOT NULL,
  PRIMARY KEY (trn_id), KEY mo_bill_code (bill_code), KEY mo_trn_date (trn_date),
  KEY mo_channel_day (channel,trn_date), KEY mo_wedding_day (wedding,wedding_date),
  KEY mo_hold_day (customer_hold,trn_date), KEY mo_pickup_confirmed (pickup_confirmed),
  KEY mo_photo_requested (wedding_photo_requested),
  KEY mo_region_name (region_name), KEY mo_area_province_district (province_name,district_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Import cutoff is enforced by the application: TRN_RT_BUYSELL.TrnDate >= '2026-10-01'.
-- Only Online, Wedding and customer-hold (including delivered) orders are retained.
-- KK import is manual for initial data; appMobile reads and updates this MySQL table.
-- Operational edits are keyed by TrnID and never written back to KK Desc3.
-- address preserves the original/full-or-abbreviated address. address2 is the
-- current two-level address (ward/commune + province/city); region_name is
-- Miền Bắc, Miền Trung or Miền Nam. The local suggestion catalog has 34
-- provinces and 3,321 wards/communes/special zones effective 01/07/2025.
