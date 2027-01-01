"""Chế độ vá (refine_unit = patch): đánh số đoạn, đọc JSON vá và áp từng miếng lên bản nháp gốc."""

from __future__ import annotations

import re
from typing import Any
import unicodedata

from app.pipeline.json_normalize import (
    filter_allowed_keys,
    normalize_enum_value,
    repair_and_parse_json_object,
    resolve_entity_id,
)
from app.pipeline.writing_step import _parse_json_object

REFINE_PATCH_REQUIRED_TOP_KEYS: tuple[str, ...] = ("patches", "no_change", "notes")
REFINE_PATCH_JSON_SCHEMA: dict[str, Any] = {
    "patches": [{"para": None, "find": None, "replace": None, "fixes": None, "why": None}],
    "no_change": None,
    "notes": [{"kind": None, "text": None}],
}

_REFINE_PATCH_TASK_PROMPT = (
    'Trả về đúng một đối tượng JSON theo khuôn dưới, không thêm chữ nào ngoài nó. Không có gì cần vá thì "patches" là mảng rỗng; không có gì cần ghi thì "no_change", "notes" là mảng rỗng.\n'
    '{"patches": [{"para": 12, "find": "…", "replace": "…", "fixes": ["M-3"], "why": "…"}], "no_change": ["M-5"], "notes": [{"kind": "chưa sửa", "text": "sai ở đâu, vì sao chưa chữa được"}]}'
)
_REFINE_PATCH_RETRY_PROMPT = (
    "Bản vá trước của bạn không dùng được vì: {ly_do_truot_chot}. Lần này tránh đúng lỗi đó."
)

_MARK_ID_RE = re.compile(r"^M-[0-9]+$")
_FREE_FIX_TAGS: frozenset[str] = frozenset({"logic-vun", "logic-lon", "so-tay"})
_REFINE_NOTE_PREFIX_RE = re.compile(
    r"^\[(?:đã sửa\s*-\s*(?:vụn|lớn)|chưa sửa)\]\s*(?:[:\-–—]\s*)?",
    re.IGNORECASE,
)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _strip_refine_note_prefix(text: str) -> str:
    cleaned = _to_nfc(text).strip()
    if not cleaned:
        return ""
    stripped = _REFINE_NOTE_PREFIX_RE.sub("", cleaned, count=1).strip()
    return stripped or cleaned


def _split_draft_blocks(draft_text: str) -> dict[str, Any]:
    """Tách bản nháp thành chuỗi đan xen seps[0], blocks[0], seps[1], ..., seps[m] giữ nguyên mọi ký tự."""
    lines = draft_text.splitlines(keepends=True)
    # Từng mục raw_items: (is_sep: bool, text: str, para_num: int | None)
    raw_items: list[tuple[bool, str, int | None]] = []
    para_counter = 0
    idx = 0
    total = len(lines)

    while idx < total:
        line = lines[idx]
        stripped = line.strip()
        if not stripped:
            empty_buf = [line]
            idx += 1
            while idx < total and not lines[idx].strip():
                empty_buf.append(lines[idx])
                idx += 1
            raw_items.append((True, "".join(empty_buf), None))
            continue

        if stripped == "***":
            raw_items.append((False, line, None))
            idx += 1
            continue

        para_lines = [line]
        idx += 1
        while idx < total:
            nxt = lines[idx]
            nxt_stripped = nxt.strip()
            if not nxt_stripped or nxt_stripped == "***":
                break
            para_lines.append(nxt)
            idx += 1
        para_counter += 1
        raw_items.append((False, "".join(para_lines), para_counter))

    blocks: list[str] = []
    block_para_nums: list[int | None] = []
    seps: list[str] = [""]
    pending_sep: list[str] = []

    for is_sep, raw_chunk, p_num in raw_items:
        if is_sep:
            pending_sep.append(raw_chunk)
            continue

        # Tách khoảng trắng/newline ở hai đầu mỗi khối nội dung đưa vào sep để ghép lại vẫn y nguyên gốc
        lead_len = len(raw_chunk) - len(raw_chunk.lstrip(" \t\r\n"))
        lead_ws = raw_chunk[:lead_len]
        body_and_tail = raw_chunk[lead_len:]
        tail_trimmed = body_and_tail.rstrip("\r\n")
        tail_nl = body_and_tail[len(tail_trimmed) :]

        pending_sep.append(lead_ws)
        if not blocks:
            seps[0] = "".join(pending_sep)
        else:
            seps[-1] = seps[-1] + "".join(pending_sep)
        pending_sep = [tail_nl]

        blocks.append(tail_trimmed)
        block_para_nums.append(p_num)
        seps.append("")

    if pending_sep:
        seps[-1] = seps[-1] + "".join(pending_sep)

    return {
        "seps": seps,
        "blocks": blocks,
        "block_para_nums": block_para_nums,
    }


