"""端到端：对照记录导入 → 带换算计算 → 暂停 → 晚到记录重算 → 原单重试锁定快照。"""
from random import Random

from src.business.demo import comparison_demo_rows, legacy_rows, demo_rows, _pair_batch
from src.utils.csv_data import render_csv
from src.business.profile import PROFILE


def _csv(rows, columns=None):
    columns = columns or PROFILE["columns"]
    return render_csv(rows, [column["key"] for column in columns])


def _comparison_csv(rows):
    return _csv(rows, PROFILE["comparison_columns"])


def _submit_run(client, headers, dataset_id, parameter=42, comparison_id=None):
    body = {"dataset_id": dataset_id, "label": "跨代复验计算单", "parameter": parameter}
    if comparison_id is not None:
        body["comparison_id"] = comparison_id
    response = client.post("/api/runs", json=body, headers=headers)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def _drain():
    from src.services.executor import claim, execute

    for _ in range(20):
        job = claim()
        if job is None:
            break
        execute(job)


def _run_result(client, headers, run_id):
    response = client.get(f"/api/runs/{run_id}", headers=headers)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "succeeded", data.get("error")
    return data["result"]


def test_cross_generation_workflow_with_late_records_and_retry_pin(
    client, analyst_headers, reviewer_headers
):
    # 1) 导入旧代相位批（6 列，含 encoder_generation=E1）。
    phase_csv = _csv(legacy_rows())
    response = client.post(
        "/api/datasets", json={"name": "旧代复验批-API", "csv": phase_csv}, headers=analyst_headers
    )
    assert response.status_code == 200, response.text
    dataset_id = response.json()["id"]

    # 2) 导入第一版对照记录：含 PH-R12 可用、PH-R13 分歧，缺 PH-R14。
    comp_v1 = comparison_demo_rows()
    response = client.post(
        "/api/comparisons",
        json={"name": "双机对照-首版", "csv": _comparison_csv(comp_v1)},
        headers=analyst_headers,
    )
    assert response.status_code == 201, response.text
    comp1 = response.json()
    comp1_id, comp1_checksum = comp1["id"], comp1["checksum"]

    # 3) 提交带对照的计算单并同步执行 worker 任务。
    run1_id = _submit_run(client, analyst_headers, dataset_id, comparison_id=comp1_id)
    _drain()
    result1 = _run_result(client, analyst_headers, run1_id)
    frames1 = {row["sample_id"]: row for row in result1["rows"]}
    assert frames1["PH-R12"]["decision"] == "待签复验窗口"
    assert frames1["PH-R12"]["primary_wraps"] is True
    assert frames1["PH-R13"]["decision"] == "暂停判定"
    assert frames1["PH-R14"]["decision"] == "暂停判定"
    verdict_frames1 = {item["frame"] for item in result1["conversions"]}
    assert verdict_frames1 == {"PH-R12", "PH-R13"}
    assert {item["frame"] for item in result1["paused_batches"]} == {"PH-R13", "PH-R14"}

    # 领域结构化接口同样给出换算与暂停清单。
    domain = client.get(f"/api/domain/spool-recheck/{run1_id}", headers=analyst_headers)
    assert domain.status_code == 200
    domain_json = domain.json()
    assert len(domain_json["conversions"]) == 2
    r12_card = next(card for card in domain_json["frame_cards"] if card["sample_id"] == "PH-R12")
    assert r12_card["released"] is False  # 尚未签发
    r12_verdict = next(item for item in r12_card["conversions"] if item["from_generation"] == "E1")
    assert r12_verdict["usable"] is True
    assert r12_card["applied_conversions"][0]["kind"] == "converted"

    # 4) 复核员不能签发暂停架；可以签发已达标且换算可用的 PH-R12。
    blocked = client.post(
        f"/api/runs/{run1_id}/review",
        json={"decision": "approve", "samples": ["PH-R14"], "note": "PH-R14 对照缺失，不能签发"},
        headers=reviewer_headers,
    )
    assert blocked.status_code == 422
    approved = client.post(
        f"/api/runs/{run1_id}/review",
        json={"decision": "approve", "samples": ["PH-R12"], "note": "PH-R12 换算误差小于一度，同意签发"},
        headers=reviewer_headers,
    )
    assert approved.status_code == 201, approved.text
    domain_after = client.get(f"/api/domain/spool-recheck/{run1_id}", headers=analyst_headers).json()
    r12_card = next(card for card in domain_after["frame_cards"] if card["sample_id"] == "PH-R12")
    assert r12_card["released"] is True

    # 5) 晚到的 PH-R14 对照补齐，登记为新的对照版本（内容哈希不同）。
    rng = Random(20261203)
    comp_v2 = comp_v1 + _pair_batch(
        rng, "PH-R14", "E1", "E2", "PH-R14-CAL-F1", "拟合", 24, 0.0, (176, 288)
    ) + _pair_batch(
        rng, "PH-R14", "E1", "E2", "PH-R14-CAL-C1", "校验", 24, 0.0, (177, 286), pair_noise=0.2
    )
    response = client.post(
        "/api/comparisons",
        json={"name": "双机对照-补齐PH-R14", "csv": _comparison_csv(comp_v2)},
        headers=analyst_headers,
    )
    assert response.status_code == 201, response.text
    comp2 = response.json()
    assert comp2["id"] != comp1_id and comp2["checksum"] != comp1_checksum

    # 6) 基于原计算单重算待判批：新开计算单并采用补齐后的对照。
    recompute = client.post(
        f"/api/runs/{run1_id}/recompute", json={"comparison_id": comp2["id"]}, headers=analyst_headers
    )
    assert recompute.status_code == 202, recompute.text
    run2 = recompute.json()
    run2_id = run2["id"]
    assert run2["source_run_id"] == run1_id
    assert run2["comparison_id"] == comp2["id"]
    _drain()
    result2 = _run_result(client, analyst_headers, run2_id)
    frames2 = {row["sample_id"]: row for row in result2["rows"]}
    assert frames2["PH-R14"]["decision"] == "待签复验窗口"
    assert frames2["PH-R14"]["windows"] == 2
    assert frames2["PH-R14"]["blind_share"] == 1.0
    assert frames2["PH-R13"]["decision"] == "暂停判定"  # 坏换算仍然不可用
    assert {item["frame"] for item in result2["conversions"]} == {"PH-R12", "PH-R13", "PH-R14"}

    # 7) 重试原计算单：仍锁定首版对照快照，PH-R14 必须依旧暂停。
    retry = client.post(f"/api/runs/{run1_id}/retry", headers=analyst_headers)
    assert retry.status_code == 202, retry.text
    retried = retry.json()
    assert retried["comparison_id"] == comp1_id
    assert retried["comparison_snapshot"]["checksum"] == comp1_checksum
    assert retried["comparison_snapshot"]["row_count"] == len(comp_v1)
    _drain()
    result1_retry = _run_result(client, analyst_headers, run1_id)
    frames1_retry = {row["sample_id"]: row for row in result1_retry["rows"]}
    assert frames1_retry["PH-R14"]["decision"] == "暂停判定"
    assert {item["frame"] for item in result1_retry["conversions"]} == {"PH-R12", "PH-R13"}

    # 原单结果 CSV 导出包含换算/暂停列。
    csv_export = client.get(f"/api/runs/{run1_id}/csv", headers=analyst_headers)
    assert csv_export.status_code == 200
    header = csv_export.text.lstrip("﻿").splitlines()[0]
    assert "conversion_used" in header and "pause_reason" in header

    # 8) 审计留痕。
    audit = client.get("/api/audit", headers=analyst_headers)
    actions = {event["action"] for event in audit.json()}
    assert "comparison_imported" in actions
    assert "run_retried" in actions
    assert "run_recomputed" in actions


