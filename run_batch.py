"""
국내상장 ETF 멀티팩터 스코어링 일자별 배치 실행 CLI 스크립트.

사용 예시:
  # 기본 실행 (오늘 기준, 4개 모델 전체 산출)
  python run_batch.py

  # 특정 모델(공격형)만 실행
  python run_batch.py --model 공격형

  # 특정 기준일 지정 + 캐시 무시하고 새로 수집
  python run_batch.py --date 20261129 --force-refresh

  # 이미 생성된 마스터 파일로 스코어링만 빠르게 재실행 (모델/옵션 테스트용)
  python run_batch.py --score-only --model all

  # 빠른 테스트 실행 (그룹별 균등 샘플 20종목)
  python run_batch.py --sample 20 --model 기본형
"""

from __future__ import annotations

import argparse
from datetime import date
import logging
from pathlib import Path
import sys
import time

from etf_multifactor.config import (
    DEFAULT_KRX_LISTING_URL,
    MODEL_WEIGHTS,
    PipelineConfig,
    ScoringConfig,
)
from etf_multifactor.pipeline import ETFMultifactorPipeline


def setup_logging(verbose: bool = False) -> None:
    """배치 실행용 로깅 포맷을 초기화합니다."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[logging.StreamHandler(sys.stdout)],
    )


def parse_args() -> argparse.Namespace:
    """CLI 인자를 파싱합니다."""
    parser = argparse.ArgumentParser(
        description="국내상장 ETF 멀티팩터 스코어링 일자별 배치 파이프라인",
    )
    parser.add_argument(
        "--date",
        type=str,
        default=date.today().strftime("%Y%m%d"),
        help="배치 기준일자 (YYYYMMDD, 기본값: 오늘)",
    )
    parser.add_argument(
        "--market",
        type=str,
        default="KR",
        help="시장 코드 (기본값: KR, 향후 US 확장 지원)",
    )
    parser.add_argument(
        "--listing-source",
        type=str,
        default=DEFAULT_KRX_LISTING_URL,
        help="KRX ETF 기본정보 CSV URL 또는 로컬 파일 경로",
    )
    parser.add_argument(
        "--model",
        type=str,
        default="all",
        help="스코어링 모델 (기본형 | 공격형 | 안정형 | 장기형 | all, 기본값: all)",
    )
    parser.add_argument(
        "--risk-free-rate",
        type=float,
        default=0.03,
        help="수정 샤프지수 산출용 연 무위험수익률 (기본값: 0.03 = 3%%)",
    )
    parser.add_argument(
        "--min-market-cap",
        type=float,
        default=50.0,
        help="제외 조건: 최종일 기준 최소 시가총액 (억원, 기본값: 50.0 -> 50억 미만 제외)",
    )
    parser.add_argument(
        "--min-avg-volume",
        type=float,
        default=100.0,
        help="제외 조건: 최근 1개월 일평균 최소 거래량 (주, 기본값: 100.0 -> 100주 미만 제외)",
    )
    parser.add_argument(
        "--normalize-scope",
        choices=("group", "all"),
        default="group",
        help="지표 백분위 정규화 기준 (group: 4개 자산군별, all: 전체 유니버스, 기본값: group)",
    )
    parser.add_argument(
        "--missing-strategy",
        choices=("reweight", "neutral", "zero"),
        default="reweight",
        help="결측 지표 처리 전략 (기본값: reweight)",
    )
    parser.add_argument(
        "--exclude-bottom-liquidity",
        type=float,
        default=0.0,
        help="(추가 분석 옵션) 그룹별 시가총액·거래대금 하위 N%% 제외 (예: 0.1 = 하위 10%% 제외)",
    )
    parser.add_argument(
        "--price-workers",
        type=int,
        default=12,
        help="시세 수집 병렬 스레드 수 (기본값: 12)",
    )
    parser.add_argument(
        "--naver-workers",
        type=int,
        default=16,
        help="네이버 증권 API 수집 병렬 스레드 수 (기본값: 16)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="결과물 저장 디렉토리 (기본값: output)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path("cache"),
        help="일자별 캐시 디렉토리 (기본값: cache)",
    )
    parser.add_argument(
        "--score-only",
        action="store_true",
        help="이미 생성된 마스터 파일로 Step 5 스코어링만 재실행",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="기존 캐시를 무시하고 전체 데이터를 새로 수집",
    )
    parser.add_argument(
        "--no-progress",
        action="store_true",
        help="진행률 표시줄(tqdm) 비활성화 (크론/배치 로그용)",
    )
    parser.add_argument(
        "--sample",
        type=int,
        default=None,
        help="테스트용 상위 N개 종목만 실행 (그룹별 균등 샘플링)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="상세 디버그 로그 출력",
    )
    return parser.parse_args()


def print_summary(scores: dict) -> None:
    """모델별·그룹별 상위 3개 ETF 요약 결과를 콘솔에 출력합니다."""
    for model_name, df in scores.items():
        print(f"\n================ [{model_name}] 그룹별 TOP 3 ETF ================")
        for group_name, grp in df.groupby("그룹"):
            top3 = grp.dropna(subset=["종합점수"]).head(3)
            print(f"\n▶ {group_name} (평가 종목 수: {int(grp['종합점수'].notna().sum())}개)")
            for _, row in top3.iterrows():
                print(
                    f"  {int(row['종합순위']):2d}위 (상위 {row['종합순위퍼센트']:5.1f}%) | "
                    f"[{row['단축코드']}] {row['한글종목약명']} | "
                    f"종합 {row['종합점수']:5.2f}점 "
                    f"(수익 {row['점수_수익성']:4.1f} / 안정 {row['점수_안정성']:4.1f} / "
                    f"효율 {row['점수_효율성']:4.1f} / 유동 {row['점수_유동성']:4.1f} / "
                    f"분산 {row['점수_분산도']:4.1f})"
                )


def main() -> None:
    args = parse_args()
    setup_logging(verbose=args.verbose)
    t_start = time.perf_counter()

    pipeline_cfg = PipelineConfig(
        base_date=args.date,
        market=args.market,
        listing_source=args.listing_source,
        min_market_cap=args.min_market_cap,
        min_avg_volume_1m=args.min_avg_volume,
        risk_free_rate=args.risk_free_rate,
        price_workers=args.price_workers,
        naver_workers=args.naver_workers,
        output_dir=args.output_dir,
        cache_dir=args.cache_dir,
        sample_limit=args.sample,
    )

    models = list(MODEL_WEIGHTS.keys()) if args.model.lower() == "all" else [args.model]
    scoring_cfg = ScoringConfig(
        model_name=models[0],
        normalize_by_group=(args.normalize_scope == "group"),
        missing_strategy=args.missing_strategy,
        min_market_cap=args.min_market_cap,
        min_avg_volume_1m=args.min_avg_volume,
        exclude_bottom_liquidity_pct=args.exclude_bottom_liquidity,
    )

    pipeline = ETFMultifactorPipeline(
        config=pipeline_cfg,
        show_progress=not args.no_progress,
    )
    _, scores = pipeline.run(
        models=models,
        scoring_config=scoring_cfg,
        score_only=args.score_only,
        force_refresh=args.force_refresh,
    )

    print_summary(scores)
    print(f"\n전체 배치 실행 완료 (총 소요시간: {time.perf_counter() - t_start:.1f}초)")
    print(f"저장 위치: {(args.output_dir / args.date).resolve()}")


if __name__ == "__main__":
    main()
