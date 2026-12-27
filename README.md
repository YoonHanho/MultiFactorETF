# ETF 멀티팩터 스코어링 파이프라인 (ETF Multi-Factor Scoring)

국내상장 ETF를 대상으로 **수익성·안정성·효율성·유동성·분산도** 5개 평가영역(총 15개 세부 지표)을 결합하여 종합점수 및 자산군별 순위를 산출하는 일자별 배치 파이프라인입니다.

- **일자별 배치 최적화**: 기준일(`YYYYMMDD`) 단위 자동 저장(`output/YYYYMMDD/`, `output/latest/`), 중간 데이터 Parquet 캐싱, `--score-only` 고속 재계산 지원
- **고속 병렬 수집**: `ThreadPoolExecutor` + HTTP Keep-Alive 커넥션 풀 + 네이버 증권 공식 JSON API(`ETFBase`, `ETFComponent`) 직접 호출로 HTML 파싱 대비 압도적 속도와 안정성 확보
- **해외 ETF 확장 아키텍처**: `BaseMarketProvider` 추상 인터페이스를 통해 향후 미국/글로벌 상장 ETF(yfinance 등)로 지표 산출·스코어링 엔진을 수정 없이 확장 가능

---

## 프로젝트 구조

```text
.
├── run_batch.py                  # 일자별 배치 실행 CLI 엔트리포인트
├── dashboard_app.py              # 통합 Plotly Dash 대시보드 실행 래퍼 (python dashboard_app.py)
├── pyproject.toml                # 프로젝트 메타데이터 및 통합 패키지 의존성 정의
├── requirements.txt              # pip 의존성 목록
├── README.md                     # 프로젝트 통합 가이드
├── DASHBOARD_SPEC.md             # 통합 대시보드 아키텍처 · 스키마 · 6개 탭 상세 명세
├── MultiFactorETF/               # 통합 대시보드 및 자산배분 시뮬레이터 패키지 (3줄 실행 API)
│   ├── data_loader.py            # GitHub Raw -> Local -> Fallback 3단계 정적 로더
│   ├── engine/                   # GBI · MACRO · MP · AP 백엔드 엔진
│   ├── dashboard/                # Plotly Dash 6개 탭 UI · 콜백 · 네이버 시세/보유종목 API
│   └── fallback_data/            # 오프라인 내장 스냅샷 (macro_latest.json, 4개 모델 CSV)
├── examples/
│   └── run_dashboard_demo.py     # 3줄 실행 데모 스크립트
├── scripts/
│   ├── macro_generation_prompt.md # Gemini 검색 기반 macro_latest.json 원샷 생성 프롬프트
│   └── validate_macro.py         # macro_latest.json 스키마 자동 검증 CLI
├── tests/                        # pytest 자동 회귀 테스트 (엔진 · 통합 대시보드 · 스키마)
└── etf_multifactor/              # 일자별 배치 데이터 수집 · 멀티팩터 스코어링 코어 패키지
    ├── __init__.py
    ├── config.py                 # 15개 지표 명세, 4개 모델 비중, 파이프라인 설정
    ├── metrics.py                # 시세 기반 지표 계산 (시가총액, 거래대금, 수익률, 변동성, MDD, 샤프지수)
    ├── scoring.py                # 백분위 정규화, 4개 모델 스코어링, 4개 그룹별 순위 산출
    ├── storage.py                # 일자별 CSV/Parquet 저장 및 캐시 관리
    ├── pipeline.py               # 5단계 배치 파이프라인 오케스트레이터
    └── providers/
        ├── __init__.py           # 시장별 Provider 팩토리 (KR, US 등)
        ├── base.py               # BaseMarketProvider 추상 인터페이스
        ├── krx_naver.py          # 국내상장 ETF 구현체 (KRX CSV + FinanceDataReader + Naver API)
        └── us_template.py        # 해외상장(미국 등) ETF 확장 템플릿
```

---

## 5단계 데이터 파이프라인

1. **Step 1. ETF Listing 다운로드 및 대상 선별**
   - KRX 전종목 기본정보 CSV 로드 (`UTF-8` 실패 시 `CP949` 자동 재시도, `표준코드`·`단축코드` 문자열 보존)
   - 선별 규칙:
     - `기초자산분류 in ['주식', '채권']`
     - `기초시장분류 in ['국내', '해외']`
     - `추적배수 == '일반'` (레버리지·인버스 제외)
     - 기준일 대비 상장 경과일 `>= 180일` (최근 180일 이내 신규 상장 제외)
