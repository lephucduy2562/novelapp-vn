-- Nâng cấp lược đồ lên phiên bản 40: bỏ công tắc cảnh song song, mẫu dòng đổi góc nhìn và cờ xin cảnh song song (Q185)

ALTER TABLE setting_profile DROP COLUMN parallel_scene_enabled;

ALTER TABLE setting_profile DROP COLUMN pov_switch_line_template;

ALTER TABLE writing_run DROP COLUMN parallel_scene_requested;
