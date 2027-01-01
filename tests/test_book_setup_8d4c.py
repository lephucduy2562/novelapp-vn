"""Kiểm thử 8d.4c: lúc tạo sách chỉ ghi điều đã có, và lời tác giả không bị cắt trước chữ của AI (Q264)."""

from __future__ import annotations

import copy
import json
import unicodedata

import pytest

from app import storage, world
from app.context_pack import build_context_pack
from app.pipeline import build_card_suggest_packet
from app.world.opening_draft import build_arc_purpose
from tests.test_book_setup_ai_8d2 import (  # noqa: F401  (ai, client là fixture dùng chung)
    _create,
    _direct,
    _save,
    _three,
    ai,
    client,
)
from tests.test_book_setup_opening_8d4 import _plan, _units
from tests.test_book_setup_world_8d3 import (
    PEOPLE,
    _card,
    _characters,
    _payload,
    _post,
    _setting,
    _suggest,
    _with_direction,
)

NOTE = "Hạnh và Sáu chưa từng gặp nhau. CÂU CUỐI CỦA TÁC GIẢ."
LEAD = "Tác giả dặn, đúng hơn mọi điều ghi bên dưới: "


def _people(**changes) -> list[dict]:
    return [{**copy.deepcopy(p), "later": f"SAU NÀY {p['name']} đổi khác.", **changes} for p in PEOPLE]


def _direction_text(premise: str = "Cốt truyện.", engine: str = "Nguồn chuyện.") -> dict:
    return {"premise": premise, "engine": engine}


def _purpose(note: str, **direction) -> dict:
    return build_arc_purpose(
        {"chosen_direction_json": _direction_text(**direction), "author_note": note, "author_text": ""}, []
    )


# ---------------------------------------------------------------- Hồ sơ chỉ ghi điều đã có


def test_card_packet_has_the_author_words_and_the_time_block(client, ai) -> None:
    book = _with_direction(
        client, ai, people=_people(), author_text="Bán nhà ven sông.", setting_choice_json={"temporal_era": "pre_modern"}
    )
    _save(client, book, author_note=NOTE)
    _post(client, book, "accept_people")
    ids = _characters(client, book)
    for name in ("Hạnh", "Sáu"):
        ai.replies = [_card()]
        _post(client, book, "card_suggest", character_id=ids[name]["id"])
        text = ai.user_text()
        about = next(p["about"] for p in PEOPLE if p["name"] == name)
        notes = text.split(f"## Tác giả viết về {name}\n")[1].split("\n\n## ")[0]
        assert notes.endswith(about)
        assert "## Tác giả viết\nBán nhà ven sông." in text and "## Bối cảnh tác giả đã chọn\n" in text
        assert f"## Tác giả nói thêm khi chọn\n{NOTE}" in text
        last = text.rsplit("\n\n## ", 1)[1]
        assert last.startswith("Hồ sơ này viết cho lúc nào\n") and f"hồ sơ của {name} đúng vào lúc" in last
        assert f"Việc mà {name} đã định làm" in last
        assert last.endswith("thì theo lời tác giả.") and "{" not in last
        sent = json.dumps(ai.sent[-1], ensure_ascii=False)
        assert "Truyện H1." not in sent and "SAU NÀY" not in sent


def test_card_packet_uses_the_about_line_the_author_edited(client, ai) -> None:
    book = _with_direction(client, ai, people=_people())
    setup = _post(client, book, "accept_people")
    person = setup["people_draft"]["people"][0]
    _save(client, book, people=_payload(setup, Hạnh={"about": "Chữ tác giả sửa."}))
    ai.replies = [_card()]
    _post(client, book, "card_suggest", character_id=person["character_id"])
    text = ai.user_text()
    assert "Chữ tác giả sửa." in text and "Người về quê." not in text
    assert "Tác giả nói thêm khi chọn" not in text


def test_card_packet_outside_setup_has_no_setup_block(client, ai) -> None:
    book = _with_direction(client, ai, people=_people())
    _save(client, book, author_note=NOTE)
    _post(client, book, "accept_people")
    character = _characters(client, book)["Hạnh"]
    with storage.open_database(client.app.state.database_path) as conn:
        packet = build_card_suggest_packet(conn, character["id"], {}, "Ghi chú.")
    assert "Hồ sơ này viết cho lúc nào" not in packet.text and NOTE not in packet.text
    assert "setup_blocks" not in json.dumps(packet.packet_log, ensure_ascii=False)


# ---------------------------------------------------------------- Chuyện về sau chỉ nằm ở hướng truyện


def test_later_stays_in_the_direction(client, ai) -> None:
    book = _with_direction(client, ai, people=_people())
    setup = client.get(f"{book}/book_setup").json()
    assert [p["later"] for p in setup["chosen_direction_json"]["people"]] == [p["later"] for p in _people()]
    ai.replies = [_setting()]
    _suggest(client, book)
    sent = json.dumps(ai.sent[-1], ensure_ascii=False)
    assert "SAU NÀY" not in sent and '\\"later\\"' not in sent and "Người về quê." in sent

    setup = _post(client, book, "accept_people")
    assert "SAU NÀY" not in json.dumps(setup["people_draft"], ensure_ascii=False)
    _post(client, book, "finish")
    with storage.open_database(client.app.state.database_path) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        found = {
            table
            for table in tables
            if any("SAU NÀY" in str(value) for row in conn.execute(f'SELECT * FROM "{table}"') for value in row)
        }
    # Ngoài nơi thiết lập, chỉ nhật ký gọi AI còn câu trả lời gốc.
    assert found <= {"book_setup", "writing_step"} and "book_setup" in found


