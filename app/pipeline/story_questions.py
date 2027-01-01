"""Vai story_questions: đọc ý của tác giả rồi hỏi thêm vài câu trước khi đưa ba hướng (GĐ8d 8d.2)."""

import sqlite3
from typing import Any

import httpx

from app.api import _tag_error
from app.pipeline.book_setup_run import (
    BookSetupRun,
    build_setup_input_blocks,
    call_setup_role,
    clean_text,
    save_unless_stopped,
)
from app.world import MAX_QUESTION_ROUNDS, add_question_round, get_book_setup, list_setup_answers

_MAX_FIRST_QUESTIONS = 3
_MAX_LATER_QUESTIONS = 2
_MIN_OPTIONS = 3
_MAX_OPTIONS = 4


def check_story_questions(
    data: dict[str, Any], *, scenes: bool, limit: int = _MAX_FIRST_QUESTIONS
) -> list[dict[str, Any]]:
    """Kiểm khuôn các câu sẽ dùng; scenes: tác giả để trống nên phải có đủ bốn cảnh để chọn."""
    questions = data.get("questions")
    if not isinstance(questions, list) or (scenes and not questions):
        return [{"code": "questions", "message": '"questions" phải là danh sách câu hỏi.'}]
    need = _MAX_OPTIONS if scenes else _MIN_OPTIONS
    errors = []
    for index, question in enumerate(questions[:limit], start=1):
        options = question.get("options") if isinstance(question, dict) else None
        labels = [
            clean_text(option.get("label"))
            for option in (options if isinstance(options, list) else [])
            if isinstance(option, dict)
        ]
        if not isinstance(question, dict) or not clean_text(question.get("question")):
            errors.append({"code": "question", "message": f"Câu hỏi {index} chưa có lời hỏi."})
        elif len(labels) < need or not all(labels):
            errors.append(
                {"code": "options", "message": f"Câu hỏi {index} phải có đủ {need} phương án, mỗi phương án có label."}
            )
    return errors


def ask_story_questions(
    connection: sqlite3.Connection,
    book_id: int,
    run: BookSetupRun,
    config: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Xin một lượt câu hỏi rồi ghi vào nơi thiết lập."""
    setup = get_book_setup(connection, book_id)
    asked = [r for r in setup["question_rounds_json"] if r["basis"] == setup["idea_basis"]]
    if len(asked) >= MAX_QUESTION_ROUNDS:
        raise _tag_error(ValueError("AI đã hỏi đủ hai lượt cho ý tưởng này."), "bs_round_changed")
    is_first = not list_setup_answers(setup)
    scenes = is_first and not setup["author_text"].strip()
    run.scenes = scenes
    # Câu hỏi trước quan trọng hơn câu hỏi sau, nên thừa thì bỏ từ cuối.
    limit = 1 if scenes else _MAX_FIRST_QUESTIONS if is_first else _MAX_LATER_QUESTIONS
    data = call_setup_role(
        connection,
        book_id,
        run,
        [
            *build_setup_input_blocks(setup),
            f"## Lượt hỏi\nĐây là lượt hỏi thứ {1 if is_first else 2}.",
        ],
        lambda answer: check_story_questions(answer, scenes=scenes, limit=limit),
        config=config,
        transport=transport,
    )
    question_round = {
        "basis": setup["idea_basis"],
        "scenes": scenes,
        "understood": clean_text(data.get("understood")),
        "mismatch": clean_text(data.get("mismatch")),
        "questions": [
            {
                "question": clean_text(question["question"]),
                "options": [
                    {"label": clean_text(option["label"]), "detail": clean_text(option.get("detail"))}
                    for option in [o for o in question["options"] if isinstance(o, dict)][:_MAX_OPTIONS]
                ],
                "answer": None,
            }
            for question in data["questions"][:limit]
        ],
    }
    return save_unless_stopped(
        run, lambda: add_question_round(connection, book_id, question_round)
    )
