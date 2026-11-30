"""Unit & integration tests cho Kiến trúc Dual-Model CPU ↔ GPU, Anti-RLHF Guard và Open LoRA (Gate G4)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agentsociety2.agent.dual_model_router import (
    DualModelRouter,
    build_behavioral_realism_system_directive,
)
from agentsociety2.agent.service_proxy import LLMClients, ServiceProxy
from agentsociety2.config import config as cfg_mod
from agentsociety2.evaluation.distortion_audit import evaluate_behavioral_realism_guard


class _DummyClient:
    def __init__(self, model_name: str, role: str) -> None:
        self.model_name = model_name
        self.model_type = role
        self.calls: list[dict[str, Any]] = []
        self._stats = {model_name: {"calls": 0, "input": 10, "output": 5}}

    async def call(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        self._stats[self.model_name]["calls"] += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Phản hồi thực tế"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    def take_token_stats(self) -> dict[str, dict[str, int]]:
        out = dict(self._stats)
        self._stats = {}
        return out


@contextmanager
def _fake_trace_span(recorded: list[dict[str, Any]], name: str, attributes: dict[str, Any] | None = None):
    span = SimpleNamespace(name=name, attributes=dict(attributes or {}))
    recorded.append(span.attributes)
    yield span


def test_behavior_llm_safe_fallback_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENTSOCIETY_BEHAVIOR_LLM_MODEL", raising=False)
    monkeypatch.delenv("AGENTSOCIETY_BEHAVIOR_LLM_API_BASE", raising=False)
    monkeypatch.setenv("AGENTSOCIETY_LLM_MODEL", "gpt-6-luna")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_BASE", "https://example.invalid/v1")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_KEY", "sk-test")

    assert cfg_mod.is_behavior_llm_configured() is False
    base, key, model = cfg_mod.get_llm_connection("behavior")
    assert model == "gpt-6-luna"
    assert key == "sk-test"
    assert base == "https://example.invalid/v1"


def test_behavior_llm_explicit_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENTSOCIETY_LLM_MODEL", "gpt-6.2-sol")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_BASE", "https://cpu.invalid/v1")
    monkeypatch.setenv("AGENTSOCIETY_LLM_API_KEY", "sk-cpu")
    monkeypatch.setenv("AGENTSOCIETY_BEHAVIOR_LLM_MODEL", "qwen2.5-behavior-lora")
    monkeypatch.setenv("AGENTSOCIETY_BEHAVIOR_LLM_API_BASE", "http://vllm.local:8010/v1")
    monkeypatch.setenv("AGENTSOCIETY_BEHAVIOR_LLM_TEMPERATURE", "0.84")

    assert cfg_mod.is_behavior_llm_configured() is True
    base, _key, model = cfg_mod.get_llm_connection("behavior")
    assert model == "qwen2.5-behavior-lora"
    assert base == "http://vllm.local:8010/v1"
    assert abs(cfg_mod.get_behavior_llm_temperature() - 0.84) < 1e-6


@pytest.mark.asyncio
async def test_dual_model_router_cpu_vs_gpu_separation_and_trace() -> None:
    cpu = _DummyClient("gpt-6.2-sol", "default")
    gpu = _DummyClient("gpt-6-luna-behavior", "behavior")
    router = DualModelRouter(
        default_client=cpu,
        behavior_client=gpu,
        enable_dual_model_behavior=True,
    )
    spans: list[dict[str, Any]] = []

    def _span(name: str, attributes: dict[str, Any] | None = None):
        return _fake_trace_span(spans, name, attributes)

    # CPU task MUST stay on default even when Dual-Model is active
    _, t_cpu = await router.acompletion(
        "react_tool_execution",
        [{"role": "user", "content": "call ask_env"}],
        trace_span_fn=_span,
    )
    assert t_cpu.role == "default"
    assert len(cpu.calls) == 1
    assert len(gpu.calls) == 0

    # GPU behavior tasks MUST route to behavior lane and emit llm.role/llm_role
    for beh_task in ("subjective_stance", "questionnaire", "reflection", "interview"):
        _, t_gpu = await router.acompletion(
            beh_task,
            [{"role": "user", "content": "how do you feel?"}],
            trace_span_fn=_span,
        )
        assert t_gpu.role == "behavior"

    assert len(gpu.calls) == 4
    assert spans[0]["llm_role"] == "default"
    assert spans[0]["llm.role"] == "default"
    for sp in spans[1:]:
        assert sp["llm_role"] == "behavior"
        assert sp["llm.role"] == "behavior"
        assert sp["llm.dual_model_active"] is True


def test_service_proxy_token_deduplication_with_fallback() -> None:
    shared = _DummyClient("gpt-6-luna", "default")
    proxy = ServiceProxy(
        env=None,
        llm=LLMClients(coder=shared, default=shared, behavior=shared, dual_model_active=False),
        trace=None,
        replay=None,
    )
    stats = proxy.take_token_stats()
    assert stats["gpt-6-luna"]["input"] == 10


def test_behavioral_realism_guard_detects_isabella_and_infinite_patience() -> None:
    isabella = evaluate_behavioral_realism_guard(
        unconditional_agreement_rate=0.95,
        refusal_pushback_rate=0.05,
        conflict_sample_size=20,
    )
    assert isabella.isabella_syndrome_detected is True
    assert isabella.severity == "CRITICAL"
    assert isabella.passed_refusal_floor is False

    robot = evaluate_behavioral_realism_guard(
        ui_error_total=6,
        ui_silent_retry_count=6,
        ui_escalation_or_frustration_count=0,
    )
    assert robot.infinite_patience_detected is True
    assert robot.severity == "CRITICAL"

    healthy = evaluate_behavioral_realism_guard(
        unconditional_agreement_rate=0.58,
        refusal_pushback_rate=0.25,
        ui_error_total=6,
        ui_silent_retry_count=2,
        ui_escalation_or_frustration_count=3,
        conflict_sample_size=20,
    )
    assert healthy.isabella_syndrome_detected is False
    assert healthy.infinite_patience_detected is False
    assert healthy.passed_refusal_floor is True
    assert healthy.severity == "OK"

    directive = build_behavioral_realism_system_directive(
        {"role_title": "Cư dân Tòa B"},
        {"l1": {"personality": {"agreeableness": 0.35}, "trust_baseline": 0.35}},
        {"stress": 0.78, "fatigue": 0.72},
    )
    assert "Hội chứng Isabella" in directive


def test_open_lora_pipeline_dry_run(tmp_path: Path) -> None:
    from training.behavior_lora.dataset_builder import prepare_lora_splits
    from training.behavior_lora.train_lora import validate_training_plan

    data_dir = tmp_path / "lora_ds"
    manifest = prepare_lora_splits(
        output_dir=data_dir,
        consent_id="OPEN-TEST-CONSENT-001",
        dry_run=False,
    )
    assert manifest["overlap_check_passed"] is True
    assert manifest["splits"]["holdout"] >= 1
    assert (data_dir / "train.jsonl").is_file()

    cfg_path = (
        Path(__file__).resolve().parents[1]
        / "training"
        / "behavior_lora"
        / "lora_config.yaml"
    )
    plan = validate_training_plan(cfg_path, data_dir=data_dir)
    assert plan["status"] == "VALIDATED_DRY_RUN"
    assert plan["lora_r"] == 16


@pytest.mark.asyncio
async def test_llm_client_drops_rejected_temperature_on_unsupported_params_error() -> None:
    from types import SimpleNamespace
    from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings

    class UnsupportedParamsError(Exception):
        pass

    seen_kwargs: list[dict[str, Any]] = []

    class _FakeRouter:
        async def acompletion(self, **kwargs: Any) -> Any:
            seen_kwargs.append(dict(kwargs))
            if "temperature" in kwargs:
                raise UnsupportedParamsError(
                    "reasoning-model doesn't support temperature=0.78 while reasoning is active."
                )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="OK_NO_TEMP"))],
                usage=None,
            )

    client = LLMClient(
        model_name="reasoning-model",
        base_url="https://example.invalid/v1",
        api_key="test-key",
        model_type="behavior",
        thinking=ThinkingSettings(policy="off"),
        api_type="openai",
    )
    client._ensure_runtime = lambda: None  # type: ignore[method-assign]
    client._router = _FakeRouter()
    client._sem = _FakeSem()  # type: ignore[assignment]

    resp = await client.call(
        model="reasoning-model",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.78,
        max_retries=2,
    )
    assert resp.choices[0].message.content == "OK_NO_TEMP"
    assert len(seen_kwargs) == 2
    assert "temperature" in seen_kwargs[0]
    assert "temperature" not in seen_kwargs[1]


class _FakeSem:
    async def acquire(self) -> None:
        return None

    async def release(self, *, overloaded: bool = False) -> None:
        return None

    def record_latency(self, latency_ms: float, *, is_error: bool = False) -> None:
        return None


def test_recommend_models_by_role_prefers_modern_balanced_generation() -> None:
    from agentsociety2.config.llm_catalog import recommend_models_by_role

    recs = recommend_models_by_role(
        [
            "gpt-5.6-luna",
            "gpt-5.6-terra",
            "gpt-6-luna",
            "gpt-6.1-terra",
            "gpt-6.2-sol",
            "gpt-6.2-astra",
        ]
    )
    assert recs["cpu_execution"]["model_id"] == "gpt-6-luna"
    assert recs["gpu_behavior"]["model_id"] == "gpt-6.1-terra"
    assert recs["gpu_behavior_high_fidelity"]["model_id"] == "gpt-6.2-sol"


def test_build_router_registers_modern_gpt6_models_for_none_reasoning() -> None:
    from litellm.llms.openai.chat.gpt_5_transformation import OpenAIGPT5Config
    from agentsociety2.config.llm_dispatcher import _build_router

    _build_router("https://example.invalid/v1", "test-key", "gpt-6.1-terra", "openai")
    _build_router("https://example.invalid/v1", "test-key", "gpt-6.2-sol", "openai")
    assert OpenAIGPT5Config._supports_reasoning_effort_level("gpt-6.1-terra", "none") is True
    assert OpenAIGPT5Config._supports_reasoning_effort_level("gpt-6.2-sol", "none") is True
