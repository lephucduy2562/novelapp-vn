"""Gợi ý thế giới của nơi thiết lập sách: giữ ở book_setup, nhận rồi mới ghi sang bảng thật (GĐ8d 8d.3)."""

import sqlite3
from typing import Any
import unicodedata

from app.world.fixed_fact import _get_fixed_fact, create_fixed_fact, update_fixed_fact
from app.world.lore_entry import _get_lore_entry, create_lore_entry, update_lore_entry
from app.world.setting_profile import get_setting_profile, update_setting_profile

# fact không phải nhóm của AI: đó là các điều luôn đúng, nhận vào fixed_fact thay vì Sổ thiết lập.
SETTING_FACT_GROUP = "fact"
VALID_SETTING_GROUPS: tuple[str, ...] = (
    "power",
    "place",
    "faction",
    "history",
    "society",
    "item",
    "other",
)
VALID_POWER_MODES: tuple[str, ...] = ("none", "soft", "ranked")
VALID_SETTING_SOURCES: frozenset[str] = frozenset({"author", "direction", "ai", "memory"})
# waiting: mục AI nhớ lại, chưa xem. picked: sẽ vào sách khi bấm nhận. accepted: đã ở trong sách.
VALID_SETTING_STATUSES: frozenset[str] = frozenset({"waiting", "picked", "dropped", "accepted"})

_PROFILE_KEYS = ("cultural_sphere", "temporal_era", "world_rule_mode", "story_elements")


def _clean(value: Any, label: str) -> str:
    text = unicodedata.normalize("NFC", value).strip() if isinstance(value, str) else ""
    if not text:
        raise ValueError(f"{label} không được để trống.")
    return text


def _new_items(
    items: list[dict[str, Any]], accepted: list[dict[str, Any]], first_id: int
) -> list[dict[str, Any]]:
    in_book = {(item["title"], item["content"]) for item in accepted}
    used_titles = {item["title"].casefold() for item in accepted if item["title"]}

    def first_status(item: dict[str, Any]) -> str:
        # Trong sách đã có mục cùng tên: để tác giả xem hai bản rồi tự tích.
        if item["title"].casefold() in used_titles:
            return "dropped"
        # Trí nhớ của AI có thể sai nên tác giả phải nhận riêng từng mục loại này.
        return "waiting" if item["source"] == "memory" else "picked"

    fresh = [item for item in items if (item["title"], item["content"]) not in in_book]
    return [
        {
            "id": first_id + index,
            **item,
            "is_edited": False,
            "status": first_status(item),
            "row_id": None,
        }
        for index, item in enumerate(fresh)
    ]


def _next_id(items: list[dict[str, Any]]) -> int:
    return max((item["id"] for item in items), default=-1) + 1


def build_world_draft(
    suggestion: dict[str, Any], previous: dict[str, Any] | None
) -> dict[str, Any]:
    """Dựng bản nháp từ gợi ý mới; mục đã nhận từ lần trước vẫn còn trong sách nên vẫn giữ."""
    accepted = [i for i in (previous or {"items": []})["items"] if i["status"] == "accepted"]
    power = suggestion["power"]
    return {
        **{key: suggestion[key] for key in ("summary", *_PROFILE_KEYS)},
        "power": {
            "suggested_mode": power["mode"],
            "suggested_fact": power["fact"],
            "reason": power["reason"],
            "mode": power["mode"],
            "is_author_choice": bool(previous and previous["power"]["is_author_choice"]),
            "fact": power["fact"],
            # Các mục nhóm power đang có viết theo mức nào.
            "items_mode": power["mode"],
            "fixed_fact_id": previous["power"]["fixed_fact_id"] if previous else None,
        },
        "is_accepted": False,
        "items": [*accepted, *_new_items(suggestion["items"], accepted, _next_id(accepted))],
    }


