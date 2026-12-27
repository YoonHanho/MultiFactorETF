# `macro_latest.json` 원샷 생성 프롬프트 (Gemini 검색 기반)

> **용도**: 대시보드 런타임 내부에서 LLM API를 호출하지 않고, 관리자가 주기적으로 Gemini(웹 검색 활성화)에 아래 프롬프트를 입력해 최신 `output/latest/macro_latest.json`을 생성·갱신하기 위한 표준 프롬프트입니다.
>
> **갱신 절차**:
> 1. 아래 프롬프트 블록을 복사해 Gemini에 입력하여 JSON 결과를 생성합니다.
> 2. 결과를 `output/latest/macro_latest.json` 및 `MultiFactorETF/fallback_data/macro_latest.json`에 저장합니다.
> 3. `python scripts/validate_macro.py output/latest/macro_latest.json` 및 `pytest tests -v`로 스키마를 검증합니다.

---

```text
오늘 기준 최신 글로벌·국내 금융시장 데이터를 검색하여 아래 스키마와 100% 동일한 `macro_latest.json`을 생성해 주세요.

[엄격 규칙]
1. 출력은 순수 JSON 코드 블록 하나만 반환하세요.
2. `schema_version`은 "1.0", `as_of_date`는 오늘 날짜(YYYY-MM-DD)로 설정하세요.
3. `axes`의 4개 키(`growth`, `liquidity`, `credit`, `market_factor`)와 하위 16개 지표의 `id`, `name`, `unit`은 아래 템플릿과 토씨 하나 틀리지 않게 유지하세요.
4. 각 축 `score`는 주식·위험자산 우호도 기준 `-2.0`(강한 긴축/수축/Risk-Off) ~ `+2.0`(강한 확장/완화/Risk-On) 사이의 소수점 둘째 자리 실수로 산출하세요.
5. 각 지표의 `signal`은 반드시 `"positive"`, `"neutral"`, `"negative"`, `"defensive"` 중 하나만 사용하세요.
6. `regime_summary`는 최신 수치를 인용한 한국어 3줄 해설 배열(길이 3)로 작성하세요.
7. `value`는 반드시 숫자(float)여야 하며(문자열·null 금지), 복합 지표(`구리/금`, `연준 기준금리/순유동성`, `S&P500·KOSPI`, `MTUM·IWM`, `USMV·QUAL`)는 기존 대표 수치 기준을 따르고 전체 내용은 `value_display`에 표기하세요.

[수집 대상 16개 지표 ID 및 기준]
- growth: `us_10y_2y`(US 10Y-2Y %), `ism_mfg_pmi`(최근 발표 ISM 제조업 PMI), `initial_jobless_claims`(미국 신규실업수당청구 만 건), `copper_gold_rs`(구리 $/lb ÷ 금 $/oz 비율)
- liquidity: `us_10y_bei`(US 10Y BEI %), `us_10y_tips_real_yield`(US 10Y TIPS 실질금리 %), `dxy`(달러인덱스), `fed_rate_net_liquidity`(기준금리 범위 / 연준 순유동성 $T)
- credit: `us_hy_oas`(US HY OAS %), `vix_vix3m`(VIX/VIX3M 비율), `sp500_above_200ma`(S&P500 200일선 상회 종목 비율 %), `tlt_vs_spy_3m`(TLT 3M 수익률 - SPY 3M 수익률 %p)
- market_factor: `sp500_kospi_200ma_disparity`(S&P500·KOSPI 200일선 이격도, value는 S&P500 기준), `mtum_iwm_3m`(MTUM·IWM 3M 수익률, value는 MTUM 기준), `usmv_qual_3m`(USMV·QUAL 3M 수익률, value는 USMV 기준), `vlue_ytd`(VLUE YTD 수익률 %)

[출력 JSON 템플릿 (형식 참조용 — 날짜·수치·해설은 반드시 오늘 최신 검색 데이터로 전부 교체)]
{
  "schema_version": "1.0",
  "as_of_date": "2026-12-26",
  "regime_label": "Late-Cycle Tightening (경기 후반부 긴축)",
  "regime_summary": [
    "실물·경기 축(+1.00)은 ISM 제조업 PMI(55.4) 확장과 견조한 고용(신규실업수당청구 18.1만 건), 구리 강세에 힘입어 양호한 성장 흐름을 유지하고 있습니다.",
    "반면 유동성·금리 축(-1.13)은 높은 US 10Y TIPS 실질금리(2.86%)와 강달러(DXY 106.06), 긴축적 기준금리(4.00~4.25%)로 인해 자산 밸류에이션에 뚜렷한 하방 압력을 가하고 있습니다.",
    "신용 스프레드(HY OAS 3.55%)는 안정적(+0.38)이나 모멘텀 약화(MTUM -12.76%)와 가치·저변동 강세(VLUE YTD +36.77%, USMV +5.49%)가 교차하고 있어, 방어적 퀄리티·가치 중심의 균형 자산배분이 유효한 국면입니다."
  ],
  "axes": {
    "growth": {
      "label": "성장·실물 경기 (Growth)",
      "score": 1.0,
      "signal": "Expansion",
      "indicators": [
        {
          "id": "us_10y_2y",
          "name": "US 10Y-2Y 장단기 금리차",
          "value_display": "0.19%",
          "value": 0.19,
          "unit": "%",
          "signal": "positive"
        },
        {
          "id": "ism_mfg_pmi",
          "name": "ISM 제조업 PMI",
          "value_display": "55.4",
          "value": 55.4,
          "unit": "pt",
          "signal": "positive"
        },
        {
          "id": "initial_jobless_claims",
          "name": "신규실업수당청구",
          "value_display": "18.1만 건",
          "value": 18.1,
          "unit": "만 건",
          "signal": "positive"
        },
        {
          "id": "copper_gold_rs",
          "name": "구리/금 상대강도",
          "value_display": "구리 $5.46/lb·금 $3,631/oz",
          "value": 0.001504,
          "unit": "ratio",
          "signal": "neutral"
        }
      ]
    },
    "liquidity": {
      "label": "유동성·금리 (Liquidity)",
      "score": -1.13,
      "signal": "Tightening",
      "indicators": [
        {
          "id": "us_10y_bei",
          "name": "US 10Y BEI 기대인플레이션",
          "value_display": "2.17%",
          "value": 2.17,
          "unit": "%",
          "signal": "neutral"
        },
        {
          "id": "us_10y_tips_real_yield",
          "name": "US 10Y TIPS 실질금리",
          "value_display": "2.86%",
          "value": 2.86,
          "unit": "%",
          "signal": "negative"
        },
        {
          "id": "dxy",
          "name": "달러인덱스 DXY",
          "value_display": "106.06",
          "value": 106.06,
          "unit": "pt",
          "signal": "negative"
        },
        {
          "id": "fed_rate_net_liquidity",
          "name": "연준 기준금리/순유동성",
          "value_display": "4.00~4.25% / $5.89T",
          "value": 5.89,
          "unit": "$T",
          "signal": "negative"
        }
      ]
    },
    "credit": {
      "label": "신용·리스크 선호 (Credit)",
      "score": 0.38,
      "signal": "Stable",
      "indicators": [
        {
          "id": "us_hy_oas",
          "name": "US HY OAS",
          "value_display": "3.55%",
          "value": 3.55,
          "unit": "%",
          "signal": "positive"
        },
        {
          "id": "vix_vix3m",
          "name": "VIX/VIX3M 기간구조",
          "value_display": "0.82",
          "value": 0.82,
          "unit": "ratio",
          "signal": "positive"
        },
        {
          "id": "sp500_above_200ma",
          "name": "시장 폭 S&P500 200일선 상회",
          "value_display": "58.25%",
          "value": 58.25,
          "unit": "%",
          "signal": "neutral"
        },
        {
          "id": "tlt_vs_spy_3m",
          "name": "TLT vs SPY 3M 상대강도",
          "value_display": "+5.16%p",
          "value": 5.16,
          "unit": "%p",
          "signal": "defensive"
        }
      ]
    },
    "market_factor": {
      "label": "시장·팩터 모멘텀 (Market & Factor)",
      "score": -0.38,
      "signal": "Defensive Rotation",
      "indicators": [
        {
          "id": "sp500_kospi_200ma_disparity",
          "name": "S&P500·KOSPI 200일선 이격도",
          "value_display": "+0.57%/+2.45%",
          "value": 0.57,
          "unit": "%",
          "signal": "neutral"
        },
        {
          "id": "mtum_iwm_3m",
          "name": "MTUM·IWM 3M",
          "value_display": "-12.76%/-5.70%",
          "value": -12.76,
          "unit": "%",
          "signal": "negative"
        },
        {
          "id": "usmv_qual_3m",
          "name": "USMV·QUAL 3M",
          "value_display": "+5.49%/-1.61%",
          "value": 5.49,
          "unit": "%",
          "signal": "defensive"
        },
        {
          "id": "vlue_ytd",
          "name": "VLUE YTD",
          "value_display": "+36.77%",
          "value": 36.77,
          "unit": "%",
          "signal": "positive"
        }
      ]
    }
  }
}
```
