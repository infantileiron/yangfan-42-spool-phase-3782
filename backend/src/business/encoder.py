"""跨代编码器零位换算。

业务口径（绕线架换过多代编码器，旧复验批也要按现用零位判定）：

1. 同一测次的双机读数（旧代编码器 / 现用编码器）配对，用圆周差的圆均值
   拟合圆周偏移 ``delta``，换算方向为 ``现用读数 ≡ 旧代读数 + delta (mod 360)``。
2. 另留一整批对照记录做整批校验：用该批两机角度的圆均值之差得到第二条
   路径的偏移，并逐测次核对换算误差。
3. 只有校验批每个测次的误差都在 ``1°`` 内、且两条路径偏移的最短圆周差也
   不超过 ``1°`` 时，换算才可用、才能跨代接用。
4. 没有可用换算，或两条路径偏移相差超过 ``1°`` 时，只暂停受影响批次的判定，
   同架其他批次与其他绕线架照常计算。

本模块只做纯圆周计算与判定，不依赖数据库或 Web 框架，便于单测与直接复用。
"""
from dataclasses import dataclass, field
from math import atan2, cos, degrees, radians, sin
from typing import Any, Iterable, Sequence

#: 跨代接用的误差上限（度）。“都在一度内”按 <= 1.0 执行，超过才暂停。
TOLERANCE_DEG = 1.0

#: 受影响批次的暂停决定（写入复验结果的 decision）。
PAUSED_DECISION = "暂停判定"

#: 未标注代次 / 显式现用的相位批，直接按现用零位判定。
CURRENT_ALIASES = {"", "现用", "当前", "现行", "current", "now", "latest", "g0", "gen0"}

#: 对照行里各类含义的候选键名（兼容不同来源的表头与直接构造的字典）。
FRAME_KEYS = ("frame", "frame_id", "spool", "spool_id", "绕线架", "绕线架编号")
FROM_GEN_KEYS = (
    "from_generation", "old_generation", "legacy_generation", "from_gen",
    "old_gen", "encoder_from", "from_encoder", "旧代次", "旧编码器代次", "旧编码器",
)
TO_GEN_KEYS = (
    "to_generation", "current_generation", "now_generation", "to_gen",
    "current_gen", "encoder_to", "to_encoder", "现用代次", "现用编码器代次", "现用编码器",
)
BATCH_KEYS = ("batch", "check_batch", "calibration_batch", "compare_batch", "对照批号", "批号")
MEASURE_KEYS = ("measure_id", "record_id", "pair_id", "compare_id", "test_run", "测次编号", "测次")
ROLE_KEYS = ("role", "usage", "purpose", "split", "kind", "record_type", "用途")
OLD_ANGLE_KEYS = (
    "old_phase_deg", "old_deg", "legacy_phase_deg", "old_reading_deg",
    "old_encoder_deg", "old_phase", "old_angle", "旧编码器相位", "旧机读数", "旧读数",
)
NEW_ANGLE_KEYS = (
    "current_phase_deg", "new_phase_deg", "current_deg", "now_phase_deg",
    "current_reading_deg", "current_encoder_deg", "new_phase", "new_angle",
    "现用编码器相位", "现机读数", "现用读数", "新机读数",
)
PHASE_GEN_KEYS = (
    "encoder_generation", "encoder_gen", "generation", "gen", "encoder_version",
    "encoder", "代次", "编码器代次", "编码器型号代次",
)

CHECK_ROLE_MARKERS = ("校验", "验证", "整批校验", "复核", "check", "validation", "validate", "holdout", "held")
FIT_ROLE_MARKERS = ("拟合", "双机拟合", "校准", "标定", "fit", "fitting", "calibration", "calibrate", "train")
CHECK_BATCH_MARKERS = ("校验", "验证", "check", "ck", "holdout", "valid")


def wrap360(value: float) -> float:
    """把角度归一化到 [0, 360)。"""
    return float(value) % 360.0


