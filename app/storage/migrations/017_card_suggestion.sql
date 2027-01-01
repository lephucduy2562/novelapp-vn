-- Lưu bản đề xuất thẻ AI gần nhất cho mỗi nhân vật.

ALTER TABLE character ADD COLUMN last_card_suggestion_json TEXT;
