-- Nâng cấp lược đồ lên phiên bản 3: bảng nhân vật

CREATE TABLE character (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    name TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',
    gender TEXT CHECK (gender IS NULL OR gender IN ('male', 'female', 'other')),
    age INTEGER,
    generation TEXT CHECK (
        generation IS NULL OR generation IN ('child', 'teen', 'young_adult', 'middle_aged', 'elderly')
    ),
    role TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    speech_style TEXT NOT NULL DEFAULT '',
    signature_gestures TEXT NOT NULL DEFAULT '',
    regional_voice TEXT NOT NULL DEFAULT 'standard' CHECK (
        regional_voice IN ('standard', 'southern', 'central')
    ),
    goal TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
);
