# MultiFactorETF 통합 대시보드 구현 명세서 (`DASHBOARD_SPEC.md`)

> **문서 목적**: `MultiFactorETF` 저장소의 멀티팩터 스코어링 출력물(`output/latest/`)과 거시경제 스냅샷(`macro_latest.json`)을 기반으로, 기존 `<ETF Score 대시보드>`와 `<자산배분 시뮬레이터>`를 하나로 통합한 **6개 탭 Plotly Dash 통합 대시보드(GBI → MACRO → MP → AP · ETF 랭킹 순위표 · ETF 비교 분석)**의 아키텍처·데이터 스키마·도메인 로직 명세서입니다.

---

## 1. 핵심 설계 원칙

1. **배치 코어 분리 유지**
   - `run_batch.py`, `etf_multifactor/` 배치 수집·스코어링 파이프라인은 독립 유지하며, 기존 `dashboard_app.py`는 통합 Dash 대시보드(`MultiFactorETF.get_dashboard().run()`) 실행 래퍼로 통합합니다.
2. **외부 생성형 AI(LLM) API 호출 금지**
   - 대시보드 런타임 내부에서 외부 LLM API를 직접 호출하지 않습니다.
   - 시황 해설은 `scripts/macro_generation_prompt.md`로 사전 생성된 `macro_latest.json`의 `regime_summary`를 로드하며, What-If 시뮬레이션은 규칙 기반으로 계산합니다.
3. **Colab · Jupyter · 로컬 단일 3줄 실행**
   - 모든 ETF 스코어 및 거시경제 데이터는 GitHub Raw URL(우선) → 로컬 → 패키지 내장 `fallback_data/` 순으로 자동 로드합니다.

---

## 2. 실행 API 및 UI 프레임워크

### 2.1 3줄 실행 API

도서 독자가 Google Colab, Jupyter Notebook, 로컬 Python 환경 어디서나 동일한 3줄 코드로 대시보드를 실행할 수 있어야 합니다.

```python
import MultiFactorETF

dashboard = MultiFactorETF.get_dashboard()
dashboard.run()
```

- `MultiFactorETF.get_dashboard(...)` 반환 객체: `DashboardApp` 인스턴스
  - 선택 파라미터:
    - `source: Literal["auto", "github", "local", "fallback"] = "auto"` (데이터 로드 소스 강제 지정 가능)
    - `base_url: str = "https://raw.githubusercontent.com/YoonHanho/MultiFactorETF/main/output/latest/"`
    - `local_dir: str | Path | None = None`
- `dashboard.run(host="127.0.0.1", port=8050, mode="auto", open_browser=True, debug=False)`
  - **환경 자동 감지 (`mode="auto"`)**:
    - `google.colab` 모듈 존재 또는 IPython `ZMQInteractiveShell`(Jupyter Notebook/Lab) 감지 시 → Dash `jupyter_mode="inline"`으로 셀 내부 렌더링
    - 일반 로컬 Python/터미널 환경 감지 시 → 서버 기동 후 `webbrowser.open(f"http://{host}:{port}")`로 로컬 브라우저 자동 오픈 (포트 충돌 시 가용 포트 자동 탐색)

### 2.2 UI 프레임워크 및 경량화 의존성

- **기본 의존성 (`pyproject.toml` `dependencies` — 대시보드/Colab 최소 세트)**: `dash>=2.17.0` (`Plotly Dash`), `dash-bootstrap-components>=1.6.0` (`DARKLY` / `FLATLY`), `plotly>=5.20.0`, `pandas>=2.1.0`, `numpy>=1.26.0`, `requests>=2.31.0`
- **배치 선택 의존성 (`pyproject.toml` `[project.optional-dependencies] batch`)**: `finance-datareader`, `beautifulsoup4`, `lxml`, `pyarrow`, `tqdm` (`pip install -e ".[batch]"`로 설치)
- 상단 헤더 출처 배지는 `macro`와 `etf` 출처가 다를 경우 `Macro: Local · ETF: GitHub Live` 형태로 병기합니다.

---

## 3. 정적 데이터 로드 우선순위 (Fallback Chain)

