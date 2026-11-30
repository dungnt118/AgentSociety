"""Kiểm thử Reliability (TVD, Convergent/Divergent), AblationRunner, Harness & CLI (Gate G3)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from agentsociety2.evaluation.ablation import (
    AblationConfig,
    AblationRunner,
    AblationVariantSpec,
    compare_ablation_samples,
)
from agentsociety2.evaluation.cli import run_audit_run_cli
from agentsociety2.evaluation.reliability import (
    classify_convergent_divergent,
    compute_normalized_agreement,
    compute_tvd,
)
from agentsociety2.skills.analysis.harness.report_bundle import write_report_bundle
from agentsociety2.skills.analysis.harness.validators.distortion import (
    validate_distortion_audit,
)


def test_tvd_discrete_continuous_and_normalized_agreement():
    tvd_strong = compute_tvd({"a": 0.50, "b": 0.30, "c": 0.20}, {"a": 0.48, "b": 0.32, "c": 0.20})
    assert tvd_strong["tvd"] == pytest.approx(0.02, abs=1e-6)
    assert tvd_strong["band"] == "STRONG"

    tvd_weak = compute_tvd(
        np.array([0.1, 0.15, 0.2, 0.12, 0.18, 0.14]),
        np.array([0.85, 0.9, 0.88, 0.92, 0.87, 0.95]),
        num_bins=6,
    )
    assert tvd_weak["tvd"] > 0.30
    assert tvd_weak["band"] == "WEAK"

    norm_unverified = compute_normalized_agreement(0.68, None)
    assert norm_unverified["normalized_agreement"] is None
    assert norm_unverified["calibration_label"] == "UNVERIFIED_EXPLORATORY"

    norm_with_ceil = compute_normalized_agreement(0.68, 0.80, ceiling_source="Pilot Retest")
    assert norm_with_ceil["normalized_agreement"] == pytest.approx(0.85, abs=1e-4)


def test_convergent_vs_divergent_classifier():
    rng = np.random.default_rng(123)
    conv_rows = [
        {
            "mean_peak_stress": float(0.45 + 0.02 * rng.normal()),
            "channel_calls_count": float(2.0 + 0.1 * rng.normal()),
            "distortion_score": float(18.0 + 0.8 * rng.normal()),
        }
        for _ in range(10)
    ]
    res_conv = classify_convergent_divergent(conv_rows, seed=42)
    assert res_conv["classification"] == "CONVERGENT"
    assert res_conv["single_run_warning"] is False
    assert len(res_conv["scenario_distribution_map"]) == 1

    # Bimodal divergent runs (cluster 1 low-stress cooperative vs cluster 2 high-stress meltdown)
    div_rows = [
        {"mean_peak_stress": 0.22 + 0.01 * i, "channel_calls_count": 1.0, "distortion_score": 10.0}
        for i in range(5)
    ] + [
        {"mean_peak_stress": 0.88 + 0.01 * i, "channel_calls_count": 12.0, "distortion_score": 68.0}
        for i in range(5)
    ]
    res_div = classify_convergent_divergent(div_rows, seed=42)
    assert res_div["classification"] == "DIVERGENT"
    assert res_div["single_run_warning"] is True
    assert len(res_div["scenario_distribution_map"]) >= 2
    assert sum(c["probability"] for c in res_div["scenario_distribution_map"]) == pytest.approx(1.0, abs=1e-2)


def test_ablation_runner_statistics_and_budget_guard(tmp_path: Path):
    # Direct statistical test: significant difference vs decorative tie
    stat_sig = compare_ablation_samples(
        [0.92, 0.94, 0.90, 0.95, 0.93, 0.91],
        [0.42, 0.48, 0.45, 0.40, 0.46, 0.44],
        metric_name="recall_at_5",
        paired=True,
        n_permutations=2000,
        seed=42,
    )
    assert stat_sig.statistically_significant is True
    assert stat_sig.primary_p_value < 0.05
    assert stat_sig.cohens_d > 1.0
    assert stat_sig.cliffs_delta == pytest.approx(1.0, abs=1e-4)

    stat_tie = compare_ablation_samples(
        [0.50, 0.51, 0.49, 0.50, 0.52],
        [0.50, 0.50, 0.51, 0.49, 0.51],
        metric_name="noise",
        paired=False,
        n_permutations=1000,
        seed=42,
    )
    assert stat_tie.statistically_significant is False

    # AblationRunner with YAML & budget cap
    yaml_path = tmp_path / "ablation.yaml"
    yaml_path.write_text(
        """
