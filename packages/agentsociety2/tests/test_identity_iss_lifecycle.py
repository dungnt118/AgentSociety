"""Tests for G1 Identity Specification Schema (ISS 3-Layer L0/L1/L2) & Day Rollover Evolution."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentsociety2.agent.identity import (
    ContradictionItem,
    FrictionThresholds,
    IdentityL0Innate,
    IdentityL1Learned,
    IdentityL2State,
    PersonIdentitySpec,
    ensure_identity_workspace_state,
    load_identity_l2,
    parse_identity_spec,
    read_identity_l2_history,
    render_iss_block,
    revise_identity,
)
from agentsociety2.agent.person import PersonAgent
from agentsociety2.agent.person_prompt import build_react_messages
from agentsociety2.backend.services.urban_sim.db import init_urban_sim_db
from agentsociety2.backend.services.urban_sim.seed_g1_mulberrylane_identities import (
    backfill_mulberrylane_identity_specs,
)
from agentsociety2.backend.services.urban_sim.seed_mulberrylane import (
    ensure_mulberrylane_seed,
)
from agentsociety2.backend.services.urban_sim.timeline import build_agent_timeline


def _sample_spec() -> PersonIdentitySpec:
    return PersonIdentitySpec(
        schema_version=1,
        l0=IdentityL0Innate(
            core_traits=["Thận trọng", "Kỹ tính"],
            decision_biases=["Kiểm tra chéo chứng từ trước khi duyệt"],
            big_five_anchor={"openness": 0.45, "conscientiousness": 0.82},
        ),
        l1=IdentityL1Learned(
            life_texture="Làm kế toán công nợ nhiều năm, quen đối soát từng đồng.",
            quirks=["Ghi chú cẩn thận từng biên lai"],
            contradictions=[
                ContradictionItem(
                    stated="Luôn sẵn sàng hỗ trợ nhanh cho cư dân.",
                    actual_tendency="Từ chối gạch nợ vội nếu thiếu chứng từ chuyển khoản.",
                    trigger="Bị giục gạch nợ gấp không kèm ảnh",
                )
            ],
            friction_thresholds=FrictionThresholds(
                max_web_retries_before_help=2,
                stress_abandon_threshold=0.72,
                refusal_propensity=0.65,
                fatigue_disruption_threshold=0.75,
            ),
            grounding_mode="exploratory_enriched",
            calibration_label="UNVERIFIED_EXPLORATORY",
        ),
        l2=IdentityL2State(
            day_index=1,
            sim_date="2026-06-15",
            currently="Bắt đầu rà soát kỳ chốt phí tháng 6.",
            daily_outlook="Giữ số liệu khớp sạch trước khi báo cáo.",
            active_concerns=["Phản ánh chuyển khoản chưa gạch nợ"],
        ),
    )


def test_backward_compatibility_and_cache_layout(tmp_path: Path) -> None:
    """Profile cũ không có identity_spec vẫn render bình thường và không chạm system prefix (INV-H02)."""
    assert parse_identity_spec(None) is None
    assert parse_identity_spec({}) is None

    spec = _sample_spec()
    iss_block = render_iss_block(spec)
    assert iss_block["calibration_label"] == "UNVERIFIED_EXPLORATORY"
    assert "contradictions" in iss_block["L1_learned"]

    # Render qua build_react_messages với 2 agent khác nhau -> system message phải byte-identical
    msg_a = build_react_messages(
        world_description="MulberryLane",
        skill_catalog=[],
        activated_skill_content="",
        observations=[],
        agent_json={"id": 1, "name": "Cũ", "profile": {"id": 1}},
        turn_state={"tick": 60, "step_count": 1},
    )
    msg_b = build_react_messages(
        world_description="MulberryLane",
        skill_catalog=[],
        activated_skill_content="",
        observations=[],
        agent_json={"id": 2, "name": "Mới", "profile": {"id": 2}, "identity_iss": iss_block},
        turn_state={"tick": 60, "step_count": 1},
    )
    assert msg_a[0]["content"] == msg_b[0]["content"]
    assert "identity_iss" in msg_b[1]["content"]
    # Không để lọt volatile turn keys vào <agent>
    agent_section = msg_b[1]["content"].split("</agent>")[0]
    for volatile in ("current_time", "tick", "step_count"):
        assert volatile not in agent_section


@pytest.mark.asyncio
async def test_revise_identity_day_rollover_and_hallucination_guard(tmp_path: Path) -> None:
    """revise_identity() cập nhật L2 sang ngày mới và lọc bỏ mọi step_ref bịa đặt."""
    spec = _sample_spec()
    ensure_identity_workspace_state(tmp_path, spec, sim_date="2026-06-15")

    episodes = [
        {
            "step_count": 2,
            "type": "conflict",
            "importance": 0.9,
            "text": "Gặp lỗi 500 trên QLTN khi kiểm tra phiếu thu ZA12A01, phải nhắn CSKH.",
        },
        {
            "step_count": 3,
            "type": "resolution",
            "importance": 0.75,
            "text": "CSKH đã hướng dẫn vào /finance/invoices để đối soát lại.",
        },
    ]

    async def _fake_llm(**_kwargs):
        payload = json.dumps(
            {
                "currently": "Hôm nay thận trọng hơn sau lỗi 500 ở bước 2 và đã biết vào /finance/invoices.",
                "daily_outlook": "Kiểm tra lại công nợ ZA12A01 theo hướng dẫn CSKH.",
                "active_concerns": ["Xác minh xong ZA12A01"],
                "recent_impressions": {"cskh": "Phản hồi hữu ích"},
                "evidence_step_refs": [2, 999],  # 999 là step bịa đặt phải bị loại
                "grounding_events_summary": "Vướng lỗi 500 bước 2 rồi nhận hướng dẫn CSKH bước 3.",
            },
            ensure_ascii=False,
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
        )

    entry = await revise_identity(
        workspace_root=tmp_path,
        spec=spec,
        new_sim_date="2026-06-16",
        episodes=episodes,
        memory_md="",
        human_state={"stress": 0.65, "fatigue": 0.4},
        dispatch_llm=_fake_llm,
        model_name="fake-model",
    )
    assert entry is not None
    assert entry["day_index"] == 2
    assert entry["sim_date"] == "2026-06-16"
    assert entry["evidence_step_refs"] == [2]
    assert entry["hallucinated_refs_removed"] == [999]
    assert entry["hallucination_guard_passed"] is False

    l2_loaded = load_identity_l2(tmp_path)
    assert l2_loaded is not None
    assert l2_loaded.day_index == 2
    assert l2_loaded.evidence_step_refs == [2]

    history = read_identity_l2_history(tmp_path)
    assert len(history) == 2
    assert history[0]["day_index"] == 1
    assert history[1]["day_index"] == 2


@pytest.mark.asyncio
async def test_person_agent_roundtrip_and_timeline_projection(tmp_path: Path) -> None:
    """PersonAgent tạo/restore giữ nguyên ISS + timeline.py đọc đủ lịch sử L2 và epistemic_map."""
    spec = _sample_spec()
    spec.initial_epistemic_seed = {
        "spatial_zones": {"BQL_OFFICE": {"status": "mastered", "confidence": 0.95}},
        "web_routes": {"/finance/invoices": {"status": "unknown", "confidence": 0.0, "label": "Hóa đơn"}},
    }
    agent_ws = tmp_path / "run_1" / "agents" / "agent_0022"
    PersonAgent.create(
        agent_ws,
        profile={
            "id": 22,
            "name": "Kế toán Test",
            "home_zone": "BQL_OFFICE",
            "identity_spec": spec.model_dump(mode="json"),
        },
        config={"enable_memory": True, "enable_todo_list": True},
    )
    proxy = SimpleNamespace(
        env=SimpleNamespace(run_dir=tmp_path / "run_1", env_modules=[], env_skill_dirs=[]),
        llm=SimpleNamespace(default=SimpleNamespace(model_name="owned-test")),
        trace=None,
        replay=None,
    )
    agent = await PersonAgent.from_workspace(agent_ws, proxy)
    t_day1 = datetime(2026, 6, 15, 9, 0, tzinfo=timezone(timedelta(hours=7)))
    agent._current_time = t_day1
    agent._ensure_g1_workspace_state(sim_date="2026-06-15")
    view = agent.build_prompt_agent_view(tick=3600, t=t_day1)
    assert "identity_iss" in view
    assert "epistemic_map" in view
    assert "identity_spec" not in view.get("profile", {})

    # Ghi 1 episode ngày 1 rồi test rollover khi bước sang ngày 2
    store = agent._ensure_memory_store()
    assert store is not None
    store.append_episodes(
        [{"type": "observation", "importance": 0.8, "keywords": ["qltn"], "text": "Kiểm tra sảnh BQL sáng nay."}],
        tick=3600,
        t=t_day1,
        step_count=1,
    )
    t_day2 = datetime(2026, 6, 16, 8, 30, tzinfo=timezone(timedelta(hours=7)))
    rev = await agent._maybe_revise_identity_on_day_rollover(t_day2)
    assert rev is not None
    assert rev["day_index"] == 2
    assert rev["hallucination_guard_passed"] is True

    tl = build_agent_timeline(
        run_dir=tmp_path / "run_1",
        persona={"agent_id": 22, "full_name": "Kế toán Test", "home_zone": "BQL_OFFICE"},
    )
    assert tl["identity_spec"] is not None
    assert len(tl["identity_l2_history"]) == 2
    assert tl["epistemic_map"] is not None
    assert tl["summary"]["identity_revisions_count"] == 2
    assert tl["summary"]["epistemic_unknown_count"] >= 1


def test_mulberrylane_identity_backfill_idempotent(tmp_path: Path) -> None:
    """Backfill G1 điền đủ 21 persona MulberryLane và không ghi đè dữ liệu đã chỉnh sửa."""
    from sqlmodel import Session, select
    from agentsociety2.backend.services.urban_sim.db import UrbanSimPersona, UrbanSimProject, get_engine

    init_urban_sim_db(tmp_path)
    ensure_mulberrylane_seed(tmp_path)
    engine = get_engine(tmp_path)
    with Session(engine) as session:
        proj = session.exec(select(UrbanSimProject).where(UrbanSimProject.slug == "mulberrylane")).first()
        assert proj is not None
        # ensure_mulberrylane_seed / db migrations already backfilled; running again updates 0 rows
        second_pass = backfill_mulberrylane_identity_specs(session, proj.id)
        assert second_pass == 0
        rows = list(session.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == proj.id)).all())
        assert len(rows) >= 20
        assert all((r.identity_spec_json or "").strip() for r in rows)


@pytest.mark.asyncio
async def test_ensure_identity_anchors_empty_sim_date_before_day_rollover(tmp_path: Path) -> None:
    """Khi khởi tạo trước với sim_date='', step Ngày 1 neo sim_date để Ngày 2 vẫn tiến hóa L2."""
    spec = _sample_spec()
    spec.l2.sim_date = ""
    agent_ws = tmp_path / "run_anchor" / "agents" / "agent_0003"
    PersonAgent.create(
        agent_ws,
        profile={
            "id": 3,
            "name": "Lễ tân Test",
            "home_zone": "LOBBY_MAIN",
            "identity_spec": spec.model_dump(mode="json"),
        },
        config={"enable_memory": True, "enable_todo_list": True},
    )
    proxy = SimpleNamespace(
        env=SimpleNamespace(run_dir=tmp_path / "run_anchor", env_modules=[], env_skill_dirs=[]),
        llm=SimpleNamespace(default=SimpleNamespace(model_name="owned-test")),
        trace=None,
        replay=None,
    )
    agent = await PersonAgent.from_workspace(agent_ws, proxy)

    # Giả lập _ensure_initialized gọi trước với sim_date=""
    l2_init = ensure_identity_workspace_state(agent_ws, spec, sim_date="")
    assert l2_init.sim_date == ""

    # Ngày 1: 2026-11-26 neo sim_date cho both identity_l2.json & history[0]
    t_day1 = datetime(2026, 11, 26, 8, 0, tzinfo=timezone(timedelta(hours=7)))
    agent._current_time = t_day1
    agent._ensure_g1_workspace_state(sim_date="2026-11-26")
    l2_day1 = load_identity_l2(agent_ws)
    assert l2_day1 is not None and l2_day1.sim_date == "2026-11-26"
    hist_day1 = read_identity_l2_history(agent_ws)
    assert len(hist_day1) == 1 and hist_day1[0]["sim_date"] == "2026-11-26"

    store = agent._ensure_memory_store()
    assert store is not None
    store.append_episodes(
        [{"type": "observation", "importance": 0.8, "keywords": ["sảnh"], "text": "Trực quầy sảnh chính ngày 26/11."}],
        tick=86400,
        t=t_day1,
        step_count=1,
    )

    # Ngày 2: 2026-11-27 phải kích hoạt revise_identity thành công
    t_day2 = datetime(2026, 11, 27, 8, 0, tzinfo=timezone(timedelta(hours=7)))
    rev = await agent._maybe_revise_identity_on_day_rollover(t_day2)
    assert rev is not None
    assert rev["day_index"] == 2
    assert rev["sim_date"] == "2026-11-27"
    hist_day2 = read_identity_l2_history(agent_ws)
    assert len(hist_day2) == 2
    assert hist_day2[0]["day_index"] == 1 and hist_day2[0]["sim_date"] == "2026-11-26"
    assert hist_day2[1]["day_index"] == 2 and hist_day2[1]["sim_date"] == "2026-11-27"


@pytest.mark.asyncio
async def test_revise_identity_prompt_ignores_wall_clock_updated_at(tmp_path: Path) -> None:
    """Hai lần revise_identity với updated_at khác nhau phải gửi payload byte-identical."""
    from agentsociety2.agent.identity import save_identity_l2

    captured_messages: list[str] = []

    async def _capturing_llm(**kwargs: object) -> object:
        msgs = kwargs.get("messages")
        captured_messages.append(json.dumps(msgs, ensure_ascii=False, sort_keys=True))
        payload = json.dumps(
            {
                "currently": "Đang theo dõi phản ánh.",
                "daily_outlook": "Giữ nhịp xử lý ổn định.",
                "active_concerns": ["Kiểm tra lại biên lai"],
                "recent_impressions": {},
                "evidence_step_refs": [1],
                "grounding_events_summary": "Khớp sự kiện bước 1.",
            },
            ensure_ascii=False,
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
        )

    episodes = [{"step_count": 1, "type": "observation", "importance": 0.7, "text": "Tiếp nhận phản ánh."}]
    for tag, ts in (("ws_a", "2026-11-29T01:00:00+00:00"), ("ws_b", "2026-11-29T09:59:59+00:00")):
        ws = tmp_path / tag
        spec = _sample_spec()
        spec.l2.sim_date = "2026-11-26"
        spec.l2.updated_at = ts
        save_identity_l2(ws, spec.l2)
        await revise_identity(
            workspace_root=ws,
            spec=spec,
            new_sim_date="2026-11-27",
            episodes=episodes,
            memory_md="",
            human_state={"stress": 0.2, "fatigue": 0.1},
            dispatch_llm=_capturing_llm,
            model_name="fake-model",
        )

    assert len(captured_messages) == 2
    assert captured_messages[0] == captured_messages[1]
