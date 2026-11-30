"""Phỏng vấn Nội tâm Không làm bẩn Ký ức (*Stateless Interview* — Gate G4 / ``INV-H07``).

Cam kết khoa học bất biến:
1. Chỉ đọc trên thư mục ``agents/agent_<id>/`` — **0 byte thay đổi**, xác thực bằng
   SHA-256 toàn bộ tệp dưới workspace tác tử trước và sau cuộc phỏng vấn.
2. Dùng :class:`~agentsociety2.agent.memory_retrieval.HybridMemoryRetriever` ở chế độ
   truy xuất thuần túy (tối đa ``top_k=30`` mục), tuyệt đối không ghi ``last_accessed``,
   không gọi ``persist_agent_json``, không thêm episode mới.
3. Luôn trả kèm cảnh báo **Chống Nhân Hóa (*Anti-Anthropomorphism Safety Notice*)**.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from agentsociety2.agent.dual_model_router import build_behavioral_realism_system_directive
from agentsociety2.agent.memory_retrieval import HybridMemoryRetriever

ANTI_ANTHROPOMORPHISM_SAFETY_NOTICE_VI = (
    "Cảnh báo Chống Nhân Hóa (Safety Notice): Phản hồi dưới đây là suy diễn mô phỏng "
    "từ mô hình ngôn ngữ dựa trên hồ sơ nhân vật và ký ức đã ghi nhận — KHÔNG phải ý thức thật, "
    "tâm lý người thật hay lời khai pháp lý. Cuộc phỏng vấn chạy ở chế độ Chỉ đọc (0 byte ghi vào trí nhớ)."
)


class InterviewEvidenceItem(BaseModel):
    """Một mục ký ức hoặc phản tư đã được gọi lên để trả lời câu hỏi."""

    item_id: str
    source_kind: str
    step_index: int = 0
    score: float = 0.0
    text: str


class InterviewTurnResult(BaseModel):
    """Kết quả trả lời cho từng câu hỏi phỏng vấn."""

    question: str
    answer: str
    cited_ids: list[str] = Field(default_factory=list)


class InterviewSessionResult(BaseModel):
    """Hồ sơ một phiên phỏng vấn chỉ đọc xác thực 0-byte mutation."""

    agent_id: int
    agent_name: str
    readonly: bool = True
    top_k_memories: int = 30
    llm_role_used: str = "behavior"
    llm_model_used: str = ""
    recalled_count: int = 0
    recalled_memories: list[InterviewEvidenceItem] = Field(default_factory=list)
    turns: list[InterviewTurnResult] = Field(default_factory=list)
    workspace_sha256_before: str = ""
    workspace_sha256_after: str = ""
    zero_mutation_verified: bool = True
    safety_notice_vi: str = ANTI_ANTHROPOMORPHISM_SAFETY_NOTICE_VI


def _resolve_agent_dir(workspace_root: Path, agent_id: int) -> Path:
    root = Path(workspace_root)
    for cand in (
        root / "agents" / f"agent_{int(agent_id):04d}",
        root / "agents" / f"agent_{int(agent_id)}",
    ):
        if cand.is_dir():
            return cand
    raise FileNotFoundError(f"Agent directory not found for agent_id={agent_id} in {root}")


def compute_agent_dir_sha256(agent_dir: Path) -> str:
    """Tính mã băm SHA-256 quyết định trên toàn bộ đường dẫn tương đối & byte tệp dưới ``agent_dir``."""
    agent_dir = Path(agent_dir)
    if not agent_dir.is_dir():
        return hashlib.sha256(b"").hexdigest()
    hasher = hashlib.sha256()
    files = sorted(p for p in agent_dir.rglob("*") if p.is_file())
    for fp in files:
        rel = fp.relative_to(agent_dir).as_posix()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(fp.read_bytes())
        hasher.update(b"\n")
    return hasher.hexdigest()


def _read_json_readonly(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _read_jsonl_readonly(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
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


async def interview_agent_readonly(
    workspace_root: Path,
    agent_id: int,
    questions: list[str] | str,
    *,
    readonly: bool = True,
    top_k_memories: int = 30,
    llm_client: Any = None,
    model_name: str | None = None,
    llm_role: str = "behavior",
    sim_time: datetime | None = None,
    verify_zero_mutation: bool = True,
) -> InterviewSessionResult:
    """Phỏng vấn trực tiếp nhân vật ở chế độ chỉ đọc (0-byte mutation guaranteed)."""
    if not readonly:
        raise ValueError(
            "INV-H07 violation: AgentSociety.interview() only supports readonly=True to guarantee 0-byte memory integrity."
        )

    ws_root = Path(workspace_root)
    agent_dir = _resolve_agent_dir(ws_root, int(agent_id))
    sha_before = compute_agent_dir_sha256(agent_dir)

    q_list = (
        [str(questions).strip()]
        if isinstance(questions, str)
        else [str(q).strip() for q in questions if str(q).strip()]
    )
    if not q_list:
        raise ValueError("At least one interview question is required")

    ag_json = _read_json_readonly(agent_dir / "AGENT.json") or {}
    profile = ag_json.get("profile") if isinstance(ag_json.get("profile"), dict) else {}
    agent_name = str(
        ag_json.get("name")
        or profile.get("name")
        or profile.get("full_name")
        or f"Agent #{agent_id}"
    )
    spec_raw = profile.get("identity_spec") if isinstance(profile.get("identity_spec"), dict) else None
    identity_l2 = _read_json_readonly(agent_dir / "memory" / "identity_l2.json") or {}
    epistemic_map = _read_json_readonly(agent_dir / "memory" / "epistemic_map.json") or {}

    episodes = _read_jsonl_readonly(agent_dir / "memory" / "episodes.jsonl")
    reflections = _read_jsonl_readonly(agent_dir / "memory" / "reflections.jsonl")
    candidates: list[dict[str, Any]] = []
    for ep in episodes:
        row = dict(ep)
        row["_source_kind"] = "episode"
        candidates.append(row)
    for rf in reflections:
        row = dict(rf)
        row["_source_kind"] = "reflection"
        candidates.append(row)

    # Resolve current simulation time strictly read-only
    resolved_time = sim_time
    if resolved_time is None:
        raw_t = ag_json.get("current_time")
        if isinstance(raw_t, str) and raw_t.strip():
            try:
                resolved_time = datetime.fromisoformat(raw_t.strip())
            except ValueError:
                resolved_time = datetime.now(timezone.utc)
        else:
            resolved_time = datetime.now(timezone.utc)

    combined_query = " | ".join(q_list)[:600]
    k_limit = max(1, min(30, int(top_k_memories or 30)))
    retriever = HybridMemoryRetriever(workspace_root=None)
    scored_items, _mode = await retriever.aretrieve(
        combined_query,
        candidates,
        sim_time=resolved_time,
        limit=k_limit,
        include_superseded=False,
    )

    if not scored_items and candidates:
        # Surface recent memories read-only if lexical match was sparse
        recalled_items = [
            InterviewEvidenceItem(
                item_id=str(item.get("id") or "mem"),
                source_kind=str(item.get("_source_kind") or "episode"),
                step_index=int(item.get("step_index") or item.get("step_count") or 0),
                score=0.5,
                text=str(item.get("text") or "")[:360],
            )
            for item in reversed(candidates[-min(k_limit, len(candidates)) :])
        ]
    else:
        recalled_items = [
            InterviewEvidenceItem(
                item_id=s.item_id,
                source_kind=s.source_kind,
                step_index=s.step_index,
                score=s.final_score,
                text=s.text[:360],
            )
            for s in scored_items
        ]

    # Always prepare LLM client safely without mutating workspace
    effective_client = llm_client
    effective_model = model_name
    effective_role = llm_role
    if effective_client is None:
        from agentsociety2.config.config import is_behavior_llm_configured
        from agentsociety2.config.llm_dispatcher import build_client_for_role

        if is_behavior_llm_configured():
            effective_client = build_client_for_role("behavior")
            effective_role = "behavior"
        else:
            effective_client = build_client_for_role("default")
            effective_role = "default"
    effective_model = effective_model or getattr(effective_client, "model_name", "") or ""

    compact_profile = {
        k: v
        for k, v in profile.items()
        if k not in {"identity_spec", "initial_epistemic_map", "compiled_routine"}
    }
    directive = build_behavioral_realism_system_directive(profile, spec_raw, None)
    ev_lines = "\n".join(
        f"[{ev.item_id} | {ev.source_kind} | step={ev.step_index}] {ev.text}"
        for ev in recalled_items[:30]
    ) or "(Chưa có ký ức ghi nhận)"

    l2_concerns = identity_l2.get("active_concerns") if isinstance(identity_l2, dict) else []
    ep_nodes = (
        len(epistemic_map.get("routes") or epistemic_map.get("known_routes") or {})
        if isinstance(epistemic_map, dict)
        else 0
    )

    system_prompt = (
        f"Bạn đang tham gia PHỎNG VẤN CHỈ ĐỌC (Read-Only Interview) nhập vai nhân vật '{agent_name}' (id={agent_id}).\n"
        f"Hồ sơ: {json.dumps(compact_profile, ensure_ascii=False)[:900]}\n"
        f"Mối quan tâm hiện tại (ISS L2): {json.dumps(l2_concerns or [], ensure_ascii=False)[:400]} | Số màn hình đã trải nghiệm: {ep_nodes}\n"
        f"{directive}\n"
        f"<recalled_memories_top_30>\n{ev_lines}\n</recalled_memories_top_30>\n"
        "Hãy trả lời thẳng thắn ở ngôi thứ nhất theo đúng trải nghiệm đã lưu ở trên, viện dẫn mã ký ức [id] nếu có. Không bịa tính năng chưa từng trải nghiệm."
    )

    turns: list[InterviewTurnResult] = []
    available_ids = {ev.item_id for ev in recalled_items}
    for q in q_list:
        answer_text = ""
        if effective_client is not None:
            resp = await effective_client.call(
                model=effective_model or None,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": q},
                ],
                stream=False,
            )
            choices = getattr(resp, "choices", None) or []
            msg_obj = getattr(choices[0], "message", None) if choices else None
            answer_text = str(getattr(msg_obj, "content", "") or "").strip()
        if not answer_text:
            answer_text = (
                "Tôi chưa ghi nhận đủ ký ức cụ thể để trả lời chi tiết câu hỏi này."
            )
        cited = [eid for eid in available_ids if eid and eid in answer_text]
        if not cited and recalled_items:
            cited = [ev.item_id for ev in recalled_items[:2]]
        turns.append(
            InterviewTurnResult(question=q, answer=answer_text, cited_ids=cited)
        )

    sha_after = compute_agent_dir_sha256(agent_dir)
    unchanged = sha_before == sha_after
    if verify_zero_mutation and not unchanged:
        raise RuntimeError(
            f"INV-H07 violation: agent workspace mutated during readonly interview "
            f"(before={sha_before[:12]}, after={sha_after[:12]})"
        )

    return InterviewSessionResult(
        agent_id=int(agent_id),
        agent_name=agent_name,
        readonly=True,
        top_k_memories=k_limit,
        llm_role_used=effective_role,
        llm_model_used=effective_model,
        recalled_count=len(recalled_items),
        recalled_memories=recalled_items,
        turns=turns,
        workspace_sha256_before=sha_before,
        workspace_sha256_after=sha_after,
        zero_mutation_verified=unchanged,
        safety_notice_vi=ANTI_ANTHROPOMORPHISM_SAFETY_NOTICE_VI,
    )
