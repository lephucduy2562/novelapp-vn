-- Nâng cấp lược đồ lên phiên bản 18: tạo bảng finding lưu phát hiện theo phiên bản chương.

CREATE TABLE finding (
    id INTEGER PRIMARY KEY,
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id),
    source TEXT NOT NULL,
    rule_id TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('block', 'observe', 'suggest')),
    start_offset INTEGER,
    end_offset INTEGER,
    excerpt TEXT NOT NULL DEFAULT '',
    advice TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved', 'dismissed'))
);

CREATE INDEX idx_finding_chapter_version_id ON finding(chapter_version_id);
