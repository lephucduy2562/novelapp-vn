"""Kiểm thử 8d.4: cách viết, kế hoạch mở đầu, bắt đầu viết thì điều đã chọn sang mục Cốt truyện."""

from __future__ import annotations

import sqlite3
import threading

from fastapi.testclient import TestClient
import pytest

from app import world
from app.world.opening_draft import cut_at_sentence
from tests.test_book_setup_ai_8d2 import (  # noqa: F401  (ai, client là fixture dùng chung)
    FakeAI,
    _create,
    _direct,
    _save,
    ai,
    client,
)
from tests.test_book_setup_world_8d3 import _card, _post, _setting, _suggest, _with_direction


def _thread(label: str, **changes) -> dict:
    return {
        "debt": None, "label": label, "content": f"Nội dung {label}.", "action": "open", "category": "secret",
        "seed": {"ref": "C-1", "detail": "Một chi tiết."}, "twist": None, **changes,
    }


def _plan(**changes) -> dict:
    return {
        "stages": ["Chặng 1 (2 chương): Về quê.", "Chặng 2 (Chương 3–6): Mặc cả.", "Ở lại."],
        "turn_stage": 2,
        "cast": {"focus": ["C-1"], "may_appear": ["C-2"], "absent": []},
        "hidden_threads": [
            _thread("Khoản vay"), _thread("Trang vở", category="foreshadow"),
            _thread("Hiểu lầm", category="misunderstanding"), _thread("Đi xa", category="unsaid"),
        ],
        "no_longer_fits": [],
        "act_revise": [],
        **changes,
    }


def _units(client: TestClient, book: str) -> dict[str, list[dict]]:
    rows = client.get(f"{book}/plot_units").json()
    return {level: [u for u in rows if u["level"] == level] for level in ("arc", "act")}


def _threads(client: TestClient, book: str) -> list[dict]:
    return client.get(f"{book}/foreshadows").json()


def _own_preset(client: TestClient, book: str) -> dict:
    return client.get("/api/presets", params={"book_id": book.rsplit("/", 1)[1]}).json()["config_json"]


def _with_people(client: TestClient, ai: FakeAI, **body) -> str:
    book = _with_direction(client, ai, **body)
    _post(client, book, "accept_people")
    return book


def _split(client: TestClient, ai: FakeAI, book: str, **changes) -> dict:
    ai.replies.append(_plan(**changes))
    return _post(client, book, "plan_unit")


def _writing(setup: dict, **changes) -> dict:
    return {**setup["writing"], **changes}


def _edit_plan(setup: dict, **changes) -> dict:
    plan = setup["opening_draft"]["plan"]
    return {
        "plan": {
            "created_at": plan["created_at"], "stages": plan["stages"], "cast": plan["cast"],
            "hidden_threads": [{k: t[k] for k in ("id", "is_picked")} for t in plan["hidden_threads"]],
            **changes,
        }
    }


# ---------------------------------------------------------------- Cách viết


def test_writing_goes_straight_to_the_book_and_only_keeps_differences(client, ai) -> None:
    book = _with_people(client, ai)
    setup = client.get(f"{book}/book_setup").json()
    assert setup["writing"] == {
        "narrative_pov": "third_limited", "pov_character_id": None, "plot_density": "balanced",
        "chapter_length_words": 3000, "style_note": "",
    }
    person = setup["opening_draft"]["people"][1]["id"]
    saved = _save(
        client, book,
        writing=_writing(setup, narrative_pov="first_person", pov_character_id=person, plot_density="driven", style_note="Kể chậm."),
    )
    profile = client.get(f"{book}/setting_profile").json()
    assert (profile["narrative_pov"], profile["pov_character_id"]) == ("first_person", person)
    own = _own_preset(client, book)
    assert own == {"plot_density": "driven", "style_note": "Kể chậm."}
    # Chọn lại như Thiết lập chung thì sách trở lại dùng chung.
    _save(client, book, writing=_writing(saved, plot_density="balanced", style_note=""))
    assert _own_preset(client, book) == {}


@pytest.mark.parametrize(
    "bad",
    [
        {"chapter_length_words": 200}, {"chapter_length_words": "3000"}, {"style_note": "x" * 1001},
        {"narrative_pov": "omniscient"}, {"pov_character_id": 999}, {"plot_density": "fast"}, {"extra": 1},
    ],
)
def test_bad_writing_is_refused_whole(client, ai, bad: dict) -> None:
    book = _with_people(client, ai)
    setup = client.get(f"{book}/book_setup").json()
    _save(client, book, 400, writing={**_writing(setup, style_note="Mới.", narrative_pov="first_person"), **bad})
    assert client.get(f"{book}/book_setup").json()["writing"] == setup["writing"]