def _number_draft_paragraphs(draft_text: str) -> str:
    """Thêm '[n] ' vào đầu mỗi đoạn đánh số khi gửi AI ở chế độ vá; giữ nguyên dòng '***'."""
    nfc = _to_nfc(draft_text).strip()
    if not nfc:
        return ""
    parsed = _split_draft_blocks(nfc)
    seps: list[str] = parsed["seps"]
    blocks: list[str] = parsed["blocks"]
    block_para_nums: list[int | None] = parsed["block_para_nums"]

    parts: list[str] = [seps[0]]
    for b_idx, blk_text in enumerate(blocks):
        p_num = block_para_nums[b_idx]
        if p_num is not None:
            parts.append(f"[{p_num}] {blk_text}")
        else:
            parts.append(blk_text)
        parts.append(seps[b_idx + 1])
    return "".join(parts)


def _build_nfc_para_spans(nfc_draft: str) -> list[tuple[int, int, int]]:
    """Trả danh sách (para_num, start_offset, end_offset) trên chuỗi NFC của bản nháp."""
    parsed = _split_draft_blocks(nfc_draft)
    seps: list[str] = parsed["seps"]
    blocks: list[str] = parsed["blocks"]
    block_para_nums: list[int | None] = parsed["block_para_nums"]

    spans: list[tuple[int, int, int]] = []
    cursor = len(seps[0])
    for b_idx, blk_text in enumerate(blocks):
        start = cursor
        end = start + len(blk_text)
        p_num = block_para_nums[b_idx]
        if p_num is not None:
            spans.append((p_num, start, end))
        cursor = end + len(seps[b_idx + 1])
    return spans


def _find_para_for_offset(
    para_spans: list[tuple[int, int, int]],
    offset: int | None,
) -> int | None:
    if offset is None or not para_spans:
        return None
    for p_num, start, end in para_spans:
        if start <= offset <= end:
            return p_num
    # Nếu offset rơi vào phần ngắt dòng ngay cạnh đoạn, chọn đoạn gần nhất phía trước (hoặc sau)
    best_para = para_spans[0][0]
    best_dist = abs(offset - para_spans[0][1])
    for p_num, start, end in para_spans:
        dist = 0 if start <= offset <= end else min(abs(offset - start), abs(offset - end))
        if dist < best_dist:
            best_dist = dist
            best_para = p_num
    return best_para


