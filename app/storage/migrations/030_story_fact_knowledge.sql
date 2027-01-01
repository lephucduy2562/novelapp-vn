-- Nâng cấp lược đồ lên phiên bản 30: sự thật theo dõi (story_fact), bảng ai biết gì (character_knowledge) và liên kết foreshadow.story_fact_id

CREATE TABLE story_fact (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    content TEXT NOT NULL,
    is_secret INTEGER NOT NULL DEFAULT 1 CHECK (is_secret IN (0, 1)),
    author_only INTEGER NOT NULL DEFAULT 0 CHECK (author_only IN (0, 1)),
    common_knowledge INTEGER NOT NULL DEFAULT 0 CHECK (common_knowledge IN (0, 1)),
    reader_knows_from_chapter_number INTEGER,
    parallel_reader_reveal INTEGER NOT NULL DEFAULT 0 CHECK (parallel_reader_reveal IN (0, 1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
);

CREATE TABLE character_knowledge (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    story_fact_id INTEGER NOT NULL REFERENCES story_fact(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('knows', 'suspects', 'believes_false')),
    belief_text TEXT NOT NULL DEFAULT '',
    how TEXT CHECK (how IS NULL OR how IN ('witnessed', 'told', 'inferred', 'lied_to')),
    since_day INTEGER,
    source_story_event_id INTEGER REFERENCES story_event(id) ON DELETE SET NULL,
    told_by_character_id INTEGER REFERENCES character(id) ON DELETE SET NULL,
    via TEXT CHECK (via IS NULL OR via IN ('in_person', 'message', 'overheard', 'rumor', 'trace')),
    source TEXT NOT NULL DEFAULT 'author' CHECK (source IN ('author', 'ai')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (character_id, story_fact_id)
);

ALTER TABLE foreshadow ADD COLUMN story_fact_id INTEGER REFERENCES story_fact(id) ON DELETE SET NULL;
