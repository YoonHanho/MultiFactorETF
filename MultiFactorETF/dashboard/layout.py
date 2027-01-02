"""
Plotly Dash 4단계(GBI → MACRO → MP → AP) 대시보드 레이아웃 빌더.
"""

from __future__ import annotations

from typing import Any

import dash_bootstrap_components as dbc
from dash import dcc, html

from ..data_loader import SUPPORTED_MODELS
from ..engine.gbi import ACCOUNT_TYPES, GOALS, HORIZONS, RISK_PROFILES, SURVEY_QUESTIONS
from ..engine.mp_engine import ASSET_BUCKETS
from .callbacks_score import ASSET_GROUPS, GROUP_LABELS, RANKING_COLUMNS

_SIGNAL_BADGE_COLOR: dict[str, str] = {
    "positive": "success",
    "negative": "danger",
    "neutral": "secondary",
    "defensive": "info",
}

_SIGNAL_LABEL_KO: dict[str, str] = {
    "positive": "긍정",
    "negative": "부정",
    "neutral": "중립",
    "defensive": "방어",
}

_AXIS_META: tuple[tuple[str, str], ...] = (
    ("growth", "성장·실물 경기 (Growth)"),
    ("liquidity", "유동성·금리 (Liquidity)"),
    ("credit", "신용·리스크 선호 (Credit)"),
    ("market_factor", "시장·팩터 모멘텀 (Market & Factor)"),
)

_AXIS_UX_GUIDE: dict[str, dict[str, str]] = {
    "growth": {
        "left": "경기 침체(-2)",
        "right": "경기 호황(+2)",
        "hint": "기업 이익·고용이 좋아질 것 같으면 오른쪽(+), 경기 둔화가 우려되면 왼쪽(-)",
    },
    "liquidity": {
        "left": "긴축·고금리(-2)",
        "right": "금리인하·완화(+2)",
        "hint": "금리 인하·유동성 공급이 기대되면 오른쪽(+), 고금리·긴축이 우려되면 왼쪽(-)",
    },
    "credit": {
        "left": "신용위기·공포(-2)",
        "right": "위험선호·안정(+2)",
        "hint": "투자심리 안정·위험선호 시 오른쪽(+), 신용불안·변동성 급등 시 왼쪽(-)",
    },
    "market_factor": {
        "left": "방어·하락장(-2)",
        "right": "강세·추세상승(+2)",
        "hint": "주식 상승 추세·모멘텀 강세 시 오른쪽(+), 방어·하락장 전환 시 왼쪽(-)",
    },
}


def _build_header(
    macro_data: dict[str, Any],
    data_source_label: str,
    etf_base_date: str,
) -> dbc.Card:
    as_of = macro_data.get("as_of_date", "-")
    return dbc.Card(
        dbc.CardBody(
            dbc.Row(
                [
                    dbc.Col(
                        [
                            html.H3(
                                "MultiFactorETF 통합 대시보드",
                                className="mb-1 fw-bold",
                            ),
                            html.Div(
                                "자산배분 시뮬레이터 (GBI → MACRO → MP → AP) · ETF 멀티팩터 랭킹 & 1×3 비교 분석",
                                className="text-muted small",
                            ),
                        ],
                        md=7,
                    ),
                    dbc.Col(
                        html.Div(
                            [
                                dbc.Badge(
                                    f"데이터 소스: {data_source_label}",
                                    id="header-source-badge",
                                    color="info",
                                    className="me-2 mb-1",
                                ),
                                dbc.Badge(
                                    f"MACRO 기준일: {as_of}",
                                    color="secondary",
                                    className="me-2 mb-1",
                                ),
                                dbc.Badge(
                                    f"ETF 스코어 기준일: {etf_base_date}",
                                    color="secondary",
                                    className="me-2 mb-1",
                                ),
                                dbc.Badge(
                                    "추천 모델: 기본형",
                                    id="header-model-badge",
                                    color="primary",
                                    className="mb-1",
                                ),
                            ],
                            className="text-md-end mt-2 mt-md-0",
                        ),
                        md=5,
                    ),
                ],
                align="center",
            )
        ),
        className="mb-3 shadow-sm",
    )


