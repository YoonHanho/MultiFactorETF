"""
국내상장 ETF 멀티팩터 대시보드 (Streamlit).

`output/` 폴더에 저장된 멀티팩터 스코어 CSV 파일을 소스로 동작하며,
기존 데이터 수집·스코어링 패키지와 독립적으로 실행됩니다.

실행 방법:
    streamlit run dashboard_app.py
"""

from __future__ import annotations

from datetime import datetime, timedelta
import html
from io import StringIO
from pathlib import Path
import re
from urllib.parse import quote

import FinanceDataReader as fdr
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st

# ==============================================================================
# 상수 및 기본 설정
# ==============================================================================
OUTPUT_DIR = Path(__file__).resolve().parent / "output"
ASSET_GROUPS = ("국내주식", "해외주식", "국내채권", "해외채권")
GROUP_LABELS = {
    "국내주식": "국내주식형",
    "해외주식": "해외주식형",
    "국내채권": "국내채권형",
    "해외채권": "해외채권형",
}

# 1번 탭 <ETF 랭킹 순위표> 지정 컬럼 순서
RANKING_COLUMNS = [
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
]

# 2번 탭 <ETF 비교 분석> 기초 데이터 항목 및 표시 포맷
FUNDAMENTAL_METRICS = [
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
]

RADAR_CATEGORIES = [
    ("점수_수익성", "수익성"),
    ("점수_안정성", "안정성"),
    ("점수_효율성", "효율성"),
    ("점수_유동성", "유동성"),
    ("점수_분산도", "분산도"),
]

# 종목별 카드/차트 포인트 컬러 (3개 열 구분)
COMPARE_COLORS = [
    ("#2563EB", "rgba(37, 99, 235, 0.22)"),   # Blue
    ("#059669", "rgba(5, 150, 105, 0.22)"),   # Emerald
    ("#D97706", "rgba(217, 119, 6, 0.22)"),   # Amber
]

NAVER_COMPONENT_API = "https://stock.naver.com/api/domestic/detail/{code}/ETFComponent"
NAVER_FCHART_API = "https://fchart.stock.naver.com/sise.nhn?timeframe=day&count=300&requestType=0&symbol={code}"
_FCHART_RE = re.compile(r'<item data="(.*?)" />')
_SCORE_FILE_RE = re.compile(r"^etf_score_(.+)_(\d{8})\.csv$")


# ==============================================================================
# 데이터 로드 및 외부 API 수집 함수 (캐싱 적용)
# ==============================================================================
def discover_score_files(output_dir: Path = OUTPUT_DIR) -> dict[str, Path]:
    """
    output 폴더 하위의 멀티팩터 스코어 CSV 파일(master/latest 제외)을 탐색하여
    {"공격형 20261129": Path(...)} 형태로 최신일자 우선 정렬해 반환합니다.
    """
    if not output_dir.exists():
        return {}

    found: list[tuple[str, str, Path]] = []
    for csv_path in output_dir.rglob("etf_score_*.csv"):
        # latest 폴더는 중복 방지를 위해 제외
        if "latest" in csv_path.parts:
            continue
        match = _SCORE_FILE_RE.match(csv_path.name)
        if not match:
            continue
        model_name, date_str = match.group(1), match.group(2)
        if model_name.lower() == "master":
            continue
        found.append((date_str, model_name, csv_path))

    # 최신 날짜 내림차순, 모델명(기본형 우선) 순으로 정렬
    model_order = {"기본형": 0, "공격형": 1, "안정형": 2, "장기형": 3}
    found.sort(key=lambda x: (-int(x[0]), model_order.get(x[1], 99), x[1]))

    return {f"{model} {date_str}": path for date_str, model, path in found}


