"""Quản lý nợ truyện / phục bút (foreshadow), cổng, luật nuôi, trần và cảnh báo."""

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book
from app.world import author_edit
from app.world.timeline import get_latest_chapter_id

VALID_FORESHADOW_STATUSES: frozenset[str] = frozenset(
    {
        "open",
        "partially",
        "resolved",
        "dropped",
    }
)

VALID_FORESHADOW_KINDS: frozenset[str] = frozenset(
    {
        "setup",
        "question",
        "consequence",
    }
)

VALID_FORESHADOW_WEIGHTS: frozenset[str] = frozenset(
    {
        "major",
        "minor",
    }
)

VALID_FORESHADOW_SOURCES: frozenset[str] = frozenset(
    {
        "author",
        "ai",
    }
)

_ALLOWED_FORESHADOW_KEYS: frozenset[str] = frozenset(
    {
        "content",
        "status",
        "planted_chapter_number",
        "resolved_chapter_number",
        "kind",
        "label",
        "weight",
        "holder_character_id",
        "payoff_plan",
        "key_terms",
        "earliest_chapter_number",
        "after_plot_unit_id",
        "due_by_chapter_number",
        "remind_every",
        "long_running",
        "nurture_min_plants",
        "nurture_min_chapters",
        "story_fact_id",
    }
)

_FORESHADOW_COLUMNS = (
    "id, book_id, content, status, planted_chapter_number, "
    "resolved_chapter_number, kind, label, weight, holder_character_id, "
    "payoff_plan, key_terms, earliest_chapter_number, after_plot_unit_id, "
    "due_by_chapter_number, remind_every, long_running, nurture_min_plants, "
    "nurture_min_chapters, story_fact_id, source, deleted"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        columns = [col[0] for col in cursor.description]
        data = dict(zip(columns, row))
    raw_terms = data.get("key_terms", "[]")
    if isinstance(raw_terms, str):
        try:
            parsed = json.loads(raw_terms)
            data["key_terms"] = parsed if isinstance(parsed, list) else []
        except (json.JSONDecodeError, TypeError):
            data["key_terms"] = []
    data["long_running"] = int(data.get("long_running") or 0)
    return data


def _display_foreshadow_label(foreshadow: dict[str, Any]) -> str:
    label = str(foreshadow.get("label") or "").strip()
    if label:
        return label
    content = str(foreshadow.get("content") or "").strip()
    if len(content) <= 60:
        return content
    return f"{content[:60]}…"


def _get_latest_chapter_number(
    connection: sqlite3.Connection,
    book_id: int,
) -> int | None:
    latest_id = get_latest_chapter_id(connection, book_id)
    if latest_id is None:
        return None
    row = connection.execute(
        "SELECT number FROM chapter WHERE id = ?",
        (latest_id,),
    ).fetchone()
    if row is None:
        return None
    return int(row[0])


def _get_foreshadow(
    connection: sqlite3.Connection,
    foreshadow_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {_FORESHADOW_COLUMNS} FROM foreshadow WHERE id = ?",
        (foreshadow_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def _validate_content(content: Any) -> str:
    if not isinstance(content, str):
        raise _tag_error(ValueError("Nội dung phục bút không được để trống."), "mn_content_empty")
    normalized = _to_nfc(content).strip()
    if not normalized:
        raise _tag_error(ValueError("Nội dung phục bút không được để trống."), "mn_content_empty")
    if len(normalized) > 2000:
        raise _tag_error(ValueError("Nội dung phục bút tối đa 2000 ký tự."), "mn_content_long")
    return normalized


def _validate_status(status: Any) -> str:
    if not isinstance(status, str) or status not in VALID_FORESHADOW_STATUSES:
        raise ValueError(f"Trạng thái không hợp lệ: '{status}'.")
    return status


def _validate_kind(kind: Any) -> str:
    if not isinstance(kind, str) or kind not in VALID_FORESHADOW_KINDS:
        raise ValueError(
            "Loại nợ truyện phải là 'setup', 'question' hoặc 'consequence'."
        )
    return kind


def _validate_weight(weight: Any) -> str:
    if not isinstance(weight, str) or weight not in VALID_FORESHADOW_WEIGHTS:
        raise ValueError("Mức nợ truyện phải là 'major' hoặc 'minor'.")
    return weight


def _validate_label(label: Any) -> str:
    if not isinstance(label, str):
        raise _tag_error(
            ValueError("Tên gọi của nợ truyện phải là chuỗi, tối đa 200 ký tự."),
            "mn_label_long",
        )
    normalized = _to_nfc(label).strip()
    if len(normalized) > 200:
        raise _tag_error(
            ValueError("Tên gọi của nợ truyện phải là chuỗi, tối đa 200 ký tự."),
            "mn_label_long",
        )
    return normalized


def _validate_payoff_plan(payoff_plan: Any) -> str:
    if not isinstance(payoff_plan, str):
        raise _tag_error(
            ValueError("Lời giải dự kiến phải là chuỗi, tối đa 2000 ký tự."),
            "mn_solution_long",
        )
    normalized = _to_nfc(payoff_plan).strip()
    if len(normalized) > 2000:
        raise _tag_error(
            ValueError("Lời giải dự kiến phải là chuỗi, tối đa 2000 ký tự."),
            "mn_solution_long",
        )
    return normalized


def _validate_key_terms(key_terms: Any) -> list[str]:
    err_msg = (
        "Từ khóa lộ lời giải phải là danh sách chuỗi khác rỗng "
        "(tối đa 20 từ, mỗi từ tối đa 50 ký tự)."
    )
    if not isinstance(key_terms, list) or len(key_terms) > 20:
        raise _tag_error(ValueError(err_msg), "mn_keywords_invalid")
    result: list[str] = []
    seen: set[str] = set()
    for item in key_terms:
        if not isinstance(item, str):
            raise ValueError(err_msg)
        norm = _to_nfc(item).strip()
        if not norm or len(norm) > 50:
            raise ValueError(err_msg)
        folded = norm.casefold()
        if folded not in seen:
            seen.add(folded)
            result.append(norm)
    return result


def _validate_planted_chapter_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError(f"Chương gieo không hợp lệ: '{value}'."),
            "mn_num_invalid",
            {"field": "Chương gieo"},
        )
    return value


def _validate_resolved_chapter_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError(f"Chương giải không hợp lệ: '{value}'."),
            "mn_num_invalid",
            {"field": "Chương giải"},
        )
    return value


def _validate_gate_chapter_number(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError("Số chương phải là số nguyên từ 1 trở lên hoặc để trống."),
            "mn_num_invalid",
            {"field": "Số chương"},
        )
    return value


def _validate_positive_int_or_none(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError("Số phải là số nguyên từ 1 trở lên hoặc để trống."),
            "mn_num_invalid",
            {"field": "Số này"},
        )
    return value


def _validate_long_running(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int) and value in (0, 1):
        return value
    raise ValueError("Cờ chạy qua nhiều hồi phải là true hoặc false.")


def _validate_holder_character_id(
    connection: sqlite3.Connection,
    book_id: int,
    value: Any,
) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError(f"Không tìm thấy nhân vật có id={value} trong sách này."),
            "er_stale_page",
        )
    row = connection.execute(
        "SELECT book_id, deleted FROM character WHERE id = ?",
        (value,),
    ).fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise _tag_error(
            ValueError(f"Không tìm thấy nhân vật có id={value} trong sách này."),
            "er_stale_page",
        )
    return value