def test_writing_keeps_the_setting_and_survives_finishing(client, ai) -> None:
    book = _with_people(client, ai, author_text="Ý.", setting_choice_json={"cultural_sphere": "vn_indigenous"})
    setup = client.get(f"{book}/book_setup").json()
    _save(client, book, writing=_writing(setup, narrative_pov="second_person"))
    _post(client, book, "finish")
    profile = client.get(f"{book}/setting_profile").json()
    assert (profile["cultural_sphere"], profile["narrative_pov"]) == ("vn_indigenous", "second_person")


# ---------------------------------------------------------- Kế hoạch mở đầu


def test_opening_comes_from_the_direction_and_edits_reach_the_ai(client, ai) -> None:
    book = _with_people(client, ai)
    setup = _save(client, book, author_note="Bỏ ông Sáu.", current_step="opening")
    chosen = setup["chosen_direction_json"]
    draft = setup["opening_draft"]
    assert (draft["purpose"], draft["end_state"]) == (chosen["first_act"], chosen["first_act_end"])
    assert (draft["planned_chapters"], draft["plan"]) == (12, None)
    assert _units(client, book) == {"arc": [], "act": []}  # mở xem thì chưa ghi gì vào sách
    _save(client, book, opening={"purpose": "Chị về nhà.", "planned_chapters": 10})
    ready = _split(client, ai, book)
    sent = ai.user_text()
    for text in ("Chị về nhà.", chosen["first_act_end"], chosen["premise"], chosen["engine"], "Bỏ ông Sáu.", "10"):
        assert text in sent
    plan = ready["opening_draft"]["plan"]
    # AI không ghi số chương ở chặng cuối thì lấy phần còn lại: 10 - 2 - 4.
    assert plan["stages"] == [
        {"text": "Về quê.", "chapter_count": 2, "is_turn": False},
        {"text": "Mặc cả.", "chapter_count": 4, "is_turn": True},
        {"text": "Ở lại.", "chapter_count": 4, "is_turn": False},
    ]
    ids = [p["id"] for p in ready["opening_draft"]["people"]]
    assert plan["cast"] == {"focus": ids[:1], "may_appear": ids[1:], "absent": []}  # người AI bỏ sót vẫn có chỗ
    assert [t["is_picked"] for t in plan["hidden_threads"]] == [True, True, True, False]
    assert _units(client, book)["act"][0]["stage_notes"] == ""
    assert _threads(client, book) == []


def test_accepting_writes_what_is_on_screen(client, ai) -> None:
    book = _with_people(client, ai)
    setup = _split(client, ai, book)
    plan = setup["opening_draft"]["plan"]
    ids = [p["id"] for p in setup["opening_draft"]["people"]]
    stages = [
        {"text": "Chị  về\nquê.", "chapter_count": 3, "is_turn": False},
        {"text": "Mặc cả.", "chapter_count": 1, "is_turn": True},
    ]
    picks = [{"id": t["id"], "is_picked": t["id"] == 3} for t in plan["hidden_threads"]]
    cast = {"focus": ids[1:2], "may_appear": ids[2:], "absent": ids[:1]}
    _save(client, book, opening=_edit_plan(setup, stages=stages, cast=cast, hidden_threads=picks))
    _post(client, book, "finish", accept_opening=True)
    units = _units(client, book)
    assert (len(units["arc"]), len(units["act"])) == (1, 1)
    act = units["act"][0]
    assert act["parent_id"] == units["arc"][0]["id"]
    assert act["stage_notes"] == "Chặng 1 (3 chương): Chị về quê.\nChặng 2 (1 chương): Mặc cả. (điểm ngoặt)"
    assert (act["turn"], act["cast_json"]) == ("Mặc cả.", cast)
    assert [s["chapter_count"] for s in act["stage_items"]] == [3, 1]
    threads = _threads(client, book)
    assert [(t["label"], t["weight"]) for t in threads] == [("Đi xa", "major")]
    assert "Một chi tiết." in threads[0]["payoff_plan"]
    connection = sqlite3.connect(client.app.state.database_path)
    assert connection.execute("SELECT planned_plot_unit_id FROM foreshadow").fetchall() == [(act["id"],)]
    connection.close()
    # Đã nhận rồi thì mục Cốt truyện không mời nhận lại.
    assert client.get(f"/api/plot_units/{act['id']}/plan_suggestion").json() is None