def _build_tab_top_nav(
    stage_title: str,
    btn_label: str,
    btn_id: str,
    btn_color: str = "primary",
) -> html.Div:
    """각 탭 우측 상단에 동일한 위치로 <N단계 이동> 버튼을 배치합니다."""
    return html.Div(
        [
            html.Span(stage_title, className="fw-semibold text-muted small"),
            dbc.Button(
                btn_label,
                id=btn_id,
                color=btn_color,
                size="sm",
            ),
        ],
        className="d-flex justify-content-between align-items-center mb-3",
    )


def _build_gbi_tab() -> html.Div:
    survey_blocks = []
    for idx, q in enumerate(SURVEY_QUESTIONS, start=1):
        survey_blocks.append(
            html.Div(
                [
                    html.Label(q["title"], className="fw-semibold small mb-1"),
                    dbc.RadioItems(
                        id=f"survey-q{idx}",
                        options=[
                            {"label": opt["label"], "value": opt["score"]}
                            for opt in q["options"]
                        ],
                        value=2,
                        className="small mb-2",
                    ),
                ],
                className="mb-2",
            )
        )

    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 1 · 투자 목표 및 성향 진단",
                "2단계: MACRO 시황 진단으로 이동 →",
                "btn-goto-macro",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("1단계: 투자 목표 · 성향 입력 (GBI)"),
                                dbc.CardBody(
                                    [
                                        html.Div(
                                            [
                                                html.Label("성향 입력 방식", className="fw-semibold mb-1"),
                                                dbc.RadioItems(
                                                    id="gbi-input-mode",
                                                    options=[
                                                        {"label": "직접 선택", "value": "direct"},
                                                        {"label": "4문항 간이 서베이", "value": "survey"},
                                                    ],
                                                    value="direct",
                                                    inline=True,
                                                ),
                                            ],
                                            className="mb-3",
                                        ),
                                        dbc.Row(
                                            [
                                                dbc.Col(
                                                    [
                                                        html.Label("투자 목적", className="fw-semibold small"),
                                                        dcc.Dropdown(
                                                            id="gbi-goal",
                                                            options=[{"label": g, "value": g} for g in GOALS],
                                                            value="자산증식",
                                                            clearable=False,
                                                            className="text-dark",
                                                        ),
                                                    ],
                                                    md=6,
                                                    className="mb-3",
                                                ),
                                                dbc.Col(
                                                    [
                                                        html.Label("투자 성향", className="fw-semibold small"),
                                                        dcc.Dropdown(
                                                            id="gbi-risk",
                                                            options=[{"label": r, "value": r} for r in RISK_PROFILES],
                                                            value="중립형",
                                                            clearable=False,
                                                            className="text-dark",
                                                        ),
                                                    ],
                                                    md=6,
                                                    className="mb-3",
                                                ),
                                            ]
                                        ),
                                        dbc.Row(
                                            [
                                                dbc.Col(
                                                    [
                                                        html.Label("투자 기간", className="fw-semibold small"),
                                                        dcc.Dropdown(
                                                            id="gbi-horizon",
                                                            options=[{"label": h, "value": h} for h in HORIZONS],
                                                            value="3~7년",
                                                            clearable=False,
                                                            className="text-dark",
                                                        ),
                                                    ],
                                                    md=4,
                                                    className="mb-3",
                                                ),
                                                dbc.Col(
                                                    [
                                                        html.Label("계좌 유형", className="fw-semibold small"),
                                                        dcc.Dropdown(
                                                            id="gbi-account",
                                                            options=[{"label": a, "value": a} for a in ACCOUNT_TYPES],
                                                            value="일반계좌",
                                                            clearable=False,
                                                            className="text-dark",
                                                        ),
                                                    ],
                                                    md=4,
                                                    className="mb-3",
                                                ),
                                                dbc.Col(
                                                    [
                                                        html.Label("투자 금액 (원)", className="fw-semibold small"),
                                                        dbc.Input(
                                                            id="gbi-amount",
                                                            type="number",
                                                            value=50_000_000,
                                                            min=1_000_000,
                                                            step=1_000_000,
                                                        ),
                                                    ],
                                                    md=4,
                                                    className="mb-3",
                                                ),
                                            ]
                                        ),
                                        html.Div(
                                            dbc.Card(
                                                [
                                                    dbc.CardHeader("4문항 간이 투자성향 서베이"),
                                                    dbc.CardBody(
                                                        survey_blocks
                                                        + [
                                                            dbc.Alert(
                                                                id="survey-result-alert",
                                                                color="info",
                                                                className="mb-0 py-2 small",
                                                            )
                                                        ]
                                                    ),
                                                ],
                                                className="mt-2",
                                            ),
                                            id="gbi-survey-container",
                                            style={"display": "none"},
                                        ),
                                    ]
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=7,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("GBI 진단 요약 및 추천 모델"),
                                dbc.CardBody(
                                    [
                                        html.Div(id="gbi-summary-panel"),
                                    ]
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=5,
                        className="mb-3",
                    ),
                ]
            )
        ],
        className="pt-3",
    )


