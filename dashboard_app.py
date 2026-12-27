"""
MultiFactorETF 통합 대시보드 실행 진입점 (Plotly Dash).

기존 Streamlit 기반 `dashboard_app.py`와 자산배분 시뮬레이터를 하나의 Plotly Dash
통합 대시보드(6개 탭: GBI · MACRO · MP · AP · ETF 랭킹 순위표 · ETF 비교 분석)로
통합했습니다.

실행 방법:
    python dashboard_app.py
    # 또는
    python examples/run_dashboard_demo.py
"""

from __future__ import annotations

import MultiFactorETF


def main() -> None:
    dashboard = MultiFactorETF.get_dashboard()
    dashboard.run()


if __name__ == "__main__":
    main()
