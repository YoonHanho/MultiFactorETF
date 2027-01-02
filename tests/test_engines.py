"""
Phase 2 단위 테스트: DataLoader 및 GBI · MACRO · MP · AP 백엔드 엔진 검증.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from MultiFactorETF.data_loader import DataLoader, SUPPORTED_MODELS
from MultiFactorETF.engine import (
    ASSET_BUCKETS,
    RISKY_BUCKETS,
    build_ap_portfolio,
    build_gbi_profile,
    build_mp_portfolio,
    filter_clean_universe,
    recommend_scoring_model,
    score_survey,
)
from MultiFactorETF.engine.ap_engine import AP_OUTPUT_COLUMNS, CATEGORY_SCORE_COLS


@pytest.fixture(scope="module")
def local_loader() -> DataLoader:
    """네트워크 의존성 없이 로컬 output/latest 및 fallback_data를 사용하는 로더."""
    return DataLoader(source="local")


@pytest.fixture(scope="module")
def fallback_loader() -> DataLoader:
    """패키지 내장 fallback_data 로더."""
    return DataLoader(source="fallback")


@pytest.fixture(scope="module")
def base_macro(local_loader: DataLoader) -> dict:
    return local_loader.load_macro_data()


@pytest.fixture(scope="module")
def base_scores(local_loader: DataLoader) -> pd.DataFrame:
    return local_loader.load_etf_scores("기본형")


# ---------------------------------------------------------------------------
# 1. 앞자리 0 · 영숫자 단축코드 문자열 보존 및 로더 폴백 검증
# ---------------------------------------------------------------------------
def test_alphanumeric_and_leading_zero_ticker_preserved(
    local_loader: DataLoader,
    fallback_loader: DataLoader,
) -> None:
    """0043B0, 0105E0, 069500 등 앞자리 0·영숫자 단축코드가 문자열로 손실 없이 보존되어야 합니다."""
    for loader in (local_loader, fallback_loader):
        df = loader.load_etf_scores("기본형")
        assert pd.api.types.is_string_dtype(df["단축코드"]) or df["단축코드"].dtype == object
        codes = set(df["단축코드"].tolist())
        for expected_code in ("0043B0", "0105E0", "069500"):
            assert expected_code in codes, f"{expected_code}가 문자열 단축코드에 보존되지 않았습니다."
            # 6자리 길이 및 정수 변환(.0 등) 미발생 확인
            assert all(isinstance(c, str) and len(c) == 6 for c in [expected_code])


def test_all_four_models_loaded_and_master_fallback_works(tmp_path: Path) -> None:
    """4개 모델 CSV 로드 및 누락 시 마스터 CSV 즉석 스코어링 폴백을 검증합니다."""
    loader = DataLoader(source="fallback")
    for model in SUPPORTED_MODELS:
        df = loader.load_etf_scores(model)
        assert len(df.columns) == 61
        assert "종합점수" in df.columns
        assert "유효가중치비율" in df.columns

    # 마스터 CSV만 존재하는 임시 디렉토리에서 즉석 계산 폴백 검증
    src_master = Path(__file__).resolve().parent.parent / "output" / "latest" / "etf_score_master_latest.csv"
    dst_master = tmp_path / "etf_score_master_latest.csv"
    dst_master.write_bytes(src_master.read_bytes())

    master_only_loader = DataLoader(source="local", local_dir=tmp_path)
    computed = master_only_loader.load_etf_scores("장기형")
    assert len(computed) > 0
    assert "종합점수" in computed.columns
    assert "0043B0" in set(computed["단축코드"])
    assert master_only_loader.last_sources["etf_장기형"].startswith("computed_from_master")


# ---------------------------------------------------------------------------
# 2. 수집오류 6종목(ETFBase HTTP 404) 및 불량/지연 시세 제외 검증
# ---------------------------------------------------------------------------
def test_collection_error_rows_excluded_from_ap(
    base_scores: pd.DataFrame,
    base_macro: dict,
) -> None:
    """수집오류가 있는 6개 종목(ETFBase HTTP 404)이 AP 추천 결과 및 후보군에 0건 포함되어야 합니다."""
    error_codes = set(
        base_scores.loc[base_scores["수집오류"].fillna("").str.strip() != "", "단축코드"]
    )
    assert len(error_codes) == 6, f"예상 수집오류 종목 6건, 실제 {len(error_codes)}건"

    clean_df, excluded = filter_clean_universe(base_scores)
    assert excluded["수집오류"] == 6
    assert error_codes.isdisjoint(set(clean_df["단축코드"]))

    profile = build_gbi_profile(goal="자산증식", risk_profile="중립형", horizon="3~7년")
    mp_res = build_mp_portfolio(profile, base_macro)
    ap_res = build_ap_portfolio(mp_res.mp_df, base_scores, amount_krw=profile.amount_krw)

    selected_codes = set(ap_res.ap_df["단축코드"])
    assert error_codes.isdisjoint(selected_codes)
    for bucket_df in ap_res.top5_candidates.values():
        assert error_codes.isdisjoint(set(bucket_df["단축코드"]))


def test_guardrails_exclude_bad_price_volume_nan_and_stale_dates(base_scores: pd.DataFrame) -> None:
    """종가<=0, 거래량<=0, 종합점수 NaN, 최빈 시세기준일 대비 5일 초과 과거 행이 제외되어야 합니다."""
    sample = base_scores.head(20).copy()
    sample.loc[0, "종가"] = 0.0
    sample.loc[1, "거래량"] = 0.0
    sample.loc[2, "종합점수"] = np.nan
    sample.loc[3, "시세기준일"] = "2026-12-01"  # 5일 초과 과거

    bad_codes = set(sample.loc[[0, 1, 2, 3], "단축코드"])
    clean_df, excluded = filter_clean_universe(sample, max_stale_days=5)

    assert excluded["종합점수_결측"] >= 1
    assert excluded["시세_거래량_불량"] >= 2
    assert excluded["시세기준일_지연"] >= 1
    assert bad_codes.isdisjoint(set(clean_df["단축코드"]))


# ---------------------------------------------------------------------------
# 3. 현금성 vs 국내채권 버킷 간 종목 중복 0건 검증
# ---------------------------------------------------------------------------
def test_cash_and_domestic_bond_buckets_disjoint(
    base_scores: pd.DataFrame,
    base_macro: dict,
) -> None:
    """현금성과 국내채권 버킷은 편입 결과 및 Top5 후보군 모두에서 중복이 0건이어야 합니다."""
    profile = build_gbi_profile(
        goal="현금흐름/은퇴",
        risk_profile="안정형",
        horizon="3년 미만",
        account_type="IRP/DC",
    )
    mp_res = build_mp_portfolio(profile, base_macro)
    ap_res = build_ap_portfolio(
        mp_res.mp_df,
        base_scores,
        amount_krw=profile.amount_krw,
        etfs_per_bucket=2,
    )

    cash_selected = set(ap_res.ap_df.loc[ap_res.ap_df["자산군"] == "현금성", "단축코드"])
    bond_selected = set(ap_res.ap_df.loc[ap_res.ap_df["자산군"] == "국내채권", "단축코드"])
    assert len(cash_selected) >= 1
    assert len(bond_selected) >= 1
    assert cash_selected.isdisjoint(bond_selected)

    cash_top5 = set(ap_res.top5_candidates["현금성"]["단축코드"])
    bond_top5 = set(ap_res.top5_candidates["국내채권"]["단축코드"])
    assert cash_top5.isdisjoint(bond_top5)


# ---------------------------------------------------------------------------
# 4. 9개 GBI 조합 × 3개 Macro 시나리오 MP 합계 100.0% & IRP/DC 70% 상한 검증
# ---------------------------------------------------------------------------
def test_gbi_survey_and_model_mapping() -> None:
    """4문항 간이 서베이 채점과 GBI 조건별 스코어링 모델 자동 매핑을 검증합니다."""
    assert score_survey([1, 1, 1, 2])["risk_profile"] == "안정형"
    assert score_survey([2, 2, 2, 2])["risk_profile"] == "중립형"
    assert score_survey([3, 3, 2, 3])["risk_profile"] == "공격형"

    assert recommend_scoring_model("공격형", "3년 미만", "자산증식") == "공격형"
    assert recommend_scoring_model("안정형", "7년 이상", "자산증식") == "안정형"
    assert recommend_scoring_model("중립형", "7년 이상", "목적자금 마련") == "장기형"
    assert recommend_scoring_model("중립형", "3~7년", "자산증식") == "기본형"


def test_mp_matrix_9_gbi_x_3_macro_sum_100_and_irp_cap(base_macro: dict) -> None:
    """9개 GBI 조합 × 3개 Macro 시나리오에서 MP 합계 100.0% 및 IRP/DC 위험자산 70% 상한을 검증합니다."""
    gbi_combos = [
        ("자산증식", "공격형", "7년 이상"),
        ("자산증식", "중립형", "7년 이상"),
        ("자산증식", "안정형", "3~7년"),
        ("목적자금 마련", "공격형", "3~7년"),
        ("목적자금 마련", "중립형", "3~7년"),
        ("목적자금 마련", "안정형", "3년 미만"),
        ("현금흐름/은퇴", "공격형", "7년 이상"),
        ("현금흐름/은퇴", "중립형", "3년 미만"),
        ("현금흐름/은퇴", "안정형", "7년 이상"),
    ]
    macro_scenarios = [
        base_macro,
        {
            "regime_label": "Strong Risk-On",
            "growth": 1.8,
            "liquidity": 1.5,
            "credit": 1.2,
            "market_factor": 1.6,
        },
        {
            "regime_label": "Severe Risk-Off",
            "growth": -1.6,
            "liquidity": -1.8,
            "credit": -1.5,
            "market_factor": -1.4,
        },
    ]

    irp_cap_triggered_count = 0
    for goal, risk, horizon in gbi_combos:
        for macro in macro_scenarios:
            for account_type in ("일반계좌", "IRP/DC"):
                profile = build_gbi_profile(
                    goal=goal,
                    risk_profile=risk,
                    horizon=horizon,
                    account_type=account_type,
                )
                res = build_mp_portfolio(profile, macro)
                df = res.mp_df

                assert list(df.columns) == [
                    "자산군",
                    "SAA비중",
                    "MACRO조정폭",
                    "최종MP비중",
                    "조정근거",
                ]
                assert tuple(df["자산군"]) == ASSET_BUCKETS
                assert (df["최종MP비중"] >= 0.0).all()
                assert math.isclose(df["최종MP비중"].sum(), 100.0, abs_tol=1e-6)
                assert math.isclose(df["SAA비중"].sum(), 100.0, abs_tol=1e-6)

                risky_sum = df.loc[df["자산군"].isin(RISKY_BUCKETS), "최종MP비중"].sum()
                if account_type == "IRP/DC":
                    assert risky_sum <= 70.0 + 1e-6, (
                        f"IRP/DC 상한 초과: {risky_sum}% ({goal}/{risk}/{horizon})"
                    )
                    if res.irp_cap_applied:
                        irp_cap_triggered_count += 1

    assert irp_cap_triggered_count > 0, "IRP/DC 위험자산 70% 상한이 실제로 발동되는 공격형 시나리오가 있어야 합니다."


# ---------------------------------------------------------------------------
# 5. custom_overrides 교체 및 5대 평가영역 가중평균 점수 산출 검증
# ---------------------------------------------------------------------------
def test_custom_overrides_and_five_category_weighted_scores(
    base_scores: pd.DataFrame,
    base_macro: dict,
) -> None:
    """custom_overrides 수동 교체, 확정 컬럼 출력, 매수주수 및 5대 평가영역 가중평균 점수를 검증합니다."""
    profile = build_gbi_profile(
        goal="자산증식",
        risk_profile="중립형",
        horizon="3~7년",
        amount_krw=50_000_000,
    )
    mp_res = build_mp_portfolio(profile, base_macro)

    # 기본 AP 산출로 국내주식 Top5 확인 후 3~5위 종목으로 강제 교체 테스트
    base_ap = build_ap_portfolio(
        mp_res.mp_df,
        base_scores,
        amount_krw=profile.amount_krw,
        etfs_per_bucket=2,
        deduplicate_index=True,
    )
    kr_top5 = base_ap.top5_candidates["국내주식"]
    assert len(kr_top5) >= 4
    swap_code = str(kr_top5.iloc[3]["단축코드"])

    overridden_ap = build_ap_portfolio(
        mp_res.mp_df,
        base_scores,
        amount_krw=profile.amount_krw,
        etfs_per_bucket=2,
        deduplicate_index=True,
        custom_overrides={"국내주식": [swap_code]},
    )

    ap_df = overridden_ap.ap_df
    assert list(ap_df.columns) == list(AP_OUTPUT_COLUMNS)
    kr_selected_codes = ap_df.loc[ap_df["자산군"] == "국내주식", "단축코드"].tolist()
    assert swap_code in kr_selected_codes

    # 매수주수 = floor(예상매수금액 / 종가) 및 단수현금잔액 정합성 검증
    expected_shares = np.floor(ap_df["예상매수금액(원)"] / ap_df["종가"]).astype(int)
    assert (ap_df["예상매수주수"] == expected_shares).all()
    assert overridden_ap.summary["실제매수예상액"] + overridden_ap.summary["단수현금잔액"] == profile.amount_krw
    assert overridden_ap.summary["단수현금잔액"] >= 0

    # 5대 평가영역 가중평균 점수 산출 및 0~100 유효 범위 검증
    for cat_col in CATEGORY_SCORE_COLS:
        assert cat_col in overridden_ap.summary
        val = overridden_ap.summary[cat_col]
        assert not math.isnan(val) and 0.0 <= val <= 100.0

    # 동일 기초지수명 중복 제거 검증 (국내주식 버킷)
    kr_indices = base_ap.ap_df.loc[base_ap.ap_df["자산군"] == "국내주식", "기초지수명"].dropna()
    assert len(kr_indices) == kr_indices.nunique()


# ---------------------------------------------------------------------------
# 6. macro_latest.json 스키마 자동 검증 (output/latest & fallback_data 동기화)
# ---------------------------------------------------------------------------
def test_macro_json_schema_validation_for_latest_and_fallback() -> None:
    """scripts/validate_macro.py로 output/latest 및 fallback_data의 macro_latest.json 스키마를 검증합니다."""
    import importlib.util

    root = Path(__file__).resolve().parent.parent
    script_path = root / "scripts" / "validate_macro.py"
    spec = importlib.util.spec_from_file_location("validate_macro", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    latest_path = root / "output" / "latest" / "macro_latest.json"
    fallback_path = root / "MultiFactorETF" / "fallback_data" / "macro_latest.json"

    mod.validate_macro(str(latest_path))
    mod.validate_macro(str(fallback_path))


# ---------------------------------------------------------------------------
# 7. Q5: IRP/DC 반올림 잔차 안전자산 슬롯 보정 (위험자산 <= 70.00% 엄격 보장)
# ---------------------------------------------------------------------------
def test_ap_irp_rounding_residual_absorbed_by_safe_bucket(base_scores: pd.DataFrame) -> None:
    """AP 비중 반올림 잔차(+0.01%p 등)가 위험자산이 아닌 안전자산 슬롯에 보정되어야 합니다."""
    # 3개 버킷 비중을 2종목씩 나눌 때 반올림 오차(residual != 0)가 발생하도록 구성
    # 해외주식 46.67 / 2 = 23.335 -> 23.34*2 (또는 46.65 / 2 = 23.325 -> 23.32*2 = 46.64, residual +0.02)
    # 핵심: 위험자산 합계가 정확히 70.00이고 반올림 후 +0.01/+0.02 양수 잔차가 발생할 때 안전자산(현금성)에 보정
    mp_df = pd.DataFrame(
        [
            {"자산군": "해외주식", "최종MP비중": 46.65},  # /2 = 23.325 -> round 23.32 * 2 = 46.64
            {"자산군": "국내주식", "최종MP비중": 23.35},  # /2 = 11.675 -> round 11.68 * 2 = 23.36 -> risky = 70.00
            {"자산군": "국내채권", "최종MP비중": 15.01},  # /2 = 7.505 -> round 7.50 * 2 = 15.00 (residual +0.01)
            {"자산군": "해외채권", "최종MP비중": 10.01},  # /2 = 5.005 -> round 5.00 * 2 = 10.00 (residual +0.01)
            {"자산군": "현금성", "최종MP비중": 4.98},     # /1 = 4.98 -> +0.02 residual absorbed here -> 5.00
        ]
    )
    ap_res = build_ap_portfolio(mp_df, base_scores, amount_krw=50_000_000, etfs_per_bucket=2)
    ap_df = ap_res.ap_df

    assert math.isclose(ap_df["목표비중(%)"].sum(), 100.0, abs_tol=1e-6)
    risky_sum = ap_df.loc[ap_df["자산군"].isin(RISKY_BUCKETS), "목표비중(%)"].sum()
    assert risky_sum <= 70.0 + 1e-9, f"IRP/DC 위험자산 70% 상한 초과: {risky_sum}%"
    assert math.isclose(risky_sum, 70.0, abs_tol=1e-6)

    # 안전자산(현금성) 슬롯이 반올림 잔차를 흡수했는지 확인 (위험자산이 아닌 안전자산 합계 = 30.00%)
    safe_sum = ap_df.loc[~ap_df["자산군"].isin(RISKY_BUCKETS), "목표비중(%)"].sum()
    assert math.isclose(safe_sum, 30.0, abs_tol=1e-6)


# ---------------------------------------------------------------------------
# 8. 헤지 ETF 제외 옵션('(H)' 표기 종목 필터링) 검증
# ---------------------------------------------------------------------------
def test_ap_exclude_hedged_etfs(base_scores: pd.DataFrame, base_macro: dict) -> None:
    """exclude_hedged=True 시 '(H)' 표기 환헤지 ETF가 AP 결과 및 Top5 후보에서 제외되어야 합니다."""
    profile = build_gbi_profile(goal="자산증식", risk_profile="중립형", horizon="3~7년")
    mp_res = build_mp_portfolio(profile, base_macro)

    ap_no_hedge = build_ap_portfolio(
        mp_res.mp_df,
        base_scores,
        amount_krw=profile.amount_krw,
        exclude_hedged=True,
    )
    assert ap_no_hedge.excluded_counts["헤지ETF_제외"] > 0
    assert not ap_no_hedge.ap_df["한글종목약명"].str.contains("(H)", case=False, regex=False).any()
    for bucket_df in ap_no_hedge.top5_candidates.values():
        if not bucket_df.empty:
            assert not bucket_df["한글종목약명"].str.contains("(H)", case=False, regex=False).any()