@st.cache_data(ttl=600)
def load_score_csv(csv_path_str: str) -> pd.DataFrame:
    """선택된 스코어 CSV 파일을 로드하고 핵심 컬럼 타입을 정제합니다."""
    dtype = {"표준코드": str, "단축코드": str, "기준일자": str}
    try:
        df = pd.read_csv(csv_path_str, dtype=dtype, encoding="utf-8-sig")
    except UnicodeDecodeError:
        df = pd.read_csv(csv_path_str, dtype=dtype, encoding="cp949")

    if "단축코드" in df.columns:
        df["단축코드"] = df["단축코드"].astype(str).str.strip()

    if "그룹" not in df.columns and {"기초시장분류", "기초자산분류"}.issubset(df.columns):
        df["그룹"] = df["기초시장분류"].astype(str).str.strip() + df["기초자산분류"].astype(str).str.strip()

    # 수치형 컬럼 안전 변환
    numeric_cols = [c for c in RANKING_COLUMNS if c not in ("한글종목명", "단축코드")]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    return df


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_1y_price_fdr(code: str) -> pd.DataFrame:
    """
    FinanceDataReader를 활용하여 단일 ETF의 최근 1년치 일별 시세를 수집합니다.
    (알파벳 신규 종목코드 오라우팅 방지 및 타임아웃 보장을 위해 NAVER 소스 명시 + 고속 Fallback 적용)
    """
    end_dt = datetime.today()
    start_dt = end_dt - timedelta(days=365)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")

    # 1차: FinanceDataReader (NAVER 소스 명시)
    try:
        df = fdr.DataReader(f"NAVER:{code}", start_str, end_str)
        if df is not None and not df.empty and "Close" in df.columns:
            return df[["Close", "Volume"]].dropna(subset=["Close"]).sort_index()
    except Exception:
        pass

    # 2차 Fallback: 네이버 차트 API 직접 조회 (timeout 보장)
    try:
        resp = requests.get(
            NAVER_FCHART_API.format(code=code),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if resp.status_code == 200 and resp.text:
            items = _FCHART_RE.findall(resp.text)
            if items:
                raw = pd.read_csv(
                    StringIO("\n".join(items)),
                    sep="|",
                    header=None,
                    names=["Date", "Open", "High", "Low", "Close", "Volume"],
                    dtype={"Date": str},
                )
                raw["Date"] = pd.to_datetime(raw["Date"], format="%Y%m%d", errors="coerce")
                raw = raw.dropna(subset=["Date", "Close"]).set_index("Date").sort_index()
                return raw.loc[start_str:end_str, ["Close", "Volume"]]
    except Exception:
        pass

    return pd.DataFrame(columns=["Close", "Volume"])


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_top10_holdings_naver(code: str) -> pd.DataFrame:
    """
    네이버 증권 ETF 구성종목 API에서 보유종목 TOP 10(종목명, 구성비중, 네이버증권 아웃링크)을 추출합니다.
    - 국내주식 (componentItemCode 존재): https://stock.naver.com/domestic/stock/{code}/price
    - 해외주식 (componentReutersCode 존재): https://stock.naver.com/worldstock/stock/{reuters_code}/price
    - 매칭 불가(채권/현금/파생 등): 링크 빈 문자열("")
    """
    empty_cols = ["종목명", "구성비중(%)", "링크"]
    try:
        resp = requests.get(
            NAVER_COMPONENT_API.format(code=code),
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": f"https://stock.naver.com/domestic/stock/{code}/info/analysis",
            },
            timeout=10,
        )
        if resp.status_code != 200:
            return pd.DataFrame(columns=empty_cols)

        payload = resp.json()
        if not isinstance(payload, list) or not payload:
            return pd.DataFrame(columns=empty_cols)

        rows = []
        for comp in payload:
            if not isinstance(comp, dict):
                continue
            name = str(comp.get("componentName", "")).strip()
            weight_raw = comp.get("weight")
            try:
                weight = float(str(weight_raw).replace(",", "").strip())
            except (TypeError, ValueError):
                continue
            if not name or weight <= 0:
                continue

            item_code = str(comp.get("componentItemCode") or "").strip()
            reuters_code = str(comp.get("componentReutersCode") or "").strip()
            if item_code:
                url = f"https://stock.naver.com/domestic/stock/{quote(item_code, safe='')}/price"
            elif reuters_code:
                url = f"https://stock.naver.com/worldstock/stock/{quote(reuters_code, safe='.')}/price"
            else:
                url = ""

            rows.append({"종목명": name, "구성비중(%)": round(weight, 2), "링크": url})

        if not rows:
            return pd.DataFrame(columns=empty_cols)

        df = pd.DataFrame(rows).sort_values("구성비중(%)", ascending=False).head(10).reset_index(drop=True)
        df.index = df.index + 1
        df.index.name = "순위"
        return df
    except Exception:
        return pd.DataFrame(columns=empty_cols)


