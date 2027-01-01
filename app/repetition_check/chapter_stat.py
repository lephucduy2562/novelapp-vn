"""Đo và lưu bảng chapter_stat theo từng phiên bản chương."""

from __future__ import annotations

import json
import sqlite3
from typing import Any
import unicodedata

from app.repetition_check.counters import (
    count_lens_mentions,
    count_repeated_phrases,
    count_simile_images,
)
from app.style_check.checker import check_text, count_words
from app.world.chapter_context import get_chapter_context
from app.world.setting_profile import get_setting_profile

_CHAPTER_STAT_COLUMNS = (
    "id, chapter_id, chapter_version_id, word_count, "
    "block_per_1000, observe_per_1000, "
    "repeated_phrases_json, simile_images_json, lens_counts_json"
)


def _validate_chapter_version_id(chapter_version_id: Any) -> int:
    if isinstance(chapter_version_id, bool) or not isinstance(chapter_version_id, int):
        raise ValueError(f"Mã phiên bản chương không hợp lệ: '{chapter_version_id}'.")
    return int(chapter_version_id)


def _row_to_stat_dict(row: sqlite3.Row | tuple[Any, ...], columns: list[str] | None = None) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        assert columns is not None
        data = dict(zip(columns, row))
    return {
        "id": int(data["id"]),
        "chapter_id": int(data["chapter_id"]),
        "chapter_version_id": int(data["chapter_version_id"]),
        "word_count": int(data["word_count"]),
        "block_per_1000": float(data["block_per_1000"]),
        "observe_per_1000": float(data["observe_per_1000"]),
        "repeated_phrases_json": json.loads(data["repeated_phrases_json"] or "{}"),
        "simile_images_json": json.loads(data["simile_images_json"] or "{}"),
        "lens_counts_json": json.loads(data["lens_counts_json"] or "{}"),
    }


def get_chapter_stat(
    connection: sqlite3.Connection,
    chapter_version_id: int,
) -> dict[str, Any] | None:
    """Đọc hàng chapter_stat của một phiên bản chương; chưa đo thì trả None."""
    ver_id = _validate_chapter_version_id(chapter_version_id)
    cur = connection.execute(
        f"SELECT {_CHAPTER_STAT_COLUMNS} FROM chapter_stat WHERE chapter_version_id = ?",
        (ver_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    col_names = [col[0] for col in cur.description]
    return _row_to_stat_dict(row, col_names)


def record_chapter_stat(
    connection: sqlite3.Connection,
    chapter_version_id: int,
    *,
    block_per_1000: float | None = None,
    observe_per_1000: float | None = None,
) -> dict[str, Any]:
    """Đo một phiên bản chương và ghi (hoặc thay) hàng trong bảng chapter_stat."""
    ver_id = _validate_chapter_version_id(chapter_version_id)
    row = connection.execute(
        "SELECT cv.id, cv.chapter_id, cv.content, c.book_id "
        "FROM chapter_version cv "
        "JOIN chapter c ON c.id = cv.chapter_id "
        "WHERE cv.id = ?",
        (ver_id,),
    ).fetchone()
    if row is None:
        from app.api import _tag_error

        raise _tag_error(
            ValueError(f"Không tìm thấy phiên bản chương có id={ver_id}."),
            "er_not_found",
            {"thing_key": "er_thing_version"},
        )

    chapter_id = int(row[1])
    content = str(row[2] or "")
    book_id = int(row[3])

    nfc = unicodedata.normalize("NFC", content)
    word_count = count_words(nfc)

    if block_per_1000 is None or observe_per_1000 is None:
        from app.preset import get_effective_preset, get_style_check_options

        setting_profile = get_setting_profile(connection, book_id)
        chapter_ctx = get_chapter_context(connection, chapter_id)
        story_layer = str(chapter_ctx.get("story_layer") or "main")
        eff_preset = get_effective_preset(connection, book_id)
        target_words = int(eff_preset.get("chapter_length_words", 3000))
        style_report = check_text(
            content,
            setting_profile=setting_profile,
            story_layer=story_layer,
            target_words=target_words,
            **get_style_check_options(eff_preset),
        )
        if block_per_1000 is None:
            block_per_1000 = style_report.block_per_1000
        if observe_per_1000 is None:
            observe_per_1000 = style_report.observe_per_1000

    repeated_phrases = count_repeated_phrases(content)
    simile_images = count_simile_images(content)
    lens_counts = count_lens_mentions(content)

    repeated_json = json.dumps(repeated_phrases, ensure_ascii=False, sort_keys=True)
    simile_json = json.dumps(simile_images, ensure_ascii=False, sort_keys=True)
    lens_json = json.dumps(lens_counts, ensure_ascii=False, sort_keys=True)

    in_tx = connection.in_transaction
    try:
        connection.execute(
            "INSERT INTO chapter_stat ("
            "chapter_id, chapter_version_id, word_count, "
            "block_per_1000, observe_per_1000, "
            "repeated_phrases_json, simile_images_json, lens_counts_json"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chapter_version_id) DO UPDATE SET "
            "chapter_id = excluded.chapter_id, "
            "word_count = excluded.word_count, "
            "block_per_1000 = excluded.block_per_1000, "
            "observe_per_1000 = excluded.observe_per_1000, "
            "repeated_phrases_json = excluded.repeated_phrases_json, "
            "simile_images_json = excluded.simile_images_json, "
            "lens_counts_json = excluded.lens_counts_json",
            (
                chapter_id,
                ver_id,
                word_count,
                float(block_per_1000),
                float(observe_per_1000),
                repeated_json,
                simile_json,
                lens_json,
            ),
        )
        if not in_tx:
            connection.commit()
    except Exception:
        if not in_tx and connection.in_transaction:
            connection.rollback()
        raise

    stat = get_chapter_stat(connection, ver_id)
    assert stat is not None
    return stat
