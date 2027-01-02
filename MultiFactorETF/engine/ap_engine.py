"""
Stage 4: AP(Actual Portfolio) 실제 ETF 매칭, 필터링 및 매수금액/주수 계산 엔진.

핵심 가드레일:
- 수집오류 비공란 행, 종합점수 NaN 행, 종가 <= 0 또는 거래량 <= 0 행,
  최빈 시세기준일 대비 5일 초과 과거 행을 사전 제외합니다.
- 현금성과 국내채권은 상호 배타적(중복 0건)으로 분리 매칭합니다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from .mp_engine import ASSET_BUCKETS

CASH_NAME_PATTERN = r"머니마켓|초단기|단기통안|단기채권|전단채|CD금리|단기자금"
INCOME_NAME_PATTERN = r"고배당|배당|커버드콜"
INCOME_BONUS_POINTS = 5.0

CATEGORY_SCORE_COLS: tuple[str, ...] = (
    "점수_수익성",
    "점수_안정성",
    "점수_효율성",
    "점수_유동성",
    "점수_분산도",
)

AP_OUTPUT_COLUMNS: tuple[str, ...] = (
    "자산군",
    "단축코드",
    "한글종목약명",
    "운용사",
    "기초지수명",
    "복제방법",
    "과세유형",
    "종합순위",
    "종합순위퍼센트",
    "종합점수",
    "유효가중치비율",
    "목표비중(%)",
    "종가",
    "예상매수금액(원)",
    "예상매수주수",
    "총보수",
    "수익률_3개월",
    "수익률_12개월",
    "변동성",
    "MDD",
    "샤프지수",
)


@dataclass(frozen=True)
class APResult:
    """AP 포트폴리오 구성 결과."""

    ap_df: pd.DataFrame
    summary: dict[str, Any]
    top5_candidates: dict[str, pd.DataFrame]
    excluded_counts: dict[str, int]


def filter_clean_universe(
    etf_df: pd.DataFrame,
    max_stale_days: int = 5,
    exclude_synthetic: bool = False,
    exclude_hedged: bool = False,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """
    AP 후보군 사전 정제 가드레일을 적용합니다.

    제외 대상:
    1. 수집오류가 비어 있지 않은 행 (예: ETFBase HTTP 404)
    2. 종합점수가 NaN인 행
    3. 종가 <= 0 (또는 NaN) 이거나 거래량 <= 0 (또는 NaN)인 행
    4. 최빈 시세기준일 대비 max_stale_days(기본 5일) 초과 과거 행
    5. (옵션) exclude_synthetic=True 시 복제방법에 '합성' 포함 행
    6. (옵션) exclude_hedged=True 시 ETF명(한글종목약명/한글종목명)에 '(H)' 포함 환헤지 행
    """
    df = etf_df.copy()
    if "단축코드" in df.columns:
        df["단축코드"] = df["단축코드"].fillna("").astype(str).str.strip()

    excluded: dict[str, int] = {}

    # 1. 수집오류 제외
    if "수집오류" in df.columns:
        err_mask = df["수집오류"].fillna("").astype(str).str.strip() != ""
        excluded["수집오류"] = int(err_mask.sum())
        df = df.loc[~err_mask].copy()
    else:
        excluded["수집오류"] = 0

    # 2. 종합점수 NaN 제외
    total_score = pd.to_numeric(df["종합점수"], errors="coerce")
    nan_score_mask = total_score.isna()
    excluded["종합점수_결측"] = int(nan_score_mask.sum())
    df = df.loc[~nan_score_mask].copy()

    # 3. 종가 <= 0 또는 거래량 <= 0 제외
    close_num = pd.to_numeric(df["종가"], errors="coerce").fillna(0.0)
    vol_num = pd.to_numeric(df["거래량"], errors="coerce").fillna(0.0)
    bad_market_mask = (close_num <= 0.0) | (vol_num <= 0.0)
    excluded["시세_거래량_불량"] = int(bad_market_mask.sum())
    df = df.loc[~bad_market_mask].copy()

    # 4. 최빈 시세기준일 대비 5일 초과 과거 행 제외
    if "시세기준일" in df.columns and not df.empty:
        parsed_dates = pd.to_datetime(df["시세기준일"], errors="coerce")
        valid_dates = parsed_dates.dropna()
        if not valid_dates.empty:
            modal_date = valid_dates.mode().iloc[0]
            stale_mask = parsed_dates.isna() | ((modal_date - parsed_dates).dt.days > max_stale_days)
            excluded["시세기준일_지연"] = int(stale_mask.sum())
            df = df.loc[~stale_mask].copy()
        else:
            excluded["시세기준일_지연"] = 0
    else:
        excluded["시세기준일_지연"] = 0

    # 5. (선택) 합성 ETF 제외
    if exclude_synthetic and "복제방법" in df.columns:
        synth_mask = df["복제방법"].fillna("").astype(str).str.contains("합성", regex=False)
        excluded["합성ETF_제외"] = int(synth_mask.sum())
        df = df.loc[~synth_mask].copy()
    else:
        excluded["합성ETF_제외"] = 0

    # 6. (선택) 환율 헤지 ETF 제외 (종목명에 '(H)' 표기)
    if exclude_hedged:
        short_h = (
            df["한글종목약명"].fillna("").astype(str).str.contains("(H)", case=False, regex=False)
            if "한글종목약명" in df.columns
            else pd.Series(False, index=df.index)
        )
        full_h = (
            df["한글종목명"].fillna("").astype(str).str.contains("(H)", case=False, regex=False)
            if "한글종목명" in df.columns
            else pd.Series(False, index=df.index)
        )
        hedge_mask = short_h | full_h
        excluded["헤지ETF_제외"] = int(hedge_mask.sum())
        df = df.loc[~hedge_mask].copy()
    else:
        excluded["헤지ETF_제외"] = 0

    return df.reset_index(drop=True), excluded


def _split_bucket_pools(clean_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """정제된 유니버스를 5개 MP 버킷 후보 풀로 상호 배타적으로 분리합니다."""
    is_kr_bond = clean_df["그룹"] == "국내채권"
    name_is_cash = clean_df["한글종목약명"].fillna("").astype(str).str.contains(
        CASH_NAME_PATTERN, regex=True
    )
    vol_is_cash = pd.to_numeric(clean_df["변동성"], errors="coerce") < 0.5
    is_cash_mask = is_kr_bond & (name_is_cash | vol_is_cash)

    return {
        "해외주식": clean_df.loc[clean_df["그룹"] == "해외주식"].copy(),
        "국내주식": clean_df.loc[clean_df["그룹"] == "국내주식"].copy(),
        "국내채권": clean_df.loc[is_kr_bond & (~is_cash_mask)].copy(),
        "해외채권": clean_df.loc[clean_df["그룹"] == "해외채권"].copy(),
        "현금성": clean_df.loc[is_cash_mask].copy(),
    }


def _rank_bucket_candidates(
    pool_df: pd.DataFrame,
    deduplicate_index: bool,
    prefer_income: bool,
) -> pd.DataFrame:
    """버킷 후보 풀을 정렬하고(필요 시 인컴 가점 및 기초지수명 중복 제거 적용) 반환합니다."""
    if pool_df.empty:
        return pool_df.copy()

    df = pool_df.copy()
    df["_rank_num"] = pd.to_numeric(df["종합순위"], errors="coerce").fillna(1e9)
    df["_score_num"] = pd.to_numeric(df["종합점수"], errors="coerce").fillna(-1e9)
    df["_mcap_num"] = pd.to_numeric(df["시가총액"], errors="coerce").fillna(-1e9)

    if prefer_income:
        income_hit = df["한글종목약명"].fillna("").astype(str).str.contains(
            INCOME_NAME_PATTERN, regex=True
        )
        df["_eff_score"] = df["_score_num"] + np.where(income_hit, INCOME_BONUS_POINTS, 0.0)
        df = df.sort_values(
            by=["_eff_score", "_rank_num", "_mcap_num"],
            ascending=[False, True, False],
        )
    else:
        df = df.sort_values(
            by=["_rank_num", "_score_num", "_mcap_num"],
            ascending=[True, False, False],
        )

    if deduplicate_index and "기초지수명" in df.columns:
        idx_key = df["기초지수명"].fillna("").astype(str).str.strip()
        # 기초지수명이 공란이면 단축코드로 대체하여 서로 다른 종목이 잘못 중복 제거되지 않도록 처리
        df["_dedup_key"] = np.where(idx_key != "", idx_key, "__CODE__" + df["단축코드"].astype(str))
        df = df.drop_duplicates(subset=["_dedup_key"], keep="first")

    drop_cols = [c for c in ("_rank_num", "_score_num", "_mcap_num", "_eff_score", "_dedup_key") if c in df.columns]
    return df.drop(columns=drop_cols).reset_index(drop=True)


def _normalize_override_codes(override_val: str | Sequence[str]) -> list[str]:
    if isinstance(override_val, str):
        code = override_val.strip()
        return [code] if code else []
    return [str(c).strip() for c in override_val if str(c).strip()]


def _weighted_average(values: pd.Series, weights: pd.Series) -> float:
    v = pd.to_numeric(values, errors="coerce")
    w = pd.to_numeric(weights, errors="coerce")
    valid = v.notna() & w.notna() & (w > 0)
    if not valid.any():
        return float("nan")
    return float(np.average(v[valid], weights=w[valid]))


def build_ap_portfolio(
    mp_df: pd.DataFrame,
    etf_df: pd.DataFrame,
    amount_krw: int = 50_000_000,
    etfs_per_bucket: int = 2,
    deduplicate_index: bool = True,
    exclude_synthetic: bool = False,
    exclude_hedged: bool = False,
    prefer_income: bool = False,
    custom_overrides: Mapping[str, str | Sequence[str]] | None = None,
    max_stale_days: int = 5,
) -> APResult:
    """
    MP 5개 자산군 비중과 스코어 CSV를 매칭하여 실제 매수 가능한 AP 포트폴리오와 KPI를 산출합니다.
    """
    if etfs_per_bucket < 1 or etfs_per_bucket > 2:
        raise ValueError(f"etfs_per_bucket은 1~2 범위여야 합니다 (입력: {etfs_per_bucket}).")

    clean_df, excluded_counts = filter_clean_universe(
        etf_df,
        max_stale_days=max_stale_days,
        exclude_synthetic=exclude_synthetic,
        exclude_hedged=exclude_hedged,
    )
    bucket_pools = _split_bucket_pools(clean_df)

    # MP 비중 딕셔너리 추출
    mp_weights: dict[str, float] = {
        str(row["자산군"]): float(row["최종MP비중"])
        for _, row in mp_df.iterrows()
    }

    overrides = custom_overrides or {}
    top5_candidates: dict[str, pd.DataFrame] = {}
    selected_rows: list[pd.Series] = []
    selected_meta: list[tuple[str, float]] = []

    for bucket in ASSET_BUCKETS:
        ranked_pool = _rank_bucket_candidates(
            bucket_pools[bucket],
            deduplicate_index=deduplicate_index,
            prefer_income=prefer_income,
        )
        top5_candidates[bucket] = ranked_pool.head(5).copy()

        bucket_weight = mp_weights.get(bucket, 0.0)
        if bucket_weight <= 0.0 or ranked_pool.empty:
            continue

        # 현금성은 기본 1개, 그 외 버킷은 etfs_per_bucket 적용 (단, override로 2개 지정 시 존중)
        default_n = 1 if bucket == "현금성" else etfs_per_bucket
        target_n = min(default_n, len(ranked_pool))

        picked_df = pd.DataFrame()
        if bucket in overrides:
            req_codes = _normalize_override_codes(overrides[bucket])
            # 전체 버킷 정제 풀에서 요청 코드 탐색 (deduplicate로 빠졌을 수 있는 종목도 허용)
            full_pool = bucket_pools[bucket]
            matched_list = []
            used_codes: set[str] = set()
            for code in req_codes:
                hit = full_pool.loc[full_pool["단축코드"] == code]
                if not hit.empty and code not in used_codes:
                    matched_list.append(hit.iloc[[0]])
                    used_codes.add(code)

            # 요청 코드 수가 target_n보다 적으면 상위 후보로 나머지 슬롯 보충
            desired_n = max(target_n, min(len(matched_list), etfs_per_bucket))
            if len(matched_list) < desired_n:
                for _, cand in ranked_pool.iterrows():
                    if cand["단축코드"] not in used_codes:
                        matched_list.append(pd.DataFrame([cand]))
                        used_codes.add(str(cand["단축코드"]))
                    if len(matched_list) >= desired_n:
                        break
            if matched_list:
                picked_df = pd.concat(matched_list[:desired_n], ignore_index=True)

        if picked_df.empty:
            picked_df = ranked_pool.head(target_n).copy()

        n_picked = len(picked_df)
        per_etf_weight = bucket_weight / n_picked
        for _, row in picked_df.iterrows():
            selected_rows.append(row)
            selected_meta.append((bucket, per_etf_weight))

    if not selected_rows:
        empty_df = pd.DataFrame(columns=AP_OUTPUT_COLUMNS)
        summary = {
            "총투자금액": int(amount_krw),
            "실제매수예상액": 0,
            "단수현금잔액": int(amount_krw),
            "편입ETF수": 0,
            "가중평균_종합점수": float("nan"),
            "가중평균_총보수": float("nan"),
            "가중평균_변동성": float("nan"),
            "가중평균_샤프지수": float("nan"),
            **{col: float("nan") for col in CATEGORY_SCORE_COLS},
        }
        return APResult(
            ap_df=empty_df,
            summary=summary,
            top5_candidates=top5_candidates,
            excluded_counts=excluded_counts,
        )

    picked_full = pd.DataFrame(selected_rows).reset_index(drop=True)
    picked_full["자산군"] = [m[0] for m in selected_meta]
    raw_weights = [m[1] for m in selected_meta]
    weight_sum = sum(raw_weights)
    # 혹시 일부 버킷 후보가 비어 합계가 100 미만이면 100%로 재정규화
    norm_weights = [
        round((w / weight_sum) * 100.0, 2) if weight_sum > 0 else 0.0
        for w in raw_weights
    ]
    if norm_weights:
        buckets_list = [m[0] for m in selected_meta]
        # 안전자산 잔차 보정 슬롯 탐색 (현금성 -> 국내채권 -> 해외채권 우선)
        anchor_idx = None
        for safe_bucket in ("현금성", "국내채권", "해외채권"):
            for idx, b_name in enumerate(buckets_list):
                if b_name == safe_bucket:
                    anchor_idx = idx
                    break
            if anchor_idx is not None:
                break
        if anchor_idx is None:
            anchor_idx = int(np.argmax(norm_weights))

        # MP 위험자산 비중이 70.00% 이하인 경우, 2종목 분할 반올림으로 70.00%를 0.01%p라도 넘지 않도록 보정
        mp_risky_sum = mp_weights.get("해외주식", 0.0) + mp_weights.get("국내주식", 0.0)
        if mp_risky_sum <= 70.0 + 1e-9:
            risky_indices = [idx for idx, b in enumerate(buckets_list) if b in ("해외주식", "국내주식")]
            risky_rounded = round(sum(norm_weights[idx] for idx in risky_indices), 2)
            if risky_indices and risky_rounded > 70.0:
                overshoot = round(risky_rounded - 70.0, 2)
                largest_risky_idx = max(risky_indices, key=lambda idx: norm_weights[idx])
                norm_weights[largest_risky_idx] = round(norm_weights[largest_risky_idx] - overshoot, 2)
                norm_weights[anchor_idx] = round(norm_weights[anchor_idx] + overshoot, 2)

        residual = round(100.0 - sum(norm_weights), 2)
        if abs(residual) > 0.0:
            norm_weights[anchor_idx] = round(norm_weights[anchor_idx] + residual, 2)

    picked_full["목표비중(%)"] = norm_weights
    picked_full["종가"] = pd.to_numeric(picked_full["종가"], errors="coerce")
    picked_full["예상매수금액(원)"] = (
        (picked_full["목표비중(%)"] / 100.0) * float(amount_krw)
    ).round(0).astype(int)
    picked_full["예상매수주수"] = np.floor(
        picked_full["예상매수금액(원)"] / picked_full["종가"]
    ).astype(int)

    actual_spend = int((picked_full["예상매수주수"] * picked_full["종가"]).sum())
    cash_remainder = int(amount_krw) - actual_spend

    weights_series = picked_full["목표비중(%)"]
    summary: dict[str, Any] = {
        "총투자금액": int(amount_krw),
        "실제매수예상액": actual_spend,
        "단수현금잔액": cash_remainder,
        "편입ETF수": int(len(picked_full)),
        "가중평균_종합점수": round(_weighted_average(picked_full["종합점수"], weights_series), 2),
        "가중평균_총보수": round(_weighted_average(picked_full["총보수"], weights_series), 4),
        "가중평균_변동성": round(_weighted_average(picked_full["변동성"], weights_series), 2),
        "가중평균_샤프지수": round(_weighted_average(picked_full["샤프지수"], weights_series), 3),
    }
    for cat_col in CATEGORY_SCORE_COLS:
        if cat_col in picked_full.columns:
            summary[cat_col] = round(_weighted_average(picked_full[cat_col], weights_series), 2)
        else:
            summary[cat_col] = float("nan")

    # 확정된 출력 컬럼 순서로 정리
    ap_df = picked_full.reindex(columns=list(AP_OUTPUT_COLUMNS))

    return APResult(
        ap_df=ap_df,
        summary=summary,
        top5_candidates=top5_candidates,
        excluded_counts=excluded_counts,
    )
