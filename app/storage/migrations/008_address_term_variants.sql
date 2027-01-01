-- Nâng cấp lược đồ lên phiên bản 8: cách xưng / cách gọi khác và ghi chú cho mỗi hàng xưng hô

ALTER TABLE address_term ADD COLUMN self_term_variants TEXT NOT NULL DEFAULT '[]';
ALTER TABLE address_term ADD COLUMN listener_term_variants TEXT NOT NULL DEFAULT '[]';
ALTER TABLE address_term ADD COLUMN usage_note TEXT NOT NULL DEFAULT '';
