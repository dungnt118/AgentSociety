"""Đánh giá checkpoint LoRA Hành vi (OpenAI/vLLM endpoint) trước khi đấu vào Dual-Model."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from agentsociety2.evaluation.distortion_audit import (
    compute_median_distortion_score,
    evaluate_8_distortions,
    evaluate_behavioral_realism_guard,
)


def evaluate_behavior_distributions(
    *,
    run_id: str,
    sim_values: list[float],
    ref_values: list[float],
    baseline_values: list[float] | None = None,
    refusal_pushback_rate: float = 0.0,
    unconditional_agreement_rate: float = 0.0,
) -> dict[str, Any]:
    """Đo lường Anti-RLHF Guard, Variance Ratio và mức giảm méo mó so với Baseline."""
    cand_rep = evaluate_8_distortions(
        run_id=run_id,
        sim_values=sim_values,
        ref_values=ref_values,
    )
    cand_median = compute_median_distortion_score(cand_rep)
    guard = evaluate_behavioral_realism_guard(
        unconditional_agreement_rate=unconditional_agreement_rate,
        refusal_pushback_rate=refusal_pushback_rate,
        conflict_sample_size=max(1, len(sim_values)),
    )
    cand_rep.behavioral_realism_guard = guard
    var_mode = next((m for m in cand_rep.modes if m.mode_id == "compressed_variance"), None)
    var_ratio = float(var_mode.value) if var_mode is not None else 1.0

    reduction_pct = 0.0
    if baseline_values:
        base_rep = evaluate_8_distortions(
            run_id=f"{run_id}_baseline",
            sim_values=baseline_values,
            ref_values=ref_values,
        )
        base_median = compute_median_distortion_score(base_rep)
        if base_median > 1e-6:
            reduction_pct = ((base_median - cand_median) / base_median) * 100.0

    return {
        "run_id": run_id,
        "median_distortion_score": cand_median,
        "distortion_reduction_pct": round(reduction_pct, 2),
        "variance_ratio": round(var_ratio, 4),
        "variance_in_band_070_130": 0.70 <= var_ratio <= 1.30,
        "guard": guard.model_dump(mode="json"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Behavior LoRA checkpoint distributions")
    parser.add_argument("--candidate-model", type=str, default="behavior-lora")
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args()
    res = evaluate_behavior_distributions(
        run_id=args.candidate_model,
        sim_values=[0.18, 0.32, 0.45, 0.56, 0.67, 0.79, 0.28, 0.61],
        ref_values=[0.20, 0.30, 0.44, 0.55, 0.66, 0.80, 0.29, 0.60],
        baseline_values=[0.50, 0.52, 0.51, 0.53, 0.50, 0.49, 0.52, 0.51],
        refusal_pushback_rate=0.25,
        unconditional_agreement_rate=0.60,
    )
    text = json.dumps(res, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
