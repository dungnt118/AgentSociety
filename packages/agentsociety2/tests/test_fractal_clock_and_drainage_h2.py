"""Tests cho Event-Driven Fractal Clock, Drainage Window & UI Control-Plane H2."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from agentsociety2.backend.app import app
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimPersona,
    get_engine,
    init_urban_sim_db,
)
from agentsociety2.backend.services.urban_sim.lifecycle import derive_execution_phase
from agentsociety2.backend.services.urban_sim.seed_mulberrylane import ensure_mulberrylane_seed
from agentsociety2.contrib.env.evidence_atlas_support import EvidenceAtlasSupportEnv
from agentsociety2.env.router_base import RouterBase
from agentsociety2.society.society import (
    AgentSociety,
    count_pending_drainage_items,
    evaluate_fractal_clock_signal,
)


class _NoopFractalRouter(RouterBase):
    def __init__(self, *, env_modules=None):
        super().__init__(env_modules=list(env_modules or []))
        self.ticks: list[int] = []

    async def ask(self, agent_id, question, readonly=True, trace_id=None, parent_span_id=None):
        return True, "{}"

    async def step(self, tick: int, t: datetime) -> None:
        self.ticks.append(int(tick))


def test_evaluate_fractal_clock_signal_and_drainage_count(tmp_path: Path) -> None:
    run_dir = tmp_path / "run_frac"
    (run_dir / "env" / "EvidenceAtlasSupportEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "env" / "SocialFabricEnv" / "state").mkdir(parents=True, exist_ok=True)
    (run_dir / "agents" / "agent_0001" / "state").mkdir(parents=True, exist_ok=True)

    t_day = datetime(2026, 6, 15, 10, 0, tzinfo=UTC)
    t_night = datetime(2026, 6, 15, 23, 30, tzinfo=UTC)

    assert evaluate_fractal_clock_signal(run_dir, t_day)[:2] == (300, "fractal_normal")
    assert evaluate_fractal_clock_signal(run_dir, t_night)[:2] == (1800, "fractal_quiet")

    # Phiếu CSKH đang chờ -> chuyển ngay sang nhịp fractal_hot (120s) kể cả ban đêm
    (run_dir / "env" / "EvidenceAtlasSupportEnv" / "state" / "ENV_STATE.json").write_text(
        json.dumps({"pending_tickets": {"ATL-0001": {"ticket_id": "ATL-0001", "agent_id": 1}}}),
        encoding="utf-8",
    )
    tick_s, mode, reason = evaluate_fractal_clock_signal(run_dir, t_night)
    assert (tick_s, mode) == (120, "fractal_hot")
    assert "CSKH" in reason

    counts = count_pending_drainage_items(run_dir)
    assert counts["atlas_pending_tickets"] == 1
    assert counts["total_pending"] == 1


@pytest.mark.asyncio
async def test_agent_society_fractal_clock_and_drainage_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_dir = tmp_path / "run_drain"
    atlas_state_path = run_dir / "env" / "EvidenceAtlasSupportEnv" / "state" / "ENV_STATE.json"
    atlas_state_path.parent.mkdir(parents=True, exist_ok=True)
    atlas_state_path.write_text(
        json.dumps({"pending_tickets": {"ATL-0001": {"ticket_id": "ATL-0001", "agent_id": 1}}}),
        encoding="utf-8",
    )

    router = _NoopFractalRouter()
    specs = [{"id": 1, "profile": {"id": 1, "name": "Lan"}}]
    soc = AgentSociety(
        specs,
        "PersonAgent",
        router,
        datetime(2026, 6, 15, 10, 0, tzinfo=UTC),
        run_dir=run_dir,
        enable_replay=False,
        env_module_types=[],
    )
    soc._agents_created = True
    soc._agent_profiles_persisted = True
    soc._society_json_written = True
    soc._simulation_timeline_ready = True

    step_calls = 0

    async def _fake_batch(ids, *a, **kw):
        nonlocal step_calls
        step_calls += 1
        # Giải quyết xong phiếu treo ngay ở bước hạ cánh đầu tiên (#3) -> dừng sớm sau 1 bước drainage
        if soc._current_tick_mode == "fractal_drainage":
            atlas_state_path.write_text(json.dumps({"pending_tickets": {}}), encoding="utf-8")
        return {"results": [{"id": 1, "ok": True, "error": ""}], "token_stats": {}}

    class _TaskStub:
        def options(self, **kw):
            return self

        def remote(self, *a, **kw):
            return _fake_batch(*a, **kw)

    monkeypatch.setattr("agentsociety2.society.society.step_agent_batch", _TaskStub())
    monkeypatch.setattr(AgentSociety, "_await_ref", staticmethod(lambda r: r))

    await soc.run(
        num_steps=2,
        tick=300,
        adaptive_tick=True,
        fractal_clock=True,
        max_drainage_steps=3,
        event_tick_seconds=120,
    )
    assert soc._drainage_steps_executed == 1  # Chạy 1 bước drainage rồi dừng sớm vì pending về 0
    assert step_calls == 3
    assert len(soc._tick_history) == 3
    assert soc._tick_history[-1]["mode"] == "fractal_drainage"

    step_meta = json.loads((run_dir / "SOCIETY_STEP.json").read_text(encoding="utf-8"))
    assert step_meta["drainage_steps_executed"] == 1
    assert step_meta["tick_mode"] == "fractal_drainage"


@pytest.mark.asyncio
async def test_atlas_pending_tickets_roundtrip_and_compiler_lifecycle_state_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. EvidenceAtlasSupportEnv roundtrip pending_tickets
    atl = EvidenceAtlasSupportEnv(allowed_agent_ids=[1])
    atl._pending_tickets["ATL-0009"] = {"ticket_id": "ATL-0009", "agent_id": 1, "question": "Hỏi test"}
    await atl.to_workspace(tmp_path / "atl_ws")
    atl2 = EvidenceAtlasSupportEnv(allowed_agent_ids=[1])
    assert await atl2.restore(tmp_path / "atl_ws") is True
    assert "ATL-0009" in atl2._pending_tickets

    # 2. Compiler emits fractal_clock & max_drainage_steps + lifecycle DRAINING phase + API state
    monkeypatch.setenv("WORKSPACE_PATH", str(tmp_path))
    init_urban_sim_db(tmp_path)
    proj = ensure_mulberrylane_seed(tmp_path)
    proj.adaptive_tick_enabled = True
    proj.fractal_drainage_steps = 3
    proj.enable_pre_shift_intention_survey = False
    proj.enable_sociological_debrief = False
    with get_engine(tmp_path).connect() as conn:
        pass
    from sqlmodel import Session, select

    with Session(get_engine(tmp_path)) as sess:
        db_proj = sess.get(type(proj), proj.id)
        assert db_proj is not None
        db_proj.adaptive_tick_enabled = True
        db_proj.fractal_drainage_steps = 3
        db_proj.enable_pre_shift_intention_survey = False
        db_proj.enable_sociological_debrief = False
        sess.add(db_proj)
        sess.commit()
        sess.refresh(db_proj)
        personas = list(sess.exec(select(UrbanSimPersona).where(UrbanSimPersona.project_id == db_proj.id)).all())
        atlas = sess.get(UrbanSimAtlasConfig, db_proj.id)
        run_dir = tmp_path / "run_h2_api"
        bundle = compile_run_from_db(
            project=db_proj,
            personas=personas,
            atlas=atlas,
            zones=[],
            run_dir=run_dir,
            workspace_root=tmp_path,
        )

    steps_doc = yaml.safe_load(bundle.steps_path.read_text(encoding="utf-8"))
    run_step = [s for s in steps_doc["steps"] if s["type"] == "run"][0]
    assert run_step["fractal_clock"] is True
    assert run_step["max_drainage_steps"] == 3

    (run_dir / "SOCIETY_STEP.json").write_text(
        json.dumps(
            {
                "tick_mode": "fractal_drainage",
                "fractal_signal_reason": "Hạ cánh giải quyết 1 việc treo",
                "drainage_steps_executed": 1,
                "pending_drainage_items": {"total_pending": 1},
                "tick_history": [{"step": 1, "sim_time": "2026-06-15T08:02:00+07:00", "tick_seconds": 120, "mode": "fractal_drainage"}],
            }
        ),
        encoding="utf-8",
    )
    assert derive_execution_phase(run_dir, "RUNNING", 1, 4) == "DRAINING"

    with TestClient(app, base_url="http://127.0.0.1") as client:
        res_proj = client.get("/api/v1/urban-sim/projects")
        assert res_proj.status_code == 200
        p0 = [p for p in res_proj.json()["items"] if p["id"] == proj.id][0]
        assert p0["fractal_drainage_steps"] == 3
