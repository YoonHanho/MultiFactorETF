"""
MultiFactorETF 도서 독자용 자산배분 시뮬레이션 대시보드 패키지.

3줄 실행 인터페이스:
    import MultiFactorETF
    dashboard = MultiFactorETF.get_dashboard()
    dashboard.run()
"""

from __future__ import annotations

from .dashboard import DashboardApp, get_dashboard
from .data_loader import (
    DEFAULT_GITHUB_RAW_BASE_URL,
    SUPPORTED_MODELS,
    DataLoader,
    clear_cache,
    load_etf_scores,
    load_macro_data,
)
from .engine import (
    ASSET_BUCKETS,
    APResult,
    GBIProfile,
    MPResult,
    build_ap_portfolio,
    build_gbi_profile,
    build_mp_portfolio,
    recommend_scoring_model,
    score_survey,
)

__all__ = [
    "DashboardApp",
    "get_dashboard",
    "DEFAULT_GITHUB_RAW_BASE_URL",
    "SUPPORTED_MODELS",
    "ASSET_BUCKETS",
    "DataLoader",
    "load_macro_data",
    "load_etf_scores",
    "clear_cache",
    "GBIProfile",
    "MPResult",
    "APResult",
    "score_survey",
    "recommend_scoring_model",
    "build_gbi_profile",
    "build_mp_portfolio",
    "build_ap_portfolio",
]