2. **Step 2. 종목별 최근 1년치 시세 추출, 지표 산출 및 유동성/규모 제외 필터링 (`FinanceDataReader`)**
   - 기초 유동성:
     - `시가총액 (억원)` = `상장좌수 × 최종일 종가 / 10^8`
     - `일평균거래량_1개월 (주)` = 최근 1개월 일별 거래량 평균
     - `일평균거래대금_1개월 (억원)` = 최근 1개월 일별 `(종가 × 거래량)` 평균 `/ 10^8`
   - 추가 제외 조건 (Step 3 크롤링 전 사전 필터링으로 수행 시간 단축):
     - **최종일 기준 시가총액 50억 미만 제외** (`--min-market-cap 50`)
     - **최근 1개월 일평균 거래량 100 미만 제외** (`--min-avg-volume 100`)
   - 수익성: 최근 거래일 기준 `1개월 / 3개월 / 6개월 / 12개월` 수익률 (%)
   - 안정성: 최근 1년 일별 수익률 기준 `연율화 변동성 (%)`, `MDD 절대값 (%)`, **이스라엘센 수정 샤프지수 (Israelsen's Modified Sharpe Ratio)**
     - $\text{Modified Sharpe} = \frac{ER}{\sigma^{(ER / |ER|)}}$
     - 초과수익률 $ER > 0$: $ER / \sigma$ (기존 샤프지수와 동일)
     - 초과수익률 $ER < 0$: $ER \times \sigma$ (손실 구간에서 변동성이 클수록 더 낮은 점수 부여하여 음수 역설 해결)
3. **Step 3. 네이버 증권 종목정보 크롤링 (JSON API 병렬 수집)**
   - 효율성 (`ETFBase` API, 누락 시 모바일 `integration` API 및 KRX `총보수` 자동 Fallback):
     - `총보수 (%)`, `추적오차 (%)`, `괴리율 (%)`
   - 분산도 (`ETFComponent` API):
     - 포트폴리오 구성종목 비중 기준 `상위 3종목 비중 합 (%)`, `상위 10종목 비중 합 (%)`, `편입종목수`
4. **Step 4. ETF Score 마스터 파일 생성**
   - Step 1~3 결과를 `단축코드` 기준으로 Merge하여 `output/YYYYMMDD/etf_score_master_YYYYMMDD.csv` (+ `.parquet`) 저장
5. **Step 5. 멀티팩터 스코어 및 그룹별 순위 산출**
   - 모델별 비중 자동 계산 → 지표별 백분위 점수(0~100) 산출 → 종합점수 합산 → **4개 그룹(`국내주식`, `해외주식`, `국내채권`, `해외채권`)별** 종합순위(1등=최상위) 및 종합순위퍼센트(상위 %) 계산

---

## 멀티팩터 평가 체계

### 1) 기본형 기준 15개 세부 지표

| 평가영역 | 지표 | 기본 비중 | 평가방향 | 비고 |
| --- | --- | ---: | --- | --- |
| 수익성 | 1개월 수익률 | 5.0% | 높을수록 우수 | 최근 거래일 기준 |
| 수익성 | 3개월 수익률 | 5.0% | 높을수록 우수 | 최근 거래일 기준 |
| 수익성 | 6개월 수익률 | 5.0% | 높을수록 우수 | 최근 거래일 기준 |
| 수익성 | 12개월 수익률 | 7.5% | 높을수록 우수 | 최근 거래일 기준 |
| 안정성 | 변동성 | 7.5% | 낮을수록 우수 | 최근 1년 연율화 변동성 |
| 안정성 | MDD | 7.5% | 낮을수록 우수 | 최근 1년 최대낙폭 절대값 |
| 안정성 | 샤프지수 | 10.0% | 높을수록 우수 | 이스라엘센 수정 샤프지수 (무위험수익률 기본 3.0%) |
| 효율성 | 총보수 | 10.0% | 낮을수록 우수 | 네이버 API + KRX Fallback |
| 효율성 | 추적오차 | 5.0% | 0에 수렴할수록 우수 | `|추적오차|` 기준 |
| 효율성 | 괴리율 | 5.0% | 0에 수렴할수록 우수 | `|괴리율|` 기준 |
| 유동성 | 일평균 거래대금(최근 1개월) | 7.5% | 높을수록 우수 | 억원 단위 |
| 유동성 | 시가총액 | 7.5% | 높을수록 우수 | 억원 단위 |
| 분산도 | 상위 3개 종목 비중 | 5.0% | 낮을수록 우수 | 포트폴리오 상위 3종목 합 |
| 분산도 | 상위 10개 종목 비중 | 5.0% | 낮을수록 우수 | 포트폴리오 상위 10종목 합 |
| 분산도 | 편입종목수 | 5.0% | 높을수록 우수 | 포트폴리오 구성 종목수 |

> **가중치 정규화 참고**: 기본형 표에서 수익성 세부 비중 합계는 `5 + 5 + 5 + 7.5 = 22.5%`이고 영역 비중은 `25%`입니다. 코드(`get_model_factor_weights`)에서는 각 평가영역 내부의 상대 비율을 `1.0`으로 정규화한 뒤 모델별 영역 비중을 곱하여, 4가지 모델 모두 개별 지표 가중치 총합이 정확히 `100%`가 되도록 자동 산출합니다.

### 2) 4가지 멀티팩터 스코어링 모델

| 모델 | 수익성 | 안정성 | 효율성 | 유동성 | 분산도 |
| --- | ---: | ---: | ---: | ---: | ---: |
| **기본형** (`default`) | 25% | 25% | 20% | 15% | 15% |
| **공격형** (`aggressive`) | 40% | 15% | 15% | 15% | 15% |
| **안정형** (`stable`) | 15% | 35% | 25% | 10% | 15% |
| **장기형** (`longterm`) | 20% | 25% | 25% | 10% | 20% |

### 3) 추가 분석 요건 (실무 퀀트 반영)
- **그룹별 백분위 정규화 (`--normalize-scope group`)**: 주식형과 채권형 간 수익률·변동성 스케일 왜곡을 방지하기 위해 기본값으로 4개 자산군 그룹 내에서 백분위를 계산합니다. (`all` 옵션으로 전체 유니버스 비교 전환 가능)
- **결측치 동적 재가중 (`--missing-strategy reweight`)**: 채권형·합성형 ETF 등에서 일부 지표(예: 구성종목 비중, 추적오차)가 누락되더라도 부당한 0점 패널티를 주지 않도록 유효 지표 가중치 합으로 재가중하며, `유효가중치비율(%)` 컬럼을 함께 제공합니다.
- **저유동성 제외 옵션 (`--exclude-bottom-liquidity 0.1`)**: 필요 시 그룹별 시가총액·거래대금 하위 N% 종목을 제외하고 스코어링할 수 있습니다.

---

## 설치 및 실행 방법

### 1. 환경 설치

```bash
# 통합 대시보드 최소 의존성 설치 (독자·Colab 권장)
pip install -e .

# 배치 데이터 수집·스코어링 개발 의존성까지 전체 설치
pip install -e ".[batch]"
# 또는
uv pip install -r requirements.txt
```

### 2. 일자별 배치 실행 (CLI)

```bash
# 1) 기본 실행: 오늘 기준 4개 모델(기본형/공격형/안정형/장기형) 전체 산출
python run_batch.py

# 2) 특정 모델만 실행
python run_batch.py --model 공격형

# 3) 이미 생성된 마스터 파일로 스코어링만 빠르게 재실행 (모델/옵션 변경 시 1초 미만)
python run_batch.py --score-only --model all

# 4) 특정 기준일 지정 및 캐시 무시하고 새로 수집
python run_batch.py --date 20261129 --force-refresh

# 5) 저유동성 하위 10% 제외 + 무위험수익률 3.5% 적용
python run_batch.py --exclude-bottom-liquidity 0.1 --risk-free-rate 0.035

# 6) 빠른 동작 확인용 샘플 실행 (4개 그룹 균등 20종목)
python run_batch.py --sample 20 --model 기본형
```

### 3. Python 코드에서 직접 호출

```python
import pandas as pd
from etf_multifactor import ETFMultifactorPipeline, PipelineConfig, calculate_multifactor_score

# 전체 5단계 배치 실행
pipeline = ETFMultifactorPipeline(PipelineConfig(base_date="20261129"))
master_df, scores = pipeline.run(models=["기본형", "공격형", "안정형", "장기형"])

# 이미 로드한 마스터 DataFrame으로 특정 모델 스코어만 즉시 계산
aggressive_df = calculate_multifactor_score(master_df, model_name="공격형")
```

### 4. 통합 멀티팩터 ETF 대시보드 실행 (Plotly Dash)

기존 Streamlit 기반 `<ETF Score 대시보드>`와 `<자산배분 시뮬레이터>`를 **하나의 Plotly Dash 통합 대시보드(6개 탭)**로 통합했습니다. 로컬 PC, Jupyter Notebook, Google Colab 어디서나 동일한 3줄 코드로 실행됩니다.

```bash
# 방법 1) 통합 래퍼 실행
python dashboard_app.py

# 방법 2) 3줄 데모 스크립트 실행
python examples/run_dashboard_demo.py
```

```python
# 방법 3) Python / Jupyter / Google Colab 3줄 실행
import MultiFactorETF
dashboard = MultiFactorETF.get_dashboard()
dashboard.run()
```

- **Google Colab 설치 및 실행**:
  ```python
  !pip install -q "git+https://github.com/YoonHanho/MultiFactorETF.git"

  import MultiFactorETF
  dashboard = MultiFactorETF.get_dashboard()
  dashboard.run()
  ```
- **통합 6개 탭 구성**:
  1. **`1. GBI (투자목표·성향)`**: 직접 선택 또는 4문항 간이 서베이 채점, 계좌유형(`일반계좌` / `ISA/연금저축` / `IRP/DC`), 멀티팩터 스코어링 모델 자동 매핑
  2. **`2. MACRO (거시국면·What-If)`**: `macro_latest.json` 4대 축 시각화, 사전 생성 3줄 시황 해설, 16개 세부 지표, 원클릭 프리셋(`골디락스`·`스태그플레이션`·`경기 침체`) 및 투자자 친화적 양끝 라벨·상태 배지가 적용된 What-If 슬라이더
  3. **`3. MP (SAA+TAA 자산배분)`**: 5개 버킷(`해외주식`, `국내주식`, `국내채권`, `해외채권`, `현금성`) SAA+TAA 분해 결합, `IRP/DC` 위험자산 70% 상한 제약(반올림 잔차 안전자산 보정 포함) 자동 적용
  4. **`4. AP (실제 ETF 매칭)`**: `수집오류`·불량/지연 시세 사전 정제, `현금성`·`국내채권` 중복 배제, `기초지수명` 중복 제거, 버킷별 Top 5 수동 교체, **`[선택 버킷 Top 3 비교하기]` 원클릭 Tab 6 이동**, 네이버증권 아웃링크, 5대 평가영역 레이더 및 Excel 호환 UTF-8 BOM CSV 다운로드
  5. **`5. ETF 랭킹 순위표`**: GBI 추천 모델 `"AUTO"` 연동, `수집오류` 기본 제외(포함 토글 지원), 4개 자산군별 1위 ETF 카드, 좌측 2열(`종합순위`·`한글종목명`) 가로 스크롤 고정(`sticky`), 26개 지정 컬럼 순위표(네이버증권 아웃링크) 및 Excel 호환 UTF-8 BOM CSV 다운로드
  6. **`6. ETF 비교 분석 (1×3)`**: GBI `"AUTO"` 모델 연동 및 Tab 4 원클릭 Top 3 수신, **핵심 6대 지표 요약 비교표**(Colab·좁은 화면 최적화), 1×3 병렬 카드(3대 KPI, 5개 영역 레이다, 네이버증권 1년 주가·보유종목 TOP 10 6건 병렬 조회 + LRU 캐시)

### 5. `macro_latest.json` 갱신 · 스키마 검증 및 테스트

거시경제 스냅샷은 대시보드 런타임에서 외부 LLM API를 호출하지 않고, 사전 생성 프롬프트로 갱신한 뒤 스키마 검증을 거쳐 정적 파일로 반영합니다.

```bash
# 1) scripts/macro_generation_prompt.md 프롬프트로 생성 후 output/latest/ 및 fallback_data/ 저장
# 2) macro_latest.json 스키마 검증
python scripts/validate_macro.py output/latest/macro_latest.json
python scripts/validate_macro.py MultiFactorETF/fallback_data/macro_latest.json

# 3) 전체 엔진 · 통합 대시보드 · 스키마 자동 테스트
pytest tests -v
```

---

## 출력 파일 구조

```text
output/
├── 20261129/
│   ├── etf_score_master_20261129.csv       # Step 4 통합 마스터 파일 (Excel 호환 UTF-8 BOM)
│   ├── etf_score_master_20261129.parquet   # 고속 분석용 Parquet
│   ├── etf_score_기본형_20261129.csv        # 기본형 스코어 및 그룹별 순위
│   ├── etf_score_공격형_20261129.csv        # 공격형 스코어 및 그룹별 순위
│   ├── etf_score_안정형_20261129.csv        # 안정형 스코어 및 그룹별 순위
│   └── etf_score_장기형_20261129.csv        # 장기형 스코어 및 그룹별 순위
└── latest/                                 # 항상 최신 배치 결과가 복사되는 디렉토리
    ├── etf_score_master_latest.csv
    └── etf_score_기본형_latest.csv
```

---

## 해외상장 ETF 확장 방법

`etf_multifactor/providers/base.py`의 `BaseMarketProvider`를 상속하여 아래 3개 메서드만 구현하면, `metrics.py`, `scoring.py`, `storage.py`, `pipeline.py`를 변경 없이 그대로 활용할 수 있습니다 (`etf_multifactor/providers/us_template.py` 참고).

1. `fetch_listing(base_date, min_listed_days)`
2. `fetch_price_history(tickers, start_date, end_date)`
3. `fetch_fundamentals(listing_df)`

이후 `providers/__init__.py`의 `create_provider()`에 시장 코드를 등록하고 `--market US`로 실행하면 됩니다.

> 통합 대시보드의 상세 스키마, 엔진 수식, 6개 탭 명세는 [DASHBOARD_SPEC.md](DASHBOARD_SPEC.md)를 참고하세요.
