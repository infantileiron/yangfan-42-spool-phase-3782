"""对照记录（双机读数）换算模块别名，核心实现见 :mod:`src.business.encoder`。"""
from .encoder import (  # noqa: F401
    ConversionRegistry,
    ConversionVerdict,
    Pair,
    TOLERANCE_DEG,
    PAUSED_DECISION,
    build_registry,
    evaluate_conversion,
    fit_offset,
    partition_comparison_rows,
)

__all__ = [
    "ConversionRegistry", "ConversionVerdict", "Pair", "TOLERANCE_DEG",
    "PAUSED_DECISION", "build_registry", "evaluate_conversion", "fit_offset",
    "partition_comparison_rows",
]
