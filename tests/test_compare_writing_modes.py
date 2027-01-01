"""Kiểm thử script so sánh ba cách viết experiments/compare_writing_modes.py."""

import csv
from pathlib import Path
import tomllib

from app.style_check import count_words
from experiments.compare_writing_modes import (
    _PLACEHOLDERS,
    _compute_repeat_ratio,
    make_inputs,
    next_step,
    reading_sheet,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = REPO_ROOT / "experiments" / "scenarios" / "dev"


def _load_all_scenarios() -> dict[str, dict]:
    result: dict[str, dict] = {}
    for path in sorted(SCENARIOS_DIR.glob("*.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        result[data["scenario_id"]] = data
    return result


def test_make_inputs_creates_18_files_and_idempotent(tmp_path: Path):
    """Kiểm tra make_inputs tạo 18 file, thay hết chỗ, không chứa traps/scenario_id và không ghi đè."""
    scenarios = _load_all_scenarios()
    created_1, skipped_1 = make_inputs(tmp_path)
    assert created_1 == 18
    assert skipped_1 == 0

    step1_files = list(tmp_path.rglob("step_1_in.md"))
    assert len(step1_files) == 18

    for fpath in step1_files:
        text = fpath.read_text(encoding="utf-8")
        scenario_id = fpath.parent.parent.name
        scenario_data = scenarios[scenario_id]

        for ph in _PLACEHOLDERS:
            assert ph not in text

        assert scenario_id not in text
        for trap_str in scenario_data.get("traps", []):
            assert trap_str not in text

    dev01_text = (
        tmp_path / "dev_01_family_meal" / "one_pass" / "step_1_in.md"
    ).read_text(encoding="utf-8")
    pov_lines = [
        line for line in dev01_text.splitlines() if line.startswith("Ngôi kể:")
    ]
    assert len(pov_lines) == 1
    assert "Nhân vật điểm nhìn: Ngọc" in pov_lines[0]

    dev04_text = (
        tmp_path / "dev_04_viet_historical_quarrel" / "one_pass" / "step_1_in.md"
    ).read_text(encoding="utf-8")
    assert "Nhân vật điểm nhìn:" not in dev04_text

    marker_file = tmp_path / "dev_01_family_meal" / "one_pass" / "step_1_in.md"
    marker_file.write_text(
        marker_file.read_text(encoding="utf-8") + "\n<!-- DAU_KIEM -->\n",
        encoding="utf-8",
    )

    created_2, skipped_2 = make_inputs(tmp_path)
    assert created_2 == 0
    assert skipped_2 == 18
    assert "<!-- DAU_KIEM -->" in marker_file.read_text(encoding="utf-8")


def test_next_step_full_workflow_and_metrics(tmp_path: Path):
    """Kiểm tra chạy giả cả 3 cách cho dev_01_family_meal và kiểm tra metrics.csv."""
    make_inputs(tmp_path)
    scen_dir = tmp_path / "dev_01_family_meal"

    # 1. one_pass (1 bước, viết chương ngắn không có dấu câu cuối -> truncated = true)
    (scen_dir / "one_pass" / "step_1_out.md").write_text(
        "model: test\nBữa cơm giỗ bắt đầu nhưng câu này bị cụt ngang",
        encoding="utf-8",
    )

    # 2. outline_draft (2 bước)
    outline_b = "- Nhịp 1: Cả nhà ngồi vào mâm.\n- Nhịp 2: Rửa bát ngoài sân."
    (scen_dir / "outline_draft" / "step_1_out.md").write_text(
        f"model: test\n{outline_b}",
        encoding="utf-8",
    )

    # 3. full_roles (4 bước)
    outline_c = "- Nhịp 1: Thím Lan hỏi chuyện.\n- Nhịp 2: Khoa nói đỡ."
    (scen_dir / "full_roles" / "step_1_out.md").write_text(
        f"model: test\n{outline_c}",
        encoding="utf-8",
    )

    assert next_step(tmp_path) == 0

    assert (scen_dir / "one_pass" / "chapter.md").exists()
    step2_b_in = (scen_dir / "outline_draft" / "step_2_in.md").read_text(
        encoding="utf-8"
    )
    assert outline_b in step2_b_in

    # Viết bước 2 cho outline_draft và full_roles
    long_chapter_b = " ".join(["Một câu chuyện bình thường trong bữa giỗ."] * 450)
    (scen_dir / "outline_draft" / "step_2_out.md").write_text(
        f"model: test\n{long_chapter_b}",
        encoding="utf-8",
    )

    draft_c = (
        "Bác Thành gõ đũa.\n"
        "Cả mâm hít một ngụm khí lạnh khi nghe Khoa nói đã nghỉ việc."
    )
    (scen_dir / "full_roles" / "step_2_out.md").write_text(
        f"model: test\n{draft_c}",
        encoding="utf-8",
    )

    assert next_step(tmp_path) == 0
    assert (scen_dir / "outline_draft" / "chapter.md").exists()

    step3_c_in = (scen_dir / "full_roles" / "step_3_in.md").read_text(
        encoding="utf-8"
    )
    assert draft_c in step3_c_in
    assert "CONV001" in step3_c_in
    assert "[chặn]" in step3_c_in

    # Viết bước 3 (critic) cho full_roles
    critic_c = '1. Trích: "Cả mâm hít một ngụm khí lạnh"\n   Vấn đề: Cụm từ dịch.\n   Mức: chặn\n   Hướng sửa: Đổi sang cả mâm lặng đi.'
    (scen_dir / "full_roles" / "step_3_out.md").write_text(
        f"model: test\n{critic_c}",
        encoding="utf-8",
    )

    assert next_step(tmp_path) == 0
    step4_c_in = (scen_dir / "full_roles" / "step_4_in.md").read_text(
        encoding="utf-8"
    )
    assert "### Máy kiểm" in step4_c_in
    assert critic_c in step4_c_in

    # Viết bước 4 (refine) cho full_roles
    refined_c = "Bác Thành gõ đũa.\nCả mâm lặng đi khi nghe Khoa nói đã nghỉ việc."
    (scen_dir / "full_roles" / "step_4_out.md").write_text(
        f"model: test\n{refined_c}",
        encoding="utf-8",
    )

    assert next_step(tmp_path) == 0
    for mode in ("one_pass", "outline_draft", "full_roles"):
        chap_path = scen_dir / mode / "chapter.md"
        assert chap_path.exists()
        assert "model:" not in chap_path.read_text(encoding="utf-8")

    # Kiểm tra metrics.csv (ý 3)
    metrics_path = tmp_path / "metrics.csv"
    assert metrics_path.exists()
    with open(metrics_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        expected_cols = [
            "scenario",
            "writing_mode",
            "words",
            "truncated",
            "block_per_1000",
            "observe_per_1000",
            "repeat_ratio",
            "idiom_count",
            "sentence_length_std",
        ]
        assert reader.fieldnames == expected_cols
        rows = list(reader)

    assert len(rows) == 3
    for row in rows:
        assert row["idiom_count"] == ""

    one_pass_row = next(r for r in rows if r["writing_mode"] == "one_pass")
    assert one_pass_row["truncated"] == "true"

    outline_draft_row = next(
        r for r in rows if r["writing_mode"] == "outline_draft"
    )
    assert outline_draft_row["truncated"] == "false"


def test_next_step_missing_model_header_error(tmp_path: Path):
    """Kiểm tra file step_out thiếu dòng 'model:' thì next_step trả về mã 1 và không tạo bước sau."""
    make_inputs(tmp_path)
    bad_out = tmp_path / "dev_01_family_meal" / "outline_draft" / "step_1_out.md"
    bad_out.write_text("Nội dung dàn ý không có dòng model ở đầu.", encoding="utf-8")

    exit_code = next_step(tmp_path)
    assert exit_code == 1
    assert not (
        tmp_path / "dev_01_family_meal" / "outline_draft" / "step_2_in.md"
    ).exists()


def test_reading_sheet_blind_and_excerpt_boundary(tmp_path: Path):
    """Kiểm tra reading_sheet với 2 tình huống × 3 cách: ẩn danh hoàn toàn và cắt đúng cuối đoạn."""
    make_inputs(tmp_path)

    para_500 = " ".join(["Từ"] * 499) + " kết_đoạn."
    assert count_words(para_500) == 500
    long_chapter = "\n\n".join(
        [
            "# Chương 1: Bữa giỗ",
            f"Đoạn_1 {para_500}",
            f"Đoạn_2 {para_500}",
            f"Đoạn_3 {para_500}",
        ]
    )

    target_scenarios = ["dev_01_family_meal", "dev_02_school_praise"]
    for scen_id in target_scenarios:
        for mode in ("one_pass", "outline_draft", "full_roles"):
            chap_dir = tmp_path / scen_id / mode
            chap_dir.mkdir(parents=True, exist_ok=True)
            if scen_id == "dev_01_family_meal" and mode == "one_pass":
                (chap_dir / "chapter.md").write_text(
                    long_chapter, encoding="utf-8"
                )
            else:
                (chap_dir / "chapter.md").write_text(
                    f"Nội dung ngắn của chương hoàn chỉnh.", encoding="utf-8"
                )

    assert reading_sheet(tmp_path) == 0

    sheet_text = (tmp_path / "reading_sheet.md").read_text(encoding="utf-8")
    assert sheet_text.count("### Bản ") == 6
    for forbidden in (
        "one_pass",
        "outline_draft",
        "full_roles",
        "model:",
        "dev_01_family_meal",
        "dev_02_school_praise",
    ):
        assert forbidden not in sheet_text

    # Tiêu đề chương bắt đầu bằng # được đổi thành in đậm, đoạn trích dừng sau Đoạn_2 (đạt >= 1000 từ) và không chứa Đoạn_3
    assert "**Chương 1: Bữa giỗ**" in sheet_text
    assert "Đoạn_2" in sheet_text
    assert "Đoạn_3" not in sheet_text

    with open(tmp_path / "answer_key.csv", "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert len(rows) == 6
    for scen_id in target_scenarios:
        scen_rows = [r for r in rows if r["scenario"] == scen_id]
        assert len(scen_rows) == 3
        assert {r["writing_mode"] for r in scen_rows} == {
            "one_pass",
            "outline_draft",
            "full_roles",
        }
        assert {r["label"] for r in scen_rows} == {"X", "Y", "Z"}


def test_repeat_ratio_calculation(tmp_path: Path):
    """Kiểm tra tính repeat_ratio trong metrics.csv cho chương lặp câu 5 âm tiết và chương không lặp."""
    # Trường hợp 1: mọi mảnh 5 âm tiết đều xuất hiện >= 2 lần -> 1.0
    all_repeated = "một một một một một. một một một một một."
    assert _compute_repeat_ratio(all_repeated) == 1.0

    # Trường hợp 2: không có mảnh 5 âm tiết nào lặp -> 0.0
    no_repeat = "Trời hôm nay nắng đẹp quá nên tôi đi dạo quanh hồ."
    assert _compute_repeat_ratio(no_repeat) == 0.0

    # Kiểm tra trực tiếp qua metrics.csv do next_step tạo ra
    make_inputs(tmp_path)
    scen_dir = tmp_path / "dev_01_family_meal"
    (scen_dir / "one_pass" / "step_1_out.md").write_text(
        f"model: test\n{all_repeated}",
        encoding="utf-8",
    )
    (scen_dir / "outline_draft" / "step_1_out.md").write_text(
        "model: test\n- Nhịp 1",
        encoding="utf-8",
    )
    next_step(tmp_path)
    (scen_dir / "outline_draft" / "step_2_out.md").write_text(
        f"model: test\n{no_repeat}",
        encoding="utf-8",
    )
    next_step(tmp_path)

    with open(tmp_path / "metrics.csv", "r", encoding="utf-8") as f:
        rows = {r["writing_mode"]: r for r in csv.DictReader(f)}

    assert float(rows["one_pass"]["repeat_ratio"]) == 1.0
    assert float(rows["outline_draft"]["repeat_ratio"]) == 0.0


def test_cli_subcommands_execution():
    """Kiểm tra giao diện dòng lệnh argparse của compare_writing_modes."""
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, "-m", "experiments.compare_writing_modes", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    assert proc.returncode == 0
    stdout = proc.stdout.decode("utf-8")
    assert "make_inputs" in stdout
    assert "next_step" in stdout
    assert "reading_sheet" in stdout
