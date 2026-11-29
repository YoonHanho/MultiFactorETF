"""
ETF 멀티팩터 스코어링 설정 및 팩터/모델 정의 모듈.

평가영역, 개별 지표의 평가방향과 상대 비중, 4가지 스코어링 모델(기본형/공격형/안정형/장기형),
그리고 일자별 배치 실행을 위한 파이프라인 설정을 중앙에서 관리합니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

# 평가방향 타입 정의
# - higher_is_better: 높을수록 우수 (수익률, 샤프지수, 시가총액, 거래대금)
# - lower_is_better: 낮을수록 우수 (변동성, MDD 크기, 총보수, 상위 비중)
# - closer_to_zero: 0에 수렴할수록 우수 (추적오차, 괴리율 -> 절대값이 작을수록 우수)
DirectionType = Literal["higher_is_better", "lower_is_better", "closer_to_zero"]

# 결측치 처리 방식
# - reweight: 유효한 지표들의 가중치 합으로 동적 재가중 (권장, 채권/합성 ETF 등 일부 지표 누락 시 공정성 확보)
# - neutral: 결측 지표의 백분위 점수를 중립값(50점)으로 대체
# - zero: 결측 지표에 0점 부여
MissingStrategy = Literal["reweight", "neutral", "zero"]

# 기본 KRX ETF 전종목 기본정보 CSV URL
DEFAULT_KRX_LISTING_URL = (
    "https://github.com/YoonHanho/MultiFactorData/raw/refs/heads/main/"
    "krx%20data%20market%20ETF%EC%A0%84%EC%A2%85%EB%AA%A9%EA%B8%B0%EB%B3%B8%EC%A0%95%EB%B3%B4.csv"
)


@dataclass(frozen=True)
class FactorSpec:
    """개별 멀티팩터 지표 명세."""

    column: str  # 마스터 DataFrame 내 컬럼명
    category: str  # 소속 평가영역 (수익성, 안정성, 효율성, 유동성, 분산도)
    base_weight: float  # 기본형 기준 상대 비중 (영역 내 정규화에 사용)
    direction: DirectionType  # 평가방향
    description: str  # 한글 설명


# 15개 멀티팩터 지표 정의 (기본형 평가표 기준)
# 참고: 기본형 표에서 수익성 세부 비중 합은 5+5+5+7.5 = 22.5%이며 영역 비중은 25%입니다.
#       get_model_factor_weights()에서 각 영역 내부 비중을 1.0으로 정규화한 뒤
#       모델별 영역 비중을 곱하여 4개 모델 모두 총합이 정확히 100%(1.0)가 되도록 산출합니다.
FACTOR_SPECS: tuple[FactorSpec, ...] = (
    # 1. 수익성
    FactorSpec("수익률_1개월", "수익성", 5.0, "higher_is_better", "최근 1개월 수익률 (%)"),
    FactorSpec("수익률_3개월", "수익성", 5.0, "higher_is_better", "최근 3개월 수익률 (%)"),
    FactorSpec("수익률_6개월", "수익성", 5.0, "higher_is_better", "최근 6개월 수익률 (%)"),
    FactorSpec("수익률_12개월", "수익성", 7.5, "higher_is_better", "최근 12개월 수익률 (%)"),
    # 2. 안정성
    FactorSpec("변동성", "안정성", 7.5, "lower_is_better", "최근 1년 연율화 변동성 (%)"),
    FactorSpec("MDD", "안정성", 7.5, "lower_is_better", "최근 1년 최대낙폭 절대값 (%)"),
    FactorSpec("샤프지수", "안정성", 10.0, "higher_is_better", "최근 1년 이스라엘센 수정 샤프지수"),
    # 3. 효율성
    FactorSpec("총보수", "효율성", 10.0, "lower_is_better", "연간 총보수 (%)"),
    FactorSpec("추적오차", "효율성", 5.0, "closer_to_zero", "추적오차 (%) - 0에 수렴할수록 우수"),
    FactorSpec("괴리율", "효율성", 5.0, "closer_to_zero", "괴리율 (%) - 0에 수렴할수록 우수"),
    # 4. 유동성
    FactorSpec("일평균거래대금_1개월", "유동성", 7.5, "higher_is_better", "최근 1개월 일평균 거래대금 (억원)"),
    FactorSpec("시가총액", "유동성", 7.5, "higher_is_better", "시가총액 = 상장좌수 × 종가 (억원)"),
    # 5. 분산도
    FactorSpec("상위3종목비중", "분산도", 5.0, "lower_is_better", "포트폴리오 상위 3개 종목 비중 합 (%)"),
    FactorSpec("상위10종목비중", "분산도", 5.0, "lower_is_better", "포트폴리오 상위 10개 종목 비중 합 (%)"),
    FactorSpec("편입종목수", "분산도", 5.0, "higher_is_better", "포트폴리오 구성 종목수 (개)"),
)

# 4가지 멀티팩터 스코어링 모델별 평가영역 비중 (합계 = 1.0)
MODEL_WEIGHTS: dict[str, dict[str, float]] = {
    "기본형": {
        "수익성": 0.25,
        "안정성": 0.25,
        "효율성": 0.20,
        "유동성": 0.15,
        "분산도": 0.15,
    },
    "공격형": {
        "수익성": 0.40,
        "안정성": 0.15,
        "효율성": 0.15,
        "유동성": 0.15,
        "분산도": 0.15,
    },
    "안정형": {
        "수익성": 0.15,
        "안정성": 0.35,
        "효율성": 0.25,
        "유동성": 0.10,
        "분산도": 0.15,
    },
    "장기형": {
        "수익성": 0.20,
        "안정성": 0.25,
        "효율성": 0.25,
        "유동성": 0.10,
        "분산도": 0.20,
    },
}

# 영문 모델 별칭 지원 (CLI 편의성)
MODEL_ALIASES: dict[str, str] = {
    "default": "기본형",
    "balanced": "기본형",
    "aggressive": "공격형",
    "stable": "안정형",
    "defensive": "안정형",
    "longterm": "장기형",
    "long_term": "장기형",
}

# 4개 평가 그룹 목록
ASSET_GROUPS: tuple[str, ...] = ("국내주식", "해외주식", "국내채권", "해외채권")


def resolve_model_name(model_name: str) -> str:
    """한글 모델명 또는 영문 별칭을 표준 한글 모델명으로 변환합니다."""
    normalized = model_name.strip().lower()
    if model_name in MODEL_WEIGHTS:
        return model_name
    if normalized in MODEL_ALIASES:
        return MODEL_ALIASES[normalized]
    available = ", ".join(MODEL_WEIGHTS.keys())
    raise ValueError(f"지원하지 않는 모델 유형입니다: '{model_name}'. 사용 가능 모델: {available}")


def get_model_factor_weights(model_name: str) -> dict[str, float]:
    """
    지정된 모델 유형에 따라 15개 개별 지표의 최종 가중치(합계=1.0)를 자동 계산합니다.

    각 평가영역 내부의 지표 상대 비율을 정규화한 뒤 모델의 영역 비중을 곱하므로,
    모든 모델에서 가중치 합계가 정확히 1.0(100%)이 됩니다.
    """
    resolved = resolve_model_name(model_name)
    category_weights = MODEL_WEIGHTS[resolved]

    # 평가영역별 기본 비중 합계 계산
    category_base_sums: dict[str, float] = {}
    for spec in FACTOR_SPECS:
        category_base_sums[spec.category] = category_base_sums.get(spec.category, 0.0) + spec.base_weight

    # 개별 지표 최종 가중치 = 영역 비중 * (지표 기본비중 / 영역 기본비중 합계)
    factor_weights: dict[str, float] = {}
    for spec in FACTOR_SPECS:
        intra_ratio = spec.base_weight / category_base_sums[spec.category]
        factor_weights[spec.column] = category_weights[spec.category] * intra_ratio

    return factor_weights


@dataclass
class ScoringConfig:
    """멀티팩터 스코어링 세부 설정."""

    model_name: str = "기본형"
    normalize_by_group: bool = True  # True: 4개 자산군 그룹 내 백분위 계산, False: 전체 유니버스 기준
    missing_strategy: MissingStrategy = "reweight"  # 결측치 처리 전략
    min_valid_weight_ratio: float = 0.5  # 최소 유효 가중치 비율 (미달 시 종합점수 NaN 처리)
    min_market_cap: float = 50.0  # 제외 조건: 최종일 기준 시가총액 50억 미만 제외 (억원 단위)
    min_avg_volume_1m: float = 100.0  # 제외 조건: 최근 1개월 일평균 거래량 100주 미만 제외
    exclude_bottom_liquidity_pct: float = 0.0  # 추가 분석 요건: 시총/거래대금 하위 N% 제외 (0.0이면 미적용)


@dataclass
class PipelineConfig:
    """일자별 배치 파이프라인 전체 설정."""

    base_date: str = field(default_factory=lambda: date.today().strftime("%Y%m%d"))
    market: str = "KR"  # 시장 구분 (KR: 국내상장, 향후 US 등 확장)
    listing_source: str = DEFAULT_KRX_LISTING_URL  # URL 또는 로컬 CSV 파일 경로
    min_listed_days: int = 180  # 최소 상장 경과일 (180일 미만 신규 ETF 제외)
    min_market_cap: float = 50.0  # 최종일 기준 최소 시가총액 (억원, 50억 미만 제외)
    min_avg_volume_1m: float = 100.0  # 최근 1개월 최소 일평균 거래량 (주, 100 미만 제외)
    lookback_days: int = 390  # 1년(약 252거래일) 시세 확보를 위한 여유 조회 일수 (주말/휴일 포함)
    trading_days_per_year: int = 252  # 연율화 기준 거래일수
    risk_free_rate: float = 0.03  # 샤프지수 산출용 연 무위험수익률 (기본 3.0%)

    # 성능 최적화 설정 (병렬 처리 및 요청 제어)
    price_workers: int = 12  # FinanceDataReader 시세 수집 스레드 수
    naver_workers: int = 16  # 네이버 증권 API 수집 스레드 수
    request_timeout: int = 15  # HTTP 요청 타임아웃 (초)
    max_retries: int = 3  # 네트워크 오류 시 최대 재시도 횟수

    # 배치 디렉토리 및 캐싱 설정
    output_dir: Path = field(default_factory=lambda: Path("output"))
    cache_dir: Path = field(default_factory=lambda: Path("cache"))
    use_cache: bool = True  # 동일 기준일 캐시 존재 시 재사용
    save_parquet: bool = True  # Parquet 포맷 병행 저장 (대용량/후속 분석 고속 로딩용)
    sample_limit: int | None = None  # 테스트/디버깅용 상위 N개 종목 제한 (None이면 전종목)