대시보드 초기화 시 아래 3단계 우선순위로 정적 파일을 로드하며, 상단 헤더에 현재 로드된 데이터 출처(`GitHub Raw` / `Local` / `Embedded Fallback`)와 기준일자(`기준일자`, `as_of_date`) 배지를 표시합니다.

| 우선순위 | 소스 경로 | 설명 |
| :---: | :--- | :--- |
| **1순위** | `https://raw.githubusercontent.com/YoonHanho/MultiFactorETF/main/output/latest/` | GitHub Raw URL (최신 배치 결과 실시간 반영, 한글 파일명 URL 인코딩 처리 필수) |
| **2순위** | `<workspace>/output/latest/` | 로컬 저장소 배치 출력 디렉토리 (네트워크 오프라인/타임아웃 시) |
| **3순위** | `MultiFactorETF/fallback_data/` | 패키지 내장 스냅샷 데이터 (Colab 오프라인·단독 설치 시 최종 안전망) |

### 3.1 로드 대상 정적 파일 목록

| 파일명 | 용도 | 비고 |
| :--- | :--- | :--- |
| `macro_latest.json` | Stage 2 MACRO 4대 축 점수, 16개 세부 지표, 3줄 시황 해설 | `schema_version == "1.0"` 검증 |
| `etf_score_기본형_latest.csv` | `기본형` 모델 스코어링 결과 (61컬럼) | 위험중립형 / 기본 매칭 |
| `etf_score_공격형_latest.csv` | `공격형` 모델 스코어링 결과 (61컬럼) | 적극투자형·공격투자형 매칭 |
| `etf_score_안정형_latest.csv` | `안정형` 모델 스코어링 결과 (61컬럼) | 안정형·안정추구형 매칭 |
| `etf_score_장기형_latest.csv` | `장기형` 모델 스코어링 결과 (61컬럼) | 장기 적립식·연금(IRP/DC) 옵션 매칭 |

### 3.2 CSV 파싱 필수 규칙

- `dtype={"단축코드": str, "표준코드": str, "기준일자": str, "수집오류": str}`를 **반드시 명시**합니다.
  - 앞자리 0(`069500`) 및 영숫자 코드(`0193M0`, `0043B0`, `0105E0`)의 정수 변환·손실을 방지합니다.
- `수집오류` 컬럼은 `fillna("").str.strip()`으로 정규화하여 정상 종목(`""`)과 오류 종목(`"ETFBase HTTP 404"` 등)을 엄격히 구분합니다.
- HTTP 요청 타임아웃(기본 5초) 초과 또는 HTTP 4xx/5xx 발생 시 즉시 다음 순위 소스로 폴백하며, 로드된 DataFrame은 메모리 캐시(모델별 딕셔너리)에 보관합니다.

---

## 4. 확정 데이터 스키마 명세

`etf_multifactor/config.py`, `etf_multifactor/scoring.py`, `output/latest/etf_score_기본형_latest.csv` 실사 결과, 스코어링 CSV는 **마스터 35개 컬럼 + 스코어링 추가 26개 컬럼 = 총 61개 컬럼**으로 구성되며 4개 모델(`기본형`, `공격형`, `안정형`, `장기형`) 모두 동일한 61개 컬럼 스키마를 가집니다.

### 4.1 마스터 기본 컬럼 (35개)

| 분류 | 개수 | 컬럼명 | 데이터 타입 / 주의사항 |
| :--- | :---: | :--- | :--- |
| **식별/분류** | 15 | `기준일자`, `표준코드`, `단축코드`, `한글종목약명`, `한글종목명`, `상장일`, `상장경과일`, `기초지수명`, `기초시장분류`, `기초자산분류`, `그룹`, `운용사`, `복제방법`, `상장좌수`, `과세유형` | `단축코드`는 문자열 강제(`069500`, `0043B0`). `그룹`은 `국내주식`/`해외주식`/`국내채권`/`해외채권` 4개 값 |
| **시세/유동성** | 6 | `시세기준일`, `종가`, `거래량`, `시가총액`, `일평균거래량_1개월`, `일평균거래대금_1개월` | `시가총액`·`일평균거래대금_1개월`은 억원 단위이며 유동성 팩터 2개로 활용 |
| **평가 지표** | 13 | `수익률_1개월`, `수익률_3개월`, `수익률_6개월`, `수익률_12개월`, `변동성`, `MDD`, `샤프지수`, `총보수`, `추적오차`, `괴리율`, `상위3종목비중`, `상위10종목비중`, `편입종목수` | 유동성 2개 포함 총 15개 멀티팩터 지표. 상장 1년 미만 종목은 `수익률_12개월` `NaN` 가능 |
| **오류 플래그** | 1 | `수집오류` | 정상 종목은 공란(`""`/`NaN`). 만기·오류 종목은 `ETFBase HTTP 404` 등 문자열 존재 (현행 스코어 CSV 기준 6종목) |

