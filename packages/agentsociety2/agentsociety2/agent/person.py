"""基于 workspace 的 PersonAgent(轻量封装)。

中文：``PersonAgent`` 现在只负责 person 专属逻辑（memory、todo、person prompt、
observe），通用的 agent 机器（workspace / skill / tool / react）已下沉到
``agent.base`` 。
English: ``PersonAgent`` now owns only person-specific logic (memory, todo,
person prompt, observe).  The generic agent machinery (workspace / skill /
tool / react) has been pushed down into ``agent.base``.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from agentsociety2.agent.base import AgentBase, ReactToolResult
from agentsociety2.agent.epistemic_map import PersonalEpistemicMap
from agentsociety2.agent.identity import (
    ensure_identity_workspace_state,
    load_identity_l2,
    parse_identity_spec,
    render_iss_block,
    revise_identity,
)
from agentsociety2.agent.memory_runtime import (
    MemoryRuntimeConfig,
    PersonMemoryRuntime,
)
from agentsociety2.agent.person_prompt import (
    build_react_messages,
    json_block,
    load_prompt_overrides,
    xml_block,
)
from agentsociety2.logger import get_logger

if TYPE_CHECKING:
    from agentsociety2.agent.service_proxy import ServiceProxy

logger = get_logger()


def _str_override(overrides: Any, key: str) -> str | None:
    """取出 run 级 override 的 str 值。

    :param overrides: ``load_prompt_overrides`` 的返回(或 None)。
    :param key: override 键名。
    :returns: 非空字符串值;键缺失/非字符串/空串一律 ``None``
        (回退编译期默认,防畸形文件悄悄打空提示词)。
    """
    if not isinstance(overrides, dict):
        return None
    value = overrides.get(key)
    if isinstance(value, str) and value.strip():
        return value
    return None


_WEB_ACTION_TOKENS = (
    "login_web_app",
    "login_qltn_portal",
    "observe_web_app",
    "observe_web_portal",
    "click_web_",
    "fill_web_input",
    "select_web_option",
    "navigate_web_path",
    "press_web_key",
    "dismiss_web_overlay",
    "go_back_web",
    "webappbrowserenv",
    "screen_digest",
    "text_not_found",
    "still_overlay",
    "error-404",
    "không tìm thấy mục",
    "https://",
    "http://",
)
_EXTERNAL_CHANNEL_TOOL_TOKENS = (
    "ask_atlas_support",
    "call_external_channel",
    "list_external_channels",
    "read_external_feed",
    "observe_atlas_support",
    "rate_support_answer",
    "get_recent_support_qa",
    "call_channel",
)
_EXTERNAL_CHANNEL_PROSE_TOKENS = (
    "evidence_atlas",
    "cskh thần nông",
    "cskh than nong",
    "cskh",
    "ask_support",
    "hỗ trợ kỹ thuật",
    "kênh hỗ trợ",
)
_SOCIAL_CHAT_TOKENS = (
    "talk_to_nearby",
    "message_contact",
    "post_building_chat",
    "read_building_chat",
    "share_information_item",
    "socialize_mundane",
    "observe_social_feed",
    "send_message",
    "broadcast_message",
    "observe_urban_inbox",
)
_HUMAN_STATE_OR_MOBILITY_TOKENS = (
    "observe_human_state",
    "perform_human_activity",
    "move_to_checkpoint",
    "move_to_",
    "get_location",
    "set_location",
)
_ECONOMY_OR_GAME_TOKENS = (
    "submit_investment",
    "submit_return",
    "contribute",
    "cooperate",
    "defect",
    "pay_",
    "buy",
    "sell",
)
_WORKSPACE_ACTIONS = frozenset(
    {
        "read",
        "write",
        "append",
        "list",
        "grep",
        "activate_skill",
        "deactivate_skill",
        "execute_skill_script",
    }
)


def classify_cognitive_action(
    action: str, args: dict[str, Any] | None = None
) -> str:
    """Phân loại hành động ReAct của PersonAgent vào 8 nhóm Cognitive Telemetry chuẩn (Gate G0)."""
    act = str(action or "").strip().lower()
    if not act or act == "finish":
        return "finish_or_other"
    if act.startswith("memory_"):
        return "memory_tool"
    if act.startswith("todo_") or act in _WORKSPACE_ACTIONS:
        return "todo_or_workspace"

    haystack = act
    if isinstance(args, dict):
        parts = [
            str(args.get(key) or "")
            for key in ("instruction", "module_name", "tool", "action", "query", "observation")
            if args.get(key)
        ]
        ctx_val = args.get("ctx")
        if ctx_val:
            try:
                parts.append(json.dumps(ctx_val, ensure_ascii=False))
            except TypeError:
                parts.append(str(ctx_val))
        joined = " ".join(p for p in parts if p).lower()
        if joined:
            haystack = f"{act} {joined}"

    if any(tok in haystack for tok in _EXTERNAL_CHANNEL_TOOL_TOKENS):
        return "external_channel"
    if any(tok in haystack for tok in _WEB_ACTION_TOKENS):
        return "web_action"
    if any(tok in haystack for tok in _EXTERNAL_CHANNEL_PROSE_TOKENS):
        return "external_channel"
    if any(tok in haystack for tok in _SOCIAL_CHAT_TOKENS):
        return "social_chat"
    if any(tok in haystack for tok in _HUMAN_STATE_OR_MOBILITY_TOKENS):
        return "human_state_or_mobility"
    if any(tok in haystack for tok in _ECONOMY_OR_GAME_TOKENS):
        return "economy_or_game"
    return "finish_or_other"


class PersonAgent(AgentBase):
    """基于 workspace 的模拟人类 agent。

    person 专属职责:

    - 记忆运行时(``PersonMemoryRuntime``): ``MEMORY.md`` + episodes,外加
      ``memory_*`` 工具分发。
    - ``todo_*`` 工具分发(通用 TODO 状态存储与辅助方法位于
      :class:`AgentBase`;PersonAgent 把 ``todo_*`` 前缀路由过去)。
    - person 提示词构建(``build_react_messages``),即通用 ReAct 循环调用的提示词 hook。
    - ``step`` / ``ask`` 编排(observe + react 循环 + 生命周期 hook)。

    通用 agent 机器(workspace 绑定、skill 发现、文件``/skill/ask_env`` 工具分发、
    ReAct 循环、LLM 分发、响应解析、TODO 状态、trace span、AGENT.json 持久化、构造模型)全部继承自 :class:`AgentBase` 。
    """

    # ==================== Workspace contract ====================
    # ``create`` / ``from_workspace`` are inherited verbatim from AgentBase
    # (they delegate to the concrete base implementations, which call
    # ``cls()`` + ``await agent.restore(...)``).  PersonAgent only overrides
    # ``restore`` to add person-specific state on top of the base restore.

    def __init__(self) -> None:
        super().__init__()
        self._enable_memory: bool = True
        self._memory_context_max_chars: int = 4000
        self._recent_memory_limit: int = 8
        self._idle_skip_enabled: bool = False
        self._require_pre_action_thought: bool = False
        self._enable_g2_memory: bool = False
        self._enable_iss_l2: bool = False
        self._enable_epistemic_map: bool = False
        self._enable_3d_retrieval: bool = False
        self._enable_reflection: bool = False
        self._enable_contradiction_supersession: bool = False
        self._enable_dual_model_behavior: bool = False
        self._enable_calibrated_behavioral_fallback: bool = False
        self._behavioral_realism_mode: str = "authentic"
        self._reflection_importance_threshold: float = 2.4
        self._step_recalled_memories: list[dict[str, Any]] = []
        self._step_active_reflections: list[dict[str, Any]] = []
        self._step_retrieval_mode: str = "substring"
        self._step_tool_outcomes: list[dict[str, Any]] = []
        self._step_behavioral_stance: str = ""
        self._step_behavioral_role: str | None = None
        self._step_behavioral_model: str | None = None
        self._step_behavioral_lane: str = "disabled"
        self._step_decision_frame: Any = None

    # ==================== Descriptions ====================

    @classmethod
    def description(cls) -> str:
        """返回简短的注册表描述。"""
        return (
            "PersonAgent: workspace-backed LLM-native person agent. Full ReAct "
            "tool loop, metadata-first skill activation, workspace-backed "
            "memory, and per-step behavior tracing."
        )

    @classmethod
    def init_description(cls) -> str:
        """返回供生成配置使用的初始化指引。"""
        return """PersonAgent initialization (workspace-based).

Agents are created via ``PersonAgent.create(workspace_path, profile, config)``
and reconstructed via ``await PersonAgent.from_workspace(workspace_path, service_proxy)``.
The constructor ``__init__`` is arg-less.

Required profile fields:
- id (int): unique agent id.
- name (str | None): optional display name.

Config dict keys (written to ``config.json``, round-tripped by ``from_workspace``):
- max_react_turns (int): max ReAct turns per step. Default 10.
- enable_todo_list (bool): default true.
- enable_memory (bool): default true.
- memory_context_max_chars (int): default 4000.
- recent_memory_limit (int): default 8.
- memory_consolidation_pending_threshold (int): default 10.
- memory_consolidation_interval_steps (int): default 8.
- memory_high_importance_threshold (float): default 0.75.
- disabled_skill_ids (list[str]): default [].
- default_activated_skill_ids (list[str]): default [].

