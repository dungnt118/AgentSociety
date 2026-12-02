"""Tests cho SubjectiveDecisionFrame, Calibrated Fallback, Impulse Binding Gate & Authentic Autonomy (Wave H1)."""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agentsociety2.agent.dual_model_router import (
    DualModelRouter,
    SubjectiveDecisionFrame,
    compute_persona_behavior_temperature,
    parse_subjective_decision_frame,
    render_subjective_impulse_directive,
)
from agentsociety2.agent.person import PersonAgent
from agentsociety2.agent.person_prompt import build_react_messages
from agentsociety2.agent.service_proxy import LLMClients, ServiceProxy
from agentsociety2.backend.services.urban_sim.compiler import build_urban_sim_base_rules
from agentsociety2.skills.experiment.models import split_agent_kwargs


class _DummyLLM:
    def __init__(self, model_name: str, response_text: str) -> None:
        self.model_name = model_name
        self.response_text = response_text
        self.calls: list[dict[str, Any]] = []

    async def call(self, **kwargs: Any) -> Any:
        self.calls.append(dict(kwargs))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.response_text), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=20, completion_tokens=15, total_tokens=35),
        )

    def take_token_stats(self) -> dict[str, dict[str, int]]:
        return {self.model_name: {"calls": len(self.calls), "input": 20 * len(self.calls), "output": 15 * len(self.calls)}}


@contextmanager
def _fake_span(spans: list[dict[str, Any]], name: str, attributes: dict[str, Any] | None = None):
    attrs = dict(attributes or {})
    spans.append({"name": name, "attributes": attrs})
    yield SimpleNamespace(name=name, attributes=attrs)


def test_persona_behavior_temperature_and_frame_parsing() -> None:
    t_calm = compute_persona_behavior_temperature(
        {"big_five": {"openness": 0.2, "neuroticism": 0.2}},
        None,
        {"stress": 0.1, "fatigue": 0.1},
    )
    t_tense = compute_persona_behavior_temperature(
        {"big_five": {"openness": 0.9, "neuroticism": 0.9}},
        None,
        {"stress": 0.9, "fatigue": 0.8},
    )
    assert 0.65 <= t_calm < t_tense <= 0.95

    raw_json = json.dumps(
        {
            "emotion_tag": "annoyed",
            "patience_remaining": 0.25,
            "chosen_impulse": "defer_later",
            "contradiction_triggered": "Hứa tự làm nhưng gặp lỗi màn hình nên muốn tạm hoãn",
            "inner_voice": "Màn hình báo lỗi 403 hai lần rồi, tôi tạm dừng để hỏi anh Minh trước.",
        },
        ensure_ascii=False,
    )
    frame = parse_subjective_decision_frame(
        f"```json\n{raw_json}\n```",
        behavioral_lane="calibrated_fallback",
        temperature_used=t_tense,
    )
    assert frame.emotion_tag == "annoyed"
    assert frame.patience_remaining == 0.25
    assert frame.chosen_impulse == "defer_later"
    assert frame.behavioral_lane == "calibrated_fallback"
    assert frame.temperature_used == t_tense
    assert "Màn hình báo lỗi" in frame.inner_voice

    directive = render_subjective_impulse_directive(frame)
    assert "QUYẾT ĐỊNH NỘI TÂM (RÀNG BUỘC)" in directive
    assert "KHÔNG bấm thử lại liên tiếp" in directive

    fallback_plain = parse_subjective_decision_frame(
        "Hôm nay công việc khá ổn, tôi sẽ kiểm tra hộp thư trước.",
        behavioral_lane="calibrated_fallback",
        temperature_used=0.72,
    )
    assert fallback_plain.chosen_impulse == "act_direct"
    assert "kiểm tra hộp thư" in fallback_plain.inner_voice