### 4.2 스코어링 단계 추가 컬럼 (26개 — 실사 확정)

| 분류 | 개수 | 실제 컬럼명 | 산출 기준 (`scoring.py`) |
| :--- | :---: | :--- | :--- |
| **지표별 백분위 점수** | 15 | `백분위_수익률_1개월`, `백분위_수익률_3개월`, `백분위_수익률_6개월`, `백분위_수익률_12개월`, `백분위_변동성`, `백분위_MDD`, `백분위_샤프지수`, `백분위_총보수`, `백분위_추적오차`, `백분위_괴리율`, `백분위_일평균거래대금_1개월`, `백분위_시가총액`, `백분위_상위3종목비중`, `백분위_상위10종목비중`, `백분위_편입종목수` | 4개 `그룹` 내 평가방향(`higher_is_better` / `lower_is_better` / `closer_to_zero`) 기준 0~100 백분위, 소수점 2자리 |
| **모델 메타** | 1 | `모델유형` | `기본형` / `공격형` / `안정형` / `장기형` |
| **5개 평가영역 점수** | 5 | `점수_수익성`, `점수_안정성`, `점수_효율성`, `점수_유동성`, `점수_분산도` | 영역 내 정규화 가중합 (0~100점, 동적 재가중 `reweight`), 소수점 2자리 |
| **충실도·종합점수·순위** | 5 | `유효가중치비율`, `종합점수`, `그룹종목수`, `종합순위`, `종합순위퍼센트` | `유효가중치비율`(0~100%, 소수 1자리), `종합점수`(0~100점, 소수 2자리), `그룹종목수`(그룹 내 유효종목 수, Int64), `종합순위`(그룹 내 1등=최고점, Int64), `종합순위퍼센트`(`종합순위/그룹종목수×100`, 소수 2자리) |

### 4.3 4개 스코어링 모델별 영역 비중 (`config.py` `MODEL_WEIGHTS`)

| 모델유형 | `점수_수익성` | `점수_안정성` | `점수_효율성` | `점수_유동성` | `점수_분산도` | 합계 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **기본형** | 25% | 25% | 20% | 15% | 15% | 100% |
| **공격형** | 40% | 15% | 15% | 15% | 15% | 100% |
| **안정형** | 15% | 35% | 25% | 10% | 15% | 100% |
| **장기형** | 20% | 25% | 25% | 10% | 20% | 100% |

> **현행 스코어 CSV 유니버스 규모 (`etf_score_기본형_latest.csv`, 기준일 `20261225`)**: 총 822종목 — `국내주식` 374, `해외주식` 310, `국내채권` 103, `해외채권` 35 (이 중 `수집오류` 6종목은 AP 단계에서 제외).

### 4.4 거시경제 스냅샷 스키마 (`macro_latest.json`) 및 자동 검증

```json
{
  "schema_version": "1.0",
  "as_of_date": "2026-12-26",
  "regime_label": "Late-Cycle Tightening (경기 후반부 긴축)",
  "regime_summary": ["1줄 요약", "2줄 요약", "3줄 요약"],
  "axes": {
    "growth": { "label": "...", "score": 1.0, "indicators": [ /* 4개 */ ] },
    "liquidity": { "label": "...", "score": -1.13, "indicators": [ /* 4개 */ ] },
    "credit": { "label": "...", "score": 0.38, "indicators": [ /* 4개 */ ] },
    "market_factor": { "label": "...", "score": -0.38, "indicators": [ /* 4개 */ ] }
  }
}
```

- **정적 생성 프롬프트 (`scripts/macro_generation_prompt.md`)**:
  - 대시보드 런타임에서 외부 LLM API를 호출하지 않는 대신, 관리자가 Gemini 웹 검색으로 최신 글로벌·국내 16개 지표를 수집해 `macro_latest.json`을 원샷 생성할 수 있는 표준 프롬프트를 제공합니다.
