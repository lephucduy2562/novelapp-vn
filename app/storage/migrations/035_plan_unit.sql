-- Nâng cấp lược đồ lên phiên bản 35: cột cast_json, last_plan_suggestion_json của plot_unit và bảng character_arc

ALTER TABLE plot_unit ADD COLUMN cast_json TEXT;
ALTER TABLE plot_unit ADD COLUMN last_plan_suggestion_json TEXT;

CREATE TABLE character_arc (
    id INTEGER PRIMARY KEY,
    character_id INTEGER NOT NULL REFERENCES character(id) ON DELETE CASCADE,
    plot_unit_id INTEGER NOT NULL REFERENCES plot_unit(id) ON DELETE CASCADE,
    from_text TEXT NOT NULL DEFAULT '',
    to_text TEXT NOT NULL DEFAULT '',
    pressure TEXT NOT NULL DEFAULT '',
    stage INTEGER CHECK (stage IS NULL OR (stage >= 1 AND stage <= 4)),
    stage_evidence_event_ids TEXT NOT NULL DEFAULT '[]',
    UNIQUE (character_id, plot_unit_id)
);