def _build_macro_indicators_grid(macro_data: dict[str, Any]) -> dbc.Row:
    axes = macro_data.get("axes", {})
    cols = []
    for axis_key, fallback_label in _AXIS_META:
        axis_obj = axes.get(axis_key, {})
        label = axis_obj.get("label", fallback_label)
        score = axis_obj.get("score", 0.0)
        indicators = axis_obj.get("indicators", [])

        rows = []
        for ind in indicators:
            sig = str(ind.get("signal", "neutral"))
            rows.append(
                html.Tr(
                    [
                        html.Td(ind.get("name", "-"), className="small"),
                        html.Td(ind.get("value_display", "-"), className="small fw-semibold text-end"),
                        html.Td(
                            dbc.Badge(
                                _SIGNAL_LABEL_KO.get(sig, sig),
                                color=_SIGNAL_BADGE_COLOR.get(sig, "secondary"),
                                className="px-2",
                            ),
                            className="text-end",
                        ),
                    ]
                )
            )

        cols.append(
            dbc.Col(
                dbc.Card(
                    [
                        dbc.CardHeader(
                            dbc.Row(
                                [
                                    dbc.Col(html.Span(label, className="fw-semibold small")),
                                    dbc.Col(
                                        dbc.Badge(
                                            f"{score:+.2f}",
                                            color="success" if score > 0 else ("danger" if score < 0 else "secondary"),
                                        ),
                                        className="text-end",
                                        width="auto",
                                    ),
                                ],
                                align="center",
                            )
                        ),
                        dbc.CardBody(
                            dbc.Table(
                                [html.Tbody(rows)],
                                bordered=False,
                                hover=True,
                                size="sm",
                                className="mb-0",
                            ),
                            className="py-2",
                        ),
                    ],
                    className="h-100 shadow-sm",
                ),
                md=6,
                className="mb-3",
            )
        )
    return dbc.Row(cols)


