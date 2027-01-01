"""Router API nơi thiết lập sách (book_setup)."""

from collections.abc import Callable
import sqlite3
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request

from app import storage
from app import world
from app.ai_gateway import AIGatewayError, AIGatewayStoppedError
from app.api import _ai_action_502
from app.api.pipeline import _load_ai_config
from app.pipeline.action_lock import ActionInProgressError
from app.pipeline.book_setup_run import (
    BookSetupAIError,
    BookSetupRun,
    forget_book_setup_error,
    hold_book_setup_run,
    read_book_setup_ai_state,
    stop_book_setup_run,
)
from app.pipeline.card_suggest import _CardSuggestAIError
from app.pipeline.opening_plan import suggest_opening_plan as request_opening_plan
from app.pipeline.plan_unit import _PlanUnitAIError
from app.pipeline.setting_suggest import suggest_setting as request_setting
from app.pipeline.setup_card import choose_setup_card as choose_card
from app.pipeline.setup_card import list_setup_cards
from app.pipeline.setup_card import suggest_setup_card as request_setup_card
from app.pipeline.story_directions import suggest_story_directions as request_story_directions
from app.pipeline.story_questions import ask_story_questions as request_story_questions

router = APIRouter()


def _run(request: Request, work: Callable[[sqlite3.Connection], dict[str, Any]]) -> dict[str, Any]:
    connection = storage.open_database(request.app.state.database_path)
    try:
        setup = work(connection)
        return {
            # Bản nháp thô không cần cho màn: world_draft và people_draft đã khớp với dữ liệu thật.
            **{key: value for key, value in setup.items() if key != "setting_draft_json"},
            "cards": list_setup_cards(connection, setup),
            **read_book_setup_ai_state(connection, setup["book_id"]),
        }
    except AIGatewayStoppedError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except ActionInProgressError as err:
        raise HTTPException(status_code=409, detail=str(err)) from err
    except (AIGatewayError, BookSetupAIError, _CardSuggestAIError, _PlanUnitAIError) as err:
        raise _ai_action_502(err, task="Thiết lập sách") from err
    except LookupError as err:
        raise HTTPException(status_code=404, detail=str(err)) from err
    except ValueError as err:
        raise HTTPException(status_code=400, detail=str(err)) from err
    finally:
        connection.close()


@router.post("/api/book_setups", status_code=201)
def create_book_setup(
    request: Request,
    author_text: Any = Body("", embed=True),
    setting_choice_json: Any = Body(None, embed=True),
    allow_empty: bool = Body(False, embed=True),
) -> dict[str, Any]:
    """Tạo sách đang thiết lập từ chữ hoặc lựa chọn đầu tiên, hoặc để trống mà đi tiếp."""
    return _run(
        request,
        lambda conn: world.create_book_setup(
            conn, author_text, setting_choice_json, allow_empty=allow_empty
        ),
    )


@router.get("/api/books/{book_id}/book_setup")
def get_book_setup(request: Request, book_id: int) -> dict[str, Any]:
    """Đọc phần đang thiết lập của sách."""
    return _run(request, lambda conn: world.get_book_setup(conn, book_id))


@router.patch("/api/books/{book_id}/book_setup")
def update_book_setup(
    request: Request,
    book_id: int,
    changes: dict[str, Any] = Body(...),
) -> dict[str, Any]:
    """Lưu dở phần đang thiết lập."""

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        setup = world.update_book_setup(conn, book_id, changes)
        forget_book_setup_error(conn, book_id)
        return setup

    return _run(request, work)


@router.post("/api/books/{book_id}/book_setup/finish")
def finish_book_setup(
    request: Request,
    book_id: int,
    accept_opening: bool = Body(False, embed=True),
) -> dict[str, Any]:
    """Bắt đầu viết; accept_opening: nhận cả Kế hoạch mở đầu đang hiện, "Vào viết luôn" thì không."""

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        setup = world.finish_book_setup(conn, book_id, accept_opening=accept_opening)
        stop_book_setup_run(conn, book_id)
        return setup

    return _run(request, work)


def _ask_ai(
    request: Request,
    book_id: int,
    role: str,
    work: Callable[[sqlite3.Connection, BookSetupRun, dict[str, Any]], dict[str, Any]],
    **options: Any,
) -> dict[str, Any]:
    def held(conn: sqlite3.Connection) -> dict[str, Any]:
        world.require_preparing_book(conn, book_id)
        # Thiếu kết nối AI cũng là lỗi của lượt này, để màn báo ở đúng một chỗ.
        with hold_book_setup_run(conn, book_id, role, **options) as run:
            setup = work(conn, run, _load_ai_config(request))
        return setup

    return _run(request, held)


