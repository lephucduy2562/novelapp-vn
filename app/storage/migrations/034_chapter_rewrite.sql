-- Nâng cấp lược đồ lên phiên bản 34: cờ hoàn tác sổ chờ cập nhật lại và gắn chương cho các hàng tạo lúc duyệt dàn ý.

ALTER TABLE chapter ADD COLUMN ledger_undone_pending INTEGER NOT NULL DEFAULT 0 CHECK (ledger_undone_pending IN (0, 1));
ALTER TABLE story_fact ADD COLUMN outline_chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
ALTER TABLE character ADD COLUMN outline_chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
ALTER TABLE plot_thread ADD COLUMN outline_chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
ALTER TABLE foreshadow ADD COLUMN outline_chapter_id INTEGER REFERENCES chapter(id) ON DELETE SET NULL;