def _validate_after_plot_unit_id(
    connection: sqlite3.Connection,
    book_id: int,
    value: Any,
) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(
            'Mốc "không giải trước khi mở hồi" phải là một hồi của sách này.'
        )
    row = connection.execute(
        "SELECT book_id, level FROM plot_unit WHERE id = ?",
        (value,),
    ).fetchone()
    if row is None or int(row[0]) != book_id or row[1] != "act":
        raise ValueError(
            'Mốc "không giải trước khi mở hồi" phải là một hồi của sách này.'
        )
    return value


def _validate_story_fact_id(
    connection: sqlite3.Connection,
    book_id: int,
    value: Any,
) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _tag_error(
            ValueError(f"Không tìm thấy sự thật có id={value} trong sách này."),
            "er_stale_page",
        )
    row = connection.execute(
        "SELECT book_id, deleted FROM story_fact WHERE id = ?",
        (value,),
    ).fetchone()
    if row is None or int(row[0]) != book_id or int(row[1]) != 0:
        raise _tag_error(
            ValueError(f"Không tìm thấy sự thật có id={value} trong sách này."),
            "er_stale_page",
        )
    return value


def list_foreshadows(
    connection: sqlite3.Connection,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách phục bút / nợ truyện của sách.

    Mặc định chỉ trả các mục chưa xóa (deleted = 0) theo id tăng dần.
    Khi include_deleted=True, trả mục chưa xóa trước theo id, rồi mục đã xóa theo id.
    """
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if include_deleted:
        cur = connection.execute(
            f"SELECT {_FORESHADOW_COLUMNS} "
            "FROM foreshadow WHERE book_id = ? "
            "ORDER BY deleted ASC, id ASC",
            (book_id,),
        )
    else:
        cur = connection.execute(
            f"SELECT {_FORESHADOW_COLUMNS} "
            "FROM foreshadow WHERE book_id = ? AND deleted = 0 "
            "ORDER BY id ASC",
            (book_id,),
        )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_foreshadow(
    connection: sqlite3.Connection,
    book_id: int,
    foreshadow: dict[str, Any],
    *,
    _commit: bool = True,
) -> dict[str, Any]:
    """Tạo một mục nợ truyện / phục bút mới cho cuốn sách (nguồn 'author')."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if not isinstance(foreshadow, dict):
        raise ValueError("Dữ liệu phục bút không hợp lệ.")

    for key in foreshadow:
        if key not in _ALLOWED_FORESHADOW_KEYS:
            raise ValueError(f"Trường không hợp lệ trong phục bút: '{key}'.")

    if "content" not in foreshadow:
        raise _tag_error(ValueError("Nội dung phục bút không được để trống."), "mn_content_empty")
    norm_content = _validate_content(foreshadow["content"])

    status = _validate_status(foreshadow.get("status", "open"))
    planted_chap = _validate_planted_chapter_number(
        foreshadow.get("planted_chapter_number")
    )
    resolved_chap = _validate_resolved_chapter_number(
        foreshadow.get("resolved_chapter_number")
    )
    if planted_chap is not None and resolved_chap is not None:
        if resolved_chap < planted_chap:
            raise _tag_error(
                ValueError("Chương giải phải từ chương gieo trở về sau."),
                "mn_ch_order",
            )

    kind = _validate_kind(foreshadow.get("kind", "setup"))
    label = _validate_label(foreshadow.get("label", ""))
    weight = _validate_weight(foreshadow.get("weight", "minor"))
    holder_id = _validate_holder_character_id(
        connection, book_id, foreshadow.get("holder_character_id")
    )
    payoff_plan = _validate_payoff_plan(foreshadow.get("payoff_plan", ""))
    key_terms = _validate_key_terms(foreshadow.get("key_terms", []))
    earliest_chap = _validate_gate_chapter_number(
        foreshadow.get("earliest_chapter_number")
    )
    after_unit_id = _validate_after_plot_unit_id(
        connection, book_id, foreshadow.get("after_plot_unit_id")
    )
    due_by_chap = _validate_gate_chapter_number(
        foreshadow.get("due_by_chapter_number")
    )
    remind_every = _validate_positive_int_or_none(
        foreshadow.get("remind_every")
    )
    long_running = _validate_long_running(foreshadow.get("long_running", 0))
    nurture_min_plants = _validate_positive_int_or_none(
        foreshadow.get("nurture_min_plants")
    )
    nurture_min_chapters = _validate_positive_int_or_none(
        foreshadow.get("nurture_min_chapters")
    )
    story_fact_id = _validate_story_fact_id(
        connection, book_id, foreshadow.get("story_fact_id")
    )

    cur = connection.execute(
        "INSERT INTO foreshadow ("
        "book_id, content, status, planted_chapter_number, "
        "resolved_chapter_number, kind, label, weight, holder_character_id, "
        "payoff_plan, key_terms, earliest_chapter_number, after_plot_unit_id, "
        "due_by_chapter_number, remind_every, long_running, nurture_min_plants, "
        "nurture_min_chapters, story_fact_id, source, deleted"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'author', 0)",
        (
            book_id,
            norm_content,
            status,
            planted_chap,
            resolved_chap,
            kind,
            label,
            weight,
            holder_id,
            payoff_plan,
            json.dumps(key_terms, ensure_ascii=False),
            earliest_chap,
            after_unit_id,
            due_by_chap,
            remind_every,
            long_running,
            nurture_min_plants,
            nurture_min_chapters,
            story_fact_id,
        ),
    )
    foreshadow_id = int(cur.lastrowid)
    if _commit:
        connection.commit()

    created = _get_foreshadow(connection, foreshadow_id)
    assert created is not None
    return created


