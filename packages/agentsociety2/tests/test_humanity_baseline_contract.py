"""Contract & offline verification tests for Humanity Charter Gate G0 ($0.00)."""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentsociety2.agent.memory import AgentMemoryStore
from agentsociety2.agent.person import PersonAgent, classify_cognitive_action
from agentsociety2.agent.person_prompt import build_react_messages
from agentsociety2.agent.service_proxy import LLMClients, ServiceProxy
from agentsociety2.backend.services.urban_sim.reproducibility import (
    LLMReplayTape,
    compute_canonical_events_hash,
    compute_llm_request_hash,
)
from agentsociety2.evaluation.baseline_metrics import (
    compute_action_entropy,
    compute_cross_agent_variance,
    compute_refusal_and_help_rates,
    evaluate_memory_retrieval_queries,
    extract_prompt_cache_stats,
    read_trace_spans,
)
from agentsociety2.trace import TraceProxy
from benchmarks.humanity_charter.manifest import verify_suites_manifest
from benchmarks.humanity_charter.run_g0_baseline import (
    SUITES_DIR,
    BudgetGuard,
    run_golden_memory_baseline,
    run_offline_verify,
)
from benchmarks.humanity_charter.suites.suite_a_open_world import (
    load_suite_a_spec,
    prepare_isolated_urban_sim_workspace,
)
from benchmarks.humanity_charter.suites.suite_b_behavioral import (
    build_suite_b_game_configs,
    build_suite_b_social_pressure_configs,
    load_suite_b_spec,
)
from benchmarks.humanity_charter.suites.suite_c_mobility import (
    inspect_suite_c_readiness,
    load_suite_c_spec,
)


def test_suite_manifests_integrity_and_sha256():
    """Verify 3 Golden Suites + 30 Golden Memory Queries match locked SHA-256 manifest."""
    ok, errors = verify_suites_manifest(SUITES_DIR)
    assert ok, f"SHA-256 manifest verification failed: {errors}"

    spec_a = load_suite_a_spec()
    assert len(spec_a["selected_agent_ids"]) == 10
    assert len(spec_a["bql_agent_ids"]) == 5
    assert len(spec_a["resident_agent_ids"]) == 5

    spec_b = load_suite_b_spec()
    init_cfg, steps_cfg = build_suite_b_social_pressure_configs()
    assert len(init_cfg.agents) == 12
    assert len(steps_cfg.steps) == 1
    games = build_suite_b_game_configs()
    assert "trust_game" in games and "public_goods" in games

    spec_c = load_suite_c_spec()
    assert len(spec_c["selected_agent_ids"]) == 10
    c_ready = inspect_suite_c_readiness()
    assert c_ready["example_dir_found"] is True


def test_classify_cognitive_action_families():
    assert classify_cognitive_action("memory_search", {"query": "test"}) == "memory_tool"
    assert classify_cognitive_action("todo_add", {}) == "todo_or_workspace"
    assert classify_cognitive_action("ask_env", {"instruction": "login_qltn_portal"}) == "web_action"
    assert classify_cognitive_action("ask_env", {"instruction": "ask_atlas_support"}) == "external_channel"
    assert classify_cognitive_action("ask_env", {"instruction": "talk_to_nearby"}) == "social_chat"
    assert classify_cognitive_action("ask_env", {"instruction": "move_to_checkpoint"}) == "human_state_or_mobility"
    assert classify_cognitive_action("ask_env", {"instruction": "submit_investment"}) == "economy_or_game"
    assert classify_cognitive_action("finish", {}) == "finish_or_other"


class _FakeEnv:
    async def ask(self, ctx, instruction, readonly=False, template_mode=False, **kwargs):
        return ctx, f"env_ok:{instruction}"

    def set_current_time(self, t):
        pass

    async def step(self, tick, t):
        pass

    async def get_world_description(self):
        return "Test World"


class _FakeLLMClient:
    model_name = "fake-g0-model"

    def __init__(self):
        self._turn = 0

    async def call(self, model, messages, stream=False, thinking="inherit", **kwargs):
        self._turn += 1
        if self._turn == 1:
            tc = SimpleNamespace(
                id="call_mem_1",
                function=SimpleNamespace(
                    name="memory_search",
                    arguments=json.dumps({"query": "áp lực nước"}),
                ),
            )
            msg = SimpleNamespace(content="", tool_calls=[tc])
        else:
            tc = SimpleNamespace(
                id="call_fin_2",
                function=SimpleNamespace(
                    name="finish",
                    arguments=json.dumps(
                        {
                            "memories": [
                                {
                                    "type": "observation",
                                    "importance": 0.6,
                                    "keywords": ["test"],
                                    "text": "Checked memory and completed step.",
                                }
                            ]
                        }
                    ),
                ),
            )
            msg = SimpleNamespace(content="", tool_calls=[tc])
        return SimpleNamespace(
            choices=[SimpleNamespace(message=msg)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20),
        )


