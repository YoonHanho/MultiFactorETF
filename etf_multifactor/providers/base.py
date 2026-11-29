"""
시장별 ETF 데이터 수집기 추상 인터페이스 모듈.

국내상장 ETF뿐만 아니라 향후 미국/글로벌 상장 ETF로 알고리즘을 확장할 때,
이 추상 클래스를 상속하여 3가지 메서드만 구현하면 동일한 지표 산출·스코어링 엔진을
그대로 재사용할 수 있습니다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import pandas as pd


@dataclass
class FundamentalRecord:
    """개별 ETF의 효율성(보수·추적오차·괴리율) 및 분산도(상위 비중) 수집 결과."""

    단축코드: str
    총보수: float | None = None
    추적오차: float | None = None
    괴리율: float | None = None
    상위3종목비중: float | None = None
    상위10종목비중: float | None = None
    편입종목수: int | None = None
    수집오류: str | None = None


class BaseMarketProvider(ABC):
    """
    시장별 ETF 데이터 수집을 위한 추상 기본 클래스.

    표준 출력 스키마 계약(Contract):
    1) fetch_listing() 반환 DataFrame 필수 컬럼:
       - 단축코드 (str): 종목 식별 코드 (티커)
       - 한글종목약명 (str): 표시용 종목명
       - 상장일 (datetime64): 상장 일자
       - 기초시장분류 (str): '국내' | '해외'
       - 기초자산분류 (str): '주식' | '채권'
       - 그룹 (str): '국내주식' | '해외주식' | '국내채권' | '해외채권'
       - 상장좌수 (float): 시가총액 계산용 상장 좌수 (또는 발행주식수)
    2) fetch_price_history() 반환 dict[str, pd.DataFrame]:
       - key: 단축코드
       - value: DatetimeIndex, 최소 ['Close', 'Volume'] 컬럼 포함
    3) fetch_fundamentals() 반환 pd.DataFrame:
       - 컬럼: ['단축코드', '총보수', '추적오차', '괴리율', '상위3종목비중', '상위10종목비중', '편입종목수']
    """

    @abstractmethod
    def fetch_listing(self, base_date: pd.Timestamp, min_listed_days: int = 180) -> pd.DataFrame:
        """분석 대상 ETF 종목 리스트를 다운로드하고 선별 규칙을 적용하여 반환합니다."""

    @abstractmethod
    def fetch_price_history(
        self,
        tickers: list[str],
        start_date: pd.Timestamp,
        end_date: pd.Timestamp,
    ) -> dict[str, pd.DataFrame]:
        """종목 코드 목록에 대한 일별 시세(Close, Volume)를 병렬 수집하여 반환합니다."""

    @abstractmethod
    def fetch_fundamentals(
        self,
        listing_df: pd.DataFrame,
    ) -> pd.DataFrame:
        """효율성(총보수, 추적오차, 괴리율) 및 분산도(상위 3/10종목 비중)를 병렬 수집합니다."""
