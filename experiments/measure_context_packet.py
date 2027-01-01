"""Đo cỡ từng khối, trạng thái chọn/bỏ mọi vai và chi tiết đường g trên bản sao tạm của một DB."""

from __future__ import annotations

import argparse
from pathlib import Path
import random
import shutil
import tempfile
from typing import Any

from app.context_pack import DEFAULT_CONTEXT_BUDGET_CHARS, build_context_pack
from app.pipeline.brief import build_brief_packet
from app.pipeline.card_suggest import build_card_suggest_packet
from app.pipeline.consolidate import build_consolidate_packet
from app.pipeline.draft import build_draft_packet
from app.pipeline.outline import get_chapter_plan
from app.pipeline.plan_unit import build_plan_unit_packet
from app.pipeline.refine import (
    _build_findings_block_and_marks,
    _extract_matched_span,
    _extract_sentence_for_offset,
    _fix_hint_for_finding,
    _group_meta_for_finding,
    _load_or_scan_draft_findings,
    build_refine_packet,
)
from app.pipeline.role_prompt import build_role_prompt, load_prompt_file
from app.pipeline.summarize import build_summarize_packet
from app.pipeline.update_state import build_update_state_packet
from app.preset import get_effective_preset
from app.repetition_check.checker import (
    _collect_book_story_ledger_texts,
    _find_story_ledger_match,
    get_overused_items,
)
from app.storage import get_chapter, get_chapter_version, open_database
from app.style_check import check_text, normalize_text
from app.style_check.checker import _build_part_slices
from app.world import get_chapter_context, get_setting_profile, list_characters, list_plot_units
import unicodedata


def _summarize_packet(packet_log: dict[str, Any], total_chars: int) -> dict[str, Any]:
    blocks = list(packet_log.get("blocks") or [])
    dropped_or_trimmed = sum(
        1 for b in blocks if b.get("status") in ("dropped", "trimmed")
    )
    return {
        "role": packet_log.get("role"),
        "total_chars": total_chars,
        "system_chars": packet_log.get("system_chars", 0),
        "user_chars": packet_log.get("user_chars", 0),
        "total_sent_chars": packet_log.get("total_sent_chars", 0),
        "reference_count": packet_log.get("reference_count", 0),
        "trimmed_or_dropped_blocks": dropped_or_trimmed,
        "blocks": blocks,
        "brief_candidates_stats": packet_log.get("brief_candidates_stats"),
    }


