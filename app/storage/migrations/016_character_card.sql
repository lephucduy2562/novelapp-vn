-- Mở rộng khóa thẻ nhân vật và trạng thái: bỏ danh sách CHECK cứng, dọn 3 ô bỏ và đưa regional_voice về standard.

DELETE FROM character_core_version
WHERE field IN ('appearance', 'competence', 'attitude_to_main');

ALTER TABLE character_core_version RENAME TO character_core_version_old;

CREATE TABLE character_core_version (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    valid_from_day INTEGER,
    change_reason TEXT NOT NULL DEFAULT '',
    evidence_story_event_ids TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK (confirmed IN (0, 1)),
    chapter_version_id INTEGER REFERENCES chapter_version(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL
);

INSERT INTO character_core_version (
    id, character_id, field, value, valid_from_day, change_reason,
    evidence_story_event_ids, source, confirmed, chapter_version_id, created_at
)
SELECT
    id, character_id, field, value, valid_from_day, change_reason,
    evidence_story_event_ids, source, confirmed, chapter_version_id, created_at
FROM character_core_version_old;

DROP TABLE character_core_version_old;

DROP TRIGGER IF EXISTS memory_fts_state_row_insert;
DROP TRIGGER IF EXISTS memory_fts_state_row_update;
DROP TRIGGER IF EXISTS memory_fts_state_row_delete;

ALTER TABLE state_row RENAME TO state_row_old;

CREATE TABLE state_row (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id) ON DELETE CASCADE,
    subject_character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    attr_key TEXT NOT NULL,
    value TEXT NOT NULL,
    valid_from_day INTEGER,
    valid_to_day INTEGER,
    from_chapter_number INTEGER,
    to_chapter_number INTEGER,
    from_story_event_id INTEGER REFERENCES story_event(id) ON DELETE SET NULL,
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    last_used_chapter_number INTEGER,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'ai', 'ai_suggested')),
    created_at TEXT NOT NULL
);

INSERT INTO state_row (
    id, book_id, subject_character_id, attr_key, value,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    from_story_event_id, pinned, last_used_chapter_number, source, created_at
)
SELECT
    id, book_id, subject_character_id, attr_key, value,
    valid_from_day, valid_to_day, from_chapter_number, to_chapter_number,
    from_story_event_id, pinned, last_used_chapter_number, source, created_at
FROM state_row_old;

DROP TABLE state_row_old;

CREATE TRIGGER memory_fts_state_row_insert
AFTER INSERT ON state_row
BEGIN
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.value, 'state_row', NEW.id);
END;

CREATE TRIGGER memory_fts_state_row_update
AFTER UPDATE OF value ON state_row
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'state_row' AND target_id = OLD.id;
    INSERT INTO memory_fts (content, target_table, target_id)
    VALUES (NEW.value, 'state_row', NEW.id);
END;

CREATE TRIGGER memory_fts_state_row_delete
AFTER DELETE ON state_row
BEGIN
    DELETE FROM memory_fts
    WHERE target_table = 'state_row' AND target_id = OLD.id;
END;

UPDATE character
SET core_json = CASE
        WHEN json_valid(core_json) THEN json_remove(
            core_json,
            '$.appearance',
            '$.competence',
            '$.attitude_to_main'
        )
        ELSE '{}'
    END,
    regional_voice = 'standard';
