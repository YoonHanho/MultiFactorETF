"""
해외상장 ETF(미국 등) 확장용 Provider 템플릿 모듈.

향후 미국상장 ETF(SPY, QQQ, TLT 등)로 멀티팩터 스코어링을 확장할 때
이 클래스를 완성하면 지표 산출(metrics.py), 4가지 모델 스코어링(scoring.py),
일자별 배치 저장(storage.py)을 코드 수정 없이 그대로 재사용할 수 있습니다.
"""

from __future__ import annotations

import pandas as pd

from .base import BaseMarketProvider


class USMarketProviderTemplate(BaseMarketProvider):
    """
    해외상장(미국) ETF 데이터 수집 확장 템플릿.

    구현 가이드:
    1. fetch_listing():
       - ETFdb / Finnhub / SEC / 로컬 CSV 등에서 미국 ETF 마스터 로드
       - 레버리지·인버스 제외, 주식/채권 필터링, 상장 180일 이상 필터링
       - 표준 컬럼 ['단축코드', '한글종목약명', '상장일', '기초시장분류', '기초자산분류', '그룹', '상장좌수'] 매핑
    2. fetch_price_history():
       - yfinance 또는 FinanceDataReader(티커)로 최근 1년치 일별 시세 병렬 수집
    3. fetch_fundamentals():
       - yfinance Ticker.info / fund_holding_info 또는 ETF.com API에서
         expenseRatio(총보수), trackingError(추적오차), premium/discount(괴리율),
         top_holdings(상위 3/10종목 비중) 추출
    """

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs

    def fetch_listing(self, base_date: pd.Timestamp, min_listed_days: int = 180) -> pd.DataFrame:
        raise NotImplementedError(
            "USMarketProviderTemplate은 해외 ETF 확장용 템플릿입니다. "
            "yfinance 또는 외부 ETF 마스터 소스를 연동하여 구현하세요."
        )

    def fetch_price_history(
        self,
        tickers: list[str],
        start_date: pd.Timestamp,
        end_date: pd.Timestamp,
    ) -> dict[str, pd.DataFrame]:
        raise NotImplementedError("해외 ETF 시세 수집 메서드를 구현하세요.")

    def fetch_fundamentals(self, listing_df: pd.DataFrame) -> pd.DataFrame:
        raise NotImplementedError("해외 ETF 펀더멘털(총보수/추적오차/괴리율/보유비중) 수집 메서드를 구현하세요.")
