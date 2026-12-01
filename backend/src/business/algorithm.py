from dataclasses import replace

from .density import CONCENTRATION, CircularDensity
from .dispatch import frame_card
from .encoder import (
    PAUSED_DECISION,
    ConversionRegistry,
    apply_offset,
    build_registry,
    describe_conversion,
)
from .observations import group_angles
from .windows import find_windows


def _conversion_text(applied):
    """汇总一架架实际采用的换算，写入结果列。"""
    if not applied:
        return "全部批次均按现用零位计量，未使用跨代换算。"
    parts = []
    seen = set()
    for resolution in applied:
        for verdict in resolution.verdicts:
            text = describe_conversion(verdict)
            if text not in seen:
                seen.add(text)
                parts.append(text)
    return " ".join(parts)


def analyze(rows, parameter, comparisons=None, comparison_rows=None, **_extra):
    """拟合相位窗并逐批判定。

    ``rows`` 为相位记录；``comparisons``（或 ``comparison_rows``）为同一测次
    双机对照记录。未提供对照时，所有批次按现有口径直接计算，保持旧行为。
    旧代批次只有在存在“误差与路径差都在一度内”的可用换算时才平移到现用
    零位参与计算；否则仅该批进入暂停清单，不影响同架其他批次与其他架。
    """
    comparison_data = comparisons if comparisons is not None else comparison_rows
    registry = comparison_data if isinstance(comparison_data, ConversionRegistry) else build_registry(comparison_data)

    output = []
    cards = []
    paused_batches = []
    total_converted_batches = 0

    for frame, groups in sorted(group_angles(rows).items()):
        prepared = {"参考": [], "复验": []}
        batch_meta = {}
        frame_paused = []
        applied = []

        for split_label in ("参考", "复验"):
            for batch in groups[split_label]:
                resolution = registry.adjudicate(frame, batch.generation, batch_label=batch.batch)
                if resolution.kind == "current":
                    prepared_batch = batch
                    batch_meta[batch.batch] = {
                        "generation": batch.generation or "现用",
                        "status": "current",
                        "offset_deg": 0.0,
                    }
                elif resolution.kind == "converted":
                    prepared_batch = replace(batch, angles=apply_offset(batch.angles, resolution.offset_deg))
                    batch_meta[batch.batch] = {
                        "generation": batch.generation,
                        "status": "converted",
                        "offset_deg": round(resolution.offset_deg, 6),
                        "conversion": resolution.report(),
                    }
                    applied.append(resolution)
                    total_converted_batches += 1
                else:
                    entry = {
                        "frame": frame,
                        "split": split_label,
                        "batch": batch.batch,
                        "generation": resolution.generation,
                        "size": len(batch.angles),
                        "decision": PAUSED_DECISION,
                        "reason": resolution.reason,
                        "conversion": resolution.report(),
                    }
                    frame_paused.append(entry)
                    paused_batches.append(entry)
                    batch_meta[batch.batch] = {
                        "generation": batch.generation,
                        "status": "paused",
                        "offset_deg": None,
                        "coverage": None,
                        "pause_reason": resolution.reason,
                    }
                    continue
                prepared[split_label].append(prepared_batch)

        training = [angle for batch in prepared["参考"] for angle in batch.angles]
        model = CircularDensity(training)
        windows = find_windows(model, parameter) if training else []
        row, card = frame_card(frame, prepared["复验"], windows, model, batch_meta=batch_meta)

        paused_recheck = [item for item in frame_paused if item["split"] == "复验"]
        paused_reference = [item for item in frame_paused if item["split"] == "参考"]

        # 把被暂停的复验批追加到逐批明细，明确“只暂停受影响批次”。
        for item in paused_recheck:
            card["by_batch"].append({
                "batch": item["batch"], "size": item["size"], "coverage": None,
                "generation": item["generation"], "status": "paused",
                "offset_deg": None, "pause_reason": item["reason"],
            })

        if paused_recheck and not prepared["复验"]:
            row["decision"] = PAUSED_DECISION
            row["reason"] = "受影响复验批缺少可用跨代换算，暂停判定：" + "；".join(
                f"{item['batch']}（第 {item['generation']} 代）{item['reason']}" for item in paused_recheck
            )
        elif paused_recheck:
            row["reason"] = row["reason"] + "；另有旧代复验批暂停判定：" + "、".join(
                f"{item['batch']}（第 {item['generation']} 代）" for item in paused_recheck
            )
        if paused_reference and not prepared["参考"] and row["decision"] != PAUSED_DECISION:
            row["decision"] = PAUSED_DECISION
            row["reason"] = "参考组均为不可换算的旧代批次，无法建立现用零位窗口，暂停判定：" + "；".join(
                f"{item['batch']}（第 {item['generation']} 代）{item['reason']}" for item in paused_reference
            )

        if applied:
            row["conversion_used"] = _conversion_text(applied)
        elif frame_paused:
            row["conversion_used"] = "无满足一度门槛的可用跨代换算，受影响批次暂停判定（具体原因见 pause_reason 与卡片）。"
        else:
            row["conversion_used"] = "全部批次均按现用零位计量，未使用跨代换算。"
        row["pause_reason"] = "；".join(dict.fromkeys(item["reason"] for item in frame_paused))
        row["paused_batch_count"] = len(frame_paused)

        card["conversions"] = [verdict.report() for verdict in registry.all_verdicts() if verdict.frame == frame]
        card["applied_conversions"] = [resolution.report() for resolution in applied]
        card["paused_batches"] = frame_paused
        card["batch_meta"] = batch_meta

        output.append(row)
        cards.append(card)

    passed = sum(row["decision"] == "待签复验窗口" for row in output)
    paused_frame_count = sum(row["decision"] == PAUSED_DECISION for row in output)
    summary = f"{len(output)} 台绕线架，{passed} 台进入复验窗口签发。"
    if paused_frame_count or paused_batches:
        summary += f"{paused_frame_count} 台含暂停判定批次，共 {len(paused_batches)} 个受影响批次暂停。"

    notes = [
        "角度根据编码器原点计量；0° 与 360° 代表同一相位。",
        "窗口供复验班安排测次，模型来自模拟试验，不能作为绕线架控制器的运行参数。",
    ]
    if comparison_data:
        notes.append(
            "旧代批次按同一测次双机读数拟合圆周偏移，并另留整批校验；"
            "换算误差与两路径偏移差均不超过 1° 才跨代接用，否则仅暂停受影响批次。"
        )

    return {
        "summary": summary,
        "rows": output,
        "metrics": [
            {"label": "von Mises 核浓度", "value": CONCENTRATION},
            {"label": "绕线架", "value": len(output)},
            {"label": "待签绕线架", "value": passed},
            {"label": "首选窗口跨零的绕线架", "value": sum(row["primary_wraps"] for row in output)},
            {"label": "跨代换算批次", "value": total_converted_batches},
            {"label": "暂停判定批次", "value": len(paused_batches)},
            {"label": "暂停判定绕线架", "value": paused_frame_count},
        ],
        "notes": notes,
        "cards": cards,
        "window_width": parameter,
        "conversions": registry.reports(),
        "paused_batches": paused_batches,
    }