def _measure_refine_diagnostics(
    conn: Any,
    book_id: int,
    target_cid: int,
    preset: dict[str, Any],
) -> dict[str, Any]:
    chapter = get_chapter(conn, target_cid)
    cur_cv_id = chapter.get("current_chapter_version_id") if chapter else None
    cur_ver = get_chapter_version(conn, int(cur_cv_id)) if cur_cv_id is not None else None
    draft_content = str(cur_ver.get("content") or "") if cur_ver is not None else ""

    findings = (
        _load_or_scan_draft_findings(conn, chapter, int(cur_cv_id), draft_content)
        if chapter is not None and cur_cv_id is not None and draft_content.strip()
        else []
    )
    nfc = unicodedata.normalize("NFC", draft_content)
    slices = _build_part_slices(nfc, normalize_text(draft_content)) if draft_content else []

    # Dựng khuôn đánh dấu kiểu cũ để đối chiếu cỡ chữ và kiểm không mất cặp (luật, câu)
    old_lines = ["## Chỗ máy đã đánh dấu"]
    seen_old: set[str] = set()
    old_pairs: set[tuple[str, str]] = set()
    for item in sorted(
        enumerate(findings),
        key=lambda p: (
            int(p[1]["start_offset"]) if p[1].get("start_offset") is not None else 10**9,
            int(p[1]["end_offset"]) if p[1].get("end_offset") is not None else 10**9,
            p[0],
        ),
    ):
        f = item[1]
        g_key, _, _ = _group_meta_for_finding(f)
        sentence = _extract_sentence_for_offset(
            nfc, slices, f.get("start_offset"), f.get("end_offset"), str(f.get("excerpt") or "")
        )
        old_pairs.add((g_key, sentence))
        matched_span = _extract_matched_span(nfc, f.get("start_offset"), f.get("end_offset"))
        problem = unicodedata.normalize("NFC", str(f.get("advice") or "")).strip() or "Lỗi cần xem lại"
        fix_hint = _fix_hint_for_finding(f)
        prefix = "[ưu tiên sửa] " if str(f.get("severity")) == "block" else ""
        detail = f"«{matched_span}»: {problem}" if matched_span else problem
        line = f'- {prefix}"{sentence}" → {detail} → {fix_hint}'
        if line not in seen_old:
            seen_old.add(line)
            old_lines.append(line)
    old_block = "\n".join(old_lines) if len(old_lines) > 1 else ""

    new_chapter_block, _ = _build_findings_block_and_marks(
        draft_content, findings, patch_mode=False
    )
    new_patch_block, marked_items = _build_findings_block_and_marks(
        draft_content, findings, patch_mode=True
    )

    new_pairs = {
        (_group_meta_for_finding(f)[0], _extract_sentence_for_offset(nfc, slices, f.get("start_offset"), f.get("end_offset"), str(f.get("excerpt") or "")))
        for f in findings
    }
    group_count = sum(1 for ln in new_chapter_block.splitlines() if ln.startswith("- "))
    sentence_count = sum(1 for ln in new_chapter_block.splitlines() if ln.startswith("  - "))

    overused_before = get_overused_items(conn, target_cid, filter_story_terms=False)
    overused_after = get_overused_items(conn, target_cid, filter_story_terms=True)
    after_phrases = {unicodedata.normalize("NFC", str(it.get("phrase") or "")) for it in overused_after}
    ledger_texts = _collect_book_story_ledger_texts(conn, book_id)
    dropped_overused: list[dict[str, Any]] = []
    for item in overused_before:
        phrase_nfc = unicodedata.normalize("NFC", str(item.get("phrase") or ""))
        if phrase_nfc in after_phrases:
            continue
        matched = _find_story_ledger_match(phrase_nfc, ledger_texts)
        dropped_overused.append(
            {
                "phrase": phrase_nfc,
                "count": int(item.get("count") or 0),
                "chapter_count": int(item.get("chapter_count") or 0),
                "matched_source": matched[0] if matched else None,
                "matched_text": matched[1] if matched else None,
            }
        )

    profile = get_setting_profile(conn, book_id)
    target_words = int(preset.get("chapter_length_words", 3000))
    hong_counts: dict[str, int] = {f"HONG-00{i}": 0 for i in range(1, 7)}
    chap_rows = conn.execute(
        "SELECT c.id, cv.content FROM chapter c "
        "JOIN chapter_version cv ON cv.id = c.current_chapter_version_id "
        "WHERE c.book_id = ? AND c.deleted = 0 ORDER BY c.number ASC, c.id ASC",
        (book_id,),
    ).fetchall()
    for ch_row in chap_rows:
        ctx = get_chapter_context(conn, int(ch_row["id"]))
        rep = check_text(
            str(ch_row["content"] or ""),
            setting_profile=profile,
            story_layer=str(ctx.get("story_layer") or "main"),
            target_words=target_words,
        )
        for fd in rep.findings:
            code = str(fd.error_code or "")
            if code in hong_counts:
                hong_counts[code] += 1

    return {
        "old_findings_block_chars": len(old_block),
        "new_chapter_findings_block_chars": len(new_chapter_block),
        "new_patch_findings_block_chars": len(new_patch_block),
        "rule_group_count": group_count,
        "marked_sentence_count": sentence_count,
        "patch_mark_count": len(marked_items),
        "missing_rule_sentence_pairs": len(old_pairs - new_pairs),
        "overused_before": overused_before,
        "overused_after": overused_after,
        "overused_dropped": dropped_overused,
        "scanned_chapters_count": len(chap_rows),
        "hong_counts_across_book": hong_counts,
    }


