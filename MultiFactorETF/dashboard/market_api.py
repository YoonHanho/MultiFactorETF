"""
ETF 비교 분석(Tab 6)용 실시간 1년 시세 및 네이버증권 보유종목 TOP 10 조회 모듈.

- requests.Session 커넥션 풀 재사용 및 타임아웃 3.5초 단축
- ThreadPoolExecutor(max_workers=6) 병렬 조회 헬퍼(fetch_compare_market_data) 제공
- OrderedDict(최대 256엔트리 LRU) + threading.Lock 스레드 안전 캐시
- 비어 있지 않은 정상 응답만 3600초 캐싱, 빈/실패 응답은 캐싱하지 않고 logger.warning 기록
"""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import StringIO
import logging
import re
import threading
import time
from typing import Any, Sequence
from urllib.parse import quote

import pandas as pd
import requests

logger = logging.getLogger(__name__)

NAVER_COMPONENT_API = "https://stock.naver.com/api/domestic/detail/{code}/ETFComponent"
NAVER_FCHART_API = (
    "https://fchart.stock.naver.com/sise.nhn?timeframe=day&count=300&requestType=0&symbol={code}"
)
_FCHART_RE = re.compile(r'<item data="(.*?)" />')

_CACHE_TTL_SEC = 3600
_CACHE_MAX_SIZE = 256
_DEFAULT_TIMEOUT = 3.5

_CACHE_LOCK = threading.Lock()
_PRICE_CACHE: OrderedDict[str, tuple[float, pd.DataFrame]] = OrderedDict()
_HOLDINGS_CACHE: OrderedDict[str, tuple[float, pd.DataFrame]] = OrderedDict()

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Mozilla/5.0"})


def clear_market_api_cache() -> None:
    """실시간 시세/보유종목 인메모리 LRU 캐시를 비웁니다."""
    with _CACHE_LOCK:
        _PRICE_CACHE.clear()
        _HOLDINGS_CACHE.clear()


def _cache_get(
    cache: OrderedDict[str, tuple[float, pd.DataFrame]],
    key: str,
) -> pd.DataFrame | None:
    now = time.time()
    with _CACHE_LOCK:
        entry = cache.get(key)
        if entry is None:
            return None
        ts, df = entry
        if (now - ts) >= _CACHE_TTL_SEC:
            cache.pop(key, None)
            return None
        cache.move_to_end(key)
        return df.copy()


def _cache_set(
    cache: OrderedDict[str, tuple[float, pd.DataFrame]],
    key: str,
    df: pd.DataFrame,
) -> None:
    """비어 있지 않은 정상 DataFrame만 LRU 상한(_CACHE_MAX_SIZE) 내에서 3600초 캐싱합니다."""
    if df.empty:
        return
    now = time.time()
    with _CACHE_LOCK:
        cache[key] = (now, df.copy())
        cache.move_to_end(key)
        while len(cache) > _CACHE_MAX_SIZE:
            cache.popitem(last=False)


def fetch_1y_price(code: str, timeout: float = _DEFAULT_TIMEOUT) -> pd.DataFrame:
    """단일 ETF의 최근 1년치 일별 시세(Close, Volume)를 네이버 차트 API에서 조회합니다."""
    code = str(code).strip()
    if not code:
        return pd.DataFrame(columns=["Close", "Volume"])

    cached = _cache_get(_PRICE_CACHE, code)
    if cached is not None:
        return cached

    end_dt = datetime.today()
    start_dt = end_dt - timedelta(days=365)
    start_str = start_dt.strftime("%Y-%m-%d")
    end_str = end_dt.strftime("%Y-%m-%d")

    result = pd.DataFrame(columns=["Close", "Volume"])
    try:
        resp = _SESSION.get(
            NAVER_FCHART_API.format(code=quote(code, safe="")),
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
        else:
            logger.warning("네이버 1년 시세 응답 비정상 (%s): HTTP %s", code, resp.status_code)
    except Exception as exc:
        logger.warning("네이버 1년 시세 조회 실패 (%s): %s", code, exc)

    if not result.empty:
        _cache_set(_PRICE_CACHE, code, result)
    else:
        logger.warning("네이버 1년 시세 빈 응답 (%s) — 캐싱하지 않습니다.", code)

    return result.copy()


def fetch_top10_holdings(code: str, timeout: float = _DEFAULT_TIMEOUT) -> pd.DataFrame:
    """네이버 증권 ETF 구성종목 API에서 보유종목 TOP 10(종목명, 구성비중(%), 링크)을 조회합니다."""
    code = str(code).strip()
    empty_cols = ["종목명", "구성비중(%)", "링크"]
    if not code:
        return pd.DataFrame(columns=empty_cols)

    cached = _cache_get(_HOLDINGS_CACHE, code)
    if cached is not None:
        return cached

    result = pd.DataFrame(columns=empty_cols)
    try:
        resp = _SESSION.get(
            NAVER_COMPONENT_API.format(code=quote(code, safe="")),
            headers={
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
        else:
            logger.warning("네이버 보유종목 응답 비정상 (%s): HTTP %s", code, resp.status_code)
    except Exception as exc:
        logger.warning("네이버 보유종목 조회 실패 (%s): %s", code, exc)

    if not result.empty:
        _cache_set(_HOLDINGS_CACHE, code, result)
    else:
        logger.warning("네이버 보유종목 빈 응답 (%s) — 캐싱하지 않습니다.", code)

    return result.copy()


def fetch_compare_market_data(
    codes: Sequence[str | None],
    timeout: float = _DEFAULT_TIMEOUT,
) -> dict[str, tuple[pd.DataFrame, pd.DataFrame]]:
    """
    최대 3개 ETF의 1년 시세 및 보유종목 TOP 10 (총 6건)을 ThreadPoolExecutor(max_workers=6)로 병렬 조회합니다.
    """
    unique_codes = list(dict.fromkeys(str(c).strip() for c in codes if c and str(c).strip()))
    if not unique_codes:
        return {}

    prices: dict[str, pd.DataFrame] = {}
    holdings: dict[str, pd.DataFrame] = {}

    with ThreadPoolExecutor(max_workers=6) as executor:
        price_futs = {c: executor.submit(fetch_1y_price, c, timeout) for c in unique_codes}
        holding_futs = {c: executor.submit(fetch_top10_holdings, c, timeout) for c in unique_codes}

        for c in unique_codes:
            try:
                prices[c] = price_futs[c].result()
            except Exception as exc:
                logger.warning("병렬 시세 조회 오류 (%s): %s", c, exc)
                prices[c] = pd.DataFrame(columns=["Close", "Volume"])
            try:
                holdings[c] = holding_futs[c].result()
            except Exception as exc:
                logger.warning("병렬 보유종목 조회 오류 (%s): %s", c, exc)
                holdings[c] = pd.DataFrame(columns=["종목명", "구성비중(%)", "링크"])

    return {c: (prices[c], holdings[c]) for c in unique_codes}
