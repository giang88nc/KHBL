-- Applied by Django migration pos.0057_mobile_order_pickup_delivery.
-- Reference only; do not apply again after migration.
USE khj_bl;
ALTER TABLE mobile_order_metadata
  ADD COLUMN pickup_method VARCHAR(16) NOT NULL DEFAULT 'store',
  ADD COLUMN pickup_fee_payer VARCHAR(12) NOT NULL DEFAULT 'shop',
  ADD COLUMN pickup_employee_id VARCHAR(64) NOT NULL DEFAULT '',
  ADD COLUMN pickup_employee_name VARCHAR(255) NOT NULL DEFAULT '';