# ==============================================================================
# 시각화 및 UI 렌더링 컴포넌트
# ==============================================================================
def inject_custom_css() -> None:
    """깔끔하고 가독성 높은 대시보드 카드 및 레이아웃 스타일을 적용합니다."""
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1480px;
        }
        .top1-card {
            background: linear-gradient(135deg, #ffffff 0%, #f8fafc 100%);
            border: 1px solid #e2e8f0;
            border-top: 4px solid #2563eb;
            border-radius: 12px;
            padding: 16px 18px;
            box-shadow: 0 2px 6px rgba(15, 23, 42, 0.05);
            height: 100%;
        }
        .top1-card.card-1 { border-top-color: #2563eb; }
        .top1-card.card-2 { border-top-color: #7c3aed; }
        .top1-card.card-3 { border-top-color: #059669; }
        .top1-card.card-4 { border-top-color: #d97706; }
        .top1-badge {
            font-size: 0.78rem;
            font-weight: 700;
            color: #475569;
            letter-spacing: 0.02em;
            margin-bottom: 6px;
        }
        .top1-name {
            font-size: 1.05rem;
            font-weight: 700;
            color: #0f172a;
            margin-bottom: 4px;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
        }
        .top1-code {
            font-size: 0.8rem;
            color: #64748b;
            margin-bottom: 10px;
        }
        .top1-score {
            font-size: 1.45rem;
            font-weight: 800;
            color: #1e40af;
        }
        .top1-sub {
            font-size: 0.8rem;
            color: #475569;
            margin-top: 6px;
        }
        .compare-header {
            border-radius: 10px;
            padding: 14px 16px;
            background: #f8fafc;
            border: 1px solid #e2e8f0;
            margin-bottom: 10px;
        }
        .compare-title {
            font-size: 1.05rem;
            font-weight: 700;
            color: #0f172a;
            margin-bottom: 2px;
        }
        .compare-code {
            font-size: 0.82rem;
            color: #64748b;
        }
        .holdings-wrap {
            border: 1px solid rgba(148, 163, 184, 0.25);
            border-radius: 10px;
            overflow: hidden;
            max-height: 350px;
            overflow-y: auto;
        }
        .holdings-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.86rem;
        }
        .holdings-table th {
            text-align: left;
            padding: 8px 10px;
            font-weight: 600;
            opacity: 0.8;
            border-bottom: 1px solid rgba(148, 163, 184, 0.25);
            background: rgba(148, 163, 184, 0.08);
        }
        .holdings-table td {
            padding: 7px 10px;
            border-bottom: 1px solid rgba(148, 163, 184, 0.14);
            vertical-align: middle;
        }
        .holdings-table tr:last-child td {
            border-bottom: none;
        }
        .holdings-rank {
            width: 36px;
            text-align: right;
            opacity: 0.7;
        }
        .holdings-link {
            color: inherit !important;
            text-decoration: none;
            border-bottom: 1px dashed rgba(96, 165, 250, 0.75);
        }
        .holdings-link:hover {
            color: #60a5fa !important;
            border-bottom-style: solid;
        }
        .holdings-bar-cell {
            width: 120px;
            white-space: nowrap;
        }
        .holdings-bar-wrap {
            display: inline-flex;
            align-items: center;
            gap: 8px;
            width: 100%;
        }
        .holdings-bar-bg {
            flex: 1;
            height: 7px;
            background: rgba(148, 163, 184, 0.22);
            border-radius: 999px;
            overflow: hidden;
        }
        .holdings-bar-fill {
            height: 100%;
            border-radius: 999px;
        }
        .holdings-pct {
            font-variant-numeric: tabular-nums;
            min-width: 44px;
            text-align: right;
            font-size: 0.82rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_top1_cards(df: pd.DataFrame) -> None:
    """대시보드 공통 상단 카드: 4개 자산군별 1위 ETF를 4열 카드로 표시합니다."""
    st.markdown("#### 자산군별 1위 ETF")
    cols = st.columns(4)

    for idx, group in enumerate(ASSET_GROUPS):
        grp_df = df[df["그룹"] == group].dropna(subset=["종합점수"]).sort_values("종합순위")
        label = GROUP_LABELS[group]
        with cols[idx]:
            if grp_df.empty:
                st.info(f"{label} 데이터 없음")
                continue
            top1 = grp_df.iloc[0]
            name = top1.get("한글종목약명") or top1.get("한글종목명") or "-"
            code = top1.get("단축코드", "-")
            score = top1.get("종합점수", np.nan)
            ret12 = top1.get("수익률_12개월", np.nan)
            mcap = top1.get("시가총액", np.nan)
            ret_str = f"{ret12:+.1f}%" if pd.notna(ret12) else "-"
            mcap_str = f"{mcap:,.0f}억" if pd.notna(mcap) else "-"

            st.markdown(
                f"""
                <div class="top1-card card-{idx + 1}">
                    <div class="top1-badge">{label} 1위 · 총 {len(grp_df)}종목</div>
                    <div class="top1-name" title="{name}">{name}</div>
                    <div class="top1-code">종목코드 {code}</div>
                    <div class="top1-score">{score:.2f}점</div>
                    <div class="top1-sub">12M 수익률 {ret_str} · 시총 {mcap_str}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def build_radar_chart(row: pd.Series, line_color: str, fill_color: str) -> go.Figure:
    """단일 ETF의 5개 평가영역 점수(0~100) 레이다 차트를 생성합니다."""
    labels = [label for _, label in RADAR_CATEGORIES]
    values = [float(row[col]) if pd.notna(row.get(col)) else 0.0 for col, _ in RADAR_CATEGORIES]

    # 다각형을 닫기 위해 첫 번째 요소를 끝에 추가
    labels_closed = labels + [labels[0]]
    values_closed = values + [values[0]]

    fig = go.Figure(
        data=go.Scatterpolar(
            r=values_closed,
            theta=labels_closed,
            fill="toself",
            fillcolor=fill_color,
            line=dict(color=line_color, width=2.5),
            marker=dict(size=6, color=line_color),
            hovertemplate="%{theta}: <b>%{r:.1f}점</b><extra></extra>",
        )
    )
    fig.update_layout(
        polar=dict(
            radialaxis=dict(
                visible=True,
                range=[0, 100],
                tickvals=[20, 40, 60, 80, 100],
                tickfont=dict(size=10),
                gridcolor="rgba(148, 163, 184, 0.35)",
                linecolor="rgba(148, 163, 184, 0.35)",
            ),
            angularaxis=dict(
                tickfont=dict(size=12),
                gridcolor="rgba(148, 163, 184, 0.35)",
                linecolor="rgba(148, 163, 184, 0.45)",
            ),
            bgcolor="rgba(0, 0, 0, 0)",
        ),
        paper_bgcolor="rgba(0, 0, 0, 0)",
        showlegend=False,
        height=290,
        margin=dict(l=45, r=45, t=28, b=28),
    )
    return fig


def build_price_chart(price_df: pd.DataFrame, line_color: str, fill_color: str) -> go.Figure:
    """단일 ETF의 최근 1년 주가(종가) 추이 차트를 생성합니다."""
    fig = go.Figure()
    if not price_df.empty:
        fig.add_trace(
            go.Scatter(
                x=price_df.index,
                y=price_df["Close"],
                mode="lines",
                line=dict(color=line_color, width=2),
                fill="tozeroy",
                fillcolor=fill_color,
                hovertemplate="%{x|%Y-%m-%d}<br>종가: <b>%{y:,.0f}원</b><extra></extra>",
            )
        )
    fig.update_layout(
        height=250,
        margin=dict(l=12, r=12, t=14, b=12),
        xaxis=dict(
            showgrid=False,
            tickformat="%y.%m",
            tickfont=dict(size=11),
            linecolor="rgba(148, 163, 184, 0.35)",
        ),
        yaxis=dict(
            showgrid=True,
            gridcolor="rgba(148, 163, 184, 0.22)",
            tickformat=",",
            tickfont=dict(size=11),
        ),
        plot_bgcolor="rgba(0, 0, 0, 0)",
        paper_bgcolor="rgba(0, 0, 0, 0)",
        showlegend=False,
    )
    return fig


def render_holdings_table(holdings_df: pd.DataFrame, bar_color: str) -> None:
    """보유종목 TOP 10 표를 네이버증권 종목 아웃링크와 함께 렌더링합니다."""
    max_weight = float(max(holdings_df["구성비중(%)"].max(), 10.0))
    row_html_list: list[str] = []

    for rank, rec in holdings_df.iterrows():
        name_escaped = html.escape(str(rec["종목명"]))
        url = str(rec.get("링크") or "").strip()
        weight = float(rec["구성비중(%)"])
        bar_pct = min(max((weight / max_weight) * 100.0, 2.0), 100.0)

        if url:
            name_cell = (
                f'<a class="holdings-link" href="{html.escape(url, quote=True)}" '
                f'target="_blank" rel="noopener noreferrer" title="네이버 증권에서 보기">{name_escaped}</a>'
            )
        else:
            name_cell = name_escaped

        row_html_list.append(
            f"<tr>"
            f'<td class="holdings-rank">{rank}</td>'
            f"<td>{name_cell}</td>"
            f'<td class="holdings-bar-cell">'
            f'<div class="holdings-bar-wrap">'
            f'<div class="holdings-bar-bg"><div class="holdings-bar-fill" '
            f'style="width:{bar_pct:.1f}%;background:{bar_color};"></div></div>'
            f'<span class="holdings-pct">{weight:.2f}%</span>'
            f"</div></td></tr>"
        )

    table_html = (
        '<div class="holdings-wrap">'
        '<table class="holdings-table">'
        '<thead><tr><th class="holdings-rank">순위</th><th>종목명</th><th>구성비중(%)</th></tr></thead>'
        f"<tbody>{''.join(row_html_list)}</tbody>"
        "</table></div>"
    )
    st.markdown(table_html, unsafe_allow_html=True)


def format_fundamental_table(row: pd.Series) -> pd.DataFrame:
    """단일 ETF의 멀티팩터 기초 데이터를 보기 좋은 2열 표로 변환합니다."""
    records = []
    for col, unit, fmt in FUNDAMENTAL_METRICS:
        val = row.get(col, np.nan)
        if pd.isna(val):
            display = "-"
        else:
            formatted = fmt.format(float(val))
            display = formatted if formatted.endswith(unit) or not unit else f"{formatted} {unit}"
        records.append({"지표": col, "값": display})
    return pd.DataFrame(records)


# ==============================================================================
# 탭 1: <ETF 랭킹 순위표>
# ==============================================================================
def render_ranking_tab(df: pd.DataFrame, selected_label: str) -> None:
    """<ETF 랭킹 순위표> 탭을 렌더링합니다."""
    col_grp, col_search = st.columns([2, 1.5])
    with col_grp:
        selected_group = st.radio(
            "자산군 그룹 선택",
            options=list(ASSET_GROUPS),
            horizontal=True,
            key="ranking_group",
        )
    with col_search:
        keyword = st.text_input(
            "종목명 / 단축코드 검색",
            placeholder="예: 미국배당, 360750, 머니마켓",
            key="ranking_search",
        ).strip()

    grp_df = df[df["그룹"] == selected_group].copy()
    available_cols = [c for c in RANKING_COLUMNS if c in grp_df.columns]
    view_df = grp_df[available_cols].copy()

    # 키워드 검색 필터
    if keyword:
        mask = (
            view_df["한글종목명"].astype(str).str.contains(keyword, case=False, na=False)
            | view_df["단축코드"].astype(str).str.contains(keyword, case=False, na=False)
        )
        view_df = view_df[mask]

    # 동적 컬럼별 범위 필터 + 정렬 기능
    numeric_filter_cols = [c for c in available_cols if c not in ("한글종목명", "단축코드")]
    with st.expander("컬럼별 상세 필터 & 정렬 설정", expanded=False):
        f_col1, f_col2, f_col3 = st.columns([2, 1.2, 1])
        with f_col1:
            filter_targets = st.multiselect(
                "필터링할 컬럼 선택 (다중 선택 가능)",
                options=numeric_filter_cols,
                default=[],
                key="ranking_filter_cols",
                help="선택한 각 컬럼마다 최소~최대 범위 슬라이더가 생성됩니다.",
            )
        with f_col2:
            sort_col = st.selectbox(
                "기본 정렬 기준 컬럼",
                options=available_cols,
                index=0,
                key="ranking_sort_col",
            )
        with f_col3:
            sort_order = st.radio(
                "정렬 방향",
                options=("오름차순", "내림차순"),
                horizontal=True,
                index=0 if sort_col == "종합순위" else 1,
                key="ranking_sort_order",
            )

        # 선택한 각 컬럼별 범위 슬라이더 동적 생성
        if filter_targets:
            slider_cols = st.columns(min(3, len(filter_targets)))
            for i, col in enumerate(filter_targets):
                series = view_df[col].dropna()
                if series.empty:
                    continue
                min_v, max_v = float(series.min()), float(series.max())
                with slider_cols[i % len(slider_cols)]:
                    if min_v < max_v:
                        lo, hi = st.slider(
                            f"{col} 범위",
                            min_value=min_v,
                            max_value=max_v,
                            value=(min_v, max_v),
                            key=f"slider_{selected_group}_{col}",
                        )
                        view_df = view_df[view_df[col].between(lo, hi)]
                    else:
                        st.caption(f"{col}: 단일값 ({min_v})")

    # 정렬 적용
    ascending = sort_order == "오름차순"
    view_df = view_df.sort_values(by=sort_col, ascending=ascending, na_position="last").reset_index(drop=True)

    # 상단 요약 및 다운로드 버튼
    info_col, dl_col = st.columns([3, 1])
    with info_col:
        st.caption(
            f"**{GROUP_LABELS[selected_group]}** 총 {len(grp_df)}종목 중 **{len(view_df)}종목** 표시 중 "
            f"(표 헤더 클릭으로도 모든 컬럼 즉시 정렬 가능 · 가로/세로 스크롤 지원)"
        )
    with dl_col:
        csv_bytes = view_df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")
        st.download_button(
            label="필터 결과 CSV 다운로드",
            data=csv_bytes,
            file_name=f"etf_ranking_{selected_group}_{selected_label.replace(' ', '_')}.csv",
            mime="text/csv",
            width="stretch",
        )

    # 화면 표시용 DataFrame 구성: 한글종목명에 네이버증권 종목 페이지 아웃링크 부여
    # (CSV 다운로드는 원본 view_df를 사용하여 순수 종목명 텍스트 유지)
    display_df = view_df.copy()
    if {"한글종목명", "단축코드"}.issubset(display_df.columns):
        display_df["한글종목명"] = [
            f"https://stock.naver.com/domestic/stock/{quote(str(code).strip(), safe='')}/price"
            f"#name={str(name).replace('#', '')}"
            for code, name in zip(display_df["단축코드"], display_df["한글종목명"])
        ]

    # 컬럼별 표시 포맷 설정
    column_config = {
        "종합순위": st.column_config.NumberColumn("종합순위", format="%d위", width="small"),
        "한글종목명": st.column_config.LinkColumn(
            "한글종목명",
            display_text=r"#name=(.*)$",
            help="클릭하면 네이버증권 ETF 시세 페이지로 이동합니다.",
            width="large",
        ),
        "단축코드": st.column_config.TextColumn("단축코드", width="small"),
        "종합점수": st.column_config.ProgressColumn(
            "종합점수", format="%.2f", min_value=0, max_value=100, width="medium"
        ),
        "종합순위퍼센트": st.column_config.NumberColumn("순위%", format="%.1f%%", width="small"),
        "점수_수익성": st.column_config.NumberColumn("수익성", format="%.1f"),
        "점수_안정성": st.column_config.NumberColumn("안정성", format="%.1f"),
        "점수_효율성": st.column_config.NumberColumn("효율성", format="%.1f"),
        "점수_유동성": st.column_config.NumberColumn("유동성", format="%.1f"),
        "점수_분산도": st.column_config.NumberColumn("분산도", format="%.1f"),
        "종가": st.column_config.NumberColumn("종가(원)", format="%d"),
        "거래량": st.column_config.NumberColumn("거래량", format="%d"),
        "시가총액": st.column_config.NumberColumn("시가총액(억)", format="%.1f"),
        "수익률_1개월": st.column_config.NumberColumn("1M(%)", format="%.2f%%"),
        "수익률_3개월": st.column_config.NumberColumn("3M(%)", format="%.2f%%"),
        "수익률_6개월": st.column_config.NumberColumn("6M(%)", format="%.2f%%"),
        "수익률_12개월": st.column_config.NumberColumn("12M(%)", format="%.2f%%"),
        "변동성": st.column_config.NumberColumn("변동성(%)", format="%.2f%%"),
        "MDD": st.column_config.NumberColumn("MDD(%)", format="%.2f%%"),
        "샤프지수": st.column_config.NumberColumn("수정샤프", format="%.3f"),
        "총보수": st.column_config.NumberColumn("총보수(%)", format="%.4f%%"),
        "추적오차": st.column_config.NumberColumn("추적오차(%)", format="%.2f%%"),
        "괴리율": st.column_config.NumberColumn("괴리율(%)", format="%.2f%%"),
        "상위3종목비중": st.column_config.NumberColumn("상위3(%)", format="%.2f%%"),
        "상위10종목비중": st.column_config.NumberColumn("상위10(%)", format="%.2f%%"),
        "편입종목수": st.column_config.NumberColumn("종목수", format="%d"),
    }

    st.dataframe(
        display_df,
        width="stretch",
        height=620,
        hide_index=True,
        column_config=column_config,
    )


# ==============================================================================
# 탭 2: <ETF 비교 분석> (1×3 배열)
# ==============================================================================
def render_compare_tab(df: pd.DataFrame) -> None:
    """<ETF 비교 분석> 탭을 1×3 열 구조로 렌더링합니다."""
    selected_group = st.radio(
        "비교 대상 자산군 그룹 선택",
        options=list(ASSET_GROUPS),
        horizontal=True,
        key="compare_group",
    )

    grp_df = (
        df[df["그룹"] == selected_group]
        .dropna(subset=["종합점수"])
        .sort_values("종합순위")
        .reset_index(drop=True)
    )
    if grp_df.empty:
        st.warning("선택한 그룹에 비교 가능한 ETF 데이터가 없습니다.")
        return

    # 종목 선택 드롭다운 옵션 및 검색용 인덱스 생성 (예: "1위 | [458730] TIGER 미국배당다우존스")
    options: list[str] = []
    option_to_code: dict[str, str] = {}
    option_search_text: dict[str, str] = {}
    for _, row in grp_df.iterrows():
        rank_str = f"{int(row['종합순위'])}위" if pd.notna(row.get("종합순위")) else "-"
        short_name = row.get("한글종목약명") or row.get("한글종목명") or ""
        full_name = row.get("한글종목명") or ""
        issuer = row.get("운용사") or ""
        label = f"{rank_str} | [{row['단축코드']}] {short_name}"
        options.append(label)
        option_to_code[label] = row["단축코드"]
        option_search_text[label] = f"{row['단축코드']} {short_name} {full_name} {issuer}".lower()

    # 3개 종목 선택 필터 (각 슬롯별 종목명/코드 검색 + 드롭다운 연동, 기본값: 1위/2위/3위)
    st.markdown("##### 비교할 ETF 3개 선택 (검색 + 드롭다운)")
    sel_cols = st.columns(3)
    selected_codes: list[str] = []
    for i in range(3):
        with sel_cols[i]:
            query = st.text_input(
                f"ETF {i + 1} 검색 (종목명 · 코드 · 운용사)",
                placeholder="예: 배당, 반도체, 360750",
                key=f"compare_search_{selected_group}_{i}",
            ).strip()

            if query:
                tokens = query.lower().split()
                filtered_options = [
                    opt for opt in options if all(tok in option_search_text[opt] for tok in tokens)
                ]
                if not filtered_options:
                    st.caption("일치하는 종목이 없어 전체 목록을 표시합니다.")
                    filtered_options = options
                    default_idx = min(i, len(filtered_options) - 1)
                    select_label = f"ETF {i + 1} 선택 (전체 {len(filtered_options)}개)"
                else:
                    default_idx = 0
                    select_label = f"ETF {i + 1} 선택 (검색 {len(filtered_options)}건)"
            else:
                filtered_options = options
                default_idx = min(i, len(filtered_options) - 1)
                select_label = f"ETF {i + 1} 선택 (전체 {len(filtered_options)}개)"

            chosen = st.selectbox(
                select_label,
                options=filtered_options,
                index=default_idx,
                key=f"compare_select_{selected_group}_{i}_{query}",
            )
            selected_codes.append(option_to_code[chosen])

    st.divider()

    # 1×3 배열로 3개 종목 나란히 비교 렌더링
    card_cols = st.columns(3)
    for i, code in enumerate(selected_codes):
        row = grp_df[grp_df["단축코드"] == code].iloc[0]
        line_color, fill_color = COMPARE_COLORS[i]
        short_name = row.get("한글종목약명") or row.get("한글종목명") or code

        with card_cols[i]:
            # 1) 헤더 및 종합순위 / 종합점수 / 종합순위퍼센트
            st.markdown(
                f"""
                <div class="compare-header" style="border-left: 5px solid {line_color};">
                    <div class="compare-title">{short_name}</div>
                    <div class="compare-code">[{code}] {row.get('운용사', '')}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            m1, m2, m3 = st.columns(3)
            rank_val = f"{int(row['종합순위'])}위" if pd.notna(row.get("종합순위")) else "-"
            score_val = f"{row['종합점수']:.2f}" if pd.notna(row.get("종합점수")) else "-"
            pct_val = f"{row['종합순위퍼센트']:.1f}%" if pd.notna(row.get("종합순위퍼센트")) else "-"
            m1.metric("종합순위", rank_val)
            m2.metric("종합점수", score_val)
            m3.metric("순위퍼센트", pct_val)

            # 2) 5개 평가영역 점수 레이다 차트
            st.markdown("**멀티팩터 점수 레이다 차트**")
            radar_fig = build_radar_chart(row, line_color=line_color, fill_color=fill_color)
            st.plotly_chart(radar_fig, width="stretch", key=f"radar_{i}_{code}")

            # 3) 1년 주가 차트 (FinanceDataReader)
            st.markdown("**최근 1년 주가 추이 (FDR)**")
            with st.spinner("1년 시세 조회 중..."):
                price_df = fetch_1y_price_fdr(code)
            if not price_df.empty:
                price_fig = build_price_chart(price_df, line_color=line_color, fill_color=fill_color)
                st.plotly_chart(price_fig, width="stretch", key=f"price_{i}_{code}")
            else:
                st.warning("1년 시세 데이터를 불러오지 못했습니다.")

            # 4) 멀티팩터 기초 데이터 테이블
            st.markdown("**멀티팩터 기초 데이터**")
            fund_df = format_fundamental_table(row)
            st.dataframe(
                fund_df,
                width="stretch",
                height=360,
                hide_index=True,
            )

            # 5) 보유종목 TOP 10 (네이버 증권 크롤링 + 종목 페이지 아웃링크)
            st.markdown("**보유종목 TOP 10 (네이버 증권)**")
            with st.spinner("보유종목 조회 중..."):
                holdings_df = fetch_top10_holdings_naver(code)
            if not holdings_df.empty:
                render_holdings_table(holdings_df, bar_color=line_color)
            else:
                st.info("네이버 증권에서 구성종목 정보를 제공하지 않는 ETF입니다.")


# ==============================================================================
# 메인 앱 엔트리포인트
# ==============================================================================
def main() -> None:
    st.set_page_config(
        page_title="국내상장 ETF 멀티팩터 대시보드",
        page_icon="📊",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_custom_css()

    # output 폴더 스코어 CSV 파일 자동 탐색
    score_files = discover_score_files(OUTPUT_DIR)
    if not score_files:
        st.error(
            f"`{OUTPUT_DIR}` 폴더에서 멀티팩터 스코어 CSV 파일(`etf_score_<모델>_<YYYYMMDD>.csv`)을 찾지 못했습니다.\n\n"
            "먼저 `python run_batch.py --model all`을 실행하여 결과 CSV를 생성해주세요."
        )
        st.stop()

    # 사이드바 공통 필터: CSV 파일 선택
    with st.sidebar:
        st.title("ETF 멀티팩터 설정")
        selected_label = st.selectbox(
            "스코어 파일 선택 (모델 / 기준일)",
            options=list(score_files.keys()),
            index=0,
            help="output 폴더에 저장된 모델별·일자별 CSV 파일을 선택합니다.",
        )
        selected_path = score_files[selected_label]
        st.caption(f"파일: `{selected_path.relative_to(OUTPUT_DIR.parent)}`")
        st.divider()
        st.markdown(
            """
            **평가영역 (총 15개 지표)**
            - 수익성: 1/3/6/12개월 수익률
            - 안정성: 변동성, MDD, 수정 샤프지수
            - 효율성: 총보수, 추적오차, 괴리율
            - 유동성: 1M 일평균 거래대금, 시가총액
            - 분산도: 상위 3/10 비중, 편입종목수
            """
        )

    df = load_score_csv(str(selected_path))

    # 대시보드 헤더
    st.title(f"국내상장 ETF 멀티팩터 대시보드 — {selected_label}")
    st.caption(f"총 평가 대상: **{len(df):,}개 ETF** (국내주식 · 해외주식 · 국내채권 · 해외채권)")

    # 대시보드 공통 상단 카드 (4개 자산군별 1위 ETF)
    render_top1_cards(df)
    st.markdown("")

    # 메인 2개 탭 구성
    tab1, tab2 = st.tabs(["ETF 랭킹 순위표", "ETF 비교 분석"])
    with tab1:
        render_ranking_tab(df, selected_label)
    with tab2:
        render_compare_tab(df)


if __name__ == "__main__":
    main()
