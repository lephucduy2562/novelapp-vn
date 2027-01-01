ALTER TABLE character ADD COLUMN dialogue_color_slot INTEGER CHECK (dialogue_color_slot BETWEEN 1 AND 8);
ALTER TABLE character ADD COLUMN dialogue_color_hue INTEGER CHECK (dialogue_color_hue BETWEEN 0 AND 359);
ALTER TABLE character ADD COLUMN dialogue_color_light TEXT;
ALTER TABLE character ADD COLUMN dialogue_color_dark TEXT;