def parse_refine_patch_output(raw_text: str) -> dict[str, Any]:
    """Tách và kiểm khuôn JSON đầu ra của vai refine ở chế độ vá."""
    parsed, errors, repairs = repair_and_parse_json_object(raw_text)
    if parsed is None:
        return {
            "ok": False,
            "errors": errors,
            "repairs": repairs,
            "patches": [],
            "no_change": [],
            "notes": [],
        }

    parsed = filter_allowed_keys(parsed, REFINE_PATCH_JSON_SCHEMA)

    for req_key in REFINE_PATCH_REQUIRED_TOP_KEYS:
        if req_key not in parsed or not isinstance(parsed[req_key], list):
            return {
                "ok": False,
                "errors": [
                    {
                        "code": "json",
                        "message": f"JSON thiếu mảng '{req_key}' hợp lệ.",
                    }
                ],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }

    norm_patches: list[dict[str, Any]] = []
    for idx, item in enumerate(parsed["patches"]):
        if not isinstance(item, dict):
            return {
                "ok": False,
                "errors": [{"code": "json", "message": f"Miếng vá thứ {idx + 1} phải là đối tượng JSON."}],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }
        para = item.get("para")
        find_val = item.get("find")
        replace_val = item.get("replace")
        fixes_val = item.get("fixes")
        why_val = item.get("why")
        if (
            isinstance(para, bool)
            or not isinstance(para, int)
            or not isinstance(find_val, str)
            or not isinstance(replace_val, str)
            or not isinstance(why_val, str)
            or not isinstance(fixes_val, list)
            or not fixes_val
        ):
            return {
                "ok": False,
                "errors": [
                    {
                        "code": "json",
                        "message": f"Miếng vá thứ {idx + 1} thiếu hoặc sai kiểu trường (para, find, replace, fixes, why).",
                    }
                ],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }
        norm_fixes: list[str] = []
        for fix_item in fixes_val:
            if not isinstance(fix_item, str):
                return {
                    "ok": False,
                    "errors": [
                        {
                            "code": "json",
                            "message": f"Trường 'fixes' của miếng vá thứ {idx + 1} chứa giá trị không phải chuỗi.",
                        }
                    ],
                    "repairs": repairs,
                    "patches": [],
                    "no_change": [],
                    "notes": [],
                }
            f_nfc = _to_nfc(fix_item).strip()
            norm_tag = normalize_enum_value(f_nfc, _FREE_FIX_TAGS, field_key="fixes")
            if norm_tag is not None:
                norm_fixes.append(norm_tag)
                continue
            resolved_mark, _ = resolve_entity_id(f_nfc, "M", allow_bare_int=False)
            if resolved_mark is not None:
                norm_fixes.append(resolved_mark)
                continue
            if _MARK_ID_RE.fullmatch(f_nfc) is not None:
                norm_fixes.append(f_nfc)
                continue
            return {
                "ok": False,
                "errors": [
                    {
                        "code": "json",
                        "message": f"Mã '{f_nfc}' trong 'fixes' không hợp lệ.",
                    }
                ],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }

        norm_patches.append(
            {
                "para": int(para),
                "find": _to_nfc(find_val),
                "replace": _to_nfc(replace_val),
                "fixes": norm_fixes,
                "why": _to_nfc(why_val).strip(),
            }
        )

    norm_no_change: list[str] = []
    for idx, mc in enumerate(parsed["no_change"]):
        if isinstance(mc, bool) or not isinstance(mc, (str, int)):
            return {
                "ok": False,
                "errors": [{"code": "json", "message": f"Mục 'no_change' thứ {idx + 1} phải là chuỗi."}],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }
        resolved_mc, _ = resolve_entity_id(mc, "M", allow_bare_int=True)
        if resolved_mc is not None:
            norm_no_change.append(resolved_mc)
            continue
        mc_nfc = _to_nfc(str(mc)).strip()
        if _MARK_ID_RE.fullmatch(mc_nfc) is not None:
            norm_no_change.append(mc_nfc)
            continue
        return {
            "ok": False,
            "errors": [{"code": "json", "message": f"Mã '{mc_nfc}' trong 'no_change' không hợp lệ."}],
            "repairs": repairs,
            "patches": [],
            "no_change": [],
            "notes": [],
        }

    norm_notes: list[dict[str, str]] = []
    for idx, note in enumerate(parsed["notes"]):
        if not isinstance(note, dict) or not isinstance(note.get("kind"), str) or not isinstance(note.get("text"), str):
            return {
                "ok": False,
                "errors": [{"code": "json", "message": f"Mục 'notes' thứ {idx + 1} thiếu 'kind' hoặc 'text'."}],
                "repairs": repairs,
                "patches": [],
                "no_change": [],
                "notes": [],
            }
        norm_notes.append(
            {
                "kind": _to_nfc(note["kind"]).strip(),
                "text": _to_nfc(note["text"]).strip(),
            }
        )

    return {
        "ok": True,
        "errors": [],
        "repairs": repairs,
        "patches": norm_patches,
        "no_change": norm_no_change,
        "notes": norm_notes,
    }


