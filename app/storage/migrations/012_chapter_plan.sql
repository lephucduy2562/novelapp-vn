-- Nâng cấp lược đồ lên phiên bản 12: tạo bảng chapter_plan (kế hoạch chương / dàn ý đã duyệt)

CREATE TABLE chapter_plan (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL UNIQUE REFERENCES chapter(id),
    outline_json TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
