-- Nâng cấp lược đồ lên phiên bản 19: thêm cột chapter_id cho writing_step.

ALTER TABLE writing_step ADD COLUMN chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