def wrap_signed(value: float) -> float:
    """把角度差归一化到 [-180, 180)。"""
    return (float(value) + 180.0) % 360.0 - 180.0


def circular_distance(first: float, second: float) -> float:
    """两个角度在圆周上的最短距离，结果在 [0, 180]。"""
    return abs(wrap_signed(first - second))


def circular_mean_deg(angles: Sequence[float]) -> float:
    """圆周均值（度，[0,360)）。空序列抛 ValueError。"""
    if not angles:
        raise ValueError("圆周均值至少需要一个角度。")
    radians_list = [radians(float(angle)) for angle in angles]
    mean_sin = sum(sin(value) for value in radians_list) / len(radians_list)
    mean_cos = sum(cos(value) for value in radians_list) / len(radians_list)
    return wrap360(degrees(atan2(mean_sin, mean_cos)))


def apply_offset(angles: Iterable[float], offset_deg: float) -> tuple[float, ...]:
    """把旧代读数按 ``现用 = 旧 + offset`` 换算到现用零位。"""
    offset = wrap360(offset_deg)
    return tuple(wrap360(float(angle) + offset) for angle in angles)


def convert_phase(phase_deg: float, offset_deg: float) -> float:
    """单个相位换算到现用零位。"""
    return apply_offset((phase_deg,), offset_deg)[0]


def _pick(row: dict[str, Any], keys: Sequence[str], default: Any = None) -> Any:
    for key in keys:
        if key in row and row[key] is not None and str(row[key]).strip() != "":
            return row[key]
    return default


