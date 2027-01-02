"""
Plotly Dash 4단계 인터랙티브 콜백 등록 모듈.

외부 LLM API 호출 없이 DataLoader와 GBI · MACRO · MP · AP 엔진만으로 실시간 계산합니다.
"""

from __future__ import annotations

from typing import Any

import dash_bootstrap_components as dbc
import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, ctx, dcc, html, no_update

from ..data_loader import DataLoader
from ..engine import (
    ASSET_BUCKETS,
    build_ap_portfolio,
    build_gbi_profile,
    build_mp_portfolio,
    score_survey,
)
from ..engine.ap_engine import CATEGORY_SCORE_COLS

_BUCKET_COLORS: dict[str, str] = {
    "해외주식": "#38bdf8",
    "국내주식": "#6366f1",
    "국내채권": "#22c55e",
    "해외채권": "#14b8a6",
    "현금성": "#f59e0b",
}

_RADAR_LABELS: tuple[str, ...] = ("수익성", "안정성", "효율성", "유동성", "분산도")


def _classify_whatif_regime(growth: float, liquidity: float, credit: float, market_factor: float) -> str:
    """What-If 슬라이더 값에 따라 규칙 기반으로 가상 국면 라벨을 판정합니다."""
    composite = (growth + liquidity + credit + market_factor) / 4.0
    if growth >= 0.4 and liquidity <= -0.5:
        return "Late-Cycle Tightening (경기 후반부 긴축)"
    if composite >= 0.5:
        return "Goldilocks / Risk-On (경기 확장 · 유동성 우호)"
    if composite <= -0.5:
        return "Recession / Risk-Off (경기 둔화 · 방어 국면)"
    if growth <= -0.3 and liquidity <= -0.3:
        return "Stagflation Pressure (저성장 · 긴축 압력)"
    return "Neutral / Balanced Transition (중립 · 전환 국면)"


def _kpi_card(title: str, value: str, subtitle: str = "", color: str = "primary") -> dbc.Col:
    return dbc.Col(
        dbc.Card(
            dbc.CardBody(
                [
                    html.Div(title, className="text-muted small"),
                    html.H5(value, className=f"fw-bold text-{color} mb-0 mt-1"),
                    html.Div(subtitle, className="text-muted small mt-1") if subtitle else None,
                ],
                className="py-2 px-3",
            ),
            className="h-100 shadow-sm",
        ),
        xs=6,
        md=True,
        className="mb-2",
    )