- **스키마 자동 검증 (`scripts/validate_macro.py`)**:
  - `schema_version == "1.0"`, `as_of_date`(10자리), `regime_label`, `regime_summary`(3줄), 4대 축 점수 범위(`-2.0 ~ +2.0`), 16개 세부 지표 ID·수치·표시값·시그널(`positive` / `neutral` / `negative` / `defensive`)을 자동 검증합니다.
  - `tests/test_engines.py`의 `test_macro_json_schema_validation_for_latest_and_fallback`에서 `output/latest/macro_latest.json`과 `MultiFactorETF/fallback_data/macro_latest.json` 두 파일을 모두 자동 검증합니다.

---

## 5. 4단계 대시보드 화면 및 도메인 로직 명세

전체 화면은 상단 4단계 스테퍼 탭(**1. GBI → 2. MACRO → 3. MP → 4. AP**)으로 구성되며, `dcc.Store`를 통해 단계 간 상태(`gbi_state`, `macro_state`, `mp_state`, `ap_state`)가 실시간 연동됩니다.

### Stage 1: GBI (Goal-Based Investing — 투자 목표·성향 진단)

- **입력 모드 (토글 전환)**
  1. **직접 선택 모드**: 투자성향 5단계(`안정형` / `안정추구형` / `위험중립형` / `적극투자형` / `공격투자형`) 중 즉시 선택
  2. **4문항 간이 서베이 모드**:
     - Q1. 투자 기간 (1년 미만 / 1~3년 / 3~5년 / 5년 이상)
     - Q2. 최대 감내 가능 손실폭(MDD) (-5% 이내 / -10% 이내 / -20% 이내 / -30% 이상 감내)
     - Q3. 주요 투자 목적 (원금 보전·단기 파킹 / 안정적 현금흐름 / 인플레이션 헤지·균형 성장 / 적극적 자산 증식)
     - Q4. 주식·ETF 투자 경험 및 변동성 대응 성향 (보수적 / 중립적 / 적극적 / 공격적)
     - 합산 점수(4~16점)로 5단계 투자성향을 자동 산출
- **계좌 유형 및 스코어링 모델 선택**
  - 계좌 유형: `일반계좌` / `ISA` / `연금저축` / `IRP·DC (퇴직연금)`
    - **`IRP·DC` 선택 시 Stage 3(MP)에서 위험자산 70% 상한 제약이 자동 활성화**됩니다.
  - ETF 스코어링 모델 매핑 (자동 추천 + 사용자 수동 오버라이드 허용):
    - `안정형` / `안정추구형` → `안정형` (`etf_score_안정형_latest.csv`)
    - `위험중립형` → `기본형` (`etf_score_기본형_latest.csv`) — 장기 연금 목표 선택 시 `장기형` 추천
    - `적극투자형` / `공격투자형` → `공격형` (`etf_score_공격형_latest.csv`)

### Stage 2: MACRO (거시경제 국면 진단 & What-If 시뮬레이터)

- **정적 스냅샷 시각화 (`macro_latest.json`)**
  - 상단 국면 카드: `regime_label` 배지(`Late-Cycle Tightening (경기 후반부 긴축)`), 기준일(`as_of_date`), 사전 생성 3줄 시황 해설(`regime_summary`)
  - 4대 축 차트: `growth`(1.00), `liquidity`(-1.13), `credit`(0.38), `market_factor`(-0.38)의 점수(`-2.0 ~ +2.0` 스케일)를 수평 바 차트 또는 4축 레이더 차트로 표시
  - 16개 세부 지표 패널: 4대 축별 4개 세부 지표(지표명, 현재값, 해석/시그널)를 아코디언 또는 2×2 카드 그리드로 제공
