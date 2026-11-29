"""
국내상장 ETF(KRX) 데이터 수집 Provider 구현 모듈.

1. KRX 전종목 기본정보 CSV 다운로드 및 선별 규칙 적용
2. FinanceDataReader를 이용한 최근 1년치 일별 시세 병렬 수집
3. 네이버 증권 JSON API(ETFBase, ETFComponent)를 이용한 효율성·분산도 지표 고속 병렬 수집
   - HTML 파싱 대신 네이버 증권 공식 웹 프론트엔드가 사용하는 경량 JSON API를 직접 호출하여
     수집 속도와 파싱 안정성을 극대화했습니다.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from io import StringIO
import logging
import re
import threading
import time
from typing import Any

import FinanceDataReader as fdr
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from tqdm import tqdm
from urllib3.util.retry import Retry

from ..config import DEFAULT_KRX_LISTING_URL
from .base import BaseMarketProvider, FundamentalRecord

logger = logging.getLogger(__name__)

# 네이버 증권 국내 ETF JSON API 및 일별 시세 API 엔드포인트
NAVER_ETF_BASE_API = "https://stock.naver.com/api/domestic/detail/{code}/ETFBase"
NAVER_ETF_COMPONENT_API = "https://stock.naver.com/api/domestic/detail/{code}/ETFComponent"
NAVER_MOBILE_INTEGRATION_API = "https://m.stock.naver.com/api/stock/{code}/integration"
# FinanceDataReader의 NaverDailyReader와 동일한 공식 차트 엔드포인트
# (기본 fdr은 timeout 미지정 및 count=6000 고정이라 대량 배치 시 hang/지연 발생 -> count=320 + Keep-Alive + timeout 적용)
NAVER_FCHART_API = "https://fchart.stock.naver.com/sise.nhn?timeframe=day&count={count}&requestType=0&symbol={code}"
_FCHART_ITEM_RE = re.compile(r'<item data="(.*?)" />')


def _to_float(value: Any) -> float | None:
    """문자열/숫자 값을 안전하게 float로 변환합니다. 변환 불가 시 None 반환."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        if np.isnan(value):
            return None
        return float(value)
    text = str(value).strip().replace(",", "").replace("%", "")
    if not text or text in {"-", "N/A", "null", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


class KRXNaverProvider(BaseMarketProvider):
    """국내상장 ETF용 데이터 수집기 (KRX Listing + FinanceDataReader + Naver Finance API)."""

    def __init__(
        self,
        listing_source: str = DEFAULT_KRX_LISTING_URL,
        price_workers: int = 12,
        naver_workers: int = 16,
        request_timeout: int = 15,
        max_retries: int = 3,
        show_progress: bool = True,
    ) -> None:
        self.listing_source = listing_source
        self.price_workers = price_workers
        self.naver_workers = naver_workers
        self.request_timeout = request_timeout
        self.max_retries = max_retries
        self.show_progress = show_progress
        # 스레드별 독립적인 requests.Session 유지 (HTTP Keep-Alive 커넥션 재사용)
        self._thread_local = threading.local()

    def _get_session(self) -> requests.Session:
        """스레드별 재시도 정책이 적용된 HTTP 세션을 반환합니다."""
        session = getattr(self._thread_local, "session", None)
        if session is None:
            session = requests.Session()
            retry = Retry(
                total=self.max_retries,
                backoff_factor=0.4,
                status_forcelist=(429, 500, 502, 503, 504),
                allowed_methods=("GET",),
            )
            adapter = HTTPAdapter(
                max_retries=retry,
                pool_connections=self.naver_workers,
                pool_maxsize=self.naver_workers,
            )
            session.mount("https://", adapter)
            session.mount("http://", adapter)
            session.headers.update(
                {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/130.0.0.0 Safari/537.36"
                    ),
                    "Accept": "application/json, text/plain, */*",
                }
            )
            self._thread_local.session = session
        return session

    # ------------------------------------------------------------------
    # Step 1: ETF Listing 다운로드 및 선별
    # ------------------------------------------------------------------
    def fetch_listing(self, base_date: pd.Timestamp, min_listed_days: int = 180) -> pd.DataFrame:
        """
        KRX ETF 전종목 기본정보를 다운로드하고 분석 대상 선별 규칙을 적용합니다.

        선별 규칙:
        1) 기초자산분류 in ['주식', '채권']
        2) 기초시장분류 in ['국내', '해외']
        3) 추적배수 == '일반' (레버리지·인버스 제외)
        4) 기준일 대비 상장 경과일 >= min_listed_days (기본 180일)
        """
        logger.info("ETF Listing 로드 시작: %s", self.listing_source)
        dtype = {"표준코드": str, "단축코드": str}

        # KRX 파일은 cp949 인코딩인 경우가 많아 utf-8 실패 시 cp949로 자동 재시도
        try:
            df = pd.read_csv(self.listing_source, dtype=dtype, encoding="utf-8")
        except UnicodeDecodeError:
            df = pd.read_csv(self.listing_source, dtype=dtype, encoding="cp949")

        total_raw = len(df)

        # 문자열 앞뒤 공백 정리 및 종목코드 6자리 보존
        df["단축코드"] = df["단축코드"].astype(str).str.strip()
        df["상장일"] = pd.to_datetime(df["상장일"], errors="coerce")

        # 수치형 컬럼 정제 (상장좌수, 총보수)
        if "상장좌수" in df.columns:
            df["상장좌수"] = pd.to_numeric(
                df["상장좌수"].astype(str).str.replace(",", "", regex=False),
                errors="coerce",
            )
        if "총보수" in df.columns:
            df["KRX_총보수"] = pd.to_numeric(df["총보수"], errors="coerce")

        # 선별 규칙 적용
        df = df.query("기초자산분류 in ['주식', '채권']").copy()
        df = df.query("기초시장분류 in ['국내', '해외']").copy()
        df = df.query("추적배수 == '일반'").copy()  # 레버리지·인버스 제외

        # 상장 경과일 180일 미만 제외 (배치 기준일 base_date 기준)
        base_ts = pd.Timestamp(base_date).normalize()
        df["상장경과일"] = (base_ts - df["상장일"]).dt.days
        df = df[df["상장경과일"] >= min_listed_days].copy().reset_index(drop=True)

        # 4개 평가 그룹 컬럼 생성 (국내주식, 해외주식, 국내채권, 해외채권)
        df["그룹"] = df["기초시장분류"].astype(str).str.strip() + df["기초자산분류"].astype(str).str.strip()

        logger.info(
            "ETF Listing 선별 완료: 전체 %d종목 -> 분석 대상 %d종목 (그룹별: %s)",
            total_raw,
            len(df),
            df["그룹"].value_counts().to_dict(),
        )
        return df

    # ------------------------------------------------------------------
    # Step 2: FinanceDataReader 기반 최근 1년치 시세 병렬 추출
    # ------------------------------------------------------------------
    def _fetch_single_price(
        self,
        code: str,
        start_str: str,
        end_str: str,
        count: int = 320,
    ) -> tuple[str, pd.DataFrame | None]:
        """
        단일 종목의 최근 1년치 일별 시세를 고속 수집합니다.

        - FinanceDataReader(NaverDailyReader)와 동일한 네이버 차트 엔드포인트를
          스레드별 Keep-Alive 세션 + 명시적 timeout + 필요한 거래일수(count=320)로 직접 호출하여
          무한 대기(hang)를 원천 차단하고 860종목 수집 속도를 대폭 단축합니다.
        - 실패 시 FinanceDataReader(NAVER:{code})로 자동 Fallback합니다.
        """
        session = self._get_session()
        url = NAVER_FCHART_API.format(count=count, code=code)

        for attempt in range(1, self.max_retries + 1):
            try:
                resp = session.get(url, timeout=self.request_timeout)
                if resp.status_code == 200 and resp.text:
                    items = _FCHART_ITEM_RE.findall(resp.text)
                    if items:
                        df = pd.read_csv(
                            StringIO("\n".join(items)),
                            sep="|",
                            header=None,
                            names=["Date", "Open", "High", "Low", "Close", "Volume"],
                            dtype={"Date": str},
                        )
                        df["Date"] = pd.to_datetime(df["Date"], format="%Y%m%d", errors="coerce")
                        df = df.dropna(subset=["Date", "Close"]).set_index("Date").sort_index()
                        sliced = df.loc[start_str:end_str, ["Close", "Volume"]]
                        if not sliced.empty:
                            return code, sliced
                return code, None
            except Exception as exc:
                if attempt == self.max_retries:
                    # 최종 재시도 실패 시 FinanceDataReader로 Fallback 시도
                    try:
                        data = fdr.DataReader(f"NAVER:{code}", start_str, end_str)
                        if data is not None and not data.empty and "Close" in data.columns:
                            cols = [c for c in ("Close", "Volume") if c in data.columns]
                            cleaned = data[cols].dropna(subset=["Close"]).sort_index()
                            if not cleaned.empty:
                                return code, cleaned
                    except Exception:
                        pass
                    logger.debug("시세 조회 실패 [%s]: %s", code, exc)
                else:
                    time.sleep(0.2 * attempt)
        return code, None

    def fetch_price_history(
        self,
        tickers: list[str],
        start_date: pd.Timestamp,
        end_date: pd.Timestamp,
    ) -> dict[str, pd.DataFrame]:
        """분석 대상 전 종목의 최근 1년치 일별 시세를 멀티스레드로 병렬 수집합니다."""
        start_str = pd.Timestamp(start_date).strftime("%Y-%m-%d")
        end_str = pd.Timestamp(end_date).strftime("%Y-%m-%d")
        # 조회 기간에 맞춰 필요한 거래일수 계산 (최소 320거래일 확보)
        req_days = max(320, int((pd.Timestamp(end_date) - pd.Timestamp(start_date)).days * 0.85))
        logger.info(
            "시세 데이터 병렬 수집 시작: %d종목 (%s ~ %s, workers=%d)",
            len(tickers),
            start_str,
            end_str,
            self.price_workers,
        )

        price_map: dict[str, pd.DataFrame] = {}
        failed_count = 0
        total = len(tickers)

        with ThreadPoolExecutor(max_workers=self.price_workers) as executor:
            futures = {
                executor.submit(self._fetch_single_price, code, start_str, end_str, req_days): code
                for code in tickers
            }
            iterator = as_completed(futures)
            if self.show_progress:
                iterator = tqdm(iterator, total=total, desc="시세 수집 (Naver/FDR)", unit="종목")

            for done_idx, future in enumerate(iterator, start=1):
                code, df_price = future.result()
                if df_price is not None:
                    price_map[code] = df_price
                else:
                    failed_count += 1
                if not self.show_progress and (done_idx % 200 == 0 or done_idx == total):
                    logger.info("시세 수집 진행: %d/%d (성공 %d, 실패 %d)", done_idx, total, len(price_map), failed_count)

        logger.info("시세 수집 완료: 성공 %d종목, 실패 %d종목", len(price_map), failed_count)
        return price_map

    # ------------------------------------------------------------------
    # Step 3: 네이버 증권 종목정보 크롤링 (효율성 + 분산도)
    # ------------------------------------------------------------------
    def _fetch_single_fundamental(
        self,
        code: str,
        krx_total_fee: float | None = None,
    ) -> FundamentalRecord:
        """
        네이버 증권 JSON API에서 단일 ETF의 효율성 및 분산도 지표를 추출합니다.

        - 효율성 (ETFBase API):
          * fundPay -> 총보수 (%) [누락 시 KRX 기본정보의 총보수로 보완]
          * disparateRatio -> 추적오차 (%)
          * deviationSign + deviationRate -> 괴리율 (%)
        - 분산도 (ETFComponent API):
          * 구성종목 weight 내림차순 정렬 후 상위 3종목 합, 상위 10종목 합 산출
        """
        session = self._get_session()
        referer = f"https://stock.naver.com/domestic/stock/{code}/info/summary"
        headers = {"Referer": referer}

        total_fee: float | None = None
        tracking_error: float | None = None
        deviation_rate: float | None = None
        top3_weight: float | None = None
        top10_weight: float | None = None
        component_count: int | None = None
        errors: list[str] = []

        # 3-1. 효율성 지표 수집 (ETFBase API)
        try:
            resp = session.get(
                NAVER_ETF_BASE_API.format(code=code),
                headers=headers,
                timeout=self.request_timeout,
            )
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, dict):
                    total_fee = _to_float(payload.get("fundPay"))
                    tracking_error = _to_float(payload.get("disparateRatio"))

                    raw_dev = _to_float(payload.get("deviationRate"))
                    dev_sign = str(payload.get("deviationSign") or "").strip()
                    if raw_dev is not None:
                        if dev_sign == "-" and raw_dev > 0:
                            deviation_rate = -raw_dev
                        else:
                            deviation_rate = raw_dev
            else:
                errors.append(f"ETFBase HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"ETFBase 오류: {exc}")

        # 효율성 지표 Fallback: ETFBase에서 보수/괴리율이 비어 있으면 모바일 integration API 보조 조회
        if total_fee is None or deviation_rate is None:
            try:
                resp_m = session.get(
                    NAVER_MOBILE_INTEGRATION_API.format(code=code),
                    headers=headers,
                    timeout=self.request_timeout,
                )
                if resp_m.status_code == 200:
                    indicator = resp_m.json().get("etfKeyIndicator") or {}
                    if total_fee is None:
                        total_fee = _to_float(indicator.get("totalFee"))
                    if deviation_rate is None:
                        raw_dev = _to_float(indicator.get("deviationRate"))
                        dev_sign = str(indicator.get("deviationSign") or "").strip()
                        if raw_dev is not None:
                            deviation_rate = -raw_dev if (dev_sign == "-" and raw_dev > 0) else raw_dev
            except Exception:
                pass

        # 총보수 최종 Fallback: KRX 기본정보의 총보수 활용
        if total_fee is None and krx_total_fee is not None and not np.isnan(krx_total_fee):
            total_fee = float(krx_total_fee)

        # 3-2. 분산도 지표 수집 (ETFComponent API - 포트폴리오 탭 데이터)
        try:
            resp_c = session.get(
                NAVER_ETF_COMPONENT_API.format(code=code),
                headers={"Referer": f"https://stock.naver.com/domestic/stock/{code}/info/analysis"},
                timeout=self.request_timeout,
            )
            if resp_c.status_code == 200:
                components = resp_c.json()
                if isinstance(components, list) and components:
                    weights = [
                        w
                        for comp in components
                        if isinstance(comp, dict)
                        and (w := _to_float(comp.get("weight"))) is not None
                        and w > 0
                    ]
                    if weights:
                        weights.sort(reverse=True)
                        component_count = len(weights)
                        # 상위 3종목, 상위 10종목 비중 합산 (합계 100% 초과 방지 클리핑)
                        top3_weight = round(min(sum(weights[:3]), 100.0), 4)
                        top10_weight = round(min(sum(weights[:10]), 100.0), 4)
            else:
                errors.append(f"ETFComponent HTTP {resp_c.status_code}")
        except Exception as exc:
            errors.append(f"ETFComponent 오류: {exc}")

        return FundamentalRecord(
            단축코드=code,
            총보수=total_fee,
            추적오차=tracking_error,
            괴리율=deviation_rate,
            상위3종목비중=top3_weight,
            상위10종목비중=top10_weight,
            편입종목수=component_count,
            수집오류="; ".join(errors) if errors else None,
        )

    def fetch_fundamentals(self, listing_df: pd.DataFrame) -> pd.DataFrame:
        """분석 대상 전 종목의 효율성·분산도 지표를 네이버 증권 API에서 병렬 수집합니다."""
        codes = listing_df["단축코드"].tolist()
        krx_fee_map: dict[str, float | None] = {}
        if "KRX_총보수" in listing_df.columns:
            krx_fee_map = dict(zip(listing_df["단축코드"], listing_df["KRX_총보수"]))

        logger.info(
            "네이버 증권 종목정보 병렬 수집 시작: %d종목 (workers=%d)",
            len(codes),
            self.naver_workers,
        )

        records: list[dict[str, Any]] = []
        total = len(codes)
        with ThreadPoolExecutor(max_workers=self.naver_workers) as executor:
            futures = {
                executor.submit(self._fetch_single_fundamental, code, krx_fee_map.get(code)): code
                for code in codes
            }
            iterator = as_completed(futures)
            if self.show_progress:
                iterator = tqdm(iterator, total=total, desc="종목정보 수집 (Naver)", unit="종목")

            for done_idx, future in enumerate(iterator, start=1):
                rec = future.result()
                records.append(rec.__dict__)
                if not self.show_progress and (done_idx % 200 == 0 or done_idx == total):
                    logger.info("네이버 종목정보 수집 진행: %d/%d", done_idx, total)

        result_df = pd.DataFrame(records)
        # 원본 listing 순서 보존
        order_df = pd.DataFrame({"단축코드": codes})
        result_df = order_df.merge(result_df, on="단축코드", how="left")

        missing_summary = result_df[["총보수", "추적오차", "괴리율", "상위3종목비중", "상위10종목비중"]].isna().sum()
        logger.info("네이버 증권 수집 완료 (지표별 결측치 수: %s)", missing_summary.to_dict())
        return result_df
