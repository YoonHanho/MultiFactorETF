"""
ETF 멀티팩터 스코어링 5단계 배치 파이프라인 오케스트레이터.

실행 순서:
  Step 1. ETF Listing 다운로드 및 분석 대상 선별
  Step 2. 종목별 최근 1년치 시세 추출 및 유동성·수익성·안정성 지표 산출
  Step 3. 네이버 증권 종목정보 크롤링 (효율성: 총보수·추적오차·괴리율, 분산도: 상위 3/10종목 비중)
  Step 4. Step 1~3 결과 병합(Merge) -> ETF Score 마스터 파일 생성 및 저장
  Step 5. 지정 모델(기본형/공격형/안정형/장기형) 멀티팩터 스코어 및 4개 그룹별 순위 산출
"""

from __future__ import annotations

import logging
import time

import pandas as pd

from .config import MODEL_WEIGHTS, PipelineConfig, ScoringConfig, resolve_model_name
from .metrics import calculate_price_metrics_table
from .providers import BaseMarketProvider, create_provider
from .scoring import calculate_multifactor_score
from .storage import BatchStorage

logger = logging.getLogger(__name__)

# 마스터 파일에 보존할 Listing 기본 컬럼 목록
LISTING_KEEP_COLUMNS: tuple[str, ...] = (
    "표준코드",
    "단축코드",
    "한글종목약명",
    "한글종목명",
    "상장일",
    "상장경과일",
    "기초지수명",
    "기초시장분류",
    "기초자산분류",
    "그룹",
    "운용사",
    "복제방법",
    "상장좌수",
    "과세유형",
)


