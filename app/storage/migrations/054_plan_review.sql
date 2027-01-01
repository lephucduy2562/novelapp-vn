-- Nâng cấp lược đồ lên phiên bản 54: thêm cột plan_review_json đánh dấu cần xem lại cho hồi
ALTER TABLE plot_unit ADD COLUMN plan_review_json TEXT;