def test_accepting_is_all_or_nothing(client, ai, monkeypatch) -> None:
    book = _with_people(client, ai)
    _split(client, ai, book)

    def fail(*_args, **_kwargs):
        raise ValueError("hỏng giữa chừng")

    monkeypatch.setattr("app.world.opening_draft.create_foreshadow", fail)
    _post(client, book, "finish", 400, accept_opening=True)
    assert client.get(f"{book}/book_setup").json()["setup_status"] == "preparing"
    assert _units(client, book)["act"][0]["stage_notes"] == ""


def test_walking_all_six_parts_leaves_the_ready_page_clean(client, ai) -> None:
    book = _with_direction(client, ai)
    ai.replies.append(_setting())
    _suggest(client, book)
    _post(client, book, "accept_world")
    people = _post(client, book, "accept_people")["people_draft"]["people"]
    ai.replies.append(_card())
    _post(client, book, "card_suggest", character_id=people[0]["character_id"])
    _post(client, book, "choose_card", character_id=people[0]["character_id"], pick=0, routed_indexes=[])
    setup = _save(client, book, current_step="writing")
    _save(client, book, writing=_writing(setup, pov_character_id=people[0]["character_id"]))
    _save(client, book, current_step="opening")
    _split(client, ai, book)
    _post(client, book, "finish", accept_opening=True)
    rows = {r["condition"]: r for r in client.get(f"{book}/readiness").json()["conditions"]}
    assert {name: rows[name]["status"] for name in ("main_characters", "act_plan", "address_terms")} == dict.fromkeys(
        ("main_characters", "act_plan", "address_terms"), "ok"
    ), rows


def test_changing_direction_marks_the_plan_old_and_nothing_is_lost(client, ai) -> None:
    book = _with_people(client, ai)
    before = _split(client, ai, book)
    assert "opening" not in before["stale_steps"]
    changed = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    assert "opening" in changed["stale_steps"]
    assert changed["opening_draft"]["plan"] == before["opening_draft"]["plan"]
    kept = _save(client, book, keep_step="opening")
    assert "opening" not in kept["stale_steps"]
    # Lời nói thêm cũng vào mục đích của arc, nên đổi lời ấy cũng là đổi.
    assert "opening" in _save(client, book, author_note="Khác đi.")["stale_steps"]
    renewed = _save(client, book, renew_opening=True)
    assert "opening" not in renewed["stale_steps"]
    assert renewed["opening_draft"]["plan"] is None
    assert renewed["opening_draft"]["purpose"] == renewed["chosen_direction_json"]["first_act"]
    _split(client, ai, book)
    units = _units(client, book)
    assert (len(units["arc"]), len(units["act"])) == (1, 1)  # làm lại không sinh thêm arc
    assert f"\n{renewed['chosen_direction_json']['premise']}\n" in units["arc"][0]["purpose"]


def test_plan_changes_from_an_old_window_or_broken_are_refused(client, ai) -> None:
    book = _with_people(client, ai)
    _save(client, book, 400, opening={"plan": {}})  # chưa có chặng nào
    setup = _split(client, ai, book)
    assert _save(client, book, 400, opening=_edit_plan(setup, created_at="cũ"))["code"] == "bs_plan_changed"
    one = {"text": "A", "chapter_count": 2, "is_turn": True}
    first = setup["opening_draft"]["people"][0]["id"]
    for bad in (
        {"stages": [one, one]},
        {"stages": [{**one, "text": " "}]},
        {"stages": [{**one, "chapter_count": 21}]},
        {"stages": [{**one, "chapter_count": True}]},
        {"stages": [{**one, "text": "x" * 1999, "is_turn": False}] * 2},
        {"cast": {"focus": [first], "may_appear": [first], "absent": []}},
        {"cast": {"focus": []}},
        {"hidden_threads": [{"id": 9, "is_picked": True}]},
        {"hidden_threads": [{"id": 0, "is_picked": 1}]},
    ):
        _save(client, book, 400, opening=_edit_plan(setup, **bad))
    for bad in ({"purpose": " "}, {"planned_chapters": 0}, {"planned_chapters": 61}, {"act_id": 1}):
        _save(client, book, 400, opening=bad)
    assert client.get(f"{book}/book_setup").json()["opening_draft"] == setup["opening_draft"]
    _save(client, book, opening=_edit_plan(setup, stages=[]))  # bỏ hết chặng thì được


