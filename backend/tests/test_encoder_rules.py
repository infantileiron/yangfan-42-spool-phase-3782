"""圆周偏移拟合与一度门槛裁定的纯业务规则测试。"""
import math

import pytest

from src.business.encoder import (
    PAUSED_DECISION,
    ConversionRegistry,
    apply_offset,
    circular_distance,
    circular_mean_deg,
    evaluate_conversion,
    fit_offset,
    normalize_generation,
    partition_comparison_rows,
    wrap360,
)


def test_circular_distance_across_zero():
    assert circular_distance(359, 1) == 2
    assert circular_distance(350, 2) == 12
    assert circular_distance(0, 180) == 180
    assert circular_distance(45, 450) == 45  # 450° ≡ 90°


def test_circular_mean_wraps_around_zero():
    assert abs(circular_mean_deg([358, 2]) - 0) < 1e-9
    assert abs(circular_mean_deg([350, 352]) - 351) < 1e-9


def test_fit_offset_recovers_negative_shift_across_zero():
    # 现用 = 旧 - 8（即 +352 mod 360）
    pairs = [(10, 2), (100, 92), (350, 342), (1, 353)]
    fit = fit_offset(pairs)
    assert fit is not None
    assert abs(fit.offset_deg - 352.0) < 1e-9
    assert fit.max_error_deg == 0.0
    assert apply_offset((10, 350), fit.offset_deg) == (2.0, 342.0)


def test_tolerance_boundary_is_inclusive():
    # 拟合路径为 0；校验批每个测次误差恰好 1°，路径差也恰好 1° → 仍可用。
    verdict = evaluate_conversion(
        "F1", "E1", "E2",
        fit_pairs=[(0, 0), (10, 10)],
        check_pairs=[(0, 1), (10, 11)],
        tolerance_deg=1.0,
    )
    assert verdict.usable is True
    assert verdict.path_gap_deg == pytest.approx(1.0)
    assert verdict.check_max_error_deg == pytest.approx(1.0)
    assert verdict.reasons == []


def test_error_over_one_degree_pauses():
    verdict = evaluate_conversion(
        "F1", "E1", "E2",
        fit_pairs=[(0, 0), (10, 10)],
        check_pairs=[(0, 1.5), (10, 11.5)],
    )
    assert verdict.usable is False
    assert any("误差" in reason and "1°" in reason for reason in verdict.reasons)


def test_path_gap_over_one_degree_pauses():
    # 拟合一字偏移 0；整批路径偏移 2°，两路径相差 2° > 1°。
    verdict = evaluate_conversion(
        "F2", "E1", "E2",
        fit_pairs=[{"old_phase_deg": 0, "current_phase_deg": 0},
                   {"old_phase_deg": 10, "current_phase_deg": 10}],
        check_pairs=[(0, 2), (10, 12), (20, 22)],
    )
    assert verdict.usable is False
    assert verdict.path_gap_deg == pytest.approx(2.0, abs=1e-9)
    assert any("两条路径" in reason for reason in verdict.reasons)


def test_missing_fit_records_is_unusable():
    verdict = evaluate_conversion("F3", "E1", "E2", fit_pairs=[], check_pairs=[(0, 1)])
    assert verdict.usable is False
    assert any("缺少同一测次的双机拟合读数" in reason for reason in verdict.reasons)


def test_no_check_records_falls_back_to_same_batch():
    verdict = evaluate_conversion(
        "F4", "E1", "E2",
        fit_pairs=[(10, 22), (11, 23)],  # 恒定 +12
    )
    assert verdict.usable is True
    assert verdict.check_source == "same_batch"
    assert verdict.offset_deg == pytest.approx(12.0, abs=1e-9)


def test_partition_by_role_and_reserved_batch():
    rows = [
        {"measure_id": "a1", "frame": "F", "from_generation": "E1", "to_generation": "E2",
         "batch": "CAL-F", "role": "拟合", "old_phase_deg": 10, "current_phase_deg": 22},
        {"measure_id": "c1", "frame": "F", "from_generation": "E1", "to_generation": "E2",
         "batch": "CAL-CHECK", "role": "校验", "old_phase_deg": 10, "current_phase_deg": 22},
    ]
    groups = partition_comparison_rows(rows)
    group = groups[("F", "E1")]
    assert len(group.fit_pairs) == 1 and len(group.check_pairs) == 1
    registry = ConversionRegistry.from_rows(rows)
    resolution = registry.adjudicate("F", "E1", "B-V1")
    assert resolution.kind == "converted"
    assert resolution.offset_deg == pytest.approx(12.0, abs=1e-9)


def test_unmarked_multi_batch_reserves_last_batch():
    rows = []
    for batch, delta in (("B1", 5.0), ("B2", 5.0)):
        for i in range(4):
            rows.append({
                "measure_id": f"{batch}-{i}", "frame": "F", "from_generation": "E1",
                "batch": batch, "old_phase_deg": float(i * 20),
                "current_phase_deg": wrap360(i * 20 + delta),
            })
    groups = partition_comparison_rows(rows)
    group = groups[("F", "E1")]
    assert group.fit_batch == "B1" and group.check_batch == "B2"
    assert len(group.fit_pairs) == 4 and len(group.check_pairs) == 4


def test_registry_missing_conversion_pauses():
    registry = ConversionRegistry()
    resolution = registry.adjudicate("F-X", "E1", "PX-V1")
    assert resolution.kind == "paused"
    assert "没有 F-X 第 E1 代" in resolution.reason
    assert PAUSED_DECISION == "暂停判定"


def test_unmarked_generation_is_current():
    registry = ConversionRegistry()
    assert registry.adjudicate("F", None).kind == "current"
    assert registry.adjudicate("F", "现用").kind == "current"
    assert normalize_generation(" current ") is None


def test_multi_generation_chain_composes_offsets():
    rows = []
    # E1 -> E2 偏移 10；E2 -> E3 偏移 20（各批配对严格恒定）
    for i, (old, cur) in enumerate([(0, 10), (30, 40)]):
        rows.append({"measure_id": f"e12-{i}", "frame": "F", "from_generation": "E1",
                     "to_generation": "E2", "batch": "C1", "role": "拟合",
                     "old_phase_deg": old, "current_phase_deg": cur})
    for i, (old, cur) in enumerate([(0, 20), (30, 50)]):
        rows.append({"measure_id": f"e23-{i}", "frame": "F", "from_generation": "E2",
                     "to_generation": "E3", "batch": "C2", "role": "拟合",
                     "old_phase_deg": old, "current_phase_deg": cur})
    registry = ConversionRegistry.from_rows(rows)
    assert registry.current_generation("F") == "E3"
    assert registry.adjudicate("F", "E3").kind == "current"
    resolution = registry.adjudicate("F", "E1", "B")
    assert resolution.kind == "converted"
    assert resolution.offset_deg == pytest.approx(30.0, abs=1e-9)
    assert len(resolution.verdicts) == 2


def test_verdict_report_is_json_friendly():
    verdict = evaluate_conversion("F", "E1", "E2", fit_pairs=[(1, 2), (3, 4)])
    report = verdict.report()
    import json
    json.dumps(report, ensure_ascii=False, allow_nan=False)
    assert report["usable"] is True
    assert "可用，已跨代接用" in report["description"]