- **What-If 시뮬레이션 슬라이더 및 원클릭 프리셋**
  - 원클릭 프리셋 3종(`골디락스`, `스태그플레이션`, `경기 침체`) + **"현재 시황 복원"** 버튼 제공
  - 4대 축 각각 `-2.00 ~ +2.00` (step `0.05`, `allow_direct_input=False`) 슬라이더에 투자자 친화적 양끝 라벨(`경기 침체(-2)` ↔ `경기 호황(+2)` 등), 한 줄 가이드, 실시간 한글 상태 배지(`호황·확장 +1.00`, `긴축 -1.13` 등)를 배치
  - 슬라이더 조작 시 규칙 기반으로 가상 국면 라벨 및 종합 Risk-On/Off 스코어를 즉시 재계산하고 Stage 3(MP)의 TAA 틸트에 실시간 반영합니다.

### Stage 3: MP (Model Portfolio — SAA + TAA 분해 결합)

- **5개 자산 버킷**: `국내주식`, `해외주식`, `국내채권`, `해외채권`, `현금성`
- **SAA (전략적 자산배분, GBI 성향별 기본 비중)**

| GBI 투자성향 | 국내주식 | 해외주식 | 국내채권 | 해외채권 | 현금성 | 위험자산 합계 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **안정형** | 5% | 10% | 40% | 20% | 25% | 15% |
| **안정추구형** | 10% | 20% | 35% | 20% | 15% | 30% |
| **위험중립형** | 20% | 35% | 25% | 15% | 5% | 55% |
| **적극투자형** | 25% | 45% | 15% | 10% | 5% | 70% |
| **공격투자형** | 30% | 55% | 5% | 5% | 5% | 85% |

- **TAA (전술적 자산배분 틸트 — MACRO 4대 축 점수 결합)**
  - `growth`, `liquidity`, `credit`, `market_factor` 점수의 가중 조합으로 위험자산(주식) vs 안전자산(채권/현금성) 및 국내/해외 틸트(`±15%p` 상한)를 산출합니다.
  - 예: `liquidity < 0` (긴축) 시 현금성·단기채 비중 상향 및 주식 비중 하향, `growth > 0` & `credit > 0` 시 주식 하방 방어, `market_factor < 0` 시 공격적 베타 축소.
- **제약조건 및 정규화 엔진**
  1. `MP_raw = clip(SAA + TAA, 0, 100)` 후 합계 100.0% 정규화
  2. **IRP/DC 위험자산 70% 상한 제약**:
     - `account_type == "IRP/DC"`이고 `(국내주식 + 해외주식) > 70.0%`인 경우:
     - 주식 합계를 정확히 `70.0%`로 비례 축소(`국내주식`, `해외주식` 비율 유지)
     - 초과분(`excess = 주식합계 - 70.0%`)을 안전자산 버킷(`국내채권`, `해외채권`, `현금성`)에 기존 비중 비례로 재배분
     - UI에 **"IRP/DC 위험자산 70% 상한 자동 적용 (-X.X%p 조정)"** 알림 배지 표시
- **시각화**: SAA vs TAA(±%p) vs 최종 MP 분해 테이블, 스택 바/워터폴 차트, 위험자산·안전자산 도넛 차트

### Stage 4: AP (Actual Portfolio — 실제 ETF 매칭 엔진)

Stage 3의 MP 5개 버킷 비중과 선택된 모델 스코어 CSV(`etf_score_{모델유형}_latest.csv`)를 결합하여 실제 매수 가능한 ETF 포트폴리오를 구성합니다.

#### 4.1 5단계 ETF 매칭·필터링 파이프라인

1. **오류 종목 제외 (필수)**
   - `df["수집오류"].fillna("").str.strip() == ""` 조건으로 만기·오류 종목(`ETFBase HTTP 404` 등)을 사전 제외합니다.
2. **유효 스코어 필터**
   - `df["종합점수"].notna()` 조건으로 유효가중치비율 미달 종목을 제외합니다.