def test_a_person_removed_from_the_book_does_not_block_finishing(client, ai) -> None:
    book = _with_people(client, ai)
    setup = _split(client, ai, book)
    gone = setup["opening_draft"]["people"][0]["id"]
    assert client.delete(f"/api/characters/{gone}").status_code in (200, 204)
    _post(client, book, "finish", accept_opening=True)
    cast = _units(client, book)["act"][0]["cast_json"]
    assert gone not in {i for ids in cast.values() for i in ids}


def test_plan_error_stays_until_retried_and_shows_on_the_shelf(client, ai) -> None:
    def waiting() -> dict:
        return client.get("/api/shelf").json()["setup_books"][0]

    book = _with_people(client, ai)
    ai.replies += [{"stages": []}, {"stages": []}]
    _post(client, book, "plan_unit", 502)
    assert waiting()["waiting_item"]["kind"] == "plan_error"
    assert waiting()["current_step"] == "opening"
    assert _save(client, book, opening={"planned_chapters": 9})["ai_error"]["role"] == "plan_unit"
    assert _split(client, ai, book)["ai_error"] is None
    assert waiting()["waiting_item"]["kind"] == "plan_waiting"


def test_stopping_keeps_no_plan_and_leaving_early_is_safe(client, ai) -> None:
    book = _with_people(client, ai)
    ai.gate = threading.Event()
    ai.replies.append(_plan())
    thread = threading.Thread(target=lambda: client.post(f"{book}/book_setup/plan_unit"))
    thread.start()
    assert ai.arrived.wait(20)
    assert client.get("/api/shelf").json()["setup_books"][0]["waiting_item"]["kind"] == "plan_running"
    _post(client, book, "stop_ai")
    ai.gate.set()
    thread.join(20)
    setup = client.get(f"{book}/book_setup").json()
    assert (setup["ai_run"], setup["ai_error"], setup["opening_draft"]["plan"]) == (None, None, None)


def test_the_chosen_setting_reaches_the_ai_when_both_parts_are_skipped(client, ai) -> None:
    choice = {"cultural_sphere": "east_asian_sinosphere", "temporal_era": "pre_modern"}
    book = _with_direction(client, ai, setting_choice_json=choice)
    _split(client, ai, book)
    assert "nếp Trung Hoa" in ai.user_text()
    # Đổi bối cảnh sau đó thì sách theo câu mới, kể cả khi vào viết.
    _save(client, book, setting_choice_json={**choice, "cultural_sphere": "vn_indigenous"})
    _post(client, book, "finish")
    profile = client.get(f"{book}/setting_profile").json()
    assert (profile["cultural_sphere"], profile["temporal_era"]) == ("vn_indigenous", "pre_modern")


def test_plan_of_the_old_direction_stays_marked_old(client, ai) -> None:
    """Cửa sổ khác đổi hướng rồi viết lại hai ô khi AI còn đang chia chặng theo hướng cũ."""
    book = _with_people(client, ai)
    ai.gate = threading.Event()
    ai.replies.append(_plan())
    thread = threading.Thread(target=lambda: client.post(f"{book}/book_setup/plan_unit"))
    thread.start()
    assert ai.arrived.wait(20)
    _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    _save(client, book, renew_opening=True)
    ai.gate.set()
    thread.join(20)
    setup = client.get(f"{book}/book_setup").json()
    assert setup["opening_draft"]["plan"] and "opening" in setup["stale_steps"]


# ------------------------------------------------------------ Vào viết luôn


def test_finish_now_with_a_direction_makes_one_arc_and_one_act(client, ai) -> None:
    book = _with_direction(client, ai)
    setup = _save(client, book, author_note="Thêm một con mèo.")
    assert (setup["arc_source"], setup["is_arc_purpose_cut"]) == ("direction", False)
    _post(client, book, "finish")
    units = _units(client, book)
    chosen = setup["chosen_direction_json"]
    assert units["arc"][0]["purpose"] == (
        f"Tác giả dặn, đúng hơn mọi điều ghi bên dưới: Thêm một con mèo.\n{chosen['premise']}\n{chosen['engine']}"
    )
    act = units["act"][0]
    assert (act["purpose"], act["end_state"], act["stage_notes"]) == (chosen["first_act"], chosen["first_act_end"], "")
    _post(client, book, "finish")  # bấm hai lần không ra hai arc
    assert len(_units(client, book)["arc"]) == 1


