"""Giao diện dòng lệnh cho module kiểm tra văn phong."""

import argparse
import json
from pathlib import Path
import sys

from app.style_check.checker import RuleError, check_text
from app.world.setting_profile import VALID_STORY_ELEMENTS, VALID_WORLD_RULE_MODES


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description="Kiểm tra văn phong tiếng Việt cho một file văn bản."
    )
    parser.add_argument("file_path", help="Đường dẫn file văn bản cần kiểm tra")
    parser.add_argument(
        "--world_rule_mode",
        default=None,
        help="Chế độ quy luật thế giới (mundane_realistic, cultivation_qi_alchemy, ...)",
    )
    parser.add_argument(
        "--story_elements",
        nargs="+",
        default=None,
        help="Điều đặc biệt của truyện, ghi được nhiều (transmigration, system, ...)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Xuất kết quả dưới định dạng JSON",
    )

    args = parser.parse_args()

    setting_profile = None
    if args.world_rule_mode is not None:
        if args.world_rule_mode not in VALID_WORLD_RULE_MODES:
            valid_list = ", ".join(sorted(VALID_WORLD_RULE_MODES))
            sys.stderr.write(
                f"Lỗi: world_rule_mode '{args.world_rule_mode}' không hợp lệ. "
                f"Các giá trị hợp lệ: {valid_list}\n"
            )
            sys.exit(2)
        setting_profile = {"world_rule_mode": args.world_rule_mode}
    if args.story_elements is not None:
        for value in args.story_elements:
            if value not in VALID_STORY_ELEMENTS:
                sys.stderr.write(
                    f"Lỗi: story_elements '{value}' không hợp lệ. "
                    f"Các giá trị hợp lệ: {', '.join(VALID_STORY_ELEMENTS)}\n"
                )
                sys.exit(2)
        setting_profile = {**(setting_profile or {}), "story_elements": args.story_elements}

    target_path = Path(args.file_path)
    if not target_path.exists() or not target_path.is_file():
        sys.stderr.write(f"Lỗi: Không tìm thấy file '{args.file_path}'.\n")
        sys.exit(1)

    try:
        content = target_path.read_text(encoding="utf-8")
    except Exception as exc:
        sys.stderr.write(f"Lỗi đọc file '{args.file_path}': {exc}\n")
        sys.exit(1)

    try:
        report = check_text(content, setting_profile=setting_profile)
    except RuleError as exc:
        sys.stderr.write(f"Lỗi luật kiểm văn: {exc}\n")
        sys.exit(1)

    if args.json_output:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        block_count = sum(1 for f in report.findings if f.severity == "block")
        observe_count = sum(1 for f in report.findings if f.severity == "observe")

        print(f"Số từ: {report.words}")
        print(f"Chặn (block): {block_count} — {report.block_per_1000}/1.000 từ")
        print(f"Quan sát (observe): {observe_count} — {report.observe_per_1000}/1.000 từ")
        print("--- Phát hiện ---")
        for f in report.findings:
            code_tag = f" [{f.error_code}]" if f.error_code else ""
            print(f"dòng {f.line} · {f.rule_id}{code_tag} · {f.severity} · «{f.excerpt}» · {f.advice}")

    sys.exit(0)


if __name__ == "__main__":
    main()
