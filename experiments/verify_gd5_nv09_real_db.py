"""Kiểm ca 14 (GD5-NV09): chạy các bước không gọi AI trên bản sao tạm của DB thật."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import tempfile
from typing import Any

from app.pipeline import (
    detect_ledger_regressions,
    find_previous_written_chapter_needing_resave,
)
from app.storage import create_chapter, list_books, list_chapters, open_database
from app.world import find_duplicate_open_foreshadows, list_book_proposals

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATHS: tuple[Path, ...] = (
    _REPO_ROOT / "experiments" / "seed_private" / "diem_dung_7.db",
    _REPO_ROOT / "experiments" / "seed_private" / "diem_dung_5.db",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_real_databases(db_paths: tuple[Path, ...] | list[Path] | None = None) -> dict[str, Any]:
    """Chép tạm các DB mẫu, nâng cấp lên bản mới nhất và chạy L5, L7, L9b, L9c không gọi AI."""
    targets = [Path(p) for p in (db_paths if db_paths is not None else _DEFAULT_DB_PATHS)]
    hashes_before = {p.name: _sha256_file(p) for p in targets}
    reports: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="gd5_nv09_ca14_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for src_path in targets:
            copy_path = tmp_root / src_path.name
            shutil.copy2(src_path, copy_path)
            conn = open_database(copy_path)
            try:
                user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
                if fk_errors:
                    raise RuntimeError(
                        f"{src_path.name}: PRAGMA foreign_key_check có {len(fk_errors)} lỗi."
                    )

                books_out: list[dict[str, Any]] = []
                for book in list_books(conn, include_deleted=False):
                    book_id = int(book["id"])
                    chapters = list_chapters(conn, book_id, include_deleted=False)
                    unwritten = [
                        ch
                        for ch in chapters
                        if ch.get("current_chapter_version_id") is None
                    ]
                    if unwritten:
                        target_ch_id = int(unwritten[0]["id"])
                    else:
                        next_num = (
                            max((int(ch["number"]) for ch in chapters), default=0) + 1
                        )
                        probe_ch = create_chapter(
                            conn, book_id, f"Chương kiểm L5 #{next_num}", number=next_num
                        )
                        target_ch_id = int(probe_ch["id"])

                    l5_resave = find_previous_written_chapter_needing_resave(
                        conn, target_ch_id
                    )
                    regressions = detect_ledger_regressions(
                        conn, book_id, write_findings=False
                    )
                    dup_debts = find_duplicate_open_foreshadows(conn, book_id)
                    visible_props = list_book_proposals(
                        conn, book_id, pending_only=True, include_superseded=False
                    )
                    all_pending_props = list_book_proposals(
                        conn, book_id, pending_only=True, include_superseded=True
                    )
                    superseded_count = sum(
                        1 for item in all_pending_props if item.get("superseded")
                    )

                    books_out.append(
                        {
                            "book_id": book_id,
                            "title": book["title"],
                            "chapter_count": len(chapters),
                            "l5_needs_resave_chapter_number": (
                                int(l5_resave["number"])
                                if l5_resave is not None
                                else None
                            ),
                            "l7_regressions": len(regressions),
                            "l7_by_code": {
                                code: sum(
                                    1
                                    for r in regressions
                                    if r.get("rule_id") == code
                                )
                                for code in (
                                    "REG_KNOWLEDGE_DOWNGRADE",
                                    "REG_DEBT_LIFECYCLE",
                                    "REG_LOST_ITEM_REUSED",
                                    "REG_ITEM_TRANSFER_UNCLOSED",
                                )
                            },
                            "l9b_duplicate_debts": len(dup_debts),
                            "l9c_visible_pending_proposals": len(visible_props),
                            "l9c_superseded_pending_proposals": superseded_count,
                        }
                    )

                reports.append(
                    {
                        "database": src_path.name,
                        "user_version": user_version,
                        "foreign_key_errors": len(fk_errors),
                        "books": books_out,
                    }
                )
            finally:
                conn.close()

    hashes_after = {p.name: _sha256_file(p) for p in targets}
    if hashes_before != hashes_after:
        raise RuntimeError("Mã băm DB gốc thay đổi sau khi chạy kiểm tra!")

    return {
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "reports": reports,
    }


if __name__ == "__main__":
    result = verify_real_databases()
    print("=== CA 14: KIỂM TRA TRÊN BẢN SAO DB THẬT ===")
    for name, digest in result["hashes_before"].items():
        print(f"SHA-256 trước {name}: {digest}")
    for rep in result["reports"]:
        print(
            f"- {rep['database']}: user_version={rep['user_version']}, "
            f"fk_errors={rep['foreign_key_errors']}"
        )
        for b in rep["books"]:
            print(
                f"  + Sách #{b['book_id']} ({b['title']}), {b['chapter_count']} chương: "
                f"L5={b['l5_needs_resave_chapter_number']}, "
                f"L7={b['l7_regressions']} {b['l7_by_code']}, "
                f"L9b={b['l9b_duplicate_debts']}, "
                f"L9c={b['l9c_visible_pending_proposals']} hiện / {b['l9c_superseded_pending_proposals']} ẩn cũ"
            )
    for name, digest in result["hashes_after"].items():
        print(f"SHA-256 sau   {name}: {digest}")