def measure_context_packet(
    database_path: str | Path,
    chapter_id: int | None = None,
    chapter_number: int | None = None,
) -> dict[str, Any]:
    """Chép DB sang thư mục tạm rồi đo toàn bộ gói ngữ cảnh cho một chương mà không gọi AI."""
    src_path = Path(database_path).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy file DB: {src_path}")

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_db = Path(tmp_dir) / src_path.name
        shutil.copy2(src_path, tmp_db)

        conn = open_database(tmp_db)
        try:
            if chapter_id is not None:
                chap_row = conn.execute(
                    "SELECT id, book_id, number FROM chapter WHERE id = ? AND deleted = 0",
                    (int(chapter_id),),
                ).fetchone()
            elif chapter_number is not None:
                chap_row = conn.execute(
                    "SELECT id, book_id, number FROM chapter WHERE number = ? AND deleted = 0 ORDER BY id ASC LIMIT 1",
                    (int(chapter_number),),
                ).fetchone()
            else:
                raise ValueError("Cần truyền chapter_id hoặc chapter_number.")

            if chap_row is None:
                raise LookupError("Không tìm thấy chương cần đo trong DB.")

            target_cid = int(chap_row["id"])
            book_id = int(chap_row["book_id"])
            target_cnum = int(chap_row["number"])
            preset = get_effective_preset(conn, book_id)

            roles_report: dict[str, Any] = {}
            plan = get_chapter_plan(conn, target_cid)
            outline_obj = plan["outline_json"] if plan and isinstance(plan.get("outline_json"), dict) else None

            # 1. outline (chỉ đọc qua build_context_pack)
            try:
                prompt_text, _ = load_prompt_file("outline.md")
                header = build_role_prompt("outline", [prompt_text], preset)
                total_budget = int(
                    (preset.get("context_budget_chars") or {}).get(
                        "outline", DEFAULT_CONTEXT_BUDGET_CHARS["outline"]
                    )
                )
                pack = build_context_pack(
                    conn,
                    target_cid,
                    "outline",
                    budget_chars=max(1, total_budget - len(header) - 2),
                )
                outline_prompt = build_role_prompt("outline", [prompt_text, pack["text"]], preset)
                outline_log = {
                    "role": "outline",
                    "system_chars": 0,
                    "user_chars": len(outline_prompt),
                    "total_sent_chars": len(outline_prompt),
                    "reference_count": 0,
                    "blocks": [
                        {
                            "group": "outline_header",
                            "label": "Lời dặn vai",
                            "stability": "book",
                            "chars": len(header),
                            "status": "sent",
                            "reason": None,
                        },
                        {
                            "group": "outline_section",
                            "label": "Gói ngữ cảnh dàn ý",
                            "stability": "chapter",
                            "chars": len(pack["text"]),
                            "status": "trimmed"
                            if any(s.get("truncated") for s in pack.get("sections") or [])
                            else "sent",
                            "reason": None,
                        },
                    ],
                }
                roles_report["outline"] = _summarize_packet(outline_log, len(outline_prompt))
            except Exception as exc:
                roles_report["outline"] = {"skipped_reason": str(exc)}

            # 2. brief
            if outline_obj is not None:
                try:
                    pkt = build_brief_packet(conn, target_cid, preset)
                    roles_report["brief"] = _summarize_packet(pkt.packet_log, len(pkt.text))
                except Exception as exc:
                    roles_report["brief"] = {"skipped_reason": str(exc)}
            else:
                roles_report["brief"] = {"skipped_reason": "chưa có dàn ý đã duyệt"}

            # 3. draft
            if outline_obj is not None:
                try:
                    pkt = build_draft_packet(conn, target_cid, outline_obj, preset)
                    roles_report["draft"] = _summarize_packet(pkt.packet_log, len(pkt.text))
                except Exception as exc:
                    roles_report["draft"] = {"skipped_reason": str(exc)}
            else:
                roles_report["draft"] = {"skipped_reason": "chưa có dàn ý đã duyệt"}

            # 4. refine (cả hai chế độ chapter và patch)
            try:
                pkt = build_refine_packet(conn, target_cid, preset, rng=random.Random(1))
                roles_report["refine"] = _summarize_packet(pkt.packet_log, len(pkt.text))
            except Exception as exc:
                roles_report["refine"] = {"skipped_reason": str(exc)}

            try:
                patch_preset = {**preset, "refine_unit": "patch"}
                pkt_patch = build_refine_packet(
                    conn, target_cid, patch_preset, rng=random.Random(1)
                )
                roles_report["refine_patch"] = _summarize_packet(
                    pkt_patch.packet_log, len(pkt_patch.text)
                )
            except Exception as exc:
                roles_report["refine_patch"] = {"skipped_reason": str(exc)}

            # 5. summarize
            try:
                pkt = build_summarize_packet(conn, target_cid, preset)
                roles_report["summarize"] = _summarize_packet(pkt.packet_log, len(pkt.text))
            except Exception as exc:
                roles_report["summarize"] = {"skipped_reason": str(exc)}

            # 6. update_state
            try:
                pkt = build_update_state_packet(conn, target_cid, preset)
                roles_report["update_state"] = _summarize_packet(pkt.packet_log, len(pkt.text))
            except Exception as exc:
                roles_report["update_state"] = {"skipped_reason": str(exc)}

            # 7. card_suggest
            chars = [
                c
                for c in list_characters(conn, book_id, include_deleted=False)
                if c.get("tier") in ("main", "support")
            ]
            if chars:
                try:
                    pkt = build_card_suggest_packet(conn, int(chars[0]["id"]), preset=preset)
                    roles_report["card_suggest"] = _summarize_packet(pkt.packet_log, len(pkt.text))
                except Exception as exc:
                    roles_report["card_suggest"] = {"skipped_reason": str(exc)}
            else:
                roles_report["card_suggest"] = {"skipped_reason": "chưa có nhân vật chính/phụ"}

            # 8. plan_unit
            units = list_plot_units(conn, book_id)
            open_unit = next((u for u in units if u.get("status") != "closed"), None)
            if open_unit is not None:
                try:
                    pkt = build_plan_unit_packet(conn, int(open_unit["id"]), preset)
                    roles_report["plan_unit"] = _summarize_packet(pkt.packet_log, len(pkt.text))
                except Exception as exc:
                    roles_report["plan_unit"] = {"skipped_reason": str(exc)}
            else:
                roles_report["plan_unit"] = {"skipped_reason": "không còn hồi/arc mở"}

            # 9. consolidate
            closed_unit = next((u for u in units if u.get("status") == "closed"), None)
            if closed_unit is not None:
                try:
                    pkt = build_consolidate_packet(conn, int(closed_unit["id"]), preset)
                    roles_report["consolidate"] = _summarize_packet(pkt.packet_log, len(pkt.text))
                except Exception as exc:
                    roles_report["consolidate"] = {"skipped_reason": str(exc)}
            else:
                roles_report["consolidate"] = {"skipped_reason": "chưa có hồi/arc đã đóng"}

            refine_diagnostics = _measure_refine_diagnostics(conn, book_id, target_cid, preset)

            return {
                "book_id": book_id,
                "chapter_id": target_cid,
                "chapter_number": target_cnum,
                "recall_min_match_score": float(preset.get("recall_min_match_score", 0.20)),
                "recall_chapter_decay": float(preset.get("recall_chapter_decay", 0.02)),
                "roles": roles_report,
                "refine_diagnostics": refine_diagnostics,
            }
        finally:
            conn.close()


