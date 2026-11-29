"""Deterministic Big Five, Capability & Channel Profile Schema + Seeded Sampler (WI-C1)."""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any, Literal

BIG_FIVE_KEYS: tuple[str, ...] = (
    "openness",
    "conscientiousness",
    "extraversion",
    "agreeableness",
    "neuroticism",
)

CAPABILITY_KEYS: tuple[str, ...] = (
    "digital_literacy",
    "reading_literacy",
    "language_proficiency",
    "trust_in_bql",
    "risk_perception",
)

INFO_CHANNEL_OPTIONS: tuple[str, ...] = (
    "loa_phuong",
    "bang_tin",
    "nhom_chat_toa",
    "app_cu_dan",
    "bao_chi",
    "truyen_mieng",
)

CALIBRATION_LABEL_UNVERIFIED = "UNVERIFIED_EXPLORATORY"
ProvenanceKind = Literal["MANUAL", "SAMPLED"]


def _clamp01(value: Any, default: float = 0.5) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = default
    if num != num:  # NaN guard
        num = default
    return round(max(0.0, min(1.0, num)), 3)


def _derive_seed_int(*parts: Any) -> int:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    digest = hashlib.sha256(raw).digest()
    return int.from_bytes(digest[:8], "big", signed=False)


def parse_persona_psych(raw: str | dict[str, Any] | None) -> dict[str, Any] | None:
    """Parse ``persona_psych_json`` safely; returns None when absent or invalid."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, dict):
        return raw if raw else None
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return None
        try:
            parsed = json.loads(stripped)
            return parsed if isinstance(parsed, dict) and parsed else None
        except (ValueError, TypeError):
            return None
    return None


def normalize_persona_psych(
    raw: str | dict[str, Any] | None,
    *,
    default_provenance: ProvenanceKind = "MANUAL",
) -> dict[str, Any]:
    """Normalize arbitrary psych payload to clamped deterministic schema."""
    parsed = parse_persona_psych(raw) or {}
    raw_bf = parsed.get("big_five") if isinstance(parsed.get("big_five"), dict) else {}
    raw_cap = (
        parsed.get("capabilities")
        if isinstance(parsed.get("capabilities"), dict)
        else {}
    )
    raw_prov = (
        parsed.get("provenance") if isinstance(parsed.get("provenance"), dict) else {}
    )

    big_five = {k: _clamp01(raw_bf.get(k), 0.5) for k in BIG_FIVE_KEYS}
    capabilities = {k: _clamp01(raw_cap.get(k), 0.55) for k in CAPABILITY_KEYS}

    raw_channels = parsed.get("info_channels")
    info_channels: list[str] = []
    if isinstance(raw_channels, list):
        for ch in raw_channels:
            ch_s = str(ch or "").strip()
            if ch_s in INFO_CHANNEL_OPTIONS and ch_s not in info_channels:
                info_channels.append(ch_s)
    if not info_channels:
        info_channels = ["nhom_chat_toa", "bang_tin"]

    provenance: dict[str, ProvenanceKind] = {}
    for k in BIG_FIVE_KEYS:
        pk = f"big_five.{k}"
        pv = str(raw_prov.get(pk) or "").upper()
        provenance[pk] = "SAMPLED" if pv == "SAMPLED" else ("MANUAL" if pv == "MANUAL" else default_provenance)
    for k in CAPABILITY_KEYS:
        pk = f"capabilities.{k}"
        pv = str(raw_prov.get(pk) or "").upper()
        provenance[pk] = "SAMPLED" if pv == "SAMPLED" else ("MANUAL" if pv == "MANUAL" else default_provenance)
    ch_pv = str(raw_prov.get("info_channels") or "").upper()
    provenance["info_channels"] = (
        "SAMPLED" if ch_pv == "SAMPLED" else ("MANUAL" if ch_pv == "MANUAL" else default_provenance)
    )

    seed_val = parsed.get("sample_seed")
    try:
        sample_seed = int(seed_val) if seed_val is not None else None
    except (TypeError, ValueError):
        sample_seed = None

    return {
        "schema_version": 1,
        "big_five": big_five,
        "capabilities": capabilities,
        "info_channels": info_channels,
        "provenance": provenance,
        "sample_seed": sample_seed,
        "calibration_label": CALIBRATION_LABEL_UNVERIFIED,
    }


def _prior_means(persona_meta: dict[str, Any]) -> tuple[dict[str, float], dict[str, float]]:
    """Compute gentle demographic/role priors without hardcoding scenario branches."""
    age_raw = persona_meta.get("age")
    try:
        age = int(age_raw) if age_raw is not None else 35
    except (TypeError, ValueError):
        age = 35
    group_type = str(persona_meta.get("group_type") or "RESIDENT").upper()
    role_code = str(persona_meta.get("role_code") or "").upper()

    is_elderly = age >= 60
    is_young = age <= 30
    is_bql = group_type == "BQL"

    bf_means = {
        "openness": 0.45 if is_elderly else (0.62 if is_young else 0.55),
        "conscientiousness": 0.65 if is_bql else 0.55,
        "extraversion": 0.58 if ("RECEPT" in role_code or is_bql) else 0.52,
        "agreeableness": 0.60 if is_elderly else 0.55,
        "neuroticism": 0.48 if is_elderly else 0.45,
    }
    cap_means = {
        "digital_literacy": 0.35 if is_elderly else (0.82 if (is_young or is_bql) else 0.68),
        "reading_literacy": 0.68 if not is_elderly else 0.60,
        "language_proficiency": 0.72,
        "trust_in_bql": 0.70 if is_bql else (0.58 if is_elderly else 0.52),
        "risk_perception": 0.62 if is_elderly else 0.50,
    }
    return bf_means, cap_means


def _select_channels(
    rng: random.Random,
    *,
    capabilities: dict[str, float],
    group_type: str,
) -> list[str]:
    dig = float(capabilities.get("digital_literacy", 0.5))
    scored: list[tuple[float, str]] = []
    for ch in INFO_CHANNEL_OPTIONS:
        w = 0.4 + rng.random() * 0.4
        if ch in ("app_cu_dan", "nhom_chat_toa", "bao_chi"):
            w += dig * 0.6
        if ch in ("loa_phuong", "bang_tin", "truyen_mieng"):
            w += (1.0 - dig * 0.4) * 0.4
        if group_type.upper() == "BQL" and ch in ("app_cu_dan", "nhom_chat_toa"):
            w += 0.25
        scored.append((w, ch))
    scored.sort(key=lambda item: (-item[0], item[1]))
    count = 3 if dig >= 0.45 else 2
    if rng.random() > 0.65:
        count = min(4, count + 1)
    return [ch for _, ch in scored[:count]]


def sample_persona_psych(
    persona_meta: dict[str, Any],
    *,
    seed: int = 42,
    existing_psych: str | dict[str, Any] | None = None,
    overwrite_manual: bool = False,
) -> dict[str, Any]:
    """Deterministically sample Big Five + Capabilities + Info Channels with MANUAL lock."""
    aid = int(persona_meta.get("agent_id") or persona_meta.get("id") or 0)
    role_code = str(persona_meta.get("role_code") or "RESIDENT")
    group_type = str(persona_meta.get("group_type") or "RESIDENT")

    derived = _derive_seed_int(int(seed), aid, role_code)
    rng = random.Random(derived)

    existing_norm = (
        normalize_persona_psych(existing_psych, default_provenance="MANUAL")
        if parse_persona_psych(existing_psych) is not None
        else None
    )
    existing_prov = (existing_norm or {}).get("provenance") or {}

    bf_means, cap_means = _prior_means(persona_meta)

    big_five: dict[str, float] = {}
    provenance: dict[str, ProvenanceKind] = {}
    for k in BIG_FIVE_KEYS:
        pk = f"big_five.{k}"
        sampled_val = _clamp01(
            max(0.05, min(0.95, rng.gauss(bf_means[k], 0.22))), 0.5
        )
        if (
            not overwrite_manual
            and existing_norm is not None
            and existing_prov.get(pk) == "MANUAL"
        ):
            big_five[k] = float(existing_norm["big_five"][k])
            provenance[pk] = "MANUAL"
        else:
            big_five[k] = sampled_val
            provenance[pk] = "SAMPLED"

    capabilities: dict[str, float] = {}
    for k in CAPABILITY_KEYS:
        pk = f"capabilities.{k}"
        sampled_val = _clamp01(
            max(0.05, min(0.95, rng.gauss(cap_means[k], 0.18))), 0.55
        )
        if (
            not overwrite_manual
            and existing_norm is not None
            and existing_prov.get(pk) == "MANUAL"
        ):
            capabilities[k] = float(existing_norm["capabilities"][k])
            provenance[pk] = "MANUAL"
        else:
            capabilities[k] = sampled_val
            provenance[pk] = "SAMPLED"

    sampled_channels = _select_channels(
        rng, capabilities=capabilities, group_type=group_type
    )
    if (
        not overwrite_manual
        and existing_norm is not None
        and existing_prov.get("info_channels") == "MANUAL"
    ):
        info_channels = list(existing_norm["info_channels"])
        provenance["info_channels"] = "MANUAL"
    else:
        info_channels = sampled_channels
        provenance["info_channels"] = "SAMPLED"

    return {
        "schema_version": 1,
        "big_five": big_five,
        "capabilities": capabilities,
        "info_channels": info_channels,
        "provenance": provenance,
        "sample_seed": int(seed),
        "calibration_label": CALIBRATION_LABEL_UNVERIFIED,
    }


def compute_psych_population_hash(psych_records: list[dict[str, Any]]) -> str:
    canonical = json.dumps(psych_records, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def sample_project_personas_psych(
    personas_meta: list[dict[str, Any]],
    *,
    seed: int = 42,
    overwrite_manual: bool = False,
) -> tuple[list[dict[str, Any]], str]:
    """Sample psych configs across a list of personas and return ``(items, population_hash)``."""
    ordered = sorted(
        personas_meta,
        key=lambda item: int(item.get("agent_id") or item.get("id") or 0),
    )
    results: list[dict[str, Any]] = []
    for meta in ordered:
        psych = sample_persona_psych(
            meta,
            seed=seed,
            existing_psych=meta.get("existing_psych"),
            overwrite_manual=overwrite_manual,
        )
        results.append(
            {
                "agent_id": int(meta.get("agent_id") or meta.get("id") or 0),
                "persona_psych": psych,
            }
        )
    pop_hash = compute_psych_population_hash(results)
    return results, pop_hash


def derive_channel_weights(psych: dict[str, Any] | None) -> dict[str, Any]:
    """Compute exploratory channel receptivity weights from persona psych."""
    norm = normalize_persona_psych(psych, default_provenance="SAMPLED") if psych else None
    if norm is None:
        return {
            "weights": {ch: 0.5 for ch in INFO_CHANNEL_OPTIONS},
            "calibration_label": CALIBRATION_LABEL_UNVERIFIED,
        }
    cap = norm["capabilities"]
    preferred = set(norm["info_channels"])
    dig = float(cap["digital_literacy"])
    read_lit = float(cap["reading_literacy"])
    trust = float(cap["trust_in_bql"])

    weights: dict[str, float] = {}
    for ch in INFO_CHANNEL_OPTIONS:
        base = 0.65 if ch in preferred else 0.20
        if ch in ("app_cu_dan", "nhom_chat_toa"):
            base *= 0.5 + 0.6 * dig
        elif ch == "bang_tin":
            base *= 0.6 + 0.4 * read_lit
        if ch in ("bang_tin", "app_cu_dan"):
            base *= 0.6 + 0.4 * trust
        weights[ch] = round(min(1.0, max(0.05, base)), 3)

    return {
        "weights": weights,
        "calibration_label": CALIBRATION_LABEL_UNVERIFIED,
    }
