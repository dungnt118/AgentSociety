"""Kiểm thử Động cơ Phản tư Phân tầng Có Dẫn Chứng (Gate G2)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from agentsociety2.agent.memory import AgentMemoryStore
from agentsociety2.agent.reflection import (
    HierarchicalReflectionEngine,
    ReflectionStore,
    validate_and_resolve_evidence,
)


def test_evidence_validator_rejects_dangling_refs_and_computes_depth(tmp_path: Path):
    """Từ chối 100% node có evidence_refs ảo và tự tính đúng depth 1 -> depth 2."""
    store = AgentMemoryStore(tmp_path, agent_id=2)
    t1 = datetime(2026, 6, 15, 9, 0, 0, tzinfo=UTC)
    eps = store.append_episodes(
        [
            {"type": "observation", "importance": 0.85, "text": "CSKH hướng dẫn mở /ext/ticket để lập phiếu."},
            {"type": "observation", "importance": 0.80, "text": "Đã thử /ext/ticket thành công phiếu phản ánh cư dân."},
        ],
        tick=3600,
        t=t1,
        step_count=2,
    )
    episodes_by_id = {e["id"]: e for e in eps}
    rstore = ReflectionStore(tmp_path)
    refs_by_id: dict = {}

    # Ref hoàn toàn bịa -> bị từ chối
    rejected = rstore.append_validated_node(
        kind="focal_insight",
        text="Bài học không có nguồn gốc",
        importance=0.9,
        candidate_refs=["ep_khong_ton_tai_999"],
        episodes_by_id=episodes_by_id,
        reflections_by_id=refs_by_id,
        step_index=2,
    )
    assert rejected is None

    # Ref hợp lệ từ episode -> depth = 1
    n1 = rstore.append_validated_node(
        kind="post_tool_lesson",
        text="Để lập phiếu phản ánh cư dân, mở màn hình /ext/ticket.",
        importance=0.88,
        candidate_refs=[eps[0]["id"], "ep_bia_123"],
        episodes_by_id=episodes_by_id,
        reflections_by_id=refs_by_id,
        target_entity="route:/ext/ticket",
        sim_time=t1.isoformat(),
        step_index=2,
    )
    assert n1 is not None
    assert n1.depth == 1
    assert n1.evidence_refs == [eps[0]["id"]]
    assert n1.hallucination_guard_passed is True

    # Node tổng hợp tham chiếu node depth 1 -> tự nâng lên depth = 2
    n2 = rstore.append_validated_node(
        kind="focal_insight",
        text="Tổng hợp quy trình tiếp nhận sự cố thông qua /ext/ticket đạt độ tin cậy cao.",
        importance=0.9,
        candidate_refs=[n1.id, eps[1]["id"]],
        episodes_by_id=episodes_by_id,
        reflections_by_id=refs_by_id,
        target_entity="route:/ext/ticket",
        sim_time=t1.isoformat(),
        step_index=3,
    )
    assert n2 is not None
    assert n2.depth == 2
    assert 2 in n2.evidence_steps and 3 in n2.evidence_steps

    # Trực tiếp kiểm tra validate_and_resolve_evidence
    assert validate_and_resolve_evidence(["fake_id"], episodes_by_id, refs_by_id) is None


def test_reinforcement_and_supersession_lifecycle(tmp_path: Path):
    """Kiểm chứng tăng reinforcement_count và gắn superseded_by khi đổi quan điểm."""
    store = AgentMemoryStore(tmp_path, agent_id=3)
    t1 = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)
    eps = store.append_episodes(
        [
            {"type": "observation", "importance": 0.8, "text": "Nghi ngờ barie hầm B1 chậm do bảo vệ lơ là."},
            {"type": "resolution", "importance": 0.85, "text": "Log hệ thống chứng minh barie chậm do nghẽn đầu đọc RFID."},
        ],
        tick=3600,
        t=t1,
        step_count=1,
    )
    ep_map = {e["id"]: e for e in eps}
    rstore = ReflectionStore(tmp_path)
    refs_map: dict = {}

    old_ref = rstore.append_validated_node(
        kind="post_tool_lesson",
        text="Barie cổng hầm mở chậm là do ca trực bảo vệ xử lý chưa nhanh.",
        importance=0.78,
        candidate_refs=[eps[0]["id"]],
        episodes_by_id=ep_map,
        reflections_by_id=refs_map,
        target_entity="topic:barie_b1",
        step_index=1,
    )
    assert old_ref is not None
    rstore.reinforce_node(old_ref.id, sim_time=t1.isoformat(), extra_step=2)
    assert rstore.load_nodes()[0].reinforcement_count == 2

    new_ref = rstore.append_validated_node(
        kind="focal_insight",
        text="Đã đính chính: barie hầm B1 chậm do lỗi nghẽn đầu đọc RFID, không phải lỗi nhân sự.",
        importance=0.90,
        candidate_refs=[eps[1]["id"], old_ref.id],
        episodes_by_id=ep_map,
        reflections_by_id=refs_map,
        target_entity="topic:barie_b1",
        step_index=4,
        supersedes_ref_id=old_ref.id,
    )
    assert new_ref is not None
    assert new_ref.depth == 2
    all_nodes = {n.id: n for n in rstore.load_nodes()}
    assert all_nodes[old_ref.id].superseded_by == new_ref.id
    active_ids = [n.id for n in rstore.active_nodes()]
    assert old_ref.id not in active_ids
    assert new_ref.id in active_ids


@pytest.mark.asyncio
async def test_focal_reflection_replay_strict_no_wallclock(tmp_path: Path):
    """Prompt gửi LLM trong focal reflection không chứa wall-clock và tái lập 100%."""
    captured_payloads: list[str] = []

    async def fake_llm(model, messages, stream=False, **kwargs):
        captured_payloads.append(messages[1]["content"])
        parsed = json.loads(messages[1]["content"])
        first_ep = parsed["episodes"][0]["id"]
        reply = json.dumps(
            {
                "insights": [
                    {
                        "text": "Các phản ánh đều cho thấy cần ưu tiên kiểm tra trạm bơm và phiếu /ext/ticket.",
                        "importance": 0.86,
                        "evidence_refs": [first_ep],
                        "target_entity": "topic:van_hanh",
                        "supersedes_ref_id": None,
                    }
                ]
            },
            ensure_ascii=False,
        )
        from types import SimpleNamespace

        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])

    for run_label in ("r1", "r2"):
        ws = tmp_path / run_label
        mstore = AgentMemoryStore(ws, agent_id=4)
        sim_t = datetime(2026, 6, 15, 16, 0, 0, tzinfo=UTC)
        eps = mstore.append_episodes(
            [
                {"type": "observation", "importance": 0.9, "text": "Cư dân phản ánh tụt áp lực nước"},
                {"type": "observation", "importance": 0.85, "text": "Mở /ext/ticket lập phiếu xử lý"},
                {"type": "commitment", "importance": 0.9, "text": "Cam kết xử lý xong trước 18h"},
            ],
            tick=3600,
            t=sim_t,
            step_count=3,
        )
        engine = HierarchicalReflectionEngine(ws, agent_id=4, importance_threshold=2.0)
        nodes = await engine.after_step_reflect(
            all_episodes=eps,
            new_episodes=eps,
            tool_outcomes=[],
            sim_time=sim_t.isoformat(),
            step_index=3,
            dispatch_llm=fake_llm,
            model_name="fake-model",
        )
        focal_nodes = [n for n in nodes if n.kind == "focal_insight"]
        assert len(focal_nodes) == 1
        assert "Key Lessons And Reflections" in (ws / "MEMORY.md").read_text(encoding="utf-8")

    assert len(captured_payloads) == 2
    assert captured_payloads[0] == captured_payloads[1]
    assert "created_at" not in captured_payloads[0]
    assert "updated_at" not in captured_payloads[0]
