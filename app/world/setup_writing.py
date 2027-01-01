"""Phần Cách viết ở nơi thiết lập sách: đọc và ghi thẳng vào hồ sơ bối cảnh và thiết lập của sách (GĐ8d 8d.4)."""

import sqlite3
from typing import Any

from app.world.setting_profile import get_setting_profile, update_setting_profile

_PROFILE_KEYS = ("narrative_pov", "pov_character_id")
_PRESET_KEYS = ("plot_density", "chapter_length_words", "style_note")


def read_setup_writing(connection: sqlite3.Connection, book_id: int) -> dict[str, Any]:
    """Cách viết sách đang dùng, tính cả mặc định ở Thiết lập chung."""
    # Nạp muộn vì app.preset dùng app.context_pack, mà gói ấy lại dùng app.world.
    from app.preset import get_effective_preset

    profile = get_setting_profile(connection, book_id)
    preset = get_effective_preset(connection, book_id)
    return {
        **{key: profile[key] for key in _PROFILE_KEYS},
        **{key: preset[key] for key in _PRESET_KEYS},
    }


def save_setup_writing(connection: sqlite3.Connection, book_id: int, value: Any) -> None:
    """Ghi cách viết; điều nào giống Thiết lập chung thì sách không giữ bản riêng."""
    from app.preset import get_effective_preset, get_preset, update_preset

    if not isinstance(value, dict) or set(value) != {*_PROFILE_KEYS, *_PRESET_KEYS}:
        raise ValueError("Phần cách viết cần lưu không hợp lệ.")
    profile = get_setting_profile(connection, book_id)
    profile.pop("book_id")
    update_setting_profile(
        connection,
        book_id,
        {**profile, **{key: value[key] for key in _PROFILE_KEYS}},
        _action=None,
        _commit=False,
    )
    general = get_effective_preset(connection, None)
    own = dict(get_preset(connection, book_id)["config_json"])
    for key in _PRESET_KEYS:
        if value[key] == general[key]:
            own.pop(key, None)
        else:
            own[key] = value[key]
    update_preset(connection, book_id, own, _commit=False)
