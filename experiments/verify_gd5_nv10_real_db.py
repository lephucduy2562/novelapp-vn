"""Kiểm ca 13 (GD5-NV10): chạy kiểm B2, C4, C2, B7 không gọi AI trên bản sao tạm của hai DB thử."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from typing import Any

from app.repetition_check.checker import (
    _collect_book_story_ledger_texts,
    _find_story_ledger_match,
    collect_chapter_story_terms,
    get_overused_items,
)
from app.storage import open_database
from app.style_check.checker import check_text
from app.style_check.foreign_script import scan_foreign_script
from app.world.chapter_context import get_chapter_context
from app.world.name_match import scan_new_character_name
from app.world.setting_profile import get_setting_profile

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DB_PATHS: tuple[Path, ...] = (
    _REPO_ROOT / "experiments" / "seed_private" / "diem_dung_7.db",
    _REPO_ROOT / "experiments" / "seed_private" / "diem_dung_5.db",
)

_ENUM_ERROR_HINTS: tuple[str, ...] = (
    "attr_key",
    "kind",
    "status",
    "mode",
    "when",
    "horizon",
    "action",
    "op",
    "via",
    "how",
    "certainty",
    "time_of_day",
    "progress",
    "category",
    "presence",
    "stance",
    "anchor",
    "không hợp lệ",
)
_QUOTED_VAL_RE = re.compile(r"['\"]([^'\"]+)['\"]")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect_gate_enum_errors(conn: sqlite3.Connection) -> tuple[Counter[tuple[str, str, str]], Counter[tuple[str, str, str]]]:
    all_errors: Counter[tuple[str, str, str]] = Counter()
    enum_errors: Counter[tuple[str, str, str]] = Counter()
    rows = conn.execute(
        "SELECT role, gate_results_json FROM writing_step WHERE gate_results_json IS NOT NULL"
    ).fetchall()
    for row in rows:
        role = str(row["role"] or "")
        try:
            gr = json.loads(row["gate_results_json"])
        except Exception:
            continue
        entries = gr if isinstance(gr, list) else []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for err in entry.get("errors") or []:
                if not isinstance(err, dict):
                    continue
                code = str(err.get("code") or "")
                msg = str(err.get("message") or "")
                all_errors[(role, code, msg)] += 1
                low = msg.casefold()
                if any(h in low for h in _ENUM_ERROR_HINTS) and "phải là chuỗi" not in low:
                    if "không hợp lệ" in low or "chỉ nhận" in low or "phải là một trong" in low:
                        enum_errors[(role, code, msg)] += 1
    return enum_errors, all_errors


def _measure_c4_on_chapter(conn: sqlite3.Connection, chapter_number: int = 21) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT id, book_id, number, title, current_chapter_version_id "
        "FROM chapter WHERE number = ? AND deleted = 0 ORDER BY id ASC LIMIT 1",
        (chapter_number,),
    ).fetchone()
    if row is None or row["current_chapter_version_id"] is None:
        return None

    chapter_id = int(row["id"])
    book_id = int(row["book_id"])
    cv_id = int(row["current_chapter_version_id"])
    ver = conn.execute(
        "SELECT content FROM chapter_version WHERE id = ?", (cv_id,)
    ).fetchone()
    content = str(ver["content"] or "") if ver is not None else ""

    # 1. Khối "Đã dùng nhiều": không lọc, trước (chỉ lọc theo sổ) và sau (lọc theo sổ + dàn ý đã duyệt + bản giao)
    raw_overused = get_overused_items(conn, chapter_id, filter_story_terms=False)
    ledger_only_terms = _collect_book_story_ledger_texts(conn, book_id)
    all_three_terms = collect_chapter_story_terms(conn, book_id, chapter_id)
    outline_only_terms = [t for t in all_three_terms if t[0] == "approved_outline"]
    brief_only_terms = [t for t in all_three_terms if t[0] == "chapter_brief"]

    def _sources_for_phrase(phrase: str) -> list[str]:
        matched: list[str] = []
        if _find_story_ledger_match(phrase, ledger_only_terms) is not None:
            matched.append("sổ")
        if _find_story_ledger_match(phrase, outline_only_terms) is not None:
            matched.append("dàn ý đã duyệt")
        if _find_story_ledger_match(phrase, brief_only_terms) is not None:
            matched.append("bản giao")
        return matched

    overused_before = [
        it
        for it in raw_overused
        if it.get("kind") == "simile"
        or _find_story_ledger_match(str(it.get("phrase") or ""), ledger_only_terms) is None
    ]
    overused_after = get_overused_items(conn, chapter_id, filter_story_terms=True)
    after_phrases = {str(it.get("phrase") or "") for it in overused_after}
    overused_filtered_all = [
        {"phrase": str(it.get("phrase") or ""), "sources": _sources_for_phrase(str(it.get("phrase") or ""))}
        for it in raw_overused
        if str(it.get("phrase") or "") not in after_phrases
    ]
    overused_filtered_extra = [
        {"phrase": str(it.get("phrase") or ""), "sources": _sources_for_phrase(str(it.get("phrase") or ""))}
        for it in overused_before
        if str(it.get("phrase") or "") not in after_phrases
    ]

    # 2. Phát hiện NHIP-005: không lọc, trước (chỉ lọc theo sổ) và sau (lọc theo cả 3 nguồn C4)
    setting_profile = get_setting_profile(conn, book_id)
    ch_ctx = get_chapter_context(conn, chapter_id)
    story_layer = str(ch_ctx.get("story_layer") or "main")

    rep_unfiltered = check_text(
        content,
        setting_profile=setting_profile,
        story_layer=story_layer,
        story_terms=None,
    )
    rep_before = check_text(
        content,
        setting_profile=setting_profile,
        story_layer=story_layer,
        story_terms=ledger_only_terms,
    )
    rep_after = check_text(
        content,
        setting_profile=setting_profile,
        story_layer=story_layer,
        story_terms=all_three_terms,
    )
    nhip_unfiltered = [f for f in rep_unfiltered.findings if f.error_code == "NHIP-005"]
    nhip_before = [f for f in rep_before.findings if f.error_code == "NHIP-005"]
    nhip_after = [f for f in rep_after.findings if f.error_code == "NHIP-005"]

    def _collect_filtered_nhip_items(
        base_findings: list[Any],
        kept_findings: list[Any],
    ) -> list[dict[str, Any]]:
        kept_keys = {(f.rule_id, f.start_offset, f.end_offset) for f in kept_findings}
        items: list[dict[str, Any]] = []
        seen_cf: set[str] = set()
        for f in base_findings:
            if (f.rule_id, f.start_offset, f.end_offset) not in kept_keys:
                phrase = ""
                if f.start_offset is not None and f.end_offset is not None:
                    phrase = content[f.start_offset : f.end_offset].strip()
                if not phrase:
                    phrase = f.excerpt.strip()
                if phrase and phrase.casefold() not in seen_cf:
                    seen_cf.add(phrase.casefold())
                    items.append({"phrase": phrase, "sources": _sources_for_phrase(phrase)})
        return items

    nhip_filtered_all = _collect_filtered_nhip_items(nhip_unfiltered, nhip_after)
    nhip_filtered_extra = _collect_filtered_nhip_items(nhip_before, nhip_after)

    return {
        "chapter_id": chapter_id,
        "chapter_number": int(row["number"]),
        "chapter_title": str(row["title"] or ""),
        "overused_unfiltered_count": len(raw_overused),
        "overused_before_count": len(overused_before),
        "overused_after_count": len(overused_after),
        "overused_filtered_all": overused_filtered_all,
        "overused_filtered_extra": overused_filtered_extra,
        "nhip_unfiltered_count": len(nhip_unfiltered),
        "nhip_before_count": len(nhip_before),
        "nhip_after_count": len(nhip_after),
        "nhip_filtered_all": nhip_filtered_all,
        "nhip_filtered_extra": nhip_filtered_extra,
    }


def _scan_existing_c2_and_b7(conn: sqlite3.Connection) -> dict[str, Any]:
    # C2: quét từng nhân vật trong mỗi sách so với phần còn lại của dàn nhân vật
    c2_flagged_chars = 0
    c2_details: list[dict[str, Any]] = []
    book_rows = conn.execute("SELECT id, title FROM book WHERE deleted = 0 ORDER BY id ASC").fetchall()
    for b_row in book_rows:
        book_id = int(b_row["id"])
        chars = [
            {"id": int(r["id"]), "name": str(r["name"] or ""), "deleted": 0}
            for r in conn.execute(
                "SELECT id, name FROM character WHERE book_id = ? AND deleted = 0 ORDER BY id ASC",
                (book_id,),
            ).fetchall()
        ]
        for ch in chars:
            warns = scan_new_character_name(
                ch["name"], chars, exclude_character_id=ch["id"]
            )
            if warns:
                c2_flagged_chars += 1
                c2_details.append(
                    {
                        "book_id": book_id,
                        "character_id": ch["id"],
                        "name": ch["name"],
                        "warnings": [w["message"] for w in warns],
                    }
                )

    # B7: quét các ô chữ có sẵn trên DB (thẻ nhân vật core_json, sự kiện story_event, cảnh scene, tình trạng state_row, quan hệ relation, mục tiêu character_goal)
    b7_flagged_fields = 0
    b7_by_source: Counter[str] = Counter()
    b7_samples: list[dict[str, str]] = []

    def _check_field(kind: str, label: str, text: Any) -> None:
        nonlocal b7_flagged_fields
        if not isinstance(text, str) or not text.strip():
            return
        hits = scan_foreign_script(text)
        if hits:
            b7_flagged_fields += 1
            b7_by_source[kind] += 1
            if len(b7_samples) < 10:
                b7_samples.append(
                    {
                        "kind": kind,
                        "label": label,
                        "snippets": "; ".join(h["snippet"] for h in hits),
                    }
                )

    for r in conn.execute("SELECT id, name, core_json FROM character WHERE deleted = 0").fetchall():
        try:
            core = json.loads(r["core_json"] or "{}")
        except Exception:
            core = {}
        if isinstance(core, dict):
            for k, v in core.items():
                _check_field("character_core", f"C-{r['id']} {r['name']}.{k}", v)

    for r in conn.execute("SELECT id, content FROM story_event WHERE deleted = 0").fetchall():
        _check_field("story_event", f"E-{r['id']}", r["content"])

    for r in conn.execute("SELECT id, summary FROM scene").fetchall():
        _check_field("scene", f"scene#{r['id']}", r["summary"])

    for r in conn.execute("SELECT id, attr_key, value FROM state_row").fetchall():
        _check_field("state_row", f"S-{r['id']} ({r['attr_key']})", r["value"])

    for r in conn.execute("SELECT id, note FROM relation").fetchall():
        _check_field("relation", f"R-{r['id']}", r["note"])

    for r in conn.execute("SELECT id, content FROM character_goal").fetchall():
        _check_field("character_goal", f"G-{r['id']}", r["content"])

    return {
        "c2_flagged_chars": c2_flagged_chars,
        "c2_details": c2_details,
        "b7_flagged_fields": b7_flagged_fields,
        "b7_by_source": dict(b7_by_source),
        "b7_samples": b7_samples,
    }


def verify_real_databases(db_paths: tuple[Path, ...] | list[Path] | None = None) -> dict[str, Any]:
    targets = [Path(p) for p in (db_paths if db_paths is not None else _DEFAULT_DB_PATHS)]
    hashes_before = {p.name: _sha256_file(p) for p in targets}
    results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="gd5_nv10_ca13_") as tmp_dir:
        tmp_root = Path(tmp_dir)
        for src_path in targets:
            copy_path = tmp_root / src_path.name
            shutil.copy2(src_path, copy_path)
            conn = open_database(copy_path)
            try:
                user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
                enum_errors, all_errors = _collect_gate_enum_errors(conn)
                c4_report = (
                    _measure_c4_on_chapter(conn, chapter_number=21)
                    if src_path.name == "diem_dung_5.db"
                    else None
                )
                c2_b7 = _scan_existing_c2_and_b7(conn)
                results.append(
                    {
                        "db_name": src_path.name,
                        "user_version": user_version,
                        "enum_errors": [
                            {"role": r, "code": c, "message": m, "count": cnt}
                            for (r, c, m), cnt in enum_errors.most_common()
                        ],
                        "total_gate_error_entries": sum(all_errors.values()),
                        "c4_chapter_21": c4_report,
                        "c2_b7": c2_b7,
                    }
                )
            finally:
                conn.close()

    hashes_after = {p.name: _sha256_file(p) for p in targets}
    if hashes_before != hashes_after:
        raise RuntimeError("Mã băm SHA-256 của DB gốc bị đổi sau khi chạy kiểm tra!")

    return {
        "hashes_before": hashes_before,
        "hashes_after": hashes_after,
        "databases": results,
    }


def main() -> None:
    report = verify_real_databases()
    print("=== GD5-NV10 Ca 13 — Kiểm trên bản sao DB thật ===")
    for name, h in report["hashes_before"].items():
        h_after = report["hashes_after"][name]
        same = "KHỚP" if h == h_after else "KHÁC"
        print(f"SHA-256 {name}: {h} (sau chạy: {same})")

    for db in report["databases"]:
        print(f"\n--- {db['db_name']} (user_version={db['user_version']}) ---")
        print(
            f"(a) Lỗi liệt kê trong gate_results_json: {len(db['enum_errors'])} loại "
            f"(tổng mọi dòng lỗi gate: {db['total_gate_error_entries']})"
        )
        for item in db["enum_errors"]:
            print(f"    [{item['count']}] ({item['role']}) {item['code']}: {item['message']}")

        c4 = db["c4_chapter_21"]
        if c4 is not None:
            def _fmt_filtered(items: list[dict[str, Any]]) -> str:
                if not items:
                    return "[]"
                parts = [
                    f"{it['phrase']} ({', '.join(it['sources']) if it['sources'] else 'không rõ'})"
                    for it in items
                ]
                return "[" + "; ".join(parts) + "]"

            print(
                f"(b) C4 trên chương {c4['chapter_number']} ({c4['chapter_title']}, id={c4['chapter_id']}):"
            )
            print(
                f"    Đã dùng nhiều: không lọc={c4['overused_unfiltered_count']}, "
                f"trước (chỉ sổ)={c4['overused_before_count']}, "
                f"sau (3 nguồn)={c4['overused_after_count']}"
            )
            print(f"      bị lọc (kèm nguồn): {_fmt_filtered(c4['overused_filtered_all'])}")
            print(f"      lọc thêm (từ dàn ý/bản giao): {_fmt_filtered(c4['overused_filtered_extra'])}")
            print(
                f"    NHIP-005: không lọc={c4['nhip_unfiltered_count']}, "
                f"trước (chỉ sổ)={c4['nhip_before_count']}, "
                f"sau (3 nguồn)={c4['nhip_after_count']}"
            )
            print(f"      bị lọc (kèm nguồn): {_fmt_filtered(c4['nhip_filtered_all'])}")
            print(f"      lọc thêm (từ dàn ý/bản giao): {_fmt_filtered(c4['nhip_filtered_extra'])}")

        cb = db["c2_b7"]
        print(f"(c) C2 báo: {cb['c2_flagged_chars']} nhân vật; B7 báo: {cb['b7_flagged_fields']} ô ({cb['b7_by_source']})")
        for det in cb["c2_details"][:10]:
            print(f"    C2 C-{det['character_id']} {det['name']}: {' | '.join(det['warnings'])}")
        for smp in cb["b7_samples"][:10]:
            print(f"    B7 [{smp['kind']}] {smp['label']}: {smp['snippets']}")


if __name__ == "__main__":
    main()
