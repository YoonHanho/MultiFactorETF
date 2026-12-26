"""
정적 데이터 3단계 로더 및 메모리 캐시 모듈.

로드 우선순위:
1. GitHub Raw URL (https://raw.githubusercontent.com/YoonHanho/MultiFactorETF/main/output/latest/)
2. 로컬 output/latest/
3. 패키지 내장 MultiFactorETF/fallback_data/

추가 폴백:
- 특정 모델 스코어 CSV가 누락된 경우, 마스터 CSV(etf_score_master_latest.csv)를 로드하여
  etf_multifactor.scoring.calculate_multifactor_score 로 즉석 계산합니다.
"""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import pandas as pd
import requests

logger = logging.getLogger(__name__)

DEFAULT_GITHUB_RAW_BASE_URL = (
    "https://raw.githubusercontent.com/YoonHanho/MultiFactorETF/main/output/latest/"
)
SUPPORTED_MODELS: tuple[str, ...] = ("기본형", "공격형", "안정형", "장기형")

CSV_STRING_DTYPES: dict[str, Any] = {
    "단축코드": str,
    "표준코드": str,
    "기준일자": str,
}
CSV_ENCODINGS: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp949", "euc-kr")

SourceMode = Literal["auto", "github", "local", "fallback"]


def _package_dir() -> Path:
    return Path(__file__).resolve().parent


def _default_local_dir() -> Path:
    return _package_dir().parent / "output" / "latest"


def _default_fallback_dir() -> Path:
    return _package_dir() / "fallback_data"


def _normalize_etf_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """ETF DataFrame의 문자열 식별자 및 오류 플래그 컬럼을 정규화합니다."""
    out = df.copy()
    for col in ("단축코드", "표준코드", "기준일자"):
        if col in out.columns:
            out[col] = (
                out[col]
                .fillna("")
                .astype(str)
                .str.strip()
                .str.replace(r"\.0$", "", regex=True)
            )
    if "수집오류" in out.columns:
        out["수집오류"] = out["수집오류"].fillna("").astype(str).str.strip()
    return out


def _read_csv_bytes(raw_bytes: bytes) -> pd.DataFrame:
    """UTF-8-SIG / UTF-8 / CP949 / EUC-KR 순으로 안전하게 CSV를 디코딩하여 DataFrame을 반환합니다."""
    last_error: Exception | None = None
    for enc in CSV_ENCODINGS:
        try:
            text = raw_bytes.decode(enc)
            df = pd.read_csv(io.StringIO(text), dtype=CSV_STRING_DTYPES)
            return _normalize_etf_dataframe(df)
        except (UnicodeDecodeError, pd.errors.ParserError) as exc:
            last_error = exc
            continue
    raise ValueError(f"CSV 디코딩에 실패했습니다 (시도 인코딩: {CSV_ENCODINGS}): {last_error}")


def _read_json_bytes(raw_bytes: bytes) -> dict[str, Any]:
    """UTF-8-SIG / UTF-8 / CP949 순으로 JSON을 안전하게 디코딩합니다."""
    last_error: Exception | None = None
    for enc in CSV_ENCODINGS:
        try:
            return json.loads(raw_bytes.decode(enc))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            last_error = exc
            continue
    raise ValueError(f"JSON 디코딩에 실패했습니다: {last_error}")


