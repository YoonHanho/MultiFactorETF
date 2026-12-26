"""
Stage 1: GBI(Goal-Based Investing) 입력 처리, 4문항 간이 서베이 채점 및 스코어링 모델 자동 매핑.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

GOALS: tuple[str, ...] = ("자산증식", "목적자금 마련", "현금흐름/은퇴")
RISK_PROFILES: tuple[str, ...] = ("공격형", "중립형", "안정형")
HORIZONS: tuple[str, ...] = ("3년 미만", "3~7년", "7년 이상")
ACCOUNT_TYPES: tuple[str, ...] = ("일반계좌", "ISA/연금저축", "IRP/DC")

# 4문항 간이 서베이 정의 (문항별 1~3점, 총점 4~12점)
SURVEY_QUESTIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "max_mdd",
        "title": "Q1. 최대 감내 가능한 손실폭(MDD)",
        "options": [
            {"label": "-5% 이내 (원금 손실 최소화)", "score": 1},
            {"label": "-15% 이내 (중간 수준 변동성 감내)", "score": 2},
            {"label": "-25% 이상 감내 (고수익 추구)", "score": 3},
        ],
    },
    {
        "id": "fund_nature",
        "title": "Q2. 투자 자금의 성격",
        "options": [
            {"label": "생활비·단기 필수 대기 자금", "score": 1},
            {"label": "중기 목적자금 (주택·결혼·교육 등)", "score": 2},
            {"label": "장기 여유자금·은퇴 적립 자산", "score": 3},
        ],
    },
    {
        "id": "return_vs_safety",
        "title": "Q3. 수익 추구 vs 원금 보존 우선순위",
        "options": [
            {"label": "원금 보존이 최우선", "score": 1},
            {"label": "안정성과 수익성의 균형 추구", "score": 2},
            {"label": "변동성을 감수하더라도 기대수익 극대화", "score": 3},
        ],
    },
    {
        "id": "drawdown_reaction",
        "title": "Q4. 보유 포트폴리오 -15% 하락 시 대응",
        "options": [
            {"label": "추가 손실 방지를 위해 즉시 매도·현금화", "score": 1},
            {"label": "기존 자산배분 유지 및 리밸런싱 관찰", "score": 2},
            {"label": "저가 매수 기회로 판단하고 추가 매수", "score": 3},
        ],
    },
)


@dataclass(frozen=True)
class GBIProfile:
    """표준화된 GBI 투자자 프로파일."""

    goal: str = "자산증식"
    risk_profile: str = "중립형"
    horizon: str = "3~7년"
    amount_krw: int = 50_000_000
    account_type: str = "일반계좌"
    recommended_model: str = "기본형"

    @property
    def is_irp_dc(self) -> bool:
        return self.account_type == "IRP/DC"

    @property
    def prefer_income_default(self) -> bool:
        return self.goal == "현금흐름/은퇴"


def score_survey(answers: Mapping[str, int] | Sequence[int]) -> dict[str, Any]:
    """
    4문항 간이 서베이 응답을 채점하여 투자성향('안정형' | '중립형' | '공격형')을 산출합니다.

    Parameters
    ----------
    answers : Mapping[str, int] | Sequence[int]
        - dict 형태: {'max_mdd': 2, 'fund_nature': 3, 'return_vs_safety': 2, 'drawdown_reaction': 2}
          (또는 {'q1': 2, 'q2': 3, 'q3': 2, 'q4': 2})
        - list/tuple 형태: 4개 문항의 점수 시퀀스 (각 문항 1~3점)

    Returns
    -------
    dict[str, Any]
        total_score, max_score, risk_profile, rationale
    """
    question_ids = [q["id"] for q in SURVEY_QUESTIONS]

    if isinstance(answers, Mapping):
        scores: list[int] = []
        for idx, qid in enumerate(question_ids, start=1):
            if qid in answers:
                val = int(answers[qid])
            elif f"q{idx}" in answers:
                val = int(answers[f"q{idx}"])
            else:
                raise ValueError(f"서베이 응답에 문항 '{qid}'(또는 'q{idx}')이 누락되었습니다.")
            scores.append(val)
    else:
        scores = [int(v) for v in answers]
        if len(scores) != 4:
            raise ValueError(f"4문항 서베이 응답은 정확히 4개여야 합니다 (입력: {len(scores)}개).")

    for idx, s in enumerate(scores, start=1):
        if not (1 <= s <= 3):
            raise ValueError(f"Q{idx} 점수는 1~3 범위여야 합니다 (입력: {s}).")

    total = sum(scores)
    if total <= 6:
        risk_profile = "안정형"
        rationale = f"총점 {total}/12점: 원금 보존과 하방 방어를 최우선으로 하는 안정형 성향입니다."
    elif total <= 9:
        risk_profile = "중립형"
        rationale = f"총점 {total}/12점: 수익과 위험의 균형을 추구하는 중립형 성향입니다."
    else:
        risk_profile = "공격형"
        rationale = f"총점 {total}/12점: 변동성을 감내하고 적극적 자산증식을 추구하는 공격형 성향입니다."

    return {
        "total_score": total,
        "max_score": 12,
        "risk_profile": risk_profile,
        "rationale": rationale,
    }


def recommend_scoring_model(
    risk_profile: str,
    horizon: str = "3~7년",
    goal: str = "자산증식",
) -> str:
    """
    GBI 조건에 따른 멀티팩터 스코어링 모델을 자동 매핑합니다.

    매핑 규칙:
    - 공격형 -> '공격형'
    - 안정형 -> '안정형'
    - 7년 이상 & (중립형 또는 자산증식) -> '장기형'
    - 그 외 -> '기본형'
    """
    if risk_profile not in RISK_PROFILES:
        raise ValueError(f"지원하지 않는 risk_profile입니다: '{risk_profile}' (가능: {RISK_PROFILES})")
    if horizon not in HORIZONS:
        raise ValueError(f"지원하지 않는 horizon입니다: '{horizon}' (가능: {HORIZONS})")
    if goal not in GOALS:
        raise ValueError(f"지원하지 않는 goal입니다: '{goal}' (가능: {GOALS})")

    if risk_profile == "공격형":
        return "공격형"
    if risk_profile == "안정형":
        return "안정형"
    if horizon == "7년 이상" and (risk_profile == "중립형" or goal == "자산증식"):
        return "장기형"
    return "기본형"


def build_gbi_profile(
    goal: str = "자산증식",
    risk_profile: str = "중립형",
    horizon: str = "3~7년",
    amount_krw: int = 50_000_000,
    account_type: str = "일반계좌",
) -> GBIProfile:
    """GBI 입력을 검증하고 추천 스코어링 모델이 포함된 GBIProfile을 생성합니다."""
    if goal not in GOALS:
        raise ValueError(f"지원하지 않는 goal입니다: '{goal}' (가능: {GOALS})")
    if risk_profile not in RISK_PROFILES:
        raise ValueError(f"지원하지 않는 risk_profile입니다: '{risk_profile}' (가능: {RISK_PROFILES})")
    if horizon not in HORIZONS:
        raise ValueError(f"지원하지 않는 horizon입니다: '{horizon}' (가능: {HORIZONS})")
    if account_type not in ACCOUNT_TYPES:
        raise ValueError(f"지원하지 않는 account_type입니다: '{account_type}' (가능: {ACCOUNT_TYPES})")
    if int(amount_krw) <= 0:
        raise ValueError(f"투자금액(amount_krw)은 0보다 커야 합니다 (입력: {amount_krw}).")

    model = recommend_scoring_model(risk_profile=risk_profile, horizon=horizon, goal=goal)
    return GBIProfile(
        goal=goal,
        risk_profile=risk_profile,
        horizon=horizon,
        amount_krw=int(amount_krw),
        account_type=account_type,
        recommended_model=model,
    )
