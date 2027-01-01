-- Nâng cấp lược đồ lên phiên bản 47: thêm cột nhật ký chọn/bỏ gói ngữ cảnh cho writing_step.

ALTER TABLE writing_step ADD COLUMN packet_log_json TEXT;