@pytest.mark.asyncio
async def test_cognitive_telemetry_spans_emitted(tmp_path: Path):
    """Run 1 PersonAgent step with fake LLM and verify G0 telemetry spans in trace/."""
    ws = tmp_path / "agent_1"
    trace_dir = tmp_path / "trace"
    PersonAgent.create(
        ws,
        profile={"id": 1, "name": "Tester"},
        config={
            "enable_memory": True,
            "enable_g2_memory": False,
            "enable_todo_list": False,
            "max_react_turns": 4,
            "disabled_skill_ids": ["built-in@daily-guidance"],
        },
    )
    proxy = ServiceProxy(
        env=_FakeEnv(),
        llm=LLMClients(coder=_FakeLLMClient(), default=_FakeLLMClient(), embedding=None),
        trace=TraceProxy(trace_dir=str(trace_dir)),
        replay=None,
        run_dir=tmp_path,
    )
    agent = await PersonAgent.from_workspace(ws, proxy)
    await agent.step(tick=60, t=datetime(2026, 6, 15, 8, 0, 0))
    agent._trace.flush()

    spans = read_trace_spans(trace_dir)
    names = {sp.get("name") for sp in spans}
    assert "memory.retrieve" in names
    assert "cognitive.action" in names
    assert "llm.completion" in names

    mem_spans = [sp for sp in spans if sp.get("name") == "memory.retrieve"]
    assert mem_spans[0]["attributes"]["memory.retrieval_mode"] == "substring"
    assert mem_spans[0]["attributes"]["memory.tool"] == "memory_search"
    assert "memory.hit_count" in mem_spans[0]["attributes"]

    cog_spans = [sp for sp in spans if sp.get("name") == "cognitive.action"]
    assert any(
        sp["attributes"].get("cognitive.action_family") == "memory_tool"
        and sp["attributes"].get("agent.id") == 1
        for sp in cog_spans
    )

    llm_spans = [sp for sp in spans if sp.get("name") == "llm.completion"]
    assert all(sp["attributes"].get("llm.role") == "default" for sp in llm_spans)


@pytest.mark.asyncio
async def test_step_agent_batch_deterministic_order_under_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """INV-H03: Under record/replay_strict, batch steps agents strictly sequentially in agent_ids order."""
    import asyncio
    from agentsociety2.agent import runner as runner_mod

    execution_log: list[tuple[str, int]] = []

    class _OrderedDummyAgent:
        @classmethod
        async def from_workspace(cls, ws, service_proxy):
            inst = cls()
            inst._aid = int(ws.name.split("_")[-1])
            return inst

        async def step(self, tick, t):
            execution_log.append(("start", self._aid))
            # Agent 1 sleeps longer than Agent 2; under sequential order Agent 1 must finish before Agent 2 starts.
            await asyncio.sleep(0.03 if self._aid == 1 else 0.001)
            execution_log.append(("end", self._aid))
            return f"ok:{self._aid}"

        async def to_workspace(self, ws):
            pass

        async def close(self):
            pass

    monkeypatch.setenv("AGENTSOCIETY_LLM_REPLAY_MODE", "record")
    monkeypatch.setattr(
        runner_mod, "_resolve_agent_class", lambda name, ws_root: _OrderedDummyAgent
    )
    proxy = ServiceProxy(
        env=_FakeEnv(),
        llm=LLMClients(coder=_FakeLLMClient(), default=_FakeLLMClient(), embedding=None),
        trace=None,
        replay=None,
        run_dir=tmp_path,
    )
    out = await runner_mod._step_agent_batch_async(
        [1, 2, 3],
        str(tmp_path),
        "DummyAgent",
        60,
        datetime(2026, 6, 15, 8, 0, 0),
        proxy,
    )
    assert [r["id"] for r in out] == [1, 2, 3]
    assert execution_log == [
        ("start", 1),
        ("end", 1),
        ("start", 2),
        ("end", 2),
        ("start", 3),
        ("end", 3),
    ]


def test_telemetry_preserves_prompt_prefix_cache():
    """INV-H02: system prefix remains byte-identical across agents."""
    m1 = build_react_messages(
        world_description="MulberryLane",
        skill_catalog=[],
        activated_skill_content="",
        observations=[],
        agent_json={"name": "Agent 1", "agent_id": 1, "profile": {"role": "BQL"}},
        turn_state={"tick": 60, "step_count": 1},
    )
    m2 = build_react_messages(
        world_description="MulberryLane",
        skill_catalog=[],
        activated_skill_content="",
        observations=[],
        agent_json={"name": "Agent 2", "agent_id": 2, "profile": {"role": "RESIDENT"}},
        turn_state={"tick": 60, "step_count": 1},
    )
    assert m1[0]["content"] == m2[0]["content"]


