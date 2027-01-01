-- Nâng cấp lược đồ lên phiên bản 7: xưng hô theo cặp, một chiều một hàng, hiệu lực theo ngày truyện (Q42, Q79)

CREATE TABLE address_term (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    speaker_character_id INTEGER NOT NULL REFERENCES character(id),
    listener_character_id INTEGER NOT NULL REFERENCES character(id),
    self_term TEXT NOT NULL,
    listener_term TEXT NOT NULL,
    situation TEXT NOT NULL DEFAULT 'default' CHECK (
        situation IN ('default', 'private', 'public', 'angry')
    ),
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    from_chapter_number INTEGER,
    to_chapter_number INTEGER,
    change_reason TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai_suggested')),
    CHECK (speaker_character_id != listener_character_id),
    CHECK (valid_from_day IS NULL OR valid_to_day IS NULL OR valid_to_day > valid_from_day)
);