@pytest.mark.asyncio
async def test_calibrated_fallback_lane_keeps_dual_model_active_false() -> None:
    cpu = _DummyLLM("gpt-6-luna", '{"emotion_tag":"hesitant","patience_remaining":0.4,"chosen_impulse":"ask_colleague","inner_voice":"Hỏi đồng nghiệp trước."}')
    default_off_router = DualModelRouter(
        default_client=cpu,
        behavior_client=None,
        enable_dual_model_behavior=True,
    )
    assert default_off_router.behavioral_lane == "disabled"
    assert default_off_router.can_synthesize_subjective_stance is False

    router = DualModelRouter(
        default_client=cpu,
        behavior_client=None,
        enable_dual_model_behavior=True,
        allow_calibrated_fallback=True,
    )
    assert router.is_behavior_active is False
    assert router.behavioral_lane == "calibrated_fallback"
    assert router.can_synthesize_subjective_stance is True

    spans: list[dict[str, Any]] = []
    _, target = await router.acompletion(
        "subjective_stance",
        [{"role": "user", "content": "Cân nhắc bước tiếp theo"}],
        trace_span_fn=lambda name, attributes=None: _fake_span(spans, name, attributes),
    )
    assert target.role == "default"
    assert target.dual_model_active is False
    assert target.fallback_used is True
    assert target.behavioral_lane == "calibrated_fallback"
    assert target.recommended_temperature is not None
    assert "temperature" in cpu.calls[0]
    assert spans[0]["attributes"]["llm.behavioral_lane"] == "calibrated_fallback"

    # CPU task through DualModelRouter must tag llm.behavioral_lane="cpu_tool" (never "unknown")
    cpu_spans: list[dict[str, Any]] = []
    _, cpu_target = await router.acompletion(
        "react_tool_execution",
        [{"role": "user", "content": "Execute tool"}],
        trace_span_fn=lambda name, attributes=None: _fake_span(cpu_spans, name, attributes),
    )
    assert cpu_target.role == "default"
    assert cpu_spans[0]["attributes"]["llm.behavioral_lane"] == "cpu_tool"


def test_shared_replay_tape_persists_cursor_across_same_request_hash(tmp_path: Path) -> None:
    from agentsociety2.backend.services.urban_sim.reproducibility import (
        clear_shared_replay_tapes,
        get_shared_replay_tape,
    )

    clear_shared_replay_tapes()
    tape_file = tmp_path / "tape.jsonl"
    t_rec = get_shared_replay_tape(tape_file, run_dir=tmp_path)
    idx0 = t_rec.record(request_hash="h_same", model="gpt-6-luna", response_payload={"id": "r0"})
    idx1 = t_rec.record(request_hash="h_same", model="gpt-6-luna", response_payload={"id": "r1"})
    assert (idx0, idx1) == (0, 1)

    clear_shared_replay_tapes()
    # Two separate lookups via get_shared_replay_tape must advance cursor 0 -> 1 rather than resetting to 0
    r0 = get_shared_replay_tape(tape_file, run_dir=tmp_path).replay_next("h_same")
    r1 = get_shared_replay_tape(tape_file, run_dir=tmp_path).replay_next("h_same")
    assert r0["id"] == "r0"
    assert r1["id"] == "r1"
    clear_shared_replay_tapes()


