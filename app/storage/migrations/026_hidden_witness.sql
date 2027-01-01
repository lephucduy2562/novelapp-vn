-- Nâng cấp lược đồ lên phiên bản 26: người biết lén của sự kiện và bỏ ngôi toàn tri

ALTER TABLE story_event ADD COLUMN hidden_witness_ids TEXT NOT NULL DEFAULT '[]';
UPDATE setting_profile SET narrative_pov = 'third_limited' WHERE narrative_pov = 'third_omniscient';
