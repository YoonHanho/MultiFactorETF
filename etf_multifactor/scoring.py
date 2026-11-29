"""
ETF 멀티팩터 스코어링 및 4개 자산군 그룹별 순위 산출 엔진.

주요 기능:
1. 4가지 모델(기본형/공격형/안정형/장기형) 선택 시 영역별 비중을 자동 반영하여
   15개 지표의 최종 가중치(합계=100%)를 동적 계산
2. 평가방향(높을수록 우수 / 낮을수록 우수 / 0에 수렴할수록 우수)에 따른 백분위 정규화 (0~100점)
3. 결측치 처리 전략(동적 재가중 / 중립값 50점 / 0점) 및 데이터 충실도(유효가중치비율) 산출
4. 4개 그룹(국내주식, 해외주식, 국내채권, 해외채권)별 종합순위 및 종합순위퍼센트 계산
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .config import (
    FACTOR_SPECS,
    FactorSpec,
    ScoringConfig,
    get_model_factor_weights,
    resolve_model_name,
)

logger = logging.getLogger(__name__)


def _percentile_score(series: pd.Series, direction: str) -> pd.Series:
    """
    단일 지표 시리즈를 평가방향에 맞춰 백분위 점수(0~100)로 변환합니다.

    - higher_is_better: 값이 클수록 100점에 가까움
    - lower_is_better: 값이 작을수록 100점에 가까움
    - closer_to_zero: 절대값(|x|)이 0에 가까울수록 100점에 가까움
    """
    numeric = pd.to_numeric(series, errors="coerce")
    if numeric.notna().sum() == 0:
        return pd.Series(np.nan, index=series.index, dtype=float)

    if direction == "higher_is_better":
        return numeric.rank(ascending=True, pct=True, method="average") * 100.0
    if direction == "lower_is_better":
        return numeric.rank(ascending=False, pct=True, method="average") * 100.0
    if direction == "closer_to_zero":
        return numeric.abs().rank(ascending=False, pct=True, method="average") * 100.0

    raise ValueError(f"알 수 없는 평가방향입니다: {direction}")


def _apply_exclusion_filters(df: pd.DataFrame, cfg: ScoringConfig) -> pd.DataFrame:
    """
    분석 제외 조건을 적용합니다.
    1) 최종일 기준 시가총액 50억 미만 제외 (cfg.min_market_cap)
    2) 최근 1개월 일평균 거래량 100 미만 제외 (cfg.min_avg_volume_1m)
    3) (선택) 그룹별 시가총액·거래대금 하위 N% 제외 (cfg.exclude_bottom_liquidity_pct)
    """
    before = len(df)
    keep_mask = pd.Series(True, index=df.index)

    # 절대 기준 제외 조건 (시총 50억 미만, 1개월 일평균 거래량 100 미만)
    if cfg.min_market_cap > 0 and "시가총액" in df.columns:
        keep_mask &= pd.to_numeric(df["시가총액"], errors="coerce").fillna(-np.inf) >= cfg.min_market_cap
    if cfg.min_avg_volume_1m > 0 and "일평균거래량_1개월" in df.columns:
        keep_mask &= (
            pd.to_numeric(df["일평균거래량_1개월"], errors="coerce").fillna(-np.inf)
            >= cfg.min_avg_volume_1m
        )

    filtered = df.loc[keep_mask].copy().reset_index(drop=True)
    if len(filtered) < before:
        logger.info(
            "절대 유동성/규모 제외 조건 적용 (시총>=%.1f억, 1M거래량>=%.0f): %d종목 -> %d종목",
            cfg.min_market_cap,
            cfg.min_avg_volume_1m,
            before,
            len(filtered),
        )

    # 선택적 상대 기준 제외 조건 (그룹별 하위 N%)
    if cfg.exclude_bottom_liquidity_pct > 0 and not filtered.empty:
        rel_mask = pd.Series(True, index=filtered.index)
        for _, grp in filtered.groupby("그룹", dropna=False):
            if "시가총액" in grp.columns and grp["시가총액"].notna().any():
                mcap_cut = grp["시가총액"].quantile(cfg.exclude_bottom_liquidity_pct)
                rel_mask.loc[grp.index] &= grp["시가총액"].fillna(-np.inf) >= mcap_cut
            if "일평균거래대금_1개월" in grp.columns and grp["일평균거래대금_1개월"].notna().any():
                val_cut = grp["일평균거래대금_1개월"].quantile(cfg.exclude_bottom_liquidity_pct)
                rel_mask.loc[grp.index] &= grp["일평균거래대금_1개월"].fillna(-np.inf) >= val_cut
        before_rel = len(filtered)
        filtered = filtered.loc[rel_mask].copy().reset_index(drop=True)
        logger.info(
            "저유동성 하위 %.1f%% 제외 적용: %d종목 -> %d종목",
            cfg.exclude_bottom_liquidity_pct * 100.0,
            before_rel,
            len(filtered),
        )

    return filtered


def _compute_factor_percentiles(
    df: pd.DataFrame,
    specs: tuple[FactorSpec, ...],
    normalize_by_group: bool,
) -> pd.DataFrame:
    """14개 지표에 대해 백분위 점수 컬럼('백분위_<지표명>')을 생성합니다."""
    pct_df = pd.DataFrame(index=df.index)

    for spec in specs:
        col = spec.column
        if col not in df.columns:
            pct_df[f"백분위_{col}"] = np.nan
            continue

        if normalize_by_group and "그룹" in df.columns:
            # 4개 자산군 그룹별로 백분위 정규화 (주식 vs 채권 스케일 왜곡 방지)
            pct_df[f"백분위_{col}"] = df.groupby("그룹", group_keys=False)[col].apply(
                lambda s, d=spec.direction: _percentile_score(s, d)
            )
        else:
            # 전체 유니버스 기준 백분위 정규화
            pct_df[f"백분위_{col}"] = _percentile_score(df[col], spec.direction)

    return pct_df


def calculate_multifactor_score(
    master_df: pd.DataFrame,
    model_name: str = "기본형",
    config: ScoringConfig | None = None,
) -> pd.DataFrame:
    """
    ETF Score 마스터 DataFrame을 입력받아 지정된 모델 유형의 멀티팩터 종합점수와
    4개 그룹별 순위를 계산하여 반환합니다.

    Parameters
    ----------
    master_df : pd.DataFrame
        Step 4에서 생성된 ETF 마스터 DataFrame
    model_name : str
        스코어링 모델 유형 ('기본형', '공격형', '안정형', '장기형' 또는 영문 별칭)
    config : ScoringConfig | None
        세부 스코어링 설정 (None이면 기본 설정 사용)

    Returns
    -------
    pd.DataFrame
        원본 마스터 컬럼 + 지표별 백분위 + 5개 평가영역 점수 + 종합점수 + 그룹별 종합순위/퍼센트
    """
    resolved_model = resolve_model_name(model_name)
    cfg = config or ScoringConfig(model_name=resolved_model)

    df = master_df.copy()
    if "그룹" not in df.columns:
        df["그룹"] = df["기초시장분류"].astype(str).str.strip() + df["기초자산분류"].astype(str).str.strip()

    # 제외 조건 적용 (시총 50억 미만, 1개월 일평균 거래량 100 미만, 선택적 하위 N% 필터)
    df = _apply_exclusion_filters(df, cfg)

    # 1. 모델별 14개 지표 최종 가중치 자동 산출 (합계 = 1.0)
    factor_weights = get_model_factor_weights(resolved_model)

    # 2. 지표별 백분위 점수 계산 (0~100)
    pct_df = _compute_factor_percentiles(
        df=df,
        specs=FACTOR_SPECS,
        normalize_by_group=cfg.normalize_by_group,
    )

    # 3. 5개 평가영역별 소계 점수(0~100) 및 종합점수(0~100) 계산
    categories = ("수익성", "안정성", "효율성", "유동성", "분산도")
    category_scores: dict[str, pd.Series] = {}

    for category in categories:
        cat_specs = [s for s in FACTOR_SPECS if s.category == category]
        cat_cols = [f"백분위_{s.column}" for s in cat_specs]
        cat_w = np.array([factor_weights[s.column] for s in cat_specs], dtype=float)
        cat_w = cat_w / cat_w.sum()  # 영역 내 합계 1.0

        values = pct_df[cat_cols].to_numpy(dtype=float)
        valid_mask = ~np.isnan(values)

        if cfg.missing_strategy == "reweight":
            weighted_sum = np.nansum(values * cat_w, axis=1)
            valid_w_sum = (valid_mask * cat_w).sum(axis=1)
            score_arr = np.divide(
                weighted_sum,
                valid_w_sum,
                out=np.full_like(weighted_sum, np.nan, dtype=float),
                where=valid_w_sum > 0,
            )
        elif cfg.missing_strategy == "neutral":
            filled = np.where(valid_mask, values, 50.0)
            score_arr = (filled * cat_w).sum(axis=1)
        else:  # zero
            filled = np.where(valid_mask, values, 0.0)
            score_arr = (filled * cat_w).sum(axis=1)

        category_scores[f"점수_{category}"] = pd.Series(np.round(score_arr, 2), index=df.index)

    # 전체 14개 지표 가중합으로 종합점수 계산
    all_cols = [f"백분위_{s.column}" for s in FACTOR_SPECS]
    all_w = np.array([factor_weights[s.column] for s in FACTOR_SPECS], dtype=float)
    all_values = pct_df[all_cols].to_numpy(dtype=float)
    all_valid = ~np.isnan(all_values)
    valid_weight_ratio = (all_valid * all_w).sum(axis=1)

    if cfg.missing_strategy == "reweight":
        raw_total = np.nansum(all_values * all_w, axis=1)
        total_score = np.where(
            valid_weight_ratio >= cfg.min_valid_weight_ratio,
            raw_total / np.where(valid_weight_ratio > 0, valid_weight_ratio, 1.0),
            np.nan,
        )
    elif cfg.missing_strategy == "neutral":
        filled_all = np.where(all_valid, all_values, 50.0)
        total_score = np.where(
            valid_weight_ratio >= cfg.min_valid_weight_ratio,
            (filled_all * all_w).sum(axis=1),
            np.nan,
        )
    else:  # zero
        filled_all = np.where(all_valid, all_values, 0.0)
        total_score = np.where(
            valid_weight_ratio >= cfg.min_valid_weight_ratio,
            (filled_all * all_w).sum(axis=1),
            np.nan,
        )

    # 결과 DataFrame 조합
    result = pd.concat([df, pct_df.round(2)], axis=1)
    result["모델유형"] = resolved_model
    for col_name, series in category_scores.items():
        result[col_name] = series
    result["유효가중치비율"] = np.round(valid_weight_ratio * 100.0, 1)
    result["종합점수"] = np.round(total_score, 2)

    # 4. 4개 그룹별 종합순위 및 종합순위퍼센트 계산 (최상위 점수가 1등)
    result["그룹종목수"] = result.groupby("그룹")["종합점수"].transform("count").astype("Int64")
    result["종합순위"] = (
        result.groupby("그룹")["종합점수"]
        .rank(ascending=False, method="min")
        .astype("Int64")
    )
    # 종합순위퍼센트: 그룹 내 상위 몇 %인지 표시 (1등이 가장 낮은 % -> 예: 상위 1.0%)
    result["종합순위퍼센트"] = np.round(
        (result["종합순위"].astype(float) / result["그룹종목수"].astype(float)) * 100.0,
        2,
    )

    # 보기 편하도록 그룹 -> 종합순위 오름차순 정렬
    result = result.sort_values(
        by=["그룹", "종합순위", "시가총액"],
        ascending=[True, True, False],
        na_position="last",
    ).reset_index(drop=True)

    logger.info(
        "[%s] 멀티팩터 스코어 계산 완료: 총 %d종목 (유효 스코어 %d종목)",
        resolved_model,
        len(result),
        int(result["종합점수"].notna().sum()),
    )
    return result
