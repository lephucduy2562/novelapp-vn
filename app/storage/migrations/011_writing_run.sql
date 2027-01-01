-- Nâng cấp lược đồ lên phiên bản 11: tạo bảng writing_run (lượt viết) và writing_step (nhật ký gọi AI)

CREATE TABLE writing_run (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    direction TEXT NOT NULL,
    status TEXT NOT NULL,
    failed_status TEXT,
    error TEXT NOT NULL DEFAULT '',
    draft_chapter_version_id INTEGER REFERENCES chapter_version(id),
    created_at TEXT NOT NULL
);

CREATE TABLE writing_step (
    id INTEGER PRIMARY KEY,
    writing_run_id INTEGER REFERENCES writing_run(id),
    role TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    input_json TEXT NOT NULL,
    output_text TEXT NOT NULL DEFAULT '',
    input_tokens INTEGER,
    output_tokens INTEGER,
    cached_input_tokens INTEGER,
    reasoning_tokens INTEGER,
    finish_reason TEXT,
    elapsed_ms INTEGER,
    error TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '{}',
    switches_json TEXT NOT NULL DEFAULT '{}',
    gate_results_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
