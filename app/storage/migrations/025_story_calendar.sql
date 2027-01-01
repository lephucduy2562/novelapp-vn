-- Nâng cấp lược đồ lên phiên bản 25: lịch truyện ở setting_profile và bỏ ràng buộc story_day >= 1

ALTER TABLE setting_profile ADD COLUMN calendar_kind TEXT NOT NULL DEFAULT 'none' CHECK (calendar_kind IN ('none', 'solar'));
ALTER TABLE setting_profile ADD COLUMN calendar_start_date TEXT;
ALTER TABLE setting_profile ADD COLUMN custom_year_start INTEGER;
ALTER TABLE setting_profile ADD COLUMN custom_year_template TEXT;

CREATE TABLE story_event_new (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    chapter_id INTEGER REFERENCES chapter(id),
    story_day INTEGER,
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
    scene_index INTEGER CHECK (scene_index IS NULL OR scene_index >= 1),
    kind TEXT CHECK (
        kind IS NULL
        OR kind IN ('action', 'talk', 'decision', 'reveal', 'change', 'detail')
    ),
    quote TEXT NOT NULL DEFAULT '',
    chapter_version_id INTEGER REFERENCES chapter_version(id),
    importance_source TEXT NOT NULL DEFAULT 'derived' CHECK (
        importance_source IN ('derived', 'manual')
    ),
    status TEXT NOT NULL DEFAULT 'active' CHECK (
        status IN ('active', 'digested', 'retired')
    ),
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    last_used_chapter_number INTEGER,
    CHECK ((day_certainty = 'unknown') = (story_day IS NULL))
);

INSERT INTO story_event_new (
    id, book_id, chapter_id, story_day, day_certainty, time_of_day,
    content, character_ids, importance, deleted,
    scene_index, kind, quote, chapter_version_id,
    importance_source, status, pinned, last_used_chapter_number
)
SELECT
    id, book_id, chapter_id, story_day, day_certainty, time_of_day,
    content, character_ids, importance, deleted,
    scene_index, kind, quote, chapter_version_id,
    importance_source, status, pinned, last_used_chapter_number
FROM story_event;

DROP TABLE story_event;
ALTER TABLE story_event_new RENAME TO story_event;

CREATE TRIGGER memory_fts_story_event_insert
AFTER INSERT ON story_event
WHEN NEW.deleted = 0
BEGIN
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.content, 'story_event', NEW.id);
END;

CREATE TRIGGER memory_fts_story_event_update
AFTER UPDATE OF content, deleted ON story_event
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'story_event' AND target_id = OLD.id;
    INSERT INTO memory_fts (content, target_table, target_id)
    SELECT NEW.content, 'story_event', NEW.id
    WHERE NEW.deleted = 0;
END;

CREATE TRIGGER memory_fts_story_event_delete
AFTER DELETE ON story_event
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'story_event' AND target_id = OLD.id;
END;

CREATE TABLE scene_new (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id),
    scene_index INTEGER NOT NULL CHECK (scene_index >= 1),
    story_day INTEGER,
    day_certainty TEXT NOT NULL DEFAULT 'unknown' CHECK (
        day_certainty IN ('exact', 'approximate', 'unknown')
    ),
    is_flashback INTEGER NOT NULL DEFAULT 0 CHECK (is_flashback IN (0, 1)),
    time_of_day TEXT CHECK (
        time_of_day IS NULL
        OR time_of_day IN ('morning', 'noon', 'afternoon', 'evening', 'night')
    ),
    location TEXT NOT NULL DEFAULT '',
    pov_character_id INTEGER REFERENCES character(id) ON DELETE SET NULL,
    present_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL DEFAULT '',
    hanging TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK ((day_certainty = 'unknown') = (story_day IS NULL))
);

INSERT INTO scene_new (
    id, chapter_id, chapter_version_id, scene_index, story_day,
    day_certainty, is_flashback, time_of_day, location,
    pov_character_id, present_json, summary, hanging, created_at
)
SELECT
    id, chapter_id, chapter_version_id, scene_index, story_day,
    day_certainty, is_flashback, time_of_day, location,
    pov_character_id, present_json, summary, hanging, created_at
FROM scene;

DROP TABLE scene;
ALTER TABLE scene_new RENAME TO scene;

CREATE TABLE calendar_mark_new (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    story_day INTEGER NOT NULL,
    label TEXT NOT NULL,
    UNIQUE (book_id, story_day)
);

INSERT INTO calendar_mark_new (id, book_id, story_day, label)
SELECT id, book_id, story_day, label FROM calendar_mark;

DROP TABLE calendar_mark;
ALTER TABLE calendar_mark_new RENAME TO calendar_mark;
