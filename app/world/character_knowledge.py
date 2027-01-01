"""Quản lý mức biết của từng nhân vật đối với các sự thật theo dõi (character_knowledge)."""

from datetime import datetime, timezone
import sqlite3
from typing import Any
import unicodedata

from app.api import _tag_error
from app.storage import get_book

VALID_KNOWLEDGE_STATUSES: frozenset[str] = frozenset(
    {
        "knows",
        "suspects",
        "believes_false",
    }
)

VALID_KNOWLEDGE_HOWS: frozenset[str] = frozenset(
    {
        "witnessed",
        "told",
        "inferred",
        "lied_to",
    }
)

VALID_KNOWLEDGE_VIAS: frozenset[str] = frozenset(
    {
        "in_person",
        "message",
        "overheard",
        "rumor",
        "trace",
    }
)

VALID_KNOWLEDGE_SOURCES: frozenset[str] = frozenset(
    {
        "author",
        "ai",
    }
)

_ALLOWED_KNOWLEDGE_KEYS: frozenset[str] = frozenset(
    {
        "status",
        "belief_text",
        "how",
        "since_day",
        "source_story_event_id",
        "told_by_character_id",
        "via",
    }
)

_MAX_BELIEF_TEXT_LENGTH = 1000


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _row_to_dict(cursor: sqlite3.Cursor, row: Any) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _fetch_one_knowledge(
    connection: sqlite3.Connection,
    story_fact_id: int,
    character_id: int,
) -> dict[str, Any] | None:
    cur = connection.execute(
        "SELECT ck.id, ck.character_id, ck.story_fact_id, ck.status, ck.belief_text, "
        "ck.how, ck.since_day, ck.source_story_event_id, ck.told_by_character_id, "
        "ck.via, ck.source, ck.created_at, ck.updated_at, c.name AS character_name "
        "FROM character_knowledge ck "
        "JOIN character c ON c.id = ck.character_id "
        "WHERE ck.story_fact_id = ? AND ck.character_id = ?",
        (story_fact_id, character_id),
    )
    row = cur.fetchone()
    if row is None:
        return None
    return _row_to_dict(cur, row)