3. **5개 버킷 ↔ `그룹` 매핑 및 `현금성` 실제 ETF 매칭**
   - `현금성` 판별 정규식 (`CASH_ETF_PATTERN`):
     `r"머니마켓|MMF|초단기|CD금리|KOFR|단기자금|파킹"` (`한글종목약명` 또는 `기초지수명` 매칭)
   - 버킷별 후보 유니버스:
     | MP 버킷 | 필터 조건 | 대표 매칭 예시 (현행 `기본형` CSV 기준) |
     | :--- | :--- | :--- |
     | `국내주식` | `그룹 == "국내주식"` | `496080` TIGER 코리아밸류업, `445910` TIGER MKF배당귀족 |
     | `해외주식` | `그룹 == "해외주식"` | 해외주식 그룹 `종합점수` 최상위 종목 |
     | `국내채권` | `그룹 == "국내채권"` **AND NOT** `현금성 패턴` | 현금성 ETF를 제외한 국채·회사채·종합채권 ETF (버킷 중복 방지) |
     | `해외채권` | `그룹 == "해외채권"` | 해외채권 그룹 `종합점수` 최상위 종목 |
     | `현금성` | `그룹 == "국내채권"` **AND** `현금성 패턴` | `0043B0` TIGER 머니마켓액티브(83.72), `488770` KODEX 머니마켓액티브(78.35), `469830` SOL 초단기채권액티브(77.16) |
4. **`기초지수명` 중복 제거 (동일 지수 분산 원칙)**
   - 각 버킷 내에서 `["종합점수", "시가총액"]` 내림차순(`종합순위` 오름차순)으로 정렬한 뒤, `drop_duplicates(subset=["기초지수명"], keep="first")`를 적용합니다.
   - 예: `코리아 밸류업 지수` 추종 ETF가 다수 존재할 때 가장 점수가 높은 1개 운용사 상품만 편입하여 동일 지수 중복을 원천 차단합니다.
5. **버킷별 Top-N 선정 및 최종 비중 배분**
   - 비중이 `> 0%`인 각 버킷에서 상위 `N`개(기본 `N=2`, `현금성`은 기본 `N=1`, 사용자 조절 `1~5` 가능)를 선정합니다.
   - 버킷 내 종목 비중 배분 방식 선택: `종합점수 비례 가중`(기본) 또는 `동일 가중`
   - 최종 포트폴리오 비중 합계 = `100.0%` (소수점 반올림 보정 포함)

#### 4.2 AP 화면 구성 요소

- **포트폴리오 요약 KPI 카드**: 편입 ETF 종목 수, 가중평균 `종합점수`, 가중평균 `총보수`(%), 가중평균 `변동성`(%), 가중평균 `MDD`(%), 위험자산 비중(%)
- **최종 편입 ETF 테이블**:
  - 표시 컬럼: `버킷`, `단축코드`, `한글종목약명`, `운용사`, `기초지수명`, `모델유형`, `종합점수`, `종합순위`(`종합순위`/`그룹종목수`), `점수_수익성`, `점수_안정성`, `점수_효율성`, `점수_유동성`, `점수_분산도`, `총보수`, `시가총액`, `포트폴리오비중(%)`
- **포트폴리오 분석 차트**:
  - 버킷별/종목별 비중 트리맵(Treemap) 또는 선버스트(Sunburst)
  - 포트폴리오 가중평균 5개 평가영역(`점수_수익성`~`점수_분산도`) 레이더 차트
- **내보내기 및 연동**:
  - 최종 AP 포트폴리오 **Excel 호환 UTF-8 BOM(`\ufeff`) CSV 다운로드** (`dcc.send_string`), `한글종목약명` 클릭 시 네이버증권 아웃링크(`https://stock.naver.com/domestic/stock/{단축코드}/price`)
  - **`[선택 버킷 Top 3 비교하기 →]`**: 선택 버킷(`현금성` → `국내채권` 자동 매핑 포함)의 상위 3개 후보를 `store-compare-request`에 기록하고 Tab 6(1×3 비교 분석)으로 원클릭 이동
  - 반올림 잔차는 안전자산 슬롯(`현금성` → `국내채권` → `해외채권`)에 보정하여 IRP/DC 위험자산 `70.00%` 상한을 엄격 보장

### Stage 5: ETF 랭킹 순위표 (기존 ETF Score 대시보드 통합)

- **성능·일관성 가드**: 활성 탭(`tab-ranking`) 지연 로딩(`no_update`), `store-gbi-model` 기반 `"AUTO"` 모델 연동, `수집오류` 기본 제외(`수집오류 종목 포함` 토글 기본 OFF)
- **자산군별 1위 ETF 4열 카드**: 선택된 모델 기준 `국내주식형`, `해외주식형`, `국내채권형`, `해외채권형` 1위 종목 카드(종합점수, 12M 수익률, 시가총액, 네이버증권 링크)
- **26개 지정 컬럼 순위표 & CSV 다운로드**: 좌측 2열(`종합순위`, `한글종목명`) `position: sticky` 고정, `한글종목명` 네이버증권 아웃링크, 서버 측 필터 직접 적용 기반 **Excel 호환 UTF-8 BOM(`\ufeff`) CSV 다운로드**

