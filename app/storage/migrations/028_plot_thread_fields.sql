-- Nâng cấp lược đồ lên phiên bản 28: thêm câu hỏi, mức, độ nặng và các mốc chương cho tuyến truyện

ALTER TABLE plot_thread ADD COLUMN question TEXT NOT NULL DEFAULT '';
ALTER TABLE plot_thread ADD COLUMN level TEXT NOT NULL DEFAULT 'sub' CHECK (level IN ('main', 'sub'));
ALTER TABLE plot_thread ADD COLUMN stakes TEXT NOT NULL DEFAULT 'medium' CHECK (stakes IN ('low', 'medium', 'high'));
ALTER TABLE plot_thread ADD COLUMN opened_chapter_number INTEGER;
ALTER TABLE plot_thread ADD COLUMN closed_chapter_number INTEGER;
ALTER TABLE plot_thread ADD COLUMN last_progress_chapter_number INTEGER;
