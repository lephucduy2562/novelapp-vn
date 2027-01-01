-- Nâng cấp lược đồ lên phiên bản 56: nơi thiết lập sách (GĐ8d 8d.1, Q255).
-- Sách cũ đều là 'ready'. Bảng book_setup để riêng để điều tác giả chưa nhận không lọt vào gói viết chương.

ALTER TABLE book ADD COLUMN setup_status TEXT NOT NULL DEFAULT 'ready'
    CHECK (setup_status IN ('preparing', 'ready'));

CREATE TABLE book_setup (
    book_id INTEGER PRIMARY KEY REFERENCES book(id),
    current_step TEXT NOT NULL DEFAULT 'idea' CHECK (
        current_step IN ('idea', 'direction', 'world', 'character', 'writing', 'opening')
    ),
    setting_choice_json TEXT NOT NULL,
    author_text TEXT NOT NULL DEFAULT '',
    question_rounds_json TEXT NOT NULL DEFAULT '[]',
    direction_rounds_json TEXT NOT NULL DEFAULT '[]',
    chosen_direction_json TEXT,
    author_note TEXT NOT NULL DEFAULT '',
    setting_draft_json TEXT,
    step_basis_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