def _build_macro_tab(macro_data: dict[str, Any], theme: str = "dark") -> html.Div:
    axes = macro_data.get("axes", {})
    regime_label = macro_data.get("regime_label", "-")
    summary_lines = macro_data.get("regime_summary", [])
    if isinstance(summary_lines, str):
        summary_lines = [summary_lines]

    mark_style = {
        "color": "#f8fafc" if theme == "dark" else "#1e293b",
        "fontWeight": "600",
        "fontSize": "11px",
        "whiteSpace": "nowrap",
    }

    sliders = []
    for axis_key, axis_label in _AXIS_META:
        init_val = float(axes.get(axis_key, {}).get("score", 0.0))
        guide = _AXIS_UX_GUIDE[axis_key]
        axis_marks = {
            -2: {"label": guide["left"], "style": mark_style},
            0: {"label": "중립(0)", "style": mark_style},
            2: {"label": guide["right"], "style": mark_style},
        }
        sliders.append(
            html.Div(
                [
                    dbc.Row(
                        [
                            dbc.Col(html.Label(axis_label, className="small fw-semibold mb-0")),
                            dbc.Col(
                                dbc.Badge(
                                    f"{init_val:+.2f}",
                                    id=f"macro-val-{axis_key}",
                                    color="success" if init_val > 0 else ("danger" if init_val < 0 else "secondary"),
                                    className="px-2 py-1",
                                ),
                                width="auto",
                            ),
                        ],
                        align="center",
                    ),
                    html.Div(guide["hint"], className="text-muted mb-1", style={"fontSize": "11px"}),
                    html.Div(
                        dcc.Slider(
                            id=f"macro-slider-{axis_key}",
                            min=-2.0,
                            max=2.0,
                            step=0.05,
                            value=init_val,
                            marks=axis_marks,
                            allow_direct_input=False,
                            tooltip={"placement": "bottom", "always_visible": False},
                        ),
                        className="px-2",
                    ),
                ],
                className="mb-3",
            )
        )

    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 2 · 거시경제 4대 축 진단 및 What-If 시뮬레이션",
                "3단계: MP 자산배분으로 이동 →",
                "btn-goto-mp",
            ),
            dbc.Card(
                dbc.CardBody(
                    [
                        html.Div(
                            [
                                html.Span("현재 거시경제 국면: ", className="fw-semibold me-2"),
                                dbc.Badge(
                                    regime_label,
                                    id="macro-regime-badge",
                                    color="warning",
                                    className="fs-6 px-3 py-2",
                                ),
                            ],
                            className="mb-2",
                        ),
                        html.Ul(
                            [html.Li(line, className="small mb-1") for line in summary_lines],
                            className="mb-0 ps-3",
                        ),
                    ]
                ),
                className="mb-3 shadow-sm",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("4대 거시경제 축 스코어 시각화"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        id="macro-axis-chart",
                                        config={"displayModeBar": False},
                                        style={"height": "340px"},
                                    )
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=7,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader(
                                    dbc.Row(
                                        [
                                            dbc.Col("What-If 시나리오 슬라이더"),
                                            dbc.Col(
                                                dbc.Button(
                                                    "현재 시황 복원",
                                                    id="btn-reset-macro",
                                                    color="outline-secondary",
                                                    size="sm",
                                                ),
                                                width="auto",
                                            ),
                                        ],
                                        align="center",
                                    )
                                ),
                                dbc.CardBody(
                                    [
                                        html.Div(
                                            [
                                                html.Span("원클릭 시나리오 프리셋: ", className="small text-muted me-2"),
                                                dbc.ButtonGroup(
                                                    [
                                                        dbc.Button("골디락스", id="btn-preset-goldilocks", color="outline-success", size="sm"),
                                                        dbc.Button("스태그플레이션", id="btn-preset-stagflation", color="outline-warning", size="sm"),
                                                        dbc.Button("경기 침체", id="btn-preset-recession", color="outline-danger", size="sm"),
                                                    ],
                                                    size="sm",
                                                ),
                                            ],
                                            className="mb-3 d-flex flex-wrap align-items-center gap-1",
                                        ),
                                        *sliders,
                                    ]
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=5,
                        className="mb-3",
                    ),
                ]
            ),
            html.H6("16개 세부 거시지표 스냅샷", className="fw-bold mt-2 mb-2"),
            _build_macro_indicators_grid(macro_data),
        ],
        className="pt-3",
    )


