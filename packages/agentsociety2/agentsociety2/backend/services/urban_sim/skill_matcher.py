"""Data-driven Occupation, Demographic & Psychological Skill Matcher (WI-B6)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[3]
    / "contrib"
    / "env"
    / "urban_sim_skills"
    / "occupation_skill_catalog.json"
)


def load_skill_applies_catalog(
    catalog_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Load data-driven ``applies_to`` skill catalog from JSON configuration."""
    target = catalog_path or _DEFAULT_CATALOG_PATH
    if not target.is_file():
        return []
    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
        items = parsed.get("skills") if isinstance(parsed, dict) else parsed
        return [dict(item) for item in items if isinstance(item, dict)] if isinstance(items, list) else []
    except (OSError, ValueError, TypeError):
        return []


def match_persona_system_skills(
    persona_meta: dict[str, Any],
    traits: dict[str, Any] | None = None,
    psych: dict[str, Any] | None = None,
    *,
    catalog: list[dict[str, Any]] | None = None,
    disabled_skill_ids: list[str] | set[str] | None = None,
) -> list[str]:
    """Deterministically match system skills by role/occupation/age/Big Five without hardcoded branches."""
    entries = catalog if catalog is not None else load_skill_applies_catalog()
    disabled_set = {str(s).strip() for s in (disabled_skill_ids or []) if str(s).strip()}
    t = traits or {}

    group_type = str(persona_meta.get("group_type") or "RESIDENT").strip().upper()
    role_code = str(persona_meta.get("role_code") or "").strip().upper()
    sw_enabled = bool(persona_meta.get("software_access_enabled", False)) and group_type != "RESIDENT"

    occ_text = " ".join(
        str(x or "").strip().lower()
        for x in (
            t.get("occupation"),
            persona_meta.get("role_title"),
            persona_meta.get("department"),
        )
        if str(x or "").strip()
    )

    age_val: int | None = None
    raw_age = t.get("age", persona_meta.get("age"))
    try:
        if raw_age is not None and raw_age != "":
            age_val = int(raw_age)
    except (TypeError, ValueError):
        age_val = None

    openness_val: float | None = None
    if isinstance(psych, dict):
        bf = psych.get("big_five") if isinstance(psych.get("big_five"), dict) else {}
        if bf.get("openness") is not None:
            try:
                openness_val = float(bf["openness"])
            except (TypeError, ValueError):
                openness_val = None

    matched: list[str] = []
    for entry in entries:
        sid = str(entry.get("skill_id") or "").strip()
        if not sid or sid in disabled_set:
            continue
        if bool(entry.get("requires_software_access", False)) and not sw_enabled:
            continue
        rules = entry.get("applies_to")
        if not isinstance(rules, dict) or not rules:
            continue

        allowed_groups = [str(g).strip().upper() for g in (rules.get("group_types") or []) if str(g).strip()]
        if allowed_groups and group_type not in allowed_groups:
            continue

        min_age = rules.get("min_age")
        if min_age is not None:
            if age_val is None or age_val < int(min_age):
                continue

        max_age = rules.get("max_age")
        if max_age is not None:
            if age_val is None or age_val > int(max_age):
                continue

        min_open = rules.get("min_openness")
        if min_open is not None:
            if openness_val is None or openness_val < float(min_open):
                continue

        rule_roles = [str(r).strip().upper() for r in (rules.get("role_codes") or []) if str(r).strip()]
        rule_kws = [str(kw).strip().lower() for kw in (rules.get("occupation_keywords") or []) if str(kw).strip()]
        if rule_roles or rule_kws:
            role_match = bool(rule_roles and role_code in rule_roles)
            kw_match = bool(rule_kws and any(kw in occ_text for kw in rule_kws))
            if not (role_match or kw_match):
                continue

        if sid not in matched:
            matched.append(sid)

    return matched