def _normalize_with_span_map(
    raw_para: str,
) -> tuple[str, list[int], list[int], list[bool], list[bool]]:
    """Chuẩn hóa NFC + gộp khoảng trắng liền nhau và giữ ánh xạ ngược từng ký tự về raw_para."""
    norm_chars: list[str] = []
    start_map: list[int] = []
    end_map: list[int] = []
    can_start: list[bool] = []
    can_end: list[bool] = []

    i = 0
    n = len(raw_para)
    while i < n:
        if raw_para[i].isspace():
            j = i + 1
            while j < n and raw_para[j].isspace():
                j += 1
            norm_chars.append(" ")
            start_map.append(i)
            end_map.append(j)
            can_start.append(True)
            can_end.append(True)
            i = j
            continue

        # Gom ký tự cơ sở kèm mọi dấu tổ hợp đi sau thành một cụm grapheme đơn giản
        j = i + 1
        while j < n and unicodedata.category(raw_para[j]).startswith("M"):
            j += 1
        nfc_cluster = unicodedata.normalize("NFC", raw_para[i:j])
        if not nfc_cluster:
            i = j
            continue
        c_len = len(nfc_cluster)
        for t, ch in enumerate(nfc_cluster):
            norm_chars.append(ch)
            start_map.append(i)
            end_map.append(j)
            can_start.append(t == 0)
            can_end.append(t == c_len - 1)
        i = j

    return "".join(norm_chars), start_map, end_map, can_start, can_end


def _normalize_find_for_match(find_text: str) -> str:
    nfc = _to_nfc(find_text)
    return re.sub(r"\s+", " ", nfc)


def _find_exact_cluster_matches(
    norm_para: str,
    can_start: list[bool],
    can_end: list[bool],
    norm_find: str,
) -> list[tuple[int, int]]:
    if not norm_find:
        return []
    matches: list[tuple[int, int]] = []
    f_len = len(norm_find)
    pos = 0
    while pos <= len(norm_para) - f_len:
        idx = norm_para.find(norm_find, pos)
        if idx < 0:
            break
        end_idx = idx + f_len
        if can_start[idx] and can_end[end_idx - 1]:
            matches.append((idx, end_idx))
        pos = idx + 1
    return matches