def _build_mp_tab() -> html.Div:
    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 3 · SAA + MACRO TAA 모델 포트폴리오 (MP)",
                "4단계: AP 실제 ETF 매칭으로 이동 →",
                "btn-goto-ap",
            ),
            html.Div(id="mp-irp-alert", className="mb-3"),
            dbc.Row(id="mp-kpi-row", className="mb-3"),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("SAA vs 최종 MP 비중 비교 (TAA 조정 반영)"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        id="mp-bar-chart",
                                        config={"displayModeBar": False},
                                        style={"height": "340px"},
                                    )
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=7,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("최종 MP 5개 자산군 구성"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        id="mp-donut-chart",
                                        config={"displayModeBar": False},
                                        style={"height": "340px"},
                                    )
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=5,
                        className="mb-3",
                    ),
                ]
            ),
            dbc.Card(
                [
                    dbc.CardHeader("SAA + MACRO TAA 분해 결합 테이블"),
                    dbc.CardBody(html.Div(id="mp-table-container")),
                ],
                className="shadow-sm mb-3",
            ),
        ],
        className="pt-3",
    )


def _build_ap_tab() -> html.Div:
    override_cols = []
    for bucket in ASSET_BUCKETS:
        override_cols.append(
            dbc.Col(
                [
                    html.Label(f"{bucket} 수동 교체 (Top 5)", className="small fw-semibold"),
                    dcc.Dropdown(
                        id=f"ap-override-{bucket}",
                        options=[],
                        value=None,
                        placeholder="자동 추천 유지",
                        clearable=True,
                        className="text-dark small",
                    ),
                ],
                md=4,
                lg=True,
                className="mb-2",
            )
        )

    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 4 · 실제 ETF 매칭 및 매수주수 산출 (AP)",
                "5단계: ETF 랭킹 순위표로 이동 →",
                "btn-goto-ranking",
            ),
            dbc.Card(
                [
                    dbc.CardHeader("AP 실제 ETF 매칭 옵션 및 실무 필터"),
                    dbc.CardBody(
                        [
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            html.Label("스코어링 모델", className="small fw-semibold"),
                                            dcc.Dropdown(
                                                id="ap-model-select",
                                                options=[{"label": "자동 추천 (GBI 연동)", "value": "AUTO"}]
                                                + [{"label": m, "value": m} for m in SUPPORTED_MODELS],
                                                value="AUTO",
                                                clearable=False,
                                                className="text-dark",
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("버킷당 ETF 수", className="small fw-semibold"),
                                            dbc.RadioItems(
                                                id="ap-etfs-per-bucket",
                                                options=[
                                                    {"label": "1종목", "value": 1},
                                                    {"label": "2종목", "value": 2},
                                                ],
                                                value=2,
                                                inline=True,
                                                className="mt-1",
                                            ),
                                        ],
                                        md=2,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("실무 필터 옵션", className="small fw-semibold d-block"),
                                            dbc.Checklist(
                                                id="ap-options",
                                                options=[
                                                    {"label": "동일 기초지수명 중복 제거", "value": "dedup"},
                                                    {"label": "합성 ETF 제외", "value": "no_synth"},
                                                    {"label": "헤지 ETF 제외", "value": "no_hedge"},
                                                    {"label": "인컴(고배당/커버드콜) 가점", "value": "income"},
                                                ],
                                                value=["dedup"],
                                                inline=True,
                                                switch=True,
                                                className="small mt-1",
                                            ),
                                        ],
                                        md=5,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("내보내기", className="small fw-semibold d-block"),
                                            dbc.Button(
                                                "AP CSV 다운로드",
                                                id="btn-download-ap",
                                                color="success",
                                                size="sm",
                                                className="w-100 mt-1",
                                            ),
                                            dcc.Download(id="download-ap-csv"),
                                        ],
                                        md=2,
                                        className="mb-2",
                                    ),
                                ],
                                align="center",
                            ),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        html.Span("버킷 후보 1×3 상세 비교: ", className="small fw-semibold text-muted"),
                                        width="auto",
                                    ),
                                    dbc.Col(
                                        dcc.Dropdown(
                                            id="ap-compare-bucket",
                                            options=[{"label": b, "value": b} for b in ASSET_BUCKETS],
                                            value="국내주식",
                                            clearable=False,
                                            className="text-dark small",
                                        ),
                                        xs=6,
                                        md=3,
                                    ),
                                    dbc.Col(
                                        dbc.Button(
                                            "선택 버킷 Top 3 비교하기 →",
                                            id="btn-ap-compare-top3",
                                            color="info",
                                            size="sm",
                                        ),
                                        width="auto",
                                    ),
                                ],
                                align="center",
                                className="g-2 mt-2 mb-2",
                            ),
                            dbc.Accordion(
                                [
                                    dbc.AccordionItem(
                                        [
                                            dbc.Row(override_cols),
                                            dbc.Button(
                                                "수동 교체 초기화",
                                                id="btn-reset-overrides",
                                                color="outline-secondary",
                                                size="sm",
                                                className="mt-1",
                                            ),
                                        ],
                                        title="버킷별 Top 5 후보 수동 교체 (Custom Overrides)",
                                    )
                                ],
                                start_collapsed=True,
                                className="mt-2",
                            ),
                        ]
                    ),
                ],
                className="mb-3 shadow-sm",
            ),
            dbc.Row(id="ap-kpi-row", className="mb-3"),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("5대 평가영역 가중평균 점수 (레이더)"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        id="ap-radar-chart",
                                        config={"displayModeBar": False},
                                        style={"height": "340px"},
                                    )
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=5,
                        className="mb-3",
                    ),
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader("최종 편입 ETF 비중 및 자산군 분포"),
                                dbc.CardBody(
                                    dcc.Graph(
                                        id="ap-alloc-chart",
                                        config={"displayModeBar": False},
                                        style={"height": "340px"},
                                    )
                                ),
                            ],
                            className="h-100 shadow-sm",
                        ),
                        lg=7,
                        className="mb-3",
                    ),
                ]
            ),
            dbc.Card(
                [
                    dbc.CardHeader("최종 AP 편입 ETF 포트폴리오 (확정 스키마 · 매수주수 포함)"),
                    dbc.CardBody(
                        [
                            html.Div(id="ap-table-container", style={"overflowX": "auto"}),
                            html.Div(id="ap-guardrail-footer", className="text-muted small mt-2"),
                        ]
                    ),
                ],
                className="shadow-sm mb-4",
            ),
        ],
        className="pt-3",
    )