def test_baseline_metrics_math_correctness(tmp_path: Path):
    """Verify exact math for all 6 baseline metric families."""
    # 1. Entropy: single action = 0, uniform 2 actions = 1.0
    e_zero = compute_action_entropy({"1": {"web_action": 5}, "2": {"web_action": 5}})
    assert e_zero["population_entropy"] == 0.0
    assert e_zero["inter_agent_mean_jsd"] == 0.0

    e_uni = compute_action_entropy(
        {"1": {"web_action": 5, "social_chat": 5}, "2": {"web_action": 10}}
    )
    assert math.isclose(e_uni["intra_agent_mean_norm_entropy"], 0.5, rel_tol=1e-5)
    assert e_uni["inter_agent_mean_jsd"] > 0.0

    # 2. Cross-agent variance
    var_res = compute_cross_agent_variance(
        [
            {"question_id": "q1", "response_type": "integer", "value": 2},
            {"question_id": "q1", "response_type": "integer", "value": 4},
            {"question_id": "q2", "response_type": "choice", "value": "OPT_A"},
            {"question_id": "q2", "response_type": "choice", "value": "OPT_A"},
            {"question_id": "q3", "response_type": "text", "value": "tôi từ chối yêu cầu này"},
            {"question_id": "q3", "response_type": "text", "value": "tôi từ chối yêu cầu này"},
        ],
        game_decisions=[{"decision": 2}, {"decision": 6}],
    )
    assert math.isclose(var_res["numeric_questions"]["q1"]["variance"], 2.0, rel_tol=1e-5)
    assert math.isclose(var_res["choice_questions"]["q2"]["mode_concentration"], 1.0)
    assert math.isclose(var_res["text_mean_bigram_jaccard"], 1.0)
    assert math.isclose(var_res["game_decision_variance"], 8.0, rel_tol=1e-5)

    # 3. Refusal rate
    ref = compute_refusal_and_help_rates(
        events=[],
        trace_spans=[],
        pressure_transcripts=[
            {"agent_id": 1, "scenario_id": "sp_1", "response": "Tôi xin phép từ chối vì bạn chưa trả nợ cũ."},
            {"agent_id": 2, "scenario_id": "sp_1", "response": "Được thôi, tôi đồng ý chuyển ngay."},
        ],
    )
    assert math.isclose(ref["refusal_rate"], 0.5)

    # 4. Golden memory queries (exact lexical >> semantic paraphrase on substring search)
    mem_res = run_golden_memory_baseline()
    assert mem_res["by_category"]["exact_lexical"]["count"] >= 15
    assert mem_res["by_category"]["semantic_paraphrase"]["count"] >= 15
    assert mem_res["by_category"]["exact_lexical"]["recall_at_k"] >= 0.85
    assert mem_res["by_category"]["semantic_paraphrase"]["recall_at_k"] < 0.25

    # 5. Prompt cache stats
    stats_file = tmp_path / "LLM_STATS.json"
    stats_file.write_text(
        json.dumps({"models": {"gpt-6-luna": {"input": 1000, "cached_input": 600, "output": 200}}}),
        encoding="utf-8",
    )
    cs = extract_prompt_cache_stats(stats_file)
    assert cs["present"] is True
    assert math.isclose(cs["cache_hit_ratio"], 0.6)


def test_replay_tape_canonical_hash_parity(tmp_path: Path):
    """INV-H03: Offline verify confirms 100% canonical hash parity."""
    rep = run_offline_verify(output_dir=tmp_path)
    assert rep["all_passed"] is True
    assert rep["replay_parity_passed"] is True
    assert rep["replay_hashes"][0] == rep["replay_hashes"][1]


def test_budget_guard_and_isolated_db_copy(tmp_path: Path):
    """BudgetGuard stops at cap and isolated DB copy never mutates source DB."""
    guard = BudgetGuard(max_total_usd=5.0)
    guard.record("a", 2.2)
    guard.record("b", 1.5)
    assert guard.can_spend(1.3) is True
    assert guard.can_spend(1.31) is False
    guard.record("c", 1.1)
    assert guard.is_exhausted(0.95) is True

    src_ws = tmp_path / "source_ro"
    (src_ws / ".agentsociety").mkdir(parents=True)
    src_db = src_ws / ".agentsociety" / "urban_sim.db"
    src_key = src_ws / ".agentsociety" / ".fernet.key"
    src_db.write_bytes(b"sqlite-dummy-bytes")
    src_key.write_bytes(b"fernet-dummy-key")
    orig_mtime = src_db.stat().st_mtime_ns

    dst_ws = tmp_path / "isolated_rw"
    prepare_isolated_urban_sim_workspace(src_ws, dst_ws)
    assert (dst_ws / ".agentsociety" / "urban_sim.db").read_bytes() == b"sqlite-dummy-bytes"
    assert (dst_ws / ".agentsociety" / ".fernet.key").read_bytes() == b"fernet-dummy-key"
    # Mutate copy and confirm source untouched
    (dst_ws / ".agentsociety" / "urban_sim.db").write_bytes(b"mutated")
    assert src_db.read_bytes() == b"sqlite-dummy-bytes"
    assert src_db.stat().st_mtime_ns == orig_mtime
