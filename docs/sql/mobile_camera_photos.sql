-- Camera JPEG tạm tại khj_bl. Django migration 0052 là cách triển khai chính.
CREATE TABLE IF NOT EXISTS mobile_camera_photos (
 id CHAR(32) PRIMARY KEY,
 owner_key VARCHAR(80) NOT NULL,
 employee_id BIGINT UNSIGNED NULL,
 employee_name VARCHAR(150) NOT NULL,
 filename VARCHAR(200) NOT NULL,
 jpeg LONGBLOB NOT NULL,
 thumbnail LONGBLOB NOT NULL,
 byte_size INT UNSIGNED NOT NULL,
 qr_state VARCHAR(20) NOT NULL DEFAULT 'not_detected',
 qr_text VARCHAR(500) NOT NULL DEFAULT '',
 created_at DATETIME(6) NOT NULL,
 expires_at DATETIME(6) NOT NULL,
 INDEX mc_photo_owner (owner_key),
 INDEX mc_photo_exp (expires_at),
 INDEX mc_photo_owner_exp (owner_key, expires_at)
) CHARACTER SET utf8mb4;
-- Scheduler KHBL xóa mỗi phút. Mọi API loại ảnh hết hạn ngay khi đọc.
-- Không cần bật MySQL event_scheduler.
-- DELETE FROM mobile_camera_photos WHERE expires_at <= NOW(6);
