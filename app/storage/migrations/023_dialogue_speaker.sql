CREATE TABLE dialogue_speaker (
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id) ON DELETE CASCADE,
    dialogue_index INTEGER NOT NULL CHECK (dialogue_index >= 1),
    character_id INTEGER REFERENCES character(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK (source IN ('ai', 'manual')),
    CHECK (character_id IS NOT NULL OR source = 'manual'),
    PRIMARY KEY (chapter_version_id, dialogue_index)
);
