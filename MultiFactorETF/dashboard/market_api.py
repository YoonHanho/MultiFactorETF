"""
ETF 비교 분석(Tab 6)용 실시간 1년 시세 및 네이버증권 보유종목 TOP 10 조회 모듈.

Colab / Jupyter / 로컬 Python 어디서나 추가 설정 없이 동작하도록
표준 requests 기반 네이버 증권 API와 인메모리 TTL 캐시를 사용합니다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from io import StringIO
import re
import time
from typing import Any
from urllib.parse import quote

import pandas as pd
import requests

NAVER_COMPONENT_API = "https://stock.naver.com/api/domestic/detail/{code}/ETFComponent"
NAVER_FCHART_API = (
    "https://fchart.stock.naver.com/sise.nhn?timeframe=day&count=300&requestType=0&symbol={code}"
)
_FCHART_RE = re.compile(r'<item data="(.*?)" />')

_CACHE_TTL_SEC = 3600
_PRICE_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}
_HOLDINGS_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}


def fetch_1y_price(code: str, timeout: float = 8.0) -> pd.DataFrame:
    """단일 ETF의 최근 1년치 일별 시세(Close, Volume)를 네이버 차트 API에서 조회합니다."""
    code = str(code).strip()
    now = time.time()
    cached = _PRICE_CACHE.get(code)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1].copy()

    end_dt = datetime.today()
    start_dt = end_dt - timedelta(days=365)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")

    result = pd.DataFrame(columns=["Close", "Volume"])
    try:
        resp = requests.get(
            NAVER_FCHART_API.format(code=quote(code, safe="")),
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=timeout,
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
                raw["Close"] = pd.to_numeric(raw["Close"], errors="coerce")
                raw["Volume"] = pd.to_numeric(raw["Volume"], errors="coerce")
                raw = raw.dropna(subset=["Date", "Close"]).set_index("Date").sort_index()
                result = raw.loc[start_str:end_str, ["Close", "Volume"]].copy()
    except Exception:
        pass

    _PRICE_CACHE[code] = (now, result)
    return result.copy()


def fetch_top10_holdings(code: str, timeout: float = 8.0) -> pd.DataFrame:
    """네이버 증권 ETF 구성종목 API에서 보유종목 TOP 10(종목명, 구성비중(%), 링크)을 조회합니다."""
    code = str(code).strip()
    now = time.time()
    cached = _HOLDINGS_CACHE.get(code)
    if cached is not None and (now - cached[0]) < _CACHE_TTL_SEC:
        return cached[1].copy()

    empty_cols = ["종목명", "구성비중(%)", "링크"]
    result = pd.DataFrame(columns=empty_cols)
    try:
        resp = requests.get(
            NAVER_COMPONENT_API.format(code=quote(code, safe="")),
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": f"https://stock.naver.com/domestic/stock/{quote(code, safe='')}/info/analysis",
            },
            timeout=timeout,
        )
        if resp.status_code == 200:
            payload: Any = resp.json()
            if isinstance(payload, list) and payload:
                rows = []
                for comp in payload:
                    if not isinstance(comp, dict):
                        continue
                    name = str(comp.get("componentName", "")).strip()
                    try:
                        weight = float(str(comp.get("weight")).replace(",", "").strip())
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

                if rows:
                    df = (
                        pd.DataFrame(rows)
                        .sort_values("구성비중(%)", ascending=False)
                        .head(10)
                        .reset_index(drop=True)
                    )
                    df.index = df.index + 1
                    result = df
    except Exception:
        pass

    _HOLDINGS_CACHE[code] = (now, result)
    return result.copy()
