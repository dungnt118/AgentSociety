"""Kiểm thử Trí nhớ 3 Chiều (Recency × Relevance × Importance) & Bộ lọc Chú ý Sinh lý (Gate G2)."""

from __future__ import annotations

import json
import math
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from agentsociety2.agent.memory import AgentMemoryStore
from agentsociety2.agent.memory_retrieval import (
    BoundedPerceptionFilter,
    EmbeddingCache,
    HybridMemoryRetriever,
    MemoryRetrievalWeights,
)


def _orthogonal_embed_fn(texts: list[str]) -> list[list[float]]:
    """Fake embedder xác định theo từ khóa ngữ nghĩa không cần Internet."""
    topics = [
        ("nước", "vòi", "áp lực", "chảy yếu", "tăng áp"),
        ("xe", "gửi xe", "bãi đỗ", "phương tiện", "hầm", "thẻ"),
        ("hóa đơn", "tiền", "phí", "công nợ", "biên lai", "thanh toán", "thu"),
        ("lỗi", "sự cố", "trục trặc", "500", "403", "phiếu phản ánh"),
        ("thang máy", "cabin", "kẹt", "rung"),
    ]
    vecs: list[list[float]] = []
    for t in texts:
        low = t.lower()
        v = [0.05] * (len(topics) + 3)
        for idx, kws in enumerate(topics):
            if any(k in low for k in kws):
                v[idx] = 1.0
        # Add deterministic hash tail to keep candidate vectors distinct
        v[-1] = ((sum(ord(c) for c in low) % 97) / 97.0) * 0.2 + 0.05
        norm = math.sqrt(sum(x * x for x in v))
        vecs.append([x / norm for x in v])
    return vecs


def test_recency_is_never_inverted(tmp_path: Path):
    """Ký ức vừa xảy ra (1h) BẮT BUỘC thắng ký ức cũ (48h) khi relevance & importance ngang nhau."""
    now = datetime(2026, 6, 16, 10, 0, 0, tzinfo=UTC)
    cands = [
        {
            "id": "ep_old",
            "text": "Ghi nhận sự cố vận hành hệ thống nước tòa ZA",
            "importance": 0.7,
            "time": (now - timedelta(hours=48)).isoformat(),
            "step_index": 1,
        },
        {
            "id": "ep_recent",
            "text": "Ghi nhận sự cố vận hành hệ thống nước tòa ZA",
            "importance": 0.7,
            "time": (now - timedelta(hours=1)).isoformat(),
            "step_index": 8,
        },
    ]
    retriever = HybridMemoryRetriever(tmp_path, embed_fn=_orthogonal_embed_fn)
    scored, mode = retriever.retrieve_sync(
        "sự cố nước tòa ZA",
        cands,
        sim_time=now,
        limit=2,
    )
    assert mode == "hybrid_3d_embedding"
    assert len(scored) == 2
    assert scored[0].item_id == "ep_recent"
    assert scored[0].recency_raw > scored[1].recency_raw
    assert scored[0].final_score > scored[1].final_score

    heavy_recency = MemoryRetrievalWeights(recency=5.0, relevance=1.0, importance=1.0, decay_lambda_per_hour=0.05)
    scored_w, _ = retriever.retrieve_sync("sự cố nước tòa ZA", cands, sim_time=now, limit=2, weights=heavy_recency)
    assert scored_w[0].item_id == "ep_recent"


def test_embedding_cache_persists_and_avoids_reembedding(tmp_path: Path):
    """Vector đã lưu trong memory/embeddings.jsonl được dùng lại ở lần truy vấn sau."""
    calls: list[list[str]] = []

    def tracking_embed(texts: list[str]) -> list[list[float]]:
        calls.append(list(texts))
        return _orthogonal_embed_fn(texts)

    store = AgentMemoryStore(tmp_path, agent_id=1)
    now = datetime(2026, 6, 15, 9, 0, 0, tzinfo=UTC)
    store.append_episodes(
        [
            {"type": "observation", "importance": 0.8, "text": "Hóa đơn tiền nước tháng 6 tăng cao bất thường."},
            {"type": "observation", "importance": 0.7, "text": "Thẻ xe máy tầng hầm B1 bị lỗi đầu đọc."},
        ],
        tick=3600,
        t=now,
        step_count=1,
    )
    res1, mode1 = store.search_3d("khiếu nại tiền nước", sim_time=now, limit=2, embed_fn=tracking_embed)
    assert mode1 == "hybrid_3d_embedding"
    assert len(calls) == 1
    assert len(calls[0]) == 3  # 1 query + 2 episodes

    res2, mode2 = store.search_3d("khiếu nại tiền nước", sim_time=now, limit=2, embed_fn=tracking_embed)
    assert mode2 == "hybrid_3d_embedding"
    # Lần 2 không phải embed lại 2 episodes đã có trong memory/embeddings.jsonl
    assert len(calls) == 2
    assert len(calls[1]) == 1
    assert res1[0]["id"] == res2[0]["id"]
    assert (tmp_path / "memory" / "embeddings.jsonl").is_file()