### Stage 6: ETF 비교 분석 (1×3 병렬 비교)

- **성능·일관성 가드**: 활성 탭(`tab-compare`) 지연 로딩(`no_update`), `store-gbi-model` `"AUTO"` 연동 및 Tab 4 `store-compare-request` 원클릭 Top 3 수신, `수집오류` 제외
- **핵심 6대 지표 요약 비교표**: 1×3 카드 상단에 `종합점수`, `종합순위`, `총보수(%)`, `수익률_12개월(%)`, `변동성(%)`, `샤프지수` 요약 비교표 배치 (Colab·모바일 가독성 최적화)
- **1×3 비교 카드 & 병렬 실시간 조회**:
  1. 종목 헤더(네이버증권 아웃링크) 및 3대 KPI(`종합순위`, `종합점수`, `순위퍼센트`)
  2. 5개 평가영역 점수 레이다 차트
  3. 최근 1년 주가 추이 차트 + 보유종목 TOP 10 표 (`market_api.fetch_compare_market_data`: `ThreadPoolExecutor(max_workers=6)` 병렬 조회, `requests.Session` 재사용, 타임아웃 `3.5s`, `OrderedDict` 최대 256엔트리 스레드 안전 LRU 캐시 — 정상 응답만 3600초 캐싱, 빈/실패 응답 미캐싱)
  4. 멀티팩터 기초 데이터 16개 지표 표

---

## 6. 신규 패키지 디렉토리 설계 (기존 코드 무수정)

```text
MultiFactorETF/                  # 신규 패키지 (3줄 API 엔트리포인트)
├── __init__.py                  # get_dashboard() 노출
├── data_loader.py               # GitHub Raw -> local output/latest -> fallback_data 로더
├── dashboard/
│   ├── __init__.py
│   ├── app.py                   # DashboardApp (통합 6탭 Dash 앱 조립, Colab/로컬 자동 감지 run())
│   ├── layout.py                # 통합 6개 탭 UI 및 각 탭 우측 상단 공통 이동 바
│   ├── callbacks.py             # Stage 1~4 (GBI · MACRO · MP · AP) 콜백
│   ├── callbacks_score.py       # Stage 5~6 (ETF 랭킹 순위표 · 1×3 비교 분석) 콜백
│   └── market_api.py            # 네이버 증권 1년 시세 · 보유종목 TOP 10 캐시 조회 모듈
├── engine/
│   ├── __init__.py
│   ├── gbi.py                   # Stage 1 GBI 입력 처리 · 4문항 서베이 · 모델 매핑
│   ├── mp_engine.py             # Stage 3 MP(SAA + TAA + IRP/DC 70% 상한) 엔진
│   └── ap_engine.py             # Stage 4 AP 실제 ETF 매칭 · 매수주수 · KPI 엔진
└── fallback_data/               # 오프라인/단독 실행용 내장 스냅샷
    ├── macro_latest.json
    ├── etf_score_기본형_latest.csv
    ├── etf_score_공격형_latest.csv
    ├── etf_score_안정형_latest.csv
    └── etf_score_장기형_latest.csv

scripts/
├── macro_generation_prompt.md   # Gemini 검색 기반 macro_latest.json 원샷 생성 프롬프트
└── validate_macro.py            # macro_latest.json 스키마 자동 검증 CLI 스크립트
examples/
└── run_dashboard_demo.py        # 3줄 실행 데모 스크립트
tests/
├── test_engines.py              # 데이터 로더 · GBI/MP/AP 엔진 · macro 스키마 검증 테스트
└── test_dashboard.py            # Dash UI · 프리셋 · CSV 다운로드 E2E 테스트
```

> **주의**: 기존 `etf_multifactor/`, `run_batch.py`, `dashboard_app.py`는 일체 수정하지 않으며, `output/latest/`는 기존 배치 파이프라인 출력물과 `macro_latest.json`의 공유 정적 아티팩트 경로로만 참조합니다.