@pytest.mark.parametrize("later", [None, 5, "  "])
def test_a_person_without_later_is_accepted(client, ai, later) -> None:
    people = _people(later=later)
    if later is None:
        for person in people:
            del person["later"]
    book = _with_direction(client, ai, people=people)
    setup = client.get(f"{book}/book_setup").json()
    assert {p["later"] for p in setup["chosen_direction_json"]["people"]} == {""}


def test_directions_saved_before_later_still_work(client, ai) -> None:
    book = _with_direction(client, ai)
    book_id = int(book.rsplit("/", 1)[1])
    with storage.open_database(client.app.state.database_path) as conn:
        for column in ("direction_rounds_json", "chosen_direction_json"):
            raw = conn.execute(f"SELECT {column} FROM book_setup WHERE book_id = ?", (book_id,)).fetchone()[0]
            old = raw.replace(', "later": ""', "")
            assert old != raw and "later" not in old
            conn.execute(f"UPDATE book_setup SET {column} = ? WHERE book_id = ?", (old, book_id))
        conn.commit()
    ai.replies = [_setting(), _card()]
    _suggest(client, book)
    _post(client, book, "accept_people")
    _post(client, book, "card_suggest", character_id=_characters(client, book)["Hạnh"]["id"])
    _post(client, book, "finish")


# ---------------------------------------------------------------- Mục đích của arc


def test_author_note_comes_first_and_stays_whole() -> None:
    note = ("Lời dặn dài. " * 100)[:1250].strip() + " Hết lời."
    res = _purpose(note, premise="Câu của AI. " * 60, engine="Nguồn chuyện. " * 60)
    assert res["text"].startswith(LEAD + note + "\nCâu của AI.")
    assert len(res["text"]) <= 2000 and res["text"].endswith("Câu của AI.")
    assert "Nguồn chuyện" not in res["text"] and res["is_cut"] is False


def test_engine_is_cut_before_the_premise() -> None:
    premise = "Câu của AI. " * 80
    res = _purpose("Ngắn.", premise=premise, engine="Nguồn chuyện dài. " * 120)
    assert premise.strip() in res["text"] and res["text"].endswith("Nguồn chuyện dài.")
    assert res["is_cut"] is False and len(res["text"]) <= 2000


def test_only_a_long_author_note_is_reported() -> None:
    res = _purpose("Lời dặn dài. " * 200)
    assert res["is_cut"] is True and 1900 < len(res["text"]) <= 2000
    assert res["text"].endswith("Lời dặn dài.") and "Cốt truyện" not in res["text"]
    no_note = _purpose("", premise="Câu của AI. " * 300)
    assert no_note["is_cut"] is False and no_note["text"].startswith("Câu của AI.") and len(no_note["text"]) <= 2000


@pytest.mark.parametrize("spare", [0, 1, 2, 3, 11, 12, 30])
def test_a_note_that_just_fits_keeps_its_last_words(spare) -> None:
    head = "Câu đầu. "
    note = head + "ố" * (2000 - len(LEAD) - len(head) - spare)
    for text in (note, unicodedata.normalize("NFD", note)):
        res = _purpose(text)
        assert res["text"].startswith(LEAD + note) and res["is_cut"] is False and len(res["text"]) <= 2000
    assert _purpose(note + "ố" * (spare + 1))["is_cut"] is True


def test_the_last_author_sentence_reaches_plan_unit_and_outline(client, ai) -> None:
    book = _create(client, author_text="Ý.")
    reply = _three("H")
    for direction in reply["directions"]:
        direction.update(premise="Câu của AI. " * 100, engine="Nguồn chuyện. " * 60, people=_people())
    ai.replies = [reply]
    _direct(client, book)
    note = "Lời dặn. " * 135 + "CÂU CUỐI CỦA TÁC GIẢ."
    _save(client, book, chosen_direction={"round_index": 0, "direction_index": 0}, author_note=note)
    _post(client, book, "accept_people")
    ai.replies = [_plan()]
    _post(client, book, "plan_unit")
    assert note in ai.user_text()

    _post(client, book, "finish", accept_opening=True)
    book_id = int(book.rsplit("/", 1)[1])
    act_id = _units(client, book)["act"][0]["id"]
    with storage.open_database(client.app.state.database_path) as conn:
        chapter = storage.create_chapter(conn, book_id, "Chương 1")
        world.set_chapter_plot_unit(conn, chapter["id"], act_id)
        pack = build_context_pack(conn, chapter["id"], "outline")
    assert "CÂU CUỐI CỦA TÁC GIẢ." in json.dumps(pack, ensure_ascii=False, default=str)