def _build_ranking_tab() -> html.Div:
    """Tab 5: <ETF 랭킹 순위표> 레이아웃 (자산군별 1위 카드 + 필터/정렬/검색 + 26컬럼 표)."""
    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 5 · ETF 멀티팩터 랭킹 순위표 (자산군별 1위 카드 · 26개 지표)",
                "6단계: ETF 1×3 비교 분석으로 이동 →",
                "btn-goto-compare",
            ),
            dbc.Row(id="ranking-top1-row", className="mb-3"),
            dbc.Card(
                [
                    dbc.CardHeader("랭킹 필터 · 검색 · 정렬"),
                    dbc.CardBody(
                        [
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            html.Label("스코어링 모델", className="small fw-semibold"),
                                            dcc.Dropdown(
                                                id="ranking-model",
                                                options=[{"label": "자동 추천 (GBI 연동)", "value": "AUTO"}]
                                                + [{"label": m, "value": m} for m in SUPPORTED_MODELS],
                                                value="AUTO",
                                                clearable=False,
                                                className="text-dark",
                                            ),
                                        ],
                                        md=2,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("자산군 그룹", className="small fw-semibold d-block"),
                                            dbc.RadioItems(
                                                id="ranking-group",
                                                options=[
                                                    {"label": GROUP_LABELS[g], "value": g}
                                                    for g in ASSET_GROUPS
                                                ],
                                                value="국내주식",
                                                inline=True,
                                                className="small mt-1",
                                            ),
                                        ],
                                        md=5,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("종목명 / 단축코드 검색", className="small fw-semibold"),
                                            dbc.Input(
                                                id="ranking-search",
                                                type="text",
                                                placeholder="예: 미국배당, 360750, 머니마켓",
                                                debounce=True,
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("내보내기", className="small fw-semibold d-block"),
                                            dbc.Button(
                                                "랭킹 CSV 다운로드",
                                                id="btn-download-ranking",
                                                color="success",
                                                size="sm",
                                                className="w-100 mt-1",
                                            ),
                                            dcc.Download(id="download-ranking-csv"),
                                        ],
                                        md=2,
                                        className="mb-2",
                                    ),
                                ],
                                align="center",
                            ),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        [
                                            html.Label("정렬 기준 컬럼", className="small fw-semibold"),
                                            dcc.Dropdown(
                                                id="ranking-sort-col",
                                                options=[{"label": c, "value": c} for c in RANKING_COLUMNS],
                                                value="종합순위",
                                                clearable=False,
                                                className="text-dark small",
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("정렬 방향", className="small fw-semibold d-block"),
                                            dbc.RadioItems(
                                                id="ranking-sort-order",
                                                options=[
                                                    {"label": "오름차순", "value": "asc"},
                                                    {"label": "내림차순", "value": "desc"},
                                                ],
                                                value="asc",
                                                inline=True,
                                                className="small mt-1",
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("최소 종합점수", className="small fw-semibold"),
                                            dbc.Input(
                                                id="ranking-min-score",
                                                type="number",
                                                placeholder="예: 50",
                                                min=0,
                                                max=100,
                                                step=1,
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                    dbc.Col(
                                        [
                                            html.Label("최대 총보수 (%)", className="small fw-semibold"),
                                            dbc.Input(
                                                id="ranking-max-fee",
                                                type="number",
                                                placeholder="예: 0.5",
                                                min=0,
                                                max=5,
                                                step=0.05,
                                            ),
                                        ],
                                        md=3,
                                        className="mb-2",
                                    ),
                                ],
                                align="center",
                            ),
                            dbc.Row(
                                [
                                    dbc.Col(
                                        dbc.Checklist(
                                            id="ranking-include-errors",
                                            options=[{"label": "수집오류 종목 포함 (기본: 제외)", "value": "include"}],
                                            value=[],
                                            switch=True,
                                            className="small mt-1",
                                        ),
                                        md=12,
                                    ),
                                ]
                            ),
                        ]
                    ),
                ],
                className="mb-3 shadow-sm",
            ),
            dbc.Card(
                [
                    dbc.CardHeader(html.Span(id="ranking-summary-caption", className="small fw-semibold")),
                    dbc.CardBody(
                        html.Div(
                            id="ranking-table-container",
                            style={"overflowX": "auto", "maxHeight": "620px", "overflowY": "auto"},
                        )
                    ),
                ],
                className="shadow-sm mb-4",
            ),
        ],
        className="pt-3",
    )


