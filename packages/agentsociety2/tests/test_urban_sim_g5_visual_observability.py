"""Kiểm thử Gate G5 (Gói A) — Phơi sáng G1-G4 trên Playback, Monitor, MindPulse & Whisper Clock."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentsociety2.agent.person import PersonAgent
from agentsociety2.backend.app import app
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.playback import build_run_playback, evict_playback_cache


def _seed_synthetic_g5_run(tmp_path: Path, *, with_g5_files: bool = True) -> tuple[str, str, Path]:
    init_urban_sim_db(tmp_path)
    engine = get_engine(tmp_path)
    project_id = "proj_g5demo"
    run_id = "urbrun_001_g5test"
    run_dir = (tmp_path / "urban_sim_runs" / "g5demo" / run_id).resolve()
    (run_dir / "init").mkdir(parents=True, exist_ok=True)
    (run_dir / "replay").mkdir(parents=True, exist_ok=True)
    (run_dir / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "artifacts" / "screenshots").mkdir(parents=True, exist_ok=True)

    from sqlmodel import Session

    with Session(engine) as sess:
        sess.add(
            UrbanSimProject(
                id=project_id,
                slug="g5demo",
                name="Mulberry G5 Test",
                tick_seconds=600,
                start_time_iso="2026-11-26T08:00:00+07:00",
            )
        )
        sess.flush()
        sess.add(
            UrbanSimZone(
                project_id=project_id,
                zone_key="LOBBY_MAIN",
                name="Sảnh chính",
                zone_type="LOBBY",
                center_x_pct=50.0,
                center_y_pct=80.0,
                polygon_points_json=json.dumps([[35, 70], [65, 70], [65, 90], [35, 90]]),
            )
        )
        sess.add(
            UrbanSimPersona(
                project_id=project_id,
                agent_id=1,
                full_name="Giám đốc BQL",
                role_code="BQL_DIRECTOR",
                role_title="Giám đốc",
                department="BQL",
                group_type="BQL",
                home_zone="LOBBY_MAIN",
                avatar_icon="👔",
            )
        )
        sess.add(
            UrbanSimRun(
                id=run_id,
                project_id=project_id,
                run_number=1,
                status="COMPLETED",
                step_count=2,
                total_steps=2,
                active_agent_count=1,
                run_dir=str(run_dir),
                current_sim_time="2026-11-26T08:10:00+07:00",
            )
        )
        sess.commit()

    (run_dir / "init" / "init_config.json").write_text(
        json.dumps(
            {
                "agents": [
                    {
                        "agent_id": 1,
                        "kwargs": {
                            "profile": {
                                "id": 1,
                                "name": "Giám đốc BQL",
                                "role_code": "BQL_DIRECTOR",
                                "role": "Giám đốc",
                                "group_type": "BQL",
                                "home_zone": "LOBBY_MAIN",
                            }
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    (run_dir / "replay" / "core_simulation_timeline.0001.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"step": 1, "t": "2026-11-26T08:00:00+07:00"}),
                json.dumps({"step": 2, "t": "2026-11-26T08:10:00+07:00"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "replay" / "urban_comm_and_incident_agent_state.0001.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "step": 1,
                        "t": "2026-11-26T08:00:00+07:00",
                        "agent_id": 1,
                        "current_zone": "LOBBY_MAIN",
                        "current_x_pct": 50.0,
                        "current_y_pct": 80.0,
                        "activity": "Đọc công văn sáng",
                    }
                ),
                json.dumps(
                    {
                        "step": 2,
                        "t": "2026-11-26T08:10:00+07:00",
                        "agent_id": 1,
                        "current_zone": "LOBBY_MAIN",
                        "current_x_pct": 52.0,
                        "current_y_pct": 79.0,
                        "activity": "Kiểm tra Demego QLTN",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (run_dir / "urban_events.jsonl").write_text(
        json.dumps(
            {
                "seq": 1,
                "stream": "COMM",
                "action": "send_urban_message",
                "agent_id": 1,
                "agent_name": "Giám đốc BQL",
                "sim_time": "2026-11-26T08:05:00+07:00",
                "ok": True,
                "summary": "Nhắn lễ tân kiểm tra phiếu tồn Tháp Zen",
                "details": {"recipient_id": 2, "recipient_name": "Lễ tân"},
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    ag_dir = run_dir / "agents" / "agent_0001"
    (ag_dir / "state").mkdir(parents=True, exist_ok=True)
    (ag_dir / "memory").mkdir(parents=True, exist_ok=True)
    (ag_dir / "AGENT.json").write_text(
        json.dumps(
            {
                "profile": {
                    "id": 1,
                    "name": "Giám đốc BQL",
                    "identity_spec": {
                        "schema_version": 1,
                        "l0": {"core_traits": ["Quyết đoán", "Sát sao"]},
                        "l1": {"life_texture": "Điều hành 2 cụm chung cư lớn"},
                    },
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ag_dir / "memory" / "episodes.jsonl").write_text(
        json.dumps(
            {
                "id": "m_001",
                "step_index": 1,
                "type": "observation",
                "importance": 0.75,
                "text": "Hộp thư sáng có phản ánh hóa đơn nước tăng cao.",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    if with_g5_files:
        (ag_dir / "state" / "identity_l2.json").write_text(
            json.dumps(
                {
                    "currently": "Đang theo dõi sát phản ánh nước Tháp Zen ZA",
                    "active_concerns": ["Áp lực nước yếu giờ cao điểm"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (ag_dir / "state" / "mind_pulses.jsonl").write_text(
            json.dumps(
                {
                    "step": 1,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    "behavioral_stance": "Sốt ruột vì phản ánh nước chưa có hồi âm dứt điểm.",
                    "llm_role": "behavior",
                    "llm_model": "gpt-6.1-terra",
                    "attention_narrowed": True,
                    "routine_disrupted": True,
                    "routine_disruption_reason": "Bận tâm phản ánh nước Tháp Zen",
                    "recalled_memories": [
                        {"id": "m_001", "type": "observation", "importance": 0.85, "text": "Hóa đơn nước Tháp Zen tăng"}
                    ],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        (ag_dir / "state" / "attention_events.jsonl").write_text(
            json.dumps(
                {
                    "step": 1,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    "attention_narrowed": True,
                    "dropped_low_priority_count": 2,
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (ag_dir / "state" / "routine_disruptions.jsonl").write_text(
            json.dumps(
                {
                    "step": 1,
                    "sim_time": "2026-11-26T08:00:00+07:00",
                    "disrupted": True,
                    "reason_vi": "Đang bận tâm phản ánh nước Tháp Zen",
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        (ag_dir / "memory" / "reflections.jsonl").write_text(
            json.dumps(
                {
                    "id": "ref_00002",
                    "kind": "focal_insight",
                    "depth": 2,
                    "step_index": 2,
                    "sim_time": "2026-11-26T08:10:00+07:00",
                    "text": "Cần phối hợp trực tiếp Kỹ thuật thay vì chỉ chờ phản hồi vòng vo.",
                    "evidence_refs": ["m_001"],
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        # Deliberate out-of-range wall-clock Whisper (like Run #20) on step_count=2
        (run_dir / "artifacts" / "whisper_events.jsonl").write_text(
            json.dumps(
                {
                    "whisper_id": "wsp_test01",
                    "agent_id": 1,
                    "thought": "Hay là kiểm tra thẳng phiếu nước trên QLTN ngay?",
                    "poignancy": 0.9,
                    "branch_label": "g5_test_branch",
                    "sim_time": "2026-11-30T04:31:10+00:00",
                    "step_count": 2,
                },
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        (run_dir / "scientific_audit_g3.json").write_text(
            json.dumps(
                {
                    "calibration_label": "UNVERIFIED_EXPLORATORY",
                    "calibration_disclaimer": "Khám phá kịch bản – chưa hiệu chỉnh dữ liệu thật",
                    "distortion_audit": {"overall_distortion_score": 21.5, "critical_count": 1},
                    "dual_model_routing": {
                        "dual_model_active": True,
                        "default_spans": 10,
                        "behavior_spans": 4,
                        "models_by_role": {"default": {"gpt-6-luna": 10}, "behavior": {"gpt-6.1-terra": 4}},
                    },
                    "say_do_gap": {
                        "behavioral_adherence_rate": 0.5,
                        "pairs": [
                            {
                                "pair_id": "pair:0001",
                                "agent_id": 1,
                                "stated_text": "Sẽ mở ngay màn hình sự cố QLTN",
                                "stated_step": 1,
                                "revealed_summary": "Chưa mở màn hình sự cố do kẹt đăng nhập",
                                "revealed_step": 2,
                                "revealed_sim_time": "2026-11-26T08:10:00+07:00",
                                "status": "CONTEXTUAL_FRICTION",
                            },
                            {
                                "pair_id": "pair:0002",
                                "agent_id": 1,
                                "stated_text": "Nhắn đồng nghiệp",
                                "stated_step": 1,
                                "revealed_summary": "Bỏ qua không nhắn",
                                "revealed_step": 2,
                                "revealed_sim_time": "2026-11-26T08:10:00+07:00",
                                "status": "EMPTY_PROMISE",
                            },
                        ],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (run_dir / "trace").mkdir(parents=True, exist_ok=True)
        (run_dir / "trace" / "trace_01.jsonl").write_text(
            "\n".join(
                [
                    json.dumps(
                        {
                            "name": "agent.step",
                            "trace_id": "tr1",
                            "resource": {"agent.id": 1},
                            "attributes": {"step.count": 2},
                        }
                    ),
                    json.dumps(
                        {
                            "name": "llm.completion",
                            "trace_id": "tr1",
                            "resource": {"agent.id": 1},
                            "attributes": {"llm.role": "default", "llm.model": "gpt-6-luna"},
                        }
                    ),
                    json.dumps(
                        {
                            "name": "llm.completion",
                            "trace_id": "tr1",
                            "resource": {"agent.id": 1},
                            "attributes": {"llm.role": "behavior", "llm.model": "gpt-6.1-terra"},
                        }
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    return project_id, run_id, run_dir


def test_g5_playback_exposes_g1_g4_signals_and_clamps_whisper_time(tmp_path: Path):
    project_id, run_id, run_dir = _seed_synthetic_g5_run(tmp_path, with_g5_files=True)
    evict_playback_cache(run_dir)
    payload = build_run_playback(
        project_id=project_id,
        run_id=run_id,
        run_dir=run_dir,
        run_step_count=2,
        run_total_steps=2,
        run_status="COMPLETED",
        project_name="Mulberry G5 Test",
        project_tick_seconds=600,
        project_start_time_iso="2026-11-26T08:00:00+07:00",
        project_map_meta={"has_digital_map": True, "has_map_image": False, "map_aspect_ratio": 1.6},
        project_zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh chính", "center_x_pct": 50.0, "center_y_pct": 80.0}],
        project_checkpoints=[],
        project_personas=[{"agent_id": 1, "full_name": "Giám đốc BQL", "home_zone": "LOBBY_MAIN", "group_type": "BQL"}],
        project_web_app_name="Demego QLTN",
        project_web_app_enabled=True,
    )

    meta = payload["meta"]
    start_ms = meta["start_ms"]
    end_ms = meta["end_ms"]
    truth = meta["scientific_truth"]
    assert truth["dual_model_active"] is True
    assert "gpt-6-luna" in truth["cpu_models"]
    assert "gpt-6.1-terra" in truth["gpu_models"]
    assert truth["whispers_count"] == 1
    assert truth["say_do_gap_count"] == 2
    assert truth["distortion_score"] == pytest.approx(21.5)
    assert truth["reflections_deep_count"] == 1

    # Verify all 4 scientific hotspot kinds exist and are clamped inside [start_ms, end_ms]
    kinds = {h["kind"] for h in payload["hotspots"]}
    assert {"REFLECTION", "DISRUPTION", "WHISPER", "SAY_DO_GAP"}.issubset(kinds)
    for h in payload["hotspots"]:
        assert start_ms <= h["sim_epoch_ms"] <= end_ms
        assert start_ms <= h["paced_epoch_ms"] <= end_ms

    # Verify WHISPER cue was added with priority
    assert any(c["stream"] == "WHISPER" for c in payload["event_cues"])

    # Verify agent ISS traits on agents list and G1-G4 tick enrichments
    assert payload["agents"][0]["identity_l0_traits"] == ["Quyết đoán", "Sát sao"]
    ag_step1 = payload["ticks"][0]["agents"]["1"]
    assert ag_step1["inner_thought"].startswith("Sốt ruột")
    assert ag_step1["thought_source"] == "gpu_stance"
    assert ag_step1["active_llm_role"] == "behavior"
    assert ag_step1["attention_narrowed"] is True
    assert ag_step1["routine_disrupted"] is True
    assert len(ag_step1["recalled_memories"]) == 1
    assert "Tháp Zen ZA" in ag_step1["l2_currently"]

    ag_step2 = payload["ticks"][1]["agents"]["1"]
    assert ag_step2["whisper_flash"]["whisper_id"] == "wsp_test01"
    assert ag_step2["reflection_flash"]["depth"] == 2
    assert ag_step2["say_do_flag"]["status"] in {"CONTEXTUAL_FRICTION", "EMPTY_PROMISE"}


def test_g5_playback_backward_compatible_without_g5_files(tmp_path: Path):
    project_id, run_id, run_dir = _seed_synthetic_g5_run(tmp_path, with_g5_files=False)
    evict_playback_cache(run_dir)
    payload = build_run_playback(
        project_id=project_id,
        run_id=run_id,
        run_dir=run_dir,
        run_step_count=2,
        run_total_steps=2,
        run_status="COMPLETED",
        project_name="Legacy Run",
        project_tick_seconds=600,
        project_start_time_iso="2026-11-26T08:00:00+07:00",
        project_map_meta={"has_digital_map": True, "has_map_image": False, "map_aspect_ratio": 1.6},
        project_zones=[{"zone_key": "LOBBY_MAIN", "name": "Sảnh chính", "center_x_pct": 50.0, "center_y_pct": 80.0}],
        project_checkpoints=[],
        project_personas=[{"agent_id": 1, "full_name": "Giám đốc BQL", "home_zone": "LOBBY_MAIN", "group_type": "BQL"}],
        project_web_app_name="Demego QLTN",
        project_web_app_enabled=True,
    )
    ag_step1 = payload["ticks"][0]["agents"]["1"]
    assert ag_step1["thought_source"] == "episode"
    assert "hóa đơn nước" in ag_step1["inner_thought"]
    assert ag_step1["whisper_flash"] is None
    assert payload["meta"]["scientific_truth"]["whispers_count"] == 0


def test_person_agent_append_mind_pulse(tmp_path: Path):
    ag_dir = tmp_path / "agent_0001"
    ag_dir.mkdir(parents=True, exist_ok=True)
    agent = object.__new__(PersonAgent)
    agent._id = 1
    agent._workspace_root = ag_dir
    agent._step_count = 3
    agent._step_behavioral_stance = "Bực bội vì QLTN báo lỗi 500."
    agent._step_behavioral_role = "behavior"
    agent._step_behavioral_model = "gpt-6.1-terra"
    agent._step_retrieval_mode = "hybrid"
    agent._step_recalled_memories = [
        {"id": "m_10", "type": "observation", "source": "whisper_intervention", "importance": 0.9, "text": "Nhớ kiểm tra lại"}
    ]
    agent._step_active_reflections = [
        {"id": "ref_2", "depth": 2, "kind": "focal_insight", "text": "Nên nhắn trực tiếp kỹ thuật."}
    ]
    agent._dual_model_router = None
    agent._model_name = "gpt-6-luna"

    agent._append_mind_pulse(
        t=datetime(2026, 11, 26, 8, 20, tzinfo=timezone.utc),
        attention_narrowed=True,
        routine_disrupted=False,
        routine_disruption_reason="",
    )

    pulse_file = ag_dir / "state" / "mind_pulses.jsonl"
    assert pulse_file.is_file()
    rows = [json.loads(ln) for ln in pulse_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(rows) == 1
    assert rows[0]["step"] == 3
    assert rows[0]["llm_role"] == "behavior"
    assert rows[0]["llm_model"] == "gpt-6.1-terra"
    assert rows[0]["attention_narrowed"] is True
    assert rows[0]["recalled_memories"][0]["id"] == "m_10"


def test_send_run_whisper_uses_sim_clock_and_evicts_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    project_id, run_id, run_dir = _seed_synthetic_g5_run(tmp_path, with_g5_files=True)
    (run_dir / "state" / "world_hazards.json").write_text(
        json.dumps({"step_idx": 2, "sim_time": "2026-11-26T08:15:00+07:00"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    monkeypatch.setenv("BACKEND_TOKEN", "")

    with TestClient(app, base_url="http://127.0.0.1:8001") as client:
        resp = client.post(
            f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/whisper",
            json={"thought": "Kiểm tra lại công tơ nước Tháp Zen ngay!", "target_agent_ids": [1], "poignancy": 0.95},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["records"][0]["sim_time"].startswith("2026-11-26T08:15:00")

        st_resp = client.get(f"/api/v1/urban-sim/projects/{project_id}/runs/{run_id}/state")
        assert st_resp.status_code == 200
        st_data = st_resp.json()
        assert st_data["scientific_truth"]["whispers_count"] == 2
        assert len(st_data["recent_comm_arcs"]) == 1
        ag1 = st_data["agent_statuses"][0]
        assert ag1["whisper_flash"]["thought"] == "Kiểm tra lại công tơ nước Tháp Zen ngay!"