def _build_marked_map(
    marked_items: dict[str, dict[str, Any]] | list[dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    if isinstance(marked_items, dict):
        return {str(k): dict(v) for k, v in marked_items.items() if isinstance(v, dict)}
    if isinstance(marked_items, list):
        out: dict[str, dict[str, Any]] = {}
        for item in marked_items:
            if isinstance(item, dict) and item.get("id"):
                out[str(item["id"])] = dict(item)
        return out
    return {}


def _is_remind_only_mark(mark_info: dict[str, Any]) -> bool:
    if bool(mark_info.get("remind_only")):
        return True
    return str(mark_info.get("label") or "").strip() == "[chỉ nhắc]"


def _join_blocks_dropping_empty(
    seps: list[str],
    blocks: list[str],
    dropped_indices: set[int],
) -> str:
    """Ghép lại văn bản sau khi áp vá, loại bỏ các đoạn bị rỗng hoàn toàn mà giữ nguyên phần còn lại."""
    if not blocks:
        return seps[0] if seps else ""

    kept_blocks: list[str] = []
    kept_seps: list[str] = [seps[0]]
    just_dropped = False

    for b_idx, blk_text in enumerate(blocks):
        if b_idx in dropped_indices:
            just_dropped = True
            # Không nối trực tiếp newline trùng nhau của hai bên đoạn vừa bị xóa
            nxt_sep = seps[b_idx + 1]
            if kept_seps[-1] and nxt_sep:
                # Giữ tối đa một ranh giới đoạn giữa khối trước và khối sau
                if "\n" in kept_seps[-1] and "\n" in nxt_sep:
                    pass
                else:
                    kept_seps[-1] = kept_seps[-1] + nxt_sep
            elif nxt_sep:
                kept_seps[-1] = nxt_sep
            continue

        if just_dropped and not kept_blocks:
            # Đoạn đầu tiên bị bỏ -> dọn dòng trống đầu chương
            kept_seps[-1] = kept_seps[-1].lstrip("\r\n")
        just_dropped = False
        kept_blocks.append(blk_text)
        kept_seps.append(seps[b_idx + 1])

    if not kept_blocks:
        return ""

    if dropped_indices and (len(blocks) - 1) in dropped_indices:
        kept_seps[-1] = kept_seps[-1].rstrip("\r\n")

    out_parts: list[str] = [kept_seps[0]]
    for k_idx, k_blk in enumerate(kept_blocks):
        out_parts.append(k_blk)
        out_parts.append(kept_seps[k_idx + 1])
    return "".join(out_parts)


def apply_refine_patches(
    draft_text: str,
    patches: list[dict[str, Any]],
    marked_items: dict[str, dict[str, Any]] | list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Kiểm và áp từng miếng vá lên bản nháp gốc; trả bản đã áp, miếng bỏ và hai tỷ lệ."""
    marked_map = _build_marked_map(marked_items)
    split_data = _split_draft_blocks(draft_text)
    seps: list[str] = list(split_data["seps"])
    blocks: list[str] = list(split_data["blocks"])
    block_para_nums: list[int | None] = list(split_data["block_para_nums"])

    para_to_block_idx: dict[int, int] = {}
    for b_idx, p_num in enumerate(block_para_nums):
        if p_num is not None:
            para_to_block_idx[p_num] = b_idx

    norm_cache: dict[int, tuple[str, list[int], list[int], list[bool], list[bool]]] = {}
    accepted_spans_by_block: dict[int, list[tuple[int, int, str, dict[str, Any]]]] = {}
    accepted_patches: list[dict[str, Any]] = []
    patches_rejected: list[dict[str, Any]] = []

    for idx, patch in enumerate(patches or []):
        if not isinstance(patch, dict):
            patches_rejected.append({"index": idx, "code": "RP5"})
            continue

        para = patch.get("para")
        if isinstance(para, bool) or not isinstance(para, int) or para not in para_to_block_idx:
            patches_rejected.append({"index": idx, "code": "RP5"})
            continue

        fixes = [str(f) for f in (patch.get("fixes") or [])]
        has_free_tag = any(f in _FREE_FIX_TAGS for f in fixes)
        known_marks = [f for f in fixes if f in marked_map]
        if not has_free_tag and known_marks and all(_is_remind_only_mark(marked_map[f]) for f in known_marks):
            patches_rejected.append({"index": idx, "code": "RP6"})
            continue

        replace_raw = str(patch.get("replace") or "")
        if "\n" in replace_raw or "\r" in replace_raw:
            rep_lines = replace_raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            if any(line.strip() == "" for line in rep_lines):
                patches_rejected.append({"index": idx, "code": "RP7"})
                continue

        find_raw = str(patch.get("find") or "")
        norm_find = _normalize_find_for_match(find_raw)
        if not find_raw or not norm_find:
            patches_rejected.append({"index": idx, "code": "RP1"})
            continue

        b_idx = para_to_block_idx[para]
        if b_idx not in norm_cache:
            norm_cache[b_idx] = _normalize_with_span_map(blocks[b_idx])
        norm_para, start_map, end_map, can_start, can_end = norm_cache[b_idx]

        matches = _find_exact_cluster_matches(norm_para, can_start, can_end, norm_find)
        if not matches:
            patches_rejected.append({"index": idx, "code": "RP1"})
            continue
        if len(matches) > 1:
            patches_rejected.append({"index": idx, "code": "RP2"})
            continue

        m_start, m_end = matches[0]
        orig_s = start_map[m_start]
        orig_e = end_map[m_end - 1]
        matched_orig = blocks[b_idx][orig_s:orig_e]

        replace_nfc = _to_nfc(replace_raw)
        if replace_nfc == _to_nfc(find_raw) or replace_nfc == _to_nfc(matched_orig):
            patches_rejected.append({"index": idx, "code": "RP4"})
            continue

        overlaps = any(
            orig_s < prev_e and prev_s < orig_e
            for prev_s, prev_e, _, _ in accepted_spans_by_block.get(b_idx, [])
        )
        if overlaps:
            patches_rejected.append({"index": idx, "code": "RP3"})
            continue

        accepted_entry = {
            "index": idx,
            "para": para,
            "find": _to_nfc(find_raw),
            "matched_orig": matched_orig,
            "replace": replace_nfc,
            "fixes": fixes,
            "why": _to_nfc(str(patch.get("why") or "")).strip(),
        }
        accepted_spans_by_block.setdefault(b_idx, []).append(
            (orig_s, orig_e, replace_nfc, accepted_entry)
        )
        accepted_patches.append(accepted_entry)

    if not accepted_patches:
        return {
            "patched_text": draft_text,
            "patches_applied": 0,
            "applied_patches": [],
            "patches_rejected": patches_rejected,
            "touched_ratio": 0.0,
            "net_added_ratio": 0.0,
        }

    # Áp từ cuối đoạn (và cuối chương) lên đầu để vị trí không lệch
    dropped_block_indices: set[int] = set()
    for b_idx in sorted(accepted_spans_by_block.keys(), reverse=True):
        spans_desc = sorted(accepted_spans_by_block[b_idx], key=lambda item: item[0], reverse=True)
        cur_para = blocks[b_idx]
        for orig_s, orig_e, rep_text, _ in spans_desc:
            cur_para = cur_para[:orig_s] + rep_text + cur_para[orig_e:]
        if not cur_para.strip():
            dropped_block_indices.add(b_idx)
        blocks[b_idx] = cur_para

    patched_text = _join_blocks_dropping_empty(seps, blocks, dropped_block_indices)

    chapter_len = len(_to_nfc(draft_text))
    if chapter_len > 0:
        total_find_len = sum(len(_to_nfc(p["find"])) for p in accepted_patches)
        total_replace_len = sum(len(_to_nfc(p["replace"])) for p in accepted_patches)
        touched_ratio = round(total_find_len / chapter_len, 4)
        net_added_ratio = round((total_replace_len - total_find_len) / chapter_len, 4)
    else:
        touched_ratio = 0.0
        net_added_ratio = 0.0

    public_applied = [
        {
            "index": p["index"],
            "para": p["para"],
            "find": p["find"],
            "replace": p["replace"],
            "fixes": p["fixes"],
            "why": p["why"],
        }
        for p in accepted_patches
    ]
    return {
        "patched_text": patched_text,
        "patches_applied": len(accepted_patches),
        "applied_patches": public_applied,
        "patches_rejected": patches_rejected,
        "touched_ratio": touched_ratio,
        "net_added_ratio": net_added_ratio,
    }


def _build_patch_note_findings(
    applied_patches: list[dict[str, Any]],
    notes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Tạo danh sách finding source='refine' từ các miếng logic và danh sách notes."""
    out: list[dict[str, Any]] = []
    for patch in applied_patches:
        fixes_set = set(patch.get("fixes") or [])
        why_clean = _strip_refine_note_prefix(str(patch.get("why") or ""))
        if "logic-lon" in fixes_set:
            old_snip = _to_nfc(str(patch.get("find") or "")).strip()
            new_snip = _to_nfc(str(patch.get("replace") or "")).strip()
            diff_part = f'Trước: "{old_snip}" → Sau: "{new_snip}"'
            advice_text = f"{why_clean} ({diff_part})" if why_clean else diff_part
            out.append(
                {
                    "source": "refine",
                    "rule_id": "REFINE_NOTE_MAJOR",
                    "error_code": None,
                    "severity": "observe",
                    "start_offset": None,
                    "end_offset": None,
                    "excerpt": "",
                    "advice": _to_nfc(advice_text),
                }
            )
        elif "logic-vun" in fixes_set:
            out.append(
                {
                    "source": "refine",
                    "rule_id": "REFINE_NOTE_MINOR",
                    "error_code": None,
                    "severity": "suggest",
                    "start_offset": None,
                    "end_offset": None,
                    "excerpt": "",
                    "advice": _to_nfc(why_clean or f"Đã vá đoạn {patch.get('para')}."),
                }
            )

    for note in notes or []:
        if not isinstance(note, dict):
            continue
        note_text = _strip_refine_note_prefix(str(note.get("text") or ""))
        if not note_text:
            continue
        out.append(
            {
                "source": "refine",
                "rule_id": "REFINE_NOTE_UNFIXED",
                "error_code": None,
                "severity": "block",
                "start_offset": None,
                "end_offset": None,
                "excerpt": "",
                "advice": _to_nfc(note_text),
            }
        )
    return out
