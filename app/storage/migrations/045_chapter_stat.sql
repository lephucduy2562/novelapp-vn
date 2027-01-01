-- Nâng cấp lược đồ lên phiên bản 45: tạo bảng chapter_stat lưu số đo theo phiên bản chương.

CREATE TABLE chapter_stat (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id) ON DELETE CASCADE,
    chapter_version_id INTEGER NOT NULL UNIQUE REFERENCES chapter_version(id) ON DELETE CASCADE,
    word_count INTEGER NOT NULL DEFAULT 0 CHECK (word_count >= 0),
    block_per_1000 REAL NOT NULL DEFAULT 0.0,
    observe_per_1000 REAL NOT NULL DEFAULT 0.0,
    repeated_phrases_json TEXT NOT NULL DEFAULT '{}',
    simile_images_json TEXT NOT NULL DEFAULT '{}',
    lens_counts_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_chapter_stat_chapter_id ON chapter_stat(chapter_id);