def register_callbacks(app: Dash, loader: DataLoader, theme: str = "dark") -> None:
    """Dash 앱에 4단계 연동 콜백을 등록합니다."""
    plotly_template = "plotly_dark" if theme == "dark" else "plotly_white"
    font_color = "#f8fafc" if theme == "dark" else "#1e293b"

    # 1. 탭 이동 버튼 (각 탭 우측 상단 통일 배치 + AP Top 3 비교 이동)
    @app.callback(
        Output("main-tabs", "active_tab"),
        Input("btn-goto-macro", "n_clicks"),
        Input("btn-goto-mp", "n_clicks"),
        Input("btn-goto-ap", "n_clicks"),
        Input("btn-goto-ranking", "n_clicks"),
        Input("btn-goto-compare", "n_clicks"),
        Input("btn-goto-gbi", "n_clicks"),
        Input("btn-ap-compare-top3", "n_clicks"),
        prevent_initial_call=True,
    )
    def navigate_tabs(
        _n1: int | None,
        _n2: int | None,
        _n3: int | None,
        _n4: int | None,
        _n5: int | None,
        _n6: int | None,
        _n7: int | None,
    ) -> str:
        triggered = ctx.triggered_id
        if triggered == "btn-goto-macro":
            return "tab-macro"
        if triggered == "btn-goto-mp":
            return "tab-mp"
        if triggered == "btn-goto-ap":
            return "tab-ap"
        if triggered == "btn-goto-ranking":
            return "tab-ranking"
        if triggered in ("btn-goto-compare", "btn-ap-compare-top3"):
            return "tab-compare"
        if triggered == "btn-goto-gbi":
            return "tab-gbi"
        return no_update

    # 2. GBI 입력 모드 전환 및 4문항 서베이 채점 → 투자성향 자동 반영
    @app.callback(
        Output("gbi-survey-container", "style"),
        Output("survey-result-alert", "children"),
        Output("gbi-risk", "value"),
        Input("gbi-input-mode", "value"),
        Input("survey-q1", "value"),
        Input("survey-q2", "value"),
        Input("survey-q3", "value"),
        Input("survey-q4", "value"),
        State("gbi-risk", "value"),
    )
    def handle_gbi_survey(
        mode: str,
        q1: int,
        q2: int,
        q3: int,
        q4: int,
        current_risk: str,
    ) -> tuple[dict[str, str], str, str]:
        if mode != "survey":
            return {"display": "none"}, "", current_risk

        res = score_survey([q1 or 2, q2 or 2, q3 or 2, q4 or 2])
        return {"display": "block"}, res["rationale"], res["risk_profile"]

    # 3. GBI 요약 카드 & 헤더 모델 배지 + 추천 모델 store 동기화 + 인컴 가점 자동 토글
    @app.callback(
        Output("gbi-summary-panel", "children"),
        Output("header-model-badge", "children"),
        Output("ap-options", "value"),
        Output("store-gbi-model", "data"),
        Input("gbi-goal", "value"),
        Input("gbi-risk", "value"),
        Input("gbi-horizon", "value"),
        Input("gbi-account", "value"),
        Input("gbi-amount", "value"),
        State("ap-options", "value"),
    )
    def update_gbi_summary(
        goal: str,
        risk: str,
        horizon: str,
        account: str,
        amount: float | int | None,
        current_ap_opts: list[str] | None,
    ) -> tuple[Any, str, list[str], str]:
        safe_amount = max(1_000_000, int(amount or 50_000_000))
        profile = build_gbi_profile(
            goal=goal,
            risk_profile=risk,
            horizon=horizon,
            amount_krw=safe_amount,
            account_type=account,
        )

        opts = list(current_ap_opts or ["dedup"])
        if profile.prefer_income_default and "income" not in opts:
            opts.append("income")
        elif not profile.prefer_income_default and "income" in opts and ctx.triggered_id == "gbi-goal":
            opts.remove("income")

        items = [
            html.Div(
                [
                    html.Span("투자 목적: ", className="text-muted"),
                    html.Strong(profile.goal),
                ],
                className="mb-2",
            ),
            html.Div(
                [
                    html.Span("투자 성향 / 기간: ", className="text-muted"),
                    html.Strong(f"{profile.risk_profile} · {profile.horizon}"),
                ],
                className="mb-2",
            ),
            html.Div(
                [
                    html.Span("투자 금액: ", className="text-muted"),
                    html.Strong(f"{profile.amount_krw:,.0f} 원"),
                ],
                className="mb-2",
            ),
            html.Div(
                [
                    html.Span("계좌 유형: ", className="text-muted"),
                    dbc.Badge(
                        profile.account_type,
                        color="warning" if profile.is_irp_dc else "secondary",
                    ),
                ],
                className="mb-3",
            ),
            dbc.Alert(
                [
                    html.Div("자동 매핑 멀티팩터 스코어링 모델", className="small text-muted"),
                    html.H5(f"▶ {profile.recommended_model} 모델", className="fw-bold mb-0 mt-1"),
                ],
                color="primary",
                className="py-2 mb-2",
            ),
        ]
        if profile.is_irp_dc:
            items.append(
                dbc.Alert(
                    "IRP/DC 계좌 선택: 3단계 MP에서 위험자산(해외주식+국내주식) 비중이 70.0% 이하로 자동 제한됩니다.",
                    color="warning",
                    className="py-2 small mb-0",
                )
            )

        return items, f"추천 모델: {profile.recommended_model}", opts, profile.recommended_model

    # 4. MACRO What-If 시나리오 프리셋 3종 및 현재 시황 복원 버튼
    @app.callback(
        Output("macro-slider-growth", "value"),
        Output("macro-slider-liquidity", "value"),
        Output("macro-slider-credit", "value"),
        Output("macro-slider-market_factor", "value"),
        Input("btn-reset-macro", "n_clicks"),
        Input("btn-preset-goldilocks", "n_clicks"),
        Input("btn-preset-stagflation", "n_clicks"),
        Input("btn-preset-recession", "n_clicks"),
        State("store-macro-default", "data"),
        prevent_initial_call=True,
    )
    def apply_macro_preset_or_reset(
        _n_reset: int | None,
        _n_goldilocks: int | None,
        _n_stagflation: int | None,
        _n_recession: int | None,
        default_macro: dict[str, Any],
    ) -> tuple[float, float, float, float]:
        triggered = ctx.triggered_id
        if triggered == "btn-preset-goldilocks":
            return 1.5, 1.2, 1.0, 1.3
        if triggered == "btn-preset-stagflation":
            return -1.0, -1.5, -0.6, -0.8
        if triggered == "btn-preset-recession":
            return -1.5, 0.5, -1.5, -1.4

        axes = (default_macro or {}).get("axes", {})
        return (
            float(axes.get("growth", {}).get("score", 1.0)),
            float(axes.get("liquidity", {}).get("score", -1.13)),
            float(axes.get("credit", {}).get("score", 0.38)),
            float(axes.get("market_factor", {}).get("score", -0.38)),
        )

    # 5. MACRO 4축 차트 및 What-If 라벨·상태 배지 업데이트
    @app.callback(
        Output("macro-axis-chart", "figure"),
        Output("macro-regime-badge", "children"),
        Output("macro-val-growth", "children"),
        Output("macro-val-growth", "color"),
        Output("macro-val-liquidity", "children"),
        Output("macro-val-liquidity", "color"),
        Output("macro-val-credit", "children"),
        Output("macro-val-credit", "color"),
        Output("macro-val-market_factor", "children"),
        Output("macro-val-market_factor", "color"),
        Input("macro-slider-growth", "value"),
        Input("macro-slider-liquidity", "value"),
        Input("macro-slider-credit", "value"),
        Input("macro-slider-market_factor", "value"),
        State("store-macro-default", "data"),
    )
    def update_macro_view(
        growth: float,
        liquidity: float,
        credit: float,
        market_factor: float,
        default_macro: dict[str, Any],
    ) -> tuple[go.Figure, str, str, str, str, str, str, str, str, str]:
        g, liq, cr, mf = float(growth), float(liquidity), float(credit), float(market_factor)
        axes_default = (default_macro or {}).get("axes", {})
        is_default = (
            abs(g - float(axes_default.get("growth", {}).get("score", 1.0))) < 1e-6
            and abs(liq - float(axes_default.get("liquidity", {}).get("score", -1.13))) < 1e-6
            and abs(cr - float(axes_default.get("credit", {}).get("score", 0.38))) < 1e-6
            and abs(mf - float(axes_default.get("market_factor", {}).get("score", -0.38))) < 1e-6
        )
        regime = (
            default_macro.get("regime_label", "Late-Cycle Tightening (경기 후반부 긴축)")
            if is_default
            else f"[What-If] {_classify_whatif_regime(g, liq, cr, mf)}"
        )

        def _axis_badge(val: float, pos_word: str, neg_word: str) -> tuple[str, str]:
            if val >= 0.25:
                return f"{pos_word} {val:+.2f}", "success"
            if val <= -0.25:
                return f"{neg_word} {val:+.2f}", "danger"
            return f"중립 {val:+.2f}", "secondary"

        g_txt, g_col = _axis_badge(g, "호황·확장", "침체·둔화")
        liq_txt, liq_col = _axis_badge(liq, "완화", "긴축")
        cr_txt, cr_col = _axis_badge(cr, "안정·선호", "불안·위기")
        mf_txt, mf_col = _axis_badge(mf, "강세", "방어·약세")

        labels = ["시장·팩터", "신용", "유동성", "성장"]
        values = [mf, cr, liq, g]
        colors = ["#22c55e" if v >= 0 else "#ef4444" for v in values]

        fig = go.Figure(
            go.Bar(
                x=values,
                y=labels,
                orientation="h",
                marker_color=colors,
                text=[f"{v:+.2f}" for v in values],
                textposition="outside",
            )
        )
        fig.add_vline(x=0, line_width=1.5, line_dash="dash", line_color="#94a3b8")
        fig.update_layout(
            template=plotly_template,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": font_color},
            xaxis={"range": [-2.3, 2.3], "title": "거시 축 점수 (-2.0 ~ +2.0)"},
            margin={"l": 20, "r": 30, "t": 15, "b": 40},
        )
        return fig, regime, g_txt, g_col, liq_txt, liq_col, cr_txt, cr_col, mf_txt, mf_col

    # 6. MP (SAA + TAA) 계산 및 시각화 + AP 전체 계산 통합 파이프라인
    @app.callback(
        Output("mp-irp-alert", "children"),
        Output("mp-kpi-row", "children"),
        Output("mp-bar-chart", "figure"),
        Output("mp-donut-chart", "figure"),
        Output("mp-table-container", "children"),
        Output("ap-kpi-row", "children"),
        Output("ap-radar-chart", "figure"),
        Output("ap-alloc-chart", "figure"),
        Output("ap-table-container", "children"),
        Output("ap-guardrail-footer", "children"),
        Output("store-ap-records", "data"),
        Output("store-ap-top5", "data"),
        *[Output(f"ap-override-{b}", "options") for b in ASSET_BUCKETS],
        Input("gbi-goal", "value"),
        Input("gbi-risk", "value"),
        Input("gbi-horizon", "value"),
        Input("gbi-account", "value"),
        Input("gbi-amount", "value"),
        Input("macro-slider-growth", "value"),
        Input("macro-slider-liquidity", "value"),
        Input("macro-slider-credit", "value"),
        Input("macro-slider-market_factor", "value"),
        Input("ap-model-select", "value"),
        Input("ap-etfs-per-bucket", "value"),
        Input("ap-options", "value"),
        *[Input(f"ap-override-{b}", "value") for b in ASSET_BUCKETS],
    )
    def update_mp_and_ap(
        goal: str,
        risk: str,
        horizon: str,
        account: str,
        amount: float | int | None,
        growth: float,
        liquidity: float,
        credit: float,
        market_factor: float,
        model_choice: str,
        etfs_per_bucket: int,
        ap_options: list[str] | None,
        *override_values: str | None,
    ) -> tuple[Any, ...]:
        safe_amount = max(1_000_000, int(amount or 50_000_000))
        profile = build_gbi_profile(
            goal=goal,
            risk_profile=risk,
            horizon=horizon,
            amount_krw=safe_amount,
            account_type=account,
        )
        macro_input = {
            "regime_label": _classify_whatif_regime(
                float(growth), float(liquidity), float(credit), float(market_factor)
            ),
            "growth": float(growth),
            "liquidity": float(liquidity),
            "credit": float(credit),
            "market_factor": float(market_factor),
        }
        mp_res = build_mp_portfolio(profile, macro_input)
        mp_df = mp_res.mp_df

        # --- MP View ---
        irp_alert = (
            dbc.Alert(
                f"IRP/DC 위험자산 70% 상한 자동 적용 완료 (최종 위험자산 {mp_res.risky_weight:.1f}% / 안전자산 {mp_res.safe_weight:.1f}%)",
                color="warning",
                className="py-2 mb-0 small fw-semibold",
            )
            if mp_res.irp_cap_applied
            else None
        )

        mp_kpis = [
            _kpi_card("위험자산 비중 (주식)", f"{mp_res.risky_weight:.1f}%", "해외주식 + 국내주식", "info"),
            _kpi_card("안전자산 비중 (채권·현금)", f"{mp_res.safe_weight:.1f}%", "국내채권 + 해외채권 + 현금성", "success"),
            _kpi_card("계좌 유형", profile.account_type, "IRP/DC 70% 상한 적용" if profile.is_irp_dc else "비중 제한 없음", "warning" if profile.is_irp_dc else "secondary"),
            _kpi_card("적용 국면", mp_res.regime_label.split("(")[0].strip(), f"성장 {growth:+.2f} · 유동성 {liquidity:+.2f}", "primary"),
        ]

        mp_bar = go.Figure()
        mp_bar.add_trace(
            go.Bar(
                name="SAA (전략적)",
                x=mp_df["자산군"],
                y=mp_df["SAA비중"],
                marker_color="#64748b",
                text=[f"{v:.1f}%" for v in mp_df["SAA비중"]],
                textposition="outside",
            )
        )
        mp_bar.add_trace(
            go.Bar(
                name="최종 MP (SAA+TAA)",
                x=mp_df["자산군"],
                y=mp_df["최종MP비중"],
                marker_color=[_BUCKET_COLORS.get(b, "#38bdf8") for b in mp_df["자산군"]],
                text=[f"{v:.1f}%" for v in mp_df["최종MP비중"]],
                textposition="outside",
            )
        )
        mp_bar.update_layout(
            barmode="group",
            template=plotly_template,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": font_color},
            yaxis={"title": "비중 (%)", "range": [0, max(65.0, float(mp_df["최종MP비중"].max()) + 12.0)]},
            legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
            margin={"l": 20, "r": 20, "t": 30, "b": 30},
        )

        mp_donut = go.Figure(
            go.Pie(
                labels=mp_df["자산군"],
                values=mp_df["최종MP비중"],
                hole=0.52,
                marker={"colors": [_BUCKET_COLORS.get(b, "#38bdf8") for b in mp_df["자산군"]]},
                textinfo="label+percent",
            )
        )
        mp_donut.update_layout(
            template=plotly_template,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": font_color},
            showlegend=False,
            margin={"l": 10, "r": 10, "t": 15, "b": 15},
        )

        mp_table_rows = []
        for _, row in mp_df.iterrows():
            delta = float(row["MACRO조정폭"])
            delta_cls = "text-success fw-semibold" if delta > 0 else ("text-danger fw-semibold" if delta < 0 else "text-muted")
            mp_table_rows.append(
                html.Tr(
                    [
                        html.Td(row["자산군"], className="fw-semibold"),
                        html.Td(f"{row['SAA비중']:.2f}%", className="text-end"),
                        html.Td(f"{delta:+.2f}%p", className=f"text-end {delta_cls}"),
                        html.Td(f"{row['최종MP비중']:.2f}%", className="text-end fw-bold"),
                        html.Td(row["조정근거"], className="small"),
                    ]
                )
            )
        mp_table = dbc.Table(
            [
                html.Thead(
                    html.Tr(
                        [
                            html.Th("자산군"),
                            html.Th("SAA비중", className="text-end"),
                            html.Th("MACRO조정폭", className="text-end"),
                            html.Th("최종MP비중", className="text-end"),
                            html.Th("조정근거"),
                        ]
                    )
                ),
                html.Tbody(mp_table_rows),
            ],
            bordered=True,
            hover=True,
            responsive=True,
            size="sm",
            className="mb-0",
        )

        # --- AP Calculation ---
        active_model = profile.recommended_model if model_choice == "AUTO" else model_choice
        etf_df = loader.load_etf_scores(active_model)
        opts_set = set(ap_options or [])
        overrides: dict[str, list[str]] = {}
        for bucket, val in zip(ASSET_BUCKETS, override_values):
            if val:
                overrides[bucket] = [str(val)]

        ap_res = build_ap_portfolio(
            mp_df=mp_df,
            etf_df=etf_df,
            amount_krw=safe_amount,
            etfs_per_bucket=int(etfs_per_bucket or 2),
            deduplicate_index=("dedup" in opts_set),
            exclude_synthetic=("no_synth" in opts_set),
            exclude_hedged=("no_hedge" in opts_set),
            prefer_income=("income" in opts_set),
            custom_overrides=overrides if overrides else None,
        )
        ap_df = ap_res.ap_df
        s = ap_res.summary

        # Top 5 후보 드롭다운 옵션 갱신
        override_options_list = []
        for bucket in ASSET_BUCKETS:
            cand_df = ap_res.top5_candidates.get(bucket, pd.DataFrame())
            bucket_opts = []
            for _, crow in cand_df.iterrows():
                code = str(crow["단축코드"])
                name = str(crow["한글종목약명"])
                score_val = crow["종합점수"]
                bucket_opts.append(
                    {
                        "label": f"[{code}] {name} ({score_val:.1f}점)",
                        "value": code,
                    }
                )
            override_options_list.append(bucket_opts)

        # AP KPI Cards
        ap_kpis = [
            _kpi_card("실제 매수예상액", f"{s['실제매수예상액']:,.0f}원", f"단수 현금: {s['단수현금잔액']:,.0f}원", "info"),
            _kpi_card("편입 ETF / 모델", f"{s['편입ETF수']}종목", f"적용 모델: {active_model}", "primary"),
            _kpi_card("가중평균 종합점수", f"{s['가중평균_종합점수']:.2f}점", "100점 만점 기준", "success"),
            _kpi_card("가중평균 총보수", f"{s['가중평균_총보수']:.3f}%", "연간 TER 기준", "warning"),
            _kpi_card("변동성 / 샤프", f"{s['가중평균_변동성']:.1f}%", f"샤프지수 {s['가중평균_샤프지수']:.2f}", "secondary"),
        ]

        # 5대 평가영역 레이더 차트
        radar_vals = [float(s.get(col, 0.0) or 0.0) for col in CATEGORY_SCORE_COLS]
        radar_fig = go.Figure(
            go.Scatterpolar(
                r=radar_vals + [radar_vals[0]],
                theta=list(_RADAR_LABELS) + [_RADAR_LABELS[0]],
                fill="toself",
                line_color="#38bdf8",
                fillcolor="rgba(56, 189, 248, 0.28)",
                name="포트폴리오 가중평균",
            )
        )
        radar_fig.update_layout(
            template=plotly_template,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": font_color},
            polar={"radialaxis": {"visible": True, "range": [0, 100]}},
            showlegend=False,
            margin={"l": 35, "r": 35, "t": 20, "b": 20},
        )

        # 최종 ETF 비중 막대 차트
        alloc_fig = go.Figure()
        if not ap_df.empty:
            plot_df = ap_df.sort_values("목표비중(%)", ascending=True)
            alloc_fig.add_trace(
                go.Bar(
                    x=plot_df["목표비중(%)"],
                    y=plot_df["한글종목약명"] + " (" + plot_df["단축코드"] + ")",
                    orientation="h",
                    marker_color=[_BUCKET_COLORS.get(b, "#38bdf8") for b in plot_df["자산군"]],
                    text=[f"{w:.1f}% ({amt:,.0f}원)" for w, amt in zip(plot_df["목표비중(%)"], plot_df["예상매수금액(원)"])],
                    textposition="outside",
                )
            )
        alloc_fig.update_layout(
            template=plotly_template,
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font={"color": font_color},
            xaxis={"title": "목표비중 (%)", "range": [0, max(35.0, float(ap_df["목표비중(%)"].max()) + 12.0) if not ap_df.empty else 50.0]},
            margin={"l": 10, "r": 40, "t": 15, "b": 35},
        )

        # AP 상세 테이블
        display_cols = [
            "자산군",
            "단축코드",
            "한글종목약명",
            "운용사",
            "기초지수명",
            "복제방법",
            "종합순위",
            "종합점수",
            "목표비중(%)",
            "종가",
            "예상매수금액(원)",
            "예상매수주수",
            "총보수",
            "수익률_3개월",
            "수익률_12개월",
            "변동성",
            "MDD",
            "샤프지수",
        ]
        link_cls = "link-info text-decoration-none fw-semibold" if theme == "dark" else "link-primary text-decoration-none fw-semibold"
        ap_rows = []
        for _, row in ap_df.iterrows():
            code_str = str(row.get("단축코드", "")).strip()
            cells = []
            for col in display_cols:
                val = row.get(col)
                if pd.isna(val):
                    txt = "-"
                elif col in ("종가", "예상매수금액(원)", "예상매수주수", "종합순위"):
                    txt = f"{int(round(float(val))):,}"
                elif col in ("목표비중(%)", "종합점수", "수익률_3개월", "수익률_12개월", "변동성", "MDD"):
                    txt = f"{float(val):.2f}"
                elif col in ("총보수", "샤프지수"):
                    txt = f"{float(val):.3f}"
                else:
                    txt = str(val)
                cls = "text-end" if col not in ("자산군", "단축코드", "한글종목약명", "운용사", "기초지수명", "복제방법") else ""
                if col == "한글종목약명":
                    cell_content: Any = (
                        html.A(
                            txt,
                            href=f"https://stock.naver.com/domestic/stock/{code_str}/price",
                            target="_blank",
                            rel="noopener noreferrer",
                            className=link_cls,
                            title=f"네이버증권에서 {txt} ({code_str}) 시세 보기",
                        )
                        if code_str
                        else txt
                    )
                    cells.append(html.Td(cell_content, className="text-nowrap"))
                    continue
                elif col in ("자산군", "단축코드"):
                    cls = "text-nowrap"
                cells.append(html.Td(txt, className=cls))
            ap_rows.append(html.Tr(cells))

        ap_table = dbc.Table(
            [
                html.Thead(html.Tr([html.Th(c, className="text-nowrap small") for c in display_cols])),
                html.Tbody(ap_rows),
            ],
            bordered=True,
            hover=True,
            size="sm",
            className="mb-0 small",
        )

        ex = ap_res.excluded_counts
        guardrail_text = (
            f"사전 정제 가드레일 적용 결과 — 수집오류 제외: {ex.get('수집오류', 0)}건 | "
            f"종합점수 결측 제외: {ex.get('종합점수_결측', 0)}건 | "
            f"시세/거래량 불량 제외: {ex.get('시세_거래량_불량', 0)}건 | "
            f"시세기준일 지연 제외: {ex.get('시세기준일_지연', 0)}건 | "
            f"합성ETF 제외: {ex.get('합성ETF_제외', 0)}건 | "
            f"헤지ETF 제외: {ex.get('헤지ETF_제외', 0)}건"
        )

        top5_store_payload = {
            "model": active_model,
            "buckets": {
                bucket: [str(c) for c in ap_res.top5_candidates.get(bucket, pd.DataFrame()).get("단축코드", pd.Series(dtype=str)).tolist()]
                for bucket in ASSET_BUCKETS
            },
        }

        return (
            irp_alert,
            mp_kpis,
            mp_bar,
            mp_donut,
            mp_table,
            ap_kpis,
            radar_fig,
            alloc_fig,
            ap_table,
            guardrail_text,
            ap_df.to_dict("records"),
            top5_store_payload,
            *override_options_list,
        )

    # 6-b. Q1: Tab 4(AP) 선택 버킷 Top 3 -> Tab 6(1×3 비교) 원클릭 전달
    @app.callback(
        Output("store-compare-request", "data"),
        Input("btn-ap-compare-top3", "n_clicks"),
        State("ap-compare-bucket", "value"),
        State("store-ap-top5", "data"),
        prevent_initial_call=True,
    )
    def send_ap_top3_to_compare(
        n_clicks: int | None,
        bucket: str | None,
        top5_store: dict[str, Any] | None,
    ) -> Any:
        if not n_clicks or not top5_store:
            return no_update
        selected_bucket = bucket or "국내주식"
        bucket_to_group = {
            "해외주식": "해외주식",
            "국내주식": "국내주식",
            "국내채권": "국내채권",
            "해외채권": "해외채권",
            "현금성": "국내채권",
        }
        codes = (top5_store.get("buckets") or {}).get(selected_bucket, [])[:3]
        if not codes:
            return no_update
        return {
            "model": top5_store.get("model", "기본형"),
            "group": bucket_to_group.get(selected_bucket, "국내주식"),
            "codes": codes,
            "click": int(n_clicks),
        }

    # 7. 수동 교체 초기화 버튼
    @app.callback(
        *[Output(f"ap-override-{b}", "value") for b in ASSET_BUCKETS],
        Input("btn-reset-overrides", "n_clicks"),
        prevent_initial_call=True,
    )
    def reset_overrides(_n: int | None) -> tuple[None, ...]:
        return tuple(None for _ in ASSET_BUCKETS)

    # 8. AP CSV 다운로드
    @app.callback(
        Output("download-ap-csv", "data"),
        Input("btn-download-ap", "n_clicks"),
        State("store-ap-records", "data"),
        prevent_initial_call=True,
    )
    def download_ap_csv(_n: int | None, records: list[dict[str, Any]] | None) -> Any:
        if not records:
            return no_update
        df = pd.DataFrame(records)
        csv_text = "\ufeff" + df.to_csv(index=False)
        return dcc.send_string(
            csv_text,
            filename="multifactor_etf_ap_portfolio.csv",
            type="text/csv;charset=utf-8",
        )
