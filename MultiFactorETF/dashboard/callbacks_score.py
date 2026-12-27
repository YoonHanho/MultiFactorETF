"""
통합 대시보드 Tab 5 (ETF 랭킹 순위표) 및 Tab 6 (ETF 비교 분석 1×3) 콜백 모듈.

기존 Streamlit dashboard_app.py의 핵심 기능을 Plotly Dash로 완전 이식했습니다.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, dcc, html, no_update

from ..data_loader import DataLoader
from .market_api import fetch_compare_market_data

ASSET_GROUPS: tuple[str, ...] = ("국내주식", "해외주식", "국내채권", "해외채권")
GROUP_LABELS: dict[str, str] = {
    "국내주식": "국내주식형",
    "해외주식": "해외주식형",
    "국내채권": "국내채권형",
    "해외채권": "해외채권형",
}

RANKING_COLUMNS: tuple[str, ...] = (
    "종합순위",
    "한글종목명",
    "단축코드",
    "종합점수",
    "종합순위퍼센트",
    "점수_수익성",
    "점수_안정성",
    "점수_효율성",
    "점수_유동성",
    "점수_분산도",
    "종가",
    "거래량",
    "시가총액",
    "수익률_1개월",
    "수익률_3개월",
    "수익률_6개월",
    "수익률_12개월",
    "변동성",
    "MDD",
    "샤프지수",
    "총보수",
    "추적오차",
    "괴리율",
    "상위3종목비중",
    "상위10종목비중",
    "편입종목수",
)

FUNDAMENTAL_METRICS: tuple[tuple[str, str, str], ...] = (
    ("종가", "원", "{:,.0f}"),
    ("거래량", "주", "{:,.0f}"),
    ("시가총액", "억원", "{:,.1f}"),
    ("수익률_1개월", "%", "{:+.2f}%"),
    ("수익률_3개월", "%", "{:+.2f}%"),
    ("수익률_6개월", "%", "{:+.2f}%"),
    ("수익률_12개월", "%", "{:+.2f}%"),
    ("변동성", "%", "{:.2f}%"),
    ("MDD", "%", "{:.2f}%"),
    ("샤프지수", "", "{:.3f}"),
    ("총보수", "%", "{:.4f}%"),
    ("추적오차", "%", "{:.2f}%"),
    ("괴리율", "%", "{:+.2f}%"),
    ("상위3종목비중", "%", "{:.2f}%"),
    ("상위10종목비중", "%", "{:.2f}%"),
    ("편입종목수", "개", "{:,.0f}"),
)

RADAR_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("점수_수익성", "수익성"),
    ("점수_안정성", "안정성"),
    ("점수_효율성", "효율성"),
    ("점수_유동성", "유동성"),
    ("점수_분산도", "분산도"),
)

COMPARE_COLORS: tuple[tuple[str, str], ...] = (
    ("#38bdf8", "rgba(56, 189, 248, 0.22)"),
    ("#22c55e", "rgba(34, 197, 94, 0.22)"),
    ("#f59e0b", "rgba(245, 158, 11, 0.22)"),
)

_TOP1_ACCENTS: tuple[str, ...] = ("primary", "info", "success", "warning")


def _naver_etf_url(code: str) -> str:
    return f"https://stock.naver.com/domestic/stock/{quote(str(code).strip(), safe='')}/price"


def _build_top1_cards(df: pd.DataFrame, link_cls: str) -> list[dbc.Col]:
    cols = []
    for idx, group in enumerate(ASSET_GROUPS):
        grp_df = df[df["그룹"] == group].dropna(subset=["종합점수"]).sort_values("종합순위")
        label = GROUP_LABELS[group]
        accent = _TOP1_ACCENTS[idx % len(_TOP1_ACCENTS)]
        if grp_df.empty:
            body: Any = html.Div(f"{label} 데이터 없음", className="text-muted small")
        else:
            top1 = grp_df.iloc[0]
            name = str(top1.get("한글종목약명") or top1.get("한글종목명") or "-")
            code = str(top1.get("단축코드", "")).strip()
            score = float(top1.get("종합점수", np.nan))
            ret12 = top1.get("수익률_12개월", np.nan)
            mcap = top1.get("시가총액", np.nan)
            ret_str = f"{float(ret12):+.1f}%" if pd.notna(ret12) else "-"
            mcap_str = f"{float(mcap):,.0f}억" if pd.notna(mcap) else "-"
            body = [
                html.Div(f"{label} 1위 · 총 {len(grp_df)}종목", className="text-muted small mb-1"),
                html.Div(
                    html.A(
                        name,
                        href=_naver_etf_url(code),
                        target="_blank",
                        rel="noopener noreferrer",
                        className=f"{link_cls} fs-6",
                    ),
                    className="text-truncate",
                    title=name,
                ),
                html.Div(f"종목코드 {code}", className="text-muted small mb-1"),
                html.H4(f"{score:.2f}점", className=f"fw-bold text-{accent} mb-1"),
                html.Div(f"12M 수익률 {ret_str} · 시총 {mcap_str}", className="text-muted small"),
            ]

        cols.append(
            dbc.Col(
                dbc.Card(
                    dbc.CardBody(body, className="py-2 px-3"),
                    className=f"h-100 shadow-sm border-top border-3 border-{accent}",
                ),
                xs=12,
                sm=6,
                lg=3,
                className="mb-2",
            )
        )
    return cols


def _build_single_radar(row: pd.Series, line_color: str, fill_color: str, template: str, font_color: str) -> go.Figure:
    labels = [lbl for _, lbl in RADAR_CATEGORIES]
    values = [float(row[c]) if pd.notna(row.get(c)) else 0.0 for c, _ in RADAR_CATEGORIES]
    fig = go.Figure(
        go.Scatterpolar(
            r=values + [values[0]],
            theta=labels + [labels[0]],
            fill="toself",
            fillcolor=fill_color,
            line={"color": line_color, "width": 2.5},
            marker={"size": 5, "color": line_color},
            hovertemplate="%{theta}: <b>%{r:.1f}점</b><extra></extra>",
        )
    )
    fig.update_layout(
        template=template,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": font_color},
        polar={"radialaxis": {"visible": True, "range": [0, 100], "tickvals": [20, 40, 60, 80, 100]}},
        showlegend=False,
        height=260,
        margin={"l": 35, "r": 35, "t": 20, "b": 20},
    )
    return fig


def _build_single_price_chart(
    price_df: pd.DataFrame,
    line_color: str,
    fill_color: str,
    template: str,
    font_color: str,
) -> go.Figure:
    fig = go.Figure()
    if not price_df.empty:
        fig.add_trace(
            go.Scatter(
                x=price_df.index,
                y=price_df["Close"],
                mode="lines",
                line={"color": line_color, "width": 2},
                fill="tozeroy",
                fillcolor=fill_color,
                hovertemplate="%{x|%Y-%m-%d}<br>종가: <b>%{y:,.0f}원</b><extra></extra>",
            )
        )
    else:
        fig.add_annotation(
            text="1년 시세 데이터를 불러오지 못했습니다.",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
            font={"size": 12, "color": "#94a3b8"},
        )
    fig.update_layout(
        template=template,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"color": font_color},
        height=230,
        margin={"l": 10, "r": 10, "t": 12, "b": 15},
        xaxis={"showgrid": False, "tickformat": "%y.%m"},
        yaxis={"tickformat": ","},
        showlegend=False,
    )
    return fig


def _build_fundamental_table(row: pd.Series) -> dbc.Table:
    rows = []
    for col, unit, fmt in FUNDAMENTAL_METRICS:
        val = row.get(col, np.nan)
        if pd.isna(val):
            display = "-"
        else:
            formatted = fmt.format(float(val))
            display = formatted if formatted.endswith(unit) or not unit else f"{formatted} {unit}"
        rows.append(
            html.Tr(
                [
                    html.Td(col, className="small text-muted"),
                    html.Td(display, className="small fw-semibold text-end"),
                ]
            )
        )
    return dbc.Table(
        [html.Tbody(rows)],
        bordered=False,
        hover=True,
        size="sm",
        className="mb-0",
    )


def _build_holdings_table(holdings_df: pd.DataFrame, bar_color: str, link_cls: str) -> Any:
    if holdings_df.empty:
        return dbc.Alert("네이버 증권에서 구성종목 정보를 제공하지 않는 ETF입니다.", color="secondary", className="py-2 small mb-0")

    max_w = float(max(holdings_df["구성비중(%)"].max(), 10.0))
    rows = []
    for rank, rec in holdings_df.iterrows():
        name = str(rec["종목명"])
        url = str(rec.get("링크") or "").strip()
        weight = float(rec["구성비중(%)"])
        pct_width = min(max((weight / max_w) * 100.0, 4.0), 100.0)
        name_cell: Any = (
            html.A(name, href=url, target="_blank", rel="noopener noreferrer", className=link_cls)
            if url
            else name
        )
        rows.append(
            html.Tr(
                [
                    html.Td(str(rank), className="small text-muted text-end", style={"width": "32px"}),
                    html.Td(name_cell, className="small"),
                    html.Td(
                        html.Div(
                            [
                                html.Div(
                                    html.Div(
                                        style={
                                            "width": f"{pct_width:.1f}%",
                                            "height": "6px",
                                            "backgroundColor": bar_color,
                                            "borderRadius": "999px",
                                        }
                                    ),
                                    style={
                                        "flex": "1",
                                        "height": "6px",
                                        "backgroundColor": "rgba(148, 163, 184, 0.25)",
                                        "borderRadius": "999px",
                                        "overflow": "hidden",
                                    },
                                ),
                                html.Span(f"{weight:.2f}%", className="small text-end ms-2", style={"minWidth": "46px"}),
                            ],
                            className="d-flex align-items-center",
                        ),
                        style={"width": "130px"},
                    ),
                ]
            )
        )

    return html.Div(
        dbc.Table(
            [
                html.Thead(html.Tr([html.Th("순위", className="small text-end"), html.Th("종목명", className="small"), html.Th("비중", className="small text-end")])),
                html.Tbody(rows),
            ],
            bordered=False,
            hover=True,
            size="sm",
            className="mb-0",
        ),
        style={"maxHeight": "320px", "overflowY": "auto"},
    )


def _resolve_model(selected: str | None, gbi_model: str | None) -> str:
    """'AUTO' 선택 시 GBI 추천 모델을, 그 외에는 사용자 수동 선택 모델을 반환합니다."""
    if not selected or selected == "AUTO":
        return gbi_model or "기본형"
    return selected


def _build_compare_summary_table(
    selected_rows: list[pd.Series | None],
    link_cls: str,
) -> Any:
    """Q3: 좁은 화면(Colab 등)에서도 3개 ETF를 한눈에 비교할 수 있는 핵심 6대 지표 요약 비교표."""
    if not any(r is not None for r in selected_rows):
        return None

    headers = [html.Th("핵심 지표", className="small text-nowrap")]
    for idx, row in enumerate(selected_rows):
        color = COMPARE_COLORS[idx][0]
        if row is None:
            headers.append(html.Th(f"ETF {idx + 1}", className="small text-end text-muted"))
        else:
            code_str = str(row["단축코드"]).strip()
            name = str(row.get("한글종목약명") or row.get("한글종목명") or code_str)
            headers.append(
                html.Th(
                    html.A(
                        name,
                        href=_naver_etf_url(code_str),
                        target="_blank",
                        rel="noopener noreferrer",
                        className=link_cls,
                    ),
                    className="small text-end text-nowrap",
                    style={"borderBottom": f"3px solid {color}"},
                )
            )

    summary_specs = (
        ("종합점수", "종합점수", "{:.2f}점"),
        ("종합순위", "종합순위", "{:,.0f}위"),
        ("총보수(%)", "총보수", "{:.3f}%"),
        ("수익률_12개월(%)", "수익률_12개월", "{:+.2f}%"),
        ("변동성(%)", "변동성", "{:.2f}%"),
        ("샤프지수", "샤프지수", "{:.3f}"),
    )

    body_rows = []
    for label, col, fmt in summary_specs:
        cells = [html.Td(label, className="small fw-semibold text-muted text-nowrap")]
        for row in selected_rows:
            if row is None or pd.isna(row.get(col)):
                txt = "-"
            else:
                txt = fmt.format(float(row[col]))
            cells.append(html.Td(txt, className="small fw-semibold text-end text-nowrap"))
        body_rows.append(html.Tr(cells))

    return dbc.Card(
        [
            dbc.CardHeader("핵심 6대 지표 요약 비교표 (Colab · 모바일 가독성 최적화)", className="small fw-semibold py-2"),
            dbc.CardBody(
                dbc.Table(
                    [html.Thead(html.Tr(headers)), html.Tbody(body_rows)],
                    bordered=True,
                    hover=True,
                    responsive=True,
                    size="sm",
                    className="mb-0",
                ),
                className="py-2",
            ),
        ],
        className="shadow-sm",
    )


def _exclude_collection_errors(df: pd.DataFrame) -> pd.DataFrame:
    """수집오류(ETFBase HTTP 404 등) 비공란 행을 제외하여 Tab 4와 유니버스 일관성을 맞춥니다."""
    if "수집오류" not in df.columns:
        return df
    err_mask = df["수집오류"].fillna("").astype(str).str.strip() != ""
    return df.loc[~err_mask].copy()


def _filter_ranking_dataframe(
    df: pd.DataFrame,
    selected_group: str,
    keyword: str | None,
    sort_col: str,
    sort_order: str,
    min_score: float | None,
    max_fee: float | None,
    include_errors: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Tab 5 테이블 렌더링 및 서버 측 CSV 다운로드가 공용으로 사용하는 필터·정렬 헬퍼."""
    base_df = df if include_errors else _exclude_collection_errors(df)
    grp_df = base_df[base_df["그룹"] == selected_group].copy()
    available_cols = [c for c in RANKING_COLUMNS if c in grp_df.columns]
    view_df = grp_df[available_cols].copy()

    kw = (keyword or "").strip()
    if kw:
        mask = (
            view_df["한글종목명"].astype(str).str.contains(kw, case=False, na=False)
            | view_df["단축코드"].astype(str).str.contains(kw, case=False, na=False)
        )
        view_df = view_df[mask]

    if min_score is not None and "종합점수" in view_df.columns:
        view_df = view_df[pd.to_numeric(view_df["종합점수"], errors="coerce").fillna(-1) >= float(min_score)]
    if max_fee is not None and "총보수" in view_df.columns:
        view_df = view_df[pd.to_numeric(view_df["총보수"], errors="coerce").fillna(999) <= float(max_fee)]

    valid_sort = sort_col if sort_col in view_df.columns else "종합순위"
    ascending = sort_order == "asc"
    view_df = view_df.sort_values(by=valid_sort, ascending=ascending, na_position="last").reset_index(drop=True)
    return base_df, grp_df, available_cols, view_df


