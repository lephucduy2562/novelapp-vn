"""Quản lý lần chạm nợ truyện (foreshadow_event): liệt kê, ghi tay và xóa hẳn."""

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_chapter, get_chapter_version

VALID_FORESHADOW_EVENT_ACTIONS: frozenset[str] = frozenset(
    {
        "plant",
        "hint",
        "mention",
        "partial",
        "payoff",
        "drop",
    }
)

VALID_FORESHADOW_EVENT_SOURCES: frozenset[str] = frozenset(
    {
        "author",
        "outline",
        "ai",
        "code",
    }
)

VALID_PLANT_MODES: frozenset[str] = frozenset(
    {
        "parallel_scene",
        "passing_detail",
        "odd_behavior",
        "third_party",
        "unexplained_effect",
        "misread",
    }
)

VALID_PAYOFF_MODES: frozenset[str] = frozenset(
    {
        "recontext",
        "confession",
        "evidence",
        "overheard",
        "flashback",
        "caught",
    }
)

_AUTHOR_ALLOWED_ACTIONS: frozenset[str] = frozenset(
    {"plant", "hint", "mention", "partial", "payoff"}
)
_PLANT_SIDE_ACTIONS: frozenset[str] = frozenset({"plant", "hint", "mention"})
_PAYOFF_SIDE_ACTIONS: frozenset[str] = frozenset({"partial", "payoff"})

_ALLOWED_CREATE_KEYS: frozenset[str] = frozenset(
    {"chapter_id", "action", "quote", "plant_mode", "payoff_mode"}
)

