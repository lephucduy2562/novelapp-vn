-- Nâng cấp lược đồ lên phiên bản 5: bỏ cột ngữ vực mặc định (Q88)

ALTER TABLE setting_profile DROP COLUMN default_register;
