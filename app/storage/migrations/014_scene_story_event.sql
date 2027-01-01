-- Nâng cấp lược đồ lên phiên bản 14: tạo bảng scene và mở rộng story_event, chapter cho vai summarize

CREATE TABLE scene (
    id INTEGER PRIMARY KEY,
    chapter_id INTEGER NOT NULL REFERENCES chapter(id),
    chapter_version_id INTEGER NOT NULL REFERENCES chapter_version(id),
    scene_index INTEGER NOT NULL CHECK (scene_index >= 1),
    story_day INTEGER CHECK (story_day IS NULL OR story_day >= 1),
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

ALTER TABLE story_event ADD COLUMN scene_index INTEGER CHECK (scene_index IS NULL OR scene_index >= 1);
ALTER TABLE story_event ADD COLUMN kind TEXT CHECK (
    kind IS NULL
    OR kind IN ('action', 'talk', 'decision', 'reveal', 'change', 'detail')
);
ALTER TABLE story_event ADD COLUMN quote TEXT NOT NULL DEFAULT '';
ALTER TABLE story_event ADD COLUMN chapter_version_id INTEGER REFERENCES chapter_version(id);

ALTER TABLE chapter ADD COLUMN one_line TEXT NOT NULL DEFAULT '';
ALTER TABLE chapter ADD COLUMN summarized_chapter_version_id INTEGER REFERENCES chapter_version(id);
