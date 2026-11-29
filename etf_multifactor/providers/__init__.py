"""
시장별 ETF 데이터 수집 Provider 패키지.

국내(KRX/Naver) 및 해외(US 등) 시장별로 데이터 소스를 추상화하여
동일한 파이프라인과 스코어링 엔진을 재사용할 수 있도록 합니다.
"""

from .base import BaseMarketProvider
from .krx_naver import KRXNaverProvider
from .us_template import USMarketProviderTemplate


def create_provider(market: str, **kwargs) -> BaseMarketProvider:
    """시장 코드('KR', 'US' 등)에 맞는 데이터 Provider 인스턴스를 생성합니다."""
    code = market.strip().upper()
    if code == "KR":
        return KRXNaverProvider(**kwargs)
    if code == "US":
        return USMarketProviderTemplate(**kwargs)
    raise ValueError(f"지원하지 않는 시장 코드입니다: '{market}'. (지원: KR, US-template)")


__all__ = [
    "BaseMarketProvider",
    "KRXNaverProvider",
    "USMarketProviderTemplate",
    "create_provider",
]