_SELECT_COLUMNS = (
    "fe.id, fe.foreshadow_id, fe.chapter_id, fe.chapter_version_id, "
    "fe.action, fe.quote, fe.source, fe.plant_mode, fe.payoff_mode, "
    "fe.created_at, c.number AS chapter_number"
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _get_foreshadow_event(
    connection: sqlite3.Connection,
    foreshadow_event_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} "
        "FROM foreshadow_event fe "
        "JOIN chapter c ON c.id = fe.chapter_id "
        "WHERE fe.id = ?",
        (foreshadow_event_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_foreshadow_events(
    connection: sqlite3.Connection,
    foreshadow_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi lần chạm của một nợ truyện, theo số chương rồi id."""
    fs_row = connection.execute(
        "SELECT id FROM foreshadow WHERE id = ?",
        (foreshadow_id,),
    ).fetchone()
    if fs_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    cur = connection.execute(
        f"SELECT {_SELECT_COLUMNS} "
        "FROM foreshadow_event fe "
        "JOIN chapter c ON c.id = fe.chapter_id "
        "WHERE fe.foreshadow_id = ? "
        "ORDER BY c.number ASC, fe.id ASC",
        (foreshadow_id,),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def create_foreshadow_event(
    connection: sqlite3.Connection,
    foreshadow_id: int,
    foreshadow_event: dict[str, Any],
) -> dict[str, Any]:
    """Tác giả ghi tay một lần chạm nợ truyện (source='author')."""
    fs_row = connection.execute(
        "SELECT id, book_id, status, planted_chapter_number, deleted "
        "FROM foreshadow WHERE id = ?",
        (foreshadow_id,),
    ).fetchone()
    if fs_row is None or int(fs_row["deleted"]) != 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy phục bút có id={foreshadow_id}."),
            "er_not_found",
            {"thing_key": "er_thing_foreshadow"},
        )

    if not isinstance(foreshadow_event, dict):
        raise ValueError("Dữ liệu lần chạm nợ truyện không hợp lệ.")

    for key in foreshadow_event:
        if key not in _ALLOWED_CREATE_KEYS:
            raise ValueError(
                f"Trường không hợp lệ trong lần chạm nợ truyện: '{key}'."
            )

    book_id = int(fs_row["book_id"])

    raw_chap_id = foreshadow_event.get("chapter_id")
    if (
        "chapter_id" not in foreshadow_event
        or isinstance(raw_chap_id, bool)
        or not isinstance(raw_chap_id, int)
        or raw_chap_id < 1
    ):
        raise _tag_error(
            ValueError(
                f"Không tìm thấy chương có id={raw_chap_id} trong sách này."
            ),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chap = get_chapter(connection, raw_chap_id)
    if chap is None or int(chap["book_id"]) != book_id or int(chap["deleted"]) != 0:
        raise _tag_error(
            ValueError(
                f"Không tìm thấy chương có id={raw_chap_id} trong sách này."
            ),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )
    chap_number = int(chap["number"])

    action = foreshadow_event.get("action")
    if not isinstance(action, str) or action not in _AUTHOR_ALLOWED_ACTIONS:
        raise ValueError(
            "Việc của lần chạm phải là 'plant', 'hint', 'mention', 'partial' hoặc 'payoff'."
        )

    raw_quote = foreshadow_event.get("quote", "")
    if not isinstance(raw_quote, str):
        raise _tag_error(
            ValueError("Câu trích phải là chuỗi, tối đa 500 ký tự."),
            "mn_touch_quote_long",
        )
    norm_quote = _to_nfc(raw_quote).strip()
    if len(norm_quote) > 500:
        raise _tag_error(
            ValueError("Câu trích phải là chuỗi, tối đa 500 ký tự."),
            "mn_touch_quote_long",
        )

    ver_id = chap.get("current_chapter_version_id")
    if norm_quote != "":
        from app.pipeline.summarize import normalize_quote

        chap_content = ""
        if ver_id is not None:
            ver = get_chapter_version(connection, int(ver_id))
            if ver is not None:
                chap_content = str(ver.get("content") or "")
        norm_q_cmp = normalize_quote(norm_quote)
        norm_chap_cmp = normalize_quote(chap_content)
        if not norm_q_cmp or norm_q_cmp not in norm_chap_cmp:
            raise _tag_error(
                ValueError(f"Câu trích không có trong chương {chap_number}."),
                "mn_touch_quote_missing",
                {"c": chap_number},
            )

    plant_mode = foreshadow_event.get("plant_mode")
    payoff_mode = foreshadow_event.get("payoff_mode")

    if (plant_mode is not None and action in _PAYOFF_SIDE_ACTIONS) or (
        payoff_mode is not None and action in _PLANT_SIDE_ACTIONS
    ):
        raise _tag_error(
            ValueError(
                "Cách gieo chỉ dùng cho 'plant', 'hint', 'mention'; "
                "cách giải chỉ dùng cho 'partial', 'payoff'."
            ),
            "mn_touch_mode_mismatch",
        )

    if plant_mode is not None:
        if not isinstance(plant_mode, str) or plant_mode not in VALID_PLANT_MODES:
            raise ValueError(f"Cách gieo không hợp lệ: '{plant_mode}'.")

    if payoff_mode is not None:
        if not isinstance(payoff_mode, str) or payoff_mode not in VALID_PAYOFF_MODES:
            raise ValueError(f"Cách giải không hợp lệ: '{payoff_mode}'.")

    created_at = _now_utc_iso()

    try:
        cur = connection.execute(
            "INSERT INTO foreshadow_event ("
            "foreshadow_id, chapter_id, chapter_version_id, action, quote, "
            "source, plant_mode, payoff_mode, created_at"
            ") VALUES (?, ?, ?, ?, ?, 'author', ?, ?, ?)",
            (
                foreshadow_id,
                int(chap["id"]),
                int(ver_id) if ver_id is not None else None,
                action,
                norm_quote,
                plant_mode,
                payoff_mode,
                created_at,
            ),
        )
        new_event_id = int(cur.lastrowid)

        debt_updates: dict[str, Any] = {}
        if action in ("plant", "hint") and fs_row["planted_chapter_number"] is None:
            debt_updates["planted_chapter_number"] = chap_number
        if action == "partial" and fs_row["status"] == "open":
            debt_updates["status"] = "partially"
        elif action == "payoff":
            debt_updates["status"] = "resolved"
            debt_updates["resolved_chapter_number"] = chap_number

        if debt_updates:
            set_sql = ", ".join(f"{col} = ?" for col in debt_updates)
            params = list(debt_updates.values()) + [foreshadow_id]
            connection.execute(
                f"UPDATE foreshadow SET {set_sql} WHERE id = ?",
                params,
            )

        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise

    created = _get_foreshadow_event(connection, new_event_id)
    assert created is not None
    return created


def purge_foreshadow_event(
    connection: sqlite3.Connection,
    foreshadow_event_id: int,
) -> None:
    """Xóa hẳn một lần chạm (không có thùng rác, không tự đổi status của nợ)."""
    row = connection.execute(
        "SELECT id FROM foreshadow_event WHERE id = ?",
        (foreshadow_event_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy lần chạm có id={foreshadow_event_id}."),
            "er_not_found",
            {"thing_key": "er_thing_touch"},
        )

    connection.execute(
        "DELETE FROM foreshadow_event WHERE id = ?",
        (foreshadow_event_id,),
    )
    connection.commit()
