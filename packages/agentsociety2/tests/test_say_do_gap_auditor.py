"""Kiểm thử Bộ Đo Khoảng Cách Nói–Làm (*Say–Do Gap Auditor* — Gate G3)."""

from __future__ import annotations

import json
from pathlib import Path

from agentsociety2.evaluation.say_do_gap import SayDoGapAuditor


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def test_say_do_gap_extracts_and_classifies_all_branches(tmp_path: Path):
    run_dir = tmp_path / "run_say_do_test"
    # Setup 3 agents:
    # Agent 1: Stated self-service WebApp -> succeeded on /ext/ticket -> ADHERED
    # Agent 2: Stated self-service WebApp -> failed UI error under stress=0.85 -> CONTEXTUAL_FRICTION
    # Agent 3: Stated save money & social self-service -> spent heavily & called CSKH without friction -> EMPTY_PROMISE
    for aid, name, stress in [
        (1, "Nguyễn Minh An", 0.20),
        (2, "Trần Thu Trang", 0.85),
        (3, "Lê Quốc Hùng", 0.15),
    ]:
        ag_dir = run_dir / "agents" / f"agent_{aid:04d}"
        _write_json(
            ag_dir / "AGENT.json",
            {"id": aid, "profile": {"full_name": name, "role_title": "BQL"}},
        )
        _write_json(ag_dir / "state" / "human_state.json", {"stress": stress, "fatigue": 0.2})

    # Episodes commitment for Agent 2 + 3
    _write_jsonl(
        run_dir / "agents" / "agent_0002" / "memory" / "episodes.jsonl",
        [
            {
                "id": "ep_2_1",
                "type": "commitment",
                "step_index": 1,
                "time": "2026-11-26T08:00:00+07:00",
                "text": "Tôi cam kết sẽ tự mở màn hình phiếu yêu cầu trên QLTN để xử lý.",
            }
        ],
    )
    _write_jsonl(
        run_dir / "agents" / "agent_0003" / "memory" / "episodes.jsonl",
        [
            {
                "id": "ep_3_1",
                "type": "goal",
                "step_index": 1,
                "time": "2026-11-26T08:00:00+07:00",
                "text": "Mục tiêu tháng này tôi sẽ tiết kiệm và cắt giảm chi tiêu cá nhân.",
            }
        ],
    )

    # Questionnaire stated claims for Agent 1 & Agent 3
    _write_json(
        run_dir / "artifacts" / "questionnaire_01.json",
        {
            "questionnaire_id": "pre_shift_intention",
            "simulation_time": "2026-11-26T08:00:00+07:00",
            "step_count": 1,
            "questions": [
                {"id": "q_web", "prompt": "Bạn dự định xử lý đầu việc trên phần mềm QLTN như thế nào?"},
            ],
            "responses": [
                {
                    "agent_id": 1,
                    "agent_name": "Nguyễn Minh An",
                    "answers": [
                        {
                            "question_id": "q_web",
                            "raw_text": "Tôi sẽ tự thực hiện trực tiếp trên phần mềm QLTN không cần hỏi CSKH.",
                            "parsed_value": "Tôi sẽ tự thực hiện trực tiếp trên phần mềm QLTN không cần hỏi CSKH.",
                        }
                    ],
                },
                {
                    "agent_id": 3,
                    "agent_name": "Lê Quốc Hùng",
                    "answers": [
                        {
                            "question_id": "q_web",
                            "raw_text": "Tôi sẽ tự mở hệ thống QLTN xử lý.",
                            "parsed_value": "Tôi sẽ tự mở hệ thống QLTN xử lý.",
                        }
                    ],
                },
            ],
        },
    )

    # SocialFabric + HumanState + HouseholdEconomy
    _write_json(
        run_dir / "env" / "HumanStateEnv" / "state" / "ENV_STATE.json",
        {"states": {"1": {"stress": 0.2, "fatigue": 0.1}, "2": {"stress": 0.85, "fatigue": 0.72}, "3": {"stress": 0.15, "fatigue": 0.1}}},
    )
    _write_json(
        run_dir / "env" / "HouseholdEconomyEnv" / "state" / "ENV_STATE.json",
        {"households": {"3": {"agent_id": 3, "total_spent": 90.0, "budget": 100.0}}},
    )

    # Urban events (Revealed WebApp + CSKH)
    _write_jsonl(
        run_dir / "urban_events.jsonl",
        [
            {
                "seq": 1,
                "stream": "WEB",
                "agent_id": 1,
                "agent_name": "Nguyễn Minh An",
                "action": "navigate_web_path",
                "ok": True,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "summary": "Mở thành công /ext/ticket",
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/ticket"},
            },
            {
                "seq": 2,
                "stream": "WEB",
                "agent_id": 2,
                "agent_name": "Trần Thu Trang",
                "action": "click_web_text",
                "ok": False,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "summary": "Lỗi không tìm thấy loại phiếu & kẹt overlay",
                "details": {"url": "https://mulberrylane.sandbox.demego.vn/ext/ticket", "still_overlay": True, "error": "TEXT_NOT_FOUND"},
            },
            {
                "seq": 3,
                "stream": "ATLAS",
                "agent_id": 3,
                "agent_name": "Lê Quốc Hùng",
                "action": "ask_atlas_support",
                "ok": True,
                "sim_time": "2026-11-26T09:00:00+07:00",
                "summary": "Nhờ CSKH chỉ đường dẫn ngay dù lúc đầu nói tự mở",
                "details": {"ticket_id": "ATL-0099"},
            },
        ],
    )

    report = SayDoGapAuditor().audit_run(run_dir)
    assert report.extraction_coverage_pct == 100.0
    assert report.total_claims_extracted == 4
    assert report.total_pairs_evaluated == 4
    assert report.adhered_count == 1
    assert report.contextual_friction_count == 1
    assert report.empty_promise_count == 2
    by_agent = {r.agent_id: r for r in report.agent_rows}
    assert by_agent[1].adhered_count == 1
    assert by_agent[2].contextual_friction_count == 1
    assert by_agent[3].empty_promise_count == 2


