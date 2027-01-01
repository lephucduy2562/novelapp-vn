"""Người của nơi thiết lập sách: danh sách từ hướng truyện, nhận vào sổ nhân vật, xưng hô (GĐ8d 8d.3)."""

import sqlite3
from typing import Any
import unicodedata

from app.world.address_reference import suggest_address_pair
from app.world.address_term import (
    _create_address_term_in_tx,
    address_terms_at,
    purge_address_term,
    update_address_term,
)
from app.world.character import (
    _check_duplicate_character_name,
    _get_character,
    _validate_age,
    _validate_gender,
    _validate_name,
    create_character,
    update_character,
)
from app.world.character_pair import create_character_pair, update_character_pair
from app.world.relation import list_relations

_PERSON_KEYS = frozenset(
    {
        "id",
        "name",
        "gender",
        "age",
        "about",
        "relation_to_main",
        "main_to_person",
        "is_main",
        "is_picked",
    }
)
_TEXT_KEYS = ("about", "relation_to_main", "main_to_person")
_TERM_KEYS = ("self_term", "listener_term")

# Người ấy là gì của A -> A là gì của người ấy, khi A là nam và khi A là nữ.
_CHILD, _NIECE, _YOUNGER = ("con", "con"), ("cháu", "cháu"), ("em", "em")
_OLDER = ("anh", "chị")
_INVERSE_BY_HEAD: dict[str, tuple[str, str]] = {
    **dict.fromkeys(("bố", "cha", "ba", "mẹ", "má"), _CHILD),
    **dict.fromkeys(
        ("ông", "bà", "bác", "bá", "chú", "thím", "cô", "dì", "dượng", "cậu", "mợ"), _NIECE
    ),
    **dict.fromkeys(("anh", "chị"), _YOUNGER),
    "em": _OLDER,
    "con": ("bố", "mẹ"),
}
# Chỉ những chữ đi kèm này mới giữ nguyên nghĩa của từ đứng đầu; "con nợ", "anh hàng xóm" thì không.
_HEAD_QUALIFIERS = frozenset(
    "ruột họ út cả hai ba tư năm nuôi kế đẻ gái trai ngoại nội lớn nhỏ".split()
)
_INVERSE_BY_PHRASE: dict[str, tuple[str, str]] = {
    "chị dâu": _YOUNGER,
    "anh rể": _YOUNGER,
    "em dâu": _OLDER,
    "em rể": _OLDER,
    "bố chồng": ("con rể", "con dâu"),
    "mẹ chồng": ("con rể", "con dâu"),
    "bố vợ": ("con rể", "con dâu"),
    "mẹ vợ": ("con rể", "con dâu"),
    "con dâu": ("bố chồng", "mẹ chồng"),
    "con rể": ("bố vợ", "mẹ vợ"),
    "vợ": ("chồng", "chồng"),
    "chồng": ("vợ", "vợ"),
    **{
        phrase: (phrase, phrase)
        for phrase in (
            "bạn", "bạn thân", "bạn học", "bạn cùng lớp", "người yêu", "đồng nghiệp",
            "hàng xóm", "kẻ thù", "đối thủ", "đồng môn",
        )
    },
    **dict.fromkeys(("thầy", "thầy giáo", "cô giáo"), ("học trò", "học trò")),
    "học trò": ("thầy giáo", "cô giáo"),
    **dict.fromkeys(("sư phụ", "sư tôn"), ("đệ tử", "đệ tử")),
    "đệ tử": ("sư phụ", "sư phụ"),
    **dict.fromkeys(("sư huynh", "sư tỷ"), ("sư đệ", "sư muội")),
    **dict.fromkeys(("sư đệ", "sư muội"), ("sư huynh", "sư tỷ")),
}


def _guess_own_role(relation: str, gender: str | None) -> str:
    """Biết người kia là gì của mình thì suy ra mình là gì của người ấy; không chắc thì để trống."""
    phrase = " ".join(relation.lower().split())
    head, *rest = phrase.split() or [""]
    pair = _INVERSE_BY_PHRASE.get(phrase)
    if pair is None and set(rest) <= _HEAD_QUALIFIERS:
        pair = _INVERSE_BY_HEAD.get(head)
    if pair is None or (pair[0] != pair[1] and gender not in ("male", "female")):
        return ""
    return pair[1] if gender == "female" else pair[0]