def _build_compare_tab() -> html.Div:
    """Tab 6: <ETF 비교 분석> 1×3 병렬 비교 레이아웃."""
    return html.Div(
        [
            _build_tab_top_nav(
                "Stage 6 · ETF 1×3 비교 분석 (레이다 · 1년 주가 · 기초데이터 · 보유종목 TOP 10)",
                "1단계: GBI 처음으로 이동 ↺",
                "btn-goto-gbi",
                btn_color="outline-secondary",
            ),
            dbc.Card(
                dbc.CardBody(
                    [
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("스코어링 모델", className="small fw-semibold"),
                                        dcc.Dropdown(
                                            id="compare-model",
                                            options=[{"label": "자동 추천 (GBI 연동)", "value": "AUTO"}]
                                            + [{"label": m, "value": m} for m in SUPPORTED_MODELS],
                                            value="AUTO",
                                            clearable=False,
                                            className="text-dark",
                                        ),
                                    ],
                                    md=3,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    [
                                        html.Label("비교 대상 자산군", className="small fw-semibold d-block"),
                                        dbc.RadioItems(
                                            id="compare-group",
                                            options=[
                                                {"label": GROUP_LABELS[g], "value": g}
                                                for g in ASSET_GROUPS
                                            ],
                                            value="국내주식",
                                            inline=True,
                                            className="small mt-1",
                                        ),
                                    ],
                                    md=6,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    [
                                        html.Label("실시간 외부 조회", className="small fw-semibold d-block"),
                                        dbc.Checklist(
                                            id="compare-live-fetch",
                                            options=[{"label": "1년 주가 · 보유종목 TOP 10 조회", "value": "live"}],
                                            value=["live"],
                                            switch=True,
                                            className="small mt-1",
                                        ),
                                    ],
                                    md=3,
                                    className="mb-2",
                                ),
                            ],
                            align="center",
                        ),
                        dbc.Row(
                            [
                                dbc.Col(
                                    [
                                        html.Label("ETF 1 선택 (검색 가능)", className="small fw-semibold"),
                                        dcc.Dropdown(id="compare-slot-0", options=[], value=None, clearable=False, className="text-dark small"),
                                    ],
                                    md=4,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    [
                                        html.Label("ETF 2 선택 (검색 가능)", className="small fw-semibold"),
                                        dcc.Dropdown(id="compare-slot-1", options=[], value=None, clearable=False, className="text-dark small"),
                                    ],
                                    md=4,
                                    className="mb-2",
                                ),
                                dbc.Col(
                                    [
                                        html.Label("ETF 3 선택 (검색 가능)", className="small fw-semibold"),
                                        dcc.Dropdown(id="compare-slot-2", options=[], value=None, clearable=False, className="text-dark small"),
                                    ],
                                    md=4,
                                    className="mb-2",
                                ),
                            ]
                        ),
                    ]
                ),
                className="mb-3 shadow-sm",
            ),
            dcc.Loading(
                html.Div(
                    [
                        html.Div(id="compare-summary-table", className="mb-3"),
                        dbc.Row(id="compare-cards-row"),
                    ]
                ),
                type="dot",
            ),
        ],
        className="pt-3",
    )


