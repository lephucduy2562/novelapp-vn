-- Nâng cấp lược đồ lên phiên bản 2: hồ sơ bối cảnh, sự thật cố định và bối cảnh chương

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
            'ancient_mythic',
            'medieval_imperial',
            'early_modern_transitional',
            'contemporary_modern',
            'futuristic_post_apoc'
        )
    ),
    world_rule_mode TEXT CHECK (
        world_rule_mode IS NULL OR world_rule_mode IN (
            'mundane_realistic',
            'cultivation_qi_alchemy',
            'magic_supernatural_esoteric',
            'dual_reality_system_transmigration'
        )
    ),
    vn_period TEXT CHECK (
        vn_period IS NULL OR vn_period IN (
            'french_colonial',
            'war_1945_1975',
            'subsidy_1975_1986',
            'reform_1986_2000',
            'since_2000',
            'since_2015'
        )
    ),
    default_register TEXT NOT NULL DEFAULT 'standard' CHECK (
        default_register IN ('literary', 'standard', 'colloquial')
    ),
    narrative_pov TEXT NOT NULL DEFAULT 'third_limited' CHECK (
        narrative_pov IN ('first_person', 'second_person', 'third_limited', 'third_omniscient')
    ),
    pov_character_id INTEGER
);

CREATE TABLE fixed_fact (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES book(id),
    content TEXT NOT NULL,
    position INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))
);

CREATE TABLE chapter_context (
    chapter_id INTEGER PRIMARY KEY REFERENCES chapter(id),
    location TEXT NOT NULL DEFAULT '',
    present_character_ids TEXT NOT NULL DEFAULT '[]',
    tone TEXT CHECK (tone IS NULL OR tone IN ('private', 'formal')),
    story_layer TEXT NOT NULL DEFAULT 'main' CHECK (
        story_layer IN ('main', 'nested_story', 'filming', 'game', 'dream_or_flashback')
    )
);
