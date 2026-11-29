"""Deprecated v2 compatibility shim for legacy MulberryLane QLTN runs (Run #1..#8).

New runs compile directly against :class:`WebAppBrowserEnv` with ``WebAppProfile``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from agentsociety2.backend.services.urban_sim.web_app_presets import get_web_app_presets
from agentsociety2.contrib.env.web_app_browser import (
    _CHECK_PAGE_READY_JS,
    _EXTRACT_DOM_JS,
    WebAppBrowserEnv,
    _norm_vi,
    _normalize_web_route,
)
from agentsociety2.env import tool

_normalize_qltn_route = _normalize_web_route

__all__ = [
    "DemegoWebPortalEnv",
    "_EXTRACT_DOM_JS",
    "_CHECK_PAGE_READY_JS",
    "_norm_vi",
    "_normalize_qltn_route",
]


class DemegoWebPortalEnv(WebAppBrowserEnv):
    """Deprecated v2 shim preserving ``login_qltn_portal`` & ``observe_web_portal`` for existing v2 run resume."""

    _excluded_inherited_tools: ClassVar[frozenset[str]] = frozenset(
        {"login_web_app", "observe_web_app"}
    )

    @classmethod
    def description(cls) -> str:
        return (
            "Deprecated v2 shim trên nền WebAppBrowserEnv cho các Run v2 cũ "
            "(cổng QLTN MulberryLane)."
        )

    @classmethod
    def skill_dirs(cls) -> list[Path]:
        return [Path(__file__).resolve().parent / "urban_sim_skills" / "bql"]

    def __init__(
        self,
        allowed_agent_ids: list[int] | None = None,
        default_portal_url: str = "https://mulberrylane.sandbox.demego.vn",
        secrets_vault_path: str | None = None,
        screenshots_dir: str | None = None,
        events_log_path: str | None = None,
        guardrail_mode: str = "SAFE_WRITE",
        record_prefix: str = "[SIM-BQL]",
        blocked_keywords: list[str] | None = None,
        personas_meta: dict[str, dict[str, str]] | None = None,
        run_dir: str | None = None,
        web_app_profile: dict[str, Any] | None = None,
    ):
        if not web_app_profile:
            presets = get_web_app_presets()
            web_app_profile = dict(presets["demego_qltn_pilot"])
            if default_portal_url:
                web_app_profile["default_url"] = default_portal_url
        super().__init__(
            allowed_agent_ids=allowed_agent_ids,
            web_app_profile=web_app_profile,
            default_portal_url=default_portal_url,
            secrets_vault_path=secrets_vault_path,
            screenshots_dir=screenshots_dir,
            events_log_path=events_log_path,
            guardrail_mode=guardrail_mode,
            record_prefix=record_prefix,
            blocked_keywords=blocked_keywords,
            personas_meta=personas_meta,
            run_dir=run_dir,
        )

    @tool(readonly=True, kind="observe")
    async def observe_web_portal(self, agent_id: int) -> dict[str, Any]:
        """Quan sát màn hình phần mềm QLTN hiện tại của nhân sự BQL (v2 shim)."""
        return await self._do_observe_web_app(
            agent_id, action_name="observe_web_portal", login_tool_name="login_qltn_portal"
        )

    @tool(readonly=False)
    async def login_qltn_portal(self, agent_id: int) -> dict[str, Any]:
        """Mở trang QLTN và tự động đăng nhập bằng tài khoản được cấu hình cho nhân sự BQL (v2 shim)."""
        return await self._do_login_web_app(
            agent_id, action_name="login_qltn_portal"
        )
