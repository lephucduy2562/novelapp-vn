-- Nâng cấp lược đồ lên phiên bản 36: bỏ bảng character_arc, thêm cột planned_plot_unit_id cho foreshadow

DROP TABLE character_arc;

ALTER TABLE foreshadow ADD COLUMN planned_plot_unit_id INTEGER REFERENCES plot_unit(id) ON DELETE SET NULL;
