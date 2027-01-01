-- Nâng cấp lược đồ lên phiên bản 44: thêm cột mã lỗi (error_code) cho bảng phát hiện (finding).

ALTER TABLE finding ADD COLUMN error_code TEXT;