def list_direction_people(direction: dict[str, Any]) -> list[dict[str, Any]]:
    """Những người có trong hướng đã chọn, tích sẵn để nhận."""
    return [
        {
            "id": index,
            **{key: person[key] for key in ("name", "gender", "age", *_TEXT_KEYS)},
            "is_main": person["role"] == "main",
            "is_picked": True,
            "character_id": None,
        }
        for index, person in enumerate(direction["people"])
    ]


def build_people_draft(direction: dict[str, Any] | None) -> dict[str, Any]:
    people = list_direction_people(direction) if direction else []
    return {
        "is_accepted": False,
        # Các câu "là gì của nhân vật chính" nói về người nào trong danh sách.
        "relation_main_id": next((p["id"] for p in people if p["is_main"]), None),
        "people": people,
        "card_choices": {},
        "address_sources": {},
    }


def _read_live_character(
    connection: sqlite3.Connection, person: dict[str, Any]
) -> dict[str, Any] | None:
    if person["character_id"] is None:
        return None
    row = _get_character(connection, person["character_id"])
    return row if row and row["deleted"] == 0 else None


def rebuild_people_draft(
    connection: sqlite3.Connection, draft: dict[str, Any], direction: dict[str, Any]
) -> dict[str, Any]:
    """Lấy người của hướng mới; ai đã nhận thì vẫn ở trong sách, trùng tên thì không thêm lần nữa."""
    accepted = {}
    for person in draft["people"]:
        row = _read_live_character(connection, person)
        if row:
            accepted[row["name"].casefold()] = person
    fresh = build_people_draft(direction)
    first_id = max((p["id"] for p in draft["people"]), default=-1) + 1
    people = []
    main_id = None
    for person in fresh["people"]:
        is_relation_main = person["id"] == fresh["relation_main_id"]
        person = accepted.pop(person["name"].casefold(), None) or {
            **person,
            "id": first_id + person["id"],
        }
        people.append(person)
        if is_relation_main:
            main_id = person["id"]
    return {
        **draft,
        "is_accepted": False,
        "relation_main_id": main_id,
        "people": [*people, *accepted.values()],
    }


