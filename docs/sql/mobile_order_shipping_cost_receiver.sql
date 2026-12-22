-- Applied by Django migration pos.0058_mobile_order_shipping_cost_receiver.
-- Reference only; do not apply again after migration.
USE khj_bl;
ALTER TABLE mobile_order_metadata
  ADD COLUMN pickup_fee_shop DECIMAL(18,0) NOT NULL DEFAULT 0,
  ADD COLUMN pickup_fee_customer DECIMAL(18,0) NOT NULL DEFAULT 0,
  ADD COLUMN pickup_fee_total DECIMAL(18,0) NOT NULL DEFAULT 0,
  ADD COLUMN pickup_receiver_name VARCHAR(255) NOT NULL DEFAULT '',
  ADD COLUMN pickup_receiver_phone VARCHAR(30) NOT NULL DEFAULT '',
  ADD COLUMN pickup_receiver_address VARCHAR(500) NOT NULL DEFAULT '';
