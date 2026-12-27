"""
Phase 3 단위·스모크 테스트: Plotly Dash 4단계 대시보드 UI, 3줄 실행 API 및 콜백 검증.
"""

from __future__ import annotations

import inspect

import MultiFactorETF
from MultiFactorETF.dashboard.app import DashboardApp


def test_get_dashboard_three_line_api_and_themes() -> None:
    """get_dashboard()가 dark/light 테마로 DashboardApp을 정상 생성하고 app.run()을 사용하는지 검증합니다."""
    dark_dash = MultiFactorETF.get_dashboard(data_source="local", theme="dark")
    light_dash = MultiFactorETF.get_dashboard(data_source="fallback", theme="light")

    assert isinstance(dark_dash, DashboardApp)
    assert isinstance(light_dash, DashboardApp)
    assert hasattr(dark_dash, "run")
    assert hasattr(dark_dash.app, "run")

    # deprecated된 run_server() 미사용 확인
    run_source = inspect.getsource(DashboardApp.run)
    assert "run_server" not in run_source
    assert "self.app.run(" in run_source


def test_dash_http_routes_layout_and_dependencies() -> None:
    """Flask test_client로 Dash 메인 페이지, 레이아웃 JSON, 콜백 의존성 엔드포인트를 검증합니다."""
    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")
    client = dashboard.server.test_client()

    resp_index = client.get("/")
    assert resp_index.status_code == 200
    assert b"MultiFactorETF" in resp_index.data

    resp_layout = client.get("/_dash-layout")
    assert resp_layout.status_code == 200
    layout_json = resp_layout.get_json()
    assert layout_json is not None

    resp_deps = client.get("/_dash-dependencies")
    assert resp_deps.status_code == 200
    deps = resp_deps.get_json()
    assert isinstance(deps, list) and len(deps) >= 7


def test_dash_mp_ap_callback_execution() -> None:
    """핵심 MP+AP 통합 콜백이 오류 없이 차트·테이블·Top5 후보·KPI를 생성하는지 검증합니다."""
    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")

    # 등록된 콜백 중 update_mp_and_ap 탐색 후 직접 호출
    target_cb = None
    for cb_info in dashboard.app.callback_map.values():
        fn = cb_info.get("callback")
        if fn is not None and getattr(fn, "__name__", "") == "update_mp_and_ap":
            target_cb = fn
            break

    assert target_cb is not None, "update_mp_and_ap 콜백이 등록되지 않았습니다."

    # Dash wrapped callback 대신 원본 함수(__wrapped__) 호출
    raw_fn = getattr(target_cb, "__wrapped__", target_cb)
    outputs = raw_fn(
        "자산증식",      # goal
        "공격형",        # risk
        "7년 이상",      # horizon
        "IRP/DC",        # account (70% 상한 발동)
        50_000_000,      # amount
        1.0,             # growth
        -1.13,           # liquidity
        0.38,            # credit
        -0.38,           # market_factor
        "AUTO",          # model_choice
        2,               # etfs_per_bucket
        ["dedup"],       # ap_options
        None, None, None, None, None,  # 5 bucket overrides
    )

    # irp_alert가 생성되어야 하며, store-ap-records에 편입 종목 리스트가 반환되어야 함
    irp_alert = outputs[0]
    ap_table = outputs[8]
    ap_records = outputs[10]
    override_opts_5 = outputs[11:16]

    assert irp_alert is not None
    assert isinstance(ap_records, list) and len(ap_records) > 0
    # AP 테이블에 네이버증권 종목 아웃링크(https://stock.naver.com/domestic/stock/{단축코드}/price)가 포함되어야 함
    first_code = ap_records[0]["단축코드"]
    assert f"https://stock.naver.com/domestic/stock/{first_code}/price" in str(ap_table)
    assert all(isinstance(opts, list) for opts in override_opts_5)
    # 5개 버킷 모두 Top 5 후보 옵션이 1개 이상 존재
    assert all(len(opts) >= 1 for opts in override_opts_5)


