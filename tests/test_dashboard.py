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
    ap_top5_store = outputs[11]
    override_opts_5 = outputs[12:17]

    assert irp_alert is not None
    assert isinstance(ap_records, list) and len(ap_records) > 0
    assert isinstance(ap_top5_store, dict) and "buckets" in ap_top5_store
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
    assert dl_data["content"].startswith("\ufeff")
    assert "0043B0" in dl_data["content"] and "TIGER 머니마켓액티브" in dl_data["content"]


def test_unified_score_tabs_ranking_and_compare() -> None:
    """통합 대시보드 Tab 5(ETF 랭킹 순위표) 및 Tab 6(ETF 비교 분석 1×3) 지연 로딩 · 수집오류 제외 · CSV를 검증합니다."""
    from dash import no_update

    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")

    cb_by_name = {}
    for cb_info in dashboard.app.callback_map.values():
        fn = cb_info.get("callback")
        if fn is not None:
            cb_by_name[getattr(fn, "__name__", "")] = getattr(fn, "__wrapped__", fn)

    assert "update_ranking_tab" in cb_by_name
    assert "download_ranking_csv" in cb_by_name
    assert "update_compare_options" in cb_by_name
    assert "update_compare_cards" in cb_by_name

    # (1) Tab 1 초기 상태 시 Tab 5 · Tab 6 지연 로딩(no_update) 검증
    lazy_rank = cb_by_name["update_ranking_tab"](
        "tab-gbi", "AUTO", "기본형", "국내주식", "", "종합순위", "asc", None, None, []
    )
    assert lazy_rank == (no_update, no_update, no_update)

    lazy_cmp = cb_by_name["update_compare_cards"](
        "tab-gbi", "AUTO", "기본형", "국내주식", "496080", "445910", "211900", ["live"]
    )
    assert lazy_cmp == (no_update, no_update)

    # (2) Tab 5 활성화 시 자산군별 1위 카드 + 26컬럼 순위표 + sticky 좌측 2열 + 수집오류 제외 검증
    top1_cards, caption, table = cb_by_name["update_ranking_tab"](
        "tab-ranking", "AUTO", "기본형", "국내채권", "", "종합순위", "asc", None, None, []
    )
    assert len(top1_cards) == 4
    assert "국내채권형" in caption
    assert "기본형(GBI 연동)" in caption
    assert "수집오류 제외" in caption

    raw_df = dashboard.loader.load_etf_scores("기본형")
    error_codes = set(raw_df.loc[raw_df["수집오류"].fillna("").str.strip() != "", "단축코드"])
    assert len(error_codes) == 6
    table_str = str(table)
    assert "'position': 'sticky'" in table_str
    for err_code in error_codes:
        assert err_code not in table_str

    # 서버 측 필터 기반 랭킹 CSV 다운로드 검증 (store-ranking-records 없이 동작)
    dl_obj = cb_by_name["download_ranking_csv"](
        1, "AUTO", "기본형", "국내채권", "", "종합순위", "asc", None, None, []
    )
    assert dl_obj["filename"] == "etf_ranking_국내채권_기본형.csv"
    assert dl_obj["content"].startswith("\ufeff")
    for err_code in error_codes:
        assert err_code not in dl_obj["content"]

    # (3) Tab 6: 수집오류 제외 옵션 생성 및 핵심 6대 지표 요약 비교표 + 1×3 카드 렌더링
    opts0, opts1, opts2, v0, v1, v2 = cb_by_name["update_compare_options"]("AUTO", "기본형", "국내채권", None)
    opt_codes = {o["value"] for o in opts0}
    assert error_codes.isdisjoint(opt_codes)
    assert len(opts0) >= 3 and v0 and v1 and v2

    summary_table, cards = cb_by_name["update_compare_cards"](
        "tab-compare", "AUTO", "기본형", "국내채권", v0, v1, v2, []
    )
    assert summary_table is not None
    summary_str = str(summary_table)
    for metric_lbl in ("종합점수", "종합순위", "총보수(%)", "수익률_12개월(%)", "변동성(%)", "샤프지수"):
        assert metric_lbl in summary_str
    assert len(cards) == 3
    assert f"https://stock.naver.com/domestic/stock/{v0}/price" in str(cards[0])


