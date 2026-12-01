"""analyze 编排层：跨代换算接入、批次级暂停隔离与结果校验。"""
import pytest

from src.business.algorithm import analyze
from src.business.demo import comparison_demo_rows, legacy_rows, demo_rows
from src.services.executor import verify_result
from src.utils.csv_data import parse_csv, render_csv
from src.business.profile import PROFILE


def _phase_rows(rows):
    return parse_csv(render_csv(rows, [c["key"] for c in PROFILE["columns"]]), PROFILE["columns"])


def _comparison_rows(rows):
    return parse_csv(
        render_csv(rows, [c["key"] for c in PROFILE["comparison_columns"]]),
        PROFILE["comparison_columns"],
    )


def test_demo_legacy_scenario_gating_and_verification():
    phase = _phase_rows(legacy_rows())
    comparisons = _comparison_rows(comparison_demo_rows())
    result = verify_result(analyze(phase, 42, comparisons=comparisons))

    by_frame = {row["sample_id"]: row for row in result["rows"]}
    assert by_frame["PH-R12"]["decision"] == "待签复验窗口"
    assert by_frame["PH-R12"]["primary_wraps"] is True
    assert 355 <= by_frame["PH-R12"]["primary_center"] <= 359
    assert "12.4" in by_frame["PH-R12"]["conversion_used"] or "12.5" in by_frame["PH-R12"]["conversion_used"]
    assert by_frame["PH-R12"]["paused_batch_count"] == 0

    assert by_frame["PH-R13"]["decision"] == "暂停判定"
    assert by_frame["PH-R13"]["paused_batch_count"] == 4
    assert "两条路径" in by_frame["PH-R13"]["pause_reason"]

    assert by_frame["PH-R14"]["decision"] == "暂停判定"
    assert by_frame["PH-R14"]["paused_batch_count"] == 4
    assert "没有 PH-R14 第 E1 代" in by_frame["PH-R14"]["pause_reason"]

    paused_keys = {(item["frame"], item["batch"]) for item in result["paused_batches"]}
    assert len(paused_keys) == 8
    cards = {card["sample_id"]: card for card in result["cards"]}
    batch_status = {item["batch"]: item.get("status") for item in cards["PH-R13"]["by_batch"]}
    assert all(status == "paused" for status in batch_status.values())
    r12_batches = {item["batch"]: item for item in cards["PH-R12"]["by_batch"]}
    assert all(item.get("status") == "converted" for item in r12_batches.values())
    assert all(item["offset_deg"] is not None for item in r12_batches.values())


def test_analyze_accepts_comparison_rows_keyword_alias():
    phase = _phase_rows(legacy_rows())
    comparisons = _comparison_rows(comparison_demo_rows())
    result = analyze(phase, 42, comparison_rows=comparisons)
    assert {row["sample_id"]: row["decision"] for row in result["rows"]}["PH-R12"] == "待签复验窗口"


def test_without_comparisons_keeps_legacy_behavior():
    result = verify_result(analyze(demo_rows(), 42))
    by_frame = {row["sample_id"]: row for row in result["rows"]}
    assert by_frame["PH-R03"]["decision"] == "待签复验窗口"
    assert by_frame["PH-R03"]["primary_center"] == 357
    assert by_frame["PH-R07"]["decision"] == "复验故障组"
    assert by_frame["PH-R07"]["blind_share"] == 0.5
    assert by_frame["PH-R11"]["windows"] == 2
    assert all(row["pause_reason"] == "" for row in result["rows"])
    assert result["conversions"] == []
    assert result["paused_batches"] == []


def test_unmarked_phase_rows_are_current_even_when_comparisons_exist():
    # 对照里只有 PH-R12 的 E1 换算；主演示数据没有代次标记 → 全部按现用零位。
    phase = _phase_rows(demo_rows())
    comparisons = _comparison_rows(comparison_demo_rows())
    result = verify_result(analyze(phase, 42, comparisons=comparisons))
    assert all(row["paused_batch_count"] == 0 for row in result["rows"])
    assert all("未使用跨代换算" in row["conversion_used"] for row in result["rows"])


def test_result_rows_contain_export_columns():
    from src.services.exports import result_keys

    result = analyze(_phase_rows(legacy_rows()), 42, comparisons=_comparison_rows(comparison_demo_rows()))
    for row in result["rows"]:
        assert set(result_keys()).issubset(row)
        assert isinstance(row["conversion_used"], str) and row["conversion_used"]
        assert "pause_reason" in row