def test_finish_now_never_takes_the_unaccepted_plan(client, ai) -> None:
    book = _with_people(client, ai)
    _split(client, ai, book)
    _save(client, book, opening={"purpose": "Chị về nhà."})
    _save(client, book, chosen_direction={"round_index": 0, "direction_index": 0})
    _post(client, book, "finish")
    act = _units(client, book)["act"][0]
    assert (act["purpose"], act["stage_notes"], act["turn"], act["cast_json"]) == ("Chị về nhà.", "", "", None)
    assert _threads(client, book) == []


def test_finish_now_after_changing_direction_follows_the_new_one(client, ai) -> None:
    for accept in (False, True):
        book = _with_people(client, ai)
        _split(client, ai, book)
        setup = _save(client, book, opening={"purpose": "Chữ của hướng cũ."})
        setup = _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
        _post(client, book, "finish", accept_opening=accept)
        units = _units(client, book)
        assert units["arc"][0]["purpose"].startswith(setup["chosen_direction_json"]["premise"])
        expected = "Chữ của hướng cũ." if accept else setup["chosen_direction_json"]["first_act"]
        assert units["act"][0]["purpose"] == expected
        assert bool(units["act"][0]["stage_notes"]) is accept


def test_old_suggestion_is_not_offered_after_changing_direction(client, ai) -> None:
    book = _with_people(client, ai)
    _split(client, ai, book)
    _save(client, book, chosen_direction={"round_index": 0, "direction_index": 1})
    _post(client, book, "finish")
    act = _units(client, book)["act"][0]
    assert client.get(f"/api/plot_units/{act['id']}/plan_suggestion").json() is None


def test_accepting_adds_its_own_arc_next_to_one_made_elsewhere(client, ai) -> None:
    book = _with_direction(client, ai)
    assert client.post(f"{book}/plot_units", json={"level": "arc", "purpose": "Của tôi."}).status_code == 201
    _post(client, book, "finish", accept_opening=True)
    assert (len(_units(client, book)["arc"]), len(_units(client, book)["act"])) == (2, 1)


def test_a_stage_longer_than_the_screen_allows_is_shortened(client, ai) -> None:
    book = _with_people(client, ai)
    setup = _split(client, ai, book, stages=["Chặng 1 (30 chương): A.", "Chặng 2 (2 chương): B."])
    assert [s["chapter_count"] for s in setup["opening_draft"]["plan"]["stages"]] == [20, 2]
    _save(client, book, opening=_edit_plan(setup))


def test_chapter_counts_without_brackets_reach_the_plot(client, ai) -> None:
    """AI ghi "3 chương — …" thì giữ đúng số ấy, và Cốt truyện không ghi số chương hai lần."""
    book = _with_people(client, ai)
    counts = [3, 2, 3, 2, 2]
    setup = _split(client, ai, book, stages=[f"{n} chương — Đoạn {i}: kể tiếp." for i, n in enumerate(counts, 1)])
    assert [s["chapter_count"] for s in setup["opening_draft"]["plan"]["stages"]] == counts
    _post(client, book, "finish", accept_opening=True)
    assert _units(client, book)["act"][0]["stage_notes"].splitlines() == [
        f"Chặng {i} ({n} chương): Đoạn {i}: kể tiếp." + (" (điểm ngoặt)" if i == 2 else "")
        for i, n in enumerate(counts, 1)
    ]


def test_finish_now_with_only_an_idea_keeps_the_authors_words(client, ai) -> None:
    book = _create(client, author_text="Một cô gái về quê.\nCô không nói với ai.")
    ai.replies.append(
        {"understood": "x", "mismatch": "", "questions": [
            {"question": f"Câu {i}?", "options": [{"label": f"L{j}", "detail": f"D{j}"} for j in range(3)]} for i in range(3)
        ]}
    )
    assert client.post(f"{book}/book_setup/story_questions").status_code == 200
    answers = [{"pick": 1, "text": "Và thêm."}, {"pick": "ai", "text": ""}, None]
    setup = _save(client, book, question_answers={"round_index": 0, "answers": answers})
    assert setup["arc_source"] == "idea"
    _post(client, book, "finish")
    units = _units(client, book)
    assert units["act"] == []
    assert units["arc"][0]["purpose"] == (
        "Một cô gái về quê.\nCô không nói với ai.\nHỏi: Câu 0?\nTrả lời: L1: D1 Và thêm."
    )