Minimal config example:
```json
{
  "profile": {"id": 1, "name": "Alice", "occupation": "engineer"},
  "config": {"enable_memory": true, "max_react_turns": 6}
}
```
"""

    # ==================== Person-specific config helpers ====================

    def _apply_person_config(self) -> None:
        """从 ``self._config`` 解析 person 专属配置字段。

        在基类 restore 之后由 :meth:`restore` 调用。通用 react 循环 / 工具开关(``_max_react_turns`` 、``_enable_todo_list``)已改由
        :meth:`AgentBase.restore` 解析;本方法只解析 person 专属的记忆配置。
        """
        cfg = self._config
        self._enable_memory = bool(cfg.get("enable_memory", True))
        self._memory_context_max_chars = max(
            500, int(cfg.get("memory_context_max_chars", 4000) or 4000)
        )
        self._recent_memory_limit = max(0, int(cfg.get("recent_memory_limit", 8) or 0))
        # 闲置跳过(Reflex 快路径):默认关闭,经配置逐实验开启。
        # 开启后,pre_step hook 判定当前处于可确定性执行的静态活动段
        # (如夜间睡眠)时,run step 跳过 observe + react 循环,写一条
        # 合成记忆;问卷(ask 路径)不受影响。T1 实测:全部深夜 slot
        # 80/80 回答 sleep——每步都是花钱让模型说"我在睡觉"。
        self._idle_skip_enabled = bool(cfg.get("idle_skip_enabled", False))
        self._require_pre_action_thought = bool(
            cfg.get("require_pre_action_thought", False)
        )
        self._enable_g2_memory = bool(cfg.get("enable_g2_memory", True))
        self._enable_iss_l2 = bool(cfg.get("enable_iss_l2", True))
        self._enable_epistemic_map = bool(cfg.get("enable_epistemic_map", True))
        self._enable_3d_retrieval = bool(cfg.get("enable_3d_retrieval", True)) and self._enable_g2_memory
        self._enable_reflection = bool(cfg.get("enable_reflection", True)) and self._enable_g2_memory
        self._enable_contradiction_supersession = (
            bool(cfg.get("enable_contradiction_supersession", True)) and self._enable_reflection
        )
        self._enable_dual_model_behavior = bool(
            cfg.get("enable_dual_model_behavior", True)
        )
        self._enable_calibrated_behavioral_fallback = bool(
            cfg.get("enable_calibrated_behavioral_fallback", False)
        )
        raw_realism = str(cfg.get("behavioral_realism_mode") or "authentic").strip().lower()
        self._behavioral_realism_mode = (
            raw_realism if raw_realism in {"authentic", "strict_qa"} else "authentic"
        )
        if getattr(self, "_dual_model_router", None) is not None:
            self._dual_model_router.enable_dual_model_behavior = (
                self._enable_dual_model_behavior
            )
            self._dual_model_router.allow_calibrated_fallback = (
                self._enable_calibrated_behavioral_fallback
            )
        self._reflection_importance_threshold = max(
            0.8, float(cfg.get("reflection_importance_threshold", 2.4) or 2.4)
        )
        self._step_recalled_memories: list[dict[str, Any]] = []
        self._step_active_reflections: list[dict[str, Any]] = []
        self._step_retrieval_mode: str = "substring"
        self._step_tool_outcomes: list[dict[str, Any]] = []
        self._step_behavioral_stance: str = ""
        self._step_behavioral_role: str | None = None
        self._step_behavioral_model: str | None = None
        self._step_behavioral_lane: str = "disabled"
        self._step_decision_frame: Any = None

    # ==================== restore override ====================

    async def restore(
        self,
        workspace_path: Path,
        service_proxy: ServiceProxy,
    ) -> None:
        """先恢复基类状态,再构建 person 专属运行时(记忆)。

        :param workspace_path: agent workspace 根目录。
        :param service_proxy: 共享服务容器。
        """
        await super().restore(workspace_path, service_proxy)
        self._apply_person_config()
        meta = json.loads(
            (Path(workspace_path) / "AGENT.json").read_text(encoding="utf-8")
        )
        self._world_description = str(meta.get("world_description") or "")
        # run 级提示词 override:workspace 布局为 run_dir/agents/agent_XXXX,
        # 上溯两级即 run_dir;布局不符/文件缺失时 load_prompt_overrides
        # 返回空 dict,提示词与默认逐字节一致(fail-safe)。Ray 下 agent
        # 每 tick restore,RSI 循环改 override 文件下一 tick 即生效。
        self._prompt_overrides = load_prompt_overrides(
            Path(workspace_path).parent.parent
        )
        # Materialize engine-compiled daily routine to state/routine.json (QA-V3-31)
        compiled_routine = self._profile.get("compiled_routine")
        if isinstance(compiled_routine, list) and self._workspace_root is not None:
            routine_path = self._workspace_root / "state" / "routine.json"
            if not routine_path.is_file():
                try:
                    routine_path.parent.mkdir(parents=True, exist_ok=True)
                    routine_path.write_text(
                        json.dumps(compiled_routine, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
        self._build_memory_runtime()
        self._ensure_g1_workspace_state()

    def _get_identity_spec(self):
        if not getattr(self, "_enable_iss_l2", True):
            return None
        prof = getattr(self, "_profile", None)
        if not isinstance(prof, dict):
            return None
        return parse_identity_spec(prof.get("identity_spec"))

    def _ensure_g1_workspace_state(self, *, sim_date: str = "") -> None:
        """Khởi tạo state G1 (``identity_l2.json`` & ``epistemic_map.json``) nếu profile có cấu hình."""
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return
        prof = getattr(self, "_profile", None)
        if not isinstance(prof, dict):
            return
        spec = self._get_identity_spec()
        if spec is not None:
            try:
                ensure_identity_workspace_state(ws_root, spec, sim_date=sim_date)
            except Exception:
                logger.debug("Agent %s: ensure_identity_workspace_state failed", self.id, exc_info=True)
        if not getattr(self, "_enable_epistemic_map", True):
            return
        raw_spec = parse_identity_spec(prof.get("identity_spec"))
        seed_ep = prof.get("initial_epistemic_map") or (
            raw_spec.initial_epistemic_seed if raw_spec is not None else None
        )
        if isinstance(seed_ep, dict) or raw_spec is not None:
            try:
                if PersonalEpistemicMap.load(ws_root) is None:
                    emap = PersonalEpistemicMap.from_seed(
                        seed_ep if isinstance(seed_ep, dict) else None,
                        home_zone=str(prof.get("home_zone") or ""),
                    )
                    emap.save(ws_root)
            except Exception:
                logger.debug("Agent %s: ensure epistemic_map failed", self.id, exc_info=True)

    def _build_memory_runtime(self) -> None:
        """构建绑定到本 agent 的 ``PersonMemoryRuntime`` 。"""
        from agentsociety2.agent.memory import MemoryConsolidationConfig

        cfg = self._config
        self._memory_runtime = PersonMemoryRuntime(
            agent_id=self.id,
            consolidation_system_prompt=_str_override(
                self._prompt_overrides, "memory_consolidation"
            ),
            config=MemoryRuntimeConfig(
                enabled=self._enable_memory,
                context_max_chars=self._memory_context_max_chars,
                recent_limit=self._recent_memory_limit,
                consolidation=MemoryConsolidationConfig(
                    pending_threshold=max(
                        1,
                        int(
                            cfg.get("memory_consolidation_pending_threshold", 5) or 5
                        ),
                    ),
                    interval_steps=max(
                        1, int(cfg.get("memory_consolidation_interval_steps", 4) or 4)
                    ),
                    high_importance_threshold=max(
                        0.0,
                        min(
                            1.0,
                            float(
                                cfg.get("memory_high_importance_threshold", 0.65)
                                or 0.65
                            ),
                        ),
                    ),
                    max_memory_chars=self._memory_context_max_chars,
                ),
                enable_g2_memory=getattr(self, "_enable_g2_memory", True),
                enable_3d_retrieval=getattr(self, "_enable_3d_retrieval", True),
                enable_reflection=getattr(self, "_enable_reflection", True),
                enable_contradiction_supersession=getattr(
                    self, "_enable_contradiction_supersession", True
                ),
                reflection_importance_threshold=float(
                    getattr(self, "_reflection_importance_threshold", 2.4) or 2.4
                ),
            ),
            get_model_name=lambda: self._model_name,
            dispatch_llm=lambda **kwargs: self._dispatcher.call(**kwargs),
            logger=logger,
            trace_span=self.trace_span,
        )

    # ==================== to_workspace ====================

    async def to_workspace(self, workspace_path: Path) -> None:
        """把当前动态状态写回 workspace。

        写入 ``AGENT.json``(profile / ``step_count`` / ``current_time`` / skills /
        ``initialized_at``)。``config.json`` 不会被重写。记忆(``MEMORY.md`` +
        episodes)在 ``step()`` 期间经记忆运行时的 ``after_step`` 路径持久化。

        :param workspace_path: agent workspace 根目录。
        """
        workspace_path = Path(workspace_path)
        if self._workspace_root is None:
            self._bind_workspace(workspace_path)
        self.persist_agent_json(
            tick=None,
            t=self._current_time,
        )

    # ==================== AGENT.json override (memory fields) ====================

    def build_agent_json(
        self,
        *,
        tick: int | None,
        t: datetime | None,
    ) -> dict[str, Any]:
        """构建带 person 专属记忆 / skill 字段的 AGENT.json。"""
        data = super().build_agent_json(tick=tick, t=t)
        # Enrich with person-specific memory + skill-disabled/default fields.
        data["world_description"] = self._world_description
        data["skills"] = {
            "visible": sorted(self.skill_runtime.visible_skill_ids()),
            "activated": sorted(self.skill_runtime.activated_skill_ids()),
            "disabled": sorted(self._disabled_skill_ids),
            "default_activated": sorted(self._default_activated_skill_ids),
        }
        data["memory"] = {
            "enabled": self._enable_memory,
            "summary_path": "MEMORY.md" if self._enable_memory else None,
            "episodes_path": "memory/episodes.jsonl" if self._enable_memory else None,
        }
        return data

    def build_prompt_agent_view(
        self,
        *,
        tick: int | None,
        t: Any | None,
    ) -> dict[str, Any]:
        """Prompt 的 ``<agent>`` 视图;世界文本留在单独的 ``<world>`` 块中。"""
        data = super().build_prompt_agent_view(tick=tick, t=t)
        data.pop("world_description", None)
        ws_root = getattr(self, "_workspace_root", None)
        spec = self._get_identity_spec()
        if isinstance(data.get("profile"), dict):
            prof_copy = dict(data["profile"])
            prof_copy.pop("identity_spec", None)
            prof_copy.pop("initial_epistemic_map", None)
            data["profile"] = prof_copy
        if spec is not None:
            l2_live = load_identity_l2(ws_root) if ws_root is not None else None
            data["identity_iss"] = render_iss_block(spec, l2_override=l2_live)
        if ws_root is not None and getattr(self, "_enable_epistemic_map", True):
            emap = PersonalEpistemicMap.load(ws_root)
            if emap is not None:
                data["epistemic_map"] = emap.render_epistemic_summary()
        return data

    def _record_epistemic_experience(
        self,
        action: str,
        args: dict[str, Any],
        obs_text: str,
        *,
        ok: bool,
    ) -> None:
        if not getattr(self, "_enable_epistemic_map", True):
            return
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None or action != "ask_env":
            return
        emap = PersonalEpistemicMap.load(ws_root)
        if emap is None:
            return
        sim_time_str = (
            self._current_time.isoformat()
            if isinstance(getattr(self, "_current_time", None), datetime)
            else ""
        )
        changed = emap.record_experience_from_tool_outcome(
            action,
            args,
            obs_text,
            ok=ok,
            step_count=int(getattr(self, "_step_count", 0) or 0),
            sim_time=sim_time_str,
        )
        if changed:
            emap.save(ws_root)

    # ==================== TODO helpers ====================
    # The generic TODO helpers (_todo_store, _ensure_todo_state,
    # _build_todo_context, _current_simulation_time,
    # _normalize_todo_due_value, _normalize_todo_tool_args,
    # dispatch_todo_tool) are inherited from AgentBase.

    # ==================== Memory helpers ====================

    def _ensure_memory_store(self):
        """启用时返回已初始化的核心记忆存储。"""
        from agentsociety2.agent.memory import (
            DEFAULT_MEMORY_MD,
            AgentMemoryStore,
            render_seeded_memory_md,
        )

        store: AgentMemoryStore | None = self._memory_runtime.ensure_store(
            self.workspace_root_path()
        )
        if store is not None:
            try:
                cur_md = store.memory_md_path.read_text(encoding="utf-8") if store.memory_md_path.is_file() else ""
                if (not cur_md.strip()) or cur_md.strip() == DEFAULT_MEMORY_MD.strip() or ("None recorded yet." in cur_md):
                    prof = self.get_profile()
                    spec = prof.get("identity_spec") if isinstance(prof, dict) else None
                    todos_raw: list[dict[str, Any]] = []
                    todo_path = self.workspace_root_path() / "TODO.json"
                    if todo_path.is_file():
                        todos_data = json.loads(todo_path.read_text(encoding="utf-8"))
                        if isinstance(todos_data, dict) and isinstance(todos_data.get("todos"), list):
                            todos_raw = [x for x in todos_data["todos"] if isinstance(x, dict)]
                    seeded_md = render_seeded_memory_md(
                        profile=prof,
                        identity_spec=spec if isinstance(spec, dict) else None,
                        initial_todos=todos_raw,
                    )
                    store.memory_md_path.write_text(seeded_md, encoding="utf-8")
            except Exception:
                logger.debug("Agent %s: render_seeded_memory_md skipped", self.id, exc_info=True)
        return store

    async def flush_memory_consolidation(self, t: datetime | None = None) -> bool:
        """Hợp nhất cưỡng bức toàn bộ ký ức còn tồn vào MEMORY.md ở cuối Run."""
        if not self._enable_memory:
            return False
        store = self._ensure_memory_store()
        if store is None:
            return False
        reflections_list: list[dict[str, Any]] = []
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is not None:
            ref_file = Path(ws_root) / "state" / "reflections.jsonl"
            if not ref_file.is_file():
                ref_file = Path(ws_root) / "memory" / "reflections.jsonl"
            if ref_file.is_file():
                for ln in ref_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    if ln.strip():
                        try:
                            obj = json.loads(ln)
                            if isinstance(obj, dict) and not obj.get("superseded_by"):
                                reflections_list.append(obj)
                        except ValueError:
                            continue
        return await self._memory_runtime.force_consolidate_end_of_run(
            step_count=int(getattr(self, "_step_count", 0) or 0),
            t=t or getattr(self, "_current_time", None),
            profile=self.get_profile(),
            reflections=reflections_list,
        )

    def _build_memory_context(self) -> dict[str, Any]:
        """从 MEMORY.md 和近期 episodes 构建紧凑的 prompt 上下文。"""
        store = self._ensure_memory_store()
        if store is None:
            return {}
        return self._memory_runtime.build_context(
            recalled_memories=getattr(self, "_step_recalled_memories", None) or None,
            active_reflections=getattr(self, "_step_active_reflections", None) or None,
        )

    def _build_step_query_hint(
        self,
        initial_obs: list[dict[str, Any]],
        t: datetime | None,
    ) -> str:
        parts: list[str] = []
        for item in initial_obs:
            if not isinstance(item, dict):
                continue
            raw_obs = str(item.get("observation") or "").strip()
            if not raw_obs:
                continue
            if raw_obs.startswith("{"):
                try:
                    parsed = json.loads(raw_obs)
                except ValueError:
                    parsed = None
                if isinstance(parsed, dict):
                    inbox = parsed.get("observe_urban_inbox")
                    if isinstance(inbox, dict):
                        msgs = inbox.get("unread_messages") or []
                        for m in msgs[:3]:
                            if isinstance(m, dict):
                                parts.append(str(m.get("content") or m.get("title") or "")[:140])
                        bc = inbox.get("building_context")
                        if isinstance(bc, dict) and bc.get("scenario_brief"):
                            parts.append(str(bc["scenario_brief"])[:160])
                        incs = inbox.get("open_incidents") or []
                        for inc in incs[:2]:
                            if isinstance(inc, dict) and inc.get("title"):
                                parts.append(str(inc["title"])[:120])
            else:
                parts.append(raw_obs[:160])
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is not None and getattr(self, "_enable_iss_l2", True):
            l2 = load_identity_l2(ws_root)
            if l2 is not None and l2.active_concerns:
                parts.extend(str(c)[:100] for c in l2.active_concerns[:2])
        if self._enable_todo_list:
            t_ctx = self._build_todo_context(t) or {}
            for td in (t_ctx.get("due_now") or [])[:2]:
                if isinstance(td, dict) and td.get("title"):
                    parts.append(str(td["title"])[:100])
        return " | ".join(p.strip() for p in parts if p and p.strip())[:600]

    async def _prepare_step_memory_recall(
        self,
        *,
        query_hint: str,
        sim_time: datetime | None,
        readonly: bool,
    ) -> None:
        self._step_recalled_memories = []
        self._step_active_reflections = []
        if not self._enable_memory or not getattr(self, "_enable_g2_memory", True):
            self._step_retrieval_mode = "substring"
            return
        self._ensure_memory_store()
        recalled, active_refs, mode = await self._memory_runtime.retrieve_for_context(
            query_hint,
            sim_time=sim_time,
            readonly=readonly,
        )
        # Gate G4 (INV-H07): Surface recent whisper_intervention inner thoughts organically
        store = self._ensure_memory_store()
        if store is not None:
            try:
                all_eps = store.iter_episodes()
                existing_ids = {str(m.get("id") or "") for m in recalled if isinstance(m, dict)}
                whispers = [
                    ep
                    for ep in reversed(all_eps)
                    if isinstance(ep, dict) and str(ep.get("source") or "") == "whisper_intervention"
                ][:2]
                for wp in whispers:
                    wid = str(wp.get("id") or "")
                    if wid not in existing_ids:
                        recalled.insert(0, wp)
                        existing_ids.add(wid)
            except Exception:
                pass
        self._step_recalled_memories = recalled
        self._step_active_reflections = active_refs
        self._step_retrieval_mode = mode

    async def _synthesize_behavioral_stance(
        self,
        initial_obs: list[dict[str, Any]],
        t: datetime,
    ) -> str:
        """Tuyến Hành vi (GPU riêng hoặc Hiệu chuẩn Dự phòng) tổng hợp SubjectiveDecisionFrame trước khi CPU gọi tool."""
        router = getattr(self, "_dual_model_router", None)
        if (
            not getattr(self, "_enable_dual_model_behavior", True)
            or router is None
            or not getattr(router, "can_synthesize_subjective_stance", router.is_behavior_active)
        ):
            self._step_decision_frame = None
            self._step_behavioral_lane = "disabled"
            return ""
        from agentsociety2.agent.dual_model_router import (
            build_behavioral_realism_system_directive,
            compute_persona_behavior_temperature,
            parse_subjective_decision_frame,
        )

        prof = self.get_profile()
        spec_raw = prof.get("identity_spec") if isinstance(prof, dict) else None
        hs = self._read_human_state_dict()
        directive = build_behavioral_realism_system_directive(prof, spec_raw, hs)
        temp_used = compute_persona_behavior_temperature(prof, spec_raw, hs)

        # Trích xuất mâu thuẫn L1 & ngưỡng ma sát để nhân vật tự đối chiếu
        l1_raw = spec_raw.get("l1") if isinstance(spec_raw, dict) and isinstance(spec_raw.get("l1"), dict) else {}
        contradictions_list = l1_raw.get("contradictions") if isinstance(l1_raw.get("contradictions"), list) else []
        contra_lines: list[str] = []
        for c in contradictions_list[:3]:
            if isinstance(c, dict) and (c.get("stated") or c.get("actual_tendency")):
                contra_lines.append(
                    f"- Nói: {str(c.get('stated') or '')[:90]} | Thực tế khi '{str(c.get('trigger') or 'áp lực')[:60]}': {str(c.get('actual_tendency') or '')[:110]}"
                )
        thresholds = l1_raw.get("friction_thresholds") if isinstance(l1_raw.get("friction_thresholds"), dict) else {}

        obs_snippets: list[str] = []
        for o in initial_obs[:4]:
            if isinstance(o, dict) and o.get("observation"):
                obs_snippets.append(
                    f"[{o.get('action') or 'obs'}] {str(o.get('observation'))[:240]}"
                )
        mem_snippets = [
            f"- {str(m.get('text') or '')[:180]}"
            for m in (self._step_recalled_memories or [])[:4]
            if isinstance(m, dict) and m.get("text")
        ]
        ref_snippets = [
            f"- {str(r.get('text') or '')[:180]}"
            for r in (self._step_active_reflections or [])[:3]
            if isinstance(r, dict) and r.get("text")
        ]
        user_msg = (
            f"Thời điểm: {t.isoformat()}\n"
            f"Mâu thuẫn nội tại & Ngưỡng ma sát: {json.dumps({'thresholds': thresholds, 'contradictions': contra_lines}, ensure_ascii=False)}\n"
            f"Bối cảnh quan sát:\n{chr(10).join(obs_snippets) or '(Chưa có quan sát mới)'}\n"
            f"Ký ức liên quan:\n{chr(10).join(mem_snippets) or '(Không có)'}\n"
            f"Bài học/Phản tư đang nhớ:\n{chr(10).join(ref_snippets) or '(Không có)'}\n\n"
            "Hãy cân nhắc như một con người thật và trả về ĐÚNG 1 đối tượng JSON (không markdown bọc ngoài thừa) với cấu trúc:\n"
            "{\n"
            '  "emotion_tag": "calm | focused | hesitant | annoyed | overwhelmed | skeptical | empathetic",\n'
            '  "patience_remaining": 0.0,\n'
            '  "chosen_impulse": "act_direct | hesitate_and_verify | ask_colleague | ask_support | defer_later | abandon_task | refuse_request | socialize_mundane",\n'
            '  "activity_category": "software_usage | support_helpdesk | internal_collaboration | field_operations | finance_policy | community_living | general",\n'
            '  "sentiment_valence": "positive | neutral | negative",\n'
            '  "satisfaction_pct": 0,\n'
            '  "frustration_pct": 0,\n'
            '  "contradiction_triggered": "chuỗi mô tả ngắn nếu mâu thuẫn nội tại vừa bị chạm ngòi, hoặc null",\n'
            '  "inner_voice": "1-2 câu tự nhủ ngôi thứ nhất bằng Tiếng Việt thẳng thắn đời thực nêu cảm xúc thật (nếu vướng lỗi đăng nhập/phần mềm/CSKH gây ức chế thì nói thẳng mức thất vọng, chấm satisfaction_pct thấp và frustration_pct cao)"\n'
            "}"
        )
        try:
            resp, _target = await router.acompletion(
                task_type="subjective_stance",
                messages=[
                    {"role": "system", "content": directive},
                    {"role": "user", "content": user_msg},
                ],
                trace_span_fn=self.trace_span,
                record_usage_fn=self._record_llm_usage,
                temperature=temp_used,
                max_tokens=280,
                stream=False,
            )
            lane = str(getattr(_target, "behavioral_lane", None) or ("dedicated_gpu" if _target.role == "behavior" else "calibrated_fallback"))
            self._step_behavioral_role = str(_target.role)
            self._step_behavioral_lane = lane
            self._step_behavioral_model = str(
                getattr(_target, "model_name", None)
                or getattr(_target, "model", None)
                or ""
            ).strip() or None
            choices = getattr(resp, "choices", None) or []
            msg = getattr(choices[0], "message", None) if choices else None
            raw_content = str(getattr(msg, "content", "") or "").strip()
            frame = parse_subjective_decision_frame(
                raw_content,
                behavioral_lane=lane,  # type: ignore[arg-type]
                temperature_used=temp_used,
            )
            self._step_decision_frame = frame
            return (frame.inner_voice or "")[:500]
        except Exception as exc:
            logger.debug("Agent %s: subjective stance synthesis skipped: %s", self.id, exc)
            self._step_decision_frame = None
            self._step_behavioral_lane = "disabled"
            return ""

    def _append_mind_pulse(
        self,
        *,
        t: datetime,
        attention_narrowed: bool,
        routine_disrupted: bool,
        routine_disruption_reason: str,
    ) -> None:
        """Ghi nhẹ nhật ký xung nhịp nhận thức theo bước ra ``state/mind_pulses.jsonl`` (0 extra tokens)."""
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return
        try:
            pulse_path = Path(ws_root) / "state" / "mind_pulses.jsonl"
            pulse_path.parent.mkdir(parents=True, exist_ok=True)
            router = getattr(self, "_dual_model_router", None)
            default_model = getattr(self, "_model_name", None) or ""
            llm_role = self._step_behavioral_role or (
                "behavior"
                if (
                    self._step_behavioral_stance
                    and router is not None
                    and getattr(router, "is_behavior_active", False)
                )
                else "default"
            )
            llm_model = self._step_behavioral_model or (
                str(getattr(router, "behavior_model", "") or "")
                if llm_role == "behavior" and router is not None
                else str(default_model)
            )
            recalled_compact: list[dict[str, Any]] = []
            for m in (self._step_recalled_memories or [])[:4]:
                if not isinstance(m, dict):
                    continue
                recalled_compact.append(
                    {
                        "id": str(m.get("id") or ""),
                        "type": str(m.get("type") or "observation"),
                        "source": str(m.get("source") or ""),
                        "importance": m.get("importance"),
                        "score": m.get("retrieval_score") or m.get("score"),
                        "text": str(m.get("text") or "")[:180],
                    }
                )
            ref_compact: list[dict[str, Any]] = []
            for rf in (self._step_active_reflections or [])[:3]:
                if not isinstance(rf, dict):
                    continue
                ref_compact.append(
                    {
                        "id": str(rf.get("id") or ""),
                        "depth": int(rf.get("depth") or 1),
                        "kind": str(rf.get("kind") or ""),
                        "text": str(rf.get("text") or "")[:180],
                    }
                )
            frame = getattr(self, "_step_decision_frame", None)
            rec = {
                "step": int(self._step_count),
                "sim_time": t.isoformat(),
                "behavioral_stance": str(self._step_behavioral_stance or "")[:400],
                "llm_role": llm_role,
                "llm_model": llm_model,
                "behavioral_lane": str(
                    getattr(frame, "behavioral_lane", None)
                    or getattr(self, "_step_behavioral_lane", "disabled")
                ),
                "emotion_tag": getattr(frame, "emotion_tag", None),
                "patience_remaining": getattr(frame, "patience_remaining", None),
                "chosen_impulse": getattr(frame, "chosen_impulse", None),
                "contradiction_triggered": getattr(frame, "contradiction_triggered", None),
                "temperature_used": getattr(frame, "temperature_used", None),
                "activity_category": getattr(frame, "activity_category", "general"),
                "sentiment_valence": getattr(frame, "sentiment_valence", "neutral"),
                "satisfaction_pct": getattr(frame, "satisfaction_pct", 50),
                "frustration_pct": getattr(frame, "frustration_pct", 15),
                "retrieval_mode": str(self._step_retrieval_mode or "substring"),
                "attention_narrowed": bool(attention_narrowed),
                "routine_disrupted": bool(routine_disrupted),
                "routine_disruption_reason": str(routine_disruption_reason or "")[:200],
                "recalled_memories": recalled_compact,
                "recalled_reflections": ref_compact,
            }
            with pulse_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as exc:
            logger.debug("Agent %s: _append_mind_pulse skipped: %s", self.id, exc)

    def _load_blocker_state(self) -> dict[str, Any]:
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return {"unresolved_web_blocker": False, "blocker_reason": ""}
        bpath = Path(ws_root) / "state" / "blocker_state.json"
        if bpath.is_file():
            try:
                data = json.loads(bpath.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (OSError, ValueError):
                pass
        return {"unresolved_web_blocker": False, "blocker_reason": ""}

    def _save_blocker_state(self, unresolved: bool, reason: str = "") -> None:
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return
        try:
            from agentsociety2.storage.workspace_state import atomic_write_text

            bpath = Path(ws_root) / "state" / "blocker_state.json"
            atomic_write_text(
                bpath,
                json.dumps(
                    {
                        "unresolved_web_blocker": bool(unresolved),
                        "blocker_reason": str(reason or "")[:240],
                    },
                    ensure_ascii=False,
                ),
            )
        except Exception:
            pass

    def _write_step_friction_feedback(self, *, t: datetime) -> dict[str, Any] | None:
        """Tổng hợp ma sát UX/CSKH/xã hội thực của step ra ``state/step_friction_feedback.json``."""
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return None
        web_error_count = 0
        permission_denied_count = 0
        unhelpful_support_count = 0
        task_resolved_count = 0
        social_conflict_count = 0

        _WEB_ERR_TOKS = (
            "text_not_found",
            "still_overlay",
            "error-404",
            "timeout",
            "chưa được cấp quyền",
            "không tìm thấy mục",
            "login_failed",
            "login_failed_or_still",
            "đăng nhập thất bại",
            "vẫn ở trang login",
            "chưa đăng nhập",
            '"ok": false',
            '"ok":false',
        )
        _PERM_TOKS = ("403", "chưa được cấp quyền", "không có quyền", "permission denied")
        _UNHELPFUL_SUP_TOKS = (
            "chưa có hướng dẫn cụ thể",
            "không tìm thấy thông tin",
            "chưa có đủ dữ liệu",
        )

        blocker_state = self._load_blocker_state()
        unresolved_web_blocker = bool(blocker_state.get("unresolved_web_blocker", False))
        blocker_reason = str(blocker_state.get("blocker_reason") or "")

        for out in (self._step_tool_outcomes or []):
            if not isinstance(out, dict):
                continue
            fam = str(out.get("action_family") or "")
            ok = bool(out.get("ok", True))
            obs_raw = str(out.get("observation") or "")
            obs_low = obs_raw.lower()
            has_perm = any(tok in obs_low for tok in _PERM_TOKS)
            if has_perm:
                permission_denied_count += 1
            if fam == "web_action":
                is_login_fail = any(
                    tok in obs_low
                    for tok in ("login_failed", "đăng nhập thất bại", "vẫn ở trang login", "login_failed_or_still")
                )
                is_web_err = (not ok) or has_perm or any(tok in obs_low for tok in _WEB_ERR_TOKS)
                if is_web_err:
                    web_error_count += 1
                    if is_login_fail or has_perm:
                        unresolved_web_blocker = True
                        blocker_reason = (
                            "Đăng nhập phần mềm thất bại (vẫn ở trang /login)"
                            if is_login_fail
                            else "Thiếu quyền truy cập chức năng phần mềm (403)"
                        )
                else:
                    is_business_route = (
                        "/login" not in obs_low
                        and any(
                            k in obs_low
                            for k in ("navigate_web_path", "click_web_", "fill_web_input", "select_web_option", "already_logged_in")
                        )
                    )
                    if is_business_route:
                        unresolved_web_blocker = False
                        blocker_reason = ""
                    task_resolved_count += 1
            elif fam == "external_channel":
                is_queued_only = "ask_atlas_support_queued" in obs_low and "unread_replies" not in obs_low
                if (not ok) or any(tok in obs_low for tok in _UNHELPFUL_SUP_TOKS):
                    unhelpful_support_count += 1
                elif (not is_queued_only) and (not unresolved_web_blocker):
                    task_resolved_count += 1
            elif fam == "social_chat" and not ok:
                social_conflict_count += 1

        self._save_blocker_state(unresolved_web_blocker, blocker_reason)
        persistent_blocker_count = 1 if (unresolved_web_blocker and web_error_count == 0) else 0

        frame = getattr(self, "_step_decision_frame", None)
        if frame is not None and (
            getattr(frame, "chosen_impulse", None) in {"refuse_request", "abandon_task"}
            or getattr(frame, "emotion_tag", None) in {"annoyed", "overwhelmed"}
        ):
            social_conflict_count += 1

        payload = {
            "step_count": int(self._step_count),
            "sim_time": t.isoformat(),
            "web_error_count": web_error_count,
            "permission_denied_count": permission_denied_count,
            "unhelpful_support_count": unhelpful_support_count,
            "task_resolved_count": task_resolved_count,
            "social_conflict_count": social_conflict_count,
            "persistent_blocker_count": persistent_blocker_count,
            "unresolved_web_blocker": unresolved_web_blocker,
            "blocker_reason": blocker_reason,
            "chosen_impulse": getattr(frame, "chosen_impulse", None),
            "emotion_tag": getattr(frame, "emotion_tag", None),
        }
        try:
            from agentsociety2.storage.workspace_state import atomic_write_text

            fb_path = Path(ws_root) / "state" / "step_friction_feedback.json"
            atomic_write_text(fb_path, json.dumps(payload, ensure_ascii=False, indent=2))
            return payload
        except Exception as exc:
            logger.debug("Agent %s: _write_step_friction_feedback skipped: %s", self.id, exc)
            return None

    def _sync_todo_progress_from_step(self, *, t: datetime) -> None:
        """Đồng bộ tự động trạng thái `TODO.json` từ kết quả thao tác thật trong bước."""
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None or not getattr(self, "_enable_todo_list", True):
            return
        todo_path = Path(ws_root) / "TODO.json"
        if not todo_path.is_file():
            return
        try:
            store = self._todo_store()
            data = store.load()
            todos = data.get("todos") if isinstance(data, dict) else None
            if not isinstance(todos, list) or not todos:
                return
        except Exception:
            return

        blocker_state = self._load_blocker_state()
        has_web_blocker = bool(blocker_state.get("unresolved_web_blocker"))
        blocker_reason = str(blocker_state.get("blocker_reason") or "Đăng nhập/thao tác Web chưa thành công")

        did_web_ok = False
        did_comm_ok = False
        did_support_ok = False
        did_support_queued = False
        for out in (self._step_tool_outcomes or []):
            if not isinstance(out, dict):
                continue
            fam = str(out.get("action_family") or "")
            ok = bool(out.get("ok", True))
            obs_low = str(out.get("observation") or "").lower()
            if fam == "web_action" and ok and "/login" not in obs_low and any(
                k in obs_low for k in ("navigate_web_path", "click_web_", "fill_web_input", "select_web_option")
            ):
                did_web_ok = True
            elif fam in {"social_chat"} and ok:
                did_comm_ok = True
            elif fam == "external_channel":
                if "ask_atlas_support_queued" in obs_low:
                    did_support_queued = True
                if ok and ("ask_atlas_support" in obs_low or "unread_replies" in obs_low):
                    did_support_ok = True

        changed = False
        for td in todos:
            if not isinstance(td, dict):
                continue
            status = str(td.get("status") or "pending").lower()
            if status in {"completed", "done"}:
                continue
            title_low = str(td.get("title") or "").lower()
            is_web_todo = any(k in title_low for k in ("đăng nhập", "qltn", "phần mềm", "bảng điều khiển", "công nợ", "màn hình", "web"))
            is_comm_todo = any(k in title_low for k in ("trao đổi", "phối hợp", "nhắn", "trợ lý", "lễ tân", "cư dân", "bql", "sự vụ", "phản ánh"))
            is_support_todo = any(k in title_low for k in ("cskh", "thần nông", "hỗ trợ", "quy trình"))

            if is_web_todo:
                if has_web_blocker and not did_web_ok:
                    if status != "blocked":
                        td["status"] = "blocked"
                        td["blocking_reason"] = blocker_reason
                        changed = True
                elif did_web_ok:
                    td["status"] = "done"
                    td["blocking_reason"] = None
                    td["notes"] = f"Đã thao tác thực tế trên phần mềm tại bước #{int(self._step_count)} ({t.strftime('%H:%M')})."
                    changed = True
            elif is_support_todo and (did_support_ok or did_support_queued):
                new_st = "done" if did_support_ok else "active"
                if status != new_st:
                    td["status"] = new_st
                    td["notes"] = f"Đã gửi/nhận trao đổi kênh hỗ trợ tại bước #{int(self._step_count)} ({t.strftime('%H:%M')})."
                    changed = True
            elif is_comm_todo and did_comm_ok:
                td["status"] = "done"
                td["notes"] = f"Đã trao đổi phối hợp thực tế tại bước #{int(self._step_count)} ({t.strftime('%H:%M')})."
                changed = True

        if changed:
            try:
                data["updated_at"] = t.isoformat()
                store.save(data)
            except Exception:
                logger.debug("Agent %s: _sync_todo_progress_from_step save skipped", self.id, exc_info=True)

    # ==================== Person-specific react tool dispatch ====================

    async def dispatch_react_tool(
        self,
        action: str,
        args: dict[str, Any],
        *,
        readonly: bool = False,
        allow_env_tools: bool = True,
    ) -> ReactToolResult:
        """分发 person 专属前缀,其余动作委托给基类。"""
        span_ctx = (
            self.trace_span(
                "cognitive.action",
                attributes={
                    "operation.type": "cognitive",
                    "agent.id": self.id,
                    "cognitive.action": action,
                    "cognitive.action_family": classify_cognitive_action(action, args),
                    "cognitive.readonly": readonly,
                },
            )
            if getattr(self, "_jsonl_trace_writer", None) is not None
            else nullcontext(SimpleNamespace(attributes={}))
        )
        with span_ctx as cog_span:
            try:
                if readonly and action.startswith("todo_") and action != "todo_list":
                    res = ReactToolResult(
                        False,
                        f"{action} is disabled in readonly mode",
                        {"action": action, "readonly": True},
                    )
                elif action.startswith("memory_"):
                    ok, observation, data = await self._memory_runtime.dispatch_tool_async(
                        action, args, sim_time=getattr(self, "_current_time", None)
                    )
                    res = ReactToolResult(ok, observation, data)
                elif action.startswith("todo_"):
                    res = self.dispatch_todo_tool(action, args)
                else:
                    res = await super().dispatch_react_tool(
                        action, args, readonly=readonly, allow_env_tools=allow_env_tools
                    )
                    if action == "ask_env":
                        obs_str = str(res.observation or "")
                        if hasattr(self, "_step_tool_outcomes"):
                            from agentsociety2.agent.epistemic_map import _extract_web_routes

                            parsed_obs: dict[str, Any] | None = None
                            raw_obs_strip = obs_str.strip()
                            if raw_obs_strip.startswith("{"):
                                try:
                                    cand_obs = json.loads(raw_obs_strip)
                                    if isinstance(cand_obs, dict):
                                        parsed_obs = cand_obs
                                except ValueError:
                                    parsed_obs = None
                            instr_txt = str(args.get("instruction") or "") if isinstance(args, dict) else ""
                            extracted_routes = _extract_web_routes(
                                f"{instr_txt}\n{obs_str}" if instr_txt else obs_str,
                                parsed_obs,
                            )
                            obs_preview = (
                                (obs_str[:2000] + "\n...\n" + obs_str[-2000:])
                                if len(obs_str) > 4000
                                else obs_str
                            )
                            fam = classify_cognitive_action(action, args)
                            if fam == "finish_or_other":
                                fam = classify_cognitive_action(
                                    action,
                                    {
                                        **(args if isinstance(args, dict) else {}),
                                        "observation": (obs_str[:800] + "\n" + obs_str[-800:]) if len(obs_str) > 1600 else obs_str,
                                    },
                                )
                            if fam != "finish_or_other":
                                cog_span.attributes["cognitive.action_family"] = fam
                            self._step_tool_outcomes.append(
                                {
                                    "action": action,
                                    "action_family": fam,
                                    "args": dict(args) if isinstance(args, dict) else {},
                                    "observation": obs_preview,
                                    "extracted_routes": extracted_routes,
                                    "ok": bool(res.ok),
                                }
                            )
                        try:
                            self._record_epistemic_experience(
                                action, args, obs_str, ok=bool(res.ok)
                            )
                        except Exception:
                            logger.debug("Agent %s: epistemic update failed", self.id, exc_info=True)
            except Exception as exc:
                res = ReactToolResult(False, str(exc), {"error": str(exc)})
            cog_span.attributes["cognitive.ok"] = bool(res.ok)
            return res

    def _react_tool_overrides(self, *, readonly: bool) -> dict[str, Any]:
        """按模式替换 ``finish`` 工具,并在开启 opt-in 时为 ``ask_env`` 增加行动前自述意图。

        - ask / readonly 模式: 仅含答案的 ``finish``(外部问题), ``ask_env`` 保持原状。
        - step 模式: ``finish`` 带简短 ``final`` 且内联 ``memories``,让模型在结束 step 的同一次调用里记录 step 记忆,从而省去单独的记忆抽取
          LLM 调用。``step()`` 把捕获到的记忆送入 ``memory_runtime.after_step`` 。
        """
        from agentsociety2.agent.base.tool_schema import react_tool_schemas
        from agentsociety2.agent.person_tools import (
            finish_ask_tool_schema,
            finish_step_tool_schema,
        )

        overrides: dict[str, Any] = {
            "finish": finish_ask_tool_schema()
            if readonly
            else finish_step_tool_schema()
        }
        if not readonly and getattr(self, "_require_pre_action_thought", False):
            base_ask_env = next(
                (
                    t
                    for t in react_tool_schemas(
                        enable_todo_list=False,
                        enable_memory=False,
                        disable_skills=True,
                        readonly=False,
                    )
                    if (t.get("function") or {}).get("name") == "ask_env"
                ),
                None,
            )
            if base_ask_env is not None:
                fn = dict(base_ask_env["function"])
                params = dict(fn.get("parameters") or {})
                props = dict(params.get("properties") or {})
                thought_prop = {
                    "type": "string",
                    "description": (
                        "First-person natural inner monologue (1-2 brief sentences in the "
                        "persona's own voice and native language) stating WHY/WHAT goal "
                        "you are about to pursue right BEFORE executing this action. "
                        "No raw JSON or internal tool names."
                    ),
                }
                params["properties"] = {"thought": thought_prop, **props}
                req = list(params.get("required") or [])
                if "thought" not in req:
                    req = ["thought", *req]
                params["required"] = req
                params["additionalProperties"] = False
                fn["parameters"] = params
                overrides["ask_env"] = {"type": "function", "function": fn}
        return overrides

    def _dispatch_memory_tool(
        self,
        action: str,
        args: dict[str, Any],
    ) -> ReactToolResult:
        """分发内置的只读记忆检索工具。"""
        ok, observation, data = self._memory_runtime.dispatch_tool(action, args)
        return ReactToolResult(ok, observation, data)

    # ==================== ReAct prompt hook ====================

    def build_react_messages(
        self,
        *,
        tick: int,
        t: datetime,
        observations: list[dict[str, Any]],
        question: str | None = None,
        readonly: bool = False,
        skill_hooks: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, str]]:
        """构建 ReAct prompt 消息(person 专属)。

        把 AGENT.json 内容拆成布局所需的两个 prompt 块:运行期稳定的
        ``<agent>`` 身份视图(剥离易变与宿主路径字段)和逐 step 的
        ``<turn_state>`` 。两者来自同一源 dict,因此不会漂移失配。
        """
        return build_react_messages(
            base_rules_override=_str_override(self._prompt_overrides, "base_rules"),
            world_description=self._world_description,
            skill_catalog=self.skill_runtime.skill_catalog(),
            activated_skill_content=self.skill_runtime.activated_skill_content_xml(),
            observations=observations,
            agent_json=self.build_prompt_agent_view(tick=tick, t=t),
            turn_state=self.build_prompt_turn_state(tick=tick, t=t),
            memory_context=self._build_memory_context()
            if self._enable_memory
            else None,
            todo_context=self._build_todo_context(t)
            if self._enable_todo_list
            else None,
            question=question,
            readonly=readonly,
            enable_memory=self._enable_memory,
            enable_todo_list=self._enable_todo_list,
            disable_skills=self.skill_runtime.visible_skill_count() == 0,
            skill_hooks=skill_hooks,
        )

    # The generic ReAct loop, LLM call, and response parsing
    # (run_react_loop, _call_react_llm_with_messages, _complete_react_once,
    # _parse_react_turn, _parse_react_responses) are inherited from
    # AgentBase; they call this ``build_react_messages`` hook polymorphically.

    # ==================== Mid-step context refresh ====================

    # TODO actions that change the task list. ``todo_list`` is a read and needs
    # no refresh.
    _TODO_MUTATING_ACTIONS = frozenset(
        {
            "todo_add",
            "todo_update",
            "todo_start",
            "todo_complete",
            "todo_defer",
            "todo_clear_completed",
        }
    )
    # Skill actions that change which skills are active. The system prompt's
    # <skill_content> block is frozen for the step.
    _SKILL_MUTATING_ACTIONS = frozenset({"activate_skill", "deactivate_skill"})

    def build_context_refresh_message(
        self,
        *,
        actions: list[str],
        tick: int,
        t: datetime,
    ) -> dict[str, Any] | None:
        """为工具刚在 step 中途改变的状态追加刷新块。

        线程头每个 step 只构建一次(正是它保证了缓存前缀不被破坏),因此
        ``<todo_context>`` 与系统 ``<skill_content>`` 块若不刷新,就会在 step
        余下部分保持过期。

        - TODO 变更重发 ``<todo_context>``:它聚合单个工具 observation 不含的状态(``due_now`` 、``overdue_or_blocked`` 、``counts``)。
        - skill 变更只重发激活 skill 的**清单**,不重发其文档:
          ``activate_skill`` 已把完整 SKILL.md 作为工具 observation 返回,在此重复会使多 KB 块翻倍。清单才是 ``deactivate_skill`` 真正需要的;
          observation 无法撤回模型已读过的内容。

        :param actions: 本轮成功执行的工具动作名列表。
        :param tick: 当前模拟 tick。
        :param t: 当前模拟时间。
        :returns: 一条 ``role: "user"`` 刷新消息;没有相关变化时返回 ``None`` 。
        """
        blocks: list[str] = []
        if self._enable_todo_list and self._TODO_MUTATING_ACTIONS.intersection(actions):
            todo_context = self._build_todo_context(t)
            if todo_context:
                blocks.append(json_block("todo_context", todo_context))
        if self._SKILL_MUTATING_ACTIONS.intersection(actions):
            activated = sorted(self.skill_runtime.activated_skill_ids())
            blocks.append(
                xml_block(
                    "active_skills",
                    "\n".join(activated) if activated else "(none active)",
                )
            )
        if not blocks:
            return None
        # JSON dicts (not a fenced list) so the block stays valid JSON.
        return {"role": "user", "content": "\n\n".join(blocks)}

    async def _load_world_description(self) -> str:
        """从环境加载当前的世界描述。"""
        if self._env is None:
            return ""
        getter = getattr(self._env, "get_world_description", None)
        if getter is None:
            return ""
        try:
            value = await getter()
        except Exception as exc:
            logger.warning("Agent %s: get_world_description failed: %s", self.id, exc)
            return ""
        return str(value or "")

    async def _ensure_initialized(self) -> None:
        """惰性执行首次使用时的初始化(幂等)。"""
        if self._initialized_at is not None:
            return
        self._initialized_at = datetime.now().isoformat()
        with self.trace_span(
            "agent.init",
            attributes={
                "operation.type": "agent",
                "event.type": "agent_init",
                "agent.id": self.id,
            },
        ) as span:
            self._ensure_todo_state()
            self._ensure_memory_store()
            self._ensure_g1_workspace_state(
                sim_date=self._current_time.date().isoformat()
                if isinstance(getattr(self, "_current_time", None), datetime)
                else ""
            )
            discovered = (
                self.discover_skill_sources(self._env) if self._env is not None else {}
            )
            self._world_description = await self._load_world_description()
            self.persist_agent_json(tick=None, t=None)
            span.attributes.update(
                {
                    "workspace": str(self.workspace_root_path()),
                    "profile.keys": sorted(self.get_profile().keys()),
                    "skill.visible_count": self.skill_runtime.visible_skill_count(),
                    "skill.discovery_sources": len(discovered),
                    "world.description_chars": len(self._world_description),
                }
            )

    # ==================== step / ask ====================

    # 闲置跳过适用(可确定性执行)的静态活动集合。刻意保守起步:夜间
    # 睡眠是唯一有 80/80 实测行为证据(全部深夜问卷回答 sleep)的
    # 无争议静态段;扩展该集合须先配 T2 JSD 行为保真对照。
    _IDLE_SKIP_ACTIVITIES = frozenset({"sleep"})

    def _idle_skip_segment(
        self,
        pre_hooks: list[dict[str, Any]] | None,
        t: datetime | None = None,
    ) -> dict | None:
        """Từ ``pre_step`` hooks hoặc ``state/routine.json`` (đã biên dịch từ Engine) xác định đoạn nghỉ tĩnh (QA-V3-31)."""
        if not self._idle_skip_enabled:
            return None
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is not None and isinstance(t, datetime):
            wake_sig = ws_root / "state" / "wake_signal.json"
            routine_path = ws_root / "state" / "routine.json"
            routine_data: Any = None
            if not wake_sig.is_file():
                if routine_path.is_file():
                    try:
                        routine_data = json.loads(routine_path.read_text(encoding="utf-8"))
                    except Exception:
                        routine_data = None
                elif isinstance(getattr(self, "_profile", None), dict):
                    routine_data = self._profile.get("compiled_routine")
            if isinstance(routine_data, list) and routine_data:
                try:
                    from agentsociety2.backend.services.urban_sim.routine_compiler import (
                        resolve_active_routine_slot,
                    )

                    slot = resolve_active_routine_slot(routine_data, t)
                    if isinstance(slot, dict) and slot.get("idle_skip"):
                        s_m = int(slot.get("start_min") or 0)
                        e_m = int(slot.get("end_min") or 0)
                        return {
                            "activity": str(slot.get("activity") or "sleep"),
                            "start": f"{s_m // 60:02d}:{s_m % 60:02d}",
                            "end": f"{e_m // 60:02d}:{e_m % 60:02d}",
                            "source": "engine_routine",
                        }
                except Exception:
                    logger.debug("Engine routine idle-skip check failed", exc_info=True)
        if not pre_hooks:
            return None
        try:
            import yaml

            for item in pre_hooks:
                if not item.get("ok") or not item.get("output"):
                    continue
                data = yaml.safe_load(str(item["output"]))
                if not isinstance(data, dict):
                    continue
                seg = data.get("active_segment")
                if not isinstance(seg, dict):
                    continue
                activity = str(seg.get("activity") or "").strip().lower()
                if activity in self._IDLE_SKIP_ACTIVITIES:
                    return seg
        except Exception:
            logger.debug("idle-skip hook output parse failed", exc_info=True)
        return None

    _BLOCKED_LIFE_STATES = frozenset({"HOSPITALIZED", "INCAPACITATED", "DECEASED"})

    def _read_blocked_life_state(self) -> dict[str, Any] | None:
        """Read ``state/life.json`` and return payload if agent is blocked by life-state gate (WI-B7)."""
        if self._workspace_root is None:
            return None
        life_path = self._workspace_root / "state" / "life.json"
        if not life_path.is_file():
            return None
        try:
            data = json.loads(life_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        raw_ls = str(data.get("life_state") or "ACTIVE").strip().upper()
        norm_ls = "HOSPITALIZED" if raw_ls == "DECEASED" else raw_ls
        allow_llm = data.get("allow_llm")
        if norm_ls in self._BLOCKED_LIFE_STATES or allow_llm is False:
            return {**data, "life_state": norm_ls}
        return None

    def _read_human_state_dict(self) -> dict[str, Any] | None:
        if self._workspace_root is None:
            return None
        hs_path = self._workspace_root / "state" / "human_state.json"
        if not hs_path.is_file():
            return None
        try:
            data = json.loads(hs_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _read_human_state_observation(self) -> str | None:
        """Read dynamic engine-rendered ``state/human_state.json`` placed after base_rules (INV-V3-03)."""
        data = self._read_human_state_dict()
        if isinstance(data, dict):
            txt = str(data.get("rendered_text") or "").strip()
            return txt or None
        return None

    def _read_sensory_hazard_observation(self) -> str | None:
        """Read per-agent multi-modal sensory hazard cues from ``state/world_hazards.json`` (user-side only, preserves INV-H02 & INV-P02)."""
        if self._workspace_root is None:
            return None
        try:
            run_dir = self._workspace_root.parent.parent
            # Rev-3: Dynamic user-turn dispatch brief for mobilized standby responders (preserves INV-H02 & INV-P02)
            standby_block = ""
            sb_path = run_dir / "state" / "standby_activations.json"
            if sb_path.is_file():
                try:
                    sb_data = json.loads(sb_path.read_text(encoding="utf-8"))
                    my_sb = (sb_data.get("agents") or {}).get(str(self.id)) if isinstance(sb_data, dict) else None
                    if isinstance(my_sb, dict) and str(my_sb.get("status") or "").upper() in {"DISPATCHED", "ON_SCENE"}:
                        brief = str(my_sb.get("dispatch_brief") or "").strip()
                        tz = str(my_sb.get("target_zone") or "")
                        cat = str(my_sb.get("category") or "fire_rescue")
                        act_hint = "medical_triage" if cat == "medical" else ("rescue_assist" if cat == "structural_rescue" else ("perimeter_control" if cat == "security_response" else "suppress_fire"))
                        standby_block = (
                            f"<emergency_dispatch>\n"
                            f"{brief or f'Lệnh xuất kích tới {tz}'}\n"
                            f"Trạng thái đơn vị: {my_sb.get('status')} | Vùng mục tiêu: {tz} | Phương tiện: {my_sb.get('vehicle_code') or 'Chuyên dụng'}.\n"
                            f"Hãy tiếp cận {tz} và gọi ngay công cụ deploy_emergency_response(action_type='{act_hint}', target_zone='{tz}') để tác nghiệp cứu hộ thực tế.\n"
                            f"</emergency_dispatch>"
                        )
                except (OSError, ValueError):
                    pass

            haz_path = run_dir / "state" / "world_hazards.json"
            if not haz_path.is_file():
                return standby_block or None
            hdata = json.loads(haz_path.read_text(encoding="utf-8"))
            if not isinstance(hdata, dict):
                return standby_block or None
            exposures = hdata.get("agent_sensory_exposures")
            if not isinstance(exposures, dict):
                return standby_block or None
            my_exps = exposures.get(str(self.id))
            if not isinstance(my_exps, list) or not my_exps:
                return standby_block or None
            ch_vi = {
                "sight": "nhìn thấy trực tiếp",
                "hearing": "nghe thấy tiếng động/nổ/còi báo",
                "smell": "ngửi thấy mùi khói/khét",
                "digital": "nhận thông báo loa/app khẩn cấp",
                "official_warning": "nhận cảnh báo chính thức từ BQL",
                "direct": "chịu tác động trực tiếp",
            }
            lines: list[str] = ["[CẢM NHẬN SỰ CỐ KHẨN CẤP HIỆN TRƯỜNG]:"]
            for exp in my_exps[:3]:
                if not isinstance(exp, dict):
                    continue
                ch = ch_vi.get(str(exp.get("channel") or "sight"), str(exp.get("channel") or "cảm nhận"))
                zones_s = ", ".join(exp.get("target_zones") or []) or "khu vực lân cận"
                dist_s = exp.get("distance_pct", 0)
                cue_s = str(exp.get("sensory_cue") or "").strip()
                t_s = str(exp.get("applied_sim_time") or "")
                lines.append(
                    f"- Bạn vừa {ch} sự cố '{exp.get('event_name')}' tại {zones_s} (cách ~{dist_s}%, mốc {t_s[:16]}): {cue_s}"
                )
            sens_text = "\n".join(lines) if len(lines) > 1 else ""
            if standby_block and sens_text:
                return f"{standby_block}\n{sens_text}"
            return standby_block or sens_text or None
        except Exception:
            return None

    def _evaluate_and_record_soft_disruption(self, t: datetime) -> str | None:
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None:
            return None
        spec = self._get_identity_spec()
        if spec is None:
            return None
        routine_path = ws_root / "state" / "routine.json"
        routine_data: Any = None
        if routine_path.is_file():
            try:
                routine_data = json.loads(routine_path.read_text(encoding="utf-8"))
            except Exception:
                routine_data = None
        if not isinstance(routine_data, list) or not routine_data:
            routine_data = self._profile.get("compiled_routine") if isinstance(self._profile, dict) else None
        if not isinstance(routine_data, list) or not routine_data:
            return None
        try:
            from agentsociety2.backend.services.urban_sim.routine_compiler import (
                evaluate_soft_routine_disruption,
                resolve_active_routine_slot,
            )

            slot = resolve_active_routine_slot(routine_data, t)
            hs = self._read_human_state_dict()
            l2 = load_identity_l2(ws_root) or spec.l2
            res = evaluate_soft_routine_disruption(
                slot,
                hs,
                stress_threshold=spec.l1.friction_thresholds.stress_abandon_threshold,
                fatigue_threshold=spec.l1.friction_thresholds.fatigue_disruption_threshold,
                active_concerns=l2.active_concerns,
                seed=int(self._config.get("run_seed") or 0),
                agent_id=int(self.id),
            )
            if not res.get("disrupted"):
                return None
            disruption_rec = {
                "step": int(self._step_count),
                "sim_time": t.isoformat(),
                **res,
            }
            disrupt_path = ws_root / "state" / "routine_disruptions.jsonl"
            disrupt_path.parent.mkdir(parents=True, exist_ok=True)
            with disrupt_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(disruption_rec, ensure_ascii=False) + "\n")
            return str(res.get("reason_vi") or "")
        except Exception:
            logger.debug("Agent %s: soft routine disruption check failed", self.id, exc_info=True)
            return None

    async def _maybe_revise_identity_on_day_rollover(self, t: datetime) -> dict[str, Any] | None:
        ws_root = getattr(self, "_workspace_root", None)
        if ws_root is None or not isinstance(t, datetime):
            return None
        spec = self._get_identity_spec()
        if spec is None:
            return None
        new_sim_date = t.date().isoformat()
        cur_l2 = ensure_identity_workspace_state(ws_root, spec, sim_date=new_sim_date)
        if not cur_l2.sim_date or cur_l2.sim_date == new_sim_date:
            return None
        store = self._ensure_memory_store()
        episodes = store.iter_episodes() if store is not None else []
        if not episodes:
            return None
        memory_md = store.read_memory_md(max_chars=1600) if store is not None else ""
        hs = self._read_human_state_dict()
        with self.trace_span(
            "cognitive.identity_revise",
            attributes={
                "operation.type": "cognitive",
                "agent.id": self.id,
                "identity.prev_sim_date": cur_l2.sim_date,
                "identity.new_sim_date": new_sim_date,
            },
        ) as rev_span:
            entry = await revise_identity(
                workspace_root=ws_root,
                spec=spec,
                new_sim_date=new_sim_date,
                episodes=episodes,
                memory_md=memory_md,
                human_state=hs,
                dispatch_llm=(lambda **kw: self._dispatcher.call(**kw)) if self._dispatcher else None,
                model_name=self._model_name,
            )
            if entry is not None:
                rev_span.attributes.update(
                    {
                        "identity.day_index": int(entry.get("day_index") or 1),
                        "identity.hallucination_guard_passed": bool(
                            entry.get("hallucination_guard_passed")
                        ),
                        "identity.evidence_count": len(entry.get("evidence_step_refs") or []),
                    }
                )
            return entry

    async def step(self, tick: int, t: datetime) -> str:
        """运行一个模拟 step。"""
        await self._ensure_initialized()
        self._step_count += 1
        self._current_time = t
        self._ensure_g1_workspace_state(sim_date=t.date().isoformat())

        with self.trace_span(
            "agent.step",
            attributes={
                "agent.tick": tick,
                "operation.type": "agent",
                "event.type": "step",
                "input.summary": {"time": t.isoformat(), "tick": tick},
            },
        ) as span:
            await self._maybe_revise_identity_on_day_rollover(t)
            blocked_life = self._read_blocked_life_state()
            if blocked_life is not None:
                ls = str(blocked_life.get("life_state") or "HOSPITALIZED")
                reason_txt = str(blocked_life.get("reason") or "").strip()
                reason_suffix = f" — {reason_txt}" if reason_txt else ""
                result = f"[life-gate] Không thể hành động (trạng thái: {ls}{reason_suffix})."
                span.attributes.update(
                    {
                        "life_gate.blocked": True,
                        "life_gate.state": ls,
                        "output.summary": {"result": result},
                    }
                )
                memory_episodes = await self._memory_runtime.after_step(
                    tick=tick,
                    t=t,
                    step_count=self._step_count,
                    finish_memories=[
                        {
                            "type": "observation",
                            "importance": 0.25,
                            "keywords": ["life-gate", ls.lower()],
                            "text": result,
                        }
                    ],
                )
                span.attributes.update(
                    {
                        "step.count": self._step_count,
                        "memory.episode_count": len(memory_episodes),
                    }
                )
                return result

            self._refresh_visible_skills()

            initial_obs: list[dict[str, Any]] = []
            pre_hooks = await self.run_lifecycle_hooks("pre_step", tick=tick, t=t)

            # 闲置跳过(Reflex 快路径):静态活动段(夜间睡眠等)按剧本
            # 确定性推进,不进 LLM 循环。任何解析失败/无段/未开启一律
            # 回退完整 ReAct 路径(fail-open)。
            # Avoid skipping step when recovery_notice from last failed step is pending
            _has_pending_recovery = (
                self._workspace_root is not None
                and (self._workspace_root / "state" / "last_failed_step.json").is_file()
            )
            idle_seg = (
                None
                if _has_pending_recovery
                else self._idle_skip_segment(pre_hooks, t=t)
            )
            if idle_seg is not None:
                result = (
                    f"[idle-skip] {idle_seg.get('activity')} "
                    f"({idle_seg.get('start', '?')}–{idle_seg.get('end', '?')}): "
                    "deterministic step, no reasoning performed"
                )
                span.attributes.update(
                    {
                        "idle_skip.skipped": True,
                        "idle_skip.activity": idle_seg.get("activity"),
                        "output.summary": {"result": result},
                    }
                )
                post_hooks = await self.run_lifecycle_hooks("post_step", tick=tick, t=t)
                memory_episodes = await self._memory_runtime.after_step(
                    tick=tick,
                    t=t,
                    step_count=self._step_count,
                    finish_memories=[
                        {
                            "type": "observation",
                            "importance": 0.2,
                            "keywords": [
                                str(idle_seg.get("activity") or "idle"),
                                "idle-skip",
                            ],
                            "text": (
                                f"Was {idle_seg.get('activity')} during "
                                f"{idle_seg.get('start', '?')}–"
                                f"{idle_seg.get('end', '?')} per the daily plan "
                                "(step executed deterministically)."
                            ),
                        }
                    ],
                )
                span.attributes.update(
                    {
                        "step.count": self._step_count,
                        "skill.pre_hook_count": len(pre_hooks),
                        "skill.post_hook_count": len(post_hooks),
                        "memory.episode_count": len(memory_episodes),
                    }
                )
                return result
            skill_hooks: list[dict[str, Any]] | None = None
            if pre_hooks:
                skill_hooks = [
                    {
                        "skill": item["skill_id"],
                        "hook": item["hook_type"],
                        "ok": item["ok"],
                        "output": item["stdout"],
                    }
                    for item in pre_hooks
                    if item.get("ok") and item.get("stdout")
                ] or None

            if self._workspace_root is not None:
                _last_fail_path = self._workspace_root / "state" / "last_failed_step.json"
                if _last_fail_path.is_file():
                    try:
                        _fail_data = json.loads(_last_fail_path.read_text(encoding="utf-8"))
                        _done_tools = [
                            str(item.get("tool") or "")
                            for item in (_fail_data.get("completed_tools") or [])
                            if isinstance(item, dict) and item.get("ok", True) and item.get("tool")
                        ]
                        _tools_str = (
                            ", ".join(_done_tools)
                            if _done_tools
                            else "(chưa hoàn tất tool ghi nào / none)"
                        )
                        _warn_text = (
                            "[CẢNH BÁO PHỤC HỒI LỖI BƯỚC TRƯỚC / RECOVERY NOTICE] "
                            f"Bước trước (tick {_fail_data.get('step_count', '?')}, {_fail_data.get('sim_time', '')}) "
                            f"bị gián đoạn bởi lỗi: {_fail_data.get('error', 'unknown')}. "
                            f"Các thao tác env ĐÃ ĐƯỢC THỰC THI thành công trước khi gián đoạn: [{_tools_str}]. "
                            "KHÔNG lặp lại các thao tác ghi đã hoàn thành này ở bước hiện tại."
                        )
                        initial_obs.append(
                            {
                                "turn": 0,
                                "action": "recovery_notice",
                                "ok": False,
                                "observation": _warn_text,
                            }
                        )
                        _prev_fail_path = _last_fail_path.with_name("last_failed_step.prev.json")
                        _last_fail_path.replace(_prev_fail_path)
                    except Exception:
                        logger.debug("Failed to process last_failed_step.json", exc_info=True)

            if self._env is not None:
                try:
                    with self.trace_span(
                        "react.tool",
                        attributes={
                            "operation.type": "react",
                            "react.action": "observe",
                        },
                    ) as obs_span:
                        _env_span = self._current_trace_span
                        _, observation = await self.ask_env(
                            {"id": self.id},
                            "<observe>",
                            readonly=True,
                            trace_id=_env_span.trace_id if _env_span else None,
                            parent_span_id=_env_span.span_id if _env_span else None,
                        )
                        obs_text = str(observation or "")
                        try:
                            self._record_epistemic_experience(
                                "ask_env", {"instruction": "<observe>"}, obs_text, ok=True
                            )
                        except Exception:
                            pass
                        obs_span.attributes.update(
                            {
                                "result.ok": True,
                                "output.summary": {"observation": obs_text},
                            }
                        )
                        initial_obs.append(
                            {
                                "turn": 0,
                                "action": "observe",
                                "ok": True,
                                "observation": obs_text,
                            }
                        )
                except Exception:
                    logger.debug("Observation failed for agent", exc_info=True)

            hs_obs_text = self._read_human_state_observation()
            if hs_obs_text:
                initial_obs.append(
                    {
                        "turn": 0,
                        "action": "human_state_snapshot",
                        "ok": True,
                        "observation": hs_obs_text,
                    }
                )

            sensory_obs_text = self._read_sensory_hazard_observation()
            if sensory_obs_text:
                initial_obs.append(
                    {
                        "turn": 0,
                        "action": "sensory_event_alert",
                        "ok": True,
                        "observation": sensory_obs_text,
                    }
                )

            self._step_tool_outcomes = []
            self._step_recalled_memories = []
            self._step_active_reflections = []
            self._step_retrieval_mode = "substring"
            self._step_behavioral_stance = ""
            self._step_behavioral_role = None
            self._step_behavioral_model = None
            self._step_behavioral_lane = "disabled"
            self._step_decision_frame = None

            disruption_note = self._evaluate_and_record_soft_disruption(t)
            _step_disruption_reason = disruption_note[:200] if disruption_note else ""
            _step_attention_narrowed = False
            if disruption_note:
                initial_obs.append(
                    {
                        "turn": 0,
                        "action": "soft_routine_disruption",
                        "ok": True,
                        "observation": disruption_note,
                    }
                )

            if self._enable_g2_memory:
                from agentsociety2.agent.memory_retrieval import BoundedPerceptionFilter

                hs_dict = self._read_human_state_dict()
                with self.trace_span(
                    "cognitive.attention",
                    attributes={
                        "operation.type": "cognitive",
                        "agent.id": self.id,
                    },
                ) as att_span:
                    initial_obs, att_meta = BoundedPerceptionFilter.apply_bounded_attention(
                        initial_obs,
                        hs_dict,
                        workspace_root=getattr(self, "_workspace_root", None),
                        step_count=int(self._step_count),
                        sim_time=t.isoformat(),
                    )
                    _step_attention_narrowed = bool(att_meta.get("attention_narrowed"))
                    att_span.attributes.update(
                        {
                            "attention.narrowed": _step_attention_narrowed,
                            "attention.dropped_count": int(
                                att_meta.get("dropped_low_priority_count") or 0
                            ),
                        }
                    )
                query_hint = self._build_step_query_hint(initial_obs, t)
                await self._prepare_step_memory_recall(
                    query_hint=query_hint,
                    sim_time=t,
                    readonly=False,
                )

            self._step_behavioral_stance = await self._synthesize_behavioral_stance(
                initial_obs, t
            )
            if self._step_behavioral_stance or self._step_decision_frame is not None:
                stance_obs_text = self._step_behavioral_stance
                if (
                    self._step_decision_frame is not None
                    and getattr(self, "_behavioral_realism_mode", "authentic") == "authentic"
                ):
                    from agentsociety2.agent.dual_model_router import (
                        render_subjective_impulse_directive,
                    )

                    stance_obs_text = render_subjective_impulse_directive(
                        self._step_decision_frame
                    )
                if stance_obs_text:
                    initial_obs.append(
                        {
                            "turn": 0,
                            "action": "behavioral_stance",
                            "ok": True,
                            "observation": stance_obs_text,
                        }
                    )
            self._append_mind_pulse(
                t=t,
                attention_narrowed=_step_attention_narrowed,
                routine_disrupted=bool(disruption_note),
                routine_disruption_reason=_step_disruption_reason,
            )

            result = await self.run_react_loop(
                tick=tick, t=t, observations=initial_obs, skill_hooks=skill_hooks
            )
            self._write_step_friction_feedback(t=t)
            self._sync_todo_progress_from_step(t=t)
            post_hooks = await self.run_lifecycle_hooks("post_step", tick=tick, t=t)
            finish_mems = self._last_finish_memories
            if self._enable_g2_memory and finish_mems:
                from agentsociety2.agent.memory_retrieval import BoundedPerceptionFilter

                finish_mems = BoundedPerceptionFilter.modulate_episode_importance(
                    finish_mems, self._read_human_state_dict()
                )
            memory_episodes = await self._memory_runtime.after_step(
                tick=tick,
                t=t,
                step_count=self._step_count,
                finish_memories=finish_mems,
            )
            created_reflections_count = 0
            if (
                self._enable_g2_memory
                and getattr(self, "_enable_reflection", True)
                and self._enable_memory
                and self._workspace_root is not None
            ):
                from agentsociety2.agent.reflection import HierarchicalReflectionEngine

                store = self._ensure_memory_store()
                all_eps = store.iter_episodes() if store is not None else []
                obs_texts = [
                    str(o.get("observation") or "")
                    for o in initial_obs
                    if isinstance(o, dict) and o.get("action") == "observe"
                ]
                with self.trace_span(
                    "cognitive.reflection",
                    attributes={"operation.type": "cognitive", "agent.id": self.id},
                ) as ref_span:
                    ref_engine = HierarchicalReflectionEngine(
                        self._workspace_root,
                        agent_id=self.id,
                        importance_threshold=self._reflection_importance_threshold,
                        max_memory_chars=self._memory_context_max_chars,
                        allow_supersession=getattr(
                            self, "_enable_contradiction_supersession", True
                        ),
                    )
                    router = getattr(self, "_dual_model_router", None)
                    ref_target = (
                        router.resolve("reflection")
                        if (
                            router is not None
                            and getattr(self, "_enable_dual_model_behavior", True)
                        )
                        else None
                    )
                    if ref_target is not None and ref_target.role == "behavior" and router is not None:
                        async def _dispatch_ref(**kw: Any) -> Any:
                            kw_clean = dict(kw)
                            kw_clean.pop("model", None)
                            resp, _ = await router.acompletion(
                                task_type="reflection",
                                trace_span_fn=self.trace_span,
                                record_usage_fn=self._record_llm_usage,
                                **kw_clean,
                            )
                            return resp

                        ref_dispatch = _dispatch_ref
                        ref_model = ref_target.model_name
                    else:
                        ref_dispatch = (
                            (lambda **kw: self._dispatcher.call(**kw))
                            if self._dispatcher
                            else None
                        )
                        ref_model = self._model_name
                    ref_span.attributes["llm_role"] = (
                        ref_target.role if ref_target is not None else "default"
                    )
                    new_refs = await ref_engine.after_step_reflect(
                        all_episodes=all_eps,
                        new_episodes=memory_episodes,
                        tool_outcomes=list(self._step_tool_outcomes),
                        observe_texts=obs_texts,
                        sim_time=t.isoformat(),
                        step_index=int(self._step_count),
                        dispatch_llm=ref_dispatch,
                        model_name=ref_model,
                    )
                    created_reflections_count = len(new_refs)
                    all_refs_now = ref_engine.store.load_nodes()
                    ref_span.attributes.update(
                        {
                            "reflection.created_count": created_reflections_count,
                            "reflection.total_count": len(all_refs_now),
                            "reflection.max_depth": max(
                                (int(r.depth) for r in all_refs_now), default=0
                            ),
                        }
                    )
            span.attributes.update(
                {
                    "step.count": self._step_count,
                    "skill.visible_count": self.skill_runtime.visible_skill_count(),
                    "skill.pre_hook_count": len(pre_hooks),
                    "skill.post_hook_count": len(post_hooks),
                    "memory.episode_count": len(memory_episodes),
                    "memory.retrieval_mode": getattr(self, "_step_retrieval_mode", "substring"),
                    "reflection.created_count": created_reflections_count,
                    **(
                        self._memory_runtime.telemetry_summary()
                        if hasattr(self._memory_runtime, "telemetry_summary")
                        else {}
                    ),
                    "output.summary": {"result": result},
                }
            )
        return result

    async def ask(
        self,
        message: str,
        readonly: bool = True,
        *,
        t: datetime | None = None,
        allow_env_tools: bool = True,
    ) -> str:
        """通过 ReAct 循环回答外部问题。"""
        if self._env is None:
            raise RuntimeError("PersonAgent.ask requires an initialized environment")
        await self._ensure_initialized()

        with self.trace_span(
            "agent.ask",
            attributes={
                "operation.type": "agent",
                "event.type": "ask",
                "input.summary": {
                    "readonly": readonly,
                    "message_chars": len(message),
                },
            },
        ) as span:
            try:
                now = t or self._current_time or datetime.now()
                self._current_time = now
                blocked_life = self._read_blocked_life_state()
                if blocked_life is not None:
                    ls = str(blocked_life.get("life_state") or "HOSPITALIZED")
                    self.persist_agent_json(tick=None, t=now)
                    answer_text = f"Không thể phản hồi (trạng thái: {ls})."
                    span.attributes.update(
                        {
                            "life_gate.blocked": True,
                            "life_gate.state": ls,
                            "output.summary": {"answer_chars": len(answer_text)},
                        }
                    )
                    return answer_text
                self._refresh_visible_skills()
                self.persist_agent_json(tick=None, t=now)
                if self._enable_g2_memory:
                    await self._prepare_step_memory_recall(
                        query_hint=message,
                        sim_time=now,
                        readonly=True,
                    )
                else:
                    self._step_recalled_memories = []
                    self._step_active_reflections = []
                router = getattr(self, "_dual_model_router", None)
                answer_text = ""
                if (
                    not allow_env_tools
                    and getattr(self, "_enable_dual_model_behavior", True)
                    and router is not None
                    and router.is_behavior_active
                ):
                    from agentsociety2.agent.dual_model_router import (
                        build_behavioral_realism_system_directive,
                    )

                    prof = self.get_profile()
                    spec_raw = prof.get("identity_spec") if isinstance(prof, dict) else None
                    hs = self._read_human_state_dict()
                    directive = build_behavioral_realism_system_directive(prof, spec_raw, hs)
                    mem_ctx = self._build_memory_context() if self._enable_memory else {}
                    sys_prompt = (
                        f"Bạn đang nhập vai nhân vật thật (id={self.id}, name={self._name or 'Cư dân/Nhân sự'}).\n"
                        f"Hồ sơ tóm tắt: {json.dumps({k: v for k, v in (prof or {}).items() if k not in {'identity_spec', 'initial_epistemic_map', 'compiled_routine'}}, ensure_ascii=False)[:1200]}\n"
                        f"Ký ức liên quan: {json.dumps(mem_ctx, ensure_ascii=False)[:1400]}\n"
                        f"{directive}\n"
                        "Trả lời trung thực theo đúng góc nhìn, quyền lợi và trạng thái tâm lý của nhân vật. Nếu đề bài yêu cầu JSON hoặc một mã lựa chọn cụ thể thì giữ đúng định dạng."
                    )
                    try:
                        resp, target = await router.acompletion(
                            task_type="questionnaire",
                            messages=[
                                {"role": "system", "content": sys_prompt},
                                {"role": "user", "content": message},
                            ],
                            trace_span_fn=self.trace_span,
                            record_usage_fn=self._record_llm_usage,
                            stream=False,
                        )
                        choices = getattr(resp, "choices", None) or []
                        msg_obj = getattr(choices[0], "message", None) if choices else None
                        answer_text = str(getattr(msg_obj, "content", "") or "").strip()
                        if answer_text:
                            span.attributes["llm_role"] = target.role
                            span.attributes["llm.role"] = target.role
                    except Exception as beh_exc:
                        logger.debug(
                            "Agent %s: behavior ask fallback to CPU loop: %s",
                            self.id,
                            beh_exc,
                        )
                        answer_text = ""

                if not answer_text:
                    answer_text = await self.run_react_loop(
                        tick=0,
                        t=now,
                        observations=[],
                        question=message,
                        readonly=readonly,
                        allow_env_tools=allow_env_tools,
                    )
            except Exception as exc:
                span.attributes["error.message"] = str(exc)[:300]
                raise

            span.attributes["output.summary"] = {"answer_chars": len(answer_text)}
        return answer_text
