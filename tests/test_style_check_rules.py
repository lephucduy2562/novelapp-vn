"""Kiểm thử toàn bộ bộ luật kiểm văn: ca dương, ca âm, ngưỡng, tên cũ của luật."""

from __future__ import annotations

import unicodedata

import pytest

from app.style_check.checker import Rule, check_text, load_rules, resolve_rule

ALL_RULES = load_rules()
RULES_BY_ID = {rule.id: rule for rule in ALL_RULES}
RULES_WITH_APPLIES_WHEN = [rule for rule in ALL_RULES if rule.applies_when]

_ALL_WORLD_MODES: tuple[str, ...] = (
    "mundane_realistic",
    "martial_arts",
    "cultivation_qi_alchemy",
    "magic_supernatural_esoteric",
    "ghost_occult",
)


def _matching_profile(rule: Rule) -> dict[str, str]:
    aw = rule.applies_when or {}
    profile: dict[str, str] = {
        "cultural_sphere": "vn_indigenous",
        "temporal_era": "contemporary_modern",
        "world_rule_mode": "mundane_realistic",
        "narrative_pov": "third_limited",
    }
    for key in ("cultural_sphere", "temporal_era", "world_rule_mode", "narrative_pov"):
        vals = aw.get(key)
        if vals:
            profile[key] = vals[0]
    excluded = aw.get("exclude_world_rule_mode") or []
    if profile["world_rule_mode"] in excluded:
        profile["world_rule_mode"] = next(m for m in _ALL_WORLD_MODES if m not in excluded)
    return profile


def test_load_rules_metadata_and_cases():
    """5.2 & 5.3: Mọi luật đều nạp sạch, không trùng id, có error_code và >= 2 ca dương / >= 2 ca âm."""
    assert len(ALL_RULES) >= 47
    ids = [r.id for r in ALL_RULES]
    assert len(ids) == len(set(ids))
    for rule in ALL_RULES:
        assert rule.error_code and isinstance(rule.error_code, str)
        assert len(rule.positive_cases) >= 2, f"{rule.id} thiếu positive_cases (>= 2)"
        assert len(rule.negative_cases) >= 2, f"{rule.id} thiếu negative_cases (>= 2)"


POSITIVE_PARAMS = [
    (rule, idx, text)
    for rule in ALL_RULES
    for idx, text in enumerate(rule.positive_cases)
]

NEGATIVE_PARAMS = [
    (rule, idx, text)
    for rule in ALL_RULES
    for idx, text in enumerate(rule.negative_cases)
]


@pytest.mark.parametrize(
    "rule,case_idx,sample_text",
    POSITIVE_PARAMS,
    ids=[f"{r.id}_pos_{i}" for r, i, _ in POSITIVE_PARAMS],
)
def test_rule_positive_cases(rule: Rule, case_idx: int, sample_text: str):
    """5.2: Mọi ca dương của từng luật đều phải bắt đúng mã luật."""
    profile = _matching_profile(rule)
    report = check_text(sample_text, setting_profile=profile, rules=[rule])
    caught = {f.rule_id for f in report.findings}
    assert rule.id in caught, (
        f"Luật {rule.id} (case {case_idx}) không bắt được ca dương: {sample_text!r}"
    )


@pytest.mark.parametrize(
    "rule,case_idx,sample_text",
    NEGATIVE_PARAMS,
    ids=[f"{r.id}_neg_{i}" for r, i, _ in NEGATIVE_PARAMS],
)
def test_rule_negative_cases(rule: Rule, case_idx: int, sample_text: str):
    """5.2: Mọi ca âm của từng luật đều không được bắt mã luật đó."""
    profile = _matching_profile(rule)
    report = check_text(sample_text, setting_profile=profile, rules=[rule])
    caught = {f.rule_id for f in report.findings}
    assert rule.id not in caught, (
        f"Luật {rule.id} (case {case_idx}) bắt nhầm ca âm: {sample_text!r}"
    )


