"""Lifecycle Manager (Start / Pause / Resume / Restart / Reconcile) & Cost Aggregation for UrbanSim."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlmodel import Session, select

from agentsociety2.backend.path_security import (
    _configured_workspace_root,
    resolve_urban_sim_run_dir,
)
from agentsociety2.backend.services.urban_sim.compiler import compile_run_from_db
from agentsociety2.backend.services.urban_sim.db import (
    UrbanSimAtlasConfig,
    UrbanSimCheckpoint,
    UrbanSimConnector,
    UrbanSimEventSchedule,
    UrbanSimEventTemplate,
    UrbanSimExperimentBatch,
    UrbanSimPersona,
    UrbanSimProject,
    UrbanSimRun,
    UrbanSimZone,
    get_engine,
)
from agentsociety2.backend.services.urban_sim.reproducibility import (
    evaluate_run_reproducibility,
)
from agentsociety2.config.llm_catalog import resolve_model_rates_usd
from agentsociety2.logger import get_logger
from agentsociety2.society.society import (
    LLM_STATS_JSON,
    SOCIETY_JSON,
    SOCIETY_STEP_JSON,
    STOP_REQUESTED_FILE,
)
from agentsociety2.storage.workspace_state import atomic_write_text

logger = get_logger()

_ACTIVE_RUN_STATUSES = {"STARTING", "RUNNING", "PAUSING", "RESUMING"}


def _utcnow_iso() -> str:
    return datetime.now(UTC).isoformat()


def _usd_to_vnd() -> float:
    raw = os.getenv("DASHBOARD_USD_TO_VND", "").strip()
    try:
        val = float(raw) if raw else 25500.0
        return val if val > 0 else 25500.0
    except ValueError:
        return 25500.0


def _resolve_rates(model_name: str) -> tuple[float, float, float]:
    return resolve_model_rates_usd(model_name)


def compute_run_cost(llm_stats: dict[str, Any] | None) -> dict[str, Any]:
    """Compute exact USD / VND breakdown + prompt cache savings from ``LLM_STATS.json``."""
    usd_to_vnd = _usd_to_vnd()
    if not isinstance(llm_stats, dict) or not llm_stats:
        return {
            "available": False,
            "usd_to_vnd": usd_to_vnd,
            "cost_usd": 0.0,
            "cost_vnd": 0,
            "saved_by_cache_usd": 0.0,
            "saved_by_cache_vnd": 0,
            "cache_hit_rate": 0.0,
            "totals": {"calls": 0, "input": 0, "cached_input": 0, "output": 0},
            "models": {},
            "agent_side": {"totals": {"calls": 0, "input": 0, "cached_input": 0, "output": 0}},
            "router_side": {"totals": {"calls": 0, "input": 0, "cached_input": 0, "output": 0}},
        }

    models_in = llm_stats.get("models") or {}
    models_out: dict[str, Any] = {}
    total_cost = 0.0
    total_saved = 0.0

    for model_name, raw_stats in models_in.items():
        if not isinstance(raw_stats, dict):
            continue
        rates = _resolve_rates(model_name)
        in_tok = int(raw_stats.get("input", 0) or 0)
        cached_tok = min(int(raw_stats.get("cached_input", 0) or 0), in_tok)
        out_tok = int(raw_stats.get("output", 0) or 0)
        uncached_tok = max(0, in_tok - cached_tok)
        cost = uncached_tok * rates[0] + cached_tok * rates[1] + out_tok * rates[2]
        saved = max(0.0, cached_tok * (rates[0] - rates[1]))
        total_cost += cost
        total_saved += saved
        models_out[model_name] = {
            "calls": int(raw_stats.get("calls", 0) or 0),
            "input": in_tok,
            "cached_input": cached_tok,
            "output": out_tok,
            "cost_usd": round(cost, 6),
            "cost_vnd": round(cost * usd_to_vnd),
            "saved_by_cache_usd": round(saved, 6),
        }

    return {
        "available": True,
        "scope": llm_stats.get("scope", "current_process"),
        "step_count": int(llm_stats.get("step_count", 0) or 0),
        "usd_to_vnd": usd_to_vnd,
        "cost_usd": round(total_cost, 6),
        "cost_vnd": round(total_cost * usd_to_vnd),
        "saved_by_cache_usd": round(total_saved, 6),
        "saved_by_cache_vnd": round(total_saved * usd_to_vnd),
        "cache_hit_rate": float(llm_stats.get("cache_hit_rate", 0.0) or 0.0),
        "totals": llm_stats.get("totals") or {"calls": 0, "input": 0, "cached_input": 0, "output": 0},
        "models": models_out,
        "agent_side": llm_stats.get("agent_side") or {},
        "router_side": llm_stats.get("router_side") or {},
    }


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


class UrbanSimLifecycleManager:
    """Thread/async-safe lifecycle controller for dynamic database simulation runs."""

    def __init__(self, workspace_root: Path | None = None):
        self._explicit_workspace_root = workspace_root
        self._project_locks: dict[str, asyncio.Lock] = {}
        self._watchers: dict[str, asyncio.Task[None]] = {}
        self._processes: dict[str, asyncio.subprocess.Process] = {}
        self._batch_tasks: dict[str, asyncio.Task[None]] = {}
        self._batch_cancelled: set[str] = set()

    def _workspace_root(self) -> Path:
        if self._explicit_workspace_root is not None:
            return Path(self._explicit_workspace_root).resolve()
        return Path(_configured_workspace_root()).resolve()

    def _lock_for(self, project_id: str) -> asyncio.Lock:
        if project_id not in self._project_locks:
            self._project_locks[project_id] = asyncio.Lock()
        return self._project_locks[project_id]

    def _sync_run_metrics(self, session: Session, run: UrbanSimRun) -> UrbanSimRun:
        run_dir = Path(run.run_dir)
        step_meta = _read_json_safe(run_dir / SOCIETY_STEP_JSON)
        pid_meta = _read_json_safe(run_dir / "pid.json")
        llm_stats = _read_json_safe(run_dir / LLM_STATS_JSON)

        prev_step = int(run.step_count or 0)
        prev_tokens = int(run.total_tokens or 0)
        prev_cost = float(run.total_cost_usd or 0.0)
        dirty = False

        if "step_count" in step_meta:
            new_step = int(step_meta.get("step_count") or 0)
            if new_step != prev_step:
                run.step_count = new_step
                dirty = True
        elif "step_count" in pid_meta:
            new_step = int(pid_meta.get("step_count") or 0)
            if new_step != prev_step:
                run.step_count = new_step
                dirty = True

        if llm_stats:
            cost_info = compute_run_cost(llm_stats)
            totals = cost_info.get("totals") or {}
            new_tokens = int(totals.get("input", 0)) + int(totals.get("output", 0))
            new_cost = float(cost_info.get("cost_usd", 0.0))
            if new_tokens != prev_tokens or new_cost != prev_cost:
                run.total_tokens = new_tokens
                run.total_cost_usd = new_cost
                dirty = True

        if dirty:
            run.updated_at = _utcnow_iso()
            session.add(run)
        return run

    async def reconcile_on_startup(self) -> None:
        """Reconcile any runs left in active states across container restarts (FND-QA-01 / FND-QA-13)."""
        ws = self._workspace_root()
        engine = get_engine(ws)
        with Session(engine) as session:
            active_runs = session.exec(
                select(UrbanSimRun).where(UrbanSimRun.status.in_(list(_ACTIVE_RUN_STATUSES)))
            ).all()
            for run in active_runs:
                run_dir = Path(run.run_dir)
                (run_dir / STOP_REQUESTED_FILE).unlink(missing_ok=True)
                pid_meta = _read_json_safe(run_dir / "pid.json")
                step_meta = _read_json_safe(run_dir / SOCIETY_STEP_JSON)
                pid_status = str(pid_meta.get("status") or "").lower()
                if _pid_alive(run.pid):
                    # Live process still exists in same PID namespace
                    continue
                self._sync_run_metrics(session, run)
                if pid_status == "completed":
                    run.status = "COMPLETED"
                    run.ended_at = run.ended_at or _utcnow_iso()
                elif pid_status == "completed_with_errors":
                    run.status = "COMPLETED_WITH_ERRORS"
                    run.ended_at = run.ended_at or _utcnow_iso()
                elif pid_status == "paused":
                    run.status = "PAUSED"
                    run.paused_at = run.paused_at or _utcnow_iso()
                    run.pause_reason = str(pid_meta.get("pause_reason") or "paused")
                elif step_meta and step_meta.get("pending_update") is None:
                    run.status = "PAUSED"
                    run.paused_at = _utcnow_iso()
                    run.pause_reason = "container_restarted"
                else:
                    run.status = "FAILED"
                    run.ended_at = _utcnow_iso()
                    run.error_message = (
                        str(pid_meta.get("error") or "")
                        or "Tiến trình mô phỏng bị ngắt đột ngột giữa tick khi container khởi động lại."
                    )
                run.pid = None
                session.add(run)
            session.commit()

    async def _spawn_cli(
        self,
        *,
        run_id: str,
        project_id: str,
        config_path: Path,
        steps_path: Path,
        run_dir: Path,
        resume: bool,
        env_overrides: dict[str, str] | None = None,
    ) -> int:
        ws = self._workspace_root()
        cmd = [
            sys.executable,
            "-m",
            "agentsociety2.society.cli",
            "--config",
            str(config_path),
            "--steps",
            str(steps_path),
            "--run-dir",
            str(run_dir),
            "--experiment-id",
            run_id,
            "--log-level",
            "INFO",
            "--log-file",
            str(run_dir / "output.log"),
        ]
        if resume:
            cmd.append("--resume")
        env = dict(os.environ)
        if env_overrides:
            for k, v in env_overrides.items():
                if v == "":
                    env.pop(k, None)
                else:
                    env[k] = v
        env["WORKSPACE_PATH"] = str(ws)
        stderr_path = run_dir / "stderr.log"
        stderr_path.parent.mkdir(parents=True, exist_ok=True)
        with open(stderr_path, "ab") as stderr_fp:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(ws),
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=stderr_fp,
                start_new_session=True,
            )
        self._processes[run_id] = proc
        task = asyncio.create_task(self._watch_process(run_id, project_id, proc, run_dir))
        self._watchers[run_id] = task
        return int(proc.pid)

    async def _watch_process(
        self,
        run_id: str,
        project_id: str,
        proc: asyncio.subprocess.Process,
        run_dir: Path,
    ) -> None:
        ws = self._workspace_root()
        engine = get_engine(ws)
        try:
            while proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except TimeoutError:
                    with Session(engine) as session:
                        run = session.get(UrbanSimRun, run_id)
                        if run is not None:
                            self._sync_run_metrics(session, run)
                            session.commit()
                    continue

            rc = int(proc.returncode or 0)
            pid_meta = _read_json_safe(run_dir / "pid.json")
            step_meta = _read_json_safe(run_dir / SOCIETY_STEP_JSON)
            pid_status = str(pid_meta.get("status") or "").lower()

            with Session(engine) as session:
                run = session.get(UrbanSimRun, run_id)
                if run is None:
                    return
                self._sync_run_metrics(session, run)
                run.pid = None
                if pid_status == "paused":
                    run.status = "PAUSED"
                    run.paused_at = _utcnow_iso()
                    run.pause_reason = str(pid_meta.get("pause_reason") or "user_requested")
                elif pid_status == "completed":
                    run.status = "COMPLETED"
                    run.ended_at = _utcnow_iso()
                    run.pause_reason = None
                elif pid_status == "completed_with_errors":
                    run.status = "COMPLETED_WITH_ERRORS"
                    run.ended_at = _utcnow_iso()
                elif (
                    rc == 0
                    and step_meta.get("pending_update") is None
                    and run.step_count >= run.total_steps
                    and run.total_steps > 0
                    and int(step_meta.get("completed_step_count", 0) or 0)
                    >= _count_expected_top_level_steps(run_dir)
                ):
                    run.status = "COMPLETED"
                    run.ended_at = _utcnow_iso()
                else:
                    run.status = "FAILED"
                    run.ended_at = _utcnow_iso()
                    stderr_tail = ""
                    stderr_file = run_dir / "stderr.log"
                    if stderr_file.is_file():
                        try:
                            stderr_tail = stderr_file.read_text(
                                encoding="utf-8", errors="replace"
                            ).strip()[-500:]
                        except OSError:
                            stderr_tail = ""
                    run.error_message = (
                        str(pid_meta.get("error") or "")
                        or stderr_tail
                        or f"Tiến trình mô phỏng kết thúc bất thường (exit={rc}). Xem output.log."
                    )
                run.updated_at = _utcnow_iso()
                repro = evaluate_run_reproducibility(run_dir)
                run.reproducibility_label = repro.get("label")
                run.canonical_events_hash = repro.get("canonical_events_hash")
                session.add(run)
                session.commit()
                if run.status in {"COMPLETED", "COMPLETED_WITH_ERRORS"}:
                    asyncio.create_task(
                        self._run_auto_research_dashboards(project_id, run_id, run_dir)
                    )
        finally:
            self._processes.pop(run_id, None)
            self._watchers.pop(run_id, None)

    async def _run_auto_research_dashboards(
        self,
        project_id: str,
        run_id: str,
        run_dir: Path,
    ) -> None:
        """Tự động chạy các Bộ Research Dashboard đang bật khi Run vừa kết thúc (0-byte read-only)."""
        try:
            from agentsociety2.backend.services.platform_resources import (
                resolve_behavior_llm_env_override,
                resolve_llm_env_override,
            )
            from agentsociety2.backend.services.urban_sim.db import (
                UrbanSimPersona,
                UrbanSimProject,
                UrbanSimResearchDashboard,
            )
            from agentsociety2.backend.services.urban_sim.research_dashboards import (
                ResearchTargetSelector,
                dashboard_row_to_dict,
                execute_research_dashboard_for_run,
                resolve_target_personas,
            )
            from agentsociety2.config.config import (
                get_llm_connection,
                is_behavior_llm_configured,
            )
            from agentsociety2.config.llm_dispatcher import LLMClient, ThinkingSettings

            ws = self._workspace_root()
            engine = get_engine(ws)
            with Session(engine) as session:
                proj = session.get(UrbanSimProject, project_id)
                if proj is None:
                    return
                dashboards = list(
                    session.exec(
                        select(UrbanSimResearchDashboard)
                        .where(UrbanSimResearchDashboard.project_id == project_id)
                        .order_by(UrbanSimResearchDashboard.sort_order, UrbanSimResearchDashboard.created_at)
                    ).all()
                )
                active_dashboards = [
                    dashboard_row_to_dict(d)
                    for d in dashboards
                    if bool(d.enabled) and bool(d.auto_run_post_simulation)
                ]
                if not active_dashboards:
                    return
                persona_rows = list(
                    session.exec(
                        select(UrbanSimPersona)
                        .where(UrbanSimPersona.project_id == project_id)
                        .order_by(UrbanSimPersona.agent_id)
                    ).all()
                )
                personas = [
                    {
                        "agent_id": int(p.agent_id),
                        "full_name": p.full_name,
                        "role_code": p.role_code,
                        "role_title": p.role_title,
                        "department": p.department,
                        "group_type": p.group_type,
                        "software_access_enabled": bool(p.software_access_enabled),
                        "is_active": bool(p.is_active),
                    }
                    for p in persona_rows
                ]
                beh_env = resolve_behavior_llm_env_override(
                    session, getattr(proj, "behavior_llm_config_id", None), ws
                )
                def_env = resolve_llm_env_override(session, proj.llm_config_id, ws)
                enable_dual = bool(getattr(proj, "enable_dual_model_behavior", True))

            from agentsociety2.backend.services.urban_sim.research_dashboards import (
                resolve_dashboard_interview_clients,
            )

            client, model_name, llm_role, fallback_client, fallback_model = resolve_dashboard_interview_clients(
                beh_env=beh_env,
                def_env=def_env,
                enable_dual=enable_dual,
            )

            # Honor variant-level auto_run_dashboard_ids if specified in v3_manifest.json
            manifest_path = run_dir / "init" / "v3_manifest.json"
            wanted_dash_ids: list[str] = []
            if manifest_path.is_file():
                try:
                    m_obj = json.loads(manifest_path.read_text(encoding="utf-8"))
                    cf_cfg = m_obj.get("counterfactual_config") if isinstance(m_obj, dict) else None
                    if isinstance(cf_cfg, dict) and isinstance(cf_cfg.get("auto_run_dashboard_ids"), list):
                        wanted_dash_ids = [str(x).strip() for x in cf_cfg["auto_run_dashboard_ids"] if str(x).strip()]
                except Exception:
                    wanted_dash_ids = []

            dashboards_to_run = (
                [d for d in active_dashboards if d.get("id") in wanted_dash_ids]
                if wanted_dash_ids
                else active_dashboards
            )
            if not dashboards_to_run:
                dashboards_to_run = active_dashboards

            dash_sem = asyncio.Semaphore(2)

            async def _run_dash(d: dict[str, Any]) -> None:
                sel = ResearchTargetSelector.model_validate(d.get("target_selector") or {})
                matched = resolve_target_personas(personas, sel)
                if not matched:
                    return
                async with dash_sem:
                    await execute_research_dashboard_for_run(
                        run_dir,
                        d,
                        matched,
                        llm_client=client,
                        model_name=model_name,
                        llm_role=llm_role,
                        fallback_llm_client=fallback_client,
                        fallback_model_name=fallback_model,
                    )

            await asyncio.gather(*(_run_dash(d) for d in dashboards_to_run), return_exceptions=True)
        except Exception as exc:
            logger.warning("Auto research dashboards for run %s skipped: %s", run_id, exc)

    def _assert_no_active_run(
        self,
        session: Session,
        project_id: str,
        *,
        experiment_batch_id: str | None = None,
        max_parallel_k: int = 1,
    ) -> None:
        active_runs = list(
            session.exec(
                select(UrbanSimRun).where(
                    UrbanSimRun.project_id == project_id,
                    UrbanSimRun.status.in_(list(_ACTIVE_RUN_STATUSES)),
                )
            ).all()
        )
        if not active_runs:
            return
        if experiment_batch_id is None:
            active = active_runs[0]
            raise HTTPException(
                status_code=409,
                detail=f"Dự án đang có Run '{active.id}' ở trạng thái '{active.status}'. Hãy đợi hoặc Pause trước khi bắt đầu Run mới.",
            )
        foreign = [r for r in active_runs if r.experiment_batch_id != experiment_batch_id]
        if foreign:
            raise HTTPException(
                status_code=409,
                detail=f"Dự án đang có Run '{foreign[0].id}' thuộc phiên khác đang chạy ({foreign[0].status}).",
            )
        if len(active_runs) >= max(1, int(max_parallel_k or 1)):
            raise HTTPException(
                status_code=409,
                detail=f"Batch '{experiment_batch_id}' đang đạt giới hạn song song K={max_parallel_k}.",
            )

    async def start_run(
        self,
        project_id: str,
        *,
        experiment_batch_id: str | None = None,
        variant_key: str | None = None,
        run_seed: int | None = None,
        enable_emergency_skills: bool | None = None,
        disable_portal_env: bool = False,
        connector_cache_mode_override: str | None = None,
        connector_quota_divisor: int = 1,
        reproducibility_mode: str = "STATISTICAL",
        portal_credential_overrides: dict[str, dict[str, str]] | None = None,
        max_parallel_k: int = 1,
        extra_env_overrides: dict[str, str] | None = None,
        humanity_overrides: dict[str, Any] | None = None,
        counterfactual_config: dict[str, Any] | None = None,
    ) -> UrbanSimRun:
        ws = self._workspace_root()
        engine = get_engine(ws)
        async with self._lock_for(project_id):
            with Session(engine) as session:
                project = session.get(UrbanSimProject, project_id)
                if project is None:
                    raise HTTPException(status_code=404, detail="Không tìm thấy dự án")
                self._assert_no_active_run(
                    session,
                    project_id,
                    experiment_batch_id=experiment_batch_id,
                    max_parallel_k=max_parallel_k,
                )

                from agentsociety2.backend.services.platform_resources import (
                    resolve_behavior_llm_env_override,
                    resolve_llm_env_override,
                )

                llm_env_overrides = resolve_llm_env_override(
                    session, project.llm_config_id, ws
                )
                beh_overrides = resolve_behavior_llm_env_override(
                    session, getattr(project, "behavior_llm_config_id", None), ws
                )
                if beh_overrides:
                    llm_env_overrides = {**llm_env_overrides, **beh_overrides}

                personas = session.exec(
                    select(UrbanSimPersona).where(UrbanSimPersona.project_id == project_id)
                ).all()
                atlas = session.get(UrbanSimAtlasConfig, project_id)
                zones = session.exec(
                    select(UrbanSimZone).where(UrbanSimZone.project_id == project_id)
                ).all()
                checkpoints = session.exec(
                    select(UrbanSimCheckpoint)
                    .where(UrbanSimCheckpoint.project_id == project_id)
                    .order_by(UrbanSimCheckpoint.sort_order, UrbanSimCheckpoint.name)  # type: ignore[arg-type]
                ).all()
                connectors = session.exec(
                    select(UrbanSimConnector)
                    .where(UrbanSimConnector.project_id == project_id)
                    .order_by(UrbanSimConnector.connector_key)
                ).all()
                event_templates = session.exec(
                    select(UrbanSimEventTemplate)
                    .where(UrbanSimEventTemplate.project_id == project_id)
                    .order_by(UrbanSimEventTemplate.template_key)
                ).all()
                event_schedules = session.exec(
                    select(UrbanSimEventSchedule)
                    .where(UrbanSimEventSchedule.project_id == project_id)
                    .order_by(UrbanSimEventSchedule.start_offset_minutes)
                ).all()
                prev_runs = session.exec(
                    select(UrbanSimRun).where(UrbanSimRun.project_id == project_id)
                ).all()
                next_num = max([r.run_number for r in prev_runs], default=0) + 1
                run_id = f"urbrun_{next_num:03d}_{uuid.uuid4().hex[:6]}"
                run_dir = (ws / "urban_sim_runs" / project.slug / run_id).resolve()

                try:
                    bundle = compile_run_from_db(
                        project=project,
                        personas=list(personas),
                        atlas=atlas,
                        zones=list(zones),
                        checkpoints=list(checkpoints),
                        connectors=list(connectors),
                        event_templates=list(event_templates),
                        event_schedules=list(event_schedules),
                        run_seed=run_seed,
                        enable_emergency_skills=enable_emergency_skills,
                        disable_portal_env=disable_portal_env,
                        connector_cache_mode_override=connector_cache_mode_override,
                        connector_quota_divisor=connector_quota_divisor,
                        reproducibility_mode=reproducibility_mode,
                        portal_credential_overrides=portal_credential_overrides,
                        humanity_overrides=humanity_overrides,
                        counterfactual_config=counterfactual_config,
                        run_dir=run_dir,
                        workspace_root=ws,
                        session=session,
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc

                run = UrbanSimRun(
                    id=run_id,
                    project_id=project_id,
                    run_number=next_num,
                    run_dir=str(run_dir),
                    status="STARTING",
                    step_count=0,
                    total_steps=int(max(1, project.num_steps)),
                    active_agent_count=bundle.active_agent_count,
                    pilot_mode=bool(project.pilot_mode),
                    router_type=project.router_type,
                    experiment_batch_id=experiment_batch_id,
                    variant_key=variant_key,
                    run_seed=int(run_seed if run_seed is not None else 42),
                    started_at=_utcnow_iso(),
                )
                session.add(run)
                session.commit()
                session.refresh(run)

            merged_env = dict(llm_env_overrides or {})
            merged_env["AGENTSOCIETY_SEED"] = str(int(run_seed if run_seed is not None else 42))
            merged_env["AGENTSOCIETY_RUN_DIR"] = str(run_dir)
            if extra_env_overrides:
                merged_env.update(extra_env_overrides)

            try:
                pid = await self._spawn_cli(
                    run_id=run_id,
                    project_id=project_id,
                    config_path=bundle.config_path,
                    steps_path=bundle.steps_path,
                    run_dir=run_dir,
                    resume=False,
                    env_overrides=merged_env,
                )
            except Exception as exc:
                with Session(engine) as session:
                    failed_run = session.get(UrbanSimRun, run_id)
                    if failed_run is not None:
                        failed_run.status = "FAILED"
                        failed_run.error_message = str(exc)
                        failed_run.ended_at = _utcnow_iso()
                        session.add(failed_run)
                        session.commit()
                raise HTTPException(status_code=500, detail=f"Không thể khởi chạy tiến trình: {exc}") from exc

            with Session(engine) as session:
                live_run = session.get(UrbanSimRun, run_id)
                assert live_run is not None
                live_run.pid = pid
                live_run.status = "RUNNING"
                live_run.updated_at = _utcnow_iso()
                session.add(live_run)
                session.commit()
                session.refresh(live_run)
                return live_run

    async def pause_run(self, project_id: str, run_id: str) -> UrbanSimRun:
        ws = self._workspace_root()
        engine = get_engine(ws)
        async with self._lock_for(project_id):
            with Session(engine) as session:
                run = session.get(UrbanSimRun, run_id)
                if run is None or run.project_id != project_id:
                    raise HTTPException(status_code=404, detail="Không tìm thấy Run")
                if run.status not in {"STARTING", "RUNNING"}:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Không thể Pause Run ở trạng thái '{run.status}'",
                    )
                run_dir = Path(run.run_dir)
                atomic_write_text(run_dir / STOP_REQUESTED_FILE, "user_requested\n")
                run.status = "PAUSING"
                run.pause_reason = "user_requested"
                run.updated_at = _utcnow_iso()
                session.add(run)
                session.commit()
                session.refresh(run)
                return run

    async def resume_run(self, project_id: str, run_id: str) -> UrbanSimRun:
        ws = self._workspace_root()
        engine = get_engine(ws)
        async with self._lock_for(project_id):
            with Session(engine) as session:
                self._assert_no_active_run(session, project_id)
                run = session.get(UrbanSimRun, run_id)
                if run is None or run.project_id != project_id:
                    raise HTTPException(status_code=404, detail="Không tìm thấy Run")
                if run.status not in {"PAUSED", "FAILED", "COMPLETED_WITH_ERRORS"}:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Chỉ có thể Resume khi Run đang ở trạng thái PAUSED/FAILED (hiện tại: {run.status})",
                    )
                run_dir = Path(run.run_dir)
                if not (run_dir / SOCIETY_JSON).is_file():
                    raise HTTPException(
                        status_code=409,
                        detail="Run chưa có checkpoint SOCIETY.json. Hãy bấm Restart để tạo Run mới.",
                    )
                step_meta = _read_json_safe(run_dir / SOCIETY_STEP_JSON)
                if step_meta.get("pending_update") is not None:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Checkpoint bị gián đoạn giữa tick (pending_update={step_meta.get('pending_update')}). Hãy bấm Restart để áp dụng cấu hình DB vào Run mới.",
                    )
                config_path = run_dir / "init" / "init_config.json"
                steps_path = run_dir / "init" / "steps.yaml"
                if not config_path.is_file() or not steps_path.is_file():
                    raise HTTPException(status_code=409, detail="Thiếu file init_config.json / steps.yaml của Run")
                (run_dir / STOP_REQUESTED_FILE).unlink(missing_ok=True)
                from agentsociety2.backend.services.platform_resources import (
                    resolve_behavior_llm_env_override,
                    resolve_llm_env_override,
                )

                proj = session.get(UrbanSimProject, project_id)
                llm_env_overrides = resolve_llm_env_override(
                    session, proj.llm_config_id if proj else None, ws
                )
                if proj is not None:
                    beh_overrides = resolve_behavior_llm_env_override(
                        session, getattr(proj, "behavior_llm_config_id", None), ws
                    )
                    if beh_overrides:
                        llm_env_overrides = {**llm_env_overrides, **beh_overrides}

                run.status = "RESUMING"
                run.pause_reason = None
                run.error_message = None
                run.ended_at = None
                run.updated_at = _utcnow_iso()
                session.add(run)
                session.commit()

            pid = await self._spawn_cli(
                run_id=run_id,
                project_id=project_id,
                config_path=config_path,
                steps_path=steps_path,
                run_dir=run_dir,
                resume=True,
                env_overrides=llm_env_overrides,
            )
            with Session(engine) as session:
                live_run = session.get(UrbanSimRun, run_id)
                assert live_run is not None
                live_run.pid = pid
                live_run.status = "RUNNING"
                live_run.updated_at = _utcnow_iso()
                session.add(live_run)
                session.commit()
                session.refresh(live_run)
                return live_run

    async def restart_run(self, project_id: str) -> UrbanSimRun:
        """Compile latest DB configuration and start a fresh Run."""
        return await self.start_run(project_id)

    async def delete_run(self, project_id: str, run_id: str) -> None:
        ws = self._workspace_root()
        engine = get_engine(ws)
        async with self._lock_for(project_id):
            with Session(engine) as session:
                run = session.get(UrbanSimRun, run_id)
                if run is None or run.project_id != project_id:
                    raise HTTPException(status_code=404, detail="Không tìm thấy Run")
                if run.status in _ACTIVE_RUN_STATUSES:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Không thể xóa Run đang chạy ({run.status}). Hãy Pause trước.",
                    )
                safe_dir = resolve_urban_sim_run_dir(ws, run.run_dir)
                from agentsociety2.backend.services.urban_sim.competency import (
                    get_competency_audit_manager,
                )

                await get_competency_audit_manager().cancel_audit_for_run(run_id)
                if safe_dir.exists():
                    shutil.rmtree(safe_dir, ignore_errors=True)
                from agentsociety2.backend.services.urban_sim.playback import (
                    evict_playback_cache,
                )

                evict_playback_cache(safe_dir)
                session.delete(run)
                session.commit()

    async def start_experiment_batch(self, project_id: str, batch_id: str) -> UrbanSimExperimentBatch:
        ws = self._workspace_root()
        engine = get_engine(ws)
        with Session(engine) as session:
            batch = session.get(UrbanSimExperimentBatch, batch_id)
            if batch is None or batch.project_id != project_id:
                raise HTTPException(status_code=404, detail="Không tìm thấy Batch thí nghiệm")
            if batch.status == "RUNNING":
                raise HTTPException(status_code=409, detail="Batch đang chạy.")
            self._assert_no_active_run(
                session,
                project_id,
                experiment_batch_id=batch_id,
                max_parallel_k=int(batch.effective_parallel_k or 1),
            )
            batch.status = "RUNNING"
            batch.started_at = _utcnow_iso()
            batch.ended_at = None
            batch.updated_at = _utcnow_iso()
            session.add(batch)
            session.commit()
            session.refresh(batch)

        self._batch_cancelled.discard(batch_id)
        task = asyncio.create_task(self._execute_batch_task(project_id, batch_id))
        self._batch_tasks[batch_id] = task
        return batch

    async def _execute_batch_task(self, project_id: str, batch_id: str) -> None:
        ws = self._workspace_root()
        engine = get_engine(ws)
        with Session(engine) as session:
            batch = session.get(UrbanSimExperimentBatch, batch_id)
            if batch is None:
                return
            eff_k = max(1, min(4, int(batch.effective_parallel_k or 1)))
            variants = json.loads(batch.variants_json or "[]")
            seeds = json.loads(batch.seeds_json or "[42]")
            disable_portal = bool(batch.disable_portal_env)
            repro_mode = str(batch.reproducibility_mode or "STATISTICAL").upper()
            pools = json.loads(batch.portal_account_pools_json or "[]")
            if not isinstance(pools, list):
                pools = []

        jobs: list[tuple[dict[str, Any], int]] = []
        for var in (variants if isinstance(variants, list) and variants else [{"variant_key": "default", "enable_emergency_skills": False}]):
            if not isinstance(var, dict):
                continue
            for sd in (seeds if isinstance(seeds, list) and seeds else [42]):
                jobs.append((var, int(sd)))

        sem = asyncio.Semaphore(eff_k)
        slot_queue: asyncio.Queue[int] = asyncio.Queue()
        for sidx in range(eff_k):
            slot_queue.put_nowait(sidx)
        quota_file = str((ws / ".agentsociety" / f"batch_quota_{batch_id}.lock").resolve())

        async def _run_one(var: dict[str, Any], sd: int) -> None:
            if batch_id in self._batch_cancelled:
                return
            async with sem:
                if batch_id in self._batch_cancelled:
                    return
                slot_idx = await slot_queue.get()
                try:
                    pool_ov = pools[slot_idx] if slot_idx < len(pools) and isinstance(pools[slot_idx], dict) else None
                    extra_env = {
                        "AGENTSOCIETY_SHARED_LLM_QUOTA": "8",
                        "AGENTSOCIETY_SHARED_QUOTA_FILE": quota_file,
                        "AGENTSOCIETY_MAX_CHROMIUM_PER_RUN": "1",
                    }
                    if repro_mode == "REPLAY_STRICT":
                        extra_env["AGENTSOCIETY_LLM_REPLAY_MODE"] = "replay_strict"
                        tape_p = var.get("llm_tape_path") or str((ws / ".agentsociety" / f"llm_tape_{batch_id}.jsonl").resolve())
                        extra_env["AGENTSOCIETY_LLM_TAPE_PATH"] = str(tape_p)
                    run_row = await self.start_run(
                        project_id,
                        experiment_batch_id=batch_id,
                        variant_key=str(var.get("variant_key") or "default"),
                        run_seed=sd,
                        enable_emergency_skills=bool(var.get("enable_emergency_skills", False)),
                        disable_portal_env=bool(var.get("disable_portal_env", disable_portal)),
                        connector_cache_mode_override=var.get("connector_cache_mode_override"),
                        connector_quota_divisor=eff_k,
                        reproducibility_mode=repro_mode,
                        portal_credential_overrides=pool_ov,
                        max_parallel_k=eff_k,
                        extra_env_overrides=extra_env,
                        humanity_overrides=(
                            var.get("humanity_overrides")
                            if isinstance(var.get("humanity_overrides"), dict)
                            else None
                        ),
                        counterfactual_config={
                            "branch_label": str(var.get("variant_key") or "default"),
                            "whisper_thought": var.get("whisper_thought"),
                            "whisper_target_selector": var.get("whisper_target_selector"),
                            "whisper_poignancy": var.get("whisper_poignancy", 0.85),
                            "policy_notice": var.get("policy_notice"),
                            "auto_run_dashboard_ids": var.get("auto_run_dashboard_ids") or [],
                        }
                        if any(
                            var.get(k)
                            for k in (
                                "whisper_thought",
                                "policy_notice",
                                "auto_run_dashboard_ids",
                            )
                        )
                        else None,
                    )
                    watcher = self._watchers.get(run_row.id)
                    if watcher is not None:
                        await watcher
                finally:
                    slot_queue.put_nowait(slot_idx)

        try:
            await asyncio.gather(*[_run_one(v, s) for v, s in jobs], return_exceptions=True)
            final_status = "CANCELLED" if batch_id in self._batch_cancelled else "COMPLETED"
        except Exception:
            final_status = "FAILED"
        finally:
            self._batch_tasks.pop(batch_id, None)

        with Session(engine) as session:
            b = session.get(UrbanSimExperimentBatch, batch_id)
            if b is not None:
                b.status = final_status
                b.ended_at = _utcnow_iso()
                b.updated_at = _utcnow_iso()
                session.add(b)
                session.commit()

    async def cancel_experiment_batch(self, project_id: str, batch_id: str) -> UrbanSimExperimentBatch:
        ws = self._workspace_root()
        engine = get_engine(ws)
        self._batch_cancelled.add(batch_id)
        with Session(engine) as session:
            batch = session.get(UrbanSimExperimentBatch, batch_id)
            if batch is None or batch.project_id != project_id:
                raise HTTPException(status_code=404, detail="Không tìm thấy Batch thí nghiệm")
            active_runs = session.exec(
                select(UrbanSimRun).where(
                    UrbanSimRun.project_id == project_id,
                    UrbanSimRun.experiment_batch_id == batch_id,
                    UrbanSimRun.status.in_(list(_ACTIVE_RUN_STATUSES)),
                )
            ).all()
            for r in active_runs:
                atomic_write_text(Path(r.run_dir) / STOP_REQUESTED_FILE, "batch_cancelled\n")
            batch.status = "CANCELLED"
            batch.ended_at = _utcnow_iso()
            batch.updated_at = _utcnow_iso()
            session.add(batch)
            session.commit()
            session.refresh(batch)
            return batch


def _count_expected_top_level_steps(run_dir: Path) -> int:
    """Đọc số lượng step cấp 1 từ ``init/steps.yaml`` (mặc định 1 nếu không đọc được)."""
    import yaml

    steps_path = run_dir / "init" / "steps.yaml"
    if not steps_path.is_file():
        return 1
    try:
        parsed = yaml.safe_load(steps_path.read_text(encoding="utf-8"))
        steps = parsed.get("steps") if isinstance(parsed, dict) else None
        if isinstance(steps, list) and steps:
            return len(steps)
    except Exception:
        pass
    return 1


def derive_execution_phase(
    run_dir: Path, run_status: str, step_count: int, total_steps: int
) -> str:
    """Suy ra giai đoạn thực thi hiện tại của Run: PRE_INTENTION | PRE_QUIZ | SIMULATING | POST_DEBRIEF | POST_QUIZ | DONE."""
    import yaml

    if str(run_status or "").upper() in {"COMPLETED", "COMPLETED_WITH_ERRORS", "FAILED"}:
        return "DONE"
    steps_path = run_dir / "init" / "steps.yaml"
    steps: list[dict[str, Any]] = []
    if steps_path.is_file():
        try:
            parsed = yaml.safe_load(steps_path.read_text(encoding="utf-8"))
            raw = parsed.get("steps") if isinstance(parsed, dict) else None
            if isinstance(raw, list):
                steps = [s for s in raw if isinstance(s, dict)]
        except Exception:
            steps = []
    step_meta = _read_json_safe(run_dir / SOCIETY_STEP_JSON)
    if (
        run_status in _ACTIVE_RUN_STATUSES
        and str(step_meta.get("tick_mode") or "") == "fractal_drainage"
    ):
        return "DRAINING"
    if not steps or len(steps) == 1:
        return "SIMULATING" if run_status in _ACTIVE_RUN_STATUSES or step_count < total_steps else "DONE"
    completed = int(step_meta.get("completed_step_count", 0) or 0)
    if completed >= len(steps):
        return "DONE"
    cur = steps[completed]
    if cur.get("type") == "questionnaire":
        qid = str(cur.get("questionnaire_id") or "").strip()
        if qid == "bql_sociological_debrief":
            return "POST_DEBRIEF"
        if qid == "bql_competency_post" or "post" in qid:
            return "POST_QUIZ"
        if qid == "g3_say_do_pre_shift_intention" or "pre_shift" in qid or "intention" in qid:
            return "PRE_INTENTION"
        return "PRE_QUIZ"
    return "SIMULATING"
