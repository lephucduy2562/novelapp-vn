"""Mục Sổ thiết lập theo cảnh: danh sách ngắn cho bước lập dàn ý, trọn nội dung cho bản giao và viết chương (Q261)."""

from __future__ import annotations

import re
import sqlite3
from typing import Any
import unicodedata

from app.world import list_lore_entries

_SCENE_LORE_TITLE = "## Thông tin thế giới cho chương này"
_LORE_INDEX_SENTENCE_CHARS = 150
_LORE_ID_RE = re.compile(r"L-([1-9][0-9]*)")
_WORD_RE = re.compile(r"\w+")


def _flat(text: Any) -> str:
    """Đưa về NFC và gộp mọi khoảng trắng, kể cả xuống dòng, thành một dấu cách."""
    return " ".join(unicodedata.normalize("NFC", str(text or "")).split())


def _list_scene_lore_entries(connection: sqlite3.Connection, book_id: int) -> list[dict[str, Any]]:
    """Các mục theo cảnh: tắt "Luôn đưa vào AI", có nội dung, không bí mật."""
    return [
        entry
        for entry in list_lore_entries(connection, book_id)
        if not entry["always_include"]
        and not entry["author_only"]
        and str(entry["content"] or "").strip()
    ]


def _build_lore_index_lines(entries: list[dict[str, Any]]) -> list[str]:
    """Mỗi mục một dòng gồm mã, tên và câu đầu của nội dung."""
    lines: list[str] = []
    for entry in entries:
        body = _flat(entry["content"])
        end = re.search(r"[.!?…](?=\s|$)", body)
        sentence = body[: end.end()] if end else body
        if len(sentence) > _LORE_INDEX_SENTENCE_CHARS:
            sentence = sentence[: _LORE_INDEX_SENTENCE_CHARS - 1].rstrip() + "…"
        lines.append(f"- L-{int(entry['id'])} {_flat(entry['title'])}: {sentence}")
    return lines


def _scene_text(scene: dict[str, Any]) -> str:
    parts: list[Any] = [scene.get("location"), scene.get("purpose")]
    for beat in scene.get("beats") or []:
        parts += [beat.get(key) for key in ("setup", "outcome", "aim", "because")]
        parts += [w.get("want") for w in beat.get("wants") or [] if isinstance(w, dict)]
    return "\n".join(_flat(p) for p in parts if isinstance(p, str)).casefold()


def _choose_scene_lore(
    outline: dict[str, Any],
    entries: list[dict[str, Any]],
    sent_ids: set[str],
) -> None:
    """Chốt lore_ids của từng cảnh khi dàn ý vừa về: bỏ mã không có trong danh sách đã gửi, thêm mục có tên trong chữ của cảnh."""
    name_patterns: list[tuple[str, re.Pattern[str]]] = []
    for entry in entries:
        title = _flat(entry["title"]).casefold()
        if len(_WORD_RE.findall(title)) >= 2:
            name_patterns.append(
                (f"L-{int(entry['id'])}", re.compile(rf"(?<!\w){re.escape(title)}(?!\w)"))
            )
    for scene in outline["scenes"]:
        chosen = [ref for ref in scene.pop("lore_ids", None) or [] if ref in sent_ids]
        text = _scene_text(scene)
        for lore_id, pattern in name_patterns:
            if lore_id not in chosen and pattern.search(text):
                chosen.append(lore_id)
        if entries:
            scene["lore_ids"] = chosen


def _collect_scene_lore(
    connection: sqlite3.Connection,
    book_id: int,
    outline: dict[str, Any],
) -> list[dict[str, Any]]:
    """Các mục được chọn trong dàn ý đã duyệt, mỗi mục một lần, theo thứ tự cảnh; nội dung lấy lúc gọi."""
    by_id = {f"L-{int(e['id'])}": e for e in _list_scene_lore_entries(connection, book_id)}
    picked: dict[str, dict[str, Any]] = {}
    for position, scene in enumerate(outline.get("scenes") or [], start=1):
        if not isinstance(scene, dict):
            continue
        scene_index = scene.get("scene_index", position)
        for lore_id in scene.get("lore_ids") or []:
            if lore_id not in by_id:
                continue
            item = picked.setdefault(
                lore_id,
                {
                    "lore_id": lore_id,
                    "title": by_id[lore_id]["title"],
                    "content": by_id[lore_id]["content"],
                    "scenes": [],
                },
            )
            if scene_index not in item["scenes"]:
                item["scenes"].append(scene_index)
    return list(picked.values())


def _render_scene_lore(
    items: list[dict[str, Any]], n_kept: int, budget_chars: int
) -> dict[str, Any]:
    """Nội dung, trạng thái và lý do của khối khi giữ n_kept mục đầu."""
    n_dropped = len(items) - n_kept
    lines = [
        f"- {_flat(it['title'])} (cảnh {', '.join(str(s) for s in it['scenes'])}): "
        f"{unicodedata.normalize('NFC', str(it['content'])).strip()}"
        for it in items[:n_kept]
    ]
    return {
        "content": "\n".join([_SCENE_LORE_TITLE, *lines]) if lines else "",
        "status": "sent" if n_dropped == 0 else ("trimmed" if n_kept else "dropped"),
        "reason": (
            f"vượt trần {budget_chars:,} ký tự, bớt {n_dropped} mục thông tin thế giới"
            if n_dropped
            else None
        ),
        "meta": {
            "dropped_items": [
                {"group": "scene_lore_entries", "line": f"{it['lore_id']} {_flat(it['title'])}"}
                for it in items[n_kept:]
            ]
        },
    }


def _scene_lore_log(items: list[dict[str, Any]], n_kept: int) -> list[dict[str, Any]]:
    """Nhật ký từng mục: mã, tên, cảnh cần nó, được gửi hay bị cắt."""
    return [
        {
            "lore_id": it["lore_id"],
            "title": it["title"],
            "scenes": it["scenes"],
            "status": "sent" if idx < n_kept else "dropped",
        }
        for idx, it in enumerate(items)
    ]


def _normalize_lore_ids(raw: Any) -> list[str]:
    """Rút các mã L-<id> hợp lệ từ giá trị AI hay màn hình gửi về; không bao giờ báo lỗi."""
    values = raw if isinstance(raw, list) else [raw]
    result: list[str] = []
    for value in values:
        if isinstance(value, bool):
            continue
        text = unicodedata.normalize("NFC", str(value)).strip().upper()
        found = [text] if re.fullmatch(r"[1-9][0-9]*", text) else _LORE_ID_RE.findall(text)
        for num in found:
            if f"L-{num}" not in result:
                result.append(f"L-{num}")
    return result
