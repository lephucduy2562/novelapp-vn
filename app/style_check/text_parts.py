"""Tách nội dung một chương thành bảy loại phần văn bản."""

from typing import Any


def _line_spans(text: str) -> list[tuple[int, int, str]]:
    """Tách văn bản theo '\\n' (giữ nguyên độ lệch gốc, chỉ cắt '\\r' ở cuối dòng)."""
    spans: list[tuple[int, int, str]] = []
    pos = 0
    for raw_line in text.split("\n"):
        no_cr = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        stripped_left = no_cr.lstrip()
        if stripped_left:
            lead_ws = len(no_cr) - len(stripped_left)
            core = stripped_left.rstrip()
            core_start = pos + lead_ws
            spans.append((core_start, core_start + len(core), core))
        else:
            spans.append((pos, pos, ""))
        pos += len(raw_line) + 1
    return spans


def _star_runs(segment: str) -> list[tuple[int, int]]:
    """Tìm các dãy dấu '*' liên tiếp trong đoạn."""
    runs: list[tuple[int, int]] = []
    i = 0
    n = len(segment)
    while i < n:
        if segment[i] == "*":
            j = i + 1
            while j < n and segment[j] == "*":
                j += 1
            runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _find_bold_pairs(segment: str) -> list[tuple[int, int, int, int]]:
    """Tìm các cặp nhấn '**…**' hợp lệ (open_start, open_end, close_start, close_end)."""
    runs = _star_runs(segment)
    n = len(segment)
    pairs: list[tuple[int, int, int, int]] = []
    idx = 0
    num_runs = len(runs)
    while idx < num_runs:
        r_start, r_end = runs[idx]
        length = r_end - r_start
        if length not in (2, 3):
            idx += 1
            continue
        open_start = r_start if length == 2 else r_start + 1
        open_end = open_start + 2
        if open_end >= n or segment[open_end].isspace():
            idx += 1
            continue
        matched_j = -1
        for j in range(idx + 1, num_runs):
            c_start, c_end = runs[j]
            c_len = c_end - c_start
            if c_len not in (2, 3):
                continue
            close_start = c_start
            close_end = c_start + 2
            if close_start <= open_end:
                continue
            if segment[close_start - 1].isspace():
                continue
            pairs.append((open_start, open_end, close_start, close_end))
            matched_j = j
            break
        if matched_j != -1:
            idx = matched_j + 1
        else:
            idx += 1
    return pairs


def _extract_emphasis(raw: str) -> tuple[str, list[list[int]]]:
    """Bỏ dấu '**' hợp lệ và trả về chữ sạch kèm danh sách [start, end]."""
    if "**" not in raw:
        return raw, []
    pairs = _find_bold_pairs(raw)
    if not pairs:
        return raw, []
    out_parts: list[str] = []
    spans: list[list[int]] = []
    cursor = 0
    out_len = 0
    for open_start, open_end, close_start, close_end in pairs:
        if open_start > cursor:
            before = raw[cursor:open_start]
            out_parts.append(before)
            out_len += len(before)
        inner = raw[open_end:close_start]
        span_start = out_len
        out_parts.append(inner)
        out_len += len(inner)
        spans.append([span_start, out_len])
        cursor = close_end
    if cursor < len(raw):
        out_parts.append(raw[cursor:])
    return "".join(out_parts), spans


def _split_dialogue_ranges(core: str) -> list[tuple[bool, int, int]]:
    """Tách dòng thường thành các khoảng (is_dialogue, start, end) trong `core`."""
    ranges: list[tuple[bool, int, int]] = []
    n = len(core)
    i = 0
    prose_start = 0
    while i < n:
        ch = core[i]
        if ch in ("“", '"'):
            if i > prose_start:
                ranges.append((False, prose_start, i))
            close_idx = -1
            for k in range(i + 1, n):
                if core[k] in ("”", '"'):
                    close_idx = k
                    break
            end = close_idx + 1 if close_idx != -1 else n
            ranges.append((True, i, end))
            i = end
            prose_start = end
        else:
            i += 1
    if prose_start < n:
        ranges.append((False, prose_start, n))
    return ranges


def _find_thought_ranges(segment: str) -> list[tuple[int, int]]:
    """Tìm các khoảng suy nghĩ '*…*' hợp lệ, bỏ qua '*' nằm trong cặp '**…**'."""
    if "*" not in segment:
        return []
    bold_pairs = _find_bold_pairs(segment)
    if bold_pairs:
        chars = list(segment)
        for open_start, _open_end, _close_start, close_end in bold_pairs:
            for k in range(open_start, close_end):
                chars[k] = "x"
        masked = "".join(chars)
    else:
        masked = segment

    single_positions = [r_start for r_start, r_end in _star_runs(masked) if r_end - r_start == 1]
    if len(single_positions) < 2:
        return []

    n = len(masked)
    thoughts: list[tuple[int, int]] = []
    idx = 0
    num_pos = len(single_positions)
    while idx < num_pos:
        open_pos = single_positions[idx]
        if open_pos + 1 >= n or masked[open_pos + 1].isspace():
            idx += 1
            continue
        matched_j = -1
        for j in range(idx + 1, num_pos):
            close_pos = single_positions[j]
            if close_pos <= open_pos + 1:
                continue
            if masked[close_pos - 1].isspace():
                continue
            thoughts.append((open_pos, close_pos + 1))
            matched_j = j
            break
        if matched_j != -1:
            idx = matched_j + 1
        else:
            idx += 1
    return thoughts