def test_recompute_without_comparison_uses_latest(client, analyst_headers):
    phase_csv = _csv(legacy_rows())
    dataset_id = client.post(
        "/api/datasets", json={"name": "旧代复验批-最新对照", "csv": phase_csv}, headers=analyst_headers
    ).json()["id"]
    comp_csv = _comparison_csv(comparison_demo_rows() + _pair_batch(
        Random(7), "PH-R14", "E1", "E2", "PH-R14-CAL-F1", "拟合", 20, 0.0, (176, 288)
        ) + _pair_batch(
        Random(8), "PH-R14", "E1", "E2", "PH-R14-CAL-C1", "校验", 20, 0.0, (176, 288)
        ))
    comp_id = client.post(
        "/api/comparisons", json={"name": "双机对照-完整版", "csv": comp_csv}, headers=analyst_headers
    ).json()["id"]
    run_id = _submit_run(client, analyst_headers, dataset_id, comparison_id=None)
    # 没有对照的首单：所有 E1 旧代批都暂停。
    _drain()
    result = _run_result(client, analyst_headers, run_id)
    assert all(row["decision"] == "暂停判定" for row in result["rows"])

    rec = client.post(f"/api/runs/{run_id}/recompute", json={}, headers=analyst_headers)
    assert rec.status_code == 202, rec.text
    assert rec.json()["comparison_id"] == comp_id  # 默认取最新对照版本
    _drain()
    result2 = _run_result(client, analyst_headers, rec.json()["id"])
    frames = {row["sample_id"]: row for row in result2["rows"]}
    assert frames["PH-R12"]["decision"] == "待签复验窗口"
    assert frames["PH-R14"]["decision"] == "待签复验窗口"
    assert frames["PH-R13"]["decision"] == "暂停判定"


def test_five_column_legacy_csv_still_imports_and_runs(client, analyst_headers):
    original_header = ["sample_id", "frame", "batch", "split", "phase_deg"]
    csv_text = render_csv(demo_rows(), original_header)
    response = client.post(
        "/api/datasets", json={"name": "原始五列CSV", "csv": csv_text}, headers=analyst_headers
    )
    assert response.status_code == 200, response.text
    dataset_id = response.json()["id"]
    run_id = _submit_run(client, analyst_headers, dataset_id, parameter=42)
    _drain()
    result = _run_result(client, analyst_headers, run_id)
    frames = {row["sample_id"]: row for row in result["rows"]}
    assert frames["PH-R03"]["decision"] == "待签复验窗口"
    assert frames["PH-R07"]["decision"] == "复验故障组"
    assert frames["PH-R11"]["windows"] == 2


def test_comparison_csv_requires_both_machine_readings(client, analyst_headers):
    bad = (
        "measure_id,frame,from_generation,to_generation,batch,role,old_phase_deg,current_phase_deg,note\n"
        "X1,PH-X,E1,E2,B1,拟合,100,\n"
    )
    response = client.post(
        "/api/comparisons", json={"name": "坏对照", "csv": bad}, headers=analyst_headers
    )
    assert response.status_code == 422


def test_viewer_cannot_import_comparisons(client, viewer_headers):
    response = client.post(
        "/api/comparisons",
        json={"name": "x", "csv": "measure_id,frame,from_generation,batch,old_phase_deg,current_phase_deg\n"},
        headers=viewer_headers,
    )
    assert response.status_code == 403