class ETFMultifactorPipeline:
    """ETF 멀티팩터 스코어링 일자별 배치 파이프라인."""

    def __init__(
        self,
        config: PipelineConfig | None = None,
        provider: BaseMarketProvider | None = None,
        show_progress: bool = True,
    ) -> None:
        self.config = config or PipelineConfig()
        self.base_ts = pd.Timestamp(self.config.base_date).normalize()
        self.storage = BatchStorage(
            base_date=self.config.base_date,
            output_dir=self.config.output_dir,
            cache_dir=self.config.cache_dir,
            save_parquet=self.config.save_parquet,
        )
        self.provider = provider or create_provider(
            market=self.config.market,
            listing_source=self.config.listing_source,
            price_workers=self.config.price_workers,
            naver_workers=self.config.naver_workers,
            request_timeout=self.config.request_timeout,
            max_retries=self.config.max_retries,
            show_progress=show_progress,
        )

    def build_master(self, force_refresh: bool = False) -> pd.DataFrame:
        """
        Step 1 ~ Step 4를 수행하여 ETF Score 마스터 DataFrame을 생성하고 저장합니다.
        동일 기준일 캐시가 있으면 재사용하여 배치 재실행 시간을 최소화합니다.
        """
        t0 = time.perf_counter()
        use_cache = self.config.use_cache and not force_refresh and self.config.sample_limit is None

        # --------------------------------------------------------------
        # Step 1: ETF Listing 다운로드 및 분석 대상 선별
        # --------------------------------------------------------------
        if use_cache and self.storage.has_cache("step1_listing"):
            listing_df = self.storage.load_cache("step1_listing")
        else:
            listing_df = self.provider.fetch_listing(
                base_date=self.base_ts,
                min_listed_days=self.config.min_listed_days,
            )
            if self.config.sample_limit is not None:
                # 테스트 실행 시 4개 그룹이 골고루 포함되도록 균등 샘플링
                per_group = max(1, self.config.sample_limit // max(1, listing_df["그룹"].nunique()))
                listing_df = (
                    listing_df.groupby("그룹", group_keys=False)
                    .head(per_group)
                    .head(self.config.sample_limit)
                    .reset_index(drop=True)
                )
                logger.info("샘플 모드 적용: %d종목으로 제한", len(listing_df))
            elif self.config.use_cache:
                self.storage.save_cache("step1_listing", listing_df)

        tickers = listing_df["단축코드"].tolist()

        # --------------------------------------------------------------
        # Step 2: 시세 추출 및 유동성·수익성·안정성 지표 계산
        # --------------------------------------------------------------
        if use_cache and self.storage.has_cache("step2_price_metrics"):
            price_metrics_df = self.storage.load_cache("step2_price_metrics")
        else:
            start_ts = self.base_ts - pd.Timedelta(days=self.config.lookback_days)
            price_map = self.provider.fetch_price_history(
                tickers=tickers,
                start_date=start_ts,
                end_date=self.base_ts,
            )
            price_metrics_df = calculate_price_metrics_table(
                listing_df=listing_df,
                price_map=price_map,
                trading_days_per_year=self.config.trading_days_per_year,
                risk_free_rate=self.config.risk_free_rate,
            )
            if self.config.use_cache and self.config.sample_limit is None:
                self.storage.save_cache("step2_price_metrics", price_metrics_df)

        # --------------------------------------------------------------
        # Step 2-1: 유동성/규모 최소 기준 제외 조건 적용 (Step 3 크롤링 전 사전 필터링)
        #   - 최종일 기준 시가총액 50억 미만 제외
        #   - 최근 1개월 일평균 거래량 100주 미만 제외
        # --------------------------------------------------------------
        before_filter = len(listing_df)
        valid_mask = pd.Series(True, index=price_metrics_df.index)
        if self.config.min_market_cap > 0 and "시가총액" in price_metrics_df.columns:
            valid_mask &= price_metrics_df["시가총액"].fillna(-1.0) >= self.config.min_market_cap
        if self.config.min_avg_volume_1m > 0 and "일평균거래량_1개월" in price_metrics_df.columns:
            valid_mask &= price_metrics_df["일평균거래량_1개월"].fillna(-1.0) >= self.config.min_avg_volume_1m

        valid_codes = set(price_metrics_df.loc[valid_mask, "단축코드"].tolist())
        listing_df = listing_df[listing_df["단축코드"].isin(valid_codes)].copy().reset_index(drop=True)
        price_metrics_df = price_metrics_df[price_metrics_df["단축코드"].isin(valid_codes)].copy().reset_index(drop=True)
        logger.info(
            "유동성/규모 제외 조건 적용 (시총 >= %.1f억, 1M 일평균 거래량 >= %.0f): %d종목 -> %d종목 (%d종목 제외)",
            self.config.min_market_cap,
            self.config.min_avg_volume_1m,
            before_filter,
            len(listing_df),
            before_filter - len(listing_df),
        )

        # --------------------------------------------------------------
        # Step 3: 네이버 증권 종목정보 크롤링 (효율성 + 분산도)
        # --------------------------------------------------------------
        if use_cache and self.storage.has_cache("step3_fundamentals"):
            fundamentals_df = self.storage.load_cache("step3_fundamentals")
        else:
            fundamentals_df = self.provider.fetch_fundamentals(listing_df)
            if self.config.use_cache and self.config.sample_limit is None:
                self.storage.save_cache("step3_fundamentals", fundamentals_df)

        # --------------------------------------------------------------
        # Step 4: 1, 2, 3번 결과 Merge -> ETF Score 마스터 파일 생성
        # --------------------------------------------------------------
        keep_cols = [c for c in LISTING_KEEP_COLUMNS if c in listing_df.columns]
        master_df = listing_df[keep_cols].copy()
        master_df.insert(0, "기준일자", self.config.base_date)

        master_df = master_df.merge(price_metrics_df, on="단축코드", how="left")
        master_df = master_df.merge(fundamentals_df, on="단축코드", how="left")

        self.storage.save_dataframe(master_df, stem="etf_score_master")
        elapsed = time.perf_counter() - t0
        logger.info("Step 1~4 마스터 파일 생성 완료: %d종목 (소요시간: %.1f초)", len(master_df), elapsed)
        return master_df

    def score_models(
        self,
        master_df: pd.DataFrame,
        models: list[str] | None = None,
        scoring_config: ScoringConfig | None = None,
    ) -> dict[str, pd.DataFrame]:
        """
        Step 5: 마스터 DataFrame을 기반으로 지정된 모델(들)의 멀티팩터 스코어를 산출 및 저장합니다.

        models가 None이면 4개 모델(기본형, 공격형, 안정형, 장기형) 전체를 산출합니다.
        """
        target_models = [resolve_model_name(m) for m in models] if models else list(MODEL_WEIGHTS.keys())
        results: dict[str, pd.DataFrame] = {}

        for model_name in target_models:
            cfg = ScoringConfig(
                model_name=model_name,
                normalize_by_group=scoring_config.normalize_by_group if scoring_config else True,
                missing_strategy=scoring_config.missing_strategy if scoring_config else "reweight",
                min_valid_weight_ratio=scoring_config.min_valid_weight_ratio if scoring_config else 0.5,
                min_market_cap=(
                    scoring_config.min_market_cap if scoring_config else self.config.min_market_cap
                ),
                min_avg_volume_1m=(
                    scoring_config.min_avg_volume_1m if scoring_config else self.config.min_avg_volume_1m
                ),
                exclude_bottom_liquidity_pct=(
                    scoring_config.exclude_bottom_liquidity_pct if scoring_config else 0.0
                ),
            )
            scored_df = calculate_multifactor_score(master_df, model_name=model_name, config=cfg)
            self.storage.save_dataframe(scored_df, stem=f"etf_score_{model_name}")
            results[model_name] = scored_df

        return results

    def run(
        self,
        models: list[str] | None = None,
        scoring_config: ScoringConfig | None = None,
        score_only: bool = False,
        force_refresh: bool = False,
    ) -> tuple[pd.DataFrame, dict[str, pd.DataFrame]]:
        """전체 5단계 파이프라인을 실행합니다."""
        if score_only:
            master_df = self.storage.load_master()
        else:
            master_df = self.build_master(force_refresh=force_refresh)

        scores = self.score_models(
            master_df=master_df,
            models=models,
            scoring_config=scoring_config,
        )
        return master_df, scores
