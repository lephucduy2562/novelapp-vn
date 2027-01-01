"""So hai phiên bản chương, đổi vị trí UTF-16 và tổng hợp dữ liệu trang Kiểm tra."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
import difflib
import json
import re
import sqlite3
from typing import Any
import unicodedata

from app.style_check.checker import (
    _build_part_slices,
    _find_sentence_span_for_offset,
    count_words,
    normalize_text,
)

_PARAGRAPH_RE = re.compile(r"[^\n]+")
_TOKEN_RE = re.compile(r"\w+|\s+|[^\s\w]")
_WORD_KEY_RE = re.compile(r"\w+", re.UNICODE)

# Giới hạn số token để không tốn O(N^2) trên đoạn cực dài bất thường
_MAX_WORD_DIFF_TOKENS = 2000


@dataclass(frozen=True)
class _Utf16Mapper:
    surrogate_positions: tuple[int, ...]

    def _to_utf16(self, py_offset: int) -> int:
        if not self.surrogate_positions:
            return py_offset
        return py_offset + bisect_left(self.surrogate_positions, py_offset)


@dataclass(frozen=True)
class _ParagraphSpan:
    text: str
    py_start: int
    py_end: int
    utf16_start: int
    utf16_end: int


@dataclass(frozen=True)
class _IndexedToken:
    para_idx: int
    text: str
    utf16_start: int
    utf16_end: int


def _to_nfc(text: str | None) -> str:
    return unicodedata.normalize("NFC", text or "")


def _build_utf16_mapper(nfc: str) -> _Utf16Mapper:
    surrogates = tuple(idx for idx, ch in enumerate(nfc) if ord(ch) > 0xFFFF)
    return _Utf16Mapper(surrogate_positions=surrogates)


def _split_paragraphs_with_utf16(nfc: str, mapper: _Utf16Mapper) -> list[_ParagraphSpan]:
    spans: list[_ParagraphSpan] = []
    for match in _PARAGRAPH_RE.finditer(nfc):
        raw = match.group(0)
        start = match.start()
        end = match.end()
        if raw.endswith("\r"):
            raw = raw[:-1]
            end -= 1
        if not raw:
            continue
        spans.append(
            _ParagraphSpan(
                text=raw,
                py_start=start,
                py_end=end,
                utf16_start=mapper._to_utf16(start),
                utf16_end=mapper._to_utf16(end),
            )
        )
    return spans


def _tokenize_paragraph_group(
    paragraphs: list[_ParagraphSpan],
    mapper: _Utf16Mapper,
) -> list[_IndexedToken]:
    tokens: list[_IndexedToken] = []
    for para_idx, para in enumerate(paragraphs):
        base_py = para.py_start
        for m in _TOKEN_RE.finditer(para.text):
            t_py_start = base_py + m.start()
            t_py_end = base_py + m.end()
            tokens.append(
                _IndexedToken(
                    para_idx=para_idx,
                    text=m.group(0),
                    utf16_start=mapper._to_utf16(t_py_start),
                    utf16_end=mapper._to_utf16(t_py_end),
                )
            )
    return tokens


def _append_left_segment(
    para_buckets: list[list[dict[str, Any]]],
    para_idx: int,
    op: str,
    text: str,
) -> None:
    if not text:
        return
    bucket = para_buckets[para_idx]
    if bucket and bucket[-1]["op"] == op:
        bucket[-1]["text"] += text
    else:
        bucket.append({"op": op, "text": text})


def _append_right_segment(
    para_buckets: list[list[dict[str, Any]]],
    para_idx: int,
    op: str,
    text: str,
    utf16_start: int,
    utf16_end: int,
) -> None:
    if not text:
        return
    bucket = para_buckets[para_idx]
    if bucket and bucket[-1]["op"] == op and bucket[-1]["utf16_end"] == utf16_start:
        bucket[-1]["text"] += text
        bucket[-1]["utf16_end"] = utf16_end
    else:
        bucket.append(
            {
                "op": op,
                "text": text,
                "utf16_start": utf16_start,
                "utf16_end": utf16_end,
            }
        )


def _merge_whitespace_bridges(
    para_buckets: list[list[dict[str, Any]]],
    target_op: str,
) -> list[list[dict[str, Any]]]:
    """Gộp khoảng trắng đơn thuần nằm giữa hai mảnh đổi cùng loại để hiển thị liền mạch."""
    merged_all: list[list[dict[str, Any]]] = []
    for bucket in para_buckets:
        if len(bucket) < 3:
            merged_all.append(bucket)
            continue
        out: list[dict[str, Any]] = []
        idx = 0
        n = len(bucket)
        while idx < n:
            cur = dict(bucket[idx])
            while (
                cur["op"] == target_op
                and idx + 2 < n
                and bucket[idx + 1]["op"] == "equal"
                and not bucket[idx + 1]["text"].strip()
                and bucket[idx + 2]["op"] == target_op
            ):
                ws_seg = bucket[idx + 1]
                nxt_seg = bucket[idx + 2]
                if "utf16_end" in cur and (
                    cur["utf16_end"] != ws_seg["utf16_start"]
                    or ws_seg["utf16_end"] != nxt_seg["utf16_start"]
                ):
                    break
                cur["text"] = cur["text"] + ws_seg["text"] + nxt_seg["text"]
                if "utf16_end" in cur:
                    cur["utf16_end"] = nxt_seg["utf16_end"]
                idx += 2
            out.append(cur)
            idx += 1
        merged_all.append(out)
    return merged_all


def _diff_paragraph_groups_by_words(
    left_paras: list[_ParagraphSpan],
    right_paras: list[_ParagraphSpan],
    left_mapper: _Utf16Mapper,
    right_mapper: _Utf16Mapper,
) -> tuple[list[list[dict[str, Any]]], list[list[dict[str, Any]]], bool]:
    left_tokens = _tokenize_paragraph_group(left_paras, left_mapper)
    right_tokens = _tokenize_paragraph_group(right_paras, right_mapper)

    left_buckets: list[list[dict[str, Any]]] = [[] for _ in left_paras]
    right_buckets: list[list[dict[str, Any]]] = [[] for _ in right_paras]

    if len(left_tokens) + len(right_tokens) > _MAX_WORD_DIFF_TOKENS * 2:
        for idx, p in enumerate(left_paras):
            _append_left_segment(left_buckets, idx, "delete", p.text)
        for idx, p in enumerate(right_paras):
            _append_right_segment(
                right_buckets, idx, "insert", p.text, p.utf16_start, p.utf16_end
            )
        return left_buckets, right_buckets, True

    left_strs = [tok.text for tok in left_tokens]
    right_strs = [tok.text for tok in right_tokens]
    matcher = difflib.SequenceMatcher(None, left_strs, right_strs, autojunk=False)

    has_changes = False
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for tok in left_tokens[i1:i2]:
                _append_left_segment(left_buckets, tok.para_idx, "equal", tok.text)
            for tok in right_tokens[j1:j2]:
                _append_right_segment(
                    right_buckets,
                    tok.para_idx,
                    "equal",
                    tok.text,
                    tok.utf16_start,
                    tok.utf16_end,
                )
        elif tag == "delete":
            has_changes = True
            for tok in left_tokens[i1:i2]:
                _append_left_segment(left_buckets, tok.para_idx, "delete", tok.text)
        elif tag == "insert":
            has_changes = True
            for tok in right_tokens[j1:j2]:
                _append_right_segment(
                    right_buckets,
                    tok.para_idx,
                    "insert",
                    tok.text,
                    tok.utf16_start,
                    tok.utf16_end,
                )
        else:
            has_changes = True
            for tok in left_tokens[i1:i2]:
                _append_left_segment(left_buckets, tok.para_idx, "delete", tok.text)
            for tok in right_tokens[j1:j2]:
                _append_right_segment(
                    right_buckets,
                    tok.para_idx,
                    "insert",
                    tok.text,
                    tok.utf16_start,
                    tok.utf16_end,
                )

    left_buckets = _merge_whitespace_bridges(left_buckets, "delete")
    right_buckets = _merge_whitespace_bridges(right_buckets, "insert")
    return left_buckets, right_buckets, has_changes


def _word_bag(text: str) -> set[str]:
    return {m.group(0).lower() for m in _WORD_KEY_RE.finditer(text)}


def _align_large_replace(
    left_paras: list[_ParagraphSpan],
    right_paras: list[_ParagraphSpan],
) -> list[tuple[list[_ParagraphSpan], list[_ParagraphSpan]]]:
    """Chia khối replace nhiều đoạn thành các nhóm con bằng neo tương đồng từ."""
    n_left = len(left_paras)
    n_right = len(right_paras)
    if n_left == n_right:
        return [([left_paras[k]], [right_paras[k]]) for k in range(n_left)]
    if max(n_left, n_right) <= 4:
        return [(left_paras, right_paras)]

    left_bags = [_word_bag(p.text) for p in left_paras]
    right_bags = [_word_bag(p.text) for p in right_paras]

    anchors: list[tuple[int, int]] = []
    min_j = 0
    window = 6
    for i in range(n_left):
        bag_l = left_bags[i]
        if not bag_l:
            continue
        approx_j = int(i * n_right / max(n_left, 1))
        lo = max(min_j, approx_j - window)
        hi = min(n_right, approx_j + window + 1)
        best_j = -1
        best_score = 0.0
        for j in range(lo, hi):
            bag_r = right_bags[j]
            if not bag_r:
                continue
            inter = len(bag_l & bag_r)
            if inter == 0:
                continue
            union = len(bag_l | bag_r)
            score = inter / union
            if score > best_score:
                best_score = score
                best_j = j
        if best_j != -1 and best_score >= 0.35:
            anchors.append((i, best_j))
            min_j = best_j + 1

    if not anchors:
        pairs: list[tuple[list[_ParagraphSpan], list[_ParagraphSpan]]] = []
        common = min(n_left, n_right)
        for k in range(common):
            pairs.append(([left_paras[k]], [right_paras[k]]))
        if n_left > common:
            pairs.append((left_paras[common:], []))
        if n_right > common:
            pairs.append(([], right_paras[common:]))
        return pairs

    groups: list[tuple[list[_ParagraphSpan], list[_ParagraphSpan]]] = []
    prev_i = 0
    prev_j = 0
    for ai, aj in anchors:
        if ai > prev_i or aj > prev_j:
            groups.extend(
                _emit_gap_groups(left_paras[prev_i:ai], right_paras[prev_j:aj])
            )
        groups.append(([left_paras[ai]], [right_paras[aj]]))
        prev_i = ai + 1
        prev_j = aj + 1
    if prev_i < n_left or prev_j < n_right:
        groups.extend(_emit_gap_groups(left_paras[prev_i:], right_paras[prev_j:]))
    return groups


def _emit_gap_groups(
    left_sub: list[_ParagraphSpan],
    right_sub: list[_ParagraphSpan],
) -> list[tuple[list[_ParagraphSpan], list[_ParagraphSpan]]]:
    if not left_sub and not right_sub:
        return []
    if not left_sub or not right_sub:
        return [(left_sub, right_sub)]
    if max(len(left_sub), len(right_sub)) <= 4:
        return [(left_sub, right_sub)]
    groups: list[tuple[list[_ParagraphSpan], list[_ParagraphSpan]]] = []
    common = min(len(left_sub), len(right_sub))
    for k in range(common):
        groups.append(([left_sub[k]], [right_sub[k]]))
    if len(left_sub) > common:
        groups.append((left_sub[common:], []))
    if len(right_sub) > common:
        groups.append(([], right_sub[common:]))
    return groups


def compute_chapter_diff(before_text: str, after_text: str) -> dict[str, Any]:
    """So hai bản văn bản chương (NFC) theo hai tầng: đoạn trước, từ trong đoạn đã khớp."""
    before_nfc = _to_nfc(before_text)
    after_nfc = _to_nfc(after_text)

    before_mapper = _build_utf16_mapper(before_nfc)
    after_mapper = _build_utf16_mapper(after_nfc)

    before_paras = _split_paragraphs_with_utf16(before_nfc, before_mapper)
    after_paras = _split_paragraphs_with_utf16(after_nfc, after_mapper)

    before_texts = [p.text for p in before_paras]
    after_texts = [p.text for p in after_paras]

    matcher = difflib.SequenceMatcher(None, before_texts, after_texts, autojunk=False)

    blocks: list[dict[str, Any]] = []
    any_changes = False

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                lp = before_paras[i1 + offset]
                rp = after_paras[j1 + offset]
                blocks.append(
                    {
                        "kind": "equal",
                        "left_paragraphs": [[{"op": "equal", "text": lp.text}]],
                        "right_paragraphs": [
                            [
                                {
                                    "op": "equal",
                                    "text": rp.text,
                                    "utf16_start": rp.utf16_start,
                                    "utf16_end": rp.utf16_end,
                                }
                            ]
                        ],
                    }
                )
        elif tag == "delete":
            any_changes = True
            for lp in before_paras[i1:i2]:
                blocks.append(
                    {
                        "kind": "delete",
                        "left_paragraphs": [[{"op": "delete", "text": lp.text}]],
                        "right_paragraphs": [],
                    }
                )
        elif tag == "insert":
            any_changes = True
            for rp in after_paras[j1:j2]:
                blocks.append(
                    {
                        "kind": "insert",
                        "left_paragraphs": [],
                        "right_paragraphs": [
                            [
                                {
                                    "op": "insert",
                                    "text": rp.text,
                                    "utf16_start": rp.utf16_start,
                                    "utf16_end": rp.utf16_end,
                                }
                            ]
                        ],
                    }
                )
        else:
            aligned_groups = _align_large_replace(
                before_paras[i1:i2],
                after_paras[j1:j2],
            )
            for grp_left, grp_right in aligned_groups:
                if not grp_left:
                    any_changes = True
                    for rp in grp_right:
                        blocks.append(
                            {
                                "kind": "insert",
                                "left_paragraphs": [],
                                "right_paragraphs": [
                                    [
                                        {
                                            "op": "insert",
                                            "text": rp.text,
                                            "utf16_start": rp.utf16_start,
                                            "utf16_end": rp.utf16_end,
                                        }
                                    ]
                                ],
                            }
                        )
                    continue
                if not grp_right:
                    any_changes = True
                    for lp in grp_left:
                        blocks.append(
                            {
                                "kind": "delete",
                                "left_paragraphs": [[{"op": "delete", "text": lp.text}]],
                                "right_paragraphs": [],
                            }
                        )
                    continue

                left_buckets, right_buckets, grp_changed = _diff_paragraph_groups_by_words(
                    grp_left,
                    grp_right,
                    before_mapper,
                    after_mapper,
                )
                if grp_changed:
                    any_changes = True
                blocks.append(
                    {
                        "kind": "replace" if grp_changed else "equal",
                        "left_paragraphs": left_buckets,
                        "right_paragraphs": right_buckets,
                    }
                )

    return {
        "before_text": before_nfc,
        "after_text": after_nfc,
        "has_changes": any_changes,
        "blocks": blocks,
    }


def enrich_findings_for_view(
    findings: list[dict[str, Any]],
    content: str | None,
) -> list[dict[str, Any]]:
    """Gắn thêm câu trích (sentence) và vị trí UTF-16 cho từng phát hiện của bản hiện hành."""
    if not findings:
        return []

    nfc = _to_nfc(content)
    has_positioned = bool(nfc) and any(
        item.get("start_offset") is not None for item in findings
    )

    slices: list[Any] = []
    mapper: _Utf16Mapper | None = None
    if has_positioned:
        slices = _build_part_slices(nfc, normalize_text(nfc))
        mapper = _build_utf16_mapper(nfc)

    enriched: list[dict[str, Any]] = []
    nfc_len = len(nfc)
    for item in findings:
        copy_item = dict(item)
        raw_start = item.get("start_offset")
        raw_end = item.get("end_offset")
        if raw_start is None or not nfc or mapper is None:
            copy_item["sentence"] = None
            copy_item["utf16_start"] = None
            copy_item["utf16_end"] = None
            copy_item["sentence_utf16_start"] = None
            copy_item["sentence_utf16_end"] = None
            enriched.append(copy_item)
            continue

        s_off = max(0, min(nfc_len, int(raw_start)))
        e_off = max(s_off, min(nfc_len, int(raw_end) if raw_end is not None else s_off))
        sent_span = _find_sentence_span_for_offset(nfc, slices, s_off, e_off)
        if sent_span is not None:
            sent_text = _to_nfc(nfc[sent_span[0] : sent_span[1]])
            sent_u16_start = mapper._to_utf16(sent_span[0])
            sent_u16_end = mapper._to_utf16(sent_span[1])
        else:
            sent_text = _to_nfc(nfc[s_off:e_off]).strip() or None
            sent_u16_start = mapper._to_utf16(s_off)
            sent_u16_end = mapper._to_utf16(e_off)

        copy_item["sentence"] = sent_text
        copy_item["utf16_start"] = mapper._to_utf16(s_off)
        copy_item["utf16_end"] = mapper._to_utf16(e_off)
        copy_item["sentence_utf16_start"] = sent_u16_start
        copy_item["sentence_utf16_end"] = sent_u16_end
        enriched.append(copy_item)

    return enriched


def _format_stat_for_view(stat: dict[str, Any] | None) -> dict[str, Any]:
    if stat is None:
        return {
            "measured": False,
            "word_count": None,
            "block_per_1000": None,
            "observe_per_1000": None,
        }
    return {
        "measured": True,
        "word_count": int(stat["word_count"]),
        "block_per_1000": float(stat["block_per_1000"]),
        "observe_per_1000": float(stat["observe_per_1000"]),
    }


def _load_last_refine_summary(
    connection: sqlite3.Connection,
    chapter_id: int,
) -> dict[str, Any] | None:
    """Đọc tóm tắt bước refine gần nhất của chương để trang Kiểm tra hiện số miếng áp/bỏ."""
    row = connection.execute(
        "SELECT id, gate_results_json "
        "FROM writing_step "
        "WHERE role = 'refine' "
        "AND (chapter_id = ? OR writing_run_id IN (SELECT id FROM writing_run WHERE chapter_id = ?)) "
        "ORDER BY id DESC LIMIT 1",
        (chapter_id, chapter_id),
    ).fetchone()
    if row is None:
        return None
    raw_gates = row["gate_results_json"]
    if not raw_gates:
        return None
    try:
        items = json.loads(raw_gates)
    except (TypeError, json.JSONDecodeError):
        return None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    g0 = items[0]
    return {
        "writing_step_id": int(row["id"]),
        "refine_unit": str(g0.get("refine_unit") or "chapter"),
        "result": str(g0.get("result") or ""),
        "patches_applied": g0.get("patches_applied"),
        "patches_rejected": list(g0.get("patches_rejected") or []),
        "no_change_count": len(g0.get("no_change") or []),
        "touched_ratio": g0.get("touched_ratio"),
        "net_added_ratio": g0.get("net_added_ratio"),
        "errors": list(g0.get("errors") or []),
    }


def get_chapter_refine_view(
    connection: sqlite3.Connection,
    chapter_id: int,
    *,
    since_refine: bool = False,
) -> dict[str, Any]:
    """Đọc dữ liệu sửa văn cho trang Kiểm tra (chỉ đọc DB, không chạy bộ luật)."""
    from app.repetition_check.chapter_stat import get_chapter_stat

    if isinstance(chapter_id, bool) or not isinstance(chapter_id, int):
        raise ValueError(f"Mã chương không hợp lệ: '{chapter_id}'.")

    chap_row = connection.execute(
        "SELECT id, current_chapter_version_id, deleted FROM chapter WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if chap_row is None or int(chap_row["deleted"]) != 0:
        from app.api import _tag_error

        raise _tag_error(
            LookupError("Không tìm thấy chương."),
            "er_not_found",
            {"thing_key": "er_thing_chapter"},
        )

    has_ai_refine_row = connection.execute(
        "SELECT 1 FROM chapter_version WHERE chapter_id = ? AND source IN ('ai_refine', 'ai_patch') LIMIT 1",
        (chapter_id,),
    ).fetchone()
    has_ai_refine_version = has_ai_refine_row is not None
    last_refine = _load_last_refine_summary(connection, chapter_id)

    current_ver_id = chap_row["current_chapter_version_id"]
    if current_ver_id is None:
        empty_res: dict[str, Any] = {
            "chapter_id": chapter_id,
            "current_chapter_version": None,
            "previous_chapter_version": None,
            "current_stat": _format_stat_for_view(None),
            "previous_stat": None,
            "has_ai_refine_version": has_ai_refine_version,
            "has_refine_unresolved": False,
            "diff": None,
            "last_refine": last_refine,
        }
        if since_refine:
            empty_res["refine_chapter_version"] = None
        return empty_res

    cur_row = connection.execute(
        "SELECT id, chapter_id, source, content, created_at "
        "FROM chapter_version WHERE id = ?",
        (int(current_ver_id),),
    ).fetchone()
    if cur_row is None:
        empty_res = {
            "chapter_id": chapter_id,
            "current_chapter_version": None,
            "previous_chapter_version": None,
            "current_stat": _format_stat_for_view(None),
            "previous_stat": None,
            "has_ai_refine_version": has_ai_refine_version,
            "has_refine_unresolved": False,
            "diff": None,
            "last_refine": last_refine,
        }
        if since_refine:
            empty_res["refine_chapter_version"] = None
        return empty_res

    cur_id = int(cur_row["id"])
    cur_source = str(cur_row["source"])
    cur_nfc = _to_nfc(cur_row["content"])
    cur_mapper = _build_utf16_mapper(cur_nfc)
    cur_paragraphs = [
        {
            "text": p.text,
            "utf16_start": p.utf16_start,
            "utf16_end": p.utf16_end,
        }
        for p in _split_paragraphs_with_utf16(cur_nfc, cur_mapper)
    ]

    unresolved_row = connection.execute(
        "SELECT 1 FROM finding "
        "WHERE chapter_version_id = ? AND source = 'refine' AND rule_id = 'REFINE_UNRESOLVED' "
        "LIMIT 1",
        (cur_id,),
    ).fetchone()
    has_refine_unresolved = unresolved_row is not None

    cur_stat = _format_stat_for_view(get_chapter_stat(connection, cur_id))

    prev_info: dict[str, Any] | None = None
    prev_stat: dict[str, Any] | None = None
    diff_result: dict[str, Any] | None = None
    refine_ver_info: dict[str, Any] | None = None

    if since_refine:
        ref_row = connection.execute(
            "SELECT id, source, created_at FROM chapter_version "
            "WHERE chapter_id = ? AND source IN ('ai_refine', 'ai_patch') "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id,),
        ).fetchone()
        if ref_row is not None:
            ref_id = int(ref_row["id"])
            refine_ver_info = {
                "id": ref_id,
                "source": str(ref_row["source"]),
                "created_at": str(ref_row["created_at"]),
            }
            prev_row = connection.execute(
                "SELECT id, chapter_id, source, content, created_at "
                "FROM chapter_version "
                "WHERE chapter_id = ? AND id < ? "
                "ORDER BY id DESC LIMIT 1",
                (chapter_id, ref_id),
            ).fetchone()
            if prev_row is not None:
                prev_id = int(prev_row["id"])
                prev_nfc = _to_nfc(prev_row["content"])
                prev_info = {
                    "id": prev_id,
                    "source": str(prev_row["source"]),
                    "word_count": count_words(prev_nfc),
                    "created_at": str(prev_row["created_at"]),
                }
                prev_stat = _format_stat_for_view(get_chapter_stat(connection, prev_id))
                diff_result = compute_chapter_diff(prev_nfc, cur_nfc)
    elif cur_source in ("ai_refine", "ai_patch"):
        prev_row = connection.execute(
            "SELECT id, chapter_id, source, content, created_at "
            "FROM chapter_version "
            "WHERE chapter_id = ? AND id < ? "
            "ORDER BY id DESC LIMIT 1",
            (chapter_id, cur_id),
        ).fetchone()
        if prev_row is not None:
            prev_id = int(prev_row["id"])
            prev_nfc = _to_nfc(prev_row["content"])
            prev_info = {
                "id": prev_id,
                "source": str(prev_row["source"]),
                "word_count": count_words(prev_nfc),
                "created_at": str(prev_row["created_at"]),
            }
            prev_stat = _format_stat_for_view(get_chapter_stat(connection, prev_id))
            diff_result = compute_chapter_diff(prev_nfc, cur_nfc)

    result: dict[str, Any] = {
        "chapter_id": chapter_id,
        "current_chapter_version": {
            "id": cur_id,
            "source": cur_source,
            "word_count": count_words(cur_nfc),
            "created_at": str(cur_row["created_at"]),
            "content": cur_nfc,
            "paragraphs": cur_paragraphs,
        },
        "previous_chapter_version": prev_info,
        "current_stat": cur_stat,
        "previous_stat": prev_stat,
        "has_ai_refine_version": has_ai_refine_version,
        "has_refine_unresolved": has_refine_unresolved,
        "diff": diff_result,
        "last_refine": last_refine,
    }
    if since_refine:
        result["refine_chapter_version"] = refine_ver_info
    return result
