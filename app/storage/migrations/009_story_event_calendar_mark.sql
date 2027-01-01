-- Nâng cấp lược đồ lên phiên bản 9: sự kiện theo ngày truyện (có độ chắc của ngày, Q79) và mốc lịch truyện

CREATE TABLE story_event (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    chapter_id INTEGER REFERENCES chapter(id),
    story_day INTEGER CHECK (story_day IS NULL OR story_day >= 1),
    day_certainty TEXT NOT NULL DEFAULT 'exact' CHECK (
        day_certainty IN ('exact', 'approximate', 'unknown')
    ),
    time_of_day TEXT CHECK (
        time_of_day IS NULL OR time_of_day IN ('morning', 'noon', 'afternoon', 'evening', 'night')
    ),
    content TEXT NOT NULL,
    character_ids TEXT NOT NULL DEFAULT '[]',
    importance INTEGER NOT NULL DEFAULT 2 CHECK (importance BETWEEN 1 AND 3),
    deleted INTEGER NOT NULL DEFAULT 0,
    CHECK ((day_certainty = 'unknown') = (story_day IS NULL))
);

CREATE TABLE calendar_mark (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    story_day INTEGER NOT NULL CHECK (story_day >= 1),
    label TEXT NOT NULL,
    UNIQUE (book_id, story_day)
);
