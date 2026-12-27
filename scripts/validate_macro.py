import json
import sys
from pathlib import Path

REQUIRED_AXES = {
    "growth": ["us_10y_2y", "ism_mfg_pmi", "initial_jobless_claims", "copper_gold_rs"],
    "liquidity": ["us_10y_bei", "us_10y_tips_real_yield", "dxy", "fed_rate_net_liquidity"],
    "credit": ["us_hy_oas", "vix_vix3m", "sp500_above_200ma", "tlt_vs_spy_3m"],
    "market_factor": ["sp500_kospi_200ma_disparity", "mtum_iwm_3m", "usmv_qual_3m", "vlue_ytd"],
}
VALID_SIGNALS = {"positive", "neutral", "negative", "defensive"}


def validate_macro(path: str) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))

    assert data.get("schema_version") == "1.0", "schema_version must be '1.0'"
    assert isinstance(data.get("as_of_date"), str) and len(data["as_of_date"]) == 10, "Invalid as_of_date"
    assert isinstance(data.get("regime_label"), str) and data["regime_label"].strip(), "Empty regime_label"
    assert isinstance(data.get("regime_summary"), list) and len(data["regime_summary"]) == 3, "regime_summary must have 3 items"

    axes = data.get("axes", {})
    assert set(axes.keys()) == set(REQUIRED_AXES.keys()), f"Axes mismatch: {set(axes.keys())}"

    for axis_key, expected_ids in REQUIRED_AXES.items():
        axis = axes[axis_key]
        score = axis.get("score")
        assert isinstance(score, (int, float)) and -2.0 <= score <= 2.0, f"{axis_key} score out of range: {score}"

        indicators = axis.get("indicators", [])
        actual_ids = [ind.get("id") for ind in indicators]
        assert actual_ids == expected_ids, f"{axis_key} indicator ids mismatch: {actual_ids}"

        for ind in indicators:
            assert isinstance(ind.get("value"), (int, float)), f"{ind['id']} value must be numeric"
            assert isinstance(ind.get("value_display"), str) and ind["value_display"], f"{ind['id']} missing value_display"
            assert ind.get("signal") in VALID_SIGNALS, f"{ind['id']} invalid signal: {ind.get('signal')}"

    print(f"[OK] {path} 검증 통과 (기준일: {data['as_of_date']}, 국면: {data['regime_label']})")


if __name__ == "__main__":
    validate_macro(sys.argv[1] if len(sys.argv) > 1 else "output/latest/macro_latest.json")