def update_foreshadow(
    connection: sqlite3.Connection,
    foreshadow_id: int,
    foreshadow: dict[str, Any],
) -> dict[str, Any]:
    """Cập nhật thông tin một nợ truyện / phục bút (chỉ sửa các khóa có trong dict)."""
    existing = _get_foreshadow(connection, foreshadow_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    if not isinstance(foreshadow, dict):
        raise ValueError("Dữ liệu phục bút không hợp lệ.")

    for key in foreshadow:
        if key not in _ALLOWED_FORESHADOW_KEYS:
            raise ValueError(f"Trường không hợp lệ trong phục bút: '{key}'.")

    if not foreshadow:
        return existing

    book_id = int(existing["book_id"])
    updates: dict[str, Any] = {}

    if "content" in foreshadow:
        updates["content"] = _validate_content(foreshadow["content"])

    if "planted_chapter_number" in foreshadow:
        effective_planted = _validate_planted_chapter_number(
            foreshadow["planted_chapter_number"]
        )
        updates["planted_chapter_number"] = effective_planted
    else:
        effective_planted = existing["planted_chapter_number"]

    if "resolved_chapter_number" in foreshadow:
        effective_resolved = _validate_resolved_chapter_number(
            foreshadow["resolved_chapter_number"]
        )
        updates["resolved_chapter_number"] = effective_resolved
    else:
        effective_resolved = existing["resolved_chapter_number"]

    if "status" in foreshadow:
        new_status = _validate_status(foreshadow["status"])
        old_status = existing["status"]
        updates["status"] = new_status
        if new_status != old_status:
            if new_status == "resolved":
                if (
                    "resolved_chapter_number" not in foreshadow
                    and existing["resolved_chapter_number"] is None
                ):
                    latest_num = _get_latest_chapter_number(connection, book_id)
                    if latest_num is not None:
                        updates["resolved_chapter_number"] = latest_num
                        effective_resolved = latest_num
            elif old_status == "resolved" and new_status in (
                "open",
                "partially",
            ):
                if "resolved_chapter_number" not in foreshadow:
                    updates["resolved_chapter_number"] = None
                    effective_resolved = None

    if effective_planted is not None and effective_resolved is not None:
        if effective_resolved < effective_planted:
            raise _tag_error(
                ValueError("Chương giải phải từ chương gieo trở về sau."),
                "mn_ch_order",
            )

    if "kind" in foreshadow:
        updates["kind"] = _validate_kind(foreshadow["kind"])

    if "label" in foreshadow:
        updates["label"] = _validate_label(foreshadow["label"])

    if "weight" in foreshadow:
        updates["weight"] = _validate_weight(foreshadow["weight"])

    if "holder_character_id" in foreshadow:
        updates["holder_character_id"] = _validate_holder_character_id(
            connection, book_id, foreshadow["holder_character_id"]
        )

    if "payoff_plan" in foreshadow:
        updates["payoff_plan"] = _validate_payoff_plan(
            foreshadow["payoff_plan"]
        )

    if "key_terms" in foreshadow:
        updates["key_terms"] = json.dumps(
            _validate_key_terms(foreshadow["key_terms"]),
            ensure_ascii=False,
        )

    if "earliest_chapter_number" in foreshadow:
        updates["earliest_chapter_number"] = _validate_gate_chapter_number(
            foreshadow["earliest_chapter_number"]
        )

    if "after_plot_unit_id" in foreshadow:
        updates["after_plot_unit_id"] = _validate_after_plot_unit_id(
            connection, book_id, foreshadow["after_plot_unit_id"]
        )

    if "due_by_chapter_number" in foreshadow:
        updates["due_by_chapter_number"] = _validate_gate_chapter_number(
            foreshadow["due_by_chapter_number"]
        )

    if "remind_every" in foreshadow:
        updates["remind_every"] = _validate_positive_int_or_none(
            foreshadow["remind_every"]
        )

    if "long_running" in foreshadow:
        updates["long_running"] = _validate_long_running(
            foreshadow["long_running"]
        )

    if "nurture_min_plants" in foreshadow:
        updates["nurture_min_plants"] = _validate_positive_int_or_none(
            foreshadow["nurture_min_plants"]
        )

    if "nurture_min_chapters" in foreshadow:
        updates["nurture_min_chapters"] = _validate_positive_int_or_none(
            foreshadow["nurture_min_chapters"]
        )

    if "story_fact_id" in foreshadow:
        updates["story_fact_id"] = _validate_story_fact_id(
            connection, book_id, foreshadow["story_fact_id"]
        )

    set_clauses: list[str] = []
    params: list[Any] = []
    for col, val in updates.items():
        set_clauses.append(f"{col} = ?")
        params.append(val)
    params.append(foreshadow_id)

    connection.execute(
        f"UPDATE foreshadow SET {', '.join(set_clauses)} WHERE id = ?",
        params,
    )
    connection.commit()

    updated = _get_foreshadow(connection, foreshadow_id)
    assert updated is not None
    return updated


def delete_foreshadow(
    connection: sqlite3.Connection,
    foreshadow_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Đưa phục bút vào thùng rác (deleted = 1)."""
    existing = _get_foreshadow(connection, foreshadow_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    if existing["deleted"] == 1:
        return existing

    try:
        connection.execute(
            "UPDATE foreshadow SET deleted = 1 WHERE id = ?",
            (foreshadow_id,),
        )
        after = _get_foreshadow(connection, foreshadow_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "foreshadow",
                foreshadow_id,
                "delete",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_foreshadow(connection, foreshadow_id)
    assert updated is not None
    return updated


def undelete_foreshadow(
    connection: sqlite3.Connection,
    foreshadow_id: int,
    *,
    _manual: bool = False,
) -> dict[str, Any]:
    """Lấy lại phục bút từ thùng rác (deleted = 0)."""
    existing = _get_foreshadow(connection, foreshadow_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    if existing["deleted"] == 0:
        return existing

    try:
        connection.execute(
            "UPDATE foreshadow SET deleted = 0 WHERE id = ?",
            (foreshadow_id,),
        )
        after = _get_foreshadow(connection, foreshadow_id)
        assert after is not None
        if _manual:
            author_edit._record_edit(
                connection,
                int(existing["book_id"]),
                "foreshadow",
                foreshadow_id,
                "restore",
                existing,
                after,
            )
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    updated = _get_foreshadow(connection, foreshadow_id)
    assert updated is not None
    return updated


def _purge_foreshadow_in_tx(
    connection: sqlite3.Connection,
    foreshadow_id: int,
) -> bool:
    """Xóa hẳn một phục bút trong giao dịch hiện có (không kiểm thùng rác, không commit)."""
    existing = _get_foreshadow(connection, foreshadow_id)
    if existing is None:
        return False

    connection.execute(
        "DELETE FROM author_edit WHERE target_table = 'foreshadow' AND target_id = ?",
        (foreshadow_id,),
    )
    connection.execute(
        "DELETE FROM foreshadow WHERE id = ?",
        (foreshadow_id,),
    )
    return True


def purge_foreshadow(
    connection: sqlite3.Connection,
    foreshadow_id: int,
) -> None:
    """Xóa hẳn một phục bút đang nằm trong thùng rác (deleted = 1)."""
    existing = _get_foreshadow(connection, foreshadow_id)
    if existing is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    if existing["deleted"] == 0:
        raise _tag_error(
            ValueError("Chỉ xóa hẳn được phục bút đang ở thùng rác."),
            "er_purge_not_trashed",
            {"thing": "nợ truyện này"},
        )

    try:
        _purge_foreshadow_in_tx(connection, foreshadow_id)
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise


def _resolve_foreshadow_limits(preset: dict[str, Any]) -> dict[str, int]:
    from app.preset import DEFAULT_PRESET

    defaults = dict(DEFAULT_PRESET["foreshadow_limits"])
    raw = preset.get("foreshadow_limits")
    if isinstance(raw, dict):
        for key, default_val in defaults.items():
            val = raw.get(key)
            if not isinstance(val, bool) and isinstance(val, int) and val >= 1:
                defaults[key] = int(val)
            else:
                defaults[key] = int(default_val)
    return defaults


def _first_plant_chapter_number(
    events: list[dict[str, Any]],
    planted_chapter_number: int | None,
) -> int | None:
    plant_nums = [
        int(ev["chapter_number"])
        for ev in events
        if ev["action"] in ("plant", "hint")
    ]
    if plant_nums:
        return min(plant_nums)
    return int(planted_chapter_number) if planted_chapter_number is not None else None


def _last_touch_chapter_number(
    events: list[dict[str, Any]],
    planted_chapter_number: int | None,
) -> int | None:
    touch_nums = [
        int(ev["chapter_number"])
        for ev in events
        if ev["action"] != "drop"
    ]
    if touch_nums:
        return max(touch_nums)
    return int(planted_chapter_number) if planted_chapter_number is not None else None


def _fetch_book_foreshadow_events(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[int, list[dict[str, Any]]]:
    cur = connection.execute(
        "SELECT fe.id, fe.foreshadow_id, fe.chapter_id, fe.action, "
        "fe.quote, fe.source, c.number AS chapter_number "
        "FROM foreshadow_event fe "
        "JOIN foreshadow f ON f.id = fe.foreshadow_id "
        "JOIN chapter c ON c.id = fe.chapter_id "
        "WHERE f.book_id = ? AND f.deleted = 0 AND c.deleted = 0 "
        "ORDER BY c.number ASC, fe.id ASC",
        (book_id,),
    )
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in cur.fetchall():
        item = _row_to_dict(cur, row)
        grouped.setdefault(int(item["foreshadow_id"]), []).append(item)
    return grouped


def record_foreshadow_touches(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> None:
    """Ghi nhận các lần chạm nợ truyện từ nhịp dàn ý đã duyệt của chương (nguồn 'outline')."""
    chap_row = connection.execute(
        "SELECT id, book_id, current_chapter_version_id "
        "FROM chapter WHERE id = ? AND deleted = 0",
        (chapter_id,),
    ).fetchone()
    if chap_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy chương có id={chapter_id}."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    book_id = int(chap_row["book_id"])
    ver_id = chap_row["current_chapter_version_id"]

    plan_row = connection.execute(
        "SELECT outline_json FROM chapter_plan WHERE chapter_id = ?",
        (chapter_id,),
    ).fetchone()
    if plan_row is None or not plan_row["outline_json"]:
        return

    try:
        outline_obj = json.loads(plan_row["outline_json"])
    except (json.JSONDecodeError, TypeError):
        return
    if not isinstance(outline_obj, dict):
        return

    from app.world.foreshadow_event import VALID_PAYOFF_MODES, VALID_PLANT_MODES

    connection.execute(
        "DELETE FROM foreshadow_event WHERE chapter_id = ? AND source = 'outline'",
        (chapter_id,),
    )

    scenes = outline_obj.get("scenes")
    if isinstance(scenes, list):
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            beats = scene.get("beats")
            if not isinstance(beats, list):
                continue
            for beat in beats:
                if not isinstance(beat, dict):
                    continue
                debt_actions = beat.get("debt_actions")
                if not isinstance(debt_actions, list):
                    continue
                for act_item in debt_actions:
                    if not isinstance(act_item, dict):
                        continue
                    raw_debt_id = act_item.get("debt_id")
                    if not isinstance(raw_debt_id, str) or not raw_debt_id.startswith("D-"):
                        continue
                    id_part = raw_debt_id[2:]
                    if not id_part.isdigit():
                        continue
                    fs_id = int(id_part)
                    if fs_id < 1:
                        continue

                    action = act_item.get("action")
                    if action not in ("hint", "mention", "partial", "payoff"):
                        continue

                    fs_row = connection.execute(
                        "SELECT id, book_id, status, deleted FROM foreshadow WHERE id = ?",
                        (fs_id,),
                    ).fetchone()
                    if fs_row is None:
                        continue
                    if int(fs_row["book_id"]) != book_id or int(fs_row["deleted"]) != 0:
                        continue
                    if fs_row["status"] not in ("open", "partially"):
                        continue

                    mode = act_item.get("mode")
                    plant_mode: str | None = None
                    payoff_mode: str | None = None
                    if isinstance(mode, str):
                        if mode in VALID_PLANT_MODES and action in ("hint", "mention"):
                            plant_mode = mode
                        elif mode in VALID_PAYOFF_MODES and action in ("partial", "payoff"):
                            payoff_mode = mode

                    connection.execute(
                        "INSERT INTO foreshadow_event ("
                        "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                        "source, plant_mode, payoff_mode, created_at"
                        ") VALUES (?, ?, ?, ?, '', 'outline', ?, ?, ?)",
                        (
                            fs_id,
                            chapter_id,
                            int(ver_id) if ver_id is not None else None,
                            action,
                            plant_mode,
                            payoff_mode,
                            _now_utc_iso(),
                        ),
                    )

    connection.commit()


def auto_drop_stale_debts(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int,
) -> list[int]:
    """Luật chống phình: tự bỏ nợ phụ nguồn AI không lời giải dự kiến sau khi bỏ quên quá ngưỡng."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )
    if isinstance(chapter_number, bool) or not isinstance(chapter_number, int) or chapter_number < 1:
        raise ValueError("Số chương phải là số nguyên từ 1 trở lên.")

    chap_row = connection.execute(
        "SELECT id, current_chapter_version_id "
        "FROM chapter WHERE book_id = ? AND number = ? AND deleted = 0 "
        "ORDER BY id ASC LIMIT 1",
        (book_id, chapter_number),
    ).fetchone()
    if chap_row is None:
        return []

    drop_chap_id = int(chap_row["id"])
    drop_ver_id = chap_row["current_chapter_version_id"]

    from app.preset import get_effective_preset

    limits = _resolve_foreshadow_limits(get_effective_preset(connection, book_id))
    auto_drop_limit = limits["minor_auto_drop_chapters"]

    debts = list_foreshadows(connection, book_id, include_deleted=False)
    events_by_fs = _fetch_book_foreshadow_events(connection, book_id)

    dropped_ids: list[int] = []
    for fs in debts:
        fs_id = int(fs["id"])
        if fs["weight"] != "minor" or fs["source"] != "ai":
            continue
        if fs["payoff_plan"] != "":
            continue
        if fs["status"] not in ("open", "partially"):
            continue

        # Mã chỉ tự bỏ một mục một lần (kiểm mọi hàng drop nguồn code của nợ này)
        prior_code_drop = connection.execute(
            "SELECT 1 FROM foreshadow_event "
            "WHERE foreshadow_id = ? AND action = 'drop' AND source = 'code' LIMIT 1",
            (fs_id,),
        ).fetchone()
        if prior_code_drop is not None:
            continue

        eff = [
            ev
            for ev in events_by_fs.get(fs_id, [])
            if int(ev["chapter_number"]) < chapter_number + 1
        ]
        anchor = _last_touch_chapter_number(eff, fs["planted_chapter_number"])
        if anchor is None:
            continue

        rest = chapter_number - int(anchor)
        if rest >= auto_drop_limit:
            connection.execute(
                "UPDATE foreshadow SET status = 'dropped' WHERE id = ?",
                (fs_id,),
            )
            connection.execute(
                "INSERT INTO foreshadow_event ("
                "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
                "source, plant_mode, payoff_mode, created_at"
                ") VALUES (?, ?, ?, 'drop', '', 'code', NULL, NULL, ?)",
                (
                    fs_id,
                    drop_chap_id,
                    int(drop_ver_id) if drop_ver_id is not None else None,
                    _now_utc_iso(),
                ),
            )
            dropped_ids.append(fs_id)

    connection.commit()
    return dropped_ids


def get_foreshadow_health(
    connection: sqlite3.Connection,
    book_id: int,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Tính cổng bốn ô, luật nuôi, cờ nhắc và cảnh báo nợ truyện của sách."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    if chapter_number is not None:
        if (
            isinstance(chapter_number, bool)
            or not isinstance(chapter_number, int)
            or chapter_number < 1
        ):
            raise ValueError("Số chương phải là số nguyên từ 1 trở lên.")
        target_chapter = int(chapter_number)
    else:
        latest_num = _get_latest_chapter_number(connection, book_id)
        target_chapter = (latest_num + 1) if latest_num is not None else 1

    from app.preset import get_effective_preset
    from app.world.plot_unit import list_plot_units

    limits = _resolve_foreshadow_limits(get_effective_preset(connection, book_id))
    plot_units = list_plot_units(connection, book_id)
    unit_by_id = {int(u["id"]): u for u in plot_units}

    chap_cur = connection.execute(
        "SELECT number, plot_unit_id FROM chapter "
        "WHERE book_id = ? AND deleted = 0 ORDER BY id ASC",
        (book_id,),
    )
    act_by_chap_num: dict[int, int | None] = {}
    max_chap_by_act: dict[int, int] = {}
    for row in chap_cur.fetchall():
        c_num = int(row["number"])
        p_id = int(row["plot_unit_id"]) if row["plot_unit_id"] is not None else None
        act_by_chap_num[c_num] = p_id
        if p_id is not None:
            prev_max = max_chap_by_act.get(p_id)
            if prev_max is None or c_num > prev_max:
                max_chap_by_act[p_id] = c_num

    debts = list_foreshadows(connection, book_id, include_deleted=False)
    events_by_fs = _fetch_book_foreshadow_events(connection, book_id)

    items: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    auto_dropped: list[dict[str, Any]] = []
    major_open = 0
    long_running_open = 0

    for fs in debts:
        fs_id = int(fs["id"])
        status = fs["status"]
        display_lbl = _display_foreshadow_label(fs)

        if status in ("open", "partially"):
            eff = [
                ev
                for ev in events_by_fs.get(fs_id, [])
                if int(ev["chapter_number"]) < target_chapter
            ]
            first_plant = _first_plant_chapter_number(
                eff, fs["planted_chapter_number"]
            )
            last_touch = _last_touch_chapter_number(
                eff, fs["planted_chapter_number"]
            )

            counted_plants = [
                ev
                for ev in eff
                if ev["action"] in ("plant", "hint")
                and str(ev.get("quote") or "") != ""
            ]
            plants = len(counted_plants)

            weight = fs["weight"]
            min_plants = (
                int(fs["nurture_min_plants"])
                if fs["nurture_min_plants"] is not None
                else limits[f"nurture_min_plants_{weight}"]
            )
            min_chapters = (
                int(fs["nurture_min_chapters"])
                if fs["nurture_min_chapters"] is not None
                else limits[f"nurture_min_chapters_{weight}"]
            )
            chapters_since_first = (
                target_chapter - int(counted_plants[0]["chapter_number"])
                if counted_plants
                else None
            )
            nurtured = (
                plants >= min_plants
                and chapters_since_first is not None
                and chapters_since_first >= min_chapters
            )

            earliest = fs["earliest_chapter_number"]
            after_id = fs["after_plot_unit_id"]
            after_unit = unit_by_id.get(int(after_id)) if after_id is not None else None
            after_planned = (
                after_unit is not None and after_unit.get("status") == "planned"
            )
            due_by = fs["due_by_chapter_number"]

            if (
                (earliest is not None and target_chapter < int(earliest))
                or after_planned
                or not nurtured
            ):
                cell = "locked"
            elif due_by is not None and (int(due_by) - target_chapter) <= 5:
                cell = "due"
            else:
                cell = "eligible"

            remind = (
                int(fs["remind_every"])
                if fs["remind_every"] is not None
                else limits[f"remind_every_{weight}"]
            )
            if last_touch is None:
                rest_chapters: int | None = None
                stale = False
            else:
                rest_chapters = target_chapter - int(last_touch) - 1
                stale = rest_chapters >= remind

            act_id = (
                act_by_chap_num.get(int(first_plant))
                if first_plant is not None
                else None
            )
            long_running = int(fs["long_running"])

            items.append(
                {
                    "foreshadow_id": fs_id,
                    "label": display_lbl,
                    "weight": weight,
                    "long_running": long_running,
                    "cell": cell,
                    "stale": stale,
                    "rest_chapters": rest_chapters,
                    "plants": plants,
                    "min_plants": min_plants,
                    "chapters_since_first_plant": chapters_since_first,
                    "min_chapters": min_chapters,
                    "first_plant_chapter_number": first_plant,
                    "last_touch_chapter_number": last_touch,
                    "act_id": act_id,
                }
            )

            if long_running == 1:
                long_running_open += 1
            elif weight == "major":
                major_open += 1

            if due_by is not None and target_chapter > int(due_by):
                warnings.append(
                    {
                        "code": "debt_overdue",
                        "message": (
                            f'Nợ truyện "{display_lbl}" đã quá hạn '
                            f"(nên giải trước chương {int(due_by)})."
                        ),
                    }
                )
            if stale:
                warnings.append(
                    {
                        "code": "debt_stale",
                        "message": (
                            f'Nợ truyện "{display_lbl}" đã {rest_chapters} chương '
                            f"chưa được nhắc (nên nhắc mỗi {remind} chương)."
                        ),
                    }
                )
            if (
                weight == "major"
                and due_by is not None
                and first_plant is not None
                and (int(due_by) - int(first_plant)) < 5
            ):
                warnings.append(
                    {
                        "code": "debt_planted_late",
                        "message": (
                            f'Nợ truyện chính "{display_lbl}" gieo ở chương {int(first_plant)} '
                            f"mà hạn là chương {int(due_by)} — dưới 5 chương, người đọc khó kịp nhớ."
                        ),
                    }
                )

        elif status == "dropped":
            drop_evs = [
                ev
                for ev in events_by_fs.get(fs_id, [])
                if ev["action"] == "drop" and ev["source"] == "code"
            ]
            if drop_evs:
                auto_dropped.append(
                    {
                        "foreshadow_id": fs_id,
                        "label": display_lbl,
                        "chapter_number": int(drop_evs[-1]["chapter_number"]),
                    }
                )

    acts_by_arc: dict[int, list[int]] = {}
    for unit in plot_units:
        if unit["level"] == "act" and unit.get("parent_id") is not None:
            acts_by_arc.setdefault(int(unit["parent_id"]), []).append(
                int(unit["id"])
            )

    for unit in plot_units:
        if unit["level"] != "arc" or unit.get("status") != "closed":
            continue
        arc_id = int(unit["id"])
        act_maxes = [
            max_chap_by_act[aid]
            for aid in acts_by_arc.get(arc_id, [])
            if aid in max_chap_by_act
        ]
        if not act_maxes:
            continue
        arc_max_chap = max(act_maxes)
        open_in_arc = [
            it
            for it in items
            if it["weight"] == "major"
            and it["first_plant_chapter_number"] is not None
            and int(it["first_plant_chapter_number"]) <= arc_max_chap
        ]
        if open_in_arc:
            names_str = ", ".join(it["label"] for it in open_in_arc)
            warnings.append(
                {
                    "code": "debt_open_at_arc_close",
                    "message": (
                        f'{unit["display_title"]} đã đóng nhưng còn {len(open_in_arc)} '
                        f"mạch ngầm chính chưa giải: {names_str}."
                    ),
                    "plot_unit_id": arc_id,
                    "foreshadow_ids": [int(it["foreshadow_id"]) for it in open_in_arc],
                }
            )

    return {
        "chapter_number": target_chapter,
        "items": items,
        "major_open": major_open,
        "long_running_open": long_running_open,
        "warnings": warnings,
        "auto_dropped": auto_dropped,
    }


def get_act_debt_progress(
    connection: sqlite3.Connection,
    plot_unit_id: int,
) -> dict[str, int]:
    """Đếm số nợ truyện chính (không chạy dài) thuộc một hồi và số đã giải."""
    unit_row = connection.execute(
        "SELECT id, book_id, level FROM plot_unit WHERE id = ?",
        (plot_unit_id,),
    ).fetchone()
    if unit_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy đơn vị truyện có id={plot_unit_id}."),
            "er_not_found",
            {"thing_key": "er_thing_unit"},
        )
    if unit_row["level"] != "act":
        raise ValueError("Tiến độ mạch ngầm chỉ tính cho hồi.")

    book_id = int(unit_row["book_id"])
    chap_rows = connection.execute(
        "SELECT number FROM chapter "
        "WHERE book_id = ? AND plot_unit_id = ? AND deleted = 0",
        (book_id, plot_unit_id),
    ).fetchall()
    act_chapter_numbers = {int(r["number"]) for r in chap_rows}
    if not act_chapter_numbers:
        return {"major_total": 0, "major_resolved": 0}

    debts = list_foreshadows(connection, book_id, include_deleted=False)
    events_by_fs = _fetch_book_foreshadow_events(connection, book_id)

    major_total = 0
    major_resolved = 0
    for fs in debts:
        if fs["weight"] != "major" or int(fs["long_running"]) != 0:
            continue
        if fs["status"] == "dropped":
            continue
        first_plant = _first_plant_chapter_number(
            events_by_fs.get(int(fs["id"]), []),
            fs["planted_chapter_number"],
        )
        if first_plant is not None and int(first_plant) in act_chapter_numbers:
            major_total += 1
            if fs["status"] == "resolved":
                major_resolved += 1

    return {"major_total": major_total, "major_resolved": major_resolved}


def check_debt_cap(
    connection: sqlite3.Connection,
    book_id: int,
    proposals: Any,
) -> list[dict[str, str]]:
    """Kiểm trần mạch ngầm chính và chạy dài cho đề xuất new_debts của dàn ý."""
    if not isinstance(proposals, dict):
        return []
    new_debts = proposals.get("new_debts")
    if not isinstance(new_debts, list) or not new_debts:
        return []

    health = get_foreshadow_health(connection, book_id)

    from app.preset import get_effective_preset

    limits = _resolve_foreshadow_limits(get_effective_preset(connection, book_id))
    major_open = int(health["major_open"])
    long_running_open = int(health["long_running_open"])
    major_cap = limits["major_open_cap"]
    long_cap = limits["long_running_cap"]

    held_major: list[str] = []
    held_long: list[str] = []
    major_idx = 0
    long_idx = 0

    for item in new_debts:
        if not isinstance(item, dict):
            continue
        raw_lbl = item.get("label")
        raw_cnt = item.get("content")
        if isinstance(raw_lbl, str) and raw_lbl.strip():
            name = _to_nfc(raw_lbl).strip()
        elif isinstance(raw_cnt, str) and raw_cnt.strip():
            name = _to_nfc(raw_cnt).strip()
        else:
            name = "(không tên)"

        if item.get("long_running") is True:
            long_idx += 1
            if long_running_open + long_idx > long_cap:
                held_long.append(name)
        elif item.get("weight") == "major":
            major_idx += 1
            if major_open + major_idx > major_cap:
                held_major.append(name)

    warnings: list[dict[str, str]] = []
    if held_major:
        warnings.append(
            {
                "code": "debt_cap",
                "message": (
                    f"Hồi này đã đủ {major_cap} mạch ngầm chính; "
                    f"đề xuất nợ chính mới bị giữ lại: {', '.join(held_major)}. "
                    "Tác giả vẫn tự thêm được ở mục Phục bút."
                ),
            }
        )
    if held_long:
        warnings.append(
            {
                "code": "debt_cap",
                "message": (
                    f"Truyện đã có {long_cap} mạch ngầm chạy qua nhiều hồi; "
                    f"đề xuất mới bị giữ lại: {', '.join(held_long)}."
                ),
            }
        )
    return warnings


def _normalize_foreshadow_label_nfc(text: str) -> str:
    """Chuẩn hóa nhãn phục bút: NFC + thường + gộp khoảng trắng, giữ nguyên dấu thanh."""
    nfc = _to_nfc(text).casefold()
    cleaned = "".join(
        " " if unicodedata.category(ch).startswith("P") else ch
        for ch in nfc
    )
    return " ".join(cleaned.split())


def find_duplicate_open_foreshadows(
    connection: sqlite3.Connection,
    book_id: int,
) -> list[dict[str, Any]]:
    """Tìm các phục bút đang mở có nhãn trùng nhau (sau NFC, không phân biệt hoa thường, giữ dấu thanh)."""
    open_rows = [
        fs
        for fs in list_foreshadows(connection, book_id, include_deleted=False)
        if str(fs.get("status") or "") in ("open", "partially")
    ]
    open_rows.sort(key=lambda item: int(item["id"]))

    first_by_norm: dict[str, tuple[int, str]] = {}
    duplicates: list[dict[str, Any]] = []
    for fs in open_rows:
        fs_id = int(fs["id"])
        raw_label = _display_foreshadow_label(fs)
        norm_label = _normalize_foreshadow_label_nfc(raw_label)
        if not norm_label:
            continue
        existing = first_by_norm.get(norm_label)
        if existing is None:
            first_by_norm[norm_label] = (fs_id, raw_label)
            continue
        first_id, first_label = existing
        duplicates.append(
            {
                "foreshadow_id": fs_id,
                "existing_foreshadow_id": first_id,
                "label": raw_label,
                "existing_label": first_label,
                "message": (
                    f'Phục bút D-{fs_id} "{raw_label}" có nhãn trùng mục đang mở '
                    f'D-{first_id} "{first_label}".'
                ),
            }
        )
    return duplicates