def _is_sound_effect(core: str) -> bool:
    """Kiểm tra dòng có phải âm thanh / tiếng động độc lập."""
    if any(ch in core for ch in ("“", "”", '"', "*")):
        return False
    if core.startswith(("—", "-")):
        return False
    words = core.split()
    if not (1 <= len(words) <= 5):
        return False
    return core.endswith(("!", ".", "…"))


def _make_part(
    paragraph_index: int,
    text_part: str,
    text: str,
    dialogue_index: int | None,
    emphasis_spans: list[list[int]],
    start_offset: int,
    end_offset: int,
) -> dict[str, Any]:
    """Tạo một từ điển phần văn bản đủ 7 khóa chuẩn."""
    return {
        "paragraph_index": paragraph_index,
        "text_part": text_part,
        "text": text,
        "dialogue_index": dialogue_index,
        "emphasis_spans": emphasis_spans,
        "start_offset": start_offset,
        "end_offset": end_offset,
    }


def split_text_parts(text: str) -> list[dict[str, Any]]:
    """Tách nội dung chương thành danh sách các phần văn bản với vị trí ký tự gốc."""
    if not text:
        return []

    lines = _line_spans(text)
    parts: list[dict[str, Any]] = []
    paragraph_index = 0
    dialogue_index = 0
    idx = 0
    num_lines = len(lines)

    while idx < num_lines:
        core_start, core_end, core = lines[idx]
        if not core:
            idx += 1
            continue

        paragraph_index += 1

        if core == "***":
            parts.append(
                _make_part(paragraph_index, "outside_story", "***", None, [], core_start, core_end)
            )
            idx += 1
            continue

        if core.startswith("#"):
            clean_heading = core.lstrip("#").lstrip()
            parts.append(
                _make_part(
                    paragraph_index,
                    "outside_story",
                    clean_heading,
                    None,
                    [],
                    core_start,
                    core_end,
                )
            )
            idx += 1
            continue

        if core.startswith(">"):
            written_lines: list[str] = []
            block_start = core_start
            block_end = core_end
            while idx < num_lines and lines[idx][2].startswith(">"):
                _, line_end, line_core = lines[idx]
                inner = line_core[1:]
                if inner.startswith(" "):
                    inner = inner[1:]
                written_lines.append(inner)
                block_end = line_end
                idx += 1
            parts.append(
                _make_part(
                    paragraph_index,
                    "written_text",
                    "\n".join(written_lines),
                    None,
                    [],
                    block_start,
                    block_end,
                )
            )
            continue

        if core.startswith("[") and core.endswith("]"):
            inner_sys = core[1:-1].strip()
            parts.append(
                _make_part(
                    paragraph_index,
                    "system_text",
                    inner_sys,
                    None,
                    [],
                    core_start,
                    core_end,
                )
            )
            idx += 1
            continue

        if _is_sound_effect(core):
            parts.append(
                _make_part(
                    paragraph_index,
                    "sound_effect",
                    core,
                    None,
                    [],
                    core_start,
                    core_end,
                )
            )
            idx += 1
            continue

        for is_dialogue, rel_start, rel_end in _split_dialogue_ranges(core):
            segment = core[rel_start:rel_end]
            if is_dialogue:
                dialogue_index += 1
                clean_text, emp_spans = _extract_emphasis(segment)
                parts.append(
                    _make_part(
                        paragraph_index,
                        "dialogue",
                        clean_text,
                        dialogue_index,
                        emp_spans,
                        core_start + rel_start,
                        core_start + rel_end,
                    )
                )
            else:
                thought_ranges = _find_thought_ranges(segment)
                seg_cursor = 0
                for t_start, t_end in thought_ranges:
                    if t_start > seg_cursor:
                        narr_raw = segment[seg_cursor:t_start]
                        clean_narr, narr_emp = _extract_emphasis(narr_raw)
                        parts.append(
                            _make_part(
                                paragraph_index,
                                "narration",
                                clean_narr,
                                None,
                                narr_emp,
                                core_start + rel_start + seg_cursor,
                                core_start + rel_start + t_start,
                            )
                        )
                    thought_raw = segment[t_start + 1 : t_end - 1]
                    clean_thought, thought_emp = _extract_emphasis(thought_raw)
                    parts.append(
                        _make_part(
                            paragraph_index,
                            "thought",
                            clean_thought,
                            None,
                            thought_emp,
                            core_start + rel_start + t_start,
                            core_start + rel_start + t_end,
                        )
                    )
                    seg_cursor = t_end
                if seg_cursor < len(segment):
                    narr_raw = segment[seg_cursor:]
                    clean_narr, narr_emp = _extract_emphasis(narr_raw)
                    parts.append(
                        _make_part(
                            paragraph_index,
                            "narration",
                            clean_narr,
                            None,
                            narr_emp,
                            core_start + rel_start + seg_cursor,
                            core_start + rel_end,
                        )
                    )

        idx += 1

    return parts


def split_chapter_scenes(text: str) -> list[str]:
    """Tách nội dung chương thành danh sách các cảnh theo dòng chỉ có '***'."""
    if not text:
        return []

    lines = [line.rstrip("\r") for line in text.split("\n")]
    scenes: list[str] = []
    current: list[str] = []

    def _flush() -> None:
        start = 0
        end = len(current)
        while start < end and not current[start].strip():
            start += 1
        while end > start and not current[end - 1].strip():
            end -= 1
        if start < end:
            scenes.append("\n".join(current[start:end]))

    for line in lines:
        if line.strip() == "***":
            _flush()
            current = []
        else:
            current.append(line)
    _flush()
    return scenes