def register_score_callbacks(app: Dash, loader: DataLoader, theme: str = "dark") -> None:
    """Tab 5 (ETF 랭킹 순위표) 및 Tab 6 (ETF 비교 분석) 콜백을 등록합니다."""
    plotly_template = "plotly_dark" if theme == "dark" else "plotly_white"
    font_color = "#f8fafc" if theme == "dark" else "#1e293b"
    link_cls = (
        "link-info text-decoration-none fw-semibold"
        if theme == "dark"
        else "link-primary text-decoration-none fw-semibold"
    )
    sticky_bg = "#222222" if theme == "dark" else "#ffffff"
    sticky_header_bg = "#303030" if theme == "dark" else "#f8f9fa"

    # 1. Tab 5: ETF 랭킹 순위표 (활성 탭 지연 로딩 + AUTO 모델 연동 + 좌측 2열 sticky + 수집오류 기본 제외)
    @app.callback(
        Output("ranking-top1-row", "children"),
        Output("ranking-summary-caption", "children"),
        Output("ranking-table-container", "children"),
        Input("main-tabs", "active_tab"),
        Input("ranking-model", "value"),
        Input("store-gbi-model", "data"),
        Input("ranking-group", "value"),
        Input("ranking-search", "value"),
        Input("ranking-sort-col", "value"),
        Input("ranking-sort-order", "value"),
        Input("ranking-min-score", "value"),
        Input("ranking-max-fee", "value"),
        Input("ranking-include-errors", "value"),
    )
    def update_ranking_tab(
        active_tab: str,
        model_name: str,
        gbi_model: str | None,
        selected_group: str,
        keyword: str | None,
        sort_col: str,
        sort_order: str,
        min_score: float | None,
        max_fee: float | None,
        include_errors_opts: list[str] | None,
    ) -> tuple[Any, Any, Any]:
        if active_tab != "tab-ranking":
            return no_update, no_update, no_update

        resolved_model = _resolve_model(model_name, gbi_model)
        include_errors = "include" in set(include_errors_opts or [])
        df = loader.load_etf_scores(resolved_model)
        base_df, grp_df, available_cols, view_df = _filter_ranking_dataframe(
            df=df,
            selected_group=selected_group,
            keyword=keyword,
            sort_col=sort_col,
            sort_order=sort_order,
            min_score=min_score,
            max_fee=max_fee,
            include_errors=include_errors,
        )
        top1_cards = _build_top1_cards(base_df, link_cls)

        model_tag = f"{resolved_model}(GBI 연동)" if model_name == "AUTO" else resolved_model
        err_note = "수집오류 포함" if include_errors else "수집오류 제외"
        caption = (
            f"[{model_tag} · {err_note}] {GROUP_LABELS.get(selected_group, selected_group)} "
            f"총 {len(grp_df)}종목 중 {len(view_df)}종목 표시 (상위 최대 150종목 렌더링 · CSV는 필터 전체 저장)"
        )

        # 대용량 테이블 렌더링 성능 보호를 위해 화면은 최대 150행, CSV는 서버에서 필터 전체 생성
        render_df = view_df.head(150)
        table_rows = []
        for _, row in render_df.iterrows():
            code_str = str(row.get("단축코드", "")).strip()
            cells = []
            for col in available_cols:
                val = row.get(col)
                if pd.isna(val):
                    txt = "-"
                elif col in ("종합순위", "종가", "거래량", "편입종목수"):
                    txt = f"{int(round(float(val))):,}"
                elif col in ("종합점수", "종합순위퍼센트", "점수_수익성", "점수_안정성", "점수_효율성", "점수_유동성", "점수_분산도", "수익률_1개월", "수익률_3개월", "수익률_6개월", "수익률_12개월", "변동성", "MDD", "추적오차", "괴리율", "상위3종목비중", "상위10종목비중"):
                    txt = f"{float(val):.2f}"
                elif col == "시가총액":
                    txt = f"{float(val):,.1f}"
                elif col in ("샤프지수", "총보수"):
                    txt = f"{float(val):.3f}"
                else:
                    txt = str(val)

                if col == "종합순위":
                    cells.append(
                        html.Td(
                            txt,
                            className="text-end text-nowrap",
                            style={
                                "position": "sticky",
                                "left": "0px",
                                "minWidth": "64px",
                                "backgroundColor": sticky_bg,
                                "zIndex": 2,
                            },
                        )
                    )
                elif col == "한글종목명":
                    cell_node: Any = (
                        html.A(
                            txt,
                            href=_naver_etf_url(code_str),
                            target="_blank",
                            rel="noopener noreferrer",
                            className=link_cls,
                            title=f"네이버증권에서 {txt} ({code_str}) 시세 보기",
                        )
                        if code_str
                        else txt
                    )
                    cells.append(
                        html.Td(
                            cell_node,
                            className="text-nowrap",
                            style={
                                "position": "sticky",
                                "left": "64px",
                                "minWidth": "200px",
                                "backgroundColor": sticky_bg,
                                "zIndex": 2,
                                "boxShadow": "2px 0 4px rgba(0, 0, 0, 0.25)",
                            },
                        )
                    )
                elif col == "단축코드":
                    cells.append(html.Td(txt, className="text-nowrap"))
                else:
                    cells.append(html.Td(txt, className="text-end text-nowrap"))
            table_rows.append(html.Tr(cells))

        header_cells = []
        for col in available_cols:
            if col == "종합순위":
                header_cells.append(
                    html.Th(
                        col,
                        className="text-nowrap small",
                        style={
                            "position": "sticky",
                            "left": "0px",
                            "minWidth": "64px",
                            "backgroundColor": sticky_header_bg,
                            "zIndex": 3,
                        },
                    )
                )
            elif col == "한글종목명":
                header_cells.append(
                    html.Th(
                        col,
                        className="text-nowrap small",
                        style={
                            "position": "sticky",
                            "left": "64px",
                            "minWidth": "200px",
                            "backgroundColor": sticky_header_bg,
                            "zIndex": 3,
                            "boxShadow": "2px 0 4px rgba(0, 0, 0, 0.25)",
                        },
                    )
                )
            else:
                header_cells.append(html.Th(col, className="text-nowrap small"))

        table = dbc.Table(
            [
                html.Thead(html.Tr(header_cells)),
                html.Tbody(table_rows),
            ],
            bordered=True,
            hover=True,
            size="sm",
            className="mb-0 small",
        )
        return top1_cards, caption, table

    # 2. Tab 5: 랭킹 CSV 다운로드 (서버 메모리에서 현재 필터 직접 적용)
    @app.callback(
        Output("download-ranking-csv", "data"),
        Input("btn-download-ranking", "n_clicks"),
        State("ranking-model", "value"),
        State("store-gbi-model", "data"),
        State("ranking-group", "value"),
        State("ranking-search", "value"),
        State("ranking-sort-col", "value"),
        State("ranking-sort-order", "value"),
        State("ranking-min-score", "value"),
        State("ranking-max-fee", "value"),
        State("ranking-include-errors", "value"),
        prevent_initial_call=True,
    )
    def download_ranking_csv(
        _n: int | None,
        model_name: str,
        gbi_model: str | None,
        group: str,
        keyword: str | None,
        sort_col: str,
        sort_order: str,
        min_score: float | None,
        max_fee: float | None,
        include_errors_opts: list[str] | None,
    ) -> Any:
        resolved_model = _resolve_model(model_name, gbi_model)
        include_errors = "include" in set(include_errors_opts or [])
        df = loader.load_etf_scores(resolved_model)
        _, _, _, view_df = _filter_ranking_dataframe(
            df=df,
            selected_group=group,
            keyword=keyword,
            sort_col=sort_col,
            sort_order=sort_order,
            min_score=min_score,
            max_fee=max_fee,
            include_errors=include_errors,
        )
        if view_df.empty:
            return no_update
        filename = f"etf_ranking_{group}_{resolved_model}.csv"
        csv_text = "\ufeff" + view_df.to_csv(index=False)
        return dcc.send_string(
            csv_text,
            filename=filename,
            type="text/csv;charset=utf-8",
        )

    # 3-a. Q1: Tab 4(AP) -> Tab 6 비교 요청 수신 시 compare-model / compare-group 자동 동기화
    @app.callback(
        Output("compare-model", "value"),
        Output("compare-group", "value"),
        Input("store-compare-request", "data"),
        prevent_initial_call=True,
    )
    def apply_compare_request_controls(req: dict[str, Any] | None) -> tuple[Any, Any]:
        if not req:
            return no_update, no_update
        return req.get("model", "AUTO"), req.get("group", "국내주식")

    # 3-b. Tab 6: 비교 대상 ETF 3개 드롭다운 옵션 및 기본값(1~3위 또는 AP 요청 3종목) 갱신
    @app.callback(
        Output("compare-slot-0", "options"),
        Output("compare-slot-1", "options"),
        Output("compare-slot-2", "options"),
        Output("compare-slot-0", "value"),
        Output("compare-slot-1", "value"),
        Output("compare-slot-2", "value"),
        Input("compare-model", "value"),
        Input("store-gbi-model", "data"),
        Input("compare-group", "value"),
        Input("store-compare-request", "data"),
    )
    def update_compare_options(
        model_name: str,
        gbi_model: str | None,
        selected_group: str,
        compare_request: dict[str, Any] | None,
    ) -> tuple[Any, ...]:
        resolved_model = _resolve_model(model_name, gbi_model)
        df = _exclude_collection_errors(loader.load_etf_scores(resolved_model))
        grp_df = (
            df[df["그룹"] == selected_group]
            .dropna(subset=["종합점수"])
            .sort_values("종합순위")
            .reset_index(drop=True)
        )
        opts = []
        valid_codes: set[str] = set()
        for _, row in grp_df.iterrows():
            rank_str = f"{int(row['종합순위'])}위" if pd.notna(row.get("종합순위")) else "-"
            name = str(row.get("한글종목약명") or row.get("한글종목명") or "")
            code = str(row["단축코드"]).strip()
            opts.append({"label": f"{rank_str} | [{code}] {name}", "value": code})
            valid_codes.add(code)

        defaults = [opts[min(i, len(opts) - 1)]["value"] if opts else None for i in range(3)]
        if (
            compare_request
            and compare_request.get("group") == selected_group
            and compare_request.get("codes")
        ):
            req_codes = [str(c).strip() for c in compare_request["codes"] if str(c).strip() in valid_codes]
            if req_codes:
                filled = list(req_codes[:3])
                for cand in defaults:
                    if len(filled) >= 3:
                        break
                    if cand and cand not in filled:
                        filled.append(cand)
                while len(filled) < 3:
                    filled.append(defaults[len(filled)])
                defaults = filled[:3]

        return opts, opts, opts, defaults[0], defaults[1], defaults[2]

    # 4. Tab 6: 핵심 6대 지표 요약 비교표 + 1×3 ETF 비교 분석 카드 렌더링
    @app.callback(
        Output("compare-summary-table", "children"),
        Output("compare-cards-row", "children"),
        Input("main-tabs", "active_tab"),
        Input("compare-model", "value"),
        Input("store-gbi-model", "data"),
        Input("compare-group", "value"),
        Input("compare-slot-0", "value"),
        Input("compare-slot-1", "value"),
        Input("compare-slot-2", "value"),
        Input("compare-live-fetch", "value"),
    )
    def update_compare_cards(
        active_tab: str,
        model_name: str,
        gbi_model: str | None,
        selected_group: str,
        code0: str | None,
        code1: str | None,
        code2: str | None,
        live_opts: list[str] | None,
    ) -> tuple[Any, Any]:
        if active_tab != "tab-compare":
            return no_update, no_update

        resolved_model = _resolve_model(model_name, gbi_model)
        df = _exclude_collection_errors(loader.load_etf_scores(resolved_model))
        grp_df = df[df["그룹"] == selected_group].copy()
        fetch_live = "live" in set(live_opts or [])

        market_data_map = fetch_compare_market_data((code0, code1, code2)) if fetch_live else {}

        selected_rows: list[pd.Series | None] = []
        cols = []
        for i, code in enumerate((code0, code1, code2)):
            line_color, fill_color = COMPARE_COLORS[i]
            hit = grp_df[grp_df["단축코드"] == str(code)] if code else pd.DataFrame()
            if hit.empty:
                selected_rows.append(None)
                cols.append(
                    dbc.Col(
                        dbc.Alert(f"ETF {i + 1}을 선택해 주세요.", color="secondary", className="small"),
                        lg=4,
                        className="mb-3",
                    )
                )
                continue

            row = hit.iloc[0]
            selected_rows.append(row)
            code_str = str(row["단축코드"]).strip()
            short_name = str(row.get("한글종목약명") or row.get("한글종목명") or code_str)
            issuer = str(row.get("운용사") or "")

            rank_val = f"{int(row['종합순위'])}위" if pd.notna(row.get("종합순위")) else "-"
            score_val = f"{float(row['종합점수']):.2f}" if pd.notna(row.get("종합점수")) else "-"
            pct_val = f"{float(row['종합순위퍼센트']):.1f}%" if pd.notna(row.get("종합순위퍼센트")) else "-"

            radar_fig = _build_single_radar(row, line_color, fill_color, plotly_template, font_color)

            if fetch_live:
                price_df, holdings_df = market_data_map.get(
                    code_str,
                    (pd.DataFrame(columns=["Close", "Volume"]), pd.DataFrame(columns=["종목명", "구성비중(%)", "링크"])),
                )
                price_section: Any = dcc.Graph(
                    figure=_build_single_price_chart(price_df, line_color, fill_color, plotly_template, font_color),
                    config={"displayModeBar": False},
                )
                holdings_section: Any = _build_holdings_table(holdings_df, line_color, link_cls)
            else:
                price_section = dbc.Alert("실시간 시세 조회가 꺼져 있습니다.", color="secondary", className="py-2 small mb-0")
                holdings_section = dbc.Alert("실시간 보유종목 조회가 꺼져 있습니다.", color="secondary", className="py-2 small mb-0")

            card = dbc.Card(
                [
                    dbc.CardHeader(
                        [
                            html.A(
                                short_name,
                                href=_naver_etf_url(code_str),
                                target="_blank",
                                rel="noopener noreferrer",
                                className=f"{link_cls} fs-6 d-block text-truncate",
                            ),
                            html.Div(f"[{code_str}] {issuer}", className="small text-muted"),
                        ],
                        style={"borderLeft": f"5px solid {line_color}"},
                    ),
                    dbc.CardBody(
                        [
                            dbc.Row(
                                [
                                    dbc.Col([html.Div("종합순위", className="small text-muted"), html.H5(rank_val, className="fw-bold mb-0")], width=4),
                                    dbc.Col([html.Div("종합점수", className="small text-muted"), html.H5(score_val, className="fw-bold mb-0 text-info")], width=4),
                                    dbc.Col([html.Div("순위퍼센트", className="small text-muted"), html.H5(pct_val, className="fw-bold mb-0")], width=4),
                                ],
                                className="text-center mb-3",
                            ),
                            html.Div("멀티팩터 점수 레이다 차트", className="small fw-semibold mb-1"),
                            dcc.Graph(figure=radar_fig, config={"displayModeBar": False}),
                            html.Hr(className="my-2"),
                            html.Div("최근 1년 주가 추이 (네이버 증권)", className="small fw-semibold mb-1"),
                            price_section,
                            html.Hr(className="my-2"),
                            html.Div("멀티팩터 기초 데이터 (16개 지표)", className="small fw-semibold mb-1"),
                            html.Div(_build_fundamental_table(row), style={"maxHeight": "280px", "overflowY": "auto"}),
                            html.Hr(className="my-2"),
                            html.Div("보유종목 TOP 10 (네이버 증권)", className="small fw-semibold mb-1"),
                            holdings_section,
                        ]
                    ),
                ],
                className="h-100 shadow-sm",
            )
            cols.append(dbc.Col(card, lg=4, className="mb-3"))

        summary_table = _build_compare_summary_table(selected_rows, link_cls)
        return summary_table, cols
