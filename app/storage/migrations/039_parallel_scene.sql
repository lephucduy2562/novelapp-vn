-- Nâng cấp lược đồ lên phiên bản 39: thêm parallel_scene_enabled, pov_switch_line_template cho setting_profile; parallel_scene_requested cho writing_run

ALTER TABLE setting_profile ADD COLUMN parallel_scene_enabled INTEGER NOT NULL DEFAULT 0 CHECK (parallel_scene_enabled IN (0, 1));

ALTER TABLE setting_profile ADD COLUMN pov_switch_line_template TEXT NOT NULL DEFAULT '{name}';

ALTER TABLE writing_run ADD COLUMN parallel_scene_requested INTEGER NOT NULL DEFAULT 0 CHECK (parallel_scene_requested IN (0, 1));
