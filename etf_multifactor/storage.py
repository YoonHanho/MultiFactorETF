"""
일자별 배치 데이터 저장 및 캐시 관리 모듈.

- 일자별 디렉토리 구조 (`output/YYYYMMDD/`, `cache/YYYYMMDD/`)를 자동 관리합니다.
- 동일 기준일 재실행 시 중간 수집 데이터(시세 지표, 네이버 펀더멘털)를 캐시에서 즉시 로드하여
  배치 재실행 및 모델 변경 시뮬레이션 시간을 크게 단축합니다.
- Excel 한글 호환을 위해 CSV는 UTF-8 with BOM (`utf-8-sig`)으로 저장하며,
  대용량/고속 후속 분석을 위해 Parquet 병행 저장을 지원합니다.
"""

from __future__ import annotations

import logging
from pathlib import Path
import shutil

import pandas as pd

logger = logging.getLogger(__name__)


class BatchStorage:
    """일자별 배치 산출물과 중간 캐시를 관리하는 스토리지 클래스."""

    def __init__(
        self,
        base_date: str,
        output_dir: Path = Path("output"),
        cache_dir: Path = Path("cache"),
        save_parquet: bool = True,
    ) -> None:
        self.base_date = base_date
        self.output_root = Path(output_dir)
        self.day_output_dir = self.output_root / base_date
        self.latest_output_dir = self.output_root / "latest"
        self.day_cache_dir = Path(cache_dir) / base_date
        self.save_parquet = save_parquet

        self.day_output_dir.mkdir(parents=True, exist_ok=True)
        self.latest_output_dir.mkdir(parents=True, exist_ok=True)
        self.day_cache_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 캐시 경로 및 읽기/쓰기
    # ------------------------------------------------------------------
    def _cache_path(self, name: str) -> Path:
        return self.day_cache_dir / f"{name}_{self.base_date}.parquet"

    def has_cache(self, name: str) -> bool:
        return self._cache_path(name).exists()

    def save_cache(self, name: str, df: pd.DataFrame) -> Path:
        path = self._cache_path(name)
        df.to_parquet(path, index=False)
        logger.debug("캐시 저장 완료: %s (%d행)", path, len(df))
        return path

    def load_cache(self, name: str) -> pd.DataFrame:
        path = self._cache_path(name)
        logger.info("캐시 로드: %s", path)
        return pd.read_parquet(path)

    # ------------------------------------------------------------------
    # 최종 산출물(마스터 파일 & 모델별 스코어 파일) 저장
    # ------------------------------------------------------------------
    def save_dataframe(self, df: pd.DataFrame, stem: str, update_latest: bool = True) -> dict[str, Path]:
        """
        DataFrame을 일자별 출력 디렉토리에 CSV(utf-8-sig) 및 Parquet으로 저장합니다.
        update_latest=True이면 `output/latest/`에도 최신본을 복사합니다.
        """
        saved: dict[str, Path] = {}

        csv_path = self.day_output_dir / f"{stem}_{self.base_date}.csv"
        df.to_csv(csv_path, index=False, encoding="utf-8-sig")
        saved["csv"] = csv_path

        if update_latest:
            latest_csv = self.latest_output_dir / f"{stem}_latest.csv"
            shutil.copy2(csv_path, latest_csv)

        if self.save_parquet:
            pq_path = self.day_output_dir / f"{stem}_{self.base_date}.parquet"
            df.to_parquet(pq_path, index=False)
            saved["parquet"] = pq_path
            if update_latest:
                latest_pq = self.latest_output_dir / f"{stem}_latest.parquet"
                shutil.copy2(pq_path, latest_pq)

        logger.info("파일 저장 완료: %s (%d행)", csv_path, len(df))
        return saved

    def master_csv_path(self) -> Path:
        return self.day_output_dir / f"etf_score_master_{self.base_date}.csv"

    def master_parquet_path(self) -> Path:
        return self.day_output_dir / f"etf_score_master_{self.base_date}.parquet"

    def load_master(self) -> pd.DataFrame:
        """이미 생성된 해당 일자의 ETF Score 마스터 파일을 로드합니다."""
        pq = self.master_parquet_path()
        if pq.exists():
            return pd.read_parquet(pq)
        csv = self.master_csv_path()
        if csv.exists():
            return pd.read_csv(csv, dtype={"표준코드": str, "단축코드": str}, encoding="utf-8-sig")
        raise FileNotFoundError(f"기준일({self.base_date}) 마스터 파일이 존재하지 않습니다: {csv}")
