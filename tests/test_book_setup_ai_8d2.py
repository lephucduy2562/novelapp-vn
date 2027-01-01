"""Kiểm thử 8d.2: AI hỏi thêm, ba hướng truyện, chọn hướng, dừng và báo việc ở Tủ sách."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sqlite3
import threading
import time

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai_gateway import AIGatewayStoppedError
from app.config import save_config
from app.main import create_app
from app.pipeline import story_directions, story_questions
from app.pipeline.book_setup_run import BookSetupRun, save_unless_stopped
from app.pipeline.role_prompt import load_prompt_file

CONFIG = {
    "connection": {"first_token_timeout_s": 30, "stream_gap_timeout_s": 30, "retry_count": 0},
    "defaults": {"chat_model": "m", "embedding_model": ""},
    "provider": [{"name": "p", "kind": "openai_compatible", "base_url": "http://ai.test/v1", "api_key": "x"}],
    "model": [{"name": "m", "provider": "p", "max_output_tokens": 65536}],
}


def _question(text: str, options: int = 3) -> dict:
    return {"question": text, "options": [{"label": f"L{i}", "detail": f"D{i}"} for i in range(options)]}


def _asked(*questions: dict, mismatch: str = "") -> dict:
    return {"understood": "Hiểu ý.", "mismatch": mismatch, "questions": list(questions)}


def _direction(title: str, **changes) -> dict:
    return {
        "title": title,
        "premise": f"Truyện {title}.",
        "engine": "Còn chuyện dài.",
        "opening": "Mở đầu.",
        "first_act": "Chục chương.",
        "first_act_end": "Đã khác.",
        "people": [
            {"name": "Thư", "gender": "nữ", "age": 28, "role": "main", "relation_to_main": "", "main_to_person": "", "about": "A."},
            {"name": "Lợi", "gender": "Nam", "age": None, "role": "support", "relation_to_main": "hàng xóm", "main_to_person": "hàng xóm", "about": "B."},
        ],
        "differs": "Khác.",
        "ai_decided": ["Tên người."],
        "to_check": [],
        **changes,
    }


def _three(prefix: str) -> dict:
    return {"directions": [_direction(f"{prefix}{i}") for i in range(1, 4)]}


class FakeAI:
    """Trả lần lượt các câu trả lời đã xếp sẵn; giữ lại mọi gói đã nhận."""

    def __init__(self) -> None:
        self.replies: list = []
        self.sent: list[dict] = []
        self.gate: threading.Event | None = None
        self.arrived = threading.Event()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.read().decode("utf-8")))
        reply = self.replies.pop(0)
        if self.gate is not None:
            self.arrived.set()
            assert self.gate.wait(20)
        if isinstance(reply, int):
            return httpx.Response(reply, json={"error": "hỏng"})
        reason = "stop"
        if isinstance(reply, tuple):
            reply, reason = reply
        text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
        return httpx.Response(
            200,
            json={"model": "m", "choices": [{"message": {"content": text}, "finish_reason": reason}], "usage": {}},
        )

    def user_text(self, index: int = -1) -> str:
        return self.sent[index]["messages"][1]["content"]


@pytest.fixture()
def ai() -> FakeAI:
    return FakeAI()


@pytest.fixture()
def client(tmp_path: Path, ai: FakeAI):
    save_config(CONFIG, tmp_path / "config.toml")
    app = create_app(database_path=str(tmp_path / "test.db"), config_path=str(tmp_path / "config.toml"))
    app.state.ai_transport = httpx.MockTransport(ai)
    with TestClient(app, base_url="http://localhost") as tc:
        assert tc.post("/api/auth/setup", json={"password": "matkhau123"}).status_code == 204
        yield tc


def _create(client: TestClient, **body) -> str:
    res = client.post("/api/book_setups", json=body or {"author_text": "Một cô gái về quê bán nhà."})
    assert res.status_code == 201, res.text
    return f"/api/books/{res.json()['book_id']}"


def _ask(client: TestClient, book: str, status: int = 200) -> dict:
    res = client.post(f"{book}/book_setup/story_questions")
    assert res.status_code == status, res.text
    return res.json()


def _direct(client: TestClient, book: str, status: int = 200, **body) -> dict:
    res = client.post(f"{book}/book_setup/story_directions", json=body)
    assert res.status_code == status, res.text
    return res.json()


def _save(client: TestClient, book: str, status: int = 200, **changes) -> dict:
    res = client.patch(f"{book}/book_setup", json=changes)
    assert res.status_code == status, res.text
    return res.json()


def _answers(round_index: int, *answers) -> dict:
    return {
        "round_index": round_index,
        "answers": [a if a is None else {"pick": a[0], "text": a[1]} for a in answers],
    }


def _waiting(client: TestClient) -> tuple[str | None, str]:
    row = client.get("/api/shelf").json()["setup_books"][0]
    return (row["waiting_item"] or {}).get("kind"), row["current_step"]


def test_questions_then_directions_send_what_the_author_said(client: TestClient, ai: FakeAI) -> None:
    book = _create(
        client,
        author_text="Một cô gái về quê bán nhà.",
        setting_choice_json={"cultural_sphere": "vn_indigenous", "story_elements": []},
    )
    ai.replies = [_asked(*[_question(f"Q{i}") for i in range(1, 5)])]
    setup = _ask(client, book)
    first = setup["question_rounds_json"][0]
    assert [q["question"] for q in first["questions"]] == ["Q1", "Q2", "Q3"]  # thừa thì bỏ từ cuối
    assert first["understood"] == "Hiểu ý." and first["scenes"] is False
    assert _waiting(client) == ("questions_waiting", "idea")
    assert ai.sent[0]["messages"][0]["content"] == load_prompt_file("story_questions.md")[0]
    text = ai.user_text()
    for line in (
        "Một cô gái về quê bán nhà.",
        "- Nếp sống: Việt Nam",
        "- Thời đại: chưa biết",
        "- Sức mạnh: chưa biết",
        "- Điều đặc biệt: Không có",
        "lượt hỏi thứ 1",
    ):
        assert line in text
    assert "Các câu đã hỏi" not in text

    _save(client, book, question_answers=_answers(0, (1, "Có lúc buồn cười."), (None, "Ý riêng."), None))
    ai.replies = [_asked(_question("R1"), _question("R2"), _question("R3"))]
    setup = _ask(client, book)
    assert [q["question"] for q in setup["question_rounds_json"][1]["questions"]] == ["R1", "R2"]
    text = ai.user_text()
    assert "- Hỏi: Q1\n  Trả lời: L1: D1 Có lúc buồn cười." in text
    assert "- Hỏi: Q2\n  Trả lời: Ý riêng." in text
    assert "- Hỏi: Q3\n  Trả lời: (Tác giả để bạn chọn giúp.)" in text
    assert "lượt hỏi thứ 2" in text

    assert _ask(client, book, 400)["code"] == "bs_round_changed"  # không có lượt ba
    client.post(f"{book}/book_setup/stop_ai")  # bỏ lời báo lỗi của lần vừa rồi

    ai.replies = [_three("A")]
    setup = _direct(client, book)
    assert ai.sent[-1]["max_tokens"] == 32000
    assert "Hỏi: R1" in ai.user_text() and "đã đưa lần trước" not in ai.user_text()
    assert setup["current_step"] == "direction" and setup["stale_steps"] == []
    people = setup["direction_rounds_json"][0]["directions"][0]["people"]
    assert [p["gender"] for p in people] == ["female", "male"]
    assert _waiting(client) == ("directions_waiting", "direction")


def test_empty_idea_asks_four_scenes_then_second_round(client: TestClient, ai: FakeAI) -> None:
    assert client.post("/api/book_setups", json={}).status_code == 400
    book = _create(client, allow_empty=True)
    ai.replies = [_asked(_question("Cảnh?", 3)), _asked(_question("Cảnh?", 5), _question("Thừa"))]
    first = _ask(client, book)["question_rounds_json"][0]
    assert len(ai.sent) == 2  # ba cảnh là thiếu nên gọi lại
    assert first["scenes"] is True and len(first["questions"]) == 1
    assert len(first["questions"][0]["options"]) == 4
    assert "(Tác giả chưa viết gì.)" in ai.user_text()
    assert _waiting(client)[0] == "scenes_waiting"

    _save(client, book, question_answers=_answers(0, (2, "")))
    ai.replies = [_asked(_question("Tiếp?"))]
    second = _ask(client, book)["question_rounds_json"][1]
    assert second["scenes"] is False
    assert "Trả lời: L2: D2" in ai.user_text()


def test_no_question_left_goes_straight_to_directions(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    ai.replies = [_asked(), _three("A")]
    setup = _ask(client, book)
    assert setup["current_step"] == "direction" and len(setup["direction_rounds_json"]) == 1

    # Có chỗ chưa khớp thì phải dừng lại cho tác giả xem, dù AI không hỏi câu nào.
    other = _create(client)
    ai.replies = [_asked(mismatch="Bạn chọn đời thật mà viết có hệ thống.")]
    setup = _ask(client, other)
    assert setup["current_step"] == "idea" and setup["direction_rounds_json"] == []
    assert _waiting(client)[0] == "mismatch_waiting"


@pytest.mark.parametrize(
    "replies",
    [
        ["không phải json", "vẫn không"],
        [{"directions": [_direction("A")]}, {"directions": [_direction("A"), _direction("B")]}],
        [(_three("A"), "length"), (_three("A"), "length")],
        [{"directions": [_direction("A", people=[]), _direction("B"), _direction("C")]}] * 2,
        [{"directions": [_direction("A", engine=" "), _direction("B"), _direction("C")]}] * 2,
    ],
)
def test_broken_directions_are_retried_once_and_never_saved(client: TestClient, ai: FakeAI, replies) -> None:
    book = _create(client)
    ai.replies = copy.deepcopy(replies)
    body = _direct(client, book, 502)
    assert body["code"] == "bs_ai_incomplete"
    assert len(ai.sent) == 2
    setup = client.get(f"{book}/book_setup").json()
    assert setup["direction_rounds_json"] == [] and setup["current_step"] == "idea"
    assert setup["ai_run"] is None
    assert setup["ai_error"]["role"] == "story_directions"
    assert setup["ai_error"]["code"] == "bs_ai_incomplete"
    assert _waiting(client) == ("directions_error", "direction")

    ai.replies = ["hỏng một lần", _three("A")]
    setup = _direct(client, book)
    assert setup["ai_error"] is None and len(setup["direction_rounds_json"]) == 1


def test_gateway_error_and_missing_config_are_remembered(client: TestClient, ai: FakeAI, tmp_path: Path) -> None:
    book = _create(client)
    ai.replies = [401]
    _ask(client, book, 502)
    assert client.get(f"{book}/book_setup").json()["ai_error"]["error_kind"] == "auth_error"
    (tmp_path / "config.toml").unlink()
    _ask(client, book, 409)
    error = client.get(f"{book}/book_setup").json()["ai_error"]
    assert error["code"] == "er_ai_not_set" and error["detail"].startswith("Chưa cài")
    assert _waiting(client)[0] == "questions_error"


def test_more_directions_choose_note_and_title(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    ai.replies = [_three("A"), _three("B")]
    _direct(client, book)
    setup = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    assert setup["title"] == "A2"
    assert _waiting(client)[0] == "direction_chosen"

    setup = _direct(client, book, request_note=" Bớt buồn. ")
    text = ai.user_text()
    assert "- A1: Truyện A1. Nguồn chuyện lâu dài: Còn chuyện dài." in text and "Bớt buồn." in text
    assert [r["request_note"] for r in setup["direction_rounds_json"]] == ["", "Bớt buồn."]
    assert setup["chosen_direction_json"]["title"] == "A2"  # xin thêm không làm mất hướng đã chọn
    assert _waiting(client)[0] == "directions_waiting"  # ba hướng mới còn chờ xem

    ai.replies = ["hỏng", "hỏng"]
    _direct(client, book, 502, request_note="Vui hơn.")
    assert client.get(f"{book}/book_setup").json()["ai_error"]["request_note"] == "Vui hơn."

    setup = _save(client, book, chosen_direction={"round_index": 1, "direction_index": 0}, author_note="Thêm mưa.")
    assert (setup["title"], setup["author_note"]) == ("B1", "Thêm mưa.")
    assert setup["ai_error"] is None and _waiting(client)[0] == "direction_chosen"
    assert _save(client, book, title="Tên của tôi")["title"] == "Tên của tôi"
    # Tên tác giả tự đặt thì đổi hướng không ghi đè
    setup = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 2})
    assert setup["title"] == "Tên của tôi" and setup["chosen_direction_json"]["title"] == "A3"
    assert _save(client, book, 400, title="  ")["code"] == "sh_title_need"
    for bad in ({"round_index": 2, "direction_index": 0}, {"round_index": 0, "direction_index": 3}, {"round_index": -1, "direction_index": 0}, None):
        _save(client, book, 400, chosen_direction=bad)


def test_editing_idea_marks_directions_old_until_kept(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    ai.replies = [_asked(_question("Q1"), _question("Q2")), _three("A")]
    _ask(client, book)
    _save(client, book, question_answers=_answers(0, (0, ""), None))
    setup = _direct(client, book)
    # Để AI chọn giúp câu chưa trả lời thì không phải là đổi ý
    assert _save(client, book, question_answers=_answers(0, (0, ""), ("ai", "")))["stale_steps"] == []
    assert _save(client, book, question_answers=_answers(0, (1, ""), None))["stale_steps"] == ["direction"]
    assert _save(client, book, question_answers=_answers(0, (0, ""), None))["stale_steps"] == []

    old_basis = setup["idea_basis"]
    setup = _save(client, book, author_text="Một chàng trai lên phố.")
    assert setup["idea_basis"] != old_basis and setup["stale_steps"] == ["direction"]
    assert len(setup["direction_rounds_json"]) == 1  # không tự xóa
    assert _save(client, book, keep_step="direction")["stale_steps"] == []

    # Hỏi lại theo ý mới: câu đã trả lời đi kèm, câu bỏ dở thì không
    ai.replies = [_asked(_question("N1"), _question("N2"), _question("N3"))]
    setup = _ask(client, book)
    assert "Hỏi: Q1" in ai.user_text() and "Hỏi: Q2" not in ai.user_text()
    assert len(setup["question_rounds_json"][1]["questions"]) == 2
    assert _save(client, book, 400, question_answers=_answers(0, (0, ""), None))["code"] == "bs_round_changed"


def test_bad_answers_are_rejected(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    _save(client, book, 400, question_answers=_answers(0, (0, "")))
    ai.replies = [_asked(_question("Q1"))]
    _ask(client, book)
    for bad in ((3, ""), (-1, ""), (True, ""), ("khác", ""), (0, 5)):
        _save(client, book, 400, question_answers=_answers(0, bad))
    _save(client, book, 400, question_answers=_answers(0, (0, ""), (0, "")))
    _save(client, book, 400, keep_step="direction")
    assert client.get(f"{book}/book_setup").json()["question_rounds_json"][0]["questions"][0]["answer"] is None


def _run_in_thread(client: TestClient, path: str) -> tuple[threading.Thread, list]:
    out: list = []
    thread = threading.Thread(target=lambda: out.append(client.post(path)))
    thread.start()
    return thread, out


@pytest.mark.parametrize("how", ["stop", "trash", "finish"])
def test_stopped_run_never_saves_its_late_answer(client: TestClient, ai: FakeAI, how: str) -> None:
    book = _create(client)
    ai.gate = threading.Event()
    ai.replies = [_asked(_question("Q1"))]
    thread, out = _run_in_thread(client, f"{book}/book_setup/story_questions")
    assert ai.arrived.wait(10)
    running = client.get(f"{book}/book_setup").json()["ai_run"]
    assert running["role"] == "story_questions" and running["started_at"]
    row = client.get("/api/shelf").json()["setup_books"][0]["waiting_item"]
    assert row == {"kind": "questions_running", "started_at": running["started_at"]}
    assert client.post(f"{book}/book_setup/story_directions").status_code == 409  # mỗi sách một lượt

    if how == "stop":
        assert client.post(f"{book}/book_setup/stop_ai").json()["ai_run"] is None
    elif how == "trash":
        assert client.delete(book).status_code == 204
    else:
        assert client.post(f"{book}/book_setup/finish").json()["ai_run"] is None
    ai.gate.set()
    thread.join(20)
    assert out[0].status_code == 409
    if how == "trash":
        client.post(f"{book}/undelete")
    setup = client.get(f"{book}/book_setup").json()
    assert setup["question_rounds_json"] == [] and setup["ai_run"] is None and setup["ai_error"] is None
    assert setup["author_text"] == "Một cô gái về quê bán nhà."


def test_new_run_after_stop_is_not_touched_by_the_old_one(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    old_gate = ai.gate = threading.Event()
    ai.replies = [_asked(_question("Cũ")), _asked(_question("Mới"))]
    old_thread, _ = _run_in_thread(client, f"{book}/book_setup/story_questions")
    assert ai.arrived.wait(10)
    client.post(f"{book}/book_setup/stop_ai")
    ai.arrived.clear()
    new_gate = ai.gate = threading.Event()
    new_thread, _ = _run_in_thread(client, f"{book}/book_setup/story_questions")
    assert ai.arrived.wait(10)
    old_gate.set()
    old_thread.join(20)
    time.sleep(0.1)
    assert client.get(f"{book}/book_setup").json()["ai_run"] is not None
    new_gate.set()
    new_thread.join(20)
    rounds = client.get(f"{book}/book_setup").json()["question_rounds_json"]
    assert [r["questions"][0]["question"] for r in rounds] == ["Mới"]


def test_stop_right_before_saving_still_blocks_the_save() -> None:
    """Bấm Dừng đúng lúc AI vừa trả lời xong, chưa kịp ghi."""
    run = BookSetupRun("story_questions")
    run.stop_event.set()
    saved = []
    with pytest.raises(AIGatewayStoppedError):
        save_unless_stopped(run, lambda: saved.append(1))
    assert saved == []


def test_trashed_or_started_book_cannot_ask_ai(client: TestClient, ai: FakeAI) -> None:
    book = _create(client)
    client.delete(book)
    assert _ask(client, book, 400)["code"] == "er_trashed"
    client.post(f"{book}/undelete")
    client.post(f"{book}/book_setup/finish")
    assert _direct(client, book, 400)["code"] == "bs_already_ready"
    assert ai.sent == []


def test_calls_are_logged_with_book(client: TestClient, ai: FakeAI, tmp_path: Path) -> None:
    book = _create(client)
    ai.replies = [_asked(_question("Q1"))]
    _ask(client, book)
    conn = sqlite3.connect(tmp_path / "test.db")
    row = conn.execute("SELECT role, book_id, writing_run_id, prompt_version FROM writing_step").fetchone()
    conn.close()
    assert row == ("story_questions", int(book.rsplit("/", 1)[1]), None, '{"story_questions": 4}')


def test_check_functions_accept_only_complete_answers() -> None:
    assert story_questions.check_story_questions({"questions": []}, scenes=False) == []
    assert story_questions.check_story_questions({"questions": []}, scenes=True)
    assert story_questions.check_story_questions({"questions": ["chữ"]}, scenes=False)
    assert story_questions.check_story_questions({"questions": [{"question": "Q", "options": "x"}]}, scenes=False)
    assert story_directions.check_story_directions(_three("A")) == []
    no_main = _three("A")
    for person in no_main["directions"][2]["people"]:
        person["role"] = "support"
    assert [e["code"] for e in story_directions.check_story_directions(no_main)] == ["main"]
    assert story_directions.check_story_directions({"directions": ["a", "b", "c"]})


def test_shelf_shows_new_questions_over_old_directions(client: TestClient, ai: FakeAI) -> None:
    """Sửa ý sau khi có ba hướng rồi được hỏi lại: Tủ sách nhắc câu hỏi mới tới khi trả lời hết."""
    book = _create(client)
    ai.replies = [_three("A"), _asked(_question("N1"))]
    _direct(client, book)
    _save(client, book, author_text="Một chàng trai lên phố.")
    assert _waiting(client) == ("directions_waiting", "direction")
    _ask(client, book)
    assert _waiting(client) == ("questions_waiting", "idea")
    _save(client, book, question_answers=_answers(0, (0, "")))
    assert _waiting(client) == ("directions_waiting", "direction")