@router.post("/api/books/{book_id}/book_setup/story_questions")
def ask_story_questions(request: Request, book_id: int) -> dict[str, Any]:
    """AI đọc ý tưởng rồi hỏi thêm; không còn gì cần hỏi thì đưa luôn ba hướng."""
    transport = request.app.state.ai_transport

    def work(conn: sqlite3.Connection, run: BookSetupRun, config: dict[str, Any]) -> dict[str, Any]:
        setup = request_story_questions(conn, book_id, run, config, transport)
        latest = setup["question_rounds_json"][-1]
        if latest["questions"] or latest["mismatch"]:
            return setup
        run.switch_role("story_directions")
        return request_story_directions(conn, book_id, run, config, transport)

    return _ask_ai(request, book_id, "story_questions", work)


@router.post("/api/books/{book_id}/book_setup/story_directions")
def suggest_story_directions(
    request: Request,
    book_id: int,
    request_note: str = Body("", embed=True),
) -> dict[str, Any]:
    """AI đưa ba hướng truyện; các lần trước vẫn giữ."""
    return _ask_ai(
        request,
        book_id,
        "story_directions",
        lambda conn, run, config: request_story_directions(
            conn, book_id, run, config, request.app.state.ai_transport
        ),
        request_note=request_note.strip(),
    )


@router.post("/api/books/{book_id}/book_setup/setting_suggest")
def suggest_setting(
    request: Request,
    book_id: int,
    power_only: bool = Body(False, embed=True),
) -> dict[str, Any]:
    """AI dựng thế giới theo hướng đã chọn; power_only thì chỉ viết lại phần sức mạnh."""
    return _ask_ai(
        request,
        book_id,
        "setting_suggest",
        lambda conn, run, config: request_setting(
            conn, book_id, run, config, request.app.state.ai_transport
        ),
        power_only=power_only,
    )


@router.post("/api/books/{book_id}/book_setup/accept_world")
def accept_setup_world(request: Request, book_id: int) -> dict[str, Any]:
    """Nhận phần thế giới vào sách."""
    return _run(request, lambda conn: world.accept_setup_world(conn, book_id))


@router.post("/api/books/{book_id}/book_setup/accept_people")
def accept_setup_people(request: Request, book_id: int) -> dict[str, Any]:
    """Nhận những người đang tích vào sổ nhân vật."""
    return _run(request, lambda conn: world.accept_setup_people(conn, book_id))


@router.post("/api/books/{book_id}/book_setup/card_suggest")
def suggest_setup_card(
    request: Request,
    book_id: int,
    character_id: int = Body(..., embed=True),
) -> dict[str, Any]:
    """AI viết ba bản hồ sơ cho một người đã nhận."""
    return _ask_ai(
        request,
        book_id,
        "card_suggest",
        lambda conn, run, config: request_setup_card(
            conn, book_id, run, config, request.app.state.ai_transport
        ),
        character_id=character_id,
    )


@router.post("/api/books/{book_id}/book_setup/choose_card")
def choose_setup_card(
    request: Request,
    book_id: int,
    character_id: Any = Body(..., embed=True),
    pick: Any = Body(..., embed=True),
    routed_indexes: Any = Body([], embed=True),
) -> dict[str, Any]:
    """Chọn một bản hồ sơ, kèm các mục AI tách riêng."""

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        return choose_card(conn, book_id, character_id, pick, routed_indexes)

    return _run(request, work)


@router.post("/api/books/{book_id}/book_setup/plan_unit")
def suggest_opening_plan(request: Request, book_id: int) -> dict[str, Any]:
    """AI chia phần đầu truyện thành các chặng."""
    return _ask_ai(
        request,
        book_id,
        "plan_unit",
        lambda conn, run, config: request_opening_plan(
            conn, book_id, run, config, request.app.state.ai_transport
        ),
    )


@router.post("/api/books/{book_id}/book_setup/stop_ai")
def stop_book_setup_ai(request: Request, book_id: int) -> dict[str, Any]:
    """Dừng việc AI đang làm; những gì đã có giữ nguyên."""

    def work(conn: sqlite3.Connection) -> dict[str, Any]:
        setup = world.get_book_setup(conn, book_id)
        stop_book_setup_run(conn, book_id)
        return setup

    return _run(request, work)
