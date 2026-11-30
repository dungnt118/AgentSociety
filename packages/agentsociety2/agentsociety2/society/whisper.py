"""Can thiệp Nội tâm Phản thực tế (*Whisper*) cho AgentSociety (Gate G4 — ``INV-H07``).

Khác với mệnh lệnh ép buộc từ bên ngoài, *Whisper* gieo một suy nghĩ nội tâm
(``source="whisper_intervention"``) trực tiếp vào dòng ký ức ``memory/episodes.jsonl``
của tác tử. Tác tử vẫn tự quyết định hành động tiếp theo thông qua vòng suy luận thật.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentsociety2.agent.memory import AgentMemoryStore


class WhisperRecord(BaseModel):
    """Bản ghi một lần thì thầm nội tâm vào tác tử."""

    whisper_id: str
    agent_id: int
    thought: str
    poignancy: float = 0.85
    branch_label: str | None = None
    sim_time: str
    step_count: int = 0
    episode_id: str | None = None
    created_at: str


class WhisperDispatchSummary(BaseModel):
    """Tổng hợp kết quả phát Whisper tới một hoặc nhiều tác tử."""

    thought: str
    poignancy: float = 0.85
    branch_label: str | None = None
    target_agent_ids: list[int] = Field(default_factory=list)
    records: list[WhisperRecord] = Field(default_factory=list)


def _agent_dir_for_id(workspace_root: Path, agent_id: int) -> Path:
    root = Path(workspace_root)
    for cand in (
        root / "agents" / f"agent_{int(agent_id):04d}",
        root / "agents" / f"agent_{int(agent_id)}",
    ):
        if cand.is_dir():
            return cand
    return root / "agents" / f"agent_{int(agent_id):04d}"


def apply_whisper_to_agent_workspace(
    workspace_root: Path,
    agent_id: int,
    thought: str,
    *,
    poignancy: float = 0.85,
    sim_time: datetime | str | None = None,
    tick: int = 0,
    step_count: int = 0,
    branch_label: str | None = None,
) -> WhisperRecord:
    """Tiêm một suy nghĩ nội tâm (``source="whisper_intervention"``) vào tác tử."""
    clean_thought = " ".join(str(thought or "").strip().split())
    if not clean_thought:
        raise ValueError("Whisper thought must be non-empty")

    ws_root = Path(workspace_root)
    agent_dir = _agent_dir_for_id(ws_root, int(agent_id))
    agent_dir.mkdir(parents=True, exist_ok=True)

    if isinstance(sim_time, datetime):
        t_dt = sim_time
    elif isinstance(sim_time, str) and sim_time.strip():
        try:
            t_dt = datetime.fromisoformat(sim_time.strip())
        except ValueError:
            t_dt = datetime.now(timezone.utc)
    else:
        t_dt = datetime.now(timezone.utc)

    imp = max(0.0, min(1.0, float(poignancy)))
    store = AgentMemoryStore(agent_dir, agent_id=int(agent_id))
    written = store.append_episodes(
        [
            {
                "type": "observation",
                "importance": imp,
                "keywords": ["whisper", "inner_thought", "counterfactual"],
                "text": f"[Suy nghĩ nội tâm bất chợt] {clean_thought}",
                "source": "whisper_intervention",
            }
        ],
        tick=int(tick),
        t=t_dt,
        step_count=int(step_count),
    )
    ep_id = str(written[0]["id"]) if written else None

    rec = WhisperRecord(
        whisper_id=f"wsp_{uuid.uuid4().hex[:10]}",
        agent_id=int(agent_id),
        thought=clean_thought,
        poignancy=round(imp, 3),
        branch_label=(branch_label or "").strip() or None,
        sim_time=t_dt.isoformat(),
        step_count=int(step_count),
        episode_id=ep_id,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    artifacts_dir = ws_root / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    log_path = artifacts_dir / "whisper_events.jsonl"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec.model_dump(mode="json"), ensure_ascii=False) + "\n")
    return rec


def list_whisper_events(workspace_root: Path) -> list[dict[str, Any]]:
    """Đọc lịch sử các can thiệp Whisper của một phiên chạy."""
    log_path = Path(workspace_root) / "artifacts" / "whisper_events.jsonl"
    if not log_path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                out.append(obj)
        except ValueError:
            continue
    return out
