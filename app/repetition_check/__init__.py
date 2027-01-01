"""Đơn vị phát hiện lặp qua nhiều chương và đo bảng chapter_stat (GĐ5 5.2)."""

from app.repetition_check.chapter_stat import (
    get_chapter_stat,
    record_chapter_stat,
)
from app.repetition_check.checker import (
    BS_03_SIMILE_REPEAT,
    CAM_005_CROSS_CHAPTER,
    SOUND_EFFECT_REPEAT,
    check_chapter_repetition,
    get_overused_items,
)
from app.repetition_check.counters import (
    LENS_GROUPS,
    SIMILE_MOTIFS,
    aggregate_lens_counts,
    aggregate_repeated_phrases,
    aggregate_simile_images,
    count_lens_mentions,
    count_repeated_phrases,
    count_simile_images,
    extract_simile_occurrences,
)

__all__ = [
    "LENS_GROUPS",
    "SIMILE_MOTIFS",
    "CAM_005_CROSS_CHAPTER",
    "SOUND_EFFECT_REPEAT",
    "BS_03_SIMILE_REPEAT",
    "count_repeated_phrases",
    "extract_simile_occurrences",
    "count_simile_images",
    "count_lens_mentions",
    "aggregate_repeated_phrases",
    "aggregate_simile_images",
    "aggregate_lens_counts",
    "get_chapter_stat",
    "record_chapter_stat",
    "check_chapter_repetition",
    "get_overused_items",
]