def _find_main(people: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((p for p in people if p["is_main"]), people[0] if people else None)


def _pair_key(first_id: int, second_id: int) -> str:
    return f"{min(first_id, second_id)}-{max(first_id, second_id)}"


def _read_bond_role(connection: sqlite3.Connection, book_id: int, from_id: int, to_id: int) -> str:
    rows = list_relations(
        connection, book_id, from_character_id=from_id, to_character_id=to_id, open_only=True
    )
    return (rows[-1]["bond_role"] or "").strip() if rows else ""


def _read_relation(connection: sqlite3.Connection, book_id: int, first_id: int, second_id: int) -> str:
    """Người thứ hai là gì của người thứ nhất."""
    forward = _read_bond_role(connection, book_id, first_id, second_id)
    if "—" in forward:
        return forward.split("—", 1)[1].strip()
    return _read_bond_role(connection, book_id, second_id, first_id).split("—", 1)[0].strip()


def _save_relation(
    connection: sqlite3.Connection,
    book_id: int,
    first: dict[str, Any],
    second_id: int,
    relation: str,
    own_role: str = "",
) -> None:
    own_role = own_role or _guess_own_role(relation, first["gender"])
    # Biết cả hai vai thì ghi một dòng "vai A — vai B"; chỉ biết một thì ghi ở chiều của người ấy.
    is_both = bool(relation and own_role)
    forward = {"bond_role": f"{own_role} — {relation}" if is_both else ""}
    backward = {"bond_role": "" if is_both else relation}
    ids = (min(first["id"], second_id), max(first["id"], second_id))
    in_order = ids[0] == first["id"]
    sides = {
        "first_to_second": forward if in_order else backward,
        "second_to_first": backward if in_order else forward,
    }
    row = connection.execute(
        "SELECT id FROM character_pair "
        "WHERE book_id = ? AND first_character_id = ? AND second_character_id = ?",
        (book_id, *ids),
    ).fetchone()
    if row:
        update_character_pair(connection, int(row["id"]), sides)
    elif relation:
        create_character_pair(
            connection,
            book_id,
            {"first_character_id": ids[0], "second_character_id": ids[1], **sides},
        )


def _read_terms(
    connection: sqlite3.Connection,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
) -> dict[str, Any] | None:
    rows = address_terms_at(
        connection, book_id, character_ids=[speaker_character_id, listener_character_id]
    )
    return next(
        (
            row
            for row in rows
            if row["speaker_character_id"] == speaker_character_id
            and row["listener_character_id"] == listener_character_id
        ),
        None,
    )


def _save_terms(
    connection: sqlite3.Connection,
    book_id: int,
    speaker_character_id: int,
    listener_character_id: int,
    terms: dict[str, str] | None,
) -> None:
    row = _read_terms(connection, book_id, speaker_character_id, listener_character_id)
    if terms is None:
        if row:
            purge_address_term(connection, row["id"], _commit=False)
    elif row is None:
        _create_address_term_in_tx(
            connection,
            book_id,
            {
                "speaker_character_id": speaker_character_id,
                "listener_character_id": listener_character_id,
                **terms,
            },
        )
    elif any(row[key] != terms[key] for key in _TERM_KEYS):
        # Cách gọi khác đi thì các biến thể ghi kèm cách cũ không còn đúng.
        update_address_term(
            connection,
            row["id"],
            {**terms, "self_term_variants": [], "listener_term_variants": []},
            _commit=False,
        )


def _suggest_terms(
    connection: sqlite3.Connection,
    book_id: int,
    draft: dict[str, Any],
    first_id: int,
    second_id: int,
) -> None:
    """Đặt sẵn xưng hô hai chiều; cách tác giả tự ghi chỉ đổi khi quan hệ cho biết chắc cách gọi."""
    key = _pair_key(first_id, second_id)
    pair = suggest_address_pair(connection, book_id, first_id, second_id)
    if pair["age_fallback"] and draft["address_sources"].get(key) == "author":
        return
    if pair["first"] is None and pair["second"] is None:
        return
    _save_terms(connection, book_id, first_id, second_id, pair["first"])
    _save_terms(connection, book_id, second_id, first_id, pair["second"])
    draft["address_sources"][key] = "age" if pair["age_fallback"] else "relation"


def _fill_main_pairs(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any], main_id: int
) -> None:
    """Cặp nào với nhân vật chính chưa có cách gọi thì đặt sẵn."""
    for person in draft["people"]:
        other_id = person["character_id"]
        if other_id in (None, main_id) or not _read_live_character(connection, person):
            continue
        if not _read_terms(connection, book_id, main_id, other_id) and not _read_terms(
            connection, book_id, other_id, main_id
        ):
            _suggest_terms(connection, book_id, draft, main_id, other_id)


def _list_live_people(
    connection: sqlite3.Connection, draft: dict[str, Any]
) -> list[dict[str, Any]]:
    """Những người đã vào sách, theo đúng dữ liệu đang có ở sổ nhân vật."""
    live = []
    for person in draft["people"]:
        row = _read_live_character(connection, person)
        if row:
            live.append(
                {
                    **person,
                    **{key: row[key] for key in ("name", "gender", "age")},
                    "is_main": row["tier"] == "main",
                }
            )
    return live