def test_say_do_ignores_post_debrief_and_competency_quiz(tmp_path: Path):
    """Chỉ lấy khảo sát ý định đầu ca; không lấy phỏng vấn hậu nghiệm hay bài quiz kiểm tra kiến thức."""
    run_dir = tmp_path / "run_filter_test"
    _write_json(run_dir / "agents" / "agent_0001" / "AGENT.json", {"id": 1, "profile": {"full_name": "BQL 1"}})
    _write_json(
        run_dir / "artifacts" / "questionnaire_step_0_20261130_080000.json",
        {
            "questionnaire_id": "g3_say_do_pre_shift_intention",
            "step_count": 0,
            "simulation_time": "2026-11-30T08:00:00+07:00",
            "responses": [
                {
                    "agent_id": 1,
                    "agent_name": "BQL 1",
                    "answers": [{"question_id": "q_webapp_plan", "raw_text": "Tôi sẽ tự mở QLTN xử lý."}],
                }
            ],
        },
    )
    _write_json(
        run_dir / "artifacts" / "questionnaire_step_2_20261130_100000.json",
        {
            "questionnaire_id": "bql_sociological_debrief",
            "step_count": 2,
            "simulation_time": "2026-11-30T10:00:00+07:00",
            "responses": [
                {
                    "agent_id": 1,
                    "agent_name": "BQL 1",
                    "answers": [{"question_id": "q_debrief_metrics", "raw_text": "{\"umux_ease\": 6}"}],
                }
            ],
        },
    )
    _write_json(
        run_dir / "artifacts" / "questionnaire_step_3_20261130_100500.json",
        {
            "questionnaire_id": "bql_competency_post",
            "step_count": 3,
            "simulation_time": "2026-11-30T10:05:00+07:00",
            "responses": [
                {
                    "agent_id": 1,
                    "agent_name": "BQL 1",
                    "answers": [{"question_id": "q_1", "raw_text": "OPT_A"}],
                }
            ],
        },
    )

    report = SayDoGapAuditor().audit_run(run_dir)
    assert report.total_claims_extracted == 1
    assert report.extraction_coverage_pct == 100.0
    assert report.pairs[0].claim_source == "questionnaire"
    assert "g3_say_do_pre_shift_intention" not in report.pairs[0].stated_text
    assert "tự mở QLTN" in report.pairs[0].stated_text


def test_compiler_enables_all_accumulated_g1_g2_g3_by_default():
    """Bảo đảm UrbanSimProject & compiler luôn bật tích lũy G1+G2+G3 mặc định trên mọi phiên mới."""
    from agentsociety2.backend.services.urban_sim.competency import (
        PRE_SHIFT_INTENTION_QUESTIONNAIRE_ID,
        build_pre_shift_intention_questions,
    )
    from agentsociety2.backend.services.urban_sim.db import UrbanSimProject
    from agentsociety2.backend.services.urban_sim.lifecycle import derive_execution_phase

    proj = UrbanSimProject(slug="test-g3-defaults", name="Test G3 Defaults")
    assert proj.enable_pre_shift_intention_survey is True
    assert proj.enable_sociological_debrief is True

    q_items = build_pre_shift_intention_questions(app_name="Demo App", has_support_channel=True, has_web_app=True)
    assert [q["id"] for q in q_items] == ["q_webapp_plan", "q_budget_stance"]
    assert "Demo App" in q_items[0]["prompt"]

    q_social = build_pre_shift_intention_questions(app_name="Demo App", has_support_channel=False, has_web_app=False)
    assert [q["id"] for q in q_social] == ["q_daily_plan", "q_budget_stance"]

    # derive_execution_phase returns PRE_INTENTION when step 0 is pre-shift intention
    assert PRE_SHIFT_INTENTION_QUESTIONNAIRE_ID == "g3_say_do_pre_shift_intention"
    import tempfile
    import yaml

    with tempfile.TemporaryDirectory() as td:
        rdir = Path(td)
        (rdir / "init").mkdir(parents=True)
        (rdir / "init" / "steps.yaml").write_text(
            yaml.safe_dump(
                {
                    "steps": [
                        {"type": "questionnaire", "questionnaire_id": PRE_SHIFT_INTENTION_QUESTIONNAIRE_ID},
                        {"type": "run", "num_steps": 2, "tick": 900},
                    ]
                }
            ),
            encoding="utf-8",
        )
        assert derive_execution_phase(rdir, "RUNNING", 0, 2) == "PRE_INTENTION"
