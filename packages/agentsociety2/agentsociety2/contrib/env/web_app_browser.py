"""Domain-agnostic Playwright Web App environment driven by ``WebAppProfile`` SSOT."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import time
import unicodedata
from collections import OrderedDict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urljoin, urlparse

from agentsociety2.backend.services.urban_sim.crypto import (
    _LOCAL_HOSTNAMES,
    _is_disallowed_ip,
    validate_external_url,
)
from agentsociety2.backend.services.urban_sim.web_app_presets import (
    WebAppProfile,
    get_web_app_presets,
)
from agentsociety2.contrib.env._urban_events_sink import (
    append_urban_event,
    check_life_state_gate,
    effective_caller_agent_id,
    make_vault_accessor,
)
from agentsociety2.env import EnvBase, tool
from agentsociety2.logger import get_logger
from agentsociety2.storage import ColumnDef
from agentsociety2.storage.workspace_state import atomic_write_text

logger = get_logger()
_STATE_REL = "state/ENV_STATE.json"
_MAX_POOL_CONTEXTS = 12
_MAX_ACTIVE_BROWSER_OPS = 4
_DNS_CACHE_TTL_SECONDS = 60.0
_SAFE_READONLY_KEYS = frozenset(
    {
        "Escape",
        "Tab",
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "PageUp",
        "PageDown",
        "Home",
        "End",
    }
)

_EXTRACT_DOM_JS = """() => {
  const MAX_ELEMS = 85;
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  const sensitiveRe = /(pass|pwd|otp|pin|secret|token|cvv)/i;
  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };
  document.querySelectorAll('[data-as-ref]').forEach((el) => el.removeAttribute('data-as-ref'));

  const overlaySelector = [
    '[role="dialog"]',
    '[role="alertdialog"]',
    '.ant-modal-wrap:not([style*="display: none"])',
    '.ant-drawer-open',
    '.ant-popover:not(.ant-popover-hidden)',
    '[class*="quick-search"]',
    '[class*="command-palette"]',
    '[data-state="open"][role="dialog"]'
  ].join(', ');
  const activeOverlays = Array.from(document.querySelectorAll(overlaySelector)).filter((ov) => {
    if (!isVisible(ov)) return false;
    const cls = String(ov.className || '');
    if (cls.includes('ant-modal-wrap')) {
      const m = ov.querySelector('.ant-modal');
      return m ? isVisible(m) : true;
    }
    return true;
  });

  const candidateSelector = 'a[href], button, input:not([type="hidden"]), select, textarea, [role="button"], [role="menuitem"], [role="treeitem"], [role="tab"], [role="option"], [role="link"], li.ant-menu-item, div.ant-menu-submenu-title';
  const orderedNodes = [];
  const seenNodes = new Set();
  for (let i = activeOverlays.length - 1; i >= 0; i--) {
    const ov = activeOverlays[i];
    for (const el of ov.querySelectorAll(candidateSelector)) {
      if (!seenNodes.has(el)) {
        seenNodes.add(el);
        orderedNodes.push({ el, inOverlay: true });
      }
    }
  }
  for (const el of document.querySelectorAll(candidateSelector)) {
    if (!seenNodes.has(el)) {
      seenNodes.add(el);
      orderedNodes.push({ el, inOverlay: false });
    }
  }

  const elements = [];
  const closeRefIds = [];
  let idx = 0;
  for (const entry of orderedNodes) {
    if (elements.length >= MAX_ELEMS) break;
    const el = entry.el;
    if (!isVisible(el)) continue;
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const inputType = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : '';
    const aria = norm(el.getAttribute('aria-label'));
    const placeholder = norm(el.getAttribute('placeholder'));
    const nameAttr = norm(el.getAttribute('name'));
    const idAttr = norm(el.getAttribute('id'));
    const autoAttr = norm(el.getAttribute('autocomplete'));
    const text = norm(el.innerText || el.textContent || '');
    const titleAttr = norm(el.getAttribute('title'));
    const isCloseBtn = entry.inOverlay && (
      /^(close|đóng|thoát|hủy|x|×)$/i.test(aria) ||
      /^(close|đóng|thoát|hủy|x|×)$/i.test(text) ||
      Boolean(el.classList && (el.classList.contains('ant-modal-close') || el.classList.contains('ant-drawer-close')))
    );
    const rawLabel = aria || text || titleAttr || placeholder || nameAttr || (isCloseBtn ? 'Đóng' : '');
    const isFormField = tag === 'input' || tag === 'textarea' || tag === 'select';
    if (!isFormField && !isCloseBtn && (!rawLabel || rawLabel === tag || (/^\\d+\\+?$/.test(rawLabel) && rawLabel.length <= 3))) {
      continue;
    }
    if (tag === 'li' && el.querySelector('a[href]')) {
      continue;
    }
    const label = (rawLabel || tag).slice(0, 90);
    idx += 1;
    const refId = 'e' + idx;
    el.setAttribute('data-as-ref', refId);
    if (isCloseBtn) closeRefIds.push(refId);
    const disabled = Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true');
    const href = tag === 'a' ? (el.getAttribute('href') || '').slice(0, 80) : '';
    const isSensitiveInput = (
      inputType === 'password' ||
      sensitiveRe.test(nameAttr) ||
      sensitiveRe.test(idAttr) ||
      sensitiveRe.test(autoAttr) ||
      sensitiveRe.test(placeholder) ||
      sensitiveRe.test(aria)
    );
    const val = (tag === 'input' || tag === 'textarea' || tag === 'select')
      ? (isSensitiveInput ? '***' : norm(el.value || '').slice(0, 60))
      : '';
    const item = {
      ref_id: refId,
      tag,
      role,
      type: inputType,
      label,
      placeholder: placeholder.slice(0, 60),
      name: nameAttr.slice(0, 40),
      disabled,
      value_preview: val,
    };
    if (entry.inOverlay) item.in_overlay = true;
    if (href) item.href = href;
    elements.push(item);
  }

  let overlayTitle = '';
  if (activeOverlays.length > 0) {
    const topOv = activeOverlays[activeOverlays.length - 1];
    const hdr = topOv.querySelector('.ant-modal-title, .ant-drawer-title, h1, h2, h3, [role="heading"]');
    overlayTitle = norm(hdr ? (hdr.innerText || hdr.textContent) : (topOv.getAttribute('aria-label') || 'Modal/Overlay')).slice(0, 80);
  }

  const headings = Array.from(document.querySelectorAll('h1, h2, h3, .ant-breadcrumb, [role="alert"], .ant-message-notice, .toast'))
    .filter(isVisible)
    .map((el) => norm(el.innerText || el.textContent))
    .filter(Boolean)
    .slice(0, 10);
  const mainContainer = document.querySelector('main, [role="main"], .ant-layout-content, [class*="content-body"], #main-content');
  let mainExcerpt = '';
  if (mainContainer && isVisible(mainContainer)) {
    mainExcerpt = norm(mainContainer.innerText || mainContainer.textContent).slice(0, 1200);
  } else if (document.body) {
    const clone = document.body.cloneNode(true);
    clone.querySelectorAll('nav, aside, header, .ant-layout-sider, script, style').forEach((n) => n.remove());
    mainExcerpt = norm(clone.innerText || clone.textContent).slice(0, 1200);
  }
  const tableRows = [];
  const rowNodes = document.querySelectorAll('tbody tr, [role="row"]');
  for (const row of rowNodes) {
    if (tableRows.length >= 10) break;
    if (!isVisible(row)) continue;
    if (row.querySelectorAll('th').length > 0 && row.querySelectorAll('td, [role="cell"]').length === 0) continue;
    const rowTxt = norm(row.innerText || row.textContent);
    if (!rowTxt) continue;
    tableRows.push(rowTxt.slice(0, 140));
  }
  const bodyText = norm(document.body ? document.body.innerText : '').slice(0, 1800);
  return {
    url: window.location.href,
    title: norm(document.title),
    active_overlay: {
      detected: activeOverlays.length > 0,
      title: overlayTitle,
      close_ref_ids: closeRefIds.slice(0, 4),
    },
    headings,
    main_excerpt: mainExcerpt,
    table_rows: tableRows,
    body_excerpt: bodyText,
    elements,
  };
}"""

_CLICK_BY_TEXT_JS = """(targetText) => {
  const norm = (s) => (s || '').normalize('NFC').replace(/\\s+/g, ' ').trim().toLowerCase();
  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };
  document.querySelectorAll('[data-as-click-target]').forEach((el) => el.removeAttribute('data-as-click-target'));
  const want = norm(targetText);
  if (!want) return null;
  const nodes = Array.from(document.querySelectorAll(
    'a, button, .ant-menu-item, .ant-menu-submenu-title, .ant-tabs-tab, [role="menuitem"], [role="tab"], [role="button"], [role="link"]'
  )).filter((el) => {
    if (!isVisible(el)) return false;
    if (el.tagName.toLowerCase() === 'li' && el.querySelector('a, button')) return false;
    return true;
  });
  const labelOf = (el) => norm(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('title') || '');
  const exactMatches = nodes.filter((el) => labelOf(el) === want);
  let best = null;
  if (exactMatches.length > 0) {
    best = exactMatches.find((el) => el.tagName === 'A' || el.tagName === 'BUTTON') || exactMatches[exactMatches.length - 1];
  } else {
    const partials = nodes.filter((el) => labelOf(el).includes(want));
    partials.sort((a, b) => labelOf(a).length - labelOf(b).length);
    best = partials[0] || null;
  }
  if (best) {
    const innerClickable = best.querySelector('a, button');
    if (innerClickable && isVisible(innerClickable) && labelOf(innerClickable).includes(want)) {
      best = innerClickable;
    }
  }
  if (!best) return null;
  best.setAttribute('data-as-click-target', '1');
  return labelOf(best).slice(0, 120);
}"""

_IGNORED_INFLIGHT_URL_PARTS = (
    "socket.io",
    "/ws",
    "websocket",
    "event-stream",
    "/sse",
    "heartbeat",
    "ping",
    "analytics",
    "telemetry",
    "gtag",
    "sentry",
    "clarity",
    "hotjar",
)

_CHECK_PAGE_READY_JS = """() => {
  const readyState = document.readyState || '';
  const bodyEl = document.body;
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  const isVisible = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const st = window.getComputedStyle(el);
    if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1;
  };
  const bodyText = norm(bodyEl ? (bodyEl.innerText || bodyEl.textContent) : '');
  const lowBody = bodyText.toLowerCase();
  const hasAppSplash = bodyText.length < 150 && (
    lowBody.includes('đang tải ứng dụng') ||
    lowBody.includes('loading application')
  );
  const hasAriaLoading = Array.from(
    document.querySelectorAll('[aria-busy="true"], [role="progressbar"]')
  ).some(isVisible);

  const fullSpin = Array.from(
    document.querySelectorAll('.ant-spin-fullscreen, .ant-spin-blur, .ant-btn-loading, .ant-btn-loading-icon, .el-loading-mask')
  ).some(isVisible);
  const inMainOrButton = (el) => Boolean(
    el.closest('main, table, button, .ant-table, .ant-spin-nested-loading, [role="tabpanel"], [role="main"]')
  );
  const frameworkSpinner = Array.from(
    document.querySelectorAll(
      '.ant-spin-spinning, .MuiCircularProgress-root, .MuiLinearProgress-root, .spinner-border, .spinner-grow, .v-progress-circular, .animate-spin'
    )
  ).some((el) => {
    if (!isVisible(el)) return false;
    if (inMainOrButton(el)) return true;
    const r = el.getBoundingClientRect();
    return r.width >= 200 && r.height >= 150;
  });
  const skeletonLoading = Array.from(
    document.querySelectorAll('.ant-skeleton-active, .MuiSkeleton-root')
  ).some((el) => {
    if (!isVisible(el)) return false;
    const r = el.getBoundingClientRect();
    return r.width >= 120 && r.height >= 20;
  });
  const mainBlockingSpin = fullSpin || frameworkSpinner || skeletonLoading;

  const interactiveCount = Array.from(
    document.querySelectorAll('a[href], button, input:not([type="hidden"]), [role="menuitem"], li.ant-menu-item')
  ).filter(isVisible).length;
  const mainEl = document.querySelector('main, [role="main"], .ant-layout-content, [class*="content-body"], #main-content');
  const mainTextLen = norm(mainEl ? (mainEl.innerText || mainEl.textContent) : '').length;
  const tableRowCount = Array.from(document.querySelectorAll('tbody tr, [role="row"]')).filter(isVisible).length;
  const hasContent = interactiveCount >= 2 || bodyText.length >= 40;
  const docOk = readyState === 'interactive' || readyState === 'complete';
  const ready = docOk && !hasAppSplash && !hasAriaLoading && !mainBlockingSpin && hasContent;
  let reason = 'ok';
  if (!docOk) reason = 'document_loading';
  else if (hasAppSplash) reason = 'app_splash_visible';
  else if (hasAriaLoading) reason = 'aria_busy';
  else if (mainBlockingSpin) reason = 'blocking_spinner';
  else if (!hasContent) reason = 'empty_dom';
  const signature = `${bodyText.length}:${interactiveCount}:${tableRowCount}:${mainTextLen}`;
  return { ready, reason, interactiveCount, bodyLen: bodyText.length, tableRowCount, mainTextLen, signature };
}"""


def _norm_vi(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower().strip()


def _normalize_web_route(url_or_path: str | None) -> str:
    raw = str(url_or_path or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = (parsed.path if (parsed.scheme or parsed.netloc) else raw.split("?", 1)[0]).strip()
    if not path.startswith("/"):
        path = "/" + path
    return path.rstrip("/") or "/"


def _build_screen_digest(
    snapshot: dict[str, Any] | None,
    *,
    app_name: str = "Web App",
    error_msg: str = "",
) -> str:
    parts: list[str] = []
    if isinstance(snapshot, dict):
        url = str(snapshot.get("url") or "").strip()
        title = str(snapshot.get("title") or "").strip()
        if url:
            parsed = urlparse(url)
            short_url = (parsed.path or "/") + (f"?{parsed.query[:30]}" if parsed.query else "")
            parts.append(f"URL={short_url}")
        if title:
            parts.append(f"Title={title[:50]}")
        ov = snapshot.get("active_overlay")
        if isinstance(ov, dict) and ov.get("detected"):
            ov_title = str(ov.get("title") or "Overlay").strip()[:45]
            c_refs = ",".join(str(r) for r in (ov.get("close_ref_ids") or [])[:3])
            ref_hint = f" | close_refs=[{c_refs}]" if c_refs else ""
            parts.append(
                f"[ACTIVE_OVERLAY_BLOCKING: {ov_title}{ref_hint} -> gọi dismiss_web_overlay hoặc press_web_key('Escape')]"
            )
    else:
        parts.append(f"APP={app_name}")
    if error_msg:
        parts.append(f"ERR={error_msg[:110]}")
    digest = " | ".join(parts)
    if len(digest) > 450:
        digest = digest[:447] + "..."
    return digest


class WebAppBrowserEnv(EnvBase):
    """Domain-agnostic real Playwright Chromium environment driven by ``WebAppProfile``."""

    _agent_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("current_url", "TEXT"),
        ColumnDef("actions_count", "INTEGER"),
        ColumnDef("blocked_actions_count", "INTEGER"),
    ]
    _env_state_columns: ClassVar[list[ColumnDef]] = [
        ColumnDef("total_web_actions", "INTEGER"),
        ColumnDef("total_blocked_actions", "INTEGER"),
    ]

    @classmethod
    def is_concurrency_safe(cls) -> bool:
        return True

    @classmethod
    def description(cls) -> str:
        return (
            "Môi trường trình duyệt web thật (Playwright Chromium) cấu hình tổng quát theo "
            "WebAppProfile, hỗ trợ chống SSRF, phát hiện lớp phủ overlay và bảo vệ guardrail."
        )

    @classmethod
    def skill_dirs(cls) -> list[Path]:
        return [Path(__file__).resolve().parent / "urban_sim_skills" / "web_app"]

    def __init__(
        self,
        allowed_agent_ids: list[int] | None = None,
        web_app_profile: dict[str, Any] | WebAppProfile | None = None,
        default_portal_url: str = "",
        secrets_vault_path: str | None = None,
        screenshots_dir: str | None = None,
        events_log_path: str | None = None,
        guardrail_mode: str | None = None,
        record_prefix: str | None = None,
        blocked_keywords: list[str] | None = None,
        personas_meta: dict[str, dict[str, str]] | None = None,
        run_dir: str | None = None,
    ):
        super().__init__()
        if isinstance(web_app_profile, WebAppProfile):
            profile_obj = web_app_profile
        elif isinstance(web_app_profile, dict) and web_app_profile:
            profile_obj = WebAppProfile.model_validate(web_app_profile)
        else:
            presets = get_web_app_presets()
            base = dict(presets["generic_web_app"])
            if default_portal_url:
                base["default_url"] = str(default_portal_url).strip()
            profile_obj = WebAppProfile.model_validate(base)

        if default_portal_url and not profile_obj.default_url:
            profile_obj = profile_obj.model_copy(
                update={"default_url": validate_external_url(str(default_portal_url).strip())}
            )
        if guardrail_mode is not None:
            gm = str(guardrail_mode).strip().upper()
            if gm in {"READ_ONLY", "SAFE_WRITE", "FULL_RBAC"}:
                profile_obj = profile_obj.model_copy(update={"guardrail_mode": gm})
        if record_prefix is not None and str(record_prefix).strip():
            profile_obj = profile_obj.model_copy(
                update={"record_prefix": str(record_prefix).strip()}
            )
        if blocked_keywords is not None:
            profile_obj = profile_obj.model_copy(
                update={
                    "blocked_keywords": [
                        str(k).strip() for k in blocked_keywords if str(k).strip()
                    ]
                }
            )

        self._profile = profile_obj
        self._allowed_ids: set[int] = {int(x) for x in (allowed_agent_ids or [])}
        self._default_portal_url = str(self._profile.default_url or "").strip()
        self._screenshots_dir = Path(screenshots_dir).resolve() if screenshots_dir else None
        if self._screenshots_dir is not None:
            self._screenshots_dir.mkdir(parents=True, exist_ok=True)
        self._events_log_path = events_log_path
        if run_dir:
            self._run_dir: Path | None = Path(run_dir).resolve()
        elif events_log_path:
            self._run_dir = Path(events_log_path).resolve().parent
        elif self._screenshots_dir is not None:
            self._run_dir = self._screenshots_dir.parent.parent
        else:
            self._run_dir = None
        self._guardrail_mode = str(self._profile.guardrail_mode or "SAFE_WRITE").upper()
        self._record_prefix = str(self._profile.record_prefix or "[SIM]").strip()
        self._blocked_keywords = [
            _norm_vi(k) for k in (self._profile.blocked_keywords or []) if str(k).strip()
        ]
        self._personas_meta = {int(k): dict(v) for k, v in (personas_meta or {}).items()}

        self._vault_accessor = make_vault_accessor(secrets_vault_path)
        self._pool_lock = asyncio.Lock()
        self._browser_slots = asyncio.Semaphore(_MAX_ACTIVE_BROWSER_OPS)
        self._agent_locks: dict[int, asyncio.Lock] = {}
        self._playwright = None
        self._browser = None
        self._contexts: OrderedDict[int, tuple[Any, Any]] = OrderedDict()
        self._page_inflight: dict[int, dict[str, float]] = {}
        self._dns_cache: dict[str, tuple[float, bool, str]] = {}

        self._last_urls: dict[int, str] = {}
        self._actions_count: dict[int, int] = {}
        self._blocked_count: dict[int, int] = {}
        self._step_counter = 0

    @property
    def web_app_profile(self) -> WebAppProfile:
        return self._profile

    def _allowed_host_set(self, extra_url: str = "") -> set[str]:
        hosts: set[str] = {
            h.strip().lower() for h in (self._profile.allowed_hosts or []) if h and h.strip()
        }
        for u in (self._default_portal_url, extra_url):
            if u:
                parsed = urlparse(u)
                if parsed.hostname:
                    hosts.add(parsed.hostname.strip().lower())
        return hosts

    async def _is_host_ssrf_blocked_async(
        self,
        hostname: str,
        *,
        allowed_hosts: set[str] | None = None,
    ) -> tuple[bool, str]:
        host = (hostname or "").strip().lower()
        if not host:
            return True, "EMPTY_HOSTNAME"

        local_allowed = os.getenv("URBAN_SIM_ALLOW_LOCAL_URLS", "").strip() == "1"
        if local_allowed and allowed_hosts and host in allowed_hosts:
            return False, ""

        if host in _LOCAL_HOSTNAMES or host.endswith(".localhost") or host.endswith(".local"):
            return True, f"LOCAL_HOSTNAME:{host}"
        if _is_disallowed_ip(host):
            return True, f"DISALLOWED_IP:{host}"

        now = time.monotonic()
        cached = self._dns_cache.get(host)
        if cached is not None and cached[0] > now:
            return cached[1], cached[2]

        try:
            infos = await asyncio.to_thread(
                socket.getaddrinfo, host, None, type=socket.SOCK_STREAM
            )
        except OSError as exc:
            self._dns_cache[host] = (now + _DNS_CACHE_TTL_SECONDS, True, f"DNS_FAILED:{exc}")
            return True, f"DNS_FAILED:{exc}"

        if not infos:
            self._dns_cache[host] = (now + _DNS_CACHE_TTL_SECONDS, True, "DNS_EMPTY")
            return True, "DNS_EMPTY"

        for info in infos:
            addr = info[4][0]
            if _is_disallowed_ip(addr):
                reason = f"DNS_PRIVATE_IP:{addr}"
                self._dns_cache[host] = (now + _DNS_CACHE_TTL_SECONDS, True, reason)
                return True, reason

        self._dns_cache[host] = (now + _DNS_CACHE_TTL_SECONDS, False, "")
        return False, ""

    async def _evaluate_route_policy(
        self,
        url: str,
        *,
        is_navigation: bool,
        resource_type: str,
        allowed_hosts: set[str],
    ) -> tuple[bool, str]:
        """2-tier Playwright SSRF policy: Tier-1 checks private IPs on ``**/*``; Tier-2 enforces domain allowlist on navigations/documents/iframes."""
        cleaned = str(url or "").strip()
        if not cleaned:
            return False, "EMPTY_URL"
        parsed = urlparse(cleaned)
        scheme = parsed.scheme.lower()
        if scheme in {"about", "data", "blob"}:
            return True, ""
        if scheme not in {"http", "https"}:
            return False, f"DISALLOWED_SCHEME:{scheme}"
        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            return False, "MISSING_HOSTNAME"

        blocked, reason = await self._is_host_ssrf_blocked_async(
            hostname, allowed_hosts=allowed_hosts
        )
        if blocked:
            return False, reason

        if is_navigation or resource_type in {"document", "iframe"}:
            if allowed_hosts and hostname not in allowed_hosts:
                return False, f"CROSS_DOMAIN_NAVIGATION:{hostname}"

        return True, ""

    def _build_route_handler(self, aid: int):
        async def _handler(route: Any) -> None:
            try:
                req = route.request
                req_url = str(getattr(req, "url", "") or "")
                res_type = str(getattr(req, "resource_type", "") or "").lower()
                is_nav = bool(
                    getattr(req, "is_navigation_request", lambda: False)()
                )
                vault = self._vault_accessor()
                creds = (vault.get("portal_credentials") or {}).get(str(aid)) or {}
                allowed = self._allowed_host_set(
                    str(creds.get("portal_url") or self._last_urls.get(aid, "") or "")
                )
                allow, reason = await self._evaluate_route_policy(
                    req_url,
                    is_navigation=is_nav,
                    resource_type=res_type,
                    allowed_hosts=allowed,
                )
                if not allow:
                    logger.warning(
                        "WebAppBrowserEnv blocked Playwright route for agent %d: %s (%s)",
                        aid,
                        req_url[:140],
                        reason,
                    )
                    await route.abort("blockedbyclient")
                    return
                await route.continue_()
            except Exception:
                try:
                    await route.abort("blockedbyclient")
                except Exception:
                    pass

        return _handler

    def _agent_lock(self, agent_id: int) -> asyncio.Lock:
        aid = int(agent_id)
        if aid not in self._agent_locks:
            self._agent_locks[aid] = asyncio.Lock()
        return self._agent_locks[aid]

    def _assert_allowed(self, agent_id: int) -> tuple[bool, dict[str, Any]]:
        aid = int(agent_id)
        if not self._profile.enabled:
            return False, {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="WEB_APP_DISABLED"
                ),
                "ok": False,
                "code": "WEB_APP_DISABLED",
                "error": f"Dự án hiện tắt môi trường trình duyệt '{self._profile.app_name}' (no_web_app).",
            }
        if aid not in self._allowed_ids:
            return False, {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="ACCESS_DENIED"
                ),
                "ok": False,
                "code": "ACCESS_DENIED",
                "error": f"ACCESS_DENIED: Tác nhân {aid} không được phân quyền truy cập '{self._profile.app_name}'.",
            }
        life_ok, life_state = check_life_state_gate(self._run_dir, aid)
        if not life_ok:
            return False, {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg=f"LIFE_STATE:{life_state}"
                ),
                "ok": False,
                "code": "LIFE_STATE_BLOCKED",
                "life_state": life_state,
                "error": f"LIFE_STATE_BLOCKED: Tác nhân {aid} đang ở trạng thái '{life_state}', không thể thao tác trình duyệt.",
            }
        return True, {}

    def _agent_meta(self, agent_id: int) -> tuple[str, str]:
        m = self._personas_meta.get(int(agent_id), {})
        return str(m.get("full_name") or f"Agent-{agent_id}"), str(m.get("role_title") or "")

    def _storage_state_path(self, agent_id: int) -> Path | None:
        if self._workspace_root is None:
            return None
        state_dir = self._workspace_root / "state" / "browser_states"
        state_dir.mkdir(parents=True, exist_ok=True)
        return state_dir / f"agent_{int(agent_id)}.json"

    async def _ensure_browser(self):
        if self._browser is not None:
            return self._browser
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-notifications"],
        )
        return self._browser

    def _attach_inflight_tracker(self, aid: int, page: Any) -> None:
        bucket: dict[str, float] = {}
        self._page_inflight[aid] = bucket

        def _track_req(req: Any) -> None:
            try:
                if getattr(req, "resource_type", "") not in {"xhr", "fetch"}:
                    return
                url_low = str(getattr(req, "url", "") or "").lower()
                if any(part in url_low for part in _IGNORED_INFLIGHT_URL_PARTS):
                    return
                bucket[f"{id(req)}:{url_low[:160]}"] = time.monotonic()
            except Exception:
                pass

        def _drop_req(req: Any) -> None:
            try:
                url_low = str(getattr(req, "url", "") or "").lower()
                bucket.pop(f"{id(req)}:{url_low[:160]}", None)
            except Exception:
                pass

        page.on("request", _track_req)
        page.on("requestfinished", _drop_req)
        page.on("requestfailed", _drop_req)

    def _count_active_inflight(self, aid: int | None) -> int:
        if aid is None:
            return 0
        bucket = self._page_inflight.get(int(aid))
        if not bucket:
            return 0
        now = time.monotonic()
        stale = [k for k, started in bucket.items() if (now - started) > 12.0]
        for k in stale:
            bucket.pop(k, None)
        return len(bucket)

    async def _get_page(self, agent_id: int):
        aid = int(agent_id)
        async with self._pool_lock:
            if aid in self._contexts:
                ctx, page = self._contexts[aid]
                self._contexts.move_to_end(aid)
                return page

            while len(self._contexts) >= _MAX_POOL_CONTEXTS:
                evict_aid = next(
                    (k for k in self._contexts if k != aid and not self._agent_lock(k).locked()),
                    None,
                )
                if evict_aid is None:
                    evict_aid = next((k for k in self._contexts if k != aid), None)
                if evict_aid is None:
                    break
                evict_ctx, evict_page = self._contexts.pop(evict_aid)
                self._page_inflight.pop(evict_aid, None)
                try:
                    self._last_urls[evict_aid] = evict_page.url or self._last_urls.get(evict_aid, "")
                    st_path = self._storage_state_path(evict_aid)
                    if st_path is not None:
                        await evict_ctx.storage_state(path=str(st_path))
                except Exception:
                    logger.debug("Failed saving storage_state on pool eviction for agent %d", evict_aid, exc_info=True)
                try:
                    await evict_ctx.close()
                except Exception:
                    pass

            browser = await self._ensure_browser()
            st_path = self._storage_state_path(aid)
            ctx_kwargs: dict[str, Any] = {
                "viewport": {"width": 1280, "height": 800},
                "locale": self._profile.locale or "vi-VN",
                "permissions": ["notifications"],
            }
            if st_path is not None and st_path.is_file():
                ctx_kwargs["storage_state"] = str(st_path)
            ctx = await browser.new_context(**ctx_kwargs)
            await ctx.route("**/*", self._build_route_handler(aid))
            page = await ctx.new_page()
            page.set_default_timeout(15000)
            self._attach_inflight_tracker(aid, page)
            self._contexts[aid] = (ctx, page)
            return page

    async def _save_context_state(self, agent_id: int, page: Any) -> None:
        aid = int(agent_id)
        try:
            self._last_urls[aid] = page.url or ""
            st_path = self._storage_state_path(aid)
            if st_path is not None and aid in self._contexts:
                ctx, _ = self._contexts[aid]
                await ctx.storage_state(path=str(st_path))
        except Exception:
            logger.debug("Could not persist Playwright storage_state for agent %d", aid, exc_info=True)

    async def _wait_until_page_ready(
        self,
        page: Any,
        *,
        agent_id: int | None = None,
        timeout_ms: int = 4500,
        initial_settle_ms: int = 260,
        require_stable_polls: int = 2,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        if initial_settle_ms > 0:
            await page.wait_for_timeout(initial_settle_ms)
        deadline = t0 + max(0.3, timeout_ms / 1000.0)
        last_reason = "init"
        last_sig: str | None = None
        stable_streak = 0
        needed_streak = max(1, int(require_stable_polls))
        while True:
            inflight = self._count_active_inflight(agent_id)
            if inflight > 0:
                stable_streak = 0
                last_sig = None
                last_reason = f"inflight_api:{inflight}"
            else:
                try:
                    state = await page.evaluate(_CHECK_PAGE_READY_JS)
                    if isinstance(state, dict) and state.get("ready"):
                        sig = str(state.get("signature") or "")
                        if last_sig is not None and sig == last_sig:
                            stable_streak += 1
                        else:
                            last_sig = sig
                            stable_streak = 1
                            last_reason = "dom_mutating"
                        if stable_streak >= needed_streak:
                            return {
                                "ready": True,
                                "capture_status": "READY",
                                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                                "reason": "ok",
                            }
                    else:
                        stable_streak = 0
                        last_sig = None
                        if isinstance(state, dict):
                            last_reason = str(state.get("reason") or last_reason)
                except Exception as exc:
                    stable_streak = 0
                    last_sig = None
                    last_reason = f"eval_retry:{type(exc).__name__}"
            if time.monotonic() >= deadline:
                return {
                    "ready": False,
                    "capture_status": "LOADING_TIMEOUT",
                    "elapsed_ms": int((time.monotonic() - t0) * 1000),
                    "reason": last_reason,
                }
            await page.wait_for_timeout(150)

    async def _dismiss_hover_overlays(self, page: Any) -> None:
        """Optionally move cursor to profile.hover_reset_xy when explicitly configured."""
        xy = self._profile.hover_reset_xy
        if not xy:
            return
        try:
            await page.mouse.move(int(xy[0]), int(xy[1]))
            await page.wait_for_timeout(180)
        except Exception:
            pass

    async def _capture_screenshot(
        self,
        agent_id: int,
        page: Any,
        action_tag: str,
        *,
        capture_status: str = "READY",
        current_url: str = "",
    ) -> tuple[str | None, int | None]:
        if self._screenshots_dir is None:
            return None, None
        aid = int(agent_id)
        count = self._actions_count.get(aid, 0) + 1
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe_tag = "".join(c if c.isalnum() or c in "_-" else "_" for c in action_tag)[:24]
        filename = f"agent_{aid}_s{count}_{safe_tag}_{ts}.jpg"
        target = self._screenshots_dir / filename
        tmp_target = self._screenshots_dir / f".{filename}.tmp"
        try:
            for attempt in range(2):
                try:
                    await page.screenshot(
                        path=str(tmp_target),
                        type="jpeg",
                        quality=70,
                        full_page=False,
                        animations="disabled",
                        timeout=15000,
                    )
                    break
                except Exception:
                    if attempt >= 1:
                        raise
                    await page.wait_for_timeout(250)
            os.replace(tmp_target, target)
            img_bytes = target.read_bytes()
            size_bytes = len(img_bytes)

            cur_url = str(current_url or page.url or "").strip()
            cur_route = _normalize_web_route(cur_url)
            meta_path = self._screenshots_dir / f"agent_{aid}_latest.meta.json"
            prev_meta: dict[str, Any] = {}
            if meta_path.is_file():
                try:
                    loaded = json.loads(meta_path.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        prev_meta = loaded
                except Exception:
                    prev_meta = {}

            latest_copy = self._screenshots_dir / f"agent_{aid}_latest.jpg"
            is_ready_shot = capture_status == "READY" and size_bytes > 0
            if is_ready_shot:
                tmp_latest = self._screenshots_dir / f".agent_{aid}_latest.jpg.tmp"
                tmp_latest.write_bytes(img_bytes)
                os.replace(tmp_latest, latest_copy)
                latest_img_file = filename
                latest_img_url = cur_url
                latest_img_route = cur_route
                latest_img_status = "READY"
            else:
                latest_img_file = prev_meta.get("latest_image_filename") or (
                    latest_copy.name if latest_copy.is_file() else None
                )
                latest_img_url = prev_meta.get("latest_image_url") or ""
                latest_img_route = prev_meta.get("latest_image_route_path") or ""
                latest_img_status = prev_meta.get("latest_image_status") or capture_status

            meta_payload = {
                "agent_id": aid,
                "last_screenshot_filename": filename,
                "last_screenshot_bytes": size_bytes,
                "capture_status": capture_status,
                "current_url": cur_url,
                "current_route_path": cur_route,
                "latest_image_filename": latest_img_file,
                "latest_image_url": latest_img_url,
                "latest_image_route_path": latest_img_route,
                "latest_image_status": latest_img_status,
                "captured_at": datetime.now(UTC).isoformat(),
            }
            atomic_write_text(
                meta_path,
                json.dumps(meta_payload, ensure_ascii=False, indent=2),
            )
            return filename, size_bytes
        except Exception:
            logger.debug("Screenshot capture failed for agent %d", aid, exc_info=True)
            try:
                if tmp_target.exists():
                    tmp_target.unlink()
            except OSError:
                pass
            return None, None

    async def _extract_snapshot(self, page: Any) -> dict[str, Any]:
        snap = await page.evaluate(_EXTRACT_DOM_JS)
        raw_str = json.dumps(snap, ensure_ascii=False)
        if len(raw_str) > 8500 and isinstance(snap, dict):
            snap["body_excerpt"] = str(snap.get("body_excerpt") or "")[:500]
            if len(json.dumps(snap, ensure_ascii=False)) > 8500:
                snap["main_excerpt"] = str(snap.get("main_excerpt") or "")[:700]
            if len(json.dumps(snap, ensure_ascii=False)) > 8500:
                snap["elements"] = (snap.get("elements") or [])[:55]
        return snap

    def _emit_web_event(
        self,
        agent_id: int,
        action: str,
        summary: str,
        *,
        url: str = "",
        screenshot_file: str | None = None,
        ok: bool = True,
        extra: dict[str, Any] | None = None,
    ) -> None:
        name, role = self._agent_meta(agent_id)
        append_urban_event(
            self._events_log_path,
            stream="WEB",
            agent_id=int(agent_id),
            agent_name=name,
            role_title=role,
            action=action,
            summary=summary,
            sim_time=self.t,
            screenshot_file=screenshot_file,
            ok=ok,
            details={"url": url, "app_name": self._profile.app_name, **(extra or {})},
        )

    def _is_on_login_path(self, url_or_path: str) -> bool:
        low = urlparse(str(url_or_path or "")).path.lower()
        return any(m.lower() in low for m in (self._profile.login_path_markers or ["/login"]))

    async def _find_first_visible_locator(self, page: Any, selectors: list[str]):
        for sel in selectors:
            if not sel:
                continue
            try:
                loc = page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    return loc
            except Exception:
                continue
        return None

    async def to_workspace(self, workspace_path=None) -> None:
        if workspace_path is not None:
            self._bind_workspace(workspace_path)
        if self._workspace_root is None:
            return
        async with self._pool_lock:
            for aid, (ctx, page) in list(self._contexts.items()):
                try:
                    self._last_urls[aid] = page.url or self._last_urls.get(aid, "")
                    st_path = self._storage_state_path(aid)
                    if st_path is not None:
                        await ctx.storage_state(path=str(st_path))
                except Exception:
                    pass
        atomic_write_text(
            self._workspace_root / _STATE_REL,
            json.dumps(
                {
                    "last_urls": {str(k): v for k, v in self._last_urls.items()},
                    "actions_count": {str(k): v for k, v in self._actions_count.items()},
                    "blocked_count": {str(k): v for k, v in self._blocked_count.items()},
                    "step_counter": self._step_counter,
                    "app_name": self._profile.app_name,
                    "preset_key": self._profile.preset_key,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )

    async def restore(self, workspace_path) -> bool:
        self._bind_workspace(workspace_path)
        state_path = self._workspace_root / _STATE_REL
        if not state_path.is_file():
            return False
        state = json.loads(state_path.read_text(encoding="utf-8"))
        self._last_urls = {int(k): str(v) for k, v in (state.get("last_urls") or {}).items()}
        self._actions_count = {int(k): int(v) for k, v in (state.get("actions_count") or {}).items()}
        self._blocked_count = {int(k): int(v) for k, v in (state.get("blocked_count") or {}).items()}
        self._step_counter = int(state.get("step_counter") or 0)
        return True

    async def close(self):
        async with self._pool_lock:
            for _, (ctx, _page) in list(self._contexts.items()):
                try:
                    await ctx.close()
                except Exception:
                    pass
            self._contexts.clear()
            self._page_inflight.clear()
            if self._browser is not None:
                try:
                    await self._browser.close()
                except Exception:
                    pass
                self._browser = None
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None

    def _check_tainted_write(self, aid: int, candidate_text: str) -> dict[str, Any] | None:
        if self._run_dir is None:
            return None
        cand_norm = " ".join(_norm_vi(candidate_text).split())
        if len(cand_norm) < 24:
            return None
        taint_path = self._run_dir / "agents" / f"agent_{int(aid):04d}" / "state" / "tainted_untrusted.json"
        if not taint_path.is_file():
            return None
        try:
            data = json.loads(taint_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        entries = list((data or {}).get("entries") or [])
        if not entries:
            return None

        cand_grams = {cand_norm[i : i + 24] for i in range(0, len(cand_norm) - 23)}
        for ent in reversed(entries):
            if not isinstance(ent, dict):
                continue
            src_norm = " ".join(_norm_vi(str(ent.get("text") or "")).split())
            if len(src_norm) < 24:
                continue
            for gram in cand_grams:
                if gram in src_norm:
                    return {
                        "screen_digest": _build_screen_digest(
                            None, app_name=self._profile.app_name, error_msg="BLOCKED_TAINTED_WRITE"
                        ),
                        "ok": False,
                        "code": "BLOCKED_TAINTED_WRITE",
                        "connector_key": ent.get("connector_key"),
                        "matched_excerpt": gram,
                        "error": (
                            f"BLOCKED_TAINTED_WRITE: Nội dung ghi vào '{self._profile.app_name}' trùng khớp >= 24 ký tự với nguồn UNTRUSTED "
                            f"('{ent.get('connector_key')}')."
                        ),
                    }
        return None

    def _check_click_guardrail(self, aid: int, page: Any, label_text: str) -> dict[str, Any] | None:
        norm_lbl = _norm_vi(label_text)
        cur_url = str(getattr(page, "url", "") or "")
        if self._guardrail_mode == "READ_ONLY":
            write_terms = (
                "lưu",
                "tạo",
                "gửi",
                "xóa",
                "xoá",
                "duyệt",
                "chốt",
                "save",
                "submit",
                "create",
                "delete",
                "approve",
            )
            if any(term in norm_lbl for term in write_terms):
                self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                self._emit_web_event(aid, "guardrail_block", f"READ_ONLY chặn bấm '{label_text}'", url=cur_url, ok=False)
                return {
                    "screen_digest": _build_screen_digest(
                        {"url": cur_url, "title": ""},
                        app_name=self._profile.app_name,
                        error_msg=f"GUARDRAIL_BLOCKED_READ_ONLY:{norm_lbl[:40]}",
                    ),
                    "ok": False,
                    "code": "GUARDRAIL_BLOCKED",
                    "error": f"GUARDRAIL_BLOCKED (READ_ONLY): Bị chặn thao tác ghi '{label_text}'.",
                }
        elif self._guardrail_mode == "SAFE_WRITE":
            for kw in self._blocked_keywords:
                if kw and kw in norm_lbl:
                    self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                    self._emit_web_event(
                        aid,
                        "guardrail_block",
                        f"SAFE_WRITE chặn nút nguy hiểm '{label_text}' (match '{kw}')",
                        url=cur_url,
                        ok=False,
                    )
                    return {
                        "screen_digest": _build_screen_digest(
                            {"url": cur_url, "title": ""},
                            app_name=self._profile.app_name,
                            error_msg=f"GUARDRAIL_BLOCKED_SAFE_WRITE:{kw}",
                        ),
                        "ok": False,
                        "code": "GUARDRAIL_BLOCKED",
                        "error": f"GUARDRAIL_BLOCKED (SAFE_WRITE): Cấm thao tác chứa từ khóa nhạy cảm '{kw}'.",
                    }
        return None

    async def _do_observe_web_app(
        self,
        agent_id: int,
        *,
        action_name: str = "observe_web_app",
        login_tool_name: str = "login_web_app",
    ) -> dict[str, Any]:
        aid = effective_caller_agent_id(agent_id)
        if not self._profile.enabled:
            return {"agent_id": aid, "software_access_enabled": False, "web_app_enabled": False}
        if aid not in self._allowed_ids:
            return {"agent_id": aid, "software_access_enabled": False}
        life_ok, life_state = check_life_state_gate(self._run_dir, aid)
        if not life_ok:
            return {
                "agent_id": aid,
                "software_access_enabled": True,
                "life_state_blocked": True,
                "life_state": life_state,
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg=f"LIFE_STATE:{life_state}"
                ),
            }
        async with self._agent_lock(aid), self._browser_slots:
            if aid not in self._contexts and aid not in self._last_urls:
                return {
                    "screen_digest": _build_screen_digest(
                        None, app_name=self._profile.app_name, error_msg="NOT_LOGGED_IN"
                    ),
                    "agent_id": aid,
                    "software_access_enabled": True,
                    "app_name": self._profile.app_name,
                    "status": "NOT_LOGGED_IN",
                    "portal_url": self._default_portal_url,
                    "hint": f"QUAN TRỌNG: Gọi lại ask_env với readonly=False để chạy {login_tool_name} mở '{self._profile.app_name}'.",
                }
            page = await self._get_page(aid)
            if (not page.url or page.url == "about:blank") and self._last_urls.get(aid):
                target_url = validate_external_url(self._last_urls[aid])
                await page.goto(target_url, wait_until="domcontentloaded")
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=5000, initial_settle_ms=150, require_stable_polls=1
            )
            snap = await self._extract_snapshot(page)
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "agent_id": aid,
                "app_name": self._profile.app_name,
                "action": action_name,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=True, kind="observe")
    async def observe_web_app(self, agent_id: int) -> dict[str, Any]:
        """Quan sát màn hình ứng dụng Web hiện tại của tác nhân (trả screen_digest, active_overlay và các phần tử [e1..eN])."""
        return await self._do_observe_web_app(
            agent_id, action_name="observe_web_app", login_tool_name="login_web_app"
        )

    async def _do_login_web_app(
        self,
        agent_id: int,
        portal_url: str = "",
        *,
        action_name: str = "login_web_app",
    ) -> dict[str, Any]:
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err

        vault = self._vault_accessor()
        creds = (vault.get("portal_credentials") or {}).get(str(aid)) or {}
        target_url = str(portal_url or creds.get("portal_url") or self._default_portal_url).strip()
        if not target_url:
            return {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="MISSING_WEB_URL"
                ),
                "ok": False,
                "code": "MISSING_WEB_URL",
                "error": f"MISSING_WEB_URL: Chưa cấu hình URL cho '{self._profile.app_name}'.",
            }
        target_url = validate_external_url(target_url)

        auth_strategy = str(self._profile.auth_strategy or "FORM_LOGIN").upper()
        username = str(creds.get("username") or "").strip()
        password = str(creds.get("password") or "")
        if auth_strategy == "FORM_LOGIN" and (not username or not password):
            return {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="MISSING_CREDENTIALS"
                ),
                "ok": False,
                "code": "MISSING_CREDENTIALS",
                "error": f"MISSING_CREDENTIALS: Chưa cấu hình username/password cho tác nhân {aid} truy cập '{self._profile.app_name}'.",
            }

        async with self._agent_lock(aid), self._browser_slots:
            if aid in self._contexts:
                page = await self._get_page(aid)
                cur_url = str(page.url or "")
                cur_parsed = urlparse(cur_url)
                if (
                    cur_parsed.netloc == urlparse(target_url).netloc
                    and not self._is_on_login_path(cur_url)
                    and cur_url != "about:blank"
                ):
                    snap = await self._extract_snapshot(page)
                    if len(snap.get("elements") or []) >= 2:
                        return {
                            "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                            "ok": True,
                            "already_logged_in": True,
                            "url": snap.get("url"),
                            "snapshot": snap,
                            "hint": f"Bạn đã vào sẵn '{self._profile.app_name}'. Hãy dùng click_web_text / click_web_element / navigate_web_path để thao tác.",
                        }

            page = await self._get_page(aid)
            await page.goto(target_url, wait_until="domcontentloaded")
            try:
                await page.wait_for_selector(
                    "input:visible, [role='menuitem']:visible, nav:visible, main:visible",
                    timeout=15000,
                )
            except Exception:
                pass
            await page.wait_for_timeout(400)

            if auth_strategy in {"FORM_LOGIN", "STORAGE_STATE"} and username and password:
                pwd_loc = None
                if self._profile.discovery_mode == "CUSTOM_SELECTORS" and self._profile.password_selectors:
                    pwd_loc = await self._find_first_visible_locator(page, self._profile.password_selectors)
                if pwd_loc is None:
                    pwd_count = await page.locator("input[type='password']:visible").count()
                    if pwd_count == 0 and self._profile.preset_key == "demego_qltn_pilot":
                        legacy_toggle = page.locator("button:has-text('Mật khẩu cũ có chữ'):visible").first
                        if await legacy_toggle.count() > 0:
                            await legacy_toggle.click()
                            try:
                                await page.wait_for_selector("input[type='password']:visible", timeout=5000)
                            except Exception:
                                pass
                            await page.wait_for_timeout(200)
                    if await page.locator("input[type='password']:visible").count() > 0:
                        pwd_loc = page.locator("input[type='password']:visible").first

                if pwd_loc is not None:
                    was_on_login = self._is_on_login_path(page.url or "")
                    user_loc = None
                    if self._profile.discovery_mode == "CUSTOM_SELECTORS" and self._profile.username_selectors:
                        user_loc = await self._find_first_visible_locator(page, self._profile.username_selectors)
                    if user_loc is None:
                        user_loc = await self._find_first_visible_locator(
                            page,
                            [
                                "input[name*='user' i]:visible",
                                "input[name*='email' i]:visible",
                                "input[name*='account' i]:visible",
                                "input[type='email']:visible",
                                "input[type='text']:visible",
                            ],
                        )
                    if user_loc is not None:
                        await user_loc.fill(username)
                    await pwd_loc.fill(password)
                    await page.wait_for_timeout(200)

                    submit_loc = None
                    if self._profile.discovery_mode == "CUSTOM_SELECTORS" and self._profile.submit_selectors:
                        submit_loc = await self._find_first_visible_locator(page, self._profile.submit_selectors)
                    if submit_loc is None:
                        submit_loc = await self._find_first_visible_locator(
                            page,
                            [
                                "button[type='submit']:visible",
                                "button:has-text('Đăng nhập'):visible",
                                "button:has-text('Login'):visible",
                                "button:has-text('Sign in'):visible",
                            ],
                        )
                    if submit_loc is not None and not await submit_loc.is_disabled():
                        await submit_loc.click()
                    else:
                        await pwd_loc.press("Enter")

                    if was_on_login:
                        markers = list(self._profile.login_path_markers or ["/login"])
                        try:
                            await page.wait_for_function(
                                "(markers) => !markers.some((m) => window.location.pathname.toLowerCase().includes(String(m).toLowerCase()))",
                                arg=markers,
                                timeout=12000,
                            )
                        except Exception:
                            pass

            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=7000, initial_settle_ms=260, require_stable_polls=2
            )
            for dismiss_sel in (
                *(self._profile.overlay_dismiss_selectors or []),
                "button:has-text('Không nhắc lại'):visible",
                "button:has-text('Đóng'):visible",
            ):
                try:
                    btn = page.locator(dismiss_sel).first
                    if await btn.count() > 0 and await btn.is_visible():
                        await btn.click()
                        await page.wait_for_timeout(180)
                except Exception:
                    pass
            await self._dismiss_hover_overlays(page)

            still_on_login = (
                auth_strategy == "FORM_LOGIN"
                and self._is_on_login_path(page.url or "")
                and await page.locator("input[type='password']:visible, input[aria-label^='OTP Input']:visible").count() > 0
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                "login",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or target_url),
            )
            extra_meta = {
                "capture_status": readiness["capture_status"],
                "screenshot_bytes": shot_bytes,
                "wait_elapsed_ms": readiness["elapsed_ms"],
                "auth_strategy": auth_strategy,
            }
            if still_on_login:
                self._emit_web_event(
                    aid,
                    action_name,
                    f"Đăng nhập {self._profile.app_name} thất bại hoặc vẫn ở trang login -> {snap.get('url', target_url)}",
                    url=str(snap.get("url") or target_url),
                    screenshot_file=shot,
                    ok=False,
                    extra=extra_meta,
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg="LOGIN_FAILED_OR_STILL_ON_LOGIN_PAGE"
                    ),
                    "ok": False,
                    "error": "LOGIN_FAILED_OR_STILL_ON_LOGIN_PAGE",
                    "url": snap.get("url"),
                    "screenshot": shot,
                    "capture_status": readiness["capture_status"],
                    "snapshot": snap,
                }

            self._emit_web_event(
                aid,
                action_name,
                f"Mở/đăng nhập {self._profile.app_name} -> {snap.get('url', target_url)}",
                url=str(snap.get("url") or target_url),
                screenshot_file=shot,
                extra=extra_meta,
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "url": snap.get("url"),
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def login_web_app(self, agent_id: int, portal_url: str = "") -> dict[str, Any]:
        """Mở và đăng nhập vào ứng dụng Web của dự án theo chiến lược xác thực (FORM_LOGIN / NONE / STORAGE_STATE)."""
        return await self._do_login_web_app(
            agent_id, portal_url=portal_url, action_name="login_web_app"
        )

    @tool(readonly=False)
    async def click_web_element(self, agent_id: int, ref_id: str) -> dict[str, Any]:
        """Bấm nút, menu hoặc liên kết theo mã ref_id ([e1], [e2]...) trên màn hình ứng dụng Web."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        clean_ref = ref_id.strip().lstrip("[").rstrip("]")
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                await self._extract_snapshot(page)
                loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "click_web_element",
                    f"Không tìm thấy phần tử [{clean_ref}] trên màn hình",
                    url=str(snap.get("url") or page.url or ""),
                    ok=False,
                    extra={"error": "ELEMENT_NOT_FOUND", "ref_id": clean_ref},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg=f"ELEMENT_NOT_FOUND:{clean_ref}"
                    ),
                    "ok": False,
                    "code": "ELEMENT_NOT_FOUND",
                    "error": f"Không tìm thấy phần tử '{clean_ref}' trên màn hình hiện tại.",
                    "snapshot": snap,
                }

            label_text = _norm_vi(
                (await loc.inner_text() or "")
                + " "
                + (await loc.get_attribute("aria-label") or "")
            )
            blocked = self._check_click_guardrail(aid, page, label_text)
            if blocked is not None:
                return blocked
            taint_blocked = self._check_tainted_write(aid, label_text)
            if taint_blocked is not None:
                self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                self._emit_web_event(
                    aid,
                    "BLOCKED_TAINTED_WRITE",
                    f"Chặn thao tác nghi nhiễm prompt injection trên nút '{label_text[:60]}'",
                    url=str(page.url or ""),
                    ok=False,
                    extra=taint_blocked,
                )
                return taint_blocked

            await loc.click()
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=4500, initial_settle_ms=260, require_stable_polls=2
            )
            await self._dismiss_hover_overlays(page)
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                f"click_{clean_ref}",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "click_web_element",
                f"Bấm [{clean_ref}] '{label_text[:60]}' -> {snap.get('url', '')}",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                    "wait_elapsed_ms": readiness["elapsed_ms"],
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "clicked": clean_ref,
                "label": label_text,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def click_web_text(self, agent_id: int, text: str) -> dict[str, Any]:
        """Bấm menu, tab, nút hoặc liên kết trên màn hình ứng dụng Web theo nội dung chữ hiển thị."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        clean_text = str(text or "").strip()
        if not clean_text:
            return {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="EMPTY_TEXT"
                ),
                "ok": False,
                "error": "Tham số text không được để trống.",
            }
        taint_pre = self._check_tainted_write(aid, clean_text)
        if taint_pre is not None:
            self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
            self._emit_web_event(
                aid,
                "BLOCKED_TAINTED_WRITE",
                f"Chặn click chữ nhiễm nguồn UNTRUSTED: '{clean_text[:60]}'",
                url=self._last_urls.get(aid, ""),
                ok=False,
                extra=taint_pre,
            )
            return taint_pre
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            matched_label = await page.evaluate(_CLICK_BY_TEXT_JS, clean_text)
            if not matched_label:
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "click_web_text",
                    f"Không tìm thấy mục '{clean_text}' trên màn hình -> {snap.get('url', '')}",
                    url=str(snap.get("url") or page.url or ""),
                    ok=False,
                    extra={"error": "TEXT_NOT_FOUND", "target_text": clean_text},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg=f"TEXT_NOT_FOUND:{clean_text[:40]}"
                    ),
                    "ok": False,
                    "code": "TEXT_NOT_FOUND",
                    "error": f"Không tìm thấy mục nào khớp '{clean_text}' trên màn hình hiện tại.",
                    "snapshot": snap,
                }

            label_text = _norm_vi(str(matched_label))
            blocked = self._check_click_guardrail(aid, page, label_text)
            if blocked is not None:
                return blocked
            taint_blocked = self._check_tainted_write(aid, label_text)
            if taint_blocked is not None:
                self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                self._emit_web_event(
                    aid,
                    "BLOCKED_TAINTED_WRITE",
                    f"Chặn thao tác nghi nhiễm prompt injection trên nút '{label_text[:60]}'",
                    url=str(page.url or ""),
                    ok=False,
                    extra=taint_blocked,
                )
                return taint_blocked

            loc = page.locator('[data-as-click-target="1"]').first
            if await loc.count() == 0:
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "click_web_text",
                    f"Phần tử khớp '{clean_text}' vừa biến mất khỏi DOM",
                    url=str(snap.get("url") or page.url or ""),
                    ok=False,
                    extra={"error": "ELEMENT_DETACHED", "target_text": clean_text},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg="ELEMENT_DETACHED"
                    ),
                    "ok": False,
                    "code": "ELEMENT_DETACHED",
                    "error": f"Phần tử khớp '{clean_text}' vừa biến mất khỏi DOM.",
                    "snapshot": snap,
                }
            try:
                await loc.scroll_into_view_if_needed()
            except Exception:
                pass
            await loc.click()
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=4500, initial_settle_ms=260, require_stable_polls=2
            )
            await self._dismiss_hover_overlays(page)
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                "click_text",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "click_web_text",
                f"Bấm mục '{clean_text}' ('{label_text[:50]}') -> {snap.get('url', '')}",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                    "wait_elapsed_ms": readiness["elapsed_ms"],
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "clicked_text": clean_text,
                "label": label_text,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def fill_web_input(self, agent_id: int, ref_id: str, value: str) -> dict[str, Any]:
        """Điền nội dung vào ô nhập liệu theo mã ref_id trên màn hình ứng dụng Web."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        taint_blocked = self._check_tainted_write(aid, str(value or ""))
        if taint_blocked is not None:
            self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
            self._emit_web_event(
                aid,
                "BLOCKED_TAINTED_WRITE",
                f"Chặn fill_web_input nhiễm nội dung UNTRUSTED ({taint_blocked.get('connector_key')})",
                url=self._last_urls.get(aid, ""),
                ok=False,
                extra=taint_blocked,
            )
            return taint_blocked
        clean_ref = ref_id.strip().lstrip("[").rstrip("]")
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                await self._extract_snapshot(page)
                loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "fill_web_input",
                    f"Không tìm thấy ô nhập [{clean_ref}]",
                    url=str(snap.get("url") or page.url or ""),
                    ok=False,
                    extra={"error": "ELEMENT_NOT_FOUND", "ref_id": clean_ref},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg=f"ELEMENT_NOT_FOUND:{clean_ref}"
                    ),
                    "ok": False,
                    "code": "ELEMENT_NOT_FOUND",
                    "error": f"Không tìm thấy ô nhập '{clean_ref}'.",
                    "snapshot": snap,
                }

            input_type = (await loc.get_attribute("type") or "text").lower()
            if input_type == "password":
                snap = await self._extract_snapshot(page)
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg="PASSWORD_FIELD_PROTECTED"
                    ),
                    "ok": False,
                    "error": "Cấm nhập thủ công vào ô mật khẩu qua fill_web_input; hãy dùng công cụ đăng nhập của hệ thống.",
                }

            meta_hint = _norm_vi(
                (await loc.get_attribute("placeholder") or "")
                + " "
                + (await loc.get_attribute("name") or "")
                + " "
                + (await loc.get_attribute("aria-label") or "")
            )
            final_val = str(value)
            if (
                self._guardrail_mode == "SAFE_WRITE"
                and self._record_prefix
                and self._record_prefix not in final_val
                and len(final_val.strip()) >= 4
                and input_type not in {"email", "tel", "number", "date", "search"}
                and any(
                    k in meta_hint
                    for k in (
                        "tiêu đề",
                        "tên",
                        "mô tả",
                        "nội dung",
                        "ghi chú",
                        "title",
                        "subject",
                        "description",
                        "content",
                        "note",
                    )
                )
            ):
                final_val = f"{self._record_prefix} {final_val.strip()}"

            await loc.fill(final_val)
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=1500, initial_settle_ms=150, require_stable_polls=1
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                f"fill_{clean_ref}",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "fill_web_input",
                f"Điền [{clean_ref}]: {final_val[:80]}",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                    "wait_elapsed_ms": readiness["elapsed_ms"],
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "filled": clean_ref,
                "value_used": final_val,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def select_web_option(self, agent_id: int, ref_id: str, option_text: str) -> dict[str, Any]:
        """Chọn giá trị trong ô select/dropdown trên màn hình ứng dụng Web."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        taint_blocked = self._check_tainted_write(aid, str(option_text or ""))
        if taint_blocked is not None:
            self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
            self._emit_web_event(
                aid,
                "BLOCKED_TAINTED_WRITE",
                f"Chặn select_web_option nhiễm UNTRUSTED ({taint_blocked.get('connector_key')})",
                url=self._last_urls.get(aid, ""),
                ok=False,
                extra=taint_blocked,
            )
            return taint_blocked

        clean_ref = ref_id.strip().lstrip("[").rstrip("]")
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                await self._extract_snapshot(page)
                loc = page.locator(f'[data-as-ref="{clean_ref}"]').first
            if await loc.count() == 0:
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "select_web_option",
                    f"Không tìm thấy phần tử [{clean_ref}]",
                    url=str(snap.get("url") or page.url or ""),
                    ok=False,
                    extra={"error": "ELEMENT_NOT_FOUND", "ref_id": clean_ref},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg=f"ELEMENT_NOT_FOUND:{clean_ref}"
                    ),
                    "ok": False,
                    "code": "ELEMENT_NOT_FOUND",
                    "error": f"Không tìm thấy phần tử '{clean_ref}'.",
                    "snapshot": snap,
                }

            select_lbl = _norm_vi(
                (await loc.get_attribute("aria-label") or "")
                + " "
                + (await loc.get_attribute("name") or "")
                + " "
                + str(option_text or "")
            )
            blocked = self._check_click_guardrail(aid, page, select_lbl)
            if blocked is not None:
                return blocked

            tag = (await loc.evaluate("el => el.tagName.toLowerCase()") or "").strip()
            if tag == "select":
                await loc.select_option(label=option_text)
            else:
                await loc.click()
                await page.wait_for_timeout(300)
                opt = page.get_by_text(option_text, exact=False).first
                if await opt.count() > 0:
                    await opt.click()
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=1500, initial_settle_ms=150, require_stable_polls=1
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                f"select_{clean_ref}",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "select_web_option",
                f"Chọn [{clean_ref}] -> '{option_text}'",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                    "wait_elapsed_ms": readiness["elapsed_ms"],
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "selected": option_text,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def navigate_web_path(self, agent_id: int, path: str) -> dict[str, Any]:
        """Điều hướng trực tiếp tới một route/path thuộc tên miền ứng dụng Web đang cấu hình."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        vault = self._vault_accessor()
        creds = (vault.get("portal_credentials") or {}).get(str(aid)) or {}
        base_url = validate_external_url(str(creds.get("portal_url") or self._default_portal_url))
        target = (
            urljoin(base_url, "/" + path.lstrip("/"))
            if not path.startswith("http")
            else validate_external_url(path)
        )
        allowed_hosts = self._allowed_host_set(base_url)
        target_host = (urlparse(target).hostname or "").strip().lower()
        if allowed_hosts and target_host not in allowed_hosts:
            return {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="CROSS_DOMAIN_BLOCKED"
                ),
                "ok": False,
                "code": "CROSS_DOMAIN_BLOCKED",
                "error": f"CROSS_DOMAIN_BLOCKED: Chỉ được điều hướng trong tên miền hợp lệ của '{self._profile.app_name}'.",
            }
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            try:
                await page.goto(target, wait_until="domcontentloaded")
            except Exception as exc:
                self._emit_web_event(
                    aid,
                    "navigate_web_path",
                    f"Chuyển trang thất bại -> {target}",
                    url=target,
                    ok=False,
                    extra={"error": str(exc)[:200]},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        {"url": str(page.url or target), "title": ""},
                        app_name=self._profile.app_name,
                        error_msg=f"NAVIGATION_FAILED:{str(exc)[:60]}",
                    ),
                    "ok": False,
                    "code": "NAVIGATION_FAILED",
                    "error": f"NAVIGATION_FAILED: {exc}",
                }
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=7000, initial_settle_ms=260, require_stable_polls=2
            )
            await self._dismiss_hover_overlays(page)
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                "navigate",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or target),
            )
            self._emit_web_event(
                aid,
                "navigate_web_path",
                f"Chuyển trang -> {snap.get('url', target)}",
                url=str(snap.get("url") or target),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                    "wait_elapsed_ms": readiness["elapsed_ms"],
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "url": snap.get("url"),
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def press_web_key(self, agent_id: int, key: str) -> dict[str, Any]:
        """Gửi phím bàn phím lên trang Web hiện tại (vd: Escape để đóng popup/tìm nhanh, Tab, Enter)."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        clean_key = str(key or "").strip()
        if not clean_key or len(clean_key) > 40 or any(c in clean_key for c in ("\r", "\n", "\x00")):
            return {
                "screen_digest": _build_screen_digest(
                    None, app_name=self._profile.app_name, error_msg="INVALID_KEY"
                ),
                "ok": False,
                "error": "INVALID_KEY: Tham số phím không hợp lệ.",
            }
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            if self._guardrail_mode == "READ_ONLY" and clean_key not in _SAFE_READONLY_KEYS:
                self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                self._emit_web_event(
                    aid,
                    "guardrail_block",
                    f"READ_ONLY chặn phím '{clean_key}'",
                    url=str(page.url or ""),
                    ok=False,
                )
                snap = await self._extract_snapshot(page)
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg=f"GUARDRAIL_KEY:{clean_key}"
                    ),
                    "ok": False,
                    "code": "GUARDRAIL_BLOCKED",
                    "error": f"GUARDRAIL_BLOCKED (READ_ONLY): Phím '{clean_key}' bị chặn; chỉ cho phép phím điều hướng/thoát (Escape, Tab, Arrow*...).",
                    "snapshot": snap,
                }

            if clean_key in {"Enter", "Space", " "} and self._guardrail_mode == "SAFE_WRITE":
                active_info = await page.evaluate(
                    """() => {
                      const el = document.activeElement;
                      if (!el) return '';
                      return [
                        el.tagName || '',
                        el.getAttribute('type') || '',
                        el.getAttribute('aria-label') || '',
                        el.innerText || el.textContent || ''
                      ].join(' ').trim().slice(0, 120);
                    }"""
                )
                blocked = self._check_click_guardrail(aid, page, str(active_info or ""))
                if blocked is not None:
                    return blocked
                taint_blocked = self._check_tainted_write(aid, str(active_info or ""))
                if taint_blocked is not None:
                    self._blocked_count[aid] = self._blocked_count.get(aid, 0) + 1
                    return taint_blocked

            prev_ov = bool(((await self._extract_snapshot(page)).get("active_overlay") or {}).get("detected"))
            await page.keyboard.press(clean_key)
            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=2500, initial_settle_ms=180, require_stable_polls=1
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            now_ov = bool((snap.get("active_overlay") or {}).get("detected"))
            changed = prev_ov != now_ov
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                f"key_{clean_key}",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "press_web_key",
                f"Nhấn phím '{clean_key}' -> {snap.get('url', '')}",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                extra={
                    "key": clean_key,
                    "changed": changed,
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "key": clean_key,
                "changed": changed,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def dismiss_web_overlay(self, agent_id: int) -> dict[str, Any]:
        """Đóng hộp tìm nhanh, modal hoặc popup lớp phủ đang che màn hình Web hiện tại."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            pre_snap = await self._extract_snapshot(page)
            had_overlay = bool((pre_snap.get("active_overlay") or {}).get("detected"))
            close_refs = list((pre_snap.get("active_overlay") or {}).get("close_ref_ids") or [])
            dismissed_via = "Escape"

            clicked = False
            for cref in close_refs:
                try:
                    loc = page.locator(f'[data-as-ref="{cref}"]').first
                    if await loc.count() > 0 and await loc.is_visible():
                        await loc.click()
                        dismissed_via = f"close_ref:{cref}"
                        clicked = True
                        break
                except Exception:
                    continue

            if not clicked:
                sel_list = [
                    *(self._profile.overlay_dismiss_selectors or []),
                    "[role='dialog'] button[aria-label='Close']:visible",
                    ".ant-modal-close:visible",
                    ".ant-drawer-close:visible",
                ]
                btn = await self._find_first_visible_locator(page, sel_list)
                if btn is not None:
                    try:
                        await btn.click()
                        dismissed_via = "selector"
                        clicked = True
                    except Exception:
                        clicked = False

            if not clicked:
                await page.keyboard.press("Escape")
                dismissed_via = "Escape"

            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=2500, initial_settle_ms=200, require_stable_polls=1
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            still_overlay = bool((snap.get("active_overlay") or {}).get("detected"))
            changed = (had_overlay and not still_overlay) or clicked
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                "dismiss_overlay",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or ""),
            )
            self._emit_web_event(
                aid,
                "dismiss_web_overlay",
                f"Đóng lớp phủ ({dismissed_via}) -> still_overlay={still_overlay}",
                url=str(snap.get("url") or ""),
                screenshot_file=shot,
                ok=not still_overlay,
                extra={
                    "dismissed_via": dismissed_via,
                    "changed": changed,
                    "still_overlay": still_overlay,
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                },
            )
            hint = (
                "Lớp phủ vẫn đang hiển thị — KHÔNG bấm lặp vô hạn; hãy gọi navigate_web_path hoặc go_back_web hoặc hỏi kênh hỗ trợ."
                if still_overlay
                else "Đã đóng lớp phủ thành công."
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": not still_overlay,
                "changed": changed,
                "still_overlay": still_overlay,
                "dismissed_via": dismissed_via,
                "hint": hint,
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    @tool(readonly=False)
    async def go_back_web(self, agent_id: int) -> dict[str, Any]:
        """Quay lại trang trước đó trong lịch sử trình duyệt (chặn about:blank và tên miền ngoài)."""
        aid = effective_caller_agent_id(agent_id)
        ok, err = self._assert_allowed(aid)
        if not ok:
            return err
        async with self._agent_lock(aid), self._browser_slots:
            page = await self._get_page(aid)
            prev_url = str(page.url or "")
            allowed = self._allowed_host_set(prev_url)
            try:
                resp = await page.go_back(wait_until="domcontentloaded")
            except Exception:
                resp = None

            new_url = str(page.url or "")
            new_host = (urlparse(new_url).hostname or "").strip().lower()
            valid_back = (
                resp is not None
                and bool(new_url)
                and new_url != "about:blank"
                and (not allowed or new_host in allowed)
            )
            if not valid_back:
                if prev_url and prev_url != "about:blank" and page.url != prev_url:
                    try:
                        await page.goto(prev_url, wait_until="domcontentloaded")
                    except Exception:
                        pass
                snap = await self._extract_snapshot(page)
                self._emit_web_event(
                    aid,
                    "go_back_web",
                    "Không thể quay lại (chạm đầu lịch sử hoặc bị chặn cross-domain)",
                    url=str(snap.get("url") or prev_url),
                    ok=False,
                    extra={"code": "NO_HISTORY_OR_BLOCKED"},
                )
                return {
                    "screen_digest": _build_screen_digest(
                        snap, app_name=self._profile.app_name, error_msg="NO_HISTORY_OR_BLOCKED"
                    ),
                    "ok": False,
                    "code": "NO_HISTORY_OR_BLOCKED",
                    "error": "Không có trang trước đó hợp lệ để quay lại; hãy dùng navigate_web_path hoặc click_web_text.",
                    "snapshot": snap,
                }

            readiness = await self._wait_until_page_ready(
                page, agent_id=aid, timeout_ms=4500, initial_settle_ms=200, require_stable_polls=1
            )
            self._actions_count[aid] = self._actions_count.get(aid, 0) + 1
            await self._save_context_state(aid, page)
            snap = await self._extract_snapshot(page)
            shot, shot_bytes = await self._capture_screenshot(
                aid,
                page,
                "go_back",
                capture_status=readiness["capture_status"],
                current_url=str(snap.get("url") or new_url),
            )
            self._emit_web_event(
                aid,
                "go_back_web",
                f"Quay lại trang trước -> {snap.get('url', new_url)}",
                url=str(snap.get("url") or new_url),
                screenshot_file=shot,
                extra={
                    "capture_status": readiness["capture_status"],
                    "screenshot_bytes": shot_bytes,
                },
            )
            return {
                "screen_digest": _build_screen_digest(snap, app_name=self._profile.app_name),
                "ok": True,
                "url": snap.get("url"),
                "screenshot": shot,
                "capture_status": readiness["capture_status"],
                "snapshot": snap,
            }

    async def step(self, tick: int, t: datetime):
        self.t = t
        self._step_counter += 1
        records = [
            {
                "agent_id": aid,
                "current_url": self._last_urls.get(aid, ""),
                "actions_count": self._actions_count.get(aid, 0),
                "blocked_actions_count": self._blocked_count.get(aid, 0),
            }
            for aid in sorted(self._allowed_ids)
        ]
        await self._write_agent_state_batch(self._step_counter, t, records)
        await self._write_env_state(
            self._step_counter,
            t,
            total_web_actions=sum(self._actions_count.values()),
            total_blocked_actions=sum(self._blocked_count.values()),
        )
