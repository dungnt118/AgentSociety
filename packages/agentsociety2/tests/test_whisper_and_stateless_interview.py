"""Tests cho Can thiệp Thì thầm (WhisperStep) & Phỏng vấn Chỉ đọc 0-Byte (INV-H07)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agentsociety2.society.interview import (
    ANTI_ANTHROPOMORPHISM_SAFETY_NOTICE_VI,
    compute_agent_dir_sha256,
    interview_agent_readonly,
)
from agentsociety2.society.models import StepsConfig, WhisperStep
from agentsociety2.society.whisper import (
    apply_whisper_to_agent_workspace,
    list_whisper_events,
)


class _StubInterviewClient:
    def __init__(self, model_name: str = "gpt-6-luna") -> None:
        self.model_name = model_name
        self.calls: int = 0

    async def call(self, **kwargs: Any) -> Any:
        self.calls += 1
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="Tôi thấy nút nộp đơn quay vòng nên hơi sốt ruột [ep_001], nhưng vẫn ghi nhận ý nghĩ thận trọng [m_00000000_000001]."
                    ),
                    finish_reason="stop",
                )
            ]
        )


def _seed_agent_workspace(run_dir: Path, agent_id: int = 1) -> Path:
    ag_dir = run_dir / "agents" / f"agent_{agent_id:04d}"
    mem_dir = ag_dir / "memory"
    mem_dir.mkdir(parents=True, exist_ok=True)
    (ag_dir / "AGENT.json").write_text(
        json.dumps(
            {
                "id": agent_id,
                "name": "Lê Thị An",
                "current_time": "2026-06-15T10:00:00+07:00",
                "profile": {
                    "id": agent_id,
                    "name": "Lê Thị An",
                    "role_title": "Lễ tân Tòa A",
                    "identity_spec": {
                        "l1": {"personality": {"agreeableness": 0.42}, "trust_baseline": 0.4}
                    },
                },
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (mem_dir / "identity_l2.json").write_text(
        json.dumps({"active_concerns": ["Lỗi màn hình xử lý đơn"]}),
        encoding="utf-8",
    )
    (mem_dir / "episodes.jsonl").write_text(
        json.dumps(
            {
                "id": "ep_001",
                "step_index": 2,
                "time": "2026-06-15T09:15:00+07:00",
                "type": "observation",
                "importance": 0.85,
                "text": "Màn hình Nộp đơn trên cổng QLTN quay vòng và báo lỗi 500 khiến tôi sốt ruột.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    (mem_dir / "reflections.jsonl").write_text(
        json.dumps(
            {
                "id": "ref_00001",
                "depth": 1,
                "step_index": 3,
                "sim_time": "2026-06-15T09:30:00+07:00",
                "importance": 0.9,
                "text": "Khi cổng web kẹt quá 2 lần nên chuyển sang gọi bộ phận hỗ trợ.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return ag_dir


def test_whisper_step_model_and_workspace_injection(tmp_path: Path) -> None:
    cfg = StepsConfig(
        start_t="2026-06-15T08:00:00+07:00",
        steps=[
            WhisperStep(
                target_agent_ids=[1],
                thought="Mình nghi hôm nay cổng thanh toán dễ nghẽn vào giờ cao điểm.",
                poignancy=0.9,
                branch_label="cf_payment_caution",
            )
        ],
    )
    assert isinstance(cfg.steps[0], WhisperStep)

    ag_dir = _seed_agent_workspace(tmp_path, agent_id=1)
    rec = apply_whisper_to_agent_workspace(
        tmp_path,
        1,
        cfg.steps[0].thought,
        poignancy=0.9,
        sim_time="2026-06-15T10:15:00+07:00",
        branch_label="cf_payment_caution",
    )
    assert rec.episode_id is not None

    eps_text = (ag_dir / "memory" / "episodes.jsonl").read_text(encoding="utf-8")
    assert "whisper_intervention" in eps_text
    assert "cổng thanh toán" in eps_text

    events = list_whisper_events(tmp_path)
    assert len(events) == 1
    assert events[0]["branch_label"] == "cf_payment_caution"


@pytest.mark.asyncio
async def test_stateless_interview_10_questions_zero_byte_mutation(tmp_path: Path) -> None:
    ag_dir = _seed_agent_workspace(tmp_path, agent_id=1)
    apply_whisper_to_agent_workspace(
        tmp_path,
        1,
        "Có lẽ lát nữa mình sẽ kiểm tra lại phản hồi từ lễ tân.",
        sim_time="2026-06-15T10:15:00+07:00",
    )

    sha_before = compute_agent_dir_sha256(ag_dir)
    questions = [f"Câu hỏi số {i}: vì sao bạn phản ứng với màn hình lỗi?" for i in range(1, 11)]
    stub = _StubInterviewClient()

    res = await interview_agent_readonly(
        tmp_path,
        1,
        questions,
        readonly=True,
        top_k_memories=30,
        llm_client=stub,
        model_name="gpt-6-luna",
        llm_role="behavior",
        verify_zero_mutation=True,
    )
    sha_after = compute_agent_dir_sha256(ag_dir)

    assert sha_before == sha_after
    assert res.zero_mutation_verified is True
    assert res.workspace_sha256_before == sha_before
    assert res.workspace_sha256_after == sha_after
    assert len(res.turns) == 10
    assert stub.calls == 10
    assert res.safety_notice_vi == ANTI_ANTHROPOMORPHISM_SAFETY_NOTICE_VI
    assert res.recalled_count >= 1


@pytest.mark.asyncio
async def test_stateless_interview_rejects_mutable_mode(tmp_path: Path) -> None:
    _seed_agent_workspace(tmp_path, agent_id=1)
    with pytest.raises(ValueError, match="INV-H07"):
        await interview_agent_readonly(
            tmp_path,
            1,
            ["Bạn cảm thấy thế nào?"],
            readonly=False,
            llm_client=_StubInterviewClient(),
        )


def test_scientific_audit_extracts_dual_model_routing_and_whispers(tmp_path: Path) -> None:
    from agentsociety2.backend.services.urban_sim.experiments_lab import build_run_scientific_audit

    _seed_agent_workspace(tmp_path, agent_id=1)
    apply_whisper_to_agent_workspace(
        tmp_path,
        1,
        "Kiểm tra lại công nợ nước tháp Zen ZA giúp cư dân.",
        sim_time="2026-11-26T09:10:00+07:00",
        step_count=1,
        branch_label="g4_test_branch",
    )
    trace_dir = tmp_path / "trace"
    trace_dir.mkdir(parents=True, exist_ok=True)
    spans = [
        {
            "name": "llm.completion",
            "attributes": {
                "llm.role": "default",
                "llm.model": "gpt-6-luna",
                "llm.task_type": "react_tool_execution",
                "llm.dual_model_active": True,
            },
        },
        {
            "name": "llm.completion",
            "attributes": {
                "llm.role": "behavior",
                "llm.model": "gpt-6.1-terra",
                "llm.task_type": "questionnaire",
                "llm.dual_model_active": True,
            },
        },
        {
            "name": "llm.completion",
            "attributes": {
                "llm.role": "behavior",
                "llm.model": "gpt-6.1-terra",
                "llm.task_type": "reflection",
                "llm.dual_model_active": True,
            },
        },
    ]
    (trace_dir / "trace_00.jsonl").write_text(
        "\n".join(json.dumps(s, ensure_ascii=False) for s in spans) + "\n",
        encoding="utf-8",
    )

    audit = build_run_scientific_audit(tmp_path, force_refresh=True)
    dm = audit["dual_model_routing"]
    ws = audit["whispers_summary"]

    assert dm["dual_model_active"] is True
    assert dm["default_spans"] == 1
    assert dm["behavior_spans"] == 2
    assert dm["react_spans_total"] == 1
    assert dm["react_spans_on_default"] == 1
    assert dm["cpu_react_default_pct"] == 100.0
    assert dm["models_by_role"]["default"] == {"gpt-6-luna": 1}
    assert dm["models_by_role"]["behavior"] == {"gpt-6.1-terra": 2}
    assert ws["count"] == 1
    assert ws["items"][0]["branch_label"] == "g4_test_branch"


def test_whisper_endpoint_uses_valid_urbansim_run_step_count_fields() -> None:
    from agentsociety2.backend.services.urban_sim.db import UrbanSimRun

    run = UrbanSimRun(
        id="run_test_whisper_fields",
        project_id="proj_test",
        run_number=20,
        run_dir="/tmp/run_20",
        status="PAUSED",
        step_count=2,
        started_at="2026-11-30T04:00:00+00:00",
    )
    assert not hasattr(run, "current_sim_time")
    assert not hasattr(run, "current_step")
    assert int(run.step_count) == 2
    assert str(run.started_at).startswith("2026-11-30")


def test_scientific_audit_extracts_dual_model_routing_and_whispers(tmp_path: Path) -> None:
    from agentsociety2.backend.services.urban_sim.db import UrbanSimRun
    from agentsociety2.backend.services.urban_sim.experiments_lab import (
        build_run_scientific_audit,
    )

    _seed_agent_workspace(tmp_path, agent_id=1)
    trace_dir = tmp_path / "trace"
    trace_dir.mkdir(parents=True, exist_ok=True)
    trace_lines = [
        json.dumps(
            {
                "name": "llm.completion",
                "attributes": {
                    "llm.role": "default",
                    "llm.model": "gpt-6-luna",
                    "llm.task_type": "react_tool_execution",
                    "llm.dual_model_active": True,
                },
            }
        ),
        json.dumps(
            {
                "name": "llm.completion",
                "attributes": {
                    "llm.role": "behavior",
                    "llm.model": "gpt-6.1-terra",
                    "llm.task_type": "questionnaire",
                    "llm.dual_model_active": True,
                },
            }
        ),
    ]
    (trace_dir / "trace_01.jsonl").write_text("\n".join(trace_lines) + "\n", encoding="utf-8")
    apply_whisper_to_agent_workspace(
        tmp_path,
        1,
        "Kiểm tra kỹ hóa đơn nước căn hộ ZA12A01.",
        sim_time="2026-11-26T09:00:00+07:00",
        step_count=1,
        branch_label="g4_regression_test",
    )

    run_stub = UrbanSimRun(
        id="urbrun_test_001",
        project_id="proj_test",
        run_number=20,
        run_dir=str(tmp_path),
        step_count=1,
        total_steps=4,
    )
    assert run_stub.step_count == 1
    assert not hasattr(run_stub, "current_step")

    audit = build_run_scientific_audit(tmp_path, run=run_stub, force_refresh=True)
    dm = audit["dual_model_routing"]
    ws_sum = audit["whispers_summary"]

    assert dm["dual_model_active"] is True
    assert dm["default_spans"] == 1
    assert dm["behavior_spans"] == 1
    assert dm["react_spans_total"] == 1
    assert dm["react_spans_on_default"] == 1
    assert dm["cpu_react_default_pct"] == 100.0
    assert dm["models_by_role"]["default"]["gpt-6-luna"] == 1
    assert dm["models_by_role"]["behavior"]["gpt-6.1-terra"] == 1
    assert ws_sum["count"] == 1
    assert ws_sum["items"][0]["branch_label"] == "g4_regression_test"