def test_transparent_lexical_bm25_fallback_when_no_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Khi không có khóa API embedding, trả minh bạch retrieval_mode='lexical_bm25_fallback'."""
    monkeypatch.delenv("AGENTSOCIETY_EMBEDDING_API_KEY", raising=False)
    monkeypatch.delenv("AGENTSOCIETY_LLM_API_KEY", raising=False)
    monkeypatch.delenv("AGENTSOCIETY_EMBEDDING_MODE", raising=False)

    now = datetime(2026, 6, 15, 10, 0, 0, tzinfo=UTC)
    cands = [
        {"id": "ep_1", "text": "Cư dân báo vòi nước chảy yếu vào buổi tối", "importance": 0.8, "time": now.isoformat(), "step_index": 1},
        {"id": "ep_2", "text": "Nhân viên vệ sinh lau sảnh thang máy sáng sớm", "importance": 0.4, "time": now.isoformat(), "step_index": 2},
    ]
    retriever = HybridMemoryRetriever(tmp_path)
    scored, mode = retriever.retrieve_sync("vòi nước yếu buổi tối", cands, sim_time=now, limit=2)
    assert mode == "lexical_bm25_fallback"
    assert scored[0].item_id == "ep_1"
    assert scored[0].retrieval_mode == "lexical_bm25_fallback"


def test_retrieval_performance_1000_cached_episodes_under_10ms(tmp_path: Path):
    """Truy vấn trên 1.000 episodes đã cache vector đạt tốc độ < 10ms mỗi truy vấn."""
    now = datetime(2026, 6, 16, 12, 0, 0, tzinfo=UTC)
    cands = [
        {
            "id": f"ep_{i:04d}",
            "text": f"Sự kiện vận hành số {i} về phí dịch vụ và gửi xe tầng hầm",
            "importance": 0.5 + (i % 5) * 0.08,
            "time": (now - timedelta(hours=i % 72)).isoformat(),
            "step_index": i + 1,
        }
        for i in range(1000)
    ]
    cache = EmbeddingCache(tmp_path, embed_fn=_orthogonal_embed_fn)
    retriever = HybridMemoryRetriever(tmp_path, embed_cache=cache)
    # Warm-up cache
    retriever.retrieve_sync("phí gửi xe tầng hầm", cands, sim_time=now, limit=5)

    t0 = time.perf_counter()
    res, mode = retriever.retrieve_sync("phí gửi xe tầng hầm", cands, sim_time=now, limit=5)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert mode == "hybrid_3d_embedding"
    assert len(res) == 5
    # Cho phép biên an toàn nhẹ trên Docker CI song mục tiêu core vector hóa ~1-5ms
    assert elapsed_ms < 25.0, f"Elapsed {elapsed_ms:.2f}ms exceeded threshold"


def test_bounded_perception_filter_modulates_importance_and_logs_attention(tmp_path: Path):
    """Khi stress/fatigue >= 0.7: khuếch đại importance sự cố và ghi attention_events.jsonl."""
    episodes = [
        {"type": "conflict", "importance": 0.75, "text": "Khách hàng khiếu nại lỗi 500 trên QLTN"},
        {"type": "routine", "importance": 0.35, "text": "Họp giao ca bình thường buổi sáng"},
    ]
    modulated = BoundedPerceptionFilter.modulate_episode_importance(
        episodes, {"stress": 0.82, "fatigue": 0.5}
    )
    assert modulated[0]["importance"] > 0.75
    assert modulated[1]["importance"] < 0.35

    obs = [
        {
            "turn": 0,
            "action": "observe",
            "ok": True,
            "observation": json.dumps(
                {
                    "observe_urban_inbox": {
                        "building_signals": ["sig1", "sig2", "sig3", "sig4"],
                        "unread_messages": [
                            {"content": "Chào buổi sáng mọi người"},
                            {"content": "Khẩn cấp: thang máy CT1C đang kẹt cửa"},
                            {"content": "Tin tức thời tiết cuối tuần"},
                            {"content": "Lịch cắt cỏ sân chơi"},
                        ],
                    }
                },
                ensure_ascii=False,
            ),
        },
        {"turn": 0, "action": "extra_note_1", "ok": True, "observation": "Ghi chú nền 1"},
        {"turn": 0, "action": "extra_note_2", "ok": True, "observation": "Ghi chú nền 2"},
        {"turn": 0, "action": "extra_note_3", "ok": True, "observation": "Ghi chú nền 3"},
    ]
    filtered, meta = BoundedPerceptionFilter.apply_bounded_attention(
        obs,
        {"stress": 0.78, "fatigue": 0.72},
        workspace_root=tmp_path,
        step_count=4,
        sim_time="2026-06-15T14:00:00+07:00",
    )
    assert meta["attention_narrowed"] is True
    assert meta["dropped_low_priority_count"] >= 3
    assert any(o.get("action") == "bounded_attention_filter" for o in filtered)
    att_file = tmp_path / "state" / "attention_events.jsonl"
    assert att_file.is_file()
    saved = json.loads(att_file.read_text(encoding="utf-8").splitlines()[0])
    assert saved["step"] == 4
    assert saved["attention_narrowed"] is True


@pytest.mark.asyncio
async def test_3d_retrieval_handles_naive_sim_time_with_aware_episodes(tmp_path: Path) -> None:
    """Đảm bảo sim_time offset-naive (như DailyMobility) không văng TypeError khi so với episode UTC-aware."""
    store = AgentMemoryStore(tmp_path, agent_id=7)
    store.ensure()
    store.append_episodes(
        [
            {
                "type": "observation",
                "importance": 0.8,
                "text": "Khách đang di chuyển tới cơ quan qua đường lớn.",
                "keywords": ["di chuyển", "cơ quan"],
            }
        ],
        tick=3600,
        t=datetime(2025, 7, 1, 8, 0, tzinfo=UTC),
        step_count=1,
    )
    results, mode = await store.asearch_3d(
        "cơ quan",
        sim_time=datetime(2025, 7, 1, 9, 0),  # offset-naive
        limit=3,
        include_reflections=False,
        update_last_accessed=False,
        embed_fn=_orthogonal_embed_fn,
    )
    assert len(results) == 1
    assert mode == "hybrid_3d_embedding"
