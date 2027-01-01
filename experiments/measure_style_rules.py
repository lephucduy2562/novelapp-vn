"""Công cụ đo bộ luật kiểm văn GĐ5 5.1 trên một thư mục các chương mẫu."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
import sys
import tomllib
from typing import Any
import unicodedata

from app.style_check.checker import check_text, load_rules

_EXCLUDED_FILENAMES: frozenset[str] = frozenset({"DAU_VAO.md", "BAO_CAO_CHAY.md"})


def _load_scenario_profiles(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    raw = path.read_text(encoding="utf-8")
    data = tomllib.loads(raw)
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, dict):
        raise ValueError("File ánh xạ bối cảnh thiếu bảng [scenarios].")
    profiles: dict[str, dict[str, Any]] = {}
    for key, val in scenarios.items():
        if isinstance(val, dict):
            profiles[str(key)] = {str(k): v for k, v in val.items()}
    return profiles


def _collect_chapter_files(corpus_dir: Path) -> list[Path]:
    """Thu thập mọi file chương (chuong_*.md nếu có, loại bỏ cham/, DAU_VAO.md, BAO_CAO_CHAY.md)."""
    all_md: list[Path] = []
    for item in corpus_dir.rglob("*.md"):
        if not item.is_file():
            continue
        rel_parts = item.relative_to(corpus_dir).parts
        if "cham" in rel_parts:
            continue
        if item.name in _EXCLUDED_FILENAMES:
            continue
        all_md.append(item)

    chapter_named = [p for p in all_md if p.name.startswith("chuong_")]
    chosen = chapter_named if chapter_named else all_md
    chosen.sort(key=lambda p: p.relative_to(corpus_dir).as_posix())
    return chosen


def _profile_for_file(
    file_path: Path,
    corpus_dir: Path,
    profiles_by_scenario: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if not profiles_by_scenario:
        return None
    rel_parts = file_path.relative_to(corpus_dir).parts
    for part in rel_parts[:-1]:
        if part in profiles_by_scenario:
            return profiles_by_scenario[part]
    return None


def _clean_single_line(text: str) -> str:
    return " ".join(text.replace("\r", " ").replace("\n", " ").split())


def measure_style_rules(
    corpus_dir: Path | str,
    out_dir: Path | str,
    scenario_profiles_path: Path | str | None = None,
) -> dict[str, Any]:
    """Chạy kiểm văn trên tập chương trong corpus_dir và xuất hai file báo cáo ra out_dir."""
    root = Path(corpus_dir)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Không tìm thấy thư mục đầu vào: {corpus_dir}")

    output_root = Path(out_dir)
    output_root.mkdir(parents=True, exist_ok=True)

    profiles_path = Path(scenario_profiles_path) if scenario_profiles_path is not None else None
    profiles_by_scenario = _load_scenario_profiles(profiles_path)

    chapter_files = _collect_chapter_files(root)
    rules = load_rules()

    total_words = 0
    total_block = 0
    total_observe = 0
    sum_block_rate = 0.0
    sum_observe_rate = 0.0

    hit_counts: dict[str, int] = defaultdict(int)
    chapter_hits: dict[str, set[str]] = defaultdict(set)
    excerpts_by_code: dict[str, list[tuple[str, int, str, str, str]]] = defaultdict(list)

    for file_path in chapter_files:
        rel_str = file_path.relative_to(root).as_posix()
        content = unicodedata.normalize("NFC", file_path.read_text(encoding="utf-8"))
        profile = _profile_for_file(file_path, root, profiles_by_scenario)

        report = check_text(content, setting_profile=profile, rules=rules)
        total_words += report.words
        sum_block_rate += report.block_per_1000
        sum_observe_rate += report.observe_per_1000

        for f in report.findings:
            code = f.error_code or "V0"
            hit_counts[code] += 1
            chapter_hits[code].add(rel_str)
            if f.severity == "block":
                total_block += 1
            else:
                total_observe += 1
            excerpts_by_code[code].append(
                (rel_str, f.line, code, f.rule_id, _clean_single_line(f.excerpt))
            )

    chapter_count = len(chapter_files)
    mean_block_rate = round(sum_block_rate / chapter_count, 2) if chapter_count > 0 else 0.0
    mean_observe_rate = round(sum_observe_rate / chapter_count, 2) if chapter_count > 0 else 0.0
    corpus_block_rate = round(total_block / total_words * 1000.0, 2) if total_words > 0 else 0.0
    corpus_observe_rate = (
        round(total_observe / total_words * 1000.0, 2) if total_words > 0 else 0.0
    )

    sorted_codes = sorted(
        hit_counts.keys(),
        key=lambda c: (-hit_counts[c], -len(chapter_hits[c]), c),
    )

    rows_summary: list[dict[str, Any]] = []
    for code in sorted_codes:
        cnt = hit_counts[code]
        ch_cnt = len(chapter_hits[code])
        per_1000 = round(cnt / total_words * 1000.0, 4) if total_words > 0 else 0.0
        rows_summary.append(
            {
                "error_code": code,
                "hit_count": cnt,
                "chapter_count": ch_cnt,
                "per_1000_words": per_1000,
            }
        )

    # 1. Xuất bang_so_ma_loi.md
    summary_lines: list[str] = [
        "# Bảng số mã lỗi kiểm văn (GĐ5 5.1)",
        "",
        f"- Số chương đã quét: {chapter_count}",
        f"- Tổng số từ: {total_words}",
        f"- Tổng số lần bắt mức chặn (block): {total_block} ({corpus_block_rate}/1.000 từ toàn tập; trung bình theo chương {mean_block_rate}/1.000 từ)",
        f"- Tổng số lần bắt mức quan sát (observe): {total_observe} ({corpus_observe_rate}/1.000 từ toàn tập; trung bình theo chương {mean_observe_rate}/1.000 từ)",
        f"- Số mã lỗi có phát hiện: {len(sorted_codes)}",
        "",
        "| Mã lỗi | Số lần bắt | Số chương có lỗi | Trên 1.000 chữ |",
        "| --- | ---: | ---: | ---: |",
    ]
    for item in rows_summary:
        summary_lines.append(
            f"| `{item['error_code']}` | {item['hit_count']} | "
            f"{item['chapter_count']} | {item['per_1000_words']:.4f} |"
        )
    summary_lines.append("")

    summary_path = output_root / "bang_so_ma_loi.md"
    summary_path.write_text(
        unicodedata.normalize("NFC", "\n".join(summary_lines)),
        encoding="utf-8",
    )

    # 2. Xuất cau_bi_bat_theo_ma.md
    excerpt_lines: list[str] = [
        "# Các câu/cụm bị bắt theo mã lỗi (GĐ5 5.1)",
        "",
        f"Tổng số chương: {chapter_count} · Tổng số từ: {total_words}",
        "",
    ]
    for code in sorted_codes:
        items = excerpts_by_code[code]
        excerpt_lines.append(
            f"## {code} ({len(items)} lần, {len(chapter_hits[code])} chương)"
        )
        excerpt_lines.append("")
        for rel_str, line_no, err_code, rule_id, exc in items:
            excerpt_lines.append(
                f"- `{rel_str}` (dòng {line_no}) | `{err_code}` | `{rule_id}` | «{exc}»"
            )
        excerpt_lines.append("")

    excerpts_path = output_root / "cau_bi_bat_theo_ma.md"
    excerpts_path.write_text(
        unicodedata.normalize("NFC", "\n".join(excerpt_lines)),
        encoding="utf-8",
    )

    return {
        "chapter_count": chapter_count,
        "total_words": total_words,
        "total_block": total_block,
        "total_observe": total_observe,
        "mean_block_per_1000": mean_block_rate,
        "mean_observe_per_1000": mean_observe_rate,
        "corpus_block_per_1000": corpus_block_rate,
        "corpus_observe_per_1000": corpus_observe_rate,
        "codes": rows_summary,
        "summary_path": str(summary_path),
        "excerpts_path": str(excerpts_path),
    }


def _main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Đo bộ luật kiểm văn trên thư mục chương mẫu."
    )
    parser.add_argument("corpus_dir", help="Thư mục gốc chứa các chương cần đo")
    parser.add_argument(
        "--out",
        required=True,
        dest="out_dir",
        help="Thư mục xuất bang_so_ma_loi.md và cau_bi_bat_theo_ma.md",
    )
    parser.add_argument(
        "--scenario_profiles",
        default=None,
        dest="scenario_profiles_path",
        help="File TOML ánh xạ tên tình huống sang setting_profile",
    )
    args = parser.parse_args()

    result = measure_style_rules(
        args.corpus_dir,
        args.out_dir,
        scenario_profiles_path=args.scenario_profiles_path,
    )
    print(
        f"Đã quét {result['chapter_count']} chương ({result['total_words']} từ) · "
        f"block={result['total_block']} ({result['corpus_block_per_1000']}/1.000 từ) · "
        f"observe={result['total_observe']} ({result['corpus_observe_per_1000']}/1.000 từ)"
    )


if __name__ == "__main__":
    _main()