@pytest.mark.asyncio
async def test_person_agent_synthesizes_decision_frame_and_writes_mind_pulse(tmp_path: Path) -> None:
    ws = tmp_path / "agent_0003"
    cpu = _DummyLLM(
        "gpt-6-luna",
        json.dumps(
            {
                "emotion_tag": "skeptical",
                "patience_remaining": 0.35,
                "chosen_impulse": "ask_colleague",
                "contradiction_triggered": "Ngại hỏi sếp nhưng vẫn muốn kiểm tra lại với đồng nghiệp",
                "inner_voice": "Để hỏi anh kỹ thuật cùng sảnh xem nút tạo phiếu nằm đâu trước khi nhắn CSKH.",
            },
            ensure_ascii=False,
        ),
    )
    proxy = ServiceProxy(
        env=None,
        llm=LLMClients(coder=cpu, default=cpu, behavior=None, dual_model_active=False),
        trace=None,
        replay=None,
        run_dir=tmp_path,
    )
    profile_in, cfg_in = split_agent_kwargs(
        3,
        {
            "id": 3,
            "name": "Lễ tân Lan",
            "role": "Lễ tân",
            "identity_spec": {
                "l0": {"big_five_anchor": {"openness": 0.6, "neuroticism": 0.7}},
                "l1": {
                    "contradictions": [
                        {
                            "stated": "Luôn tự tin xử lý ngay",
                            "actual_tendency": "Gặp màn hình lạ hay ngập ngừng hỏi đồng nghiệp",
                            "trigger": "Lỗi quyền hoặc nút ẩn",
                        }
                    ]
                },
            },
            "enable_dual_model_behavior": True,
            "enable_calibrated_behavioral_fallback": True,
            "behavioral_realism_mode": "authentic",
            "enable_todo_list": False,
        },
    )
    assert "behavioral_realism_mode" in cfg_in
    assert "behavioral_realism_mode" not in profile_in
    PersonAgent.create(ws, profile=profile_in, config=cfg_in)
    agent = await PersonAgent.from_workspace(ws, proxy)

    sim_t = datetime(2026, 6, 15, 9, 0, 0, tzinfo=UTC)
    agent._step_count = 1
    voice = await agent._synthesize_behavioral_stance(
        [{"action": "observe", "observation": "Màn hình báo 403 chưa được cấp quyền"}],
        sim_t,
    )
    assert "anh kỹ thuật" in voice
    assert isinstance(agent._step_decision_frame, SubjectiveDecisionFrame)
    assert agent._step_decision_frame.chosen_impulse == "ask_colleague"

    agent._step_behavioral_stance = voice
    agent._append_mind_pulse(
        t=sim_t,
        attention_narrowed=False,
        routine_disrupted=False,
        routine_disruption_reason="",
    )
    pulse_lines = (ws / "state" / "mind_pulses.jsonl").read_text(encoding="utf-8").splitlines()
    pulse = json.loads(pulse_lines[-1])
    assert pulse["chosen_impulse"] == "ask_colleague"
    assert pulse["emotion_tag"] == "skeptical"
    assert pulse["patience_remaining"] == 0.35
    assert pulse["behavioral_lane"] == "calibrated_fallback"


def test_authentic_base_rules_removes_robotic_coercion_and_preserves_prefix_cache() -> None:
    authentic = build_urban_sim_base_rules(
        project_name="MulberryLane",
        receptionist_id=3,
        has_support_channel=True,
        behavioral_realism_mode="authentic",
    )
    strict_qa = build_urban_sim_base_rules(
        project_name="MulberryLane",
        receptionist_id=3,
        has_support_channel=True,
        behavioral_realism_mode="strict_qa",
    )
    assert "KHÔNG kết thúc lượt chỉ bằng lời hứa" not in authentic
    assert "BẮT BUỘC quay lại Web thử nghiệm kiểm chứng" not in authentic
    assert "QUYẾT ĐỊNH NỘI TÂM" in authentic
    assert "KHÔNG kết thúc lượt chỉ bằng lời hứa" in strict_qa

    # INV-H02: Prefix Cache system message MUST stay byte-identical across agents
    m1 = build_react_messages(
        world_description="Khu đô thị",
        skill_catalog=[],
        activated_skill_content="",
        observations=[{"turn": 0, "action": "behavioral_stance", "observation": "Tạm hoãn"}],
        agent_json={"name": "Lan", "id": 3},
        base_rules_override=authentic,
    )
    m2 = build_react_messages(
        world_description="Khu đô thị",
        skill_catalog=[],
        activated_skill_content="",
        observations=[{"turn": 0, "action": "behavioral_stance", "observation": "Hành động trực tiếp"}],
        agent_json={"name": "Minh", "id": 9},
        base_rules_override=authentic,
    )
    assert m1[0]["content"] == m2[0]["content"]