def test_q1_ap_to_compare_transfer_and_q2_auto_model_sync() -> None:
    """Q1(Tab 4 -> Tab 6 원클릭 비교 전달) 및 Q2(Tab 5~6 AUTO 모델 연동)를 검증합니다."""
    dashboard = MultiFactorETF.get_dashboard(data_source="local", theme="dark")

    cb_by_name = {}
    for cb_info in dashboard.app.callback_map.values():
        fn = cb_info.get("callback")
        if fn is not None:
            cb_by_name[getattr(fn, "__name__", "")] = getattr(fn, "__wrapped__", fn)

    # Q2: AUTO 선택 시 GBI 추천 모델('공격형') 자동 반영, 수동('안정형') 선택 시 수동 우선
    _, cap_auto, _ = cb_by_name["update_ranking_tab"](
        "tab-ranking", "AUTO", "공격형", "국내주식", "", "종합순위", "asc", None, None, []
    )
    assert "공격형(GBI 연동)" in cap_auto

    _, cap_manual, _ = cb_by_name["update_ranking_tab"](
        "tab-ranking", "안정형", "공격형", "국내주식", "", "종합순위", "asc", None, None, []
    )
    assert "[안정형 ·" in cap_manual

    # Q1: AP Top 5 저장소에서 '현금성' 버킷 Top 3를 Tab 6('국내채권' 그룹)으로 원클릭 전달
    mp_ap_out = cb_by_name["update_mp_and_ap"](
        "자산증식", "공격형", "7년 이상", "일반계좌", 50_000_000,
        1.0, -1.13, 0.38, -0.38, "AUTO", 2, ["dedup"],
        None, None, None, None, None,
    )
    top5_store = mp_ap_out[11]
    req = cb_by_name["send_ap_top3_to_compare"](1, "현금성", top5_store)
    assert req["group"] == "국내채권"
    assert req["model"] == "공격형"
    assert len(req["codes"]) == 3

    applied_model, applied_group = cb_by_name["apply_compare_request_controls"](req)
    assert applied_model == "공격형"
    assert applied_group == "국내채권"

    _, _, _, s0, s1, s2 = cb_by_name["update_compare_options"](applied_model, "공격형", applied_group, req)
    assert [s0, s1, s2] == req["codes"]


def test_market_api_empty_response_not_cached(monkeypatch) -> None:
    """M2: 네이버 API 실패/빈 응답은 LRU 캐시에 저장되지 않고, 정상 응답만 캐싱되어야 합니다."""
    import MultiFactorETF.dashboard.market_api as mapi

    mapi.clear_market_api_cache()

    def _fail_get(*args, **kwargs):
        raise RuntimeError("simulated network timeout")

    monkeypatch.setattr(mapi._SESSION, "get", _fail_get)

    p_df = mapi.fetch_1y_price("069500")
    h_df = mapi.fetch_top10_holdings("069500")
    assert p_df.empty
    assert h_df.empty
    assert "069500" not in mapi._PRICE_CACHE
    assert "069500" not in mapi._HOLDINGS_CACHE

    # 정상 응답 반환 시 캐싱 확인
    class _FakeResp:
        def __init__(self, status_code=200, text="", json_data=None):
            self.status_code = status_code
            self.text = text
            self._json = json_data

        def json(self):
            return self._json

    def _ok_get(url, *args, **kwargs):
        if "fchart" in url:
            return _FakeResp(200, text='<item data="20261224|30000|30500|29900|30200|12345" />')
        return _FakeResp(
            200,
            json_data=[{"componentName": "삼성전자", "weight": "25.5", "componentItemCode": "005930"}],
        )

    monkeypatch.setattr(mapi._SESSION, "get", _ok_get)
    p_ok = mapi.fetch_1y_price("069500")
    h_ok = mapi.fetch_top10_holdings("069500")
    assert not p_ok.empty and "069500" in mapi._PRICE_CACHE
    assert not h_ok.empty and "069500" in mapi._HOLDINGS_CACHE
    mapi.clear_market_api_cache()