def _format_report(report: dict[str, Any]) -> str:
    lines: list[str] = [
        f"Sách id={report['book_id']} · Chương {report['chapter_number']} (id={report['chapter_id']})",
        f"recall_min_match_score={report['recall_min_match_score']}, recall_chapter_decay={report['recall_chapter_decay']}",
        "",
    ]
    for role_name, info in (report.get("roles") or {}).items():
        if "skipped_reason" in info:
            lines.append(f"[{role_name}] BỎ QUA: {info['skipped_reason']}")
            continue
        lines.append(
            f"[{role_name}] tổng={info['total_chars']:,} (system={info['system_chars']:,}, "
            f"user={info['user_chars']:,}), bớt/bỏ={info['trimmed_or_dropped_blocks']}, "
            f"tham_chiếu={info['reference_count']}"
        )
        for blk in info.get("blocks") or []:
            reason_str = f" — {blk['reason']}" if blk.get("reason") else ""
            lines.append(
                f"  - {blk['group']:30s} | {blk['stability']:7s} | {blk['chars']:7,d} | "
                f"{blk['status']}{reason_str}"
            )
        stats = info.get("brief_candidates_stats")
        if isinstance(stats, dict):
            lines.append(
                f"  -> brief_candidates_stats: before={stats.get('paths_before')}, "
                f"after={stats.get('paths_after')}, "
                f"low_match_dropped={stats.get('recall_low_match_dropped')}, "
                f"dup_dropped={stats.get('recall_duplicate_dropped')}"
            )
            for qd in stats.get("recall_query_details") or []:
                lines.append(f"  -> Đường g Q{qd['query_index']} ({len(qd['items'])} mục kiểm tra):")
                for it in qd["items"]:
                    state_txt = "GIỮ" if it["kept"] else f"BỎ ({it['drop_reason']})"
                    pin_txt = " [PIN]" if it["pinned"] else ""
                    lines.append(
                        f"     {it['uid']:8s} ch={str(it['chapter_number']):4s}{pin_txt:6s} "
                        f"match={it['match_score']:.4f} rank={it['rank_score']:.4f} -> {state_txt}"
                    )
        lines.append("")

    diag = report.get("refine_diagnostics")
    if isinstance(diag, dict):
        lines.append("[refine_diagnostics]")
        lines.append(
            f"  khoi_danh_dau_cu={diag['old_findings_block_chars']:,} | "
            f"moi_ca_chuong={diag['new_chapter_findings_block_chars']:,} | "
            f"moi_va={diag['new_patch_findings_block_chars']:,} | "
            f"nhom_luat={diag['rule_group_count']} | "
            f"so_cau={diag['marked_sentence_count']} | "
            f"thieu_cap={diag['missing_rule_sentence_pairs']}"
        )
        lines.append(
            f"  da_dung_nhieu truoc={len(diag['overused_before'])}, sau={len(diag['overused_after'])}:"
        )
        for it in diag["overused_before"]:
            lines.append(
                f"    [truoc] {it['phrase']} ({it['kind']}, {it['count']} lan/{it['chapter_count']} ch)"
            )
        for it in diag["overused_after"]:
            lines.append(
                f"    [sau]   {it['phrase']} ({it['kind']}, {it['count']} lan/{it['chapter_count']} ch)"
            )
        for d_it in diag["overused_dropped"]:
            lines.append(
                f"    [bi_bo] {d_it['phrase']} <- khop [{d_it['matched_source']}] \"{d_it['matched_text']}\""
            )
        hong_str = ", ".join(
            f"{k}={v}" for k, v in sorted((diag.get("hong_counts_across_book") or {}).items())
        )
        lines.append(f"  HONG-* tren {diag['scanned_chapters_count']} chuong: {hong_str}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Đo gói ngữ cảnh cho từng vai từ bản sao tạm của DB.")
    parser.add_argument(
        "--database",
        default="experiments/seed_private/diem_dung_5.db",
        help="Đường dẫn tới file DB (sẽ tự chép sang thư mục tạm, không mở DB gốc để ghi).",
    )
    parser.add_argument("--chapter_id", type=int, default=None, help="ID chương cần đo.")
    parser.add_argument("--chapter_number", type=int, default=None, help="Số chương cần đo.")
    args = parser.parse_args(argv)
    if args.chapter_id is None and args.chapter_number is None:
        args.chapter_number = 21

    report = measure_context_packet(
        args.database,
        chapter_id=args.chapter_id,
        chapter_number=args.chapter_number,
    )
    print(_format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