@pytest.mark.parametrize(
    "rule", RULES_WITH_APPLIES_WHEN, ids=[r.id for r in RULES_WITH_APPLIES_WHEN]
)
def test_rule_inactive_when_profile_missing(rule: Rule):
    """5.6: Luật có applies_when không chạy khi setting_profile=None."""
    sample_text = rule.positive_cases[0]
    report = check_text(sample_text, setting_profile=None, rules=[rule])
    assert all(f.rule_id != rule.id for f in report.findings), (
        f"Luật {rule.id} vẫn chạy khi setting_profile=None"
    )


@pytest.mark.parametrize(
    "rule_id,at_threshold_text,over_threshold_text,expected_hits",
    [
        (
            "SAO_001",
            "Mùi khói đặc quánh trong bếp cũ. Lớp sương cũng đặc quánh quanh hiên nhà.",
            "Mùi khói đặc quánh trong bếp. Lớp sương đặc quánh quanh hiên. Màn đêm đặc quánh bên ngoài.",
            3,
        ),
        (
            "SAO_002",
            "Ánh mắt anh sắc nhìn ra ngoài. Đôi mắt sâu thẳm nhìn theo.",
            "Ánh mắt anh sắc nhìn ra ngoài. Đôi mắt sâu thẳm nhìn theo. Đáy mắt chợt lóe lên.",
            3,
        ),
        (
            "NHIP_DUNG",
            "Bà ngừng một nhịp. " * 2 + "Ông xách cái nón ra cổng. " * 170,
            "Bà ngừng một nhịp. " * 3 + "Ông xách cái nón ra cổng. " * 170,
            3,
        ),
        (
            "SAO_005",
            "Sự im lặng bao trùm căn phòng gỗ.",
            "Sự im lặng bao trùm căn phòng gỗ. Khoảng lặng nặng nề trôi qua.",
            2,
        ),
    ],
    ids=["SAO_001", "SAO_002", "NHIP_DUNG", "SAO_005"],
)
def test_threshold_rules_at_and_above_threshold(
    rule_id: str,
    at_threshold_text: str,
    over_threshold_text: str,
    expected_hits: int,
):
    """5.3: Ngang ngưỡng không báo; vượt ngưỡng thì báo và liệt kê đủ số lần xuất hiện."""
    rule = RULES_BY_ID[rule_id]
    at_report = check_text(at_threshold_text, rules=[rule])
    assert at_report.findings == []

    over_report = check_text(over_threshold_text, rules=[rule])
    assert len(over_report.findings) == expected_hits
    assert all(f.rule_id == rule_id and f.severity == "observe" for f in over_report.findings)


@pytest.mark.parametrize(
    "rule_id,dialogue_text",
    [
        ("DICH_001", "“Bức thư được viết bởi một người bạn cũ của tôi.”"),
        ("NHIP_009_BLOCK", "“Hơn thế nữa, chúng ta cần đi ngay trong sáng nay.”"),
        ("KHUON_003", "“Tại sao ư? Vì cậu chưa hỏi kỹ trước khi đi.”"),
        ("RG_01_BLOCK", "“Nói cách khác, chuyện này không hề đơn giản.”"),
    ],
    ids=["DICH_001", "NHIP_009_BLOCK", "KHUON_003", "RG_01_BLOCK"],
)
def test_narration_only_rules_ignore_dialogue(rule_id: str, dialogue_text: str):
    """5.4: Các luật chỉ áp cho lời kể không bắt cụm nằm trong lời thoại."""
    rule = RULES_BY_ID[rule_id]
    report = check_text(dialogue_text, rules=[rule])
    assert report.findings == []


def test_old_rule_names_resolve_to_a_rule_that_lists_them():
    """Tên cũ ghi ở `aliases` vẫn tra ra luật; mã đã bỏ thì tra không thấy."""
    aliases = {alias for rule in ALL_RULES for alias in rule.aliases}
    assert aliases
    for alias in aliases:
        resolved = resolve_rule(alias)
        assert resolved is not None and alias in resolved.aliases
    for removed_id in ("NHIP_003", "NHIP_004", "NHIP_008", "CAM_005_CHAPTER", "BS_01"):
        assert resolve_rule(removed_id) is None


