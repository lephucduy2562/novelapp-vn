"""Công cụ chạy lô không giao diện để đo và thử quy trình viết nhiều chương."""

import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import sys
import tomllib
from typing import Any
import unicodedata

import httpx

from app.config import load_config
from app.pipeline import (
    approve_outline,
    create_writing_run,
    get_writing_step,
    list_writing_steps,
)
from app.preset import DEFAULT_PRESET, update_preset
from app.preset.preset import _validate_and_normalize_preset
from app.storage import (
    create_book,
    create_chapter,
    get_chapter,
    get_chapter_version,
    open_database,
)
from app.style_check import count_words
from app.world import (
    create_address_term,
    create_character,
    create_fixed_fact,
    update_setting_profile,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_RESULTS_DIR = _REPO_ROOT / "experiments" / "results" / "batch"
_CSV_COLUMNS: tuple[str, ...] = (
    "chapter_number",
    "writing_run_id",
    "words",
    "length_flag",
    "retried_steps",
    "fell_back_steps",
    "input_tokens",
    "output_tokens",
    "elapsed_ms",
)
_ALLOWED_SWITCH_KEYS: frozenset[str] = frozenset(
    key for key, value in DEFAULT_PRESET.items() if isinstance(value, (bool, int, str))
)
_INT_STR_RE = re.compile(r"^[+-]?\d+$")
_FENCE_OPEN_RE = re.compile(r"```(?:json)?", re.IGNORECASE)


def _to_nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _coerce_switch_cli_value(raw_value: str) -> Any:
    lowered = raw_value.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if _INT_STR_RE.fullmatch(raw_value) is not None:
        return int(raw_value)
    return raw_value


def _parse_switches(switches: dict[str, Any] | str | None) -> dict[str, Any]:
    if switches is None:
        return {}

    raw_dict: dict[str, Any] = {}
    if isinstance(switches, dict):
        raw_dict = dict(switches)
    elif isinstance(switches, str):
        trimmed = _to_nfc(switches).strip()
        if not trimmed:
            return {}
        for part in trimmed.split(","):
            item = part.strip()
            if "=" not in item:
                raise ValueError(
                    f"Định dạng công tắc không hợp lệ: '{item}'. Dùng dạng khóa=giá trị."
                )
            key, raw_val = item.split("=", 1)
            norm_key = key.strip()
            if not norm_key:
                raise ValueError(
                    f"Định dạng công tắc không hợp lệ: '{item}'. Dùng dạng khóa=giá trị."
                )
            raw_dict[norm_key] = _coerce_switch_cli_value(raw_val.strip())
    else:
        raise ValueError("Công tắc phải là dict hoặc chuỗi 'khóa=giá trị,...'.")

    for key in raw_dict:
        if not isinstance(key, str) or key not in _ALLOWED_SWITCH_KEYS:
            raise ValueError(f"Công tắc không hợp lệ: '{key}'.")

    return _validate_and_normalize_preset(raw_dict)


def _parse_json_dict(raw_text: str) -> dict[str, Any] | None:
    text = raw_text.strip()
    if text.startswith("```") and text.endswith("```"):
        lines = text.splitlines()
        if (
            len(lines) >= 2
            and _FENCE_OPEN_RE.fullmatch(lines[0].strip()) is not None
            and lines[-1].strip() == "```"
        ):
            text = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


def _write_metrics_csv(csv_path: Path, rows: list[dict[str, Any]]) -> None:
    with open(csv_path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(_CSV_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in _CSV_COLUMNS})


def _step_has_gate_result(step: dict[str, Any], target_result: str) -> bool:
    gates = step.get("gate_results_json")
    if not isinstance(gates, list):
        return False
    return any(
        isinstance(gate, dict) and gate.get("result") == target_result
        for gate in gates
    )


def _extract_draft_length_flag(run_steps: list[dict[str, Any]]) -> str:
    for step in run_steps:
        if step.get("role") != "draft":
            continue
        gates = step.get("gate_results_json")
        if not isinstance(gates, list):
            return ""
        for gate in gates:
            if isinstance(gate, dict) and "length_flag" in gate:
                flag = gate.get("length_flag")
                return str(flag) if flag is not None else ""
        return ""
    return ""


def _format_run_error(chapter_num: int, run: dict[str, Any], out_path: Path) -> str:
    step_state = run.get("failed_status") or run.get("status") or "unknown"
    error_text = run.get("error") or f"trạng thái '{run.get('status')}'"
    return (
        f"Chương {chapter_num} dừng ở bước '{step_state}': {error_text}. "
        f"Kết quả các chương trước ở {out_path}."
    )


def _seed_book_from_scenario(
    connection: sqlite3.Connection,
    scenario: dict[str, Any],
    scenario_id: str,
    normalized_switches: dict[str, Any],
) -> int:
    genre = scenario.get("genre", "")
    if not isinstance(genre, str):
        raise ValueError("Khóa 'genre' trong file sách mẫu phải là chuỗi.")

    try:
        book = create_book(connection, title=scenario_id, description=genre)
    except ValueError as err:
        raise ValueError(f"Khóa 'scenario_id' / 'genre': {err}") from err
    book_id = int(book["id"])

    raw_characters = scenario.get("characters", [])
    if not isinstance(raw_characters, list):
        raise ValueError("Khóa 'characters' trong file sách mẫu phải là danh sách.")

    char_id_map: dict[str, int] = {}
    for idx, entry in enumerate(raw_characters, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Khóa 'characters[{idx}]' phải là bảng dữ liệu.")
        raw_cid = entry.get("id")
        if not isinstance(raw_cid, str) or not raw_cid.strip():
            raise ValueError(f"Khóa 'characters[{idx}].id' không hợp lệ.")
        if raw_cid in char_id_map:
            raise ValueError(f"Khóa 'characters': trùng mã '{raw_cid}'.")
        payload = {
            k: v
            for k, v in entry.items()
            if k not in ("id", "personality", "speech_style", "signature_gestures", "goal", "role", "regional_voice")
        }
        try:
            created_char = create_character(connection, book_id, payload)
        except ValueError as err:
            raise ValueError(f"Khóa 'characters' ({raw_cid}): {err}") from err
        char_id_map[raw_cid] = int(created_char["id"])

    raw_profile = scenario.get("setting_profile")
    if raw_profile is not None:
        if not isinstance(raw_profile, dict):
            raise ValueError("Khóa 'setting_profile' phải là bảng dữ liệu.")
        profile_payload = {
            k: v
            for k, v in raw_profile.items()
            if k not in ("vn_period", "default_register")
        }
        if (
            "pov_character_id" in profile_payload
            and profile_payload["pov_character_id"] is not None
        ):
            pov_ref = profile_payload["pov_character_id"]
            if not isinstance(pov_ref, str) or pov_ref not in char_id_map:
                raise ValueError(
                    f"Khóa 'setting_profile.pov_character_id' không hợp lệ: '{pov_ref}'."
                )
            profile_payload["pov_character_id"] = char_id_map[pov_ref]
        try:
            update_setting_profile(connection, book_id, profile_payload)
        except ValueError as err:
            raise ValueError(f"Khóa 'setting_profile': {err}") from err

    raw_terms = scenario.get("address_terms", [])
    if not isinstance(raw_terms, list):
        raise ValueError("Khóa 'address_terms' trong file sách mẫu phải là danh sách.")
    for idx, entry in enumerate(raw_terms, start=1):
        if not isinstance(entry, dict):
            raise ValueError(f"Khóa 'address_terms[{idx}]' phải là bảng dữ liệu.")
        term_payload = dict(entry)
        for ref_key in ("speaker_character_id", "listener_character_id"):
            ref_val = term_payload.get(ref_key)
            if not isinstance(ref_val, str) or ref_val not in char_id_map:
                raise ValueError(
                    f"Khóa 'address_terms[{idx}].{ref_key}' không hợp lệ: '{ref_val}'."
                )
            term_payload[ref_key] = char_id_map[ref_val]
        try:
            create_address_term(connection, book_id, term_payload)
        except ValueError as err:
            raise ValueError(f"Khóa 'address_terms[{idx}]': {err}") from err

    raw_facts = scenario.get("fixed_facts", [])
    if not isinstance(raw_facts, list):
        raise ValueError("Khóa 'fixed_facts' trong file sách mẫu phải là danh sách.")
    for idx, fact in enumerate(raw_facts, start=1):
        try:
            create_fixed_fact(connection, book_id, fact)
        except ValueError as err:
            raise ValueError(f"Khóa 'fixed_facts[{idx}]': {err}") from err

    preset_override: dict[str, Any] = {}
    if "target_words" in scenario:
        preset_override["chapter_length_words"] = scenario["target_words"]
    preset_override.update(normalized_switches)
    if preset_override:
        try:
            update_preset(connection, book_id, preset_override)
        except ValueError as err:
            raise ValueError(f"Khóa 'target_words' / preset: {err}") from err

    return book_id


def run_batch(
    scenario_path: Path | str,
    chapters: int,
    switches: dict[str, Any] | str | None = None,
    out_dir: Path | str | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Path:
    """Chạy lô N chương trên một cơ sở dữ liệu riêng từ file sách mẫu và xuất batch_metrics.csv."""
    scenario_file = Path(scenario_path)
    if not scenario_file.is_file():
        raise FileNotFoundError(f"Không tìm thấy file sách mẫu: {scenario_file}")
    scenario = tomllib.loads(scenario_file.read_text(encoding="utf-8"))

    scenario_id_raw = scenario.get("scenario_id")
    if not isinstance(scenario_id_raw, str) or not _to_nfc(scenario_id_raw).strip():
        raise ValueError("File sách mẫu thiếu khóa 'scenario_id' hợp lệ.")
    scenario_id = _to_nfc(scenario_id_raw).strip()

    if isinstance(chapters, bool) or not isinstance(chapters, int) or chapters < 1:
        raise ValueError("Số chương phải là số nguyên lớn hơn hoặc bằng 1.")

    raw_directions = scenario.get("directions")
    if raw_directions is None:
        directions_list: list[Any] = []
    elif isinstance(raw_directions, list):
        directions_list = raw_directions
    else:
        raise ValueError("Khóa 'directions' trong file sách mẫu phải là danh sách.")

    if len(directions_list) < chapters:
        raise ValueError(
            f"File sách mẫu chỉ có {len(directions_list)} định hướng, "
            f"không đủ cho {chapters} chương."
        )

    normalized_switches = _parse_switches(switches)

    if out_dir is None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = _DEFAULT_RESULTS_DIR / f"{scenario_id}_{timestamp}"
    else:
        out_path = Path(out_dir)

    if (out_path / "novelapp.db").exists():
        raise ValueError("Thư mục kết quả đã có novelapp.db, chọn thư mục khác.")

    effective_config = load_config() if config is None else config

    out_path.mkdir(parents=True, exist_ok=True)
    db_path = out_path / "novelapp.db"
    csv_path = out_path / "batch_metrics.csv"

    connection = open_database(db_path)
    try:
        book_id = _seed_book_from_scenario(
            connection, scenario, scenario_id, normalized_switches
        )
        metrics_rows: list[dict[str, Any]] = []

        for chapter_num in range(1, chapters + 1):
            chapter = create_chapter(
                connection, book_id, f"Chương {chapter_num}", number=chapter_num
            )
            chapter_id = int(chapter["id"])
            direction_text = directions_list[chapter_num - 1]
            if not isinstance(direction_text, str):
                _write_metrics_csv(csv_path, metrics_rows)
                raise ValueError(
                    f"Khóa 'directions[{chapter_num}]' phải là chuỗi."
                )

            run = create_writing_run(
                connection,
                chapter_id,
                direction_text,
                config=effective_config,
                transport=transport,
            )
            if run["status"] != "awaiting_outline_approval":
                _write_metrics_csv(csv_path, metrics_rows)
                raise RuntimeError(_format_run_error(chapter_num, run, out_path))

            steps = list_writing_steps(connection, chapter_id=chapter_id)
            outline_step_item = next(
                (
                    item
                    for item in steps
                    if item.get("writing_run_id") == run["id"]
                    and item.get("role") == "outline"
                    and item.get("error") == ""
                ),
                None,
            )
            if outline_step_item is None:
                _write_metrics_csv(csv_path, metrics_rows)
                raise RuntimeError(
                    f"Chương {chapter_num} dừng ở bước 'awaiting_outline_approval': "
                    f"Không tìm thấy dàn ý chờ duyệt. Kết quả các chương trước ở {out_path}."
                )

            outline_detail = get_writing_step(connection, int(outline_step_item["id"]))
            outline_dict = _parse_json_dict(str(outline_detail.get("output_text") or ""))
            if outline_dict is None:
                _write_metrics_csv(csv_path, metrics_rows)
                raise RuntimeError(
                    f"Chương {chapter_num} dừng ở bước 'awaiting_outline_approval': "
                    f"Không đọc được JSON dàn ý chờ duyệt. Kết quả các chương trước ở {out_path}."
                )

            try:
                final_run = approve_outline(
                    connection,
                    int(run["id"]),
                    outline_dict,
                    accepted_new_characters=[],
                    config=effective_config,
                    transport=transport,
                )
            except ValueError as err:
                _write_metrics_csv(csv_path, metrics_rows)
                raise RuntimeError(
                    f"Chương {chapter_num} dừng ở bước 'awaiting_outline_approval': "
                    f"{err}. Kết quả các chương trước ở {out_path}."
                ) from err

            if final_run["status"] != "done":
                _write_metrics_csv(csv_path, metrics_rows)
                raise RuntimeError(_format_run_error(chapter_num, final_run, out_path))

            latest_chapter = get_chapter(connection, chapter_id)
            words = 0
            if (
                latest_chapter is not None
                and latest_chapter.get("current_chapter_version_id") is not None
            ):
                ver = get_chapter_version(
                    connection, int(latest_chapter["current_chapter_version_id"])
                )
                if ver is not None and isinstance(ver.get("content"), str):
                    words = count_words(ver["content"])

            run_steps = [
                item
                for item in list_writing_steps(connection, chapter_id=chapter_id)
                if item.get("writing_run_id") == final_run["id"]
            ]

            metrics_rows.append(
                {
                    "chapter_number": chapter_num,
                    "writing_run_id": int(final_run["id"]),
                    "words": words,
                    "length_flag": _extract_draft_length_flag(run_steps),
                    "retried_steps": sum(
                        1 for s in run_steps if _step_has_gate_result(s, "retried")
                    ),
                    "fell_back_steps": sum(
                        1 for s in run_steps if _step_has_gate_result(s, "fell_back")
                    ),
                    "input_tokens": sum(
                        int(s.get("input_tokens") or 0) for s in run_steps
                    ),
                    "output_tokens": sum(
                        int(s.get("output_tokens") or 0) for s in run_steps
                    ),
                    "elapsed_ms": sum(
                        int(s.get("elapsed_ms") or 0) for s in run_steps
                    ),
                }
            )
            _write_metrics_csv(csv_path, metrics_rows)

        return out_path
    finally:
        connection.close()


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m experiments.run_batch",
        description="Chạy lô nhiều chương từ file sách mẫu trên cơ sở dữ liệu riêng.",
    )
    parser.add_argument(
        "--scenario",
        required=True,
        help="Đường dẫn file sách mẫu TOML.",
    )
    parser.add_argument(
        "--chapters",
        required=True,
        type=int,
        help="Số chương cần chạy (>= 1).",
    )
    parser.add_argument(
        "--switches",
        default=None,
        help="Các công tắc ghi đè preset dạng khóa=giá trị,khóa=giá trị.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Thư mục lưu kết quả (novelapp.db và batch_metrics.csv).",
    )
    return parser


def _ensure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="replace")


def main(
    argv: list[str] | None = None,
    config: dict[str, Any] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Điểm vào dòng lệnh cho python -m experiments.run_batch."""
    _ensure_utf8_stdio()
    parser = _build_arg_parser()
    try:
        args = parser.parse_args(argv)
        out_path = run_batch(
            scenario_path=args.scenario,
            chapters=args.chapters,
            switches=args.switches,
            out_dir=args.out,
            config=config,
            transport=transport,
        )
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 1
    except Exception as err:
        print(str(err), file=sys.stderr)
        return 1

    print(f"Xong {args.chapters} chương. Kết quả: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