def replace_power_items(world: dict[str, Any], suggestion: dict[str, Any]) -> dict[str, Any]:
    """Chỉ thay phần sức mạnh; mục nào đã vào sách thì không bỏ."""
    power = suggestion["power"]
    kept = [i for i in world["items"] if i["group"] != "power" or i["status"] == "accepted"]
    added = _new_items(
        [i for i in suggestion["items"] if i["group"] == "power"],
        [i for i in kept if i["status"] == "accepted"],
        _next_id(world["items"]),
    )
    if world["is_accepted"]:
        # Nút nhận chung đã bấm rồi, nên mục mới chờ tác giả nhận từng mục.
        added = [{**item, "status": "waiting"} for item in added]
    return {
        **world,
        "power": {
            **world["power"],
            "suggested_mode": power["mode"],
            "suggested_fact": power["fact"],
            "reason": power["reason"],
            "mode": power["mode"],
            "fact": power["fact"],
            "items_mode": power["mode"],
        },
        "items": [*kept, *added],
    }


def _find_active_row(connection: sqlite3.Connection, item: dict[str, Any]) -> dict[str, Any] | None:
    read = _get_fixed_fact if item["group"] == SETTING_FACT_GROUP else _get_lore_entry
    row = read(connection, item["row_id"])
    return row if row and row["deleted"] == 0 else None


def read_world_draft(
    connection: sqlite3.Connection, world: dict[str, Any], choice: dict[str, Any]
) -> dict[str, Any]:
    """Bản nháp để hiện lên màn: mục đã vào sách lấy chữ ở sách, câu tác giả đã chọn lấy theo tác giả."""
    items = []
    for item in world["items"]:
        if item["status"] == "accepted":
            row = _find_active_row(connection, item)
            if row is None:
                continue
            item = {**item, "title": row.get("title", ""), "content": row["content"]}
        items.append(item)
    power = world["power"]
    if power["fixed_fact_id"] is not None:
        row = _get_fixed_fact(connection, power["fixed_fact_id"])
        if row and row["deleted"] == 0 and world["is_accepted"]:
            power = {**power, "fact": row["content"]}
    return {**world, **_effective_choice(world, choice), "power": power, "items": items}


def _effective_choice(base: dict[str, Any], choice: dict[str, Any]) -> dict[str, Any]:
    """Câu tác giả đã chọn thì theo tác giả, câu còn lại lấy ở base (gợi ý của AI hoặc hồ sơ thật)."""
    merged = {key: base[key] if choice[key] is None else choice[key] for key in _PROFILE_KEYS}
    if (merged["cultural_sphere"], merged["temporal_era"]) == (
        "vn_indigenous",
        "early_modern_transitional",
    ):
        # Hai câu không đi được với nhau: giữ câu tác giả chọn, câu kia trở lại chưa chọn.
        dropped = "temporal_era" if choice["temporal_era"] is None else "cultural_sphere"
        merged[dropped] = None
    return merged


def save_setting_choice(
    connection: sqlite3.Connection,
    book_id: int,
    world: dict[str, Any] | None,
    choice: dict[str, Any],
) -> None:
    """Chép bốn câu bối cảnh sang hồ sơ thật; gợi ý chưa nhận của AI không được chép theo."""
    profile = get_setting_profile(connection, book_id)
    profile.pop("book_id")
    if world and world["is_accepted"]:
        base = world
    elif world and world["power"]["fixed_fact_id"] is not None:
        # Đã nhận một lần rồi xin gợi ý mới mà chưa nhận: hồ sơ vẫn theo bản đã nhận.
        base = profile
    else:
        base = dict.fromkeys(_PROFILE_KEYS)
    merged = {**profile, **_effective_choice(base, choice)}
    if merged != profile:
        update_setting_profile(connection, book_id, merged, _action=None, _commit=False)


def _accept_item(connection: sqlite3.Connection, book_id: int, item: dict[str, Any]) -> None:
    if item["group"] == SETTING_FACT_GROUP:
        row = create_fixed_fact(connection, book_id, item["content"], _commit=False)
    else:
        row = create_lore_entry(
            connection,
            book_id,
            {"title": item["title"], "content": item["content"]},
            _commit=False,
        )
    item["status"] = "accepted"
    item["row_id"] = row["id"]