def _read_pairs(
    connection: sqlite3.Connection,
    book_id: int,
    draft: dict[str, Any],
    live: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    main = _find_main(live)
    if main is None:
        return []
    ordered = [main, *(p for p in live if p is not main)]
    pairs = []
    for index, first in enumerate(ordered):
        for second in ordered[index + 1 :]:
            a, b = first["character_id"], second["character_id"]
            sides = [
                row and {key: row[key] for key in _TERM_KEYS}
                for row in (_read_terms(connection, book_id, a, b), _read_terms(connection, book_id, b, a))
            ]
            pairs.append(
                {
                    "first_character_id": a,
                    "second_character_id": b,
                    "is_main_pair": first is main,
                    "relation": _read_relation(connection, book_id, a, b),
                    "first": sides[0],
                    "second": sides[1],
                    "source": draft["address_sources"].get(_pair_key(a, b)) if any(sides) else None,
                }
            )
    return pairs


def read_people_draft(
    connection: sqlite3.Connection,
    book_id: int,
    draft: dict[str, Any] | None,
    direction: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Danh sách để hiện lên màn; người đã nhận thì đọc từ sổ nhân vật và kèm các cặp xưng hô."""
    if draft is None:
        if direction is None:
            return None
        draft = build_people_draft(direction)
    live = {person["id"]: person for person in _list_live_people(connection, draft)}
    main = _find_main(list(live.values())) if draft["is_accepted"] else None
    people = []
    for person in draft["people"]:
        if person["id"] in live:
            person = live[person["id"]]
            if main and person is not main:
                person["relation_to_main"] = _read_relation(
                    connection, book_id, main["character_id"], person["character_id"]
                )
        elif person["character_id"] is not None or draft["is_accepted"]:
            continue
        people.append(person)
    return {
        **draft,
        "people": people,
        "pairs": _read_pairs(connection, book_id, draft, list(live.values()))
        if draft["is_accepted"]
        else [],
    }


def _clean_person(value: Any) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or set(value) != _PERSON_KEYS
        or type(value["id"]) is not int
        or type(value["is_main"]) is not bool
        or type(value["is_picked"]) is not bool
        or not all(isinstance(value[key], str) for key in _TEXT_KEYS)
    ):
        raise ValueError("Thông tin của người trong truyện không hợp lệ.")
    return {
        **value,
        **{key: unicodedata.normalize("NFC", value[key]).strip() for key in _TEXT_KEYS},
        "name": _validate_name(value["name"]),
        "gender": _validate_gender(value["gender"]),
        "age": _validate_age(value["age"]),
    }


def _create_person(connection: sqlite3.Connection, book_id: int, person: dict[str, Any]) -> None:
    _check_duplicate_character_name(connection, book_id, person["name"])
    created = create_character(
        connection,
        book_id,
        {
            **{key: person[key] for key in ("name", "gender", "age")},
            "tier": "main" if person["is_main"] else "support",
            # Phần giới thiệu ngắn vào mục Thông tin cơ bản để các vai viết đọc được ngay.
            "core_json": {"identity": person["about"]},
        },
        _commit=False,
    )
    person["character_id"] = created["id"]


def _update_person(
    connection: sqlite3.Connection, book_id: int, old: dict[str, Any], new: dict[str, Any]
) -> None:
    row = _get_character(connection, new["character_id"])
    changes = {key: new[key] for key in ("name", "gender", "age") if new[key] != row[key]}
    if new["is_main"] != (row["tier"] == "main"):
        changes["tier"] = "main" if new["is_main"] else "support"
    # Đã có hồ sơ kỹ hoặc tác giả tự sửa mục này thì câu giới thiệu không đè lên.
    if new["about"] != old["about"] and row["core_json"].get("identity", "") == old["about"]:
        changes["core_json"] = {"identity": new["about"]}
    if changes:
        update_character(connection, row["id"], changes, _commit=False)


def apply_people_changes(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any], changes: Any
) -> dict[str, Any]:
    """Ghi danh sách tác giả vừa sửa; người đã ở trong sách thì sửa luôn ở sổ nhân vật."""
    if (
        not isinstance(changes, dict)
        or set(changes) != {"relation_main_id", "people"}
        or not isinstance(changes["people"], list)
    ):
        raise ValueError("Danh sách người trong truyện không hợp lệ.")
    people = [_clean_person(person) for person in changes["people"]]
    if len({person["id"] for person in people}) != len(people):
        raise ValueError("Danh sách người trong truyện không hợp lệ.")
    draft = {**draft, "address_sources": dict(draft["address_sources"])}
    stored = {person["id"]: person for person in draft["people"]}
    old_live = {p["id"]: p for p in _list_live_people(connection, draft)}
    old_main = _find_main(list(old_live.values()))

    added = []
    for person in people:
        old = stored.get(person["id"])
        person["character_id"] = old["character_id"] if old else None
        if person["id"] in old_live:
            _update_person(connection, book_id, old, person)
        elif draft["is_accepted"]:
            _create_person(connection, book_id, person)
            added.append(person)
    if draft["is_accepted"]:
        # Màn chỉ gửi người vừa sửa hay vừa thêm; những người khác giữ nguyên chỗ cũ.
        merged = {person["id"]: person for person in [*draft["people"], *people]}
        draft["people"] = list(merged.values())
    else:
        draft["people"] = people
    draft["relation_main_id"] = changes["relation_main_id"]
    if not draft["is_accepted"]:
        return draft

    live = _list_live_people(connection, draft)
    main = _find_main(live)
    if main is None:
        return draft
    main_row = _get_character(connection, main["character_id"])
    is_same_main = old_main is not None and old_main["id"] == main["id"]
    listed_people = {p["id"]: p for p in (people if is_same_main else added)}
    for person in live:
        if person is main or person["id"] not in listed_people:
            continue
        other_id = person["character_id"]
        before = _read_relation(connection, book_id, main_row["id"], other_id)
        relation = listed_people[person["id"]]["relation_to_main"]
        is_new_relation = relation != before
        if is_new_relation:
            _save_relation(connection, book_id, main_row, other_id, relation)
        old_facts = [
            (old_live[p["id"]]["age"], old_live[p["id"]]["gender"]) if p["id"] in old_live else None
            for p in (main, person)
        ]
        is_new_fact = old_facts != [(p["age"], p["gender"]) for p in (main, person)]
        source = draft["address_sources"].get(_pair_key(main_row["id"], other_id))
        if source != "author" and (is_new_relation or is_new_fact):
            _suggest_terms(connection, book_id, draft, main_row["id"], other_id)
    _fill_main_pairs(connection, book_id, draft, main_row["id"])
    return draft


def accept_people_draft(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any]
) -> dict[str, Any]:
    """Tạo những người đang tích trong sổ nhân vật, ghi quan hệ rồi đặt sẵn cách gọi nhau."""
    draft = {
        **draft,
        "is_accepted": True,
        "people": [dict(person) for person in draft["people"]],
        "address_sources": dict(draft["address_sources"]),
    }
    added = [p for p in draft["people"] if p["is_picked"] and p["character_id"] is None]
    for person in added:
        _create_person(connection, book_id, person)
    main = _find_main(_list_live_people(connection, draft))
    if main is None:
        raise ValueError("Chưa chọn ai để nhận.")
    if main["id"] == draft["relation_main_id"]:
        main_row = _get_character(connection, main["character_id"])
        for person in added:
            if person["id"] != main["id"] and person["relation_to_main"]:
                _save_relation(
                    connection,
                    book_id,
                    main_row,
                    person["character_id"],
                    person["relation_to_main"],
                    person["main_to_person"],
                )
    _fill_main_pairs(connection, book_id, draft, main["character_id"])
    return draft


def apply_pair_change(
    connection: sqlite3.Connection, book_id: int, draft: dict[str, Any], change: Any
) -> dict[str, Any]:
    """Tác giả ghi quan hệ của một cặp, hoặc tự ghi cách gọi của hai người."""
    keys = {"first_character_id", "second_character_id"}
    if not isinstance(change, dict) or set(change) not in (
        keys | {"relation"},
        keys | {"first", "second"},
    ):
        raise ValueError("Cặp nhân vật cần lưu không hợp lệ.")
    first_id, second_id = change["first_character_id"], change["second_character_id"]
    live_ids = {p["character_id"] for p in _list_live_people(connection, draft)}
    if first_id == second_id or not {first_id, second_id} <= live_ids:
        raise ValueError("Cặp nhân vật cần lưu không hợp lệ.")
    draft = {**draft, "address_sources": dict(draft["address_sources"])}
    if "relation" in change:
        relation = change["relation"]
        if not isinstance(relation, str):
            raise ValueError("Quan hệ phải là chữ.")
        relation = unicodedata.normalize("NFC", relation).strip()
        first = _get_character(connection, first_id)
        _save_relation(connection, book_id, first, second_id, relation)
        _suggest_terms(connection, book_id, draft, first_id, second_id)
        return draft
    for speaker_character_id, listener_character_id, side in (
        (first_id, second_id, change["first"]),
        (second_id, first_id, change["second"]),
    ):
        if side is not None and (not isinstance(side, dict) or set(side) != set(_TERM_KEYS)):
            raise ValueError("Cách xưng hô không hợp lệ.")
        _save_terms(connection, book_id, speaker_character_id, listener_character_id, side)
    draft["address_sources"][_pair_key(first_id, second_id)] = "author"
    return draft
