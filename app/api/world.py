"""Router API phần Thiết định: hồ sơ bối cảnh, sự thật cố định, bối cảnh chương và nhân vật."""

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request, Response

from app import storage
from app import world
from app.ai_gateway import AIGatewayError
from app.api import _ai_action_502, _http_error, _tag_error
from app.api.pipeline import _load_ai_config
from app.pipeline.card_suggest import (
    _CardSuggestAIError,
    _load_and_validate_input,
    _run_suggest_with_validated_input,
    accept_card_suggest_routed as save_card_suggest_routed,
    get_last_card_suggestion as read_last_card_suggestion,
)
from app.pipeline import consolidate as consolidate_pipeline
from app.pipeline import plan_unit as plan_unit_pipeline
from app.pipeline.update_state import _strip_proposal_codes_for_view
from app.world.character import undo_character_core as revert_character_core
from app.world.author_edit import (
    _edit_history,
    _restore_edit,
    _restore_world_edit,
    _world_edit_history,
)
from app.world.proposal import list_book_proposals

router = APIRouter()


_CHARACTER_LOCKED_BY_WRITING_RUN_MESSAGE = (
    "Đang có lượt viết chạy, nên chưa sửa được nhân vật. "
    "Đợi lượt viết xong hoặc bấm Dừng rồi sửa."
)


def _get_character_book_id(connection: Any, character_id: int) -> int:
    row = connection.execute(
        "SELECT book_id FROM character WHERE id = ?",
        (character_id,),
    ).fetchone()
    if row is None:
        raise _tag_error(
            LookupError(f"Không tìm thấy nhân vật có id={character_id}."),
            "er_not_found",
            {"thing_key": "er_thing_character"},
        )
    return int(row[0])


def _ensure_no_running_writing_run_for_book(connection: Any, book_id: int) -> None:
    """Chặn sửa nhân vật khi sách đang có lượt viết ở bước chạy AI (không tính awaiting_outline_approval) (A4)."""
    row = connection.execute(
        "SELECT wr.id FROM writing_run wr "
        "JOIN chapter c ON c.id = wr.chapter_id "
        "WHERE c.book_id = ? "
        "AND wr.status IN ('outlining', 'briefing', 'drafting', 'refining', 'summarizing', 'updating_state') "
        "LIMIT 1",
        (book_id,),
    ).fetchone()
    if row is not None:
        raise _http_error(
            409,
            _CHARACTER_LOCKED_BY_WRITING_RUN_MESSAGE,
            code="char_locked_run",
        )


def _ensure_no_running_writing_run_for_character(connection: Any, character_id: int) -> None:
    book_id = _get_character_book_id(connection, character_id)
    _ensure_no_running_writing_run_for_book(connection, book_id)