def list_character_knowledge(
    connection: sqlite3.Connection,
    story_fact_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi hàng ai biết của một sự thật theo dõi, xếp theo character_id."""
    if isinstance(story_fact_id, bool) or not isinstance(story_fact_id, int):
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )
    fact_row = connection.execute(
        "SELECT id FROM story_fact WHERE id = ?",
        (story_fact_id,),
    ).fetchone()
    if fact_row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )

    cur = connection.execute(
        "SELECT ck.id, ck.character_id, ck.story_fact_id, ck.status, ck.belief_text, "
        "ck.how, ck.since_day, ck.source_story_event_id, ck.told_by_character_id, "
        "ck.via, ck.source, ck.created_at, ck.updated_at, c.name AS character_name "
        "FROM character_knowledge ck "
        "JOIN character c ON c.id = ck.character_id "
        "WHERE ck.story_fact_id = ? "
        "ORDER BY ck.character_id ASC",
        (story_fact_id,),
    )
    return [_row_to_dict(cur, row) for row in cur.fetchall()]


def set_character_knowledge(
    connection: sqlite3.Connection,
    story_fact_id: int,
    character_id: int,
    knowledge: dict[str, Any],
) -> dict[str, Any]:
    """Đặt hoặc thay toàn bộ hàng ai biết cho một nhân vật đối với một sự thật."""
    if isinstance(story_fact_id, bool) or not isinstance(story_fact_id, int):
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )
    fact_row = connection.execute(
        "SELECT book_id, deleted FROM story_fact WHERE id = ?",
        (story_fact_id,),
    ).fetchone()
    if fact_row is None or int(fact_row[1]) != 0:
        raise _tag_error(
            LookupError(f"Không tìm thấy sự thật có id={story_fact_id}."),
            "er_not_found",
            {"thing_key": "er_thing_fact"},
        )
    book_id = int(fact_row[0])

    if (
        isinstance(character_id, bool)
        or not isinstance(character_id, int)
        or character_id < 1
    ):
        raise _tag_error(
            ValueError(
                f"Không tìm thấy nhân vật có id={character_id} trong sách này."
            ),
            "er_stale_page",
        )
    char_row = connection.execute(
        "SELECT book_id, deleted FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if char_row is None or int(char_row[0]) != book_id or int(char_row[1]) != 0:
        raise _tag_error(
            ValueError(
                f"Không tìm thấy nhân vật có id={character_id} trong sách này."
            ),
            "er_stale_page",
        )

    if not isinstance(knowledge, dict):
        raise ValueError("Dữ liệu ai biết không hợp lệ.")

    for key in knowledge:
        if key not in _ALLOWED_KNOWLEDGE_KEYS:
            raise ValueError(f"Trường không hợp lệ trong hàng ai biết: '{key}'.")

    status = knowledge.get("status")
    if not isinstance(status, str) or status not in VALID_KNOWLEDGE_STATUSES:
        raise ValueError(
            "Mức biết phải là 'knows', 'suspects' hoặc 'believes_false'."
        )

    if "belief_text" in knowledge:
        raw_belief = knowledge["belief_text"]
        if not isinstance(raw_belief, str):
            raise _tag_error(
                ValueError(
                    "Điều người đó tin phải là chuỗi, tối đa 1000 ký tự."
                ),
                "kn_belief_long",
            )
        belief_text = _to_nfc(raw_belief).strip()
        if len(belief_text) > _MAX_BELIEF_TEXT_LENGTH:
            raise _tag_error(
                ValueError(
                    "Điều người đó tin phải là chuỗi, tối đa 1000 ký tự."
                ),
                "kn_belief_long",
            )
    else:
        belief_text = ""

    if status == "believes_false" and not belief_text:
        raise _tag_error(
            ValueError('Mức "tin sai" cần ghi điều người đó tin.'),
            "kn_belief_need",
        )

    how = knowledge.get("how")
    if how is not None:
        if not isinstance(how, str) or how not in VALID_KNOWLEDGE_HOWS:
            raise ValueError(
                "Cách biết phải là 'witnessed', 'told', 'inferred' hoặc 'lied_to'."
            )

    existing = connection.execute(
        "SELECT id, how, via, source_story_event_id, told_by_character_id "
        "FROM character_knowledge WHERE character_id = ? AND story_fact_id = ?",
        (character_id, story_fact_id),
    ).fetchone()
    same_how = existing is not None and existing["how"] == how

    if "via" in knowledge:
        via = knowledge.get("via")
        if via is not None:
            if not isinstance(via, str) or via not in VALID_KNOWLEDGE_VIAS:
                raise ValueError(
                    "Đường biết phải là 'in_person', 'message', 'overheard', 'rumor' hoặc 'trace'."
                )
    else:
        via = existing["via"] if same_how else None

    since_day = knowledge.get("since_day")
    if since_day is not None:
        if isinstance(since_day, bool) or not isinstance(since_day, int):
            raise _tag_error(
                ValueError("Ngày truyện phải là số nguyên hoặc để trống."),
                "kn_day_invalid",
            )

    if "source_story_event_id" in knowledge:
        source_story_event_id = knowledge.get("source_story_event_id")
        if source_story_event_id is not None:
            if (
                isinstance(source_story_event_id, bool)
                or not isinstance(source_story_event_id, int)
                or source_story_event_id < 1
            ):
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy sự kiện có id={source_story_event_id} trong sách này."
                    ),
                    "er_stale_page",
                )
            # Sự kiện ở thùng rác vẫn nhận: Hoàn tác "Đặt về Chưa biết" gửi lại đúng dòng cũ.
            ev_row = connection.execute(
                "SELECT book_id FROM story_event WHERE id = ?",
                (source_story_event_id,),
            ).fetchone()
            if ev_row is None or int(ev_row[0]) != book_id:
                raise _tag_error(
                    ValueError(
                        f"Không tìm thấy sự kiện có id={source_story_event_id} trong sách này."
                    ),
                    "er_stale_page",
                )
    else:
        source_story_event_id = existing["source_story_event_id"] if same_how else None

    if "told_by_character_id" in knowledge:
        told_by_character_id = knowledge.get("told_by_character_id")
        if told_by_character_id is not None:
            if (
                isinstance(told_by_character_id, bool)
                or not isinstance(told_by_character_id, int)
                or told_by_character_id < 1
                or told_by_character_id == character_id
            ):
                raise _tag_error(
                    ValueError("Người kể phải là một nhân vật khác trong sách này."),
                    "kn_teller_same",
                )
            teller_row = connection.execute(
                "SELECT book_id FROM character WHERE id = ?",
                (told_by_character_id,),
            ).fetchone()
            if teller_row is None or int(teller_row[0]) != book_id:
                raise _tag_error(
                    ValueError("Người kể phải là một nhân vật khác trong sách này."),
                    "kn_teller_same",
                )
    else:
        told_by_character_id = existing["told_by_character_id"] if same_how else None

    now = _now_utc_iso()
    if existing is None:
        connection.execute(
            "INSERT INTO character_knowledge ("
            "character_id, story_fact_id, status, belief_text, how, since_day, "
            "source_story_event_id, told_by_character_id, via, source, created_at, updated_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'author', ?, ?)",
            (
                character_id,
                story_fact_id,
                status,
                belief_text,
                how,
                since_day,
                source_story_event_id,
                told_by_character_id,
                via,
                now,
                now,
            ),
        )
    else:
        connection.execute(
            "UPDATE character_knowledge "
            "SET status = ?, belief_text = ?, how = ?, since_day = ?, "
            "source_story_event_id = ?, told_by_character_id = ?, via = ?, "
            "source = 'author', updated_at = ? "
            "WHERE id = ?",
            (
                status,
                belief_text,
                how,
                since_day,
                source_story_event_id,
                told_by_character_id,
                via,
                now,
                int(existing[0]),
            ),
        )
    connection.commit()

    saved = _fetch_one_knowledge(connection, story_fact_id, character_id)
    assert saved is not None
    return saved


def remove_character_knowledge(
    connection: sqlite3.Connection,
    story_fact_id: int,
    character_id: int,
) -> None:
    """Xóa hàng ai biết của một nhân vật đối với một sự thật."""
    if (
        isinstance(story_fact_id, bool)
        or not isinstance(story_fact_id, int)
        or isinstance(character_id, bool)
        or not isinstance(character_id, int)
    ):
        raise _tag_error(
            LookupError("Nhân vật này chưa có hàng ai biết cho sự thật này."),
            "er_not_found",
            {"thing_key": "er_thing_knowledge"},
        )

    cur = connection.execute(
        "DELETE FROM character_knowledge WHERE story_fact_id = ? AND character_id = ?",
        (story_fact_id, character_id),
    )
    if cur.rowcount == 0:
        raise _tag_error(
            LookupError("Nhân vật này chưa có hàng ai biết cho sự thật này."),
            "er_not_found",
            {"thing_key": "er_thing_knowledge"},
        )
    connection.commit()


def get_knowledge_map(
    connection: sqlite3.Connection,
    book_id: int,
) -> dict[int, dict[int, str]]:
    """Trả về bản đồ {story_fact_id: {character_id: status}} của các sự thật chưa xóa."""
    if get_book(connection, book_id) is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy sách có id={book_id}."),
            "er_not_found",
            {"thing_key": "er_thing_book"},
        )

    fact_rows = connection.execute(
        "SELECT id FROM story_fact WHERE book_id = ? AND deleted = 0 ORDER BY id ASC",
        (book_id,),
    ).fetchall()
    result: dict[int, dict[int, str]] = {int(row[0]): {} for row in fact_rows}
    if not result:
        return result

    k_rows = connection.execute(
        "SELECT ck.story_fact_id, ck.character_id, ck.status "
        "FROM character_knowledge ck "
        "JOIN story_fact sf ON sf.id = ck.story_fact_id "
        "WHERE sf.book_id = ? AND sf.deleted = 0 "
        "ORDER BY ck.story_fact_id ASC, ck.character_id ASC",
        (book_id,),
    ).fetchall()
    for sf_id, char_id, status in k_rows:
        result[int(sf_id)][int(char_id)] = str(status)
    return result