def test_dash_e2e_presets_nan_formatting_and_csv_download() -> None:
    """MACRO 프리셋 3종, NaN '-' 안전 표시, CSV 다운로드를 Flask test_client로 E2E 검증합니다."""
    import json

    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")
    client = dashboard.server.test_client()

    # 레이아웃에 3종 프리셋 버튼, 다크모드 슬라이더 눈금 스타일, 각 탭 상단 이동 버튼이 포함되어야 함
    layout_str = json.dumps(client.get("/_dash-layout").get_json(), ensure_ascii=False)
    for preset_label in ("골디락스", "스태그플레이션", "경기 침체"):
        assert preset_label in layout_str
    assert "데이터 소스:" in layout_str
    assert "#f8fafc" in layout_str
    for nav_id in ("btn-goto-macro", "btn-goto-mp", "btn-goto-ap", "btn-goto-ranking", "btn-goto-compare", "btn-goto-gbi"):
        assert nav_id in layout_str

    # 경기 침체 프리셋 콜백 호출 검증
    preset_payload = {
        "output": "..macro-slider-growth.value...macro-slider-liquidity.value...macro-slider-credit.value...macro-slider-market_factor.value..",
        "outputs": [
            {"id": "macro-slider-growth", "property": "value"},
            {"id": "macro-slider-liquidity", "property": "value"},
            {"id": "macro-slider-credit", "property": "value"},
            {"id": "macro-slider-market_factor", "property": "value"},
        ],
        "inputs": [
            {"id": "btn-reset-macro", "property": "n_clicks", "value": 0},
            {"id": "btn-preset-goldilocks", "property": "n_clicks", "value": 0},
            {"id": "btn-preset-stagflation", "property": "n_clicks", "value": 0},
            {"id": "btn-preset-recession", "property": "n_clicks", "value": 1},
        ],
        "state": [{"id": "store-macro-default", "property": "data", "value": dashboard.macro_data}],
        "changedPropIds": ["btn-preset-recession.n_clicks"],
    }
    resp = client.post("/_dash-update-component", json=preset_payload)
    assert resp.status_code == 200
    body = resp.get_json()["response"]
    assert body["macro-slider-growth"]["value"] == -1.5
    assert body["macro-slider-credit"]["value"] == -1.5

    # CSV 다운로드 콜백 검증 (UTF-8-SIG 정상 생성)
    dl_payload = {
        "output": "download-ap-csv.data",
        "outputs": {"id": "download-ap-csv", "property": "data"},
        "inputs": [{"id": "btn-download-ap", "property": "n_clicks", "value": 1}],
        "state": [
            {
                "id": "store-ap-records",
                "property": "data",
                "value": [{"단축코드": "0043B0", "한글종목약명": "TIGER 머니마켓액티브", "목표비중(%)": 100.0}],
            }
        ],
        "changedPropIds": ["btn-download-ap.n_clicks"],
    }
    dl_resp = client.post("/_dash-update-component", json=dl_payload)
    assert dl_resp.status_code == 200
    dl_data = dl_resp.get_json()["response"]["download-ap-csv"]["data"]
    assert dl_data["filename"] == "multifactor_etf_ap_portfolio.csv"
    assert "0043B0" in dl_data["content"] and "TIGER 머니마켓액티브" in dl_data["content"]


def test_unified_score_tabs_ranking_and_compare() -> None:
    """통합 대시보드 Tab 5(ETF 랭킹 순위표) 및 Tab 6(ETF 비교 분석 1×3) 콜백을 검증합니다."""
    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")

    cb_by_name = {}
    for cb_info in dashboard.app.callback_map.values():
        fn = cb_info.get("callback")
        if fn is not None:
            cb_by_name[getattr(fn, "__name__", "")] = getattr(fn, "__wrapped__", fn)

    assert "update_ranking_tab" in cb_by_name
    assert "update_compare_options" in cb_by_name
    assert "update_compare_cards" in cb_by_name

    # Tab 5: 자산군별 1위 카드 + 필터링 + 26컬럼 순위표 + 네이버증권 아웃링크
    top1_cards, caption, table, records = cb_by_name["update_ranking_tab"](
        "기본형", "국내주식", "", "종합순위", "asc", None, None
    )
    assert len(top1_cards) == 4
    assert "국내주식형" in caption
    assert len(records) > 0
    first_code = str(records[0]["단축코드"])
    assert f"https://stock.naver.com/domestic/stock/{first_code}/price" in str(table)

    # Tab 6: 3슬롯 옵션 생성 및 1×3 카드 렌더링 (오프라인 안전 모드 live=[])
    opts0, opts1, opts2, v0, v1, v2 = cb_by_name["update_compare_options"]("기본형", "국내주식")
    assert len(opts0) >= 3 and v0 and v1 and v2
    cards = cb_by_name["update_compare_cards"]("기본형", "국내주식", v0, v1, v2, [])
    assert len(cards) == 3
    assert f"https://stock.naver.com/domestic/stock/{v0}/price" in str(cards[0])
