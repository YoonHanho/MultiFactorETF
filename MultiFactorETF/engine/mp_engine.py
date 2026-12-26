"""
Stage 3: MP(Model Portfolio) 자산배분 엔진.

3단계 결합 구조:
1단계 SAA: GBI 프로파일(투자성향 · 투자목적 · 투자기간) 기반 전략적 자산배분
2단계 TAA: MACRO 4축 점수 벡터 × 민감도 행렬 기반 전술적 자산배분 (버킷별 ±15%p 상한)
3단계 제약조건: IRP/DC 계좌 선택 시 위험자산(해외주식 + 국내주식) <= 70.0% 클리핑 후
              초과분을 국내채권·현금성에 재배분, 최종 합계 정확히 100.0% 보장
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np
import pandas as pd

from .gbi import GBIProfile

ASSET_BUCKETS: tuple[str, ...] = ("해외주식", "국내주식", "국내채권", "해외채권", "현금성")
RISKY_BUCKETS: tuple[str, ...] = ("해외주식", "국내주식")
SAFE_BUCKETS: tuple[str, ...] = ("국내채권", "해외채권", "현금성")
MACRO_AXES: tuple[str, ...] = ("growth", "liquidity", "credit", "market_factor")

# 1단계 SAA 기본 비중 (투자성향별, 합계 = 100.0)
_BASE_SAA_BY_RISK: dict[str, dict[str, float]] = {
    "공격형": {
        "해외주식": 55.0,
        "국내주식": 25.0,
        "국내채권": 10.0,
        "해외채권": 5.0,
        "현금성": 5.0,
    },
    "중립형": {
        "해외주식": 35.0,
        "국내주식": 20.0,
        "국내채권": 25.0,
        "해외채권": 10.0,
        "현금성": 10.0,
    },
    "안정형": {
        "해외주식": 15.0,
        "국내주식": 10.0,
        "국내채권": 40.0,
        "해외채권": 15.0,
        "현금성": 20.0,
    },
}

# 투자목적별 SAA 미세 조정 (%p, 합계 = 0.0)
_GOAL_SAA_SHIFT: dict[str, dict[str, float]] = {
    "자산증식": {"해외주식": 5.0, "국내주식": 0.0, "국내채권": -2.5, "해외채권": 0.0, "현금성": -2.5},
    "목적자금 마련": {"해외주식": -2.5, "국내주식": -2.5, "국내채권": 2.5, "해외채권": 0.0, "현금성": 2.5},
    "현금흐름/은퇴": {"해외주식": -5.0, "국내주식": 0.0, "국내채권": 2.5, "해외채권": 2.5, "현금성": 0.0},
}

# 투자기간별 SAA 미세 조정 (%p, 합계 = 0.0)
_HORIZON_SAA_SHIFT: dict[str, dict[str, float]] = {
    "3년 미만": {"해외주식": -5.0, "국내주식": -5.0, "국내채권": 5.0, "해외채권": 0.0, "현금성": 5.0},
    "3~7년": {"해외주식": 0.0, "국내주식": 0.0, "국내채권": 0.0, "해외채권": 0.0, "현금성": 0.0},
    "7년 이상": {"해외주식": 5.0, "국내주식": 2.5, "국내채권": -2.5, "해외채권": -2.5, "현금성": -2.5},
}

# 2단계 TAA: 5개 버킷 × 4개 MACRO 축 민감도 행렬 (%p per 1.0 macro score)
# 행: ASSET_BUCKETS, 열: (growth, liquidity, credit, market_factor)
_TAA_SENSITIVITY: dict[str, dict[str, float]] = {
    "해외주식": {"growth": 4.0, "liquidity": 4.0, "credit": 3.0, "market_factor": 3.5},
    "국내주식": {"growth": 3.0, "liquidity": 2.5, "credit": 2.0, "market_factor": 2.5},
    "국내채권": {"growth": -2.5, "liquidity": -1.5, "credit": -2.0, "market_factor": -2.0},
    "해외채권": {"growth": -2.0, "liquidity": -1.0, "credit": -1.5, "market_factor": -1.5},
    "현금성": {"growth": -2.5, "liquidity": -4.0, "credit": -1.5, "market_factor": -2.5},
}

_AXIS_LABELS_KO: dict[str, str] = {
    "growth": "성장",
    "liquidity": "유동성",
    "credit": "신용",
    "market_factor": "시장·팩터",
}

MAX_TAA_TILT_PP = 15.0
IRP_DC_MAX_RISKY_WEIGHT = 70.0


@dataclass(frozen=True)
class MPResult:
    """MP 자산배분 계산 결과."""

    mp_df: pd.DataFrame
    risky_weight: float
    safe_weight: float
    irp_cap_applied: bool
    macro_scores: dict[str, float]
    regime_label: str


def extract_macro_scores(macro_input: Mapping[str, Any]) -> tuple[dict[str, float], str]:
    """
    macro_latest.json 구조 또는 4축 점수 dict에서 정규화된 4축 점수(-2.0~+2.0)와 국면 라벨을 추출합니다.
    """
    regime_label = str(macro_input.get("regime_label", "사용자 What-If 시나리오"))
    raw_axes = macro_input.get("axes", macro_input)

    scores: dict[str, float] = {}
    for axis in MACRO_AXES:
        val = raw_axes.get(axis, 0.0)
        if isinstance(val, Mapping):
            val = val.get("score", 0.0)
        scores[axis] = float(np.clip(float(val), -2.0, 2.0))

    return scores, regime_label


def _normalize_to_100(weights: dict[str, float]) -> dict[str, float]:
    """음수 클리핑 후 합계가 정확히 100.0이 되도록 정규화합니다."""
    clipped = {k: max(0.0, float(weights[k])) for k in ASSET_BUCKETS}
    total = sum(clipped.values())
    if total <= 0.0:
        return {k: 100.0 / len(ASSET_BUCKETS) for k in ASSET_BUCKETS}
    return {k: (v / total) * 100.0 for k, v in clipped.items()}


def _compute_saa(profile: GBIProfile) -> dict[str, float]:
    """1단계: GBI 프로파일 기반 SAA 비중 산출 (합계 100.0%)."""
    base = _BASE_SAA_BY_RISK[profile.risk_profile]
    goal_shift = _GOAL_SAA_SHIFT[profile.goal]
    horizon_shift = _HORIZON_SAA_SHIFT[profile.horizon]

    raw = {
        b: base[b] + goal_shift[b] + horizon_shift[b]
        for b in ASSET_BUCKETS
    }
    return _normalize_to_100(raw)


def _compute_taa(macro_scores: dict[str, float]) -> tuple[dict[str, float], dict[str, str]]:
    """2단계: MACRO 4축 점수 벡터 × 민감도 행렬로 버킷별 TAA 조정폭(±15%p) 및 근거 산출."""
    raw_tilts: dict[str, float] = {}
    reasons: dict[str, str] = {}

    for bucket in ASSET_BUCKETS:
        sens = _TAA_SENSITIVITY[bucket]
        contributions = {
            axis: sens[axis] * macro_scores[axis]
            for axis in MACRO_AXES
        }
        tilt = float(np.clip(sum(contributions.values()), -MAX_TAA_TILT_PP, MAX_TAA_TILT_PP))
        raw_tilts[bucket] = tilt

        # 절대 기여도 상위 2개 축으로 간결한 조정근거 생성
        top_axes = sorted(
            contributions.items(),
            key=lambda kv: abs(kv[1]),
            reverse=True,
        )[:2]
        parts = [
            f"{_AXIS_LABELS_KO[ax]}({macro_scores[ax]:+.2f}) {contrib:+.1f}%p"
            for ax, contrib in top_axes
            if abs(contrib) >= 0.05
        ]
        reasons[bucket] = ", ".join(parts) if parts else "거시 중립 (조정 없음)"

    # 순수 상대 틸트가 되도록 평균 차감 (zero-sum centering)
    mean_tilt = sum(raw_tilts.values()) / len(ASSET_BUCKETS)
    centered = {
        b: float(np.clip(raw_tilts[b] - mean_tilt, -MAX_TAA_TILT_PP, MAX_TAA_TILT_PP))
        for b in ASSET_BUCKETS
    }
    return centered, reasons


def _round_weights_exact_100(
    weights: dict[str, float],
    enforce_irp_cap: bool,
) -> dict[str, float]:
    """소수점 2자리 반올림 후 합계 100.00% 및 IRP/DC 위험자산 <= 70.00%를 엄격히 보장합니다."""
    rounded = {b: round(max(0.0, weights[b]), 2) for b in ASSET_BUCKETS}

    # IRP/DC 반올림 초과 방지
    if enforce_irp_cap:
        risky_sum = round(sum(rounded[b] for b in RISKY_BUCKETS), 2)
        if risky_sum > IRP_DC_MAX_RISKY_WEIGHT:
            overshoot = round(risky_sum - IRP_DC_MAX_RISKY_WEIGHT, 2)
            largest_risky = max(RISKY_BUCKETS, key=lambda b: rounded[b])
            rounded[largest_risky] = round(rounded[largest_risky] - overshoot, 2)
            rounded["국내채권"] = round(rounded["국내채권"] + overshoot, 2)

    # 총합 100.00% 보정 (IRP/DC일 때는 안전자산 버킷에만 잔차 반영)
    residual = round(100.0 - sum(rounded.values()), 2)
    if abs(residual) > 0.0:
        target_pool = SAFE_BUCKETS if enforce_irp_cap else ASSET_BUCKETS
        anchor = max(target_pool, key=lambda b: rounded[b])
        rounded[anchor] = round(rounded[anchor] + residual, 2)

    return rounded


def build_mp_portfolio(
    profile: GBIProfile,
    macro_data: Mapping[str, Any],
) -> MPResult:
    """
    GBI 프로파일과 MACRO 4축 점수를 결합하여 5개 자산군 MP 비중을 산출합니다.

    Returns
    -------
    MPResult
        mp_df 컬럼: ['자산군', 'SAA비중', 'MACRO조정폭', '최종MP비중', '조정근거']
    """
    macro_scores, regime_label = extract_macro_scores(macro_data)

    # 1단계: SAA
    saa = _compute_saa(profile)

    # 2단계: TAA
    taa, reasons = _compute_taa(macro_scores)
    combined = _normalize_to_100({b: saa[b] + taa[b] for b in ASSET_BUCKETS})

    # 3단계: IRP/DC 위험자산 70% 상한 제약
    irp_cap_applied = False
    risky_sum = sum(combined[b] for b in RISKY_BUCKETS)
    if profile.is_irp_dc and risky_sum > IRP_DC_MAX_RISKY_WEIGHT:
        irp_cap_applied = True
        excess = risky_sum - IRP_DC_MAX_RISKY_WEIGHT
        scale = IRP_DC_MAX_RISKY_WEIGHT / risky_sum
        for b in RISKY_BUCKETS:
            combined[b] *= scale
            reasons[b] = f"{reasons[b]} | IRP/DC 위험자산 70% 상한 적용"

        # 초과분을 국내채권·현금성에 비례 재배분 (둘 다 0이면 60:40)
        redist_base = combined["국내채권"] + combined["현금성"]
        if redist_base > 0:
            bond_share = combined["국내채권"] / redist_base
            cash_share = combined["현금성"] / redist_base
        else:
            bond_share, cash_share = 0.6, 0.4

        combined["국내채권"] += excess * bond_share
        combined["현금성"] += excess * cash_share
        reasons["국내채권"] = f"{reasons['국내채권']} | IRP/DC 초과분 재배분(+{excess * bond_share:.1f}%p)"
        reasons["현금성"] = f"{reasons['현금성']} | IRP/DC 초과분 재배분(+{excess * cash_share:.1f}%p)"

    saa_rounded = _round_weights_exact_100(saa, enforce_irp_cap=False)
    mp_rounded = _round_weights_exact_100(combined, enforce_irp_cap=profile.is_irp_dc)

    rows = []
    for bucket in ASSET_BUCKETS:
        saa_w = saa_rounded[bucket]
        final_w = mp_rounded[bucket]
        delta_w = round(final_w - saa_w, 2)
        rows.append(
            {
                "자산군": bucket,
                "SAA비중": saa_w,
                "MACRO조정폭": delta_w,
                "최종MP비중": final_w,
                "조정근거": reasons[bucket],
            }
        )

    mp_df = pd.DataFrame(rows)
    final_risky = round(sum(mp_rounded[b] for b in RISKY_BUCKETS), 2)
    final_safe = round(sum(mp_rounded[b] for b in SAFE_BUCKETS), 2)

    return MPResult(
        mp_df=mp_df,
        risky_weight=final_risky,
        safe_weight=final_safe,
        irp_cap_applied=irp_cap_applied,
        macro_scores=macro_scores,
        regime_label=regime_label,
    )