@router.get("/api/books/{book_id}/setting_profile")
def get_setting_profile(request: Request, book_id: int) -> dict[str, Any]:
    """Lấy hồ sơ bối cảnh của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.get_setting_profile(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/books/{book_id}/setting_profile")
def update_setting_profile(
    request: Request,
    book_id: int,
    profile: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Cập nhật hồ sơ bối cảnh của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_setting_profile(connection, book_id, profile, _action="update")
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/edit_history")
def _get_world_edit_history(request: Request, book_id: int) -> list[dict[str, Any]]:
    """Lấy lịch sử sửa ba bảng thế giới của sách (mới trước)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _world_edit_history(connection, book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/edit_history/restore")
def _post_restore_world_edit(
    request: Request,
    book_id: int,
    body: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Khôi phục bản trước của một dòng lịch sử sửa thế giới."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _restore_world_edit(connection, book_id, body)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/fixed_facts")
def list_fixed_facts(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách sự thật cố định của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        facts = world.list_fixed_facts(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        if include_deleted:
            dates = dict(
                connection.execute(
                    "SELECT target_id, MAX(created_at) FROM author_edit "
                    "WHERE book_id = ? AND target_table = 'fixed_fact' "
                    "AND action = 'delete' GROUP BY target_id",
                    (book_id,),
                ).fetchall()
            )
            for fact in facts:
                if fact["deleted"]:
                    fact["deleted_at"] = dates.get(fact["id"])
        return facts
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/fixed_facts", status_code=201)
def create_fixed_fact(
    request: Request,
    book_id: int,
    content: Any = Body("", embed=True),
    author_only: Any = Body(0, embed=True),
) -> dict[str, Any]:
    """Thêm một sự thật cố định mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_fixed_fact(
            connection,
            book_id=book_id,
            content=content,
            author_only=author_only,
            _manual=True,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/fixed_facts/{fixed_fact_id}")
def update_fixed_fact(
    request: Request,
    fixed_fact_id: int,
    content: Any = Body(None, embed=True),
    position: Any = Body(None, embed=True),
    author_only: Any = Body(None, embed=True),
) -> dict[str, Any]:
    """Sửa nội dung và/hoặc đổi thứ tự một sự thật cố định."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_fixed_fact(
            connection,
            fixed_fact_id=fixed_fact_id,
            content=content,
            position=position,
            author_only=author_only,
            _action="update",
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/fixed_facts/{fixed_fact_id}", status_code=204)
def delete_fixed_fact(request: Request, fixed_fact_id: int) -> Response:
    """Đưa sự thật cố định vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.delete_fixed_fact(connection, fixed_fact_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/fixed_facts/{fixed_fact_id}/undelete", status_code=204)
def undelete_fixed_fact(request: Request, fixed_fact_id: int) -> Response:
    """Lấy lại sự thật cố định từ thùng rác về cuối danh sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.undelete_fixed_fact(connection, fixed_fact_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/fixed_facts/{fixed_fact_id}/purge", status_code=204)
def purge_fixed_fact(request: Request, fixed_fact_id: int) -> Response:
    """Xóa hẳn một sự thật cố định đang ở thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_fixed_fact(connection, fixed_fact_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/chapters/{chapter_id}/chapter_context")
def get_chapter_context(request: Request, chapter_id: int) -> dict[str, Any]:
    """Lấy bối cảnh của một chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.get_chapter_context(connection, chapter_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/chapters/{chapter_id}/chapter_context")
def update_chapter_context(
    request: Request,
    chapter_id: int,
    context: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Cập nhật bối cảnh của một chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_chapter_context(connection, chapter_id, context)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/character_card_schema")
def get_character_card_schema(request: Request) -> dict[str, Any]:
    """Lấy cấu hình hồ sơ nhân vật từ character_card.toml."""
    del request
    return world.load_character_card_schema()


@router.get("/api/books/{book_id}/characters")
def list_characters(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách nhân vật của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        people = world.list_characters(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        if include_deleted:
            dates = dict(connection.execute(
                "SELECT target_id, MAX(created_at) FROM author_edit WHERE book_id=? "
                "AND target_table='character' AND action='delete' GROUP BY target_id", (book_id,)))
            for person in people:
                if person["deleted"]:
                    person["deleted_at"] = dates.get(person["id"])
        return people
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/characters", status_code=201)
def create_character(
    request: Request,
    book_id: int,
    character: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một nhân vật mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_character(connection, book_id=book_id, character=character, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/characters/{character_id}")
def update_character(
    request: Request,
    character_id: int,
    character: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin của một nhân vật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return world.update_character(
            connection,
            character_id=character_id,
            character=character,
            _action="update",
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/characters/{character_id}", status_code=204)
def delete_character(request: Request, character_id: int) -> Response:
    """Đưa nhân vật vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        world.delete_character(connection, character_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/characters/{character_id}/undelete", status_code=204)
def undelete_character(request: Request, character_id: int) -> Response:
    """Lấy lại nhân vật từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        world.undelete_character(connection, character_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/characters/{character_id}/purge", status_code=204)
def purge_character(request: Request, character_id: int) -> Response:
    """Xóa hẳn một nhân vật đang ở thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        world.purge_character(connection, character_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/characters/{character_id}/edit_history")
def _history(request: Request, character_id: int):
    connection = storage.open_database(request.app.state.database_path)
    try:
        _get_character_book_id(connection, character_id)
        return _edit_history(connection, character_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/edit_history/restore")
def _restore_history(request: Request, character_id: int, body: dict = Body(...)):
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return _restore_edit(connection, character_id, body)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/proposals")
def _pending_proposals(request: Request, book_id: int):
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _strip_proposal_codes_for_view(
            connection, list_book_proposals(connection, book_id, pending_only=True)
        )
    finally:
        connection.close()


def _chapters(connection, book_id):
    return connection.execute(
        """SELECT c.id AS chapter_id, c.number, c.current_chapter_version_id,
                  v.content, p.outline_json, p.approved_at, c.story_day_end
           FROM chapter c LEFT JOIN chapter_version v ON v.id=c.current_chapter_version_id
           LEFT JOIN chapter_plan p ON p.chapter_id=c.id
           WHERE c.book_id=? AND c.deleted=0 ORDER BY c.number""", (book_id,)).fetchall()


def _outline_ids(value):
    if isinstance(value, str) and value.startswith("C-") and value[2:].isdigit():
        yield int(value[2:])
    elif isinstance(value, (list, dict)):
        for child in value.values() if isinstance(value, dict) else value:
            yield from _outline_ids(child)


def _presence(connection, book_id, trashed_id=None):
    """Ai có mặt ở chương nào. Người trong thùng rác chỉ được tính khi hỏi đúng người ấy."""
    active = {r[0] for r in connection.execute(
        "SELECT id FROM character WHERE book_id=? AND (deleted=0 OR id=?)", (book_id, trashed_id))}
    chapters = []
    marks = {}

    def _mark(cid, chapter_id, mark):
        return marks.setdefault((cid, chapter_id), dict(character_id=cid, chapter_id=chapter_id,
                                                       mark=mark, scene_count=0, dialogue_count=0))

    written = set()
    for row in _chapters(connection, book_id):
        chapter_id = row["chapter_id"]
        has_text = bool((row["content"] or "").strip())
        chapters.append(dict(chapter_id=chapter_id, number=row["number"], has_text=has_text))
        if has_text:
            written.add(chapter_id)
        elif row["approved_at"] and row["outline_json"]:
            for cid in active.intersection(_outline_ids(json.loads(row["outline_json"]))):
                _mark(cid, chapter_id, "planned")
    for chapter_id, pov, present in connection.execute(
        "SELECT c.id,s.pov_character_id,s.present_json FROM scene s JOIN chapter c "
        "ON s.chapter_id=c.id AND s.chapter_version_id=c.current_chapter_version_id "
        "WHERE c.book_id=? AND c.deleted=0", (book_id,)):
        if chapter_id not in written:
            continue
        ids = {p.get("character_id") if isinstance(p, dict) else p for p in json.loads(present)}
        for cid in active.intersection(ids | {pov}):
            item = _mark(cid, chapter_id, "present")
            item["scene_count"] += 1
            if cid == pov:
                item["mark"] = "pov"
    for chapter_id, cid, count in connection.execute(
        "SELECT c.id,d.character_id,count(*) FROM dialogue_speaker d JOIN chapter c "
        "ON c.current_chapter_version_id=d.chapter_version_id WHERE c.book_id=? AND c.deleted=0 "
        "GROUP BY c.id,d.character_id", (book_id,)):
        if cid in active and chapter_id in written:
            _mark(cid, chapter_id, "present")["dialogue_count"] = count
    return dict(chapters=chapters, marks=list(marks.values()))


@router.get("/api/books/{book_id}/character_presence")
def _character_presence(request: Request, book_id: int):
    connection = storage.open_database(request.app.state.database_path)
    try:
        return _presence(connection, book_id)
    finally:
        connection.close()


@router.get("/api/characters/{character_id}/impact")
def _impact(request: Request, character_id: int):
    connection = storage.open_database(request.app.state.database_path)
    try:
        book_id = _get_character_book_id(connection, character_id)
        presence = _presence(connection, book_id)
        numbers = {c["chapter_id"]: c["number"] for c in presence["chapters"] if c["has_text"]}
        written = sorted(numbers[m["chapter_id"]] for m in presence["marks"]
                         if m["character_id"] == character_id and m["chapter_id"] in numbers)
        items = []

        def _add(kind, target_id, chapter_id=None, chapter_number=None):
            items.append(dict(kind=kind, target_id=target_id, chapter_id=chapter_id,
                              chapter_number=chapter_number))

        # Dàn ý chờ duyệt nằm ở bước lập dàn ý, chưa vào chapter_plan.
        waiting = {}
        for row in connection.execute(
            """SELECT c.id, s.gate_results_json FROM chapter c
               JOIN writing_run r ON r.chapter_id=c.id
               JOIN writing_step s ON s.writing_run_id=r.id
               WHERE c.book_id=? AND c.deleted=0 AND r.status='awaiting_outline_approval'
               AND s.role='outline' ORDER BY s.id""", (book_id,)):
            gates = json.loads(row["gate_results_json"])
            if gates and isinstance(gates[0], dict):
                waiting[row["id"]] = gates[0].get("normalized_outline")
        for row in _chapters(connection, book_id):
            chapter_id = row["chapter_id"]
            if chapter_id in numbers:
                continue
            outlines = [waiting.get(chapter_id), json.loads(row["outline_json"] or "null")]
            if character_id in _outline_ids(outlines):
                _add("outline", chapter_id, chapter_id, row["number"])
        for pair in world.list_character_pairs(connection, book_id=book_id, character_id=character_id):
            _add("pair", pair["id"])
        if connection.execute(
            """SELECT 1 FROM character WHERE id=? AND (trim(now_text)<>''
               OR EXISTS(SELECT 1 FROM state_row WHERE subject_character_id=character.id
                         AND to_chapter_number IS NULL)
               OR EXISTS(SELECT 1 FROM character_goal WHERE character_id=character.id
                         AND closed_chapter_number IS NULL))""", (character_id,)).fetchone():
            _add("now", character_id)
        for p in list_book_proposals(connection, book_id, pending_only=True):
            payload = p["payload_json"]
            if character_id in (p["character_id"], payload.get("listener_character_id"),
                                payload.get("first_character_id"), payload.get("second_character_id")):
                _add("proposal", p["id"], p["chapter_id"], p["chapter_number"])
        return dict(items=items, written_chapter_numbers=written,
                    next_chapter_number=max(numbers.values(), default=0) + 1)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/state_rows", status_code=201)
def _add_state_row(request: Request, character_id: int, body: dict = Body(...)):
    from app.world.state_row import _insert_state_row

    connection = storage.open_database(request.app.state.database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        book_id = _get_character_book_id(connection, character_id)
        _ensure_no_running_writing_run_for_book(connection, book_id)
        latest = next((c for c in reversed(_chapters(connection, book_id))
                       if (c["content"] or "").strip()), None)
        number = latest["number"] if latest else 0
        day = latest["story_day_end"] if latest else None
        old = body.get("replaces_state_row_id")
        if old is not None:
            if type(old) is not int or old <= 0:
                raise ValueError("Không tìm thấy dòng tình trạng đang mở.")
            previous = connection.execute(
                "SELECT from_chapter_number FROM state_row "
                "WHERE id=? AND subject_character_id=? AND to_chapter_number IS NULL",
                (old, character_id)).fetchone()
            if previous is None:
                raise LookupError("Không tìm thấy dòng tình trạng đang mở.")
        # Ghi trước khi xóa để SQLite không cấp lại chính mã dòng đang bị thay.
        created = _insert_state_row(connection, book_id, dict(
            subject_character_id=character_id, attr_key=body.get("attr_key"), value=body.get("value"),
            from_chapter_number=number + 1, valid_from_day=day, source="manual"))
        if old is not None:
            if previous[0] is not None and previous[0] > number:
                connection.execute("DELETE FROM state_row WHERE id=?", (old,))
            else:
                connection.execute(
                    "UPDATE state_row SET to_chapter_number=?, valid_to_day=? WHERE id=?",
                    (number, day, old))
        connection.commit()
        return created
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


def _merge_counts(connection, character_id, into_character_id):
    # Cùng quy tắc bỏ dòng tự trỏ và dòng xung đột với người nhận như khi gộp.
    def _count(table, where):
        return connection.execute(
            f"SELECT count(*) FROM {table} WHERE {where}",
            {"src": character_id, "dst": into_character_id}).fetchone()[0]

    return {
        "scene": _count("scene",
            "pov_character_id=:src OR EXISTS(SELECT 1 FROM json_each(present_json) "
            "WHERE CASE WHEN type='object' THEN json_extract(value,'$.character_id') "
            "ELSE value END=:src)"),
        "story_event": _count("story_event",
            ":src IN (SELECT value FROM json_each(character_ids)) OR "
            ":src IN (SELECT value FROM json_each(hidden_witness_ids))"),
        "dialogue_speaker": _count("dialogue_speaker", "character_id=:src"),
        "character_goal": _count("character_goal", "character_id=:src"),
        "foreshadow": _count("foreshadow", "holder_character_id=:src"),
        "state_row": _count("state_row s",
            "s.subject_character_id=:src AND (s.valid_to_day IS NOT NULL OR NOT EXISTS "
            "(SELECT 1 FROM state_row d WHERE d.subject_character_id=:dst "
            "AND d.valid_to_day IS NULL AND d.attr_key=s.attr_key))"),
        "character_pair": _count("character_pair s",
            ":src IN (s.first_character_id,s.second_character_id) AND (:dst IS NULL OR "
            "(:dst NOT IN (s.first_character_id,s.second_character_id) AND NOT EXISTS "
            "(SELECT 1 FROM character_pair d WHERE :dst IN (d.first_character_id,d.second_character_id) "
            "AND (s.first_character_id+s.second_character_id-:src) IN (d.first_character_id,d.second_character_id))))"),
        "address_term": _count("address_term s",
            ":src IN (s.speaker_character_id,s.listener_character_id) AND (:dst IS NULL OR "
            "(:dst NOT IN (s.speaker_character_id,s.listener_character_id) AND "
            "(s.valid_to_day IS NOT NULL OR NOT EXISTS (SELECT 1 FROM address_term d "
            "WHERE d.valid_to_day IS NULL AND d.speaker_character_id=CASE WHEN s.speaker_character_id=:src "
            "THEN :dst ELSE s.speaker_character_id END AND d.listener_character_id=CASE "
            "WHEN s.listener_character_id=:src THEN :dst ELSE s.listener_character_id END))))"),
    }


@router.get("/api/characters/{character_id}/usage")
def get_character_usage(
    request: Request,
    character_id: int,
    into_character_id: int | None = None,
) -> dict[str, Any]:
    """Lấy thông tin nhân vật đang được dùng ở đâu."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        usage = world.get_character_usage(connection, character_id=character_id)
        usage["merge_counts"] = _merge_counts(connection, character_id, into_character_id)
        presence = _presence(connection, _get_character_book_id(connection, character_id), character_id)
        numbers = {c["chapter_id"]: c["number"] for c in presence["chapters"] if c["has_text"]}
        usage["written_chapter_numbers"] = sorted(
            numbers[m["chapter_id"]] for m in presence["marks"]
            if m["character_id"] == character_id and m["chapter_id"] in numbers)
        return usage
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/merge")
def merge_characters(
    request: Request,
    character_id: int,
    body: Any = Body(...),
) -> dict[str, Any]:
    """Gộp nhân vật character_id vào nhân vật khác của cùng cuốn sách."""
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=400,
            detail="Dữ liệu gộp nhân vật phải là đối tượng.",
        )
    allowed_keys = {"into_character_id", "keep_names_as_aliases"}
    unknown_keys = set(body.keys()) - allowed_keys
    if unknown_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Trường không hợp lệ khi gộp nhân vật: {', '.join(sorted(unknown_keys))}.",
        )
    if "into_character_id" not in body:
        raise HTTPException(
            status_code=400,
            detail="Thiếu mã nhân vật đích 'into_character_id'.",
        )
    into_character_id = body["into_character_id"]
    keep_names_as_aliases = body.get("keep_names_as_aliases", False)

    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return world.merge_characters(
            connection,
            character_id=character_id,
            into_character_id=into_character_id,
            keep_names_as_aliases=keep_names_as_aliases,
            _manual=True,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/card_suggest")
def suggest_character_card(
    request: Request,
    character_id: int,
    body: Any = Body(default_factory=dict),
) -> dict[str, Any]:
    """Gọi AI thiết kế hồ sơ cho nhân vật (bản 3)."""
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=400,
            detail="Dữ liệu gửi lên phải là một đối tượng JSON.",
        )
    allowed_keys = {"current_fields", "author_text"}
    unknown_keys = set(body.keys()) - allowed_keys
    if unknown_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Trường không hợp lệ trong yêu cầu thiết kế nhân vật: '{sorted(unknown_keys)[0]}'.",
        )
    current_fields = body.get("current_fields", {})
    author_text = body.get("author_text", "")

    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("character_card_suggest", character_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                _ensure_no_running_writing_run_for_character(connection, character_id)
                character, clean_fields, clean_author_text, schema = _load_and_validate_input(
                    connection, character_id, current_fields, author_text=author_text
                )
                cfg = _load_ai_config(request)
                return _run_suggest_with_validated_input(
                    connection,
                    character=character,
                    clean_fields=clean_fields,
                    author_text=clean_author_text,
                    schema=schema,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except _CardSuggestAIError as err:
        raise _http_error(
            502,
            str(err),
            code="er_ai_shape_twice",
            params={"task": "Thiết kế nhân vật"},
        ) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except AIGatewayError as err:
        raise _ai_action_502(err, task="Thiết kế nhân vật") from err


@router.get("/api/characters/{character_id}/card_suggest")
def get_last_card_suggestion(
    request: Request,
    character_id: int,
) -> dict[str, Any] | None:
    """Đọc đề xuất thiết kế nhân vật gần nhất đã lưu (null nếu chưa có hoặc bản cũ)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        result = read_last_card_suggestion(connection, character_id)
        if result is not None:
            fields = {field["key"] for field in world.load_character_card_schema()["fields"]}
            result["stale_fields"] = [row[0] for row in connection.execute(
                "SELECT DISTINCT field FROM author_edit WHERE target_table='character' "
                "AND target_id=? AND julianday(created_at)>julianday(?) ORDER BY field",
                (character_id, result.get("created_at"))) if row[0] in fields]
        return result
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/card_suggest/accept_routed")
def accept_card_suggest_routed(
    request: Request,
    character_id: int,
    body: Any = Body(...),
) -> dict[str, Any]:
    """Nhận các mục phân luồng đã chọn từ hộp thoại Thiết kế nhân vật."""
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=400,
            detail="Dữ liệu nhận mục phân luồng phải là một đối tượng JSON.",
        )
    unknown_keys = set(body.keys()) - {"items"}
    if unknown_keys:
        raise HTTPException(
            status_code=400,
            detail=f"Trường không hợp lệ khi nhận mục phân luồng: '{sorted(unknown_keys)[0]}'.",
        )
    if "items" not in body:
        raise HTTPException(
            status_code=400,
            detail="Thiếu danh sách 'items' các mục cần nhận.",
        )
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return save_card_suggest_routed(
            connection,
            character_id=character_id,
            items=body["items"],
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/core_undo")
def undo_character_core(
    request: Request,
    character_id: int,
) -> dict[str, Any]:
    """Trả các ô thẻ lõi của lần lưu gần nhất về bản trước."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return revert_character_core(connection, character_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/lore_entries")
def list_lore_entries(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách sổ thiết lập của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        entries = world.list_lore_entries(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        edited_dates = dict(
            connection.execute(
                "SELECT target_id, MAX(created_at) FROM author_edit "
                "WHERE book_id = ? AND target_table = 'lore_entry' "
                "AND action IN ('update', 'restore') "
                "AND field IS NOT NULL AND field <> '' "
                "GROUP BY target_id",
                (book_id,),
            ).fetchall()
        )
        chronicle_rows = connection.execute(
            "SELECT lc.target_id, c.id AS chapter_id, c.number AS chapter_number "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "JOIN chapter c ON c.id = cv.chapter_id "
            "WHERE c.book_id = ? AND c.deleted = 0 "
            "AND lc.target_table = 'lore_entry' "
            "AND lc.action = 'insert' AND lc.origin = 'summarize' AND lc.undone = 0 "
            "ORDER BY lc.id DESC",
            (book_id,),
        ).fetchall()
        author_created_ids = {
            int(r[0])
            for r in connection.execute(
                "SELECT DISTINCT target_id FROM author_edit "
                "WHERE book_id = ? AND target_table = 'lore_entry' AND action = 'create'",
                (book_id,),
            ).fetchall()
        }
        chronicle_map: dict[int, tuple[int, int]] = {}
        for cr in chronicle_rows:
            tid = int(cr["target_id"])
            if tid not in author_created_ids and tid not in chronicle_map:
                chronicle_map[tid] = (int(cr["chapter_id"]), int(cr["chapter_number"]))
        deleted_dates: dict[int, str] = {}
        if include_deleted:
            deleted_dates = dict(
                connection.execute(
                    "SELECT target_id, MAX(created_at) FROM author_edit "
                    "WHERE book_id = ? AND target_table = 'lore_entry' "
                    "AND action = 'delete' GROUP BY target_id",
                    (book_id,),
                ).fetchall()
            )
        for entry in entries:
            eid = int(entry["id"])
            entry["last_edited_at"] = edited_dates.get(eid)
            ch_info = chronicle_map.get(eid)
            entry["chronicle_chapter_id"] = ch_info[0] if ch_info else None
            entry["chronicle_chapter_number"] = ch_info[1] if ch_info else None
            if include_deleted and entry["deleted"]:
                entry["deleted_at"] = deleted_dates.get(eid)
        return entries
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/lore_entries", status_code=201)
def create_lore_entry(
    request: Request,
    book_id: int,
    lore_entry: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một mục sổ thiết lập mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_lore_entry(
            connection,
            book_id=book_id,
            lore_entry=lore_entry,
            _manual=True,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/lore_entries/{lore_entry_id}")
def update_lore_entry(
    request: Request,
    lore_entry_id: int,
    lore_entry: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin của một mục sổ thiết lập."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_lore_entry(
            connection,
            lore_entry_id=lore_entry_id,
            lore_entry=lore_entry,
            _action="update",
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/lore_entries/{lore_entry_id}", status_code=204)
def delete_lore_entry(request: Request, lore_entry_id: int) -> Response:
    """Đưa mục sổ thiết lập vào thùng rác (xóa mềm cả nhánh)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.delete_lore_entry(connection, lore_entry_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/lore_entries/{lore_entry_id}/undelete", status_code=204)
def undelete_lore_entry(request: Request, lore_entry_id: int) -> Response:
    """Lấy lại mục sổ thiết lập từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.undelete_lore_entry(connection, lore_entry_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/lore_entries/{lore_entry_id}/purge", status_code=204)
def purge_lore_entry(request: Request, lore_entry_id: int) -> Response:
    """Xóa hẳn một mục sổ thiết lập đang ở thùng rác cùng nhánh của nó."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_lore_entry(connection, lore_entry_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/plot_threads")
def list_plot_threads(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách tuyến truyện của một cuốn sách."""
    from app.world.plot_thread import _collect_plot_thread_progress_chapters

    connection = storage.open_database(request.app.state.database_path)
    try:
        threads = world.list_plot_threads(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        progress_map, chapter_numbers = _collect_plot_thread_progress_chapters(connection, book_id)
        for pt in threads:
            nums = set(progress_map.get(int(pt["id"]), set()))
            last_num = pt.get("last_progress_chapter_number")
            if last_num is not None and int(last_num) in chapter_numbers:
                nums.add(int(last_num))
            pt["progress_chapter_numbers"] = sorted(nums)
        return threads
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/plot_threads", status_code=201)
def create_plot_thread(
    request: Request,
    book_id: int,
    plot_thread: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một tuyến truyện mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_plot_thread(
            connection,
            book_id=book_id,
            plot_thread=plot_thread,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/plot_threads/{plot_thread_id}")
def update_plot_thread(
    request: Request,
    plot_thread_id: int,
    plot_thread: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin của một tuyến truyện."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_plot_thread(
            connection,
            plot_thread_id=plot_thread_id,
            plot_thread=plot_thread,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/plot_threads/{plot_thread_id}", status_code=204)
def delete_plot_thread(request: Request, plot_thread_id: int) -> Response:
    """Đưa tuyến truyện vào thùng rác (xóa mềm cả nhánh)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.delete_plot_thread(connection, plot_thread_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/plot_threads/{plot_thread_id}/undelete", status_code=204)
def undelete_plot_thread(request: Request, plot_thread_id: int) -> Response:
    """Lấy lại tuyến truyện từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.undelete_plot_thread(connection, plot_thread_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/plot_threads/{plot_thread_id}/purge", status_code=204)
def purge_plot_thread(request: Request, plot_thread_id: int) -> Response:
    """Xóa hẳn một tuyến truyện đang ở thùng rác cùng nhánh của nó."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_plot_thread(connection, plot_thread_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/plot_thread_health")
def get_plot_thread_health(
    request: Request,
    book_id: int,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Trả về danh sách tuyến ngủ quên và cảnh báo số tuyến đang chạy."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.get_plot_thread_health(
            connection,
            book_id=book_id,
            chapter_number=chapter_number,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


def _enrich_single_plot_unit_for_api(
    connection: Any,
    unit: dict[str, Any],
) -> dict[str, Any]:
    if unit.get("level") != "act":
        return unit
    from app.world.plan_review import _enrich_plot_units_for_api

    book_id = int(unit["book_id"])
    all_units = world.list_plot_units(connection, book_id=book_id)
    enriched = _enrich_plot_units_for_api(connection, book_id, all_units)
    for item in enriched:
        if int(item["id"]) == int(unit["id"]):
            return item
    return unit


@router.get("/api/books/{book_id}/plot_units")
def list_plot_units(
    request: Request,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi arc và hồi của một cuốn sách."""
    from app.world.plan_review import _enrich_plot_units_for_api

    connection = storage.open_database(request.app.state.database_path)
    try:
        units = world.list_plot_units(connection, book_id=book_id)
        return _enrich_plot_units_for_api(connection, book_id, units)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/plot_units", status_code=201)
def create_plot_unit(
    request: Request,
    book_id: int,
    plot_unit: Any = Body(...),
) -> dict[str, Any]:
    """Tạo mới một arc hoặc hồi cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        created = world.create_plot_unit(
            connection,
            book_id=book_id,
            plot_unit=plot_unit,
        )
        return _enrich_single_plot_unit_for_api(connection, created)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/plot_units/{plot_unit_id}")
def update_plot_unit(
    request: Request,
    plot_unit_id: int,
    plot_unit: Any = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin của một arc hoặc hồi."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        updated = world.update_plot_unit(
            connection,
            plot_unit_id=plot_unit_id,
            plot_unit=plot_unit,
        )
        return _enrich_single_plot_unit_for_api(connection, updated)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/plan_review/keep")
def _keep_plan_review_endpoint(
    request: Request,
    plot_unit_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Bỏ dấu 'Cần xem lại' của một chặng hoặc dàn ý chờ duyệt."""
    from app.world.plan_review import _PlanReviewStaleError, _keep_plan_review_item

    connection = storage.open_database(request.app.state.database_path)
    try:
        return _keep_plan_review_item(connection, plot_unit_id, payload)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except _PlanReviewStaleError as err:
        raise _http_error(409, str(err), code="er_stale_page") from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/close")
def close_plot_unit(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Đóng một arc hoặc hồi đang viết."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        updated = world.close_plot_unit(connection, plot_unit_id)
        return _enrich_single_plot_unit_for_api(connection, updated)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/reopen")
def reopen_plot_unit(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Mở lại một arc hoặc hồi đã đóng."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        updated = world.reopen_plot_unit(connection, plot_unit_id)
        return _enrich_single_plot_unit_for_api(connection, updated)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/open")
def open_plot_unit(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Mở viết một arc hoặc hồi đang ở trạng thái dự định."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        updated = world.open_plot_unit(connection, plot_unit_id)
        return _enrich_single_plot_unit_for_api(connection, updated)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/purge", status_code=204)
def purge_plot_unit(
    request: Request,
    plot_unit_id: int,
) -> Response:
    """Xóa hẳn một arc hoặc hồi dự định chưa gắn chương."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_plot_unit(connection, plot_unit_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/plot_units/{plot_unit_id}/close_report")
def build_arc_close_report(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Trả về báo cáo tuyến truyện khi đóng một arc."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.build_arc_close_report(connection, plot_unit_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/consolidate")
def consolidate_plot_unit(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Gọi AI gộp hồi hoặc gộp arc đã đóng."""
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("plot_unit_consolidate", plot_unit_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                cfg = _load_ai_config(request)
                return consolidate_pipeline.consolidate_plot_unit(
                    connection,
                    plot_unit_id,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except consolidate_pipeline._ConsolidateAIError as err:
        raise _http_error(
            502,
            str(err),
            code="er_ai_shape_twice",
            params={"task": "Gộp hồi"},
        ) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except AIGatewayError as err:
        raise _ai_action_502(err, task="Gộp hồi") from err


@router.post("/api/plot_units/{plot_unit_id}/plan_suggestion")
def suggest_plot_unit_plan(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any]:
    """Gọi AI đề xuất chia arc thành hồi hoặc chia hồi thành chặng."""
    from app.pipeline.action_lock import ActionInProgressError, acquire_ai_action_lock

    try:
        with acquire_ai_action_lock("plot_unit_plan", plot_unit_id):
            connection = storage.open_database(request.app.state.database_path)
            try:
                cfg = _load_ai_config(request)
                return plan_unit_pipeline.suggest_plot_unit_plan(
                    connection,
                    plot_unit_id,
                    config=cfg,
                    transport=request.app.state.ai_transport,
                )
            finally:
                connection.close()
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except plan_unit_pipeline._PlanUnitAIError as err:
        raise _http_error(
            502,
            str(err),
            code="er_ai_shape_twice",
            params={"task": "Chia chặng"},
        ) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    except AIGatewayError as err:
        raise _ai_action_502(err, task="Chia chặng") from err


@router.get("/api/plot_units/{plot_unit_id}/plan_suggestion")
def get_last_plan_suggestion(
    request: Request,
    plot_unit_id: int,
) -> dict[str, Any] | None:
    """Đọc đề xuất gần nhất đã lưu của arc hoặc hồi."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return plan_unit_pipeline.get_last_plan_suggestion(connection, plot_unit_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/plan_suggestion/accept")
def accept_plan_item(
    request: Request,
    plot_unit_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Nhận một mục đề xuất chia hồi / chia chặng với giá trị tác giả sửa."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Dữ liệu gửi lên không hợp lệ.")
    connection = storage.open_database(request.app.state.database_path)
    try:
        return plan_unit_pipeline.accept_plan_item(
            connection,
            plot_unit_id,
            item=payload.get("item"),
            value=payload.get("value"),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/plot_units/{plot_unit_id}/plan_suggestion/dismiss")
def dismiss_plan_item(
    request: Request,
    plot_unit_id: int,
    payload: Any = Body(...),
) -> dict[str, Any]:
    """Bỏ qua một mục trong bản đề xuất lưu của arc hoặc hồi."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Dữ liệu gửi lên không hợp lệ.")
    connection = storage.open_database(request.app.state.database_path)
    try:
        return plan_unit_pipeline.dismiss_plan_item(
            connection,
            plot_unit_id,
            item=payload.get("item"),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


def _fetch_deleted_dates(
    connection: sqlite3.Connection,
    book_id: int,
    target_table: str,
) -> dict[int, str]:
    """Lấy ngày bỏ vào thùng rác gần nhất cho một bảng theo author_edit."""
    return {
        int(row[0]): str(row[1])
        for row in connection.execute(
            "SELECT target_id, MAX(created_at) FROM author_edit "
            "WHERE book_id = ? AND target_table = ? AND action = 'delete' "
            "GROUP BY target_id",
            (book_id, target_table),
        ).fetchall()
    }


@router.get("/api/books/{book_id}/foreshadows")
def list_foreshadows(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách phục bút của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        items = world.list_foreshadows(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        touch_rows = connection.execute(
            "SELECT fe.id, fe.foreshadow_id, fe.chapter_id, c.number AS chapter_number, "
            "fe.action, fe.quote, fe.source, fe.plant_mode, fe.payoff_mode "
            "FROM foreshadow_event fe "
            "JOIN foreshadow f ON f.id = fe.foreshadow_id "
            "JOIN chapter c ON c.id = fe.chapter_id "
            "WHERE f.book_id = ? AND c.deleted = 0 "
            "ORDER BY c.number ASC, fe.id ASC",
            (book_id,),
        ).fetchall()
        touches_by_fs: dict[int, list[dict[str, Any]]] = {}
        for row in touch_rows:
            fs_id = int(row["foreshadow_id"])
            touches_by_fs.setdefault(fs_id, []).append(
                {
                    "id": int(row["id"]),
                    "chapter_id": int(row["chapter_id"]),
                    "chapter_number": int(row["chapter_number"]),
                    "action": row["action"],
                    "quote": row["quote"],
                    "source": row["source"],
                    "plant_mode": row["plant_mode"],
                    "payoff_mode": row["payoff_mode"],
                }
            )
        deleted_dates = (
            _fetch_deleted_dates(connection, book_id, "foreshadow")
            if include_deleted
            else {}
        )
        # Chỉ để màn hình đọc. Không thêm vào list_foreshadows vì các gói gửi AI cũng dùng hàm ấy.
        planned_units = {
            int(row["id"]): row["planned_plot_unit_id"]
            for row in connection.execute(
                "SELECT id, planned_plot_unit_id FROM foreshadow WHERE book_id = ?", (book_id,)
            )
        }
        enriched: list[dict[str, Any]] = []
        for item in items:
            fid = int(item["id"])
            out = {
                **item,
                "touches": touches_by_fs.get(fid, []),
                "planned_plot_unit_id": planned_units.get(fid),
            }
            if include_deleted and item["deleted"]:
                out["deleted_at"] = deleted_dates.get(fid)
            enriched.append(out)
        return enriched
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/foreshadows", status_code=201)
def create_foreshadow(
    request: Request,
    book_id: int,
    foreshadow: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một phục bút mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_foreshadow(
            connection,
            book_id=book_id,
            foreshadow=foreshadow,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/foreshadows/{foreshadow_id}")
def update_foreshadow(
    request: Request,
    foreshadow_id: int,
    foreshadow: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin của một phục bút."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_foreshadow(
            connection,
            foreshadow_id=foreshadow_id,
            foreshadow=foreshadow,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/foreshadows/{foreshadow_id}", status_code=204)
def delete_foreshadow(request: Request, foreshadow_id: int) -> Response:
    """Đưa phục bút vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.delete_foreshadow(connection, foreshadow_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/foreshadows/{foreshadow_id}/undelete", status_code=204)
def undelete_foreshadow(request: Request, foreshadow_id: int) -> Response:
    """Lấy lại phục bút từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.undelete_foreshadow(connection, foreshadow_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/foreshadows/{foreshadow_id}/purge", status_code=204)
def purge_foreshadow(request: Request, foreshadow_id: int) -> Response:
    """Xóa hẳn một phục bút đang ở thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_foreshadow(connection, foreshadow_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/foreshadow_health")
def get_foreshadow_health(
    request: Request,
    book_id: int,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Trả về trạng thái cổng bốn ô, luật nuôi và cảnh báo nợ truyện của sách."""
    from app.preset import get_effective_preset
    from app.world.foreshadow import (
        _fetch_book_foreshadow_events,
        _first_plant_chapter_number,
        _resolve_foreshadow_limits,
    )
    from app.world.plot_thread import _get_latest_written_chapter_number

    connection = storage.open_database(request.app.state.database_path)
    try:
        effective_chapter = (
            _get_latest_written_chapter_number(connection, book_id) + 1
            if chapter_number is None and storage.get_book(connection, book_id) is not None
            else chapter_number
        )
        health = world.get_foreshadow_health(
            connection,
            book_id=book_id,
            chapter_number=effective_chapter,
        )
        limits = _resolve_foreshadow_limits(get_effective_preset(connection, book_id))
        plot_units = world.list_plot_units(connection, book_id)
        chap_rows = connection.execute(
            "SELECT number, plot_unit_id FROM chapter "
            "WHERE book_id = ? AND deleted = 0 ORDER BY id ASC",
            (book_id,),
        ).fetchall()
        act_by_chap_num: dict[int, int] = {}
        acts_with_chapters: set[int] = set()
        for row in chap_rows:
            if row["plot_unit_id"] is not None:
                aid = int(row["plot_unit_id"])
                act_by_chap_num[int(row["number"])] = aid
                acts_with_chapters.add(aid)

        debts = world.list_foreshadows(connection, book_id, include_deleted=False)
        events_by_fs = _fetch_book_foreshadow_events(connection, book_id)
        planted_by_act: dict[int, int] = {}
        resolved_by_act: dict[int, int] = {}
        for fs in debts:
            fs_id = int(fs["id"])
            evs = events_by_fs.get(fs_id, [])
            first_plant = _first_plant_chapter_number(evs, fs["planted_chapter_number"])
            if first_plant is not None and int(first_plant) in act_by_chap_num:
                aid = act_by_chap_num[int(first_plant)]
                planted_by_act[aid] = planted_by_act.get(aid, 0) + 1
            if fs["status"] == "resolved":
                payoff_nums = [
                    int(ev["chapter_number"])
                    for ev in evs
                    if ev["action"] == "payoff"
                ]
                resolved_ch = (
                    payoff_nums[-1]
                    if payoff_nums
                    else fs["resolved_chapter_number"]
                )
                if resolved_ch is not None and int(resolved_ch) in act_by_chap_num:
                    aid = act_by_chap_num[int(resolved_ch)]
                    resolved_by_act[aid] = resolved_by_act.get(aid, 0) + 1

        act_balance: list[dict[str, Any]] = []
        act_num = 0
        for unit in plot_units:
            if unit.get("level") != "act":
                continue
            act_num += 1
            aid = int(unit["id"])
            if aid not in acts_with_chapters:
                continue
            act_balance.append(
                {
                    "plot_unit_id": aid,
                    "act_number": act_num,
                    "planted": planted_by_act.get(aid, 0),
                    "resolved": resolved_by_act.get(aid, 0),
                }
            )
        return dict(health, act_balance=act_balance, limits=limits)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/foreshadows/{foreshadow_id}/events")
def list_foreshadow_events(
    request: Request,
    foreshadow_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi lần chạm của một nợ truyện."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.list_foreshadow_events(connection, foreshadow_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/foreshadows/{foreshadow_id}/events", status_code=201)
def create_foreshadow_event(
    request: Request,
    foreshadow_id: int,
    foreshadow_event: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Tác giả ghi tay một lần chạm nợ truyện."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_foreshadow_event(
            connection,
            foreshadow_id=foreshadow_id,
            foreshadow_event=foreshadow_event,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/foreshadow_events/{foreshadow_event_id}/purge", status_code=204)
def purge_foreshadow_event(
    request: Request,
    foreshadow_event_id: int,
) -> Response:
    """Xóa hẳn một lần chạm nợ truyện."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_foreshadow_event(connection, foreshadow_event_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/address_suggestions")
def suggest_address_terms(
    request: Request,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
    self_term: str | None = None,
    listener_term: str | None = None,
) -> dict[str, Any]:
    """Tra gợi ý xưng hô cho một chiều từ bảng tham chiếu (chỉ đọc)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.suggest_address_terms(
            connection,
            book_id=book_id,
            speaker_character_id=speaker_character_id,
            listener_character_id=listener_character_id,
            self_term=self_term,
            listener_term=listener_term,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/address_terms")
def list_address_terms(
    request: Request,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi hàng xưng hô của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.list_address_terms(connection, book_id=book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/address_terms", status_code=201)
def create_address_term(
    request: Request,
    book_id: int,
    address_term: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Tạo một hàng xưng hô mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_address_term(
            connection,
            book_id=book_id,
            address_term=address_term,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/address_terms/{address_term_id}")
def update_address_term(
    request: Request,
    address_term_id: int,
    address_term: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa từng phần một hàng xưng hô."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_address_term(
            connection,
            address_term_id=address_term_id,
            address_term=address_term,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/address_terms/{address_term_id}/change", status_code=201)
def change_address_term(
    request: Request,
    address_term_id: int,
    change: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Đổi xưng hô: đóng hàng cũ và mở hàng mới kèm lý do."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.change_address_term(
            connection,
            address_term_id=address_term_id,
            change=change,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/address_terms/{address_term_id}/purge", status_code=204)
def purge_address_term(request: Request, address_term_id: int) -> Response:
    """Xóa hẳn một hàng xưng hô."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_address_term(connection, address_term_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


def _fetch_offstage_links_by_event(
    connection: sqlite3.Connection,
    event_ids: list[int],
) -> dict[int, tuple[int | None, int | None]]:
    """Tra id mục foreshadow hoặc story_fact gắn vào các sự kiện ngoài trang."""
    if not event_ids:
        return {}
    placeholders = ", ".join("?" for _ in event_ids)
    rows = connection.execute(
        f"SELECT story_event_id, target_table, target_id "
        f"FROM event_link "
        f"WHERE story_event_id IN ({placeholders}) "
        f"AND chapter_version_id IS NULL "
        f"AND target_table IN ('foreshadow', 'story_fact') "
        f"ORDER BY id ASC",
        tuple(event_ids),
    ).fetchall()
    result: dict[int, tuple[int | None, int | None]] = {}
    for row in rows:
        ev_id = int(row["story_event_id"])
        table = str(row["target_table"])
        target_id = int(row["target_id"])
        prev_fs, prev_sf = result.get(ev_id, (None, None))
        if table == "foreshadow" and prev_fs is None:
            result[ev_id] = (target_id, prev_sf)
        elif table == "story_fact" and prev_sf is None:
            result[ev_id] = (prev_fs, target_id)
    return result


@router.get("/api/books/{book_id}/story_events")
def list_story_events(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê sự kiện của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        events = world.list_story_events(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        if not events:
            return []
        characters = world.list_characters(
            connection,
            book_id=book_id,
            include_deleted=True,
        )
        names_by_character_id = {
            int(ch["id"]): str(ch["name"]) for ch in characters
        }
        profile = world.get_setting_profile(connection, book_id)
        offstage_ids = [
            int(ev["id"]) for ev in events if int(ev.get("offstage") or 0) == 1
        ]
        offstage_links = _fetch_offstage_links_by_event(connection, offstage_ids)
        deleted_dates = (
            _fetch_deleted_dates(connection, book_id, "story_event")
            if include_deleted
            else {}
        )
        enriched: list[dict[str, Any]] = []
        for ev in events:
            ev_id = int(ev["id"])
            fs_id, sf_id = offstage_links.get(ev_id, (None, None))
            story_date = world.story_day_to_date(ev.get("story_day"), profile)
            out = {
                **ev,
                "foreshadow_id": fs_id,
                "story_fact_id": sf_id,
                "content_display": world.strip_entity_ids(
                    ev.get("content"), names_by_character_id
                ),
                "story_date_text": world.format_story_date(
                    ev.get("story_day"), profile
                ),
                "story_date_iso": story_date.isoformat() if story_date else None,
            }
            if include_deleted and ev["deleted"]:
                out["deleted_at"] = deleted_dates.get(ev_id)
            enriched.append(out)
        return enriched
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/story_events", status_code=201)
def create_story_event(
    request: Request,
    book_id: int,
    story_event: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một sự kiện mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        created = world.create_story_event(
            connection,
            book_id=book_id,
            story_event=story_event,
        )
        if int(created.get("offstage") or 0) == 1:
            links = _fetch_offstage_links_by_event(connection, [int(created["id"])])
            fs_id, sf_id = links.get(int(created["id"]), (None, None))
            created = {**created, "foreshadow_id": fs_id, "story_fact_id": sf_id}
        else:
            created = {**created, "foreshadow_id": None, "story_fact_id": None}
        return created
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/story_events/{story_event_id}")
def update_story_event(
    request: Request,
    story_event_id: int,
    story_event: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin sự kiện."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        updated = world.update_story_event(
            connection,
            story_event_id=story_event_id,
            story_event=story_event,
        )
        if int(updated.get("offstage") or 0) == 1:
            links = _fetch_offstage_links_by_event(connection, [int(updated["id"])])
            fs_id, sf_id = links.get(int(updated["id"]), (None, None))
            updated = {**updated, "foreshadow_id": fs_id, "story_fact_id": sf_id}
        else:
            updated = {**updated, "foreshadow_id": None, "story_fact_id": None}
        return updated
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/story_events/{story_event_id}")
def delete_story_event(
    request: Request,
    story_event_id: int,
) -> dict[str, Any]:
    """Đưa sự kiện vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.delete_story_event(
            connection, story_event_id=story_event_id, _manual=True
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/story_events/{story_event_id}/undelete")
def undelete_story_event(
    request: Request,
    story_event_id: int,
) -> dict[str, Any]:
    """Lấy lại sự kiện từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.undelete_story_event(
            connection, story_event_id=story_event_id, _manual=True
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/story_events/{story_event_id}/purge", status_code=204)
def purge_story_event(
    request: Request,
    story_event_id: int,
) -> Response:
    """Xóa hẳn sự kiện đang ở thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_story_event(connection, story_event_id=story_event_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/calendar_marks")
def list_calendar_marks(
    request: Request,
    book_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mốc lịch của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        marks = world.list_calendar_marks(connection, book_id=book_id)
        if not marks:
            return []
        profile = world.get_setting_profile(connection, book_id)
        return [
            {
                **mark,
                "story_date_text": world.format_story_date(
                    mark.get("story_day"), profile
                ),
            }
            for mark in marks
        ]
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/calendar_marks", status_code=201)
def create_calendar_mark(
    request: Request,
    book_id: int,
    calendar_mark: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Tạo mốc lịch mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_calendar_mark(
            connection,
            book_id=book_id,
            calendar_mark=calendar_mark,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/calendar_marks/{calendar_mark_id}")
def update_calendar_mark(
    request: Request,
    calendar_mark_id: int,
    calendar_mark: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Cập nhật mốc lịch."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_calendar_mark(
            connection,
            calendar_mark_id=calendar_mark_id,
            calendar_mark=calendar_mark,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/calendar_marks/{calendar_mark_id}/purge", status_code=204)
def purge_calendar_mark(
    request: Request,
    calendar_mark_id: int,
) -> Response:
    """Xóa hẳn một mốc lịch."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_calendar_mark(connection, calendar_mark_id=calendar_mark_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/books/{book_id}/backward_story_days")
def find_backward_story_days(
    request: Request,
    book_id: int,
) -> list[dict[str, Any]]:
    """Tìm các chương có ngày truyện lùi so với chương liền trước."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.find_backward_story_days(connection, book_id=book_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/characters/{character_id}/character_goals")
def list_character_goals(
    request: Request,
    character_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mọi mục tiêu của nhân vật (mới trước)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        rows = world.list_character_goals(connection, character_id=character_id)
        return list(reversed(rows))
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/characters/{character_id}/character_goals", status_code=201)
def create_character_goal(
    request: Request,
    character_id: int,
    character_goal: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Tạo một mục tiêu mới cho nhân vật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_character(connection, character_id)
        return world.create_character_goal(
            connection,
            character_id=character_id,
            character_goal=character_goal,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/character_goals/{character_goal_id}")
def close_character_goal(
    request: Request,
    character_goal_id: int,
    character_goal: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Đóng một mục tiêu nhân vật với trạng thái achieved / failed / abandoned."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        g_row = connection.execute(
            "SELECT character_id FROM character_goal WHERE id = ?",
            (character_goal_id,),
        ).fetchone()
        if g_row is not None:
            _ensure_no_running_writing_run_for_character(connection, int(g_row[0]))
        for key in character_goal:
            if key not in ("status", "closed_chapter_number"):
                raise ValueError(f"Trường không hợp lệ khi đóng mục tiêu: '{key}'.")
        if "status" not in character_goal or character_goal["status"] is None:
            raise ValueError("Thiếu trường 'status'.")
        return world.close_character_goal(
            connection,
            character_goal_id=character_goal_id,
            status=character_goal["status"],
            closed_chapter_number=character_goal.get("closed_chapter_number"),
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/characters/{character_id}/now")
def get_character_now(
    request: Request,
    character_id: int,
) -> dict[str, Any]:
    """Lấy thẻ 'hiện tại' (now_text) của nhân vật từ lần Gộp hồi gần nhất."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return consolidate_pipeline.get_character_now(connection, character_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/characters/{character_id}/state_rows")
def list_state_rows(
    request: Request,
    character_id: int,
    open_only: bool = True,
) -> list[dict[str, Any]]:
    """Liệt kê hàng trạng thái đang mở của nhân vật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        book_id = _get_character_book_id(connection, character_id)
        return world.list_state_rows(
            connection,
            book_id=book_id,
            subject_character_id=character_id,
            open_only=open_only,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/state_rows/{state_row_id}")
def update_state_row(
    request: Request,
    state_row_id: int,
    state_row: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Ghim hoặc bỏ ghim hàng trạng thái."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        sr_row = connection.execute(
            "SELECT book_id FROM state_row WHERE id = ?",
            (state_row_id,),
        ).fetchone()
        if sr_row is not None:
            _ensure_no_running_writing_run_for_book(connection, int(sr_row[0]))
        return world.update_state_row(
            connection,
            state_row_id=state_row_id,
            state_row=state_row,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/characters/{character_id}/relations")
def list_relations(
    request: Request,
    character_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê quan hệ đang mở từ nhân vật này, kèm tên nhân vật đích."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        book_id = _get_character_book_id(connection, character_id)
        relations = world.list_relations(
            connection,
            book_id=book_id,
            from_character_id=character_id,
            open_only=True,
        )
        chars = world.list_characters(connection, book_id=book_id, include_deleted=True)
        name_by_id = {int(c["id"]): str(c["name"]) for c in chars}
        for rel in relations:
            rel["to_character_name"] = name_by_id.get(int(rel["to_character_id"]), "")
        return relations
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/character_pairs")
def list_character_pairs(
    request: Request,
    book_id: int,
    character_id: int | None = None,
) -> list[dict[str, Any]]:
    """Liệt kê thẻ đôi quan hệ của một sách (tùy chọn lọc theo nhân vật)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.list_character_pairs(
            connection,
            book_id=book_id,
            character_id=character_id,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/character_pairs", status_code=201)
def create_character_pair(
    request: Request,
    book_id: int,
    character_pair: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Tạo một thẻ đôi quan hệ mới cho cặp nhân vật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        _ensure_no_running_writing_run_for_book(connection, book_id)
        return world.create_character_pair(
            connection,
            book_id=book_id,
            pair=character_pair,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/character_pairs/{character_pair_id}")
def get_character_pair(
    request: Request,
    character_pair_id: int,
) -> dict[str, Any]:
    """Lấy chi tiết một thẻ đôi quan hệ."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        pair = world.get_character_pair(
            connection,
            character_pair_id=character_pair_id,
        )
        if pair is None:
            raise _http_error(
                404,
                f"Không tìm thấy thẻ đôi có id={character_pair_id}.",
                code="er_not_found",
                params={"thing_key": "er_thing_pair"},
            )
        return pair
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/character_pairs/{character_pair_id}")
def update_character_pair(
    request: Request,
    character_pair_id: int,
    character_pair: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Cập nhật thẻ đôi quan hệ và đồng bộ chiều quan hệ tương ứng."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        cp_row = connection.execute(
            "SELECT book_id FROM character_pair WHERE id = ?",
            (character_pair_id,),
        ).fetchone()
        if cp_row is not None:
            _ensure_no_running_writing_run_for_book(connection, int(cp_row[0]))
        return world.update_character_pair(
            connection,
            character_pair_id=character_pair_id,
            pair=character_pair,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/character_pairs/{character_pair_id}", status_code=204)
def delete_character_pair(
    request: Request,
    character_pair_id: int,
) -> Response:
    """Bỏ thẻ đôi quan hệ (giữ lại quan hệ và xưng hô)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        cp_row = connection.execute(
            "SELECT book_id FROM character_pair WHERE id = ?",
            (character_pair_id,),
        ).fetchone()
        if cp_row is not None:
            _ensure_no_running_writing_run_for_book(connection, int(cp_row[0]))
        world.delete_character_pair(
            connection,
            character_pair_id=character_pair_id,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/characters/{character_id}/character_core_versions")
def list_character_core_versions(
    request: Request,
    character_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê lịch sử thẻ lõi của nhân vật (mới trước)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        rows = world.list_character_core_versions(connection, character_id=character_id)
        return list(reversed(rows))
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.get("/api/books/{book_id}/story_facts")
def list_story_facts(
    request: Request,
    book_id: int,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Liệt kê danh sách sự thật theo dõi của một cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        facts = world.list_story_facts(
            connection,
            book_id=book_id,
            include_deleted=include_deleted,
        )
        ai_rows = connection.execute(
            "SELECT lc.target_id, c.number AS chapter_number "
            "FROM ledger_change lc "
            "JOIN chapter_version cv ON cv.id = lc.chapter_version_id "
            "JOIN chapter c ON c.id = cv.chapter_id "
            "WHERE c.book_id = ? AND c.deleted = 0 "
            "AND lc.target_table = 'character_knowledge' AND lc.undone = 0 "
            "ORDER BY lc.id DESC",
            (book_id,),
        ).fetchall()
        ai_chapter_map: dict[int, int] = {}
        for row in ai_rows:
            tid = int(row["target_id"])
            if tid not in ai_chapter_map:
                ai_chapter_map[tid] = int(row["chapter_number"])
        deleted_dates = (
            _fetch_deleted_dates(connection, book_id, "story_fact")
            if include_deleted
            else {}
        )
        enriched: list[dict[str, Any]] = []
        for fact in facts:
            fid = int(fact["id"])
            new_k_rows = [
                {
                    **kr,
                    "ai_chapter_number": (
                        ai_chapter_map.get(int(kr["id"]))
                        if kr.get("source") == "ai"
                        else None
                    ),
                }
                for kr in (fact.get("knowledge") or [])
            ]
            out = {**fact, "knowledge": new_k_rows}
            if include_deleted and fact["deleted"]:
                out["deleted_at"] = deleted_dates.get(fid)
            enriched.append(out)
        return enriched
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/books/{book_id}/story_facts", status_code=201)
def create_story_fact(
    request: Request,
    book_id: int,
    story_fact: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Thêm một sự thật theo dõi mới cho cuốn sách."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.create_story_fact(
            connection,
            book_id=book_id,
            story_fact=story_fact,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/story_facts/{story_fact_id}")
def update_story_fact(
    request: Request,
    story_fact_id: int,
    story_fact: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Sửa thông tin một sự thật theo dõi."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.update_story_fact(
            connection,
            story_fact_id=story_fact_id,
            story_fact=story_fact,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete("/api/story_facts/{story_fact_id}", status_code=204)
def delete_story_fact(request: Request, story_fact_id: int) -> Response:
    """Đưa sự thật theo dõi vào thùng rác (xóa mềm)."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.delete_story_fact(connection, story_fact_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/story_facts/{story_fact_id}/undelete", status_code=204)
def undelete_story_fact(request: Request, story_fact_id: int) -> Response:
    """Lấy lại sự thật theo dõi từ thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.undelete_story_fact(connection, story_fact_id, _manual=True)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.post("/api/story_facts/{story_fact_id}/purge", status_code=204)
def purge_story_fact(request: Request, story_fact_id: int) -> Response:
    """Xóa hẳn một sự thật theo dõi đang ở thùng rác."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.purge_story_fact(connection, story_fact_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


@router.get("/api/story_facts/{story_fact_id}/knowledge")
def list_character_knowledge(
    request: Request,
    story_fact_id: int,
) -> list[dict[str, Any]]:
    """Liệt kê mức biết của các nhân vật đối với một sự thật theo dõi."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.list_character_knowledge(connection, story_fact_id)
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()


@router.put("/api/story_facts/{story_fact_id}/knowledge/{character_id}")
def set_character_knowledge(
    request: Request,
    story_fact_id: int,
    character_id: int,
    knowledge: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Đặt hoặc thay toàn bộ hàng ai biết của nhân vật cho một sự thật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        return world.set_character_knowledge(
            connection,
            story_fact_id=story_fact_id,
            character_id=character_id,
            knowledge=knowledge,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.delete(
    "/api/story_facts/{story_fact_id}/knowledge/{character_id}",
    status_code=204,
)
def remove_character_knowledge(
    request: Request,
    story_fact_id: int,
    character_id: int,
) -> Response:
    """Xóa hàng ai biết của nhân vật đối với một sự thật."""
    connection = storage.open_database(request.app.state.database_path)
    try:
        world.remove_character_knowledge(
            connection,
            story_fact_id=story_fact_id,
            character_id=character_id,
        )
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    finally:
        connection.close()
    return Response(status_code=204)