def build_layout(
    macro_data: dict[str, Any],
    data_source_label: str,
    etf_base_date: str,
    theme: str = "dark",
) -> dbc.Container:
    """전체 통합 6단계 Dash 레이아웃을 생성합니다."""
    return dbc.Container(
        [
            dcc.Store(id="store-macro-default", data=macro_data),
            dcc.Store(id="store-gbi-model", data="기본형"),
            dcc.Store(id="store-ap-records", data=[]),
            dcc.Store(id="store-ap-top5", data={}),
            dcc.Store(id="store-compare-request", data=None),
            _build_header(macro_data, data_source_label, etf_base_date),
            dbc.Tabs(
                [
                    dbc.Tab(_build_gbi_tab(), label="1. GBI (투자목표·성향)", tab_id="tab-gbi"),
                    dbc.Tab(_build_macro_tab(macro_data, theme=theme), label="2. MACRO (거시국면·What-If)", tab_id="tab-macro"),
                    dbc.Tab(_build_mp_tab(), label="3. MP (SAA+TAA 자산배분)", tab_id="tab-mp"),
                    dbc.Tab(_build_ap_tab(), label="4. AP (실제 ETF 매칭)", tab_id="tab-ap"),
                    dbc.Tab(_build_ranking_tab(), label="5. ETF 랭킹 순위표", tab_id="tab-ranking"),
                    dbc.Tab(_build_compare_tab(), label="6. ETF 비교 분석 (1×3)", tab_id="tab-compare"),
                ],
                id="main-tabs",
                active_tab="tab-gbi",
            ),
        ],
        fluid=True,
        className="py-3 px-3 px-md-4",
    )