class DataLoader:
    """GitHub Raw → 로컬 output/latest → 패키지 fallback_data 3단계 로더 및 메모리 캐시."""

    def __init__(
        self,
        source: SourceMode = "auto",
        github_base_url: str = DEFAULT_GITHUB_RAW_BASE_URL,
        local_dir: str | Path | None = None,
        fallback_dir: str | Path | None = None,
        timeout: float = 5.0,
    ) -> None:
        self.source: SourceMode = source
        self.github_base_url = github_base_url.rstrip("/") + "/"
        self.local_dir = Path(local_dir) if local_dir is not None else _default_local_dir()
        self.fallback_dir = (
            Path(fallback_dir) if fallback_dir is not None else _default_fallback_dir()
        )
        self.timeout = timeout

        self._macro_cache: dict[str, Any] | None = None
        self._etf_cache: dict[str, pd.DataFrame] = {}
        self.last_sources: dict[str, str] = {}

    def clear_cache(self) -> None:
        """메모리 캐시를 초기화합니다."""
        self._macro_cache = None
        self._etf_cache.clear()
        self.last_sources.clear()

    def _source_order(self, override_source: SourceMode | None = None) -> tuple[str, ...]:
        mode = override_source or self.source
        if mode == "auto":
            return ("github", "local", "fallback")
        if mode in ("github", "local", "fallback"):
            return (mode,)
        raise ValueError(f"지원하지 않는 source 모드입니다: {mode}")

    def _fetch_bytes(
        self,
        filename: str,
        override_source: SourceMode | None = None,
    ) -> tuple[bytes, str]:
        """우선순위에 따라 파일 바이트와 실제 로드 소스명을 반환합니다."""
        errors: list[str] = []
        for src in self._source_order(override_source):
            if src == "github":
                encoded_name = quote(filename, safe="")
                url = f"{self.github_base_url}{encoded_name}"
                try:
                    resp = requests.get(url, timeout=self.timeout)
                    resp.raise_for_status()
                    return resp.content, "github"
                except Exception as exc:
                    errors.append(f"github({url}): {exc}")
                    logger.debug("GitHub Raw 로드 실패, 다음 폴백 시도: %s (%s)", url, exc)
            elif src == "local":
                path = self.local_dir / filename
                if path.is_file():
                    return path.read_bytes(), "local"
                errors.append(f"local({path}): file not found")
            elif src == "fallback":
                path = self.fallback_dir / filename
                if path.is_file():
                    return path.read_bytes(), "fallback"
                errors.append(f"fallback({path}): file not found")

        raise FileNotFoundError(
            f"'{filename}' 파일을 어떤 소스에서도 로드할 수 없습니다. 상세: {'; '.join(errors)}"
        )

    def load_macro_data(
        self,
        force_reload: bool = False,
        source: SourceMode | None = None,
    ) -> dict[str, Any]:
        """macro_latest.json을 로드하고 딥카피를 반환합니다."""
        if not force_reload and source is None and self._macro_cache is not None:
            return json.loads(json.dumps(self._macro_cache, ensure_ascii=False))

        raw_bytes, loaded_from = self._fetch_bytes("macro_latest.json", override_source=source)
        data = _read_json_bytes(raw_bytes)
        if source is None:
            self._macro_cache = data
        self.last_sources["macro"] = loaded_from
        return json.loads(json.dumps(data, ensure_ascii=False))

    def _compute_from_master(
        self,
        model_name: str,
        override_source: SourceMode | None = None,
    ) -> tuple[pd.DataFrame, str]:
        """특정 모델 CSV가 없을 때 마스터 CSV + calculate_multifactor_score로 즉석 계산합니다."""
        raw_bytes, master_src = self._fetch_bytes(
            "etf_score_master_latest.csv",
            override_source=override_source,
        )
        master_df = _read_csv_bytes(raw_bytes)

        from etf_multifactor.scoring import calculate_multifactor_score

        scored_df = calculate_multifactor_score(master_df, model_name=model_name)
        return _normalize_etf_dataframe(scored_df), f"computed_from_master({master_src})"

    def load_etf_scores(
        self,
        model_name: str = "기본형",
        force_reload: bool = False,
        source: SourceMode | None = None,
    ) -> pd.DataFrame:
        """지정된 모델 유형의 ETF 스코어 DataFrame을 로드합니다."""
        if model_name not in SUPPORTED_MODELS:
            raise ValueError(
                f"지원하지 않는 모델명입니다: '{model_name}'. 가능 목록: {SUPPORTED_MODELS}"
            )

        if not force_reload and source is None and model_name in self._etf_cache:
            return self._etf_cache[model_name].copy()

        filename = f"etf_score_{model_name}_latest.csv"
        try:
            raw_bytes, loaded_from = self._fetch_bytes(filename, override_source=source)
            df = _read_csv_bytes(raw_bytes)
        except FileNotFoundError:
            logger.warning(
                "모델 CSV '%s' 누락 — 마스터 CSV 기반 즉석 스코어링 폴백을 실행합니다.",
                filename,
            )
            df, loaded_from = self._compute_from_master(model_name, override_source=source)

        if source is None:
            self._etf_cache[model_name] = df
        self.last_sources[f"etf_{model_name}"] = loaded_from
        return df.copy()


_DEFAULT_LOADER = DataLoader()


def load_macro_data(
    force_reload: bool = False,
    source: SourceMode | None = None,
) -> dict[str, Any]:
    """기본 DataLoader 인스턴스로 macro_latest.json을 로드합니다."""
    return _DEFAULT_LOADER.load_macro_data(force_reload=force_reload, source=source)


def load_etf_scores(
    model_name: str = "기본형",
    force_reload: bool = False,
    source: SourceMode | None = None,
) -> pd.DataFrame:
    """기본 DataLoader 인스턴스로 모델별 ETF 스코어 CSV를 로드합니다."""
    return _DEFAULT_LOADER.load_etf_scores(
        model_name=model_name,
        force_reload=force_reload,
        source=source,
    )


def clear_cache() -> None:
    """기본 DataLoader 인스턴스의 메모리 캐시를 비웁니다."""
    _DEFAULT_LOADER.clear_cache()