@pytest.mark.parametrize(
    "old_id,text,profile,should_catch",
    [
        ("CONV001", unicodedata.normalize("NFD", "Nó hít một ngụm khí lạnh."), None, True),
        ("CONV005", "Khoé miệng hắn cong lên một độ cong.", None, True),
        ("CONV008", "Mở tủ ra, chỉ thấy toàn quần áo cũ.", None, False),
        ("CONV008", "Chỉ thấy hắn rút kiếm ra ngay giữa sân.", None, True),
        ("MT001", "Nó bị phạt bởi vì đi học muộn mất rồi.", None, False),
        (
            "MT002",
            "Anh đóng cửa một cách thật nặng nề.",
            None,
            True,
        ),
        ("WRLD001", "Hắn cầm token đi vào cửa hàng cổ.", {"temporal_era": "pre_modern"}, False),
        ("WRLD004", "Thóc rơi vãi khắp sân gạch cũ.", {"temporal_era": "pre_modern"}, False),
        ("WRLD005", "Hắn là bạn cũ của ta từ nhỏ.", {"temporal_era": "pre_modern"}, False),
    ],
)
def test_v0_migration_key_cases(
    old_id: str,
    text: str,
    profile: dict[str, str] | None,
    should_catch: bool,
):
    """5.3: Đối chiếu hành vi các mã v0 chuyển tiếp (gồm cả ngưỡng mới)."""
    resolved = resolve_rule(old_id)
    assert resolved is not None
    report = check_text(text, setting_profile=profile, rules=[resolved])
    caught = any(f.rule_id == resolved.id for f in report.findings)
    assert caught == should_catch


def test_fix_round1_no_bs07_rule():
    """Sửa lần 1 (điểm 1): Không luật nào có error_code = 'BS-07'."""
    assert all(r.error_code != "BS-07" for r in ALL_RULES)
    assert "BS_07" not in RULES_BY_ID
    report = check_text("Mảnh vườn phía sau rộng gần hai ngàn mét vuông.")
    assert all(f.error_code != "BS-07" for f in report.findings)


def test_fix_round1_dich003_punctuation_and_compound_exceptions():
    """Sửa lần 1 (điểm 3): DICH-003 không vượt dấu câu và miễn 15 từ ghép theo 07."""
    rule = RULES_BY_ID["DICH_003"]

    safe_text = (
        "Trên bàn làm việc, Duy cắm cúi gõ bàn phím đến tận khuya. "
        "Anh nhân sự và người chấp sự cũ từng có tâm sự riêng khi xin việc, làm việc, chuyển việc."
    )
    assert check_text(safe_text, rules=[rule]).findings == []

    caught_text = (
        "Sự im lặng bao trùm căn phòng nhỏ hẹp. "
        "Sự lo lắng khiến cô đứng ngồi chẳng yên. "
        "Việc chờ đợi kéo dài mãi chưa dứt."
    )
    rep = check_text(caught_text, rules=[rule])
    assert len(rep.findings) == 3


def test_fix_round1_single_finding_per_error_code_and_position(tmp_path: Path):
    """Sửa lần 1 (điểm 5): Một vị trí và cùng mã lỗi chỉ giữ một phát hiện (ưu tiên mức cao hơn)."""
    # Cùng error_code và cùng vị trí nhưng một luật observe, một luật block -> giữ bản block
    from app.style_check.checker import load_rules as _load_rules_dir

    (tmp_path / "dup.toml").write_text(
        """
[[rule]]
id = "DUP_OBS"
error_code = "DUP-01"
severity = "observe"
kind = "phrase"
phrases = ["thử nghiệm"]
advice = "Mức quan sát."
bad_example = "Câu thử nghiệm."
good_example = "Câu bình thường."

[[rule]]
id = "DUP_BLK"
error_code = "DUP-01"
severity = "block"
kind = "phrase"
phrases = ["thử nghiệm"]
advice = "Mức chặn."
bad_example = "Câu thử nghiệm."
good_example = "Câu bình thường."
""",
        encoding="utf-8",
    )
    custom_rules = _load_rules_dir(tmp_path)
    custom_rep = check_text("Đây là câu thử nghiệm cho hai luật.", rules=custom_rules)
    assert len(custom_rep.findings) == 1
    assert custom_rep.findings[0].rule_id == "DUP_BLK"
    assert custom_rep.findings[0].severity == "block"


