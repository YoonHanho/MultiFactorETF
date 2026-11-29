"""
ETF 시세 기반 지표(기초 유동성·수익성·안정성) 산출 모듈.

최근 1년치 일별 시세(Close, Volume)와 상장좌수를 결합하여
시가총액, 1개월 일평균 거래대금, 기간별 수익률(1/3/6/12M),
연율화 변동성, MDD, 샤프지수를 벡터화 연산으로 계산합니다.
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# 수익률 산출 대상 기간 (개월 수 -> 컬럼명)
RETURN_HORIZONS: dict[int, str] = {
    1: "수익률_1개월",
    3: "수익률_3개월",
    6: "수익률_6개월",
    12: "수익률_12개월",
}


def _calc_period_return(close: pd.Series, months: int, tolerance_days: int = 10) -> float:
    """
    최근 거래일 종가 대비 N개월 전 거래일 종가 기준 수익률(%)을 계산합니다.

    - 목표 기준일(last_date - DateOffset(months=months)) 이전 가장 가까운 거래일 종가를 사용합니다.
    - 상장 기간 부족 등으로 목표일 근처 데이터가 없으면 NaN을 반환합니다.
    """
    if close.empty or len(close) < 2:
        return np.nan

    last_date = close.index[-1]
    target_date = last_date - pd.DateOffset(months=months)

    # 첫 시세 날짜가 목표일보다 tolerance_days 이상 늦으면 해당 기간 수익률 산출 불가
    if close.index[0] > target_date + pd.Timedelta(days=tolerance_days):
        return np.nan

    # target_date 이하의 마지막 거래일 탐색 (없으면 허용 오차 내 최초 거래일 사용)
    past_series = close.loc[:target_date]
    if not past_series.empty:
        past_price = float(past_series.iloc[-1])
    else:
        past_price = float(close.iloc[0])

    latest_price = float(close.iloc[-1])
    if past_price <= 0 or np.isnan(past_price) or np.isnan(latest_price):
        return np.nan

    return ((latest_price / past_price) - 1.0) * 100.0


def _calc_modified_sharpe(excess_return: float, ann_vol: float) -> float:
    """
    이스라엘센 수정 샤프지수 (Israelsen's Modified Sharpe Ratio)를 계산합니다.

    공식: Modified Sharpe = ER / (sigma ** (ER / |ER|))
    - ER > 0: ER / sigma (기존 샤프지수와 동일 -> 변동성이 작을수록 우수)
    - ER < 0: ER * sigma (손실 구간에서 변동성이 클수록 페널티가 커져 음수 역설 방지)
    - ER == 0: 0.0
    """
    if np.isnan(excess_return) or np.isnan(ann_vol) or ann_vol <= 0:
        return np.nan
    if excess_return > 0:
        return excess_return / ann_vol
    if excess_return < 0:
        return excess_return * ann_vol
    return 0.0


def compute_single_etf_metrics(
    code: str,
    price_df: pd.DataFrame | None,
    listed_shares: float | None,
    trading_days_per_year: int = 252,
    risk_free_rate: float = 0.03,
) -> dict[str, Any]:
    """
    단일 ETF의 최근 1년치 시세에서 유동성·수익성·안정성 지표를 계산합니다.

    반환 단위:
    - 시가총액, 일평균거래대금_1개월: 억원
    - 일평균거래량_1개월: 주 (제외 조건 필터링용)
    - 수익률_1/3/6/12개월, 변동성, MDD: % (예: 12.34는 12.34%)
    - MDD: 최대낙폭의 절대값 (양수 %, 0에 가까울수록 안정적)
    - 샤프지수: 이스라엘센 수정 샤프지수 (초과수익률 음수 역설 보정)
    """
    record: dict[str, Any] = {
        "단축코드": code,
        "시세기준일": pd.NaT,
        "종가": np.nan,
        "거래량": np.nan,
        "시가총액": np.nan,
        "일평균거래량_1개월": np.nan,
        "일평균거래대금_1개월": np.nan,
        "수익률_1개월": np.nan,
        "수익률_3개월": np.nan,
        "수익률_6개월": np.nan,
        "수익률_12개월": np.nan,
        "변동성": np.nan,
        "MDD": np.nan,
        "샤프지수": np.nan,
    }

    if price_df is None or price_df.empty or "Close" not in price_df.columns:
        return record

    df = price_df.sort_index()
    close = df["Close"].astype(float).dropna()
    if close.empty:
        return record

    last_date = close.index[-1]
    latest_close = float(close.iloc[-1])
    latest_volume = float(df["Volume"].iloc[-1]) if "Volume" in df.columns else np.nan

    record["시세기준일"] = last_date
    record["종가"] = latest_close
    record["거래량"] = latest_volume

    # 1. 기초 유동성 지표
    # 시가총액 (억원) = 상장좌수 * 최종일 종가 / 1e8
    if listed_shares is not None and not np.isnan(listed_shares) and listed_shares > 0:
        record["시가총액"] = round((float(listed_shares) * latest_close) / 1e8, 2)

    # 최근 1개월 일평균 거래량 (주) 및 일평균 거래대금 (억원)
    if "Volume" in df.columns:
        one_month_ago = last_date - pd.DateOffset(months=1)
        recent_1m = df.loc[df.index >= one_month_ago]
        if recent_1m.empty:
            recent_1m = df.tail(21)

        vol_series = recent_1m["Volume"].astype(float).dropna()
        if not vol_series.empty:
            record["일평균거래량_1개월"] = round(float(vol_series.mean()), 2)

        trading_value_krw = recent_1m["Close"].astype(float) * recent_1m["Volume"].astype(float)
        if not trading_value_krw.dropna().empty:
            record["일평균거래대금_1개월"] = round(float(trading_value_krw.mean()) / 1e8, 2)

    # 2. 수익성 지표 (최근일자 기준 1/3/6/12개월 수익률)
    for months, col_name in RETURN_HORIZONS.items():
        val = _calc_period_return(close, months)
        record[col_name] = round(val, 4) if not np.isnan(val) else np.nan

    # 3. 안정성 지표 (최근 1년 구간 데이터 활용)
    one_year_ago = last_date - pd.DateOffset(years=1)
    close_1y = close.loc[close.index >= one_year_ago]
    if len(close_1y) >= 20:
        daily_returns = close_1y.pct_change().dropna()
        if len(daily_returns) >= 10:
            # 연율화 변동성 (%)
            ann_vol = float(daily_returns.std(ddof=1) * np.sqrt(trading_days_per_year))
            record["변동성"] = round(ann_vol * 100.0, 4)

            # 최대낙폭 MDD (절대값 %, 낮을수록 우수)
            cum_max = close_1y.cummax()
            drawdown = (close_1y / cum_max) - 1.0
            mdd_abs = abs(float(drawdown.min())) * 100.0
            record["MDD"] = round(mdd_abs, 4)

            # 이스라엘센 수정 샤프지수 (초과수익률 부호에 따라 ER/sigma 또는 ER*sigma 적용)
            if ann_vol > 0:
                ann_ret = float(daily_returns.mean() * trading_days_per_year)
                excess_ret = ann_ret - risk_free_rate
                mod_sharpe = _calc_modified_sharpe(excess_ret, ann_vol)
                if not np.isnan(mod_sharpe):
                    record["샤프지수"] = round(mod_sharpe, 4)

    return record


def calculate_price_metrics_table(
    listing_df: pd.DataFrame,
    price_map: dict[str, pd.DataFrame],
    trading_days_per_year: int = 252,
    risk_free_rate: float = 0.03,
) -> pd.DataFrame:
    """분석 대상 전 종목의 시세 기반 지표를 일괄 계산하여 DataFrame으로 반환합니다."""
    rows: list[dict[str, Any]] = []
    listed_shares_map = (
        dict(zip(listing_df["단축코드"], listing_df["상장좌수"]))
        if "상장좌수" in listing_df.columns
        else {}
    )

    for code in listing_df["단축코드"].tolist():
        rows.append(
            compute_single_etf_metrics(
                code=code,
                price_df=price_map.get(code),
                listed_shares=listed_shares_map.get(code),
                trading_days_per_year=trading_days_per_year,
                risk_free_rate=risk_free_rate,
            )
        )

    metrics_df = pd.DataFrame(rows)
    valid_count = metrics_df["종가"].notna().sum()
    logger.info("시세 기반 지표 산출 완료: 총 %d종목 중 %d종목 유효", len(metrics_df), valid_count)
    return metrics_df