def test_finish_now_with_only_a_setting_makes_nothing(client, ai) -> None:
    book = _create(client, setting_choice_json={"temporal_era": "pre_modern"})
    assert client.get(f"{book}/book_setup").json()["arc_source"] is None
    _post(client, book, "finish")
    assert _units(client, book) == {"arc": [], "act": []}


def test_unchosen_directions_are_not_copied(client, ai) -> None:
    from tests.test_book_setup_ai_8d2 import _three

    book = _create(client, author_text="Ý của tôi.")
    ai.replies.append(_three("H"))
    _direct(client, book)
    _post(client, book, "finish")
    assert _units(client, book)["arc"][0]["purpose"] == "Ý của tôi."


def test_long_idea_is_cut_at_a_sentence_and_said_so(client, ai) -> None:
    text = "Câu này dài vừa đủ. " * 150
    book = _create(client, author_text=text)
    assert client.get(f"{book}/book_setup").json()["is_arc_purpose_cut"] is True
    _post(client, book, "finish")
    purpose = _units(client, book)["arc"][0]["purpose"]
    assert 1900 < len(purpose) <= 2000 and purpose.endswith("vừa đủ.")
    assert client.get(f"{book}/book_setup").json()["author_text"] == text


def test_an_arc_made_elsewhere_is_left_alone(client, ai) -> None:
    book = _with_direction(client, ai)
    assert client.post(f"{book}/plot_units", json={"level": "arc", "purpose": "Của tôi."}).status_code == 201
    _post(client, book, "finish")
    units = _units(client, book)
    assert ([u["purpose"] for u in units["arc"]], units["act"]) == (["Của tôi."], [])


def test_copying_and_starting_are_one_transaction(client, ai, monkeypatch) -> None:
    book = _create(client, author_text="Ý.")
    real = world.book_setup.create_plot_unit

    def make_then_fail(*args, **kwargs):
        real(*args, **kwargs)
        raise sqlite3.IntegrityError("hỏng")

    monkeypatch.setattr("app.world.book_setup.create_plot_unit", make_then_fail)
    with pytest.raises(sqlite3.IntegrityError):
        _post(client, book, "finish")
    assert client.get(f"{book}/book_setup").json()["setup_status"] == "preparing"
    assert _units(client, book)["arc"] == []


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        ("Ngắn.", 10, "Ngắn."),
        ("Một. Hai. Ba", 10, "Một. Hai."),
        ("Giá 3.500 đồng thôi", 7, "Giá"),
        ('Cô nói: "Đi." Rồi đi.', 14, 'Cô nói: "Đi."'),
        ("abcdefghij", 4, "abcd"),
        ("Dòng một\nDòng hai dài", 14, "Dòng một"),
        ("Tên\nmột câu dài không có dấu chấm nào", 20, "Tên\nmột câu dài"),
    ],
)
def test_cut_at_sentence(text: str, limit: int, expected: str) -> None:
    assert cut_at_sentence(text, limit) == expected


@pytest.mark.parametrize("kind", ["idea", "direction", "plan"])
def test_the_outline_role_really_reads_what_was_copied(client, ai, kind: str) -> None:
    """Vào mục Cốt truyện chưa đủ: vai lập dàn ý chương 1 phải thấy (LOT_LUOI L71)."""
    from app.context_pack import build_context_pack

    if kind == "idea":
        book = _create(client, author_text="Cô giấu chuyện bán nhà.")
        wanted = ["Cô giấu chuyện bán nhà."]
    else:
        book = _with_people(client, ai)
        chosen = client.get(f"{book}/book_setup").json()["chosen_direction_json"]
        wanted = [chosen["premise"], chosen["first_act"], chosen["first_act_end"]]
    if kind == "plan":
        _split(client, ai, book)
        wanted += ["Về quê.", "Khoản vay"]
    _post(client, book, "finish", accept_opening=kind == "plan")
    created = client.post(f"{book}/chapters", json={"title": "Chương 1"})
    assert created.status_code == 201, created.text
    connection = sqlite3.connect(client.app.state.database_path)
    connection.row_factory = sqlite3.Row
    pack = str(build_context_pack(connection, created.json()["id"], "outline"))
    connection.close()
    assert [text for text in wanted if text not in pack] == []
