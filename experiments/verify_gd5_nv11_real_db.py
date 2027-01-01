"""Kiểm ca 9 (GD5-NV11): chạy check_refine_gates thật trên bản sao tạm của dd5_lan2.db."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import Any

from app.pipeline import check_refine_gates, split_refine_output
from app.repetition_check.checker import collect_book_story_name_terms
from app.storage import get_chapter, open_database
from app.style_check import check_text
from app.world.chapter_context import get_chapter_context
from app.world.setting_profile import get_setting_profile

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATH = _REPO_ROOT / "experiments" / "seed_private" / "dd5_lan2.db"

_TARGET_CASES: tuple[tuple[int, int, int, tuple[int, ...]], ...] = (
    # (chapter_number, chapter_id, draft_step_id, attempt_step_ids)
    (23, 27, 127, (128, 129)),
    (24, 28, 134, (135, 136)),
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_step_text(conn: sqlite3.Connection, step_id: int) -> str:
    row = conn.execute(
        "SELECT output_text FROM writing_step WHERE id = ?",
        (step_id,),
    ).fetchone()
    if row is None:
        raise LookupError(f"Không tìm thấy writing_step id={step_id}.")
    return str(row["output_text"] or "")


def verify_dd5_lan2_db(db_path: Path | None = None) -> dict[str, Any]:
    target = Path(db_path) if db_path is not None else _DEFAULT_DB_PATH
    hash_before = _sha256_file(target)

    chapters_out: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="gd5_nv11_ca9_") as tmp_dir:
        copy_path = Path(tmp_dir) / target.name
        shutil.copy2(target, copy_path)
        conn = open_database(copy_path)
        try:
            user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            for chapter_num, chapter_id, draft_step_id, attempt_step_ids in _TARGET_CASES:
                chapter = get_chapter(conn, chapter_id)
                if chapter is None:
                    raise LookupError(f"Không tìm thấy chương id={chapter_id}.")
                book_id = int(chapter["book_id"])
                draft_text = _load_step_text(conn, draft_step_id)
                story_terms = collect_book_story_name_terms(conn, book_id)
                profile = get_setting_profile(conn, book_id)
                ctx = get_chapter_context(conn, chapter_id)
                story_layer = str(ctx.get("story_layer") or "main")
                draft_report = check_text(
                    draft_text,
                    setting_profile=profile,
                    story_layer=story_layer,
                    story_terms=story_terms,
                )
                nhip_005_count = sum(
                    1 for f in draft_report.findings if f.error_code == "NHIP-005"
                )

                attempts_out: list[dict[str, Any]] = []
                for idx, step_id in enumerate(attempt_step_ids, start=1):
                    raw_attempt = _load_step_text(conn, step_id)
                    refined_text, _ = split_refine_output(raw_attempt)
                    gate_res = check_refine_gates(
                        conn,
                        chapter_id,
                        draft_text,
                        refined_text,
                    )
                    c4 = gate_res["gates"]["C4"]
                    err_by_code = {e["code"]: e["message"] for e in gate_res["errors"]}
                    attempts_out.append(
                        {
                            "attempt": idx,
                            "step_id": step_id,
                            "passed": bool(gate_res["passed"]),
                            "errors": list(gate_res["errors"]),
                            "gates": {
                                "C1": {
                                    "passed": bool(gate_res["gates"]["C1"]["passed"]),
                                    "reason": err_by_code.get("RF1", ""),
                                    "word_ratio": gate_res["gates"]["C1"]["word_ratio"],
                                    "paragraph_ratio": gate_res["gates"]["C1"]["paragraph_ratio"],
                                },
                                "C2": {
                                    "passed": bool(gate_res["gates"]["C2"]["passed"]),
                                    "reason": err_by_code.get("RF2", ""),
                                },
                                "C3": {
                                    "passed": bool(gate_res["gates"]["C3"]["passed"]),
                                    "reason": err_by_code.get("RF3", ""),
                                },
                                "C4": {
                                    "passed": bool(c4["passed"]),
                                    "reason": err_by_code.get("RF4", ""),
                                    "draft_block": int(c4["draft_block"]),
                                    "draft_observe": int(c4["draft_observe"]),
                                    "draft_total": int(c4["draft_block"]) + int(c4["draft_observe"]),
                                    "new_block": int(c4["new_block"]),
                                    "new_observe": int(c4["new_observe"]),
                                    "new_total": int(c4["new_block"]) + int(c4["new_observe"]),
                                },
                            },
                        }
                    )

                chapters_out.append(
                    {
                        "chapter_number": chapter_num,
                        "chapter_id": chapter_id,
                        "draft_step_id": draft_step_id,
                        "nhip_005_count": nhip_005_count,
                        "attempts": attempts_out,
                    }
                )
        finally:
            conn.close()

    hash_after = _sha256_file(target)
    if hash_before != hash_after:
        raise RuntimeError("Mã băm SHA-256 của dd5_lan2.db bị đổi sau khi kiểm tra!")

    return {
        "db_name": target.name,
        "user_version": user_version,
        "hash_before": hash_before,
        "hash_after": hash_after,
        "chapters": chapters_out,
    }


def main() -> None:
    report = verify_dd5_lan2_db()
    print("=== GD5-NV11 Ca 9 — Kiểm check_refine_gates thật trên dd5_lan2.db ===")
    print(f"user_version sau nâng cấp: {report['user_version']}")
    print(f"SHA-256 trước: {report['hash_before']}")
    print(f"SHA-256 sau:   {report['hash_after']}")

    for ch in report["chapters"]:
        print(
            f"\n--- Chương {ch['chapter_number']} (id={ch['chapter_id']}, "
            f"draft step={ch['draft_step_id']}) | NHIP-005 bản nháp: {ch['nhip_005_count']} ---"
        )
        for att in ch["attempts"]:
            c4 = att["gates"]["C4"]
            print(
                f"  Lần thử {att['attempt']} (step={att['step_id']}): "
                f"{'ĐẠT' if att['passed'] else 'TRƯỢT'} | "
                f"C4 nháp={c4['draft_total']} ({c4['draft_block']}B+{c4['draft_observe']}O) -> "
                f"sửa={c4['new_total']} ({c4['new_block']}B+{c4['new_observe']}O)"
            )
            for gate_name in ("C1", "C2", "C3", "C4"):
                g = att["gates"][gate_name]
                status = "ĐẠT" if g["passed"] else f"TRƯỢT ({g['reason']})"
                print(f"    {gate_name}: {status}")


if __name__ == "__main__":
    main()
