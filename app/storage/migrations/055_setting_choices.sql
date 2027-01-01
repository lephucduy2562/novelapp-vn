-- Nâng cấp lược đồ lên phiên bản 55: bộ lựa chọn bối cảnh mới (GĐ8d 8d.0, Q253).
-- Gộp hai mốc thời xưa, tách tương lai với tận thế, thêm võ công và ma quỷ, thêm cột story_elements.
-- Lựa chọn "hệ thống, xuyên không" cũ để trống, vì máy không đoán được sách thuộc loại nào.

ALTER TABLE setting_profile RENAME TO setting_profile_old;

CREATE TABLE setting_profile (
    book_id INTEGER PRIMARY KEY REFERENCES book(id),
    cultural_sphere TEXT CHECK (
        cultural_sphere IS NULL OR cultural_sphere IN (
            'vn_indigenous',
            'east_asian_sinosphere',
            'western_euro_american',
            'global_multicultural',
            'fictional_neutral'
        )
    ),
    temporal_era TEXT CHECK (
        temporal_era IS NULL OR temporal_era IN (
            'pre_modern',
            'early_modern_transitional',
            'contemporary_modern',
            'futuristic',
            'apocalypse'
        )
    ),
    world_rule_mode TEXT CHECK (
        world_rule_mode IS NULL OR world_rule_mode IN (
            'mundane_realistic',
            'martial_arts',
            'cultivation_qi_alchemy',
            'magic_supernatural_esoteric',
            'ghost_occult'
        )
    ),
    story_elements TEXT,
    narrative_pov TEXT NOT NULL DEFAULT 'third_limited' CHECK (
        narrative_pov IN ('first_person', 'second_person', 'third_limited', 'third_omniscient')
    ),
    pov_character_id INTEGER,
    calendar_kind TEXT NOT NULL DEFAULT 'none' CHECK (calendar_kind IN ('none', 'solar')),
    calendar_start_date TEXT,
    custom_year_start INTEGER,
    custom_year_template TEXT
);

INSERT INTO setting_profile (
    book_id, cultural_sphere, temporal_era, world_rule_mode, story_elements,
    narrative_pov, pov_character_id, calendar_kind, calendar_start_date,
    custom_year_start, custom_year_template
)
SELECT
    book_id,
    cultural_sphere,
    CASE temporal_era
        WHEN 'ancient_mythic' THEN 'pre_modern'
        WHEN 'medieval_imperial' THEN 'pre_modern'
        WHEN 'futuristic_post_apoc' THEN 'futuristic'
        ELSE temporal_era
    END,
    CASE world_rule_mode
        WHEN 'dual_reality_system_transmigration' THEN NULL
        ELSE world_rule_mode
    END,
    NULL,
    narrative_pov, pov_character_id, calendar_kind, calendar_start_date,
    custom_year_start, custom_year_template
FROM setting_profile_old;

DROP TABLE setting_profile_old;

-- Lịch sử sửa bối cảnh đổi theo cùng bảng chuyển, để bấm khôi phục không gặp giá trị đã bỏ.
UPDATE author_edit SET
    before_json = CASE before_json
        WHEN '"ancient_mythic"' THEN '"pre_modern"'
        WHEN '"medieval_imperial"' THEN '"pre_modern"'
        WHEN '"futuristic_post_apoc"' THEN '"futuristic"'
        WHEN '"dual_reality_system_transmigration"' THEN 'null'
        ELSE before_json
    END,
    after_json = CASE after_json
        WHEN '"ancient_mythic"' THEN '"pre_modern"'
        WHEN '"medieval_imperial"' THEN '"pre_modern"'
        WHEN '"futuristic_post_apoc"' THEN '"futuristic"'
        WHEN '"dual_reality_system_transmigration"' THEN 'null'
        ELSE after_json
    END
WHERE target_table = 'setting_profile'
  AND field IN ('temporal_era', 'world_rule_mode');
