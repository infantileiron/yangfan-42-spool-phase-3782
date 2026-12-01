from .windows import coverage

MIN_HOLDOUT = 0.65
MAX_COVERAGE_SHIFT = 0.25
MIN_BATCH_RATE = 0.5


def frame_card(frame, batches, windows, model, batch_meta=None):
    """生成单架绕线架的结果行与明细卡。

    ``batch_meta`` 可选，按批号提供 ``generation/status/offset_deg`` 等跨代
    换算信息，会并入 ``by_batch`` 明细。``batches`` 只包含当前可判定的复验批
    （已换算或本就按现用零位计量）；被暂停的批次由调用方另行追加。
    """
    batch_meta = batch_meta or {}
    mass = sum(window.mass for window in windows)
    total = sum(len(batch.angles) for batch in batches)
    checks = [{
        "batch": batch.batch, "size": len(batch.angles),
        "coverage": coverage(batch.angles, windows) if windows else 0.0,
        **(batch_meta.get(batch.batch) or {}),
    } for batch in batches]
    blind = sum(item["coverage"] * item["size"] for item in checks) / total if total else 0.0
    if not windows:
        action, reason = "重采基准", "参考组未发现达标相位窗口"
    elif total == 0:
        action, reason = "暂停判定", "没有可按现用零位判定的复验批（受影响批次已暂停）"
    elif blind < MIN_HOLDOUT or min(item["coverage"] for item in checks) < MIN_BATCH_RATE:
        action, reason = "复验故障组", "独立复验或单批命中不足"
    elif abs(blind - mass) > MAX_COVERAGE_SHIFT:
        action, reason = "复验故障组", "模型概率与复验占比相差超限"
    else:
        action, reason = "待签复验窗口", "总命中、单批命中及概率差均达标"
    primary = windows[0] if windows else None
    row = {
        "sample_id": frame, "windows": len(windows), "mass": round(mass, 6),
        "blind_share": round(blind, 6), "blind_count": total,
        "primary_center": primary.center if primary else None,
        "primary_wraps": primary.wraps if primary else False,
        "decision": action, "reason": reason,
    }
    card = {
        **row,
        "windows_detail": [window.report() for window in windows],
        "by_batch": [{**item, "coverage": round(item["coverage"], 6)} for item in checks],
        "phase_grid": [
            {"phase_deg": angle, "density_per_radian": round(float(model.pdf(angle)), 6)}
            for angle in range(0, 360, 10)
        ],
    }
    return row, card