def test_fix_round2_ngke005_phrases():
    """Sửa lần 2 (điểm 1): NGKE-005 bỏ người đọc/độc giả/khán giả, giữ 'câu chuyện của chúng ta', 'như đã kể'."""
    rule = RULES_BY_ID["NGKE_005"]
    assert check_text("Khán giả vỗ tay vang cả hội trường lớn.", rules=[rule]).findings == []
    assert check_text("Người đọc mảnh giấy khẽ nhíu mày suy nghĩ.", rules=[rule]).findings == []
    assert check_text("Độc giả của tờ báo này rất tinh ý.", rules=[rule]).findings == []

    rep_hit = check_text("Như đã kể, hắn vốn không phải người dễ bỏ cuộc.", rules=[rule])
    assert len(rep_hit.findings) == 1
    assert rep_hit.findings[0].error_code == "NGKE-005"
    assert rep_hit.findings[0].severity == "block"


def test_fix_round2_clsf001_observe():
    """Sửa lần 2 (điểm 2): CLSF001 hạ từ block xuống observe, báo mọi lần, giữ id/error_code V0."""
    rule = RULES_BY_ID["CLSF001"]
    assert rule.severity == "observe"
    assert rule.error_code == "V0"
    assert not rule.threshold

    rep = check_text(rule.bad_example, rules=[rule])
    assert len(rep.findings) == 1
    assert rep.findings[0].rule_id == "CLSF001"
    assert rep.findings[0].error_code == "V0"
    assert rep.findings[0].severity == "observe"

    assert check_text("Cô gửi cho anh một nụ cười rất nhẹ.", rules=[rule]).findings == []


def test_fix_round2_ancient_time_excludes_mot():
    """Sửa lần 2 (điểm 3): BOI_ANCIENT_TIME_001 không nhận 'một' là số; các luật khác vẫn dùng <num> đủ."""
    rule = RULES_BY_ID["BOI_ANCIENT_TIME_001"]
    ancient = {"temporal_era": "pre_modern", "cultural_sphere": "vn_indigenous", "world_rule_mode": "mundane_realistic"}

    for safe_line in (
        "Nàng hành động không một phút giây chần chừ.",
        "Chỉ một giây sơ hở cũng đủ khiến đại sự hỏng bét.",
        "Hắn vung kiếm không một giây đắn đo trước địch thủ.",
        "Lòng nàng một phút nguôi ngoai nỗi nhớ quê nhà.",
    ):
        assert check_text(safe_line, setting_profile=ancient, rules=[rule]).findings == []

    for bad_line in (
        "Cả điện thờ im lặng 3 giây rồi mới vang lên tiếng bước chân.",
        "Đội kỵ binh chờ ba phút ngay trước cổng thành.",
        "Ván cờ kéo dài đúng hai mươi giây rồi phân thắng bại.",
    ):
        rep = check_text(bad_line, setting_profile=ancient, rules=[rule])
        assert len(rep.findings) == 1
        assert rep.findings[0].error_code == "BOI-001"

    # Luật khác dùng <num> (BOI_WEST_MEASURE_001) vẫn nhận 'một' bình thường
    west = {"temporal_era": "pre_modern", "cultural_sphere": "western_euro_american", "world_rule_mode": "mundane_realistic"}
    assert len(check_text("Hiệp sĩ tiến lên một trượng rồi rút kiếm.", setting_profile=west, rules=[RULES_BY_ID["BOI_WEST_MEASURE_001"]]).findings) == 1