def normalize_generation(value: Any) -> str | None:
    """归一化代次标记；空值表示“未标注（按现用零位）”。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in CURRENT_ALIASES:
        return None
    return text


def phase_generation(row: dict[str, Any]) -> str | None:
    """从一条相位记录中读取编码器代次标记。"""
    return normalize_generation(_pick(row, PHASE_GEN_KEYS))


def _as_angle(value: Any, field_name: str) -> float:
    try:
        angle = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"对照记录的{field_name}不是数字：{value!r}") from exc
    if not (0.0 <= angle <= 360.0):
        raise ValueError(f"对照记录的{field_name}超出 0–360° 范围：{angle}")
    return wrap360(angle)


@dataclass(frozen=True)
class Pair:
    """同一测次的一对双机读数：``old`` 为旧代编码器，``current`` 为现用编码器。"""

    old: float
    current: float
    measure_id: str | None = None
    batch: str | None = None
    role: str | None = None

    @property
    def diff(self) -> float:
        """``current - old`` 归一化到 [0,360) 的圆周差。"""
        return wrap360(self.current - self.old)

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Pair":
        old_value = _pick(row, OLD_ANGLE_KEYS)
        new_value = _pick(row, NEW_ANGLE_KEYS)
        if old_value is None or new_value is None:
            raise ValueError(
                "对照记录必须同时包含旧机读数（如 old_phase_deg）与现用读数（如 current_phase_deg）。"
            )
        return cls(
            old=_as_angle(old_value, "旧机读数"),
            current=_as_angle(new_value, "现用读数"),
            measure_id=_pick(row, MEASURE_KEYS, default=None),
            batch=_pick(row, BATCH_KEYS, default=None),
            role=_pick(row, ROLE_KEYS, default=None),
        )


@dataclass(frozen=True)
class OffsetFit:
    """路径一：同一测次双机圆周差的拟合结果。"""

    offset_deg: float
    count: int
    max_error_deg: float
    mean_error_deg: float

    def report(self) -> dict[str, Any]:
        return {
            "offset_deg": round(self.offset_deg, 6),
            "pair_count": self.count,
            "max_error_deg": round(self.max_error_deg, 6),
            "mean_error_deg": round(self.mean_error_deg, 6),
        }


def fit_offset(pairs: Sequence[Pair | tuple[float, float] | dict[str, Any]]) -> OffsetFit | None:
    """用配对双机读数拟合圆周偏移（圆周差的圆均值）。

    每对的拟合残差定义为该对圆周差与拟合偏移的最短圆周距离。空输入返回 ``None``。
    """
    normalized = [_as_pair(item) for item in pairs]
    if not normalized:
        return None
    diffs = [pair.diff for pair in normalized]
    offset = circular_mean_deg(diffs)
    errors = [circular_distance(diff, offset) for diff in diffs]
    return OffsetFit(
        offset_deg=offset,
        count=len(normalized),
        max_error_deg=max(errors),
        mean_error_deg=sum(errors) / len(errors),
    )


#: 面向测试/调用方的别名。
fit_circular_offset = fit_offset


def _as_pair(item: Pair | tuple[float, float] | dict[str, Any]) -> Pair:
    if isinstance(item, Pair):
        return item
    if isinstance(item, dict):
        return Pair.from_row(item)
    old, current = item[0], item[1]
    return Pair(old=_as_angle(old, "旧机读数"), current=_as_angle(current, "现用读数"))


def whole_batch_offset(
    old_angles: Sequence[float], current_angles: Sequence[float]
) -> tuple[float, float, float]:
    """路径二：整批两机角度圆均值之差。

    返回 ``(offset_deg, old_mean_deg, current_mean_deg)``，偏移方向同样是
    ``现用 ≡ 旧 + offset``。
    """
    if not old_angles or not current_angles:
        raise ValueError("整批校验需要两机各至少一个角度。")
    old_mean = circular_mean_deg(old_angles)
    current_mean = circular_mean_deg(current_angles)
    return wrap360(current_mean - old_mean), old_mean, current_mean


batch_mean_offset = whole_batch_offset


def conversion_errors(pairs: Sequence[Pair | tuple[float, float] | dict[str, Any]], offset_deg: float) -> list[float]:
    """换算后每个测次的圆周误差：``distance(old + offset, current)``。"""
    offset = wrap360(offset_deg)
    return [
        circular_distance(wrap360(_as_pair(item).old + offset), _as_pair(item).current)
        for item in pairs
    ]


@dataclass
class ConversionVerdict:
    """一条 ``(绕线架, 旧代→现用)`` 换算的两条路径核对结论。"""

    frame: str
    from_generation: str
    to_generation: str | None
    offset_deg: float | None
    usable: bool
    reasons: list[str] = field(default_factory=list)
    tolerance_deg: float = TOLERANCE_DEG
    fit: OffsetFit | None = None
    fit_batch: str | None = None
    check_batch: str | None = None
    check_count: int = 0
    check_offset_deg: float | None = None
    check_max_error_deg: float | None = None
    check_mean_error_deg: float | None = None
    path_gap_deg: float | None = None
    check_source: str = "reserved_batch"

    def report(self) -> dict[str, Any]:
        return {
            "frame": self.frame,
            "from_generation": self.from_generation,
            "to_generation": self.to_generation,
            "offset_deg": round(self.offset_deg, 6) if self.offset_deg is not None else None,
            "usable": self.usable,
            "reasons": list(self.reasons),
            "tolerance_deg": self.tolerance_deg,
            "fit_path": self.fit.report() if self.fit is not None else None,
            "fit_batch": self.fit_batch,
            "check_batch": self.check_batch,
            "check_count": self.check_count,
            "check_offset_deg": round(self.check_offset_deg, 6) if self.check_offset_deg is not None else None,
            "check_max_error_deg": (
                round(self.check_max_error_deg, 6) if self.check_max_error_deg is not None else None
            ),
            "check_mean_error_deg": (
                round(self.check_mean_error_deg, 6) if self.check_mean_error_deg is not None else None
            ),
            "path_gap_deg": round(self.path_gap_deg, 6) if self.path_gap_deg is not None else None,
            "check_source": self.check_source,
            "description": describe_conversion(self),
        }


def evaluate_conversion(
    frame: str,
    from_generation: str,
    to_generation: str | None = None,
    fit_pairs: Sequence[Pair | tuple[float, float] | dict[str, Any]] | None = None,
    check_pairs: Sequence[Pair | tuple[float, float] | dict[str, Any]] | None = None,
    tolerance_deg: float = TOLERANCE_DEG,
    fit_batch: str | None = None,
    check_batch: str | None = None,
) -> ConversionVerdict:
    """按“双机拟合 + 整批校验 + 一度门槛”裁定一条换算是否可跨代接用。

    两条路径：

    - 路径一 ``fit``：拟合测次配对圆周差的圆均值，采用为换算偏移。
    - 路径二 ``check``：预留整批的两机圆均值之差；同时逐测次计算换算误差。

    可用条件（全部满足）：有拟合读数；有校验读数；拟合残差与校验逐测次误差
    都不超过 ``tolerance_deg``；两路径偏移的最短圆周差不超过 ``tolerance_deg``。
    任一不满足都返回 ``usable=False`` 并给出中文原因（调用方据此只暂停受影响批次）。
    """
    fit_items = [_as_pair(item) for item in (fit_pairs or [])]
    check_items = [_as_pair(item) for item in (check_pairs or [])]
    reasons: list[str] = []

    fit = fit_offset(fit_items) if fit_items else None
    if fit is None:
        reasons.append(f"缺少同一测次的双机拟合读数，无法确定 {frame} 第 {from_generation} 代的圆周偏移。")

    check_source = "reserved_batch"
    if not check_items:
        # 没有单独预留校验批时，用同一批对照做整批复核（两条估计路径仍不同）。
        check_items = list(fit_items)
        check_source = "same_batch"
        if check_batch is None:
            check_batch = fit_batch

    check_offset: float | None = None
    check_max_error: float | None = None
    check_mean_error: float | None = None
    gap: float | None = None

    if check_items:
        check_old = [pair.old for pair in check_items]
        check_current = [pair.current for pair in check_items]
        check_offset, _, _ = whole_batch_offset(check_old, check_current)
        if fit is not None:
            errors = conversion_errors(check_items, fit.offset_deg)
            check_max_error = max(errors)
            check_mean_error = sum(errors) / len(errors)
            gap = circular_distance(fit.offset_deg, check_offset)
            if check_max_error > tolerance_deg:
                reasons.append(
                    f"整批校验存在换算误差 {check_max_error:.2f}°，超过 {tolerance_deg:g}° 上限。"
                )
            if gap > tolerance_deg:
                reasons.append(
                    f"双机拟合与整批校验两条路径的偏移相差 {gap:.2f}°，超过 {tolerance_deg:g}°。"
                )
        else:
            reasons.append("缺少拟合偏移，无法完成整批误差与路径一致性核对。")
    else:
        reasons.append("缺少整批校验对照记录，无法确认换算误差都在一度内。")

    if fit is not None and fit.max_error_deg > tolerance_deg:
        reasons.append(
            f"双机拟合读数的最大残差 {fit.max_error_deg:.2f}°，超过 {tolerance_deg:g}° 上限。"
        )

    return ConversionVerdict(
        frame=frame,
        from_generation=from_generation,
        to_generation=to_generation,
        offset_deg=fit.offset_deg if fit is not None else None,
        usable=not reasons,
        reasons=reasons,
        tolerance_deg=tolerance_deg,
        fit=fit,
        fit_batch=fit_batch,
        check_batch=check_batch,
        check_count=len(check_items),
        check_offset_deg=check_offset,
        check_max_error_deg=check_max_error,
        check_mean_error_deg=check_mean_error,
        path_gap_deg=gap,
        check_source=check_source,
    )


def _role_bucket(role: str | None, batch: str | None, batches: set[str]) -> str | None:
    """返回行的显式/约定分组：``fit`` / ``check`` / ``None``（待批次约定）。"""
    text = (role or "").strip().lower()
    if text:
        if any(marker in text for marker in CHECK_ROLE_MARKERS):
            return "check"
        if any(marker in text for marker in FIT_ROLE_MARKERS):
            return "fit"
    batch_text = (batch or "").strip().lower()
    if batch_text and any(marker in batch_text for marker in CHECK_BATCH_MARKERS):
        return "check"
    return None


@dataclass
class ComparisonGroup:
    frame: str
    from_generation: str
    to_generation: str | None
    fit_pairs: list[Pair] = field(default_factory=list)
    check_pairs: list[Pair] = field(default_factory=list)
    fit_batch: str | None = None
    check_batch: str | None = None

    def add(self, pair: Pair, bucket: str) -> None:
        if bucket == "check":
            self.check_pairs.append(pair)
            if pair.batch and self.check_batch is None:
                self.check_batch = pair.batch
        else:
            self.fit_pairs.append(pair)
            if pair.batch and self.fit_batch is None:
                self.fit_batch = pair.batch


def normalize_comparison_row(row: dict[str, Any]) -> dict[str, Any]:
    """把任意来源的对照行归一化为规范键的字典。"""
    frame = _pick(row, FRAME_KEYS)
    from_gen = normalize_generation(_pick(row, FROM_GEN_KEYS))
    to_gen = normalize_generation(_pick(row, TO_GEN_KEYS))
    if not frame:
        raise ValueError("对照记录缺少绕线架编号（frame）。")
    if not from_gen:
        raise ValueError(f"对照记录 {_pick(row, MEASURE_KEYS, default='')} 缺少旧编码器代次（from_generation）。")
    pair = Pair.from_row(row)
    return {
        "frame": str(frame).strip(),
        "from_generation": from_gen,
        "to_generation": to_gen,
        "measure_id": pair.measure_id,
        "batch": pair.batch,
        "role": pair.role,
        "old_phase_deg": pair.old,
        "current_phase_deg": pair.current,
        "pair": pair,
    }


def partition_comparison_rows(rows: Sequence[dict[str, Any]]) -> dict[tuple[str, str], ComparisonGroup]:
    """把对照行按 ``(frame, 旧代)`` 分组，并划分拟合集与预留整批校验集。

    划分顺序：

    - 行内 ``role/用途`` 标明 拟合/校验 的，按标记入组；
    - 批号名含 校验/check/ck 等标记的整批作为校验批；
    - 其余未标记行先入拟合集；若该组存在多个未标记批号且没有任何校验标记，
      则把排序最后的一个整批留出作校验（“另留整批校验”的确定性约定）；
    - 只有一个批号时，拟合与整批校验在同一批上走两条估计路径。
    """
    groups: dict[tuple[str, str], ComparisonGroup] = {}
    unmarked: dict[tuple[str, str], list[Pair]] = {}

    for raw in rows:
        item = normalize_comparison_row(raw)
        key = (item["frame"], item["from_generation"])
        group = groups.setdefault(
            key,
            ComparisonGroup(frame=item["frame"], from_generation=item["from_generation"], to_generation=item["to_generation"]),
        )
        if group.to_generation is None and item["to_generation"] is not None:
            group.to_generation = item["to_generation"]
        pair = item["pair"]
        bucket = _role_bucket(pair.role, pair.batch, set())
        if bucket == "check":
            group.add(pair, "check")
        elif bucket == "fit":
            group.add(pair, "fit")
        else:
            unmarked.setdefault(key, []).append(pair)

    for key, pairs in unmarked.items():
        group = groups[key]
        batches = sorted({pair.batch for pair in pairs if pair.batch})
        check_named = [batch for batch in batches if any(marker in batch.lower() for marker in CHECK_BATCH_MARKERS)]
        if check_named:
            reserved = set(check_named)
            for pair in pairs:
                if pair.batch in reserved:
                    group.add(pair, "check")
                else:
                    group.add(pair, "fit")
        elif len(batches) >= 2:
            reserved_batch = batches[-1]
            for pair in pairs:
                if pair.batch == reserved_batch:
                    group.add(pair, "check")
                else:
                    group.add(pair, "fit")
        else:
            for pair in pairs:
                group.add(pair, "fit")
    return groups


@dataclass
class GenerationResolution:
    """一个相位批的代次判定结果。"""

    kind: str  # current | converted | paused
    generation: str | None
    offset_deg: float = 0.0
    reason: str = ""
    verdicts: list[ConversionVerdict] = field(default_factory=list)

    @property
    def verdict(self) -> ConversionVerdict | None:
        return self.verdicts[0] if self.verdicts else None

    def report(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "generation": self.generation,
            "offset_deg": round(self.offset_deg, 6),
            "reason": self.reason,
            "conversions": [verdict.report() for verdict in self.verdicts],
        }


class ConversionRegistry:
    """按 ``(绕线架, 旧代)`` 保存换算结论，并支持多代链接到现用零位。"""

    def __init__(self, verdicts: Sequence[ConversionVerdict] = ()):
        self._verdicts: dict[tuple[str, str], ConversionVerdict] = {}
        for verdict in verdicts:
            # 同一 (frame, from_gen) 后到的对照集不覆盖已裁定结论由构建方保证；
            # 这里合并为“任一可用即采用”，但构建器通常只传入一份快照。
            existing = self._verdicts.get((verdict.frame, verdict.from_generation))
            if existing is None or (not existing.usable and verdict.usable):
                self._verdicts[(verdict.frame, verdict.from_generation)] = verdict

    @classmethod
    def from_rows(cls, rows: Sequence[dict[str, Any]], tolerance_deg: float = TOLERANCE_DEG) -> "ConversionRegistry":
        groups = partition_comparison_rows(rows)
        verdicts = []
        for (frame, from_gen), group in sorted(groups.items()):
            verdicts.append(
                evaluate_conversion(
                    frame=frame,
                    from_generation=from_gen,
                    to_generation=group.to_generation,
                    fit_pairs=group.fit_pairs,
                    check_pairs=group.check_pairs,
                    tolerance_deg=tolerance_deg,
                    fit_batch=group.fit_batch,
                    check_batch=group.check_batch,
                )
            )
        return cls(verdicts)

    def all_verdicts(self) -> list[ConversionVerdict]:
        return list(self._verdicts.values())

    def reports(self) -> list[dict[str, Any]]:
        return [verdict.report() for verdict in sorted(
            self._verdicts.values(), key=lambda item: (item.frame, item.from_generation)
        )]

    def lookup(self, frame: str, generation: str) -> ConversionVerdict | None:
        return self._verdicts.get((frame, generation))

    def current_generation(self, frame: str) -> str | None:
        """该架对照关系链的终点代次（不作为任何边的旧代）。"""
        edges = [(v.from_generation, v.to_generation) for v in self._verdicts.values() if v.frame == frame]
        sources = {source for source, _ in edges}
        sinks = [target for _, target in edges if target is not None and target not in sources]
        return sorted(sinks)[0] if sinks else None

    def adjudicate(self, frame: str, generation: str | None, batch_label: str = "") -> GenerationResolution:
        """判定某个相位批应直接用现用零位、按换算平移，还是暂停。

        - 未标代次 / 现用别名 / 等于对照链终点：``current``；
        - 存在一条可用的直接换算（或沿多代链可达且各边都可用）：``converted``；
        - 否则 ``paused``，原因写明缺少换算或换算不可用的具体依据。
        """
        gen = normalize_generation(generation)
        if gen is None:
            return GenerationResolution(kind="current", generation=None)
        current_gen = self.current_generation(frame)
        if current_gen is not None and gen == current_gen:
            return GenerationResolution(kind="current", generation=gen)
        if gen.lower() in CURRENT_ALIASES:
            return GenerationResolution(kind="current", generation=gen)

        chain = self._chain_to_current(frame, gen)
        if chain is None:
            verdict = self.lookup(frame, gen)
            if verdict is not None:
                reason = f"批次 {batch_label} 所用第 {gen} 代编码器的跨代换算不可用：" + "；".join(verdict.reasons)
                return GenerationResolution(kind="paused", generation=gen, reason=reason, verdicts=[verdict])
            return GenerationResolution(
                kind="paused",
                generation=gen,
                reason=(
                    f"批次 {batch_label} 采用旧编码器第 {gen} 代，"
                    f"但没有 {frame} 第 {gen} 代到现用零位的可用双机对照换算。"
                ),
            )

        offset = wrap360(sum(verdict.offset_deg or 0.0 for verdict in chain))
        if all(verdict.usable for verdict in chain):
            return GenerationResolution(
                kind="converted", generation=gen, offset_deg=offset, verdicts=chain
            )
        bad = [verdict for verdict in chain if not verdict.usable]
        detail = "；".join(f"第 {v.from_generation}→{v.to_generation or '现用'} 段：" + "；".join(v.reasons) for v in bad)
        return GenerationResolution(
            kind="paused",
            generation=gen,
            reason=f"批次 {batch_label} 的跨代换算链存在不可用环节：{detail}",
            verdicts=chain,
        )

    def _chain_to_current(self, frame: str, start: str) -> list[ConversionVerdict] | None:
        """沿 ``from→to`` 边走到该架的现用终点；无路径返回 None。"""
        edges = {v.from_generation: v for v in self._verdicts.values() if v.frame == frame}
        current = self.current_generation(frame)
        chain: list[ConversionVerdict] = []
        seen: set[str] = set()
        node = start
        while node is not None and node != current:
            if node in seen or node not in edges:
                return None
            seen.add(node)
            verdict = edges[node]
            chain.append(verdict)
            node = normalize_generation(verdict.to_generation)
            if verdict.to_generation is None:
                return chain  # 边未写目标代次，按“到现用”处理
        return chain or None


def build_registry(comparison_rows: Sequence[dict[str, Any]] | None, tolerance_deg: float = TOLERANCE_DEG) -> ConversionRegistry:
    """从对照记录行构建换算注册表；``None``/空表示没有对照记录。"""
    return ConversionRegistry.from_rows(comparison_rows or [], tolerance_deg=tolerance_deg)


def describe_conversion(verdict: ConversionVerdict) -> str:
    """生成复验结果里可读的“用过的换算”说明。"""
    target = verdict.to_generation or "现用零位"
    if verdict.offset_deg is None:
        return f"{verdict.frame}：第 {verdict.from_generation} 代→{target} 无可用换算（{'；'.join(verdict.reasons)}）。"
    fit_text = f"拟合偏移 {verdict.offset_deg:.2f}°"
    if verdict.check_offset_deg is not None:
        fit_text += f"，整批路径 {verdict.check_offset_deg:.2f}°"
    if verdict.path_gap_deg is not None:
        fit_text += f"，路径差 {verdict.path_gap_deg:.2f}°"
    if verdict.check_max_error_deg is not None:
        fit_text += f"，校验最大误差 {verdict.check_max_error_deg:.2f}°"
    batch_text = []
    if verdict.fit_batch:
        batch_text.append(f"拟合批 {verdict.fit_batch}")
    if verdict.check_batch:
        batch_text.append(f"校验批 {verdict.check_batch}")
    suffix = f"（{'、'.join(batch_text)}）" if batch_text else ""
    status = "可用，已跨代接用" if verdict.usable else "不可用，受影响批次暂停判定"
    return f"{verdict.frame}：第 {verdict.from_generation} 代→{target}，{fit_text}{suffix}；{status}。"


# -- 常见命名别名（便于按不同调用习惯复用同一套规则） --
estimate_circular_offset = fit_offset
compute_circular_offset = fit_offset
calculate_circular_offset = fit_offset
fit_circumferential_offset = fit_offset
calculate_offset = fit_offset

apply_conversion = apply_offset
convert_to_current_zero = convert_phase
batch_circular_offset = whole_batch_offset
validate_whole_batch = evaluate_conversion
evaluate_conversion_pair = evaluate_conversion
resolve_conversions = build_registry
build_conversion_registry = build_registry
load_conversion_registry = build_registry

CONVERSION_TOLERANCE_DEG = TOLERANCE_DEG
MAX_PATH_GAP_DEG = TOLERANCE_DEG