name: Test Ablation Matrix
max_cost_usd: 0.25
seed: 42
n_permutations: 1000
variants:
  - variant_key: full
    pillar_name_vi: Full Model
    suite: A
    primary_metric: learning_score
    seeds: [1, 2, 3, 4, 5]
  - variant_key: no_reflection
    pillar_name_vi: Tắt Phản tư
    suite: A
    primary_metric: learning_score
    seeds: [1, 2, 3, 4, 5]
  - variant_key: no_iss_l2
    pillar_name_vi: Tắt ISS
    suite: A
    primary_metric: learning_score
    seeds: [1, 2, 3, 4, 5]
""".strip(),
        encoding="utf-8",
    )
    runner = AblationRunner.from_yaml(yaml_path)

    def _mock_exec(spec: AblationVariantSpec, seed: int) -> dict:
        base = 0.88 + 0.01 * (seed % 3)
        if spec.variant_key == "no_reflection":
            base = 0.35 + 0.01 * (seed % 3)
        return {"metrics": {"learning_score": base}, "cost_usd": 0.025}

    rep = runner.run(_mock_exec)
    assert rep.budget_stopped is True  # 0.25 cap reached after 10 runs (0.025 each)
    assert rep.total_spent_usd <= 0.26


def test_harness_validator_report_bundle_and_cli_audit_run(tmp_path: Path, capsys):
    run_dir = tmp_path / "run_demo"
    (run_dir / "agents" / "agent_0001" / "memory").mkdir(parents=True)
    (run_dir / "agents" / "agent_0001" / "AGENT.json").write_text(
        json.dumps({"id": 1, "profile": {"full_name": "BQL Test", "role_title": "Giám đốc Dự án"}}),
        encoding="utf-8",
    )
    (run_dir / "agents" / "agent_0002" / "memory").mkdir(parents=True)
    (run_dir / "agents" / "agent_0002" / "AGENT.json").write_text(
        json.dumps({"id": 2, "profile": {"full_name": "Cư dân Test", "role_title": "Cư dân"}}),
        encoding="utf-8",
    )
    (run_dir / "urban_events.jsonl").write_text(
        json.dumps(
            {
                "seq": 1,
                "stream": "WEB",
                "agent_id": 1,
                "agent_name": "BQL Test",
                "action": "navigate_web_path",
                "ok": True,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/reports-center"},
            }
        )
        + "\n",
        encoding="utf-8",
    )

    out_json = tmp_path / "out_audit.json"
    out_html = tmp_path / "out_audit.html"
    code = run_audit_run_cli(
        [str(run_dir), "--output-json", str(out_json), "--output-html", str(out_html)]
    )
    assert code == 0
    _ = capsys.readouterr()
    assert out_json.is_file()
    assert out_html.is_file()
    assert "UNVERIFIED_EXPLORATORY" in out_html.read_text(encoding="utf-8")

    # Validator check
    val_res = validate_distortion_audit(run_dir)
    assert val_res.status == "PASS"

    # Harness write_report_bundle integration
    ws = tmp_path / "ws"
    ws.mkdir()
    bundle = write_report_bundle(ws, "h1", run_dir=run_dir)
    assert bundle["scientific_audit_g3"] is not None
    assert Path(bundle["scientific_audit_g3"]).is_file()
    assert Path(bundle["scientific_audit_section_html"]).is_file()
    assert "UNVERIFIED_EXPLORATORY" in Path(bundle["report_context"]).read_text(encoding="utf-8")
