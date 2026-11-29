"""Domain-agnostic WebAppProfile schema, presets, security validation & 2-way SSOT sync."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from agentsociety2.backend.services.urban_sim.crypto import validate_external_url

LEGACY_BQL_SKILL_ID = "env:DemegoWebPortalEnv@bql-qltn-ops-vn"
CANONICAL_WEB_APP_SKILL_ID = "env:WebAppBrowserEnv@web-app-closed-loop-ops"
WEB_APP_SKILL_IDS: frozenset[str] = frozenset(
    {LEGACY_BQL_SKILL_ID, CANONICAL_WEB_APP_SKILL_ID}
)

MAX_WEB_APP_PROFILE_JSON_BYTES = 32 * 1024
_MAX_SELECTORS_PER_FIELD = 10
_MAX_SELECTOR_LEN = 200
_BCP47_RE = re.compile(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$")
_DEMEGO_URL_RE = re.compile(r"(demego\.vn|/ext/car-parkings|/ext/tickets)", re.IGNORECASE)

DEFAULT_DEMEGO_SELECTORS: dict[str, list[str]] = {
    "login_path_markers": ["/login", "/auth"],
    "username_selectors": [
        "input[name='username']",
        "input[name='email']",
        "input[id*='user']",
        "input[type='text']",
    ],
    "password_selectors": ["input[type='password']", "input[name='password']"],
    "submit_selectors": [
        "button[type='submit']",
        "button:has-text('Đăng nhập')",
        "button:has-text('Login')",
    ],
    "overlay_dismiss_selectors": [
        ".ant-modal-close",
        "button[aria-label='Close']",
        "[role='dialog'] button[aria-label='Close']",
    ],
}

DEFAULT_DEMEGO_BLOCKED_KEYWORDS: list[str] = [
    "xóa",
    "xoá",
    "delete",
    "remove",
    "hủy phiếu",
    "huỷ phiếu",
    "duyệt chi",
    "thanh toán",
    "gạch nợ",
    "khóa tài khoản",
    "reset",
    "đổi mật khẩu",
]


def is_web_app_skill(skill_id: str | None) -> bool:
    """Return True if ``skill_id`` grants Web App browser control permissions."""
    return str(skill_id or "").strip() in WEB_APP_SKILL_IDS


def _validate_selector_item(raw: str, *, field_name: str) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if len(s) > _MAX_SELECTOR_LEN:
        raise ValueError(
            f"Trường '{field_name}' chứa selector vượt quá {_MAX_SELECTOR_LEN} ký tự."
        )
    if any(ch in s for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"Selector trong '{field_name}' chứa ký tự điều khiển không hợp lệ.")
    low = s.lower()
    if "javascript:" in low or "internal:" in low:
        raise ValueError(
            f"Selector trong '{field_name}' chứa scheme bị cấm (javascript:/internal:)."
        )
    if s.count(">>") > 2:
        raise ValueError(
            f"Selector trong '{field_name}' vượt quá độ sâu Playwright engine chaining (>> <= 2)."
        )
    return s


class WebAppProfile(BaseModel):
    """Unified, domain-agnostic configuration profile for ``WebAppBrowserEnv``."""

    model_config = ConfigDict(extra="ignore")

    preset_key: Literal["generic_web_app", "demego_qltn_pilot", "no_web_app"] = (
        "generic_web_app"
    )
    enabled: bool = True
    app_name: str = Field(default="Ứng dụng Web", min_length=1, max_length=120)
    default_url: str = ""
    allowed_hosts: list[str] = Field(default_factory=list)
    auth_strategy: Literal["FORM_LOGIN", "NONE", "STORAGE_STATE"] = "FORM_LOGIN"
    discovery_mode: Literal["AUTO_FORM", "CUSTOM_SELECTORS"] = "AUTO_FORM"
    login_path_markers: list[str] = Field(
        default_factory=lambda: ["/login", "/sign-in", "/signin", "/auth"]
    )
    username_selectors: list[str] = Field(default_factory=list)
    password_selectors: list[str] = Field(default_factory=list)
    submit_selectors: list[str] = Field(default_factory=list)
    overlay_dismiss_selectors: list[str] = Field(default_factory=list)
    guardrail_mode: Literal["READ_ONLY", "SAFE_WRITE", "FULL_RBAC"] = "SAFE_WRITE"
    record_prefix: str = "[SIM]"
    blocked_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS))
    locale: str = "vi-VN"
    hover_reset_xy: tuple[int, int] | None = None

    @field_validator("app_name", mode="before")
    @classmethod
    def _clean_app_name(cls, v: Any) -> str:
        s = str(v or "").strip()
        return s or "Ứng dụng Web"

    @field_validator("default_url", mode="before")
    @classmethod
    def _clean_default_url(cls, v: Any) -> str:
        s = str(v or "").strip()
        if not s:
            return ""
        return validate_external_url(s)

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _clean_allowed_hosts(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return []
        out: list[str] = []
        for item in v:
            h = str(item or "").strip().lower()
            if not h:
                continue
            if any(ch in h for ch in ("\r", "\n", "\x00", "/", " ", ":")):
                raise ValueError(f"allowed_hosts chứa hostname không hợp lệ: {h!r}")
            if h not in out:
                out.append(h)
        return out[:20]

    @field_validator("login_path_markers", mode="before")
    @classmethod
    def _validate_login_markers(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return ["/login", "/sign-in", "/signin", "/auth"]
        out: list[str] = []
        for raw in v:
            s = str(raw or "").strip()
            if not s:
                continue
            if len(s) > 120 or any(ch in s for ch in ("\r", "\n", "\x00", "<", ">", "'", '"')):
                raise ValueError(f"login_path_markers chứa giá trị không hợp lệ: {s!r}")
            if s not in out:
                out.append(s)
        return out[:_MAX_SELECTORS_PER_FIELD] or ["/login"]

    @field_validator(
        "username_selectors",
        "password_selectors",
        "submit_selectors",
        "overlay_dismiss_selectors",
        mode="before",
    )
    @classmethod
    def _validate_selectors_list(cls, v: Any, info: Any) -> list[str]:
        if not isinstance(v, list):
            return []
        out: list[str] = []
        for raw in v:
            s = _validate_selector_item(str(raw or ""), field_name=str(info.field_name))
            if s and s not in out:
                out.append(s)
        if len(out) > _MAX_SELECTORS_PER_FIELD:
            raise ValueError(
                f"Trường '{info.field_name}' tối đa {_MAX_SELECTORS_PER_FIELD} selectors."
            )
        return out

    @field_validator("blocked_keywords", mode="before")
    @classmethod
    def _clean_blocked_keywords(cls, v: Any) -> list[str]:
        if not isinstance(v, list):
            return list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS)
        out: list[str] = []
        for raw in v:
            s = str(raw or "").strip()
            if s and s not in out:
                out.append(s[:100])
        return out[:100]

    @field_validator("record_prefix", mode="before")
    @classmethod
    def _clean_record_prefix(cls, v: Any) -> str:
        s = str(v or "").strip()
        return (s[:40] if s else "[SIM]")

    @field_validator("locale", mode="before")
    @classmethod
    def _validate_locale(cls, v: Any) -> str:
        s = str(v or "").strip() or "vi-VN"
        if not _BCP47_RE.fullmatch(s):
            raise ValueError(f"locale '{s}' không đúng định dạng BCP-47 (vd: vi-VN, en-US).")
        return s

    @field_validator("hover_reset_xy", mode="before")
    @classmethod
    def _validate_hover_xy(cls, v: Any) -> tuple[int, int] | None:
        if v is None or v == "":
            return None
        if isinstance(v, (list, tuple)) and len(v) == 2:
            x = max(0, min(4000, int(v[0])))
            y = max(0, min(4000, int(v[1])))
            return (x, y)
        raise ValueError("hover_reset_xy phải là cặp tọa độ [x, y] hoặc null.")

    @model_validator(mode="after")
    def _enforce_consistency_and_size(self) -> WebAppProfile:
        if self.preset_key == "no_web_app":
            self.enabled = False
        if self.hover_reset_xy is None and self.preset_key == "demego_qltn_pilot":
            self.hover_reset_xy = (1260, 12)
        payload = self.model_dump_json()
        if len(payload.encode("utf-8")) > MAX_WEB_APP_PROFILE_JSON_BYTES:
            raise ValueError(
                f"Kích thước WebAppProfile vượt giới hạn {MAX_WEB_APP_PROFILE_JSON_BYTES} bytes."
            )
        return self


def get_web_app_presets() -> dict[str, dict[str, Any]]:
    """Return built-in WebAppProfile preset templates for UI & DB backfill."""
    return {
        "generic_web_app": WebAppProfile(
            preset_key="generic_web_app",
            enabled=True,
            app_name="Ứng dụng Web",
            default_url="",
            allowed_hosts=[],
            auth_strategy="FORM_LOGIN",
            discovery_mode="AUTO_FORM",
            login_path_markers=["/login", "/sign-in", "/signin", "/auth"],
            username_selectors=[],
            password_selectors=[],
            submit_selectors=[],
            overlay_dismiss_selectors=[".ant-modal-close", "button[aria-label='Close']"],
            guardrail_mode="SAFE_WRITE",
            record_prefix="[SIM]",
            blocked_keywords=list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS),
            locale="vi-VN",
            hover_reset_xy=None,
        ).model_dump(mode="json"),
        "demego_qltn_pilot": WebAppProfile(
            preset_key="demego_qltn_pilot",
            enabled=True,
            app_name="Demego QLTN",
            default_url="https://mulberrylane.sandbox.demego.vn",
            allowed_hosts=["mulberrylane.sandbox.demego.vn"],
            auth_strategy="FORM_LOGIN",
            discovery_mode="AUTO_FORM",
            login_path_markers=list(DEFAULT_DEMEGO_SELECTORS["login_path_markers"]),
            username_selectors=list(DEFAULT_DEMEGO_SELECTORS["username_selectors"]),
            password_selectors=list(DEFAULT_DEMEGO_SELECTORS["password_selectors"]),
            submit_selectors=list(DEFAULT_DEMEGO_SELECTORS["submit_selectors"]),
            overlay_dismiss_selectors=list(DEFAULT_DEMEGO_SELECTORS["overlay_dismiss_selectors"]),
            guardrail_mode="SAFE_WRITE",
            record_prefix="[SIM-BQL]",
            blocked_keywords=list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS),
            locale="vi-VN",
            hover_reset_xy=(1260, 12),
        ).model_dump(mode="json"),
        "no_web_app": WebAppProfile(
            preset_key="no_web_app",
            enabled=False,
            app_name="Không dùng Web App",
            default_url="",
            allowed_hosts=[],
            auth_strategy="NONE",
            discovery_mode="AUTO_FORM",
            login_path_markers=["/login"],
            guardrail_mode="READ_ONLY",
            record_prefix="[SIM]",
            blocked_keywords=[],
            locale="vi-VN",
            hover_reset_xy=None,
        ).model_dump(mode="json"),
    }


def _safe_parse_keywords(raw_json: str | None) -> list[str]:
    if not raw_json:
        return list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS)
    try:
        arr = json.loads(raw_json)
        if isinstance(arr, list):
            cleaned = [str(k).strip() for k in arr if str(k).strip()]
            return cleaned
    except (ValueError, TypeError):
        pass
    return list(DEFAULT_DEMEGO_BLOCKED_KEYWORDS)


def resolve_project_web_app_profile(
    project: Any,
    atlas_cfg: Any | None = None,
) -> WebAppProfile:
    """Resolve authoritative ``WebAppProfile`` from project SSOT with safe legacy fallback."""
    presets = get_web_app_presets()
    raw_json = getattr(project, "web_app_profile_json", None)
    if raw_json and isinstance(raw_json, str) and raw_json.strip():
        try:
            data = json.loads(raw_json)
            if isinstance(data, dict):
                return WebAppProfile.model_validate(data)
        except Exception:
            pass

    slug = str(getattr(project, "slug", "") or "").strip().lower()
    url = str(getattr(project, "default_portal_url", "") or "").strip()
    if slug == "mulberrylane" or (url and _DEMEGO_URL_RE.search(url)):
        base = dict(presets["demego_qltn_pilot"])
        if url:
            base["default_url"] = url
    elif url:
        base = dict(presets["generic_web_app"])
        base["default_url"] = url
        base["app_name"] = str(getattr(project, "name", "") or "Ứng dụng Web")[:120]
    else:
        base = dict(presets["no_web_app"])

    if atlas_cfg is not None:
        g_mode = str(getattr(atlas_cfg, "guardrail_mode", "") or "").strip().upper()
        if g_mode in {"READ_ONLY", "SAFE_WRITE", "FULL_RBAC"}:
            base["guardrail_mode"] = g_mode
        r_pref = str(getattr(atlas_cfg, "record_prefix", "") or "").strip()
        if r_pref:
            base["record_prefix"] = r_pref
        raw_bk = getattr(atlas_cfg, "blocked_keywords_json", None)
        if raw_bk:
            base["blocked_keywords"] = _safe_parse_keywords(raw_bk)

    return WebAppProfile.model_validate(base)


def sync_web_app_profile_tx(
    session: Any,
    project: Any,
    profile: WebAppProfile,
    atlas_cfg: Any | None = None,
) -> WebAppProfile:
    """Atomically write ``web_app_profile_json`` SSOT & 2-way sync legacy project/atlas fields."""
    validated = WebAppProfile.model_validate(profile.model_dump(mode="json"))
    project.web_app_profile_json = validated.model_dump_json()
    project.default_portal_url = validated.default_url if validated.enabled else ""
    session.add(project)

    if atlas_cfg is not None:
        atlas_cfg.guardrail_mode = validated.guardrail_mode
        atlas_cfg.record_prefix = validated.record_prefix
        atlas_cfg.blocked_keywords_json = json.dumps(
            validated.blocked_keywords, ensure_ascii=False
        )
        session.add(atlas_cfg)

    return validated
