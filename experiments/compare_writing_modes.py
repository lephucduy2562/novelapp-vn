"""So sánh ba cách viết A/B/C trên 6 tình huống dev."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import random
import re
import statistics
import sys
import tomllib
from typing import Any
import unicodedata

from app.style_check import (
    Finding,
    StyleReport,
    check_text,
    count_words,
    is_truncated,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SCENARIOS_DIR = _REPO_ROOT / "experiments" / "scenarios" / "dev"
_PROMPTS_DIR = _REPO_ROOT / "experiments" / "prompts_v0"
_DEFAULT_RESULTS_DIR = _REPO_ROOT / "experiments" / "results"

_WRITING_MODES: dict[str, list[str]] = {
    "one_pass": ["one_pass"],
    "outline_draft": ["outline", "draft"],
    "full_roles": ["outline", "draft", "critic", "refine"],
}

_MODE_ORDER: list[str] = ["one_pass", "outline_draft", "full_roles"]

_PLACEHOLDERS: list[str] = [
    "{narrative_pov}",
    "{regional_voice}",
    "{target_words}",
    "{context_pack}",
    "{direction}",
    "{outline}",
    "{content}",
    "{findings}",
]

_NARRATIVE_POV_LABELS: dict[str, str] = {
    "first_person": "ngôi thứ nhất, người kể là nhân vật điểm nhìn",
    "second_person": "ngôi thứ hai",
    "third_limited": (
        "ngôi thứ ba, bám theo nhân vật điểm nhìn: "
        "chỉ kể điều người đó thấy, nghe, nghĩ"
    ),
    "third_omniscient": "ngôi thứ ba toàn tri",
}

_CULTURAL_SPHERE_LABELS: dict[str, str] = {
    "vn_indigenous": "Việt Nam",
    "east_asian_sinosphere": "Đông Á, ảnh hưởng văn hóa Hán",
    "western_euro_american": "phương Tây (Âu – Mỹ)",
    "global_multicultural": "đa văn hóa",
    "fictional_neutral": "thế giới hư cấu, không gắn văn hóa thật",
}

_TEMPORAL_ERA_LABELS: dict[str, str] = {
    "ancient_mythic": "thượng cổ, thần thoại",
    "medieval_imperial": "phong kiến, quân chủ",
    "early_modern_transitional": "cận đại, giao thời",
    "contemporary_modern": "hiện đại",
    "futuristic_post_apoc": "tương lai, hậu tận thế",
}

_WORLD_RULE_MODE_LABELS: dict[str, str] = {
    "mundane_realistic": "đời thực, không có phép thuật",
    "cultivation_qi_alchemy": "tu tiên: linh khí, tu luyện, luyện đan",
    "magic_supernatural_esoteric": "phép thuật, siêu nhiên",
    "dual_reality_system_transmigration": "hệ thống, xuyên không",
}

_VN_PERIOD_LABELS: dict[str, str] = {
    "french_colonial": "thời Pháp thuộc",
    "war_1945_1975": "thời chiến tranh 1945–1975",
    "subsidy_1975_1986": "thời bao cấp 1975–1986",
    "reform_1986_2000": "thời Đổi mới 1986–2000",
    "since_2000": "từ năm 2000",
    "since_2015": "từ năm 2015 đến nay",
}

_DEFAULT_REGISTER_LABELS: dict[str, str] = {
    "literary": "văn chương",
    "standard": "phổ thông",
    "colloquial": "khẩu ngữ",
}

_GENERATION_LABELS: dict[str, str] = {
    "child": "trẻ con",
    "teen": "tuổi mới lớn",
    "young_adult": "thanh niên",
    "middle_aged": "trung niên",
    "elderly": "người già",
}

_REGIONAL_VOICE_LABELS: dict[str, str] = {
    "standard": "giọng chuẩn miền Bắc",
    "southern": "giọng miền Nam",
    "central": "giọng miền Trung",
}

_SITUATION_LABELS: dict[str, str] = {
    "default": "thường ngày",
    "private": "lúc riêng tư",
    "public": "trước mặt người khác",
    "angry": "lúc giận",
}

_SEVERITY_LABELS: dict[str, str] = {
    "block": "chặn",
    "observe": "quan sát",
}

_SYLLABLE_RE = re.compile(r"[^\W\d_]+")
_SENTENCE_RE = re.compile(r"[^.!?…\n]+(?:[.!?…]+[\"”»)]*|$)", re.MULTILINE)


def _resolve_results_dir(results_dir: Path | str | None) -> Path:
    if results_dir is None:
        return _DEFAULT_RESULTS_DIR
    return Path(results_dir)


def _get_label(mapping: dict[str, str], field_name: str, value: Any) -> str:
    if not isinstance(value, str) or value not in mapping:
        raise ValueError(f"Giá trị không hợp lệ cho '{field_name}': {value!r}")
    return mapping[value]


def _load_scenarios() -> list[dict[str, Any]]:
    files = sorted(_SCENARIOS_DIR.glob("*.toml"), key=lambda p: p.name)
    scenarios: list[dict[str, Any]] = []
    for file_path in files:
        content = file_path.read_text(encoding="utf-8")
        data = tomllib.loads(content)
        scenarios.append(data)
    return scenarios


def _load_prompt(role: str) -> str:
    prompt_path = _PROMPTS_DIR / f"{role}.md"
    return unicodedata.normalize("NFC", prompt_path.read_text(encoding="utf-8"))


def _write_utf8_lf(file_path: Path, text: str) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    normalized = unicodedata.normalize("NFC", text).replace("\r\n", "\n")
    with open(file_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(normalized)


def _build_context_pack(scenario: dict[str, Any]) -> str:
    setting_profile = scenario.get("setting_profile", {})
    characters = scenario.get("characters", [])
    address_terms = scenario.get("address_terms", [])
    fixed_facts = scenario.get("fixed_facts", [])

    char_name_by_id: dict[str, str] = {}
    for char in characters:
        cid = char.get("id")
        cname = char.get("name")
        if cid and cname:
            char_name_by_id[str(cid)] = str(cname)

    header_lines: list[str] = []
    if "genre" in scenario and scenario["genre"]:
        header_lines.append(f"Thể loại: {scenario['genre']}")

    setting_parts: list[str] = []
    if "cultural_sphere" in setting_profile:
        lbl = _get_label(
            _CULTURAL_SPHERE_LABELS,
            "cultural_sphere",
            setting_profile["cultural_sphere"],
        )
        setting_parts.append(f"Văn hóa: {lbl}")
    if "temporal_era" in setting_profile:
        lbl = _get_label(
            _TEMPORAL_ERA_LABELS,
            "temporal_era",
            setting_profile["temporal_era"],
        )
        setting_parts.append(f"Thời đại: {lbl}")
    if "world_rule_mode" in setting_profile:
        lbl = _get_label(
            _WORLD_RULE_MODE_LABELS,
            "world_rule_mode",
            setting_profile["world_rule_mode"],
        )
        setting_parts.append(f"Thế giới: {lbl}")
    if "vn_period" in setting_profile:
        lbl = _get_label(
            _VN_PERIOD_LABELS,
            "vn_period",
            setting_profile["vn_period"],
        )
        setting_parts.append(f"Giai đoạn Việt Nam: {lbl}")
    if "default_register" in setting_profile:
        lbl = _get_label(
            _DEFAULT_REGISTER_LABELS,
            "default_register",
            setting_profile["default_register"],
        )
        setting_parts.append(f"Lối văn: {lbl}")
    if setting_parts:
        header_lines.append(" · ".join(setting_parts))

    pov_parts: list[str] = []
    if "narrative_pov" in setting_profile:
        lbl = _get_label(
            _NARRATIVE_POV_LABELS,
            "narrative_pov",
            setting_profile["narrative_pov"],
        )
        pov_parts.append(f"Ngôi kể: {lbl}")
    if "pov_character_id" in setting_profile and setting_profile["pov_character_id"]:
        pov_id = str(setting_profile["pov_character_id"])
        if pov_id not in char_name_by_id:
            raise ValueError(f"Không tìm thấy nhân vật điểm nhìn: {pov_id!r}")
        pov_parts.append(f"Nhân vật điểm nhìn: {char_name_by_id[pov_id]}")
    if pov_parts:
        header_lines.append(" · ".join(pov_parts))

    sections: list[str] = []
    if header_lines:
        sections.append("\n".join(header_lines))

    if fixed_facts:
        facts_lines = ["### Sự thật cố định", ""]
        for fact in fixed_facts:
            facts_lines.append(f"- {fact}")
        sections.append("\n".join(facts_lines))

    if characters:
        char_lines = ["### Nhân vật", ""]
        for char in characters:
            cname = char["name"]
            aliases = char.get("aliases", [])
            if aliases:
                alias_str = ", ".join(str(a) for a in aliases)
                prefix = f"- **{cname}** (còn gọi: {alias_str})"
            else:
                prefix = f"- **{cname}**"

            details: list[str] = []
            if "gender" in char and char["gender"] != "":
                details.append(str(char["gender"]))
            if "age" in char and char["age"] is not None:
                details.append(f"{char['age']} tuổi")
            if "generation" in char and char["generation"] != "":
                lbl = _get_label(
                    _GENERATION_LABELS, "generation", char["generation"]
                )
                details.append(lbl)
            if "role" in char and char["role"] != "":
                details.append(f"vai trò: {char['role']}")
            if "personality" in char and char["personality"] != "":
                details.append(f"tính cách: {char['personality']}")
            if "speech_style" in char and char["speech_style"] != "":
                details.append(f"cách nói: {char['speech_style']}")
            if "signature_gestures" in char and char["signature_gestures"] != "":
                details.append(f"cử chỉ riêng: {char['signature_gestures']}")
            if "regional_voice" in char and char["regional_voice"] != "":
                lbl = _get_label(
                    _REGIONAL_VOICE_LABELS,
                    "regional_voice",
                    char["regional_voice"],
                )
                details.append(f"giọng: {lbl}")
            if "goal" in char and char["goal"] != "":
                details.append(f"mục tiêu: {char['goal']}")
            if "notes" in char and char["notes"] != "":
                details.append(f"ghi chú: {char['notes']}")

            if details:
                char_lines.append(f"{prefix}: {'; '.join(details)}.")
            else:
                char_lines.append(f"{prefix}.")
        sections.append("\n".join(char_lines))

    if address_terms:
        addr_lines = ["### Xưng hô", ""]
        for term in address_terms:
            spk_id = str(term["speaker_character_id"])
            lst_id = str(term["listener_character_id"])
            if spk_id not in char_name_by_id or lst_id not in char_name_by_id:
                raise ValueError(
                    f"Không tìm thấy nhân vật trong xưng hô: {spk_id!r} -> {lst_id!r}"
                )
            spk_name = char_name_by_id[spk_id]
            lst_name = char_name_by_id[lst_id]
            self_term = term["self_term"]
            listener_term = term["listener_term"]
            if "situation" in term and term["situation"] != "":
                sit_lbl = _get_label(
                    _SITUATION_LABELS, "situation", term["situation"]
                )
                sit_part = f" ({sit_lbl})"
            else:
                sit_part = ""
            addr_lines.append(
                f'- {spk_name} → {lst_name}{sit_part}: xưng "{self_term}", gọi "{listener_term}"'
            )
        sections.append("\n".join(addr_lines))

    return unicodedata.normalize("NFC", "\n\n".join(sections))


def _replace_placeholders(template: str, replacements: dict[str, str]) -> str:
    result = template
    for key, val in replacements.items():
        result = result.replace(key, val)
    for ph in _PLACEHOLDERS:
        if ph in result:
            raise ValueError(f"Còn chỗ thay chưa được điền: {ph}")
    return unicodedata.normalize("NFC", result)


def _render_step_prompt(
    role: str,
    scenario: dict[str, Any],
    extra_replacements: dict[str, str] | None = None,
) -> str:
    template = _load_prompt(role)
    setting_profile = scenario.get("setting_profile", {})
    pov_label = _get_label(
        _NARRATIVE_POV_LABELS,
        "narrative_pov",
        setting_profile.get("narrative_pov"),
    )
    context_pack = _build_context_pack(scenario)
    direction = str(scenario.get("direction", "")).strip()
    target_words = str(scenario.get("target_words", ""))

    replacements: dict[str, str] = {
        "{narrative_pov}": pov_label,
        "{regional_voice}": "tiếng Việt chuẩn miền Bắc",
        "{target_words}": target_words,
        "{context_pack}": context_pack,
        "{direction}": direction,
    }
    if extra_replacements:
        replacements.update(extra_replacements)

    return _replace_placeholders(template, replacements)


def _parse_step_output(out_path: Path) -> tuple[str, str]:
    raw = unicodedata.normalize("NFC", out_path.read_text(encoding="utf-8"))
    lines = raw.splitlines()
    if not lines:
        raise ValueError(f"File rỗng, thiếu dòng 'model: <tên model>': {out_path}")
    first_line = lines[0].strip()
    if not first_line.startswith("model:"):
        raise ValueError(f"Thiếu dòng đầu 'model: <tên model>' tại: {out_path}")
    model_name = first_line[len("model:") :].strip()
    if not model_name:
        raise ValueError(f"Dòng đầu 'model:' không có tên model tại: {out_path}")
    answer = "\n".join(lines[1:]).strip()
    return model_name, answer


def _format_machine_findings(findings: list[Finding]) -> str:
    if not findings:
        return "(Máy kiểm không thấy gì.)"
    lines: list[str] = []
    for item in findings:
        sev_label = _SEVERITY_LABELS.get(item.severity, item.severity)
        lines.append(
            f"- [{sev_label}] dòng {item.line} · {item.rule_id} · «{item.excerpt}» · {item.advice}"
        )
    return "\n".join(lines)


def _format_refine_findings(machine_list: str, critic_answer: str) -> str:
    return (
        f"### Máy kiểm\n\n{machine_list}\n\n"
        f"### Biên tập viên\n\n{critic_answer}"
    )


def _compute_repeat_ratio(text: str) -> float:
    nfc_lower = unicodedata.normalize("NFC", text).lower()
    syllables = _SYLLABLE_RE.findall(nfc_lower)
    if len(syllables) < 5:
        return 0.0
    total_shingles = len(syllables) - 4
    shingles = [tuple(syllables[i : i + 5]) for i in range(total_shingles)]
    counts = Counter(shingles)
    repeated_instances = sum(1 for s in shingles if counts[s] >= 2)
    return round(repeated_instances / total_shingles, 3)


def _compute_sentence_length_std(text: str) -> float:
    nfc = unicodedata.normalize("NFC", text)
    lengths = [
        count_words(m.group(0))
        for m in _SENTENCE_RE.finditer(nfc)
        if count_words(m.group(0)) > 0
    ]
    if len(lengths) < 2:
        return 0.0
    return round(statistics.pstdev(lengths), 2)


def _write_metrics_csv(
    results_path: Path, scenarios: list[dict[str, Any]]
) -> None:
    metrics_path = results_path / "metrics.csv"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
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
    rows: list[dict[str, Any]] = []
    for scenario in scenarios:
        scenario_id = str(scenario["scenario_id"])
        target_words = int(scenario["target_words"])
        setting_profile = scenario.get("setting_profile", {})
        for writing_mode in _MODE_ORDER:
            chapter_path = results_path / scenario_id / writing_mode / "chapter.md"
            if not chapter_path.exists():
                continue
            chapter_text = unicodedata.normalize(
                "NFC", chapter_path.read_text(encoding="utf-8")
            )
            report: StyleReport = check_text(chapter_text, setting_profile)
            words = count_words(chapter_text)
            truncated = is_truncated(chapter_text, target_words)
            repeat_ratio = _compute_repeat_ratio(chapter_text)
            sentence_std = _compute_sentence_length_std(chapter_text)
            rows.append(
                {
                    "scenario": scenario_id,
                    "writing_mode": writing_mode,
                    "words": words,
                    "truncated": "true" if truncated else "false",
                    "block_per_1000": report.block_per_1000,
                    "observe_per_1000": report.observe_per_1000,
                    "repeat_ratio": repeat_ratio,
                    "idiom_count": "",
                    "sentence_length_std": sentence_std,
                }
            )

    with open(metrics_path, "w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _extract_reading_excerpt(chapter_text: str) -> str:
    nfc = unicodedata.normalize("NFC", chapter_text)
    raw_lines = [line.strip() for line in nfc.splitlines() if line.strip()]
    selected_paragraphs: list[str] = []
    accumulated_words = 0

    for line in raw_lines:
        para_words = count_words(line)
        if line.startswith("#"):
            cleaned = line.lstrip("#").strip()
            formatted = f"**{cleaned}**" if cleaned else ""
        else:
            formatted = line
        if formatted:
            selected_paragraphs.append(formatted)
        accumulated_words += para_words
        if accumulated_words >= 1000:
            break

    return "\n\n".join(selected_paragraphs)


def make_inputs(results_dir: Path | str | None = None) -> tuple[int, int]:
    """Tạo thư mục và step_1_in.md cho mọi tình huống × cách viết."""
    results_path = _resolve_results_dir(results_dir)
    scenarios = _load_scenarios()

    created_count = 0
    skipped_count = 0

    for scenario in scenarios:
        scenario_id = str(scenario["scenario_id"])
        for writing_mode in _MODE_ORDER:
            role = _WRITING_MODES[writing_mode][0]
            step_in_path = (
                results_path / scenario_id / writing_mode / "step_1_in.md"
            )
            step_in_path.parent.mkdir(parents=True, exist_ok=True)
            if step_in_path.exists():
                skipped_count += 1
                print(f"Bỏ qua (đã có): {step_in_path}")
                continue
            prompt_text = _render_step_prompt(role, scenario)
            _write_utf8_lf(step_in_path, prompt_text)
            created_count += 1
            print(f"Đã tạo: {step_in_path}")

    print(f"Đã tạo {created_count}, bỏ qua {skipped_count}")
    return created_count, skipped_count


def next_step(results_dir: Path | str | None = None) -> int:
    """Chuyển bước tiếp theo cho mọi tình huống × cách viết và cập nhật metrics.csv."""
    results_path = _resolve_results_dir(results_dir)
    scenarios = _load_scenarios()
    has_error = False

    for scenario in scenarios:
        scenario_id = str(scenario["scenario_id"])
        setting_profile = scenario.get("setting_profile", {})
        for writing_mode in _MODE_ORDER:
            roles = _WRITING_MODES[writing_mode]
            total_steps = len(roles)
            mode_dir = results_path / scenario_id / writing_mode

            existing_k = 0
            for step_idx in range(1, total_steps + 1):
                if (mode_dir / f"step_{step_idx}_in.md").exists():
                    existing_k = step_idx

            if existing_k == 0:
                continue

            out_k_path = mode_dir / f"step_{existing_k}_out.md"
            if not out_k_path.exists():
                print(
                    f"{scenario_id}/{writing_mode}: chờ step_{existing_k}_out.md"
                )
                continue

            try:
                _, answer_k = _parse_step_output(out_k_path)
            except ValueError as exc:
                print(f"Lỗi tại {scenario_id}/{writing_mode}: {exc}")
                has_error = True
                continue

            if existing_k < total_steps:
                next_idx = existing_k + 1
                next_in_path = mode_dir / f"step_{next_idx}_in.md"
                if not next_in_path.exists():
                    next_role = roles[next_idx - 1]
                    extra: dict[str, str] = {}

                    if next_role == "draft":
                        extra["{outline}"] = answer_k
                    elif next_role == "critic":
                        report = check_text(answer_k, setting_profile)
                        extra["{content}"] = answer_k
                        extra["{findings}"] = _format_machine_findings(
                            report.findings
                        )
                    elif next_role == "refine":
                        try:
                            _, draft_answer = _parse_step_output(
                                mode_dir / "step_2_out.md"
                            )
                        except ValueError as exc:
                            print(
                                f"Lỗi tại {scenario_id}/{writing_mode}: {exc}"
                            )
                            has_error = True
                            continue
                        report = check_text(draft_answer, setting_profile)
                        machine_list = _format_machine_findings(report.findings)
                        extra["{content}"] = draft_answer
                        extra["{findings}"] = _format_refine_findings(
                            machine_list, answer_k
                        )

                    prompt_text = _render_step_prompt(
                        next_role, scenario, extra
                    )
                    _write_utf8_lf(next_in_path, prompt_text)
                    print(f"Đã tạo: {next_in_path}")
            else:
                chapter_path = mode_dir / "chapter.md"
                if not chapter_path.exists():
                    _write_utf8_lf(chapter_path, answer_k)
                    print(f"Đã tạo: {chapter_path}")

    _write_metrics_csv(results_path, scenarios)
    return 1 if has_error else 0


def reading_sheet(results_dir: Path | str | None = None) -> int:
    """Tạo reading_sheet.md và answer_key.csv để chấm mù các chương."""
    results_path = _resolve_results_dir(results_dir)
    results_path.mkdir(parents=True, exist_ok=True)
    scenarios = _load_scenarios()
    rng = random.Random(2026)
    labels = ["X", "Y", "Z"]

    sheet_lines: list[str] = [
        "# Phiếu đọc mù so sánh ba cách viết",
        "",
        "## Hướng dẫn chấm",
        "",
        "- Chấm điểm trên thang **1–5** cho 4 tiêu chí: **Tự nhiên**, **Có hồn**, **Xưng hô & bối cảnh đúng**, **Không sáo**.",
        "- Chép lại **1–3 câu dở nhất** trong đoạn trích của từng bản.",
        "- Cuối mỗi tình huống, chọn **bản thích nhất** (X, Y hoặc Z).",
    ]

    answer_key_rows: list[dict[str, Any]] = []
    missing_chapters: list[str] = []
    truncated_count = 0
    total_versions = 0

    for idx, scenario in enumerate(scenarios, start=1):
        scenario_id = str(scenario["scenario_id"])
        genre = str(scenario.get("genre", ""))
        direction = str(scenario.get("direction", "")).strip()
        target_words = int(scenario["target_words"])

        available_entries: list[tuple[str, str]] = []
        for writing_mode in _MODE_ORDER:
            chapter_path = (
                results_path / scenario_id / writing_mode / "chapter.md"
            )
            if chapter_path.exists():
                chapter_text = unicodedata.normalize(
                    "NFC", chapter_path.read_text(encoding="utf-8")
                )
                available_entries.append((writing_mode, chapter_text))
            else:
                missing_chapters.append(f"{scenario_id}/{writing_mode}")

        if not available_entries:
            continue

        rng.shuffle(available_entries)

        sheet_lines.extend(
            [
                "",
                f"## Tình huống {idx}: {genre}",
                "",
                f"Định hướng: {direction}",
            ]
        )

        for entry_idx, (writing_mode, chapter_text) in enumerate(
            available_entries
        ):
            label = labels[entry_idx]
            words = count_words(chapter_text)
            truncated = is_truncated(chapter_text, target_words)
            if truncated:
                truncated_count += 1
            total_versions += 1

            excerpt = _extract_reading_excerpt(chapter_text)
            sheet_lines.extend(
                [
                    "",
                    f"### Bản {label}",
                    "",
                    excerpt,
                    "",
                    "Tự nhiên: __/5 · Có hồn: __/5 · Xưng hô & bối cảnh: __/5 · Không sáo: __/5",
                    "",
                    "Câu dở nhất: …",
                ]
            )

            answer_key_rows.append(
                {
                    "scenario": scenario_id,
                    "label": label,
                    "writing_mode": writing_mode,
                    "truncated": "true" if truncated else "false",
                    "words": words,
                }
            )

        sheet_lines.extend(["", "Bản thích nhất: ___"])

    sheet_path = results_path / "reading_sheet.md"
    _write_utf8_lf(sheet_path, "\n".join(sheet_lines) + "\n")

    answer_key_path = results_path / "answer_key.csv"
    fieldnames = ["scenario", "label", "writing_mode", "truncated", "words"]
    with open(answer_key_path, "w", encoding="utf-8", newline="\n") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(answer_key_rows)

    longest_words = 0
    longest_path: Path | None = None
    for out_file in sorted(results_path.rglob("step_*_out.md")):
        try:
            _, ans = _parse_step_output(out_file)
        except ValueError:
            ans = out_file.read_text(encoding="utf-8")
        w_count = count_words(ans)
        if w_count > longest_words or longest_path is None:
            longest_words = w_count
            longest_path = out_file

    print(f"Số bản trong phiếu: {total_versions}")
    if missing_chapters:
        print(f"Còn thiếu chapter.md ({len(missing_chapters)}): {', '.join(missing_chapters)}")
    else:
        print("Còn thiếu chapter.md: không")
    print(f"Số chương cụt: {truncated_count}")
    if longest_path is not None:
        print(f"Câu trả lời dài nhất: {longest_words} từ ({longest_path})")
    else:
        print("Câu trả lời dài nhất: 0 từ (chưa có step_*_out.md)")

    return 0


def _main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        prog="python -m experiments.compare_writing_modes",
        description="Công cụ chuẩn bị đầu vào, chuyển bước và tạo phiếu đọc mù cho GD1-NV04.",
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)
    subparsers.add_parser("make_inputs", help="Tạo step_1_in.md cho 6 tình huống × 3 cách")
    subparsers.add_parser("next_step", help="Tạo bước kế tiếp hoặc chapter.md và cập nhật metrics.csv")
    subparsers.add_parser("reading_sheet", help="Tạo phiếu đọc mù reading_sheet.md và answer_key.csv")

    args = parser.parse_args(argv)
    if args.subcommand == "make_inputs":
        make_inputs()
        return 0
    if args.subcommand == "next_step":
        return next_step()
    if args.subcommand == "reading_sheet":
        return reading_sheet()
    return 0


if __name__ == "__main__":
    sys.exit(_main())
