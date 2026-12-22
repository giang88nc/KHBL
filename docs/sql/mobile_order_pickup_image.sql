-- Django migration 0056_mobile_order_pickup_image applies this column.
-- Permanent JPEG handover evidence, separate from the 24-hour camera gallery.
-- Only run manually if the column has not already been created by migration.
USE khj_bl;
ALTER TABLE mobile_order_metadata ADD COLUMN pickup_image LONGBLOB NULL;