def _save_power_fact(connection: sqlite3.Connection, book_id: int, power: dict[str, Any]) -> None:
    fact_id = power["fixed_fact_id"]
    row = _get_fixed_fact(connection, fact_id) if fact_id is not None else None
    if row and row["deleted"] == 0:
        update_fixed_fact(connection, fact_id, content=power["fact"], _commit=False)
    else:
        created = create_fixed_fact(connection, book_id, power["fact"], _commit=False)
        power["fixed_fact_id"] = created["id"]


def apply_world_changes(
    connection: sqlite3.Connection, book_id: int, world: dict[str, Any], changes: Any
) -> dict[str, Any]:
    """Ghi chữ sửa, dấu tích và mức sức mạnh; mục đã vào sách thì sửa luôn ở sách."""
    if not isinstance(changes, dict) or set(changes) - {"power", "items"}:
        raise ValueError("Phần thế giới cần lưu không hợp lệ.")
    power = dict(world["power"])
    if "power" in changes:
        new_power = changes["power"]
        if (
            not isinstance(new_power, dict)
            or set(new_power) != {"mode", "fact", "items_mode"}
            or new_power["mode"] not in VALID_POWER_MODES
            or new_power["items_mode"] not in VALID_POWER_MODES
        ):
            raise ValueError("Mức sức mạnh không hợp lệ.")
        fact = _clean(new_power["fact"], "Câu về sức mạnh")
        is_new_fact = fact != power["fact"]
        if new_power["mode"] != power["mode"]:
            power["is_author_choice"] = True
        power.update(new_power, fact=fact)
        if world["is_accepted"] and is_new_fact:
            _save_power_fact(connection, book_id, power)

    items = {item["id"]: dict(item) for item in world["items"]}
    for change in changes.get("items", []):
        if not isinstance(change, dict) or set(change) != {"id", "status", "title", "content"}:
            raise ValueError("Mục của thế giới không hợp lệ.")
        item = items.get(change["id"])
        if item is None or change["status"] not in VALID_SETTING_STATUSES:
            raise ValueError("Mục của thế giới không hợp lệ.")
        text = {"title": item["title"], "content": _clean(change["content"], "Nội dung")}
        if item["group"] != SETTING_FACT_GROUP:
            text["title"] = _clean(change["title"], "Tên mục")
        if item["status"] == "accepted":
            row = _find_active_row(connection, item)
            if row and any(text[key] != row.get(key, "") for key in text):
                if item["group"] == SETTING_FACT_GROUP:
                    update_fixed_fact(
                        connection, item["row_id"], content=text["content"], _commit=False
                    )
                else:
                    update_lore_entry(connection, item["row_id"], text, _commit=False)
                item["is_edited"] = True
            item.update(text)
            continue
        if any(text[key] != item[key] for key in text):
            item.update(text, is_edited=True)
        item["status"] = "picked" if change["status"] == "accepted" else change["status"]
        if world["is_accepted"] and item["status"] == "picked":
            _accept_item(connection, book_id, item)
    return {**world, "power": power, "items": list(items.values())}


def accept_world_draft(
    connection: sqlite3.Connection, book_id: int, world: dict[str, Any], choice: dict[str, Any]
) -> dict[str, Any]:
    """Ghi bốn lựa chọn, câu về sức mạnh và các mục đang tích sang bảng thật."""
    world = {
        **world,
        "is_accepted": True,
        "power": dict(world["power"]),
        "items": [dict(i) for i in world["items"]],
    }
    save_setting_choice(connection, book_id, world, choice)
    _save_power_fact(connection, book_id, world["power"])
    for item in world["items"]:
        if item["status"] == "picked":
            _accept_item(connection, book_id, item)
    return world
