"""Deterministic Daily Routine Compiler for AgentSociety v3 (WI-B3).

Translates persona metadata, roles, free-text ``daily_routine`` hints, and real project
zones/checkpoints into a closed 24-hour slot schedule ``[0..1440)`` with explicit
``idle_skip`` sleep slots and deterministic seeded location diversity.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from typing import Any


def _seeded_pick(items: list[Any], *, agent_id: int, salt: str, seed: int) -> Any | None:
    if not items:
        return None
    raw = f"{seed}:{agent_id}:{salt}".encode("utf-8")
    idx = int.from_bytes(hashlib.blake2b(raw, digest_size=8).digest(), "big") % len(items)
    return items[idx]


def _pick_zone(
    zones: list[dict[str, Any]],
    preferred_types: tuple[str, ...],
    *,
    fallback: str,
    agent_id: int,
    salt: str,
    seed: int,
) -> str:
    matches = [
        str(z["zone_key"])
        for z in zones
        if str(z.get("zone_type") or "").upper() in preferred_types and z.get("zone_key")
    ]
    picked = _seeded_pick(matches, agent_id=agent_id, salt=salt, seed=seed)
    return str(picked or fallback)


def _pick_checkpoint(
    checkpoints: list[dict[str, Any]],
    *,
    categories: tuple[str, ...] = (),
    zone_key: str | None = None,
    agent_id: int,
    salt: str,
    seed: int,
) -> dict[str, Any] | None:
    pool = [c for c in checkpoints if c.get("checkpoint_key")]
    if categories:
        cat_pool = [c for c in pool if str(c.get("category") or "").lower() in categories]
        if cat_pool:
            pool = cat_pool
    if zone_key:
        zone_pool = [c for c in pool if str(c.get("zone_key") or "") == zone_key]
        if zone_pool:
            pool = zone_pool
    return _seeded_pick(pool, agent_id=agent_id, salt=salt, seed=seed)


def _parse_wake_sleep_minutes(routine_text: str) -> tuple[int, int]:
    """Extract wake/sleep hour hints from free-text daily_routine if provided; else (360, 1350)."""
    text = (routine_text or "").lower()
    wake_m = 6 * 60
    sleep_m = 22 * 60 + 30
    early_match = re.search(r"(?:dậy|wake|thức|tập)\s*(?:lúc|at)?\s*(\d{1,2})[:h](\d{0,2})", text)
    if early_match:
        hh = min(10, max(4, int(early_match.group(1))))
        mm = int(early_match.group(2) or 0) % 60
        wake_m = hh * 60 + mm
    night_match = re.search(r"(?:ngủ|sleep|nghỉ)\s*(?:lúc|at)?\s*(\d{1,2})[:h](\d{0,2})", text)
    if night_match:
        hh = int(night_match.group(1))
        mm = int(night_match.group(2) or 0) % 60
        if 19 <= hh <= 23:
            sleep_m = hh * 60 + mm
    return wake_m, sleep_m


def compile_persona_daily_routine(
    persona: dict[str, Any],
    zones: list[dict[str, Any]],
    checkpoints: list[dict[str, Any]],
    *,
    seed: int = 0,
    zone_peer_rank: int | None = None,
    zone_peer_count: int | None = None,
) -> list[dict[str, Any]]:
    """Compile a closed 24-hour routine (0..1440 min) grounded in actual project zones/checkpoints."""
    aid = int(persona.get("agent_id", persona.get("id", 1)) or 1)
    home_zone = str(persona.get("home_zone") or (zones[0]["zone_key"] if zones else "LOBBY_MAIN"))
    group_type = str(persona.get("group_type") or "RESIDENT").upper()
    activation_mode = str(persona.get("activation_mode") or "always_active").strip().lower()
    role_code = str(persona.get("role_code") or "").upper()
    routine_text = str(persona.get("daily_routine") or persona.get("trait_daily_routine") or "")

    # Standby emergency reserve units stay off-map until mobilized; never assign morning walk routines (FND-R3-01)
    if group_type == "EMERGENCY_STANDBY" or activation_mode == "standby_reserve":
        return []

    wake_m, sleep_m = _parse_wake_sleep_minutes(routine_text)
    is_security = ("SEC" in role_code or "AN_NINH" in role_code)
    is_tech = ("ENG" in role_code or "TECH" in role_code or "KY_THUAT" in role_code)
    is_bql = group_type == "BQL"

    home_cp = _pick_checkpoint(checkpoints, zone_key=home_zone, agent_id=aid, salt="home_cp", seed=seed)
    amenity_cp = _pick_checkpoint(
        checkpoints,
        categories=("amenity", "general"),
        agent_id=aid,
        salt="amenity_cp",
        seed=seed,
    )
    service_cp = _pick_checkpoint(
        checkpoints,
        categories=("service", "general"),
        agent_id=aid,
        salt="service_cp",
        seed=seed,
    )
    patrol_cp_1 = _pick_checkpoint(
        checkpoints,
        categories=("security", "facility", "general"),
        agent_id=aid,
        salt="patrol_1",
        seed=seed,
    )
    patrol_cp_2 = _pick_checkpoint(
        checkpoints,
        categories=("facility", "amenity", "security"),
        agent_id=aid + 17,
        salt="patrol_2",
        seed=seed,
    )

    lobby_zone = _pick_zone(zones, ("LOBBY", "OFFICE", "COMMERCIAL"), fallback=home_zone, agent_id=aid, salt="lobby", seed=seed)
    amenity_zone = str((amenity_cp or {}).get("zone_key") or _pick_zone(zones, ("COMMERCIAL", "UTILITY", "LOBBY", "TOWER"), fallback=home_zone, agent_id=aid, salt="amen_z", seed=seed))
    work_zone = str((service_cp or {}).get("zone_key") or home_zone)

    if is_security:
        p1_z = str((patrol_cp_1 or {}).get("zone_key") or home_zone)
        p2_z = str((patrol_cp_2 or {}).get("zone_key") or lobby_zone)
        slots = [
            {"start_min": 0, "end_min": 360, "activity": "night_patrol", "target_zone": p1_z, "target_checkpoint": (patrol_cp_1 or {}).get("checkpoint_key"), "purpose": "patrol", "idle_skip": False},
            {"start_min": 360, "end_min": 540, "activity": "morning_gate_duty", "target_zone": p2_z, "target_checkpoint": (patrol_cp_2 or {}).get("checkpoint_key"), "purpose": "patrol", "idle_skip": False},
            {"start_min": 540, "end_min": 720, "activity": "day_patrol_shift", "target_zone": lobby_zone, "target_checkpoint": (service_cp or {}).get("checkpoint_key"), "purpose": "patrol", "idle_skip": False},
            {"start_min": 720, "end_min": 840, "activity": "shift_rest", "target_zone": home_zone, "target_checkpoint": (home_cp or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
            {"start_min": 840, "end_min": 1080, "activity": "afternoon_patrol", "target_zone": p2_z, "target_checkpoint": (patrol_cp_2 or {}).get("checkpoint_key"), "purpose": "patrol", "idle_skip": False},
            {"start_min": 1080, "end_min": 1350, "activity": "evening_security_check", "target_zone": p1_z, "target_checkpoint": (patrol_cp_1 or {}).get("checkpoint_key"), "purpose": "patrol", "idle_skip": False},
            {"start_min": 1350, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": (home_cp or {}).get("checkpoint_key"), "purpose": "routine", "idle_skip": True},
        ]
    elif is_bql:
        inspect_cp = patrol_cp_1 if is_tech else service_cp
        inspect_z = str((inspect_cp or {}).get("zone_key") or work_zone)
        slots = [
            {"start_min": 0, "end_min": wake_m, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": (home_cp or {}).get("checkpoint_key"), "purpose": "routine", "idle_skip": True},
            {"start_min": wake_m, "end_min": 480, "activity": "morning_commute_prep", "target_zone": home_zone, "target_checkpoint": (home_cp or {}).get("checkpoint_key"), "purpose": "work", "idle_skip": False},
            {"start_min": 480, "end_min": 690, "activity": "field_inspection" if is_tech else "morning_operations", "target_zone": inspect_z, "target_checkpoint": (inspect_cp or {}).get("checkpoint_key"), "purpose": "work", "idle_skip": False},
            {"start_min": 690, "end_min": 810, "activity": "lunch_break", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
            {"start_min": 810, "end_min": 1050, "activity": "afternoon_operations", "target_zone": home_zone, "target_checkpoint": (home_cp or {}).get("checkpoint_key"), "purpose": "work", "idle_skip": False},
            {"start_min": 1050, "end_min": 1200, "activity": "evening_handoff_walk", "target_zone": lobby_zone, "target_checkpoint": (patrol_cp_2 or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
            {"start_min": 1200, "end_min": sleep_m, "activity": "evening_rest", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
            {"start_min": sleep_m, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
        ]
    else:
        parking_zone = _pick_zone(zones, ("PARKING", "LOBBY", "COMMERCIAL"), fallback=lobby_zone, agent_id=aid, salt="errand_z", seed=seed)
        errand_cp = _pick_checkpoint(checkpoints, categories=("service", "general"), agent_id=aid + 7, salt="errand_cp", seed=seed)
        errand_z = str((errand_cp or {}).get("zone_key") or parking_zone)

        # Zone-Stratified Deterministic Archetype (FND-R3-07, INV-H03, Zero-Hardcode):
        # Guarantees >= 50-70% of residents per residential zone stay inside home_zone during 07:45-09:15 on every seed.
        if zone_peer_rank is not None and zone_peer_count is not None and int(zone_peer_count) > 0:
            n_peers = int(zone_peer_count)
            z_raw = f"{seed}:zone_archetype:{home_zone}".encode("utf-8")
            rot = int.from_bytes(hashlib.blake2b(z_raw, digest_size=8).digest(), "big") % n_peers
            pos = (int(zone_peer_rank) + rot) % n_peers
            # Deterministic stratified order: in_home_morning, early_walk_return_home, late_commuter, morning_out_errand
            # Ensures for N >= 2 at least ceil(0.6 * N) residents are present in home_zone during 08:00-09:00.
            frac = pos / float(n_peers)
            if pos == 0 or frac < 0.36:
                archetype = "in_home_morning"
            elif pos == 1 or frac < 0.62:
                archetype = "early_walk_return_home"
            elif frac < 0.82:
                archetype = "late_commuter"
            else:
                archetype = "morning_out_errand"
        else:
            raw_arch = f"{seed}:{aid}:resident_archetype:{home_zone}".encode("utf-8")
            bucket = int.from_bytes(hashlib.blake2b(raw_arch, digest_size=8).digest(), "big") % 100
            if bucket < 35:
                archetype = "in_home_morning"
            elif bucket < 60:
                archetype = "early_walk_return_home"
            elif bucket < 80:
                archetype = "late_commuter"
            else:
                archetype = "morning_out_errand"

        if archetype == "in_home_morning":
            slots = [
                {"start_min": 0, "end_min": wake_m, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
                {"start_min": wake_m, "end_min": 630, "activity": "home_morning_routine", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 630, "end_min": 720, "activity": "late_morning_errand", "target_zone": errand_z, "target_checkpoint": (errand_cp or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
                {"start_min": 720, "end_min": 870, "activity": "noon_home_rest", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 870, "end_min": 1050, "activity": "afternoon_visit_or_service", "target_zone": lobby_zone, "target_checkpoint": (service_cp or {}).get("checkpoint_key"), "purpose": "visit", "idle_skip": False},
                {"start_min": 1050, "end_min": 1230, "activity": "evening_recreation", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": 1230, "end_min": sleep_m, "activity": "home_evening", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": sleep_m, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
            ]
        elif archetype == "early_walk_return_home":
            walk_end = max(wake_m + 30, 450)
            slots = [
                {"start_min": 0, "end_min": wake_m, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
                {"start_min": wake_m, "end_min": walk_end, "activity": "early_morning_exercise", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": walk_end, "end_min": 585, "activity": "home_breakfast_and_wfh", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 585, "end_min": 720, "activity": "morning_errand", "target_zone": errand_z, "target_checkpoint": (errand_cp or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
                {"start_min": 720, "end_min": 840, "activity": "noon_home_rest", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 840, "end_min": 1050, "activity": "afternoon_visit_or_service", "target_zone": lobby_zone, "target_checkpoint": (service_cp or {}).get("checkpoint_key"), "purpose": "visit", "idle_skip": False},
                {"start_min": 1050, "end_min": 1230, "activity": "evening_recreation", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": 1230, "end_min": sleep_m, "activity": "home_evening", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": sleep_m, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
            ]
        elif archetype == "late_commuter":
            slots = [
                {"start_min": 0, "end_min": wake_m, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
                {"start_min": wake_m, "end_min": 505, "activity": "morning_prep_at_home", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 505, "end_min": 720, "activity": "morning_commute_errand", "target_zone": errand_z, "target_checkpoint": (errand_cp or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
                {"start_min": 720, "end_min": 840, "activity": "noon_home_rest", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 840, "end_min": 1050, "activity": "afternoon_visit_or_service", "target_zone": lobby_zone, "target_checkpoint": (service_cp or {}).get("checkpoint_key"), "purpose": "visit", "idle_skip": False},
                {"start_min": 1050, "end_min": 1230, "activity": "evening_recreation", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": 1230, "end_min": sleep_m, "activity": "home_evening", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": sleep_m, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
            ]
        else:
            slots = [
                {"start_min": 0, "end_min": wake_m, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
                {"start_min": wake_m, "end_min": 510, "activity": "morning_exercise_walk", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": 510, "end_min": 720, "activity": "morning_errand", "target_zone": errand_z, "target_checkpoint": (errand_cp or {}).get("checkpoint_key"), "purpose": "errand", "idle_skip": False},
                {"start_min": 720, "end_min": 840, "activity": "noon_home_rest", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": 840, "end_min": 1050, "activity": "afternoon_visit_or_service", "target_zone": lobby_zone, "target_checkpoint": (service_cp or {}).get("checkpoint_key"), "purpose": "visit", "idle_skip": False},
                {"start_min": 1050, "end_min": 1230, "activity": "evening_recreation", "target_zone": amenity_zone, "target_checkpoint": (amenity_cp or {}).get("checkpoint_key"), "purpose": "leisure", "idle_skip": False},
                {"start_min": 1230, "end_min": sleep_m, "activity": "home_evening", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": False},
                {"start_min": sleep_m, "end_min": 1440, "activity": "sleep", "target_zone": home_zone, "target_checkpoint": None, "purpose": "routine", "idle_skip": True},
            ]

    # Ensure strictly monotonic contiguous [0..1440) slots
    normalized: list[dict[str, Any]] = []
    for sl in slots:
        s_m = max(0, min(1440, int(sl["start_min"])))
        e_m = max(0, min(1440, int(sl["end_min"])))
        if e_m > s_m:
            normalized.append({**sl, "start_min": s_m, "end_min": e_m})
    return normalized


def resolve_active_routine_slot(
    routine: list[dict[str, Any]] | None,
    sim_dt: datetime | None,
) -> dict[str, Any] | None:
    """Return the active daily routine slot for ``sim_dt`` (or None if empty)."""
    if not routine or not isinstance(sim_dt, datetime):
        return None
    cur_min = sim_dt.hour * 60 + sim_dt.minute
    for sl in routine:
        if int(sl.get("start_min", -1)) <= cur_min < int(sl.get("end_min", -1)):
            return sl
    return routine[-1] if routine else None


def evaluate_soft_routine_disruption(
    active_slot: dict[str, Any] | None,
    human_state: dict[str, Any] | None = None,
    *,
    stress_threshold: float = 0.72,
    fatigue_threshold: float = 0.75,
    active_concerns: list[str] | None = None,
    external_event: dict[str, Any] | None = None,
    seed: int = 0,
    agent_id: int = 0,
) -> dict[str, Any]:
    """Đánh giá phá vỡ lịch trình mềm dựa trên thể trạng, mối bận tâm L2 và sự cố ngoài ý muốn.

    Không đụng đoạn ngủ tĩnh ``idle_skip`` trừ khi có sự cố khẩn cấp bên ngoài;
    mọi quyết định ngẫu nhiên đều xác định theo ``seed`` + ``agent_id`` (INV-H03).
    """
    hs = human_state if isinstance(human_state, dict) else {}
    stress = float(hs.get("stress") or 0.0)
    fatigue = float(hs.get("fatigue") or 0.0)
    hunger = float(hs.get("hunger") or 0.0)
    life_state = str(hs.get("life_state") or "ACTIVE").upper()

    is_idle = bool(active_slot and active_slot.get("idle_skip"))
    slot_activity = str((active_slot or {}).get("activity") or "routine")

    # Sự cố khẩn cấp bên ngoài có thể làm gián đoạn cả lúc nghỉ
    if isinstance(external_event, dict) and external_event.get("urgent"):
        title = str(external_event.get("title") or "sự vụ khẩn cấp")
        return {
            "disrupted": True,
            "trigger": "external_urgent_event",
            "original_activity": slot_activity,
            "suggested_activity": "handle_urgent_issue",
            "reason_vi": f"Tạm gác lịch '{slot_activity}' để ưu tiên xử lý {title}.",
        }

    if is_idle:
        return {
            "disrupted": False,
            "trigger": "none",
            "original_activity": slot_activity,
            "suggested_activity": slot_activity,
            "reason_vi": "",
        }

    if life_state != "ACTIVE" or fatigue >= fatigue_threshold:
        return {
            "disrupted": True,
            "trigger": "high_fatigue",
            "original_activity": slot_activity,
            "suggested_activity": "short_rest_and_light_check",
            "reason_vi": (
                f"Mức mệt mỏi đang cao ({fatigue:.2f} >= {fatigue_threshold:.2f}), "
                f"nhân vật chủ động giảm nhịp lịch '{slot_activity}' để nghỉ ngắn và tránh sai sót."
            ),
        }

    if stress >= stress_threshold:
        return {
            "disrupted": True,
            "trigger": "high_stress",
            "original_activity": slot_activity,
            "suggested_activity": "cautious_triage_or_seek_support",
            "reason_vi": (
                f"Áp lực căng thẳng cao ({stress:.2f} >= {stress_threshold:.2f}), "
                f"nhân vật tạm chững lại khỏi lịch '{slot_activity}', ưu tiên kiểm tra kỹ hoặc hỏi hỗ trợ."
            ),
        }

    if hunger >= 0.85:
        return {
            "disrupted": True,
            "trigger": "high_hunger",
            "original_activity": slot_activity,
            "suggested_activity": "meal_break",
            "reason_vi": (
                f"Mức đói cao ({hunger:.2f}), nhân vật tạm rời lịch '{slot_activity}' để ăn uống trước."
            ),
        }

    concerns = [str(c).strip() for c in (active_concerns or []) if str(c).strip()]
    if concerns:
        raw = f"{seed}:{agent_id}:{slot_activity}:{concerns[0]}".encode("utf-8")
        roll = (int.from_bytes(hashlib.blake2b(raw, digest_size=4).digest(), "big") % 100) / 100.0
        if roll < 0.35:
            return {
                "disrupted": True,
                "trigger": "l2_active_concern",
                "original_activity": slot_activity,
                "suggested_activity": "address_l2_concern",
                "reason_vi": (
                    f"Đang bận tâm '{concerns[0][:100]}', nhân vật linh hoạt điều chỉnh lịch '{slot_activity}'."
                ),
            }

    return {
        "disrupted": False,
        "trigger": "none",
        "original_activity": slot_activity,
        "suggested_activity": slot_activity,
        "reason_vi": "",
    }
