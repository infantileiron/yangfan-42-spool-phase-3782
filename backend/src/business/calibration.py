"""编码器校准/跨代换算模块别名，核心实现见 :mod:`src.business.encoder`。"""
from .encoder import (  # noqa: F401
    ConversionRegistry,
    ConversionVerdict,
    OffsetFit,
    Pair,
    TOLERANCE_DEG,
    build_registry,
    evaluate_conversion,
    fit_circular_offset,
    fit_offset,
    whole_batch_offset,
)

__all__ = [
    "ConversionRegistry", "ConversionVerdict", "OffsetFit", "Pair", "TOLERANCE_DEG",
    "build_registry", "evaluate_conversion", "fit_circular_offset", "fit_offset",
    "whole_batch_offset",
]
