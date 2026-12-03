"""Deterministic Spatial Movement & Walkway Graph Engine for UrbanSim v3 (WI-B1).

Provides physical walkway graph routing (zones + checkpoints), mobility speed scaling
by age/health/fatigue, continuous polyline ETA/segments, intra-tick & multi-tick progression,
self-loop prevention, blocked-location rerouting / TRAPPED states, and purpose-mapped statuses.
"""

from __future__ import annotations

import heapq
import math
from datetime import datetime, timedelta
from typing import Any

from shapely.geometry import Polygon

PURPOSE_TO_STATUS: dict[str, str] = {
    "patrol": "patrolling",
    "patrolling": "patrolling",
    "work": "working",
    "working": "working",
    "leisure": "leisure",
    "errand": "errand",
    "visit": "visiting",
    "visiting": "visiting",
    "evacuate": "evacuating",
    "evacuating": "evacuating",
    "routine": "moving",
    "moving": "moving",
}

TRAVEL_MODE_SPEED_MPS: dict[str, float] = {
    "walk": 1.25,
    "motorbike": 8.5,
    "car": 10.0,
    "service_ev": 5.5,
    "emergency": 12.0,
    "utility": 4.2,
}


def _infer_zone_floor(zone_key: str, zone_meta: dict[str, Any] | None = None) -> int:
    if isinstance(zone_meta, dict) and zone_meta.get("floor") is not None:
        try:
            return int(zone_meta["floor"])
        except (TypeError, ValueError):
            pass
    zk = str(zone_key or "").strip().upper()
    if zk in {"SEC_CONTROL", "PARKING_B1", "BASEMENT_B1"} or "BASEMENT" in zk or zk.endswith("_B1"):
        return -1
    return 0


def map_purpose_to_movement_status(purpose: str | None, *, fallback: str = "moving") -> str:
    clean = str(purpose or "").strip().lower()
    if not clean:
        return fallback
    return PURPOSE_TO_STATUS.get(clean, fallback)


def compute_mobility_factor(
    age: Any = None,
    *,
    health: float = 1.0,
    fatigue: float = 0.0,
) -> float:
    """Compute bounded walking speed multiplier from age, health [0..1], and fatigue [0..1]."""
    age_factor = 1.0
    try:
        if age is not None and str(age).strip() != "":
            age_num = float(age)
            if age_num <= 12:
                age_factor = 0.85
            elif age_num >= 75:
                age_factor = 0.65
            elif age_num > 55:
                # Linear slope 1.0 at 55 -> 0.65 at 75 (~0.75 around age 69)
                age_factor = 1.0 - ((age_num - 55.0) / 20.0) * 0.35
    except (TypeError, ValueError):
        age_factor = 1.0

    h_clamped = max(0.0, min(1.0, float(health)))
    f_clamped = max(0.0, min(1.0, float(fatigue)))
    raw = age_factor * (0.5 + 0.5 * h_clamped) * (1.0 - 0.35 * f_clamped)
    return round(max(0.35, min(1.35, raw)), 4)


def _polyline_length_m(
    polyline: list[list[float]],
    *,
    map_width_m: float,
    map_aspect_ratio: float,
) -> float:
    if len(polyline) < 2:
        return 0.0
    height_m = map_width_m / max(0.25, map_aspect_ratio)
    total = 0.0
    for i in range(1, len(polyline)):
        dx_m = ((polyline[i][0] - polyline[i - 1][0]) / 100.0) * map_width_m
        dy_m = ((polyline[i][1] - polyline[i - 1][1]) / 100.0) * height_m
        total += math.hypot(dx_m, dy_m)
    return total


def interpolate_polyline_pct(
    polyline: list[list[float]],
    fraction: float,
    *,
    map_width_m: float,
    map_aspect_ratio: float,
) -> tuple[float, float]:
    """Interpolate ``(x_pct, y_pct)`` by arc length along ``polyline`` for ``fraction`` in [0, 1]."""
    if not polyline:
        return 50.0, 50.0
    if len(polyline) == 1 or fraction <= 0.0:
        return round(float(polyline[0][0]), 2), round(float(polyline[0][1]), 2)
    if fraction >= 1.0:
        return round(float(polyline[-1][0]), 2), round(float(polyline[-1][1]), 2)

    height_m = map_width_m / max(0.25, map_aspect_ratio)
    seg_lens: list[float] = []
    total = 0.0
    for i in range(1, len(polyline)):
        dx_m = ((polyline[i][0] - polyline[i - 1][0]) / 100.0) * map_width_m
        dy_m = ((polyline[i][1] - polyline[i - 1][1]) / 100.0) * height_m
        d = math.hypot(dx_m, dy_m)
        seg_lens.append(d)
        total += d
    if total <= 1e-6:
        return round(float(polyline[-1][0]), 2), round(float(polyline[-1][1]), 2)

    target_d = fraction * total
    acc = 0.0
    for i, d in enumerate(seg_lens):
        if acc + d >= target_d and d > 1e-6:
            local_t = (target_d - acc) / d
            x = polyline[i][0] + (polyline[i + 1][0] - polyline[i][0]) * local_t
            y = polyline[i][1] + (polyline[i + 1][1] - polyline[i][1]) * local_t
            return round(float(x), 2), round(float(y), 2)
        acc += d
    return round(float(polyline[-1][0]), 2), round(float(polyline[-1][1]), 2)


class SpatialMovementEngine:
    """Walkway graph router + deterministic intra-tick/multi-tick movement tracker."""

    def __init__(
        self,
        *,
        zones: dict[str, dict[str, Any]],
        checkpoints: dict[str, dict[str, Any]],
        personas: dict[int, dict[str, Any]],
        map_width_m: float = 300.0,
        map_aspect_ratio: float = 1.6,
        base_walk_mps: float = 1.25,
        evacuate_walk_mps: float = 1.94,
    ) -> None:
        self.zones = zones
        self.checkpoints = checkpoints
        self.personas = personas
        self.map_width_m = max(20.0, float(map_width_m or 300.0))
        self.map_aspect_ratio = max(0.25, float(map_aspect_ratio or 1.6))
        self.base_walk_mps = max(0.3, float(base_walk_mps))
        self.evacuate_walk_mps = max(self.base_walk_mps, float(evacuate_walk_mps))

        self.blocked_zones: set[str] = set()
        self.blocked_checkpoints: set[str] = set()
        self.congested_nodes: dict[str, float] = {}
        self.active_segments: dict[int, dict[str, Any]] = {}
        self.nodes: dict[str, dict[str, Any]] = {}
        self.adj: dict[str, list[tuple[str, float]]] = {}
        self.rebuild_graph()

    def _dist_m(self, p1: tuple[float, float], p2: tuple[float, float]) -> float:
        height_m = self.map_width_m / self.map_aspect_ratio
        dx_m = ((p2[0] - p1[0]) / 100.0) * self.map_width_m
        dy_m = ((p2[1] - p1[1]) / 100.0) * height_m
        return math.hypot(dx_m, dy_m)

    def _add_edge(self, u: str, v: str) -> None:
        if u == v or u not in self.nodes or v not in self.nodes:
            return
        p_u = (self.nodes[u]["x"], self.nodes[u]["y"])
        p_v = (self.nodes[v]["x"], self.nodes[v]["y"])
        w = max(1.0, self._dist_m(p_u, p_v))
        if not any(nbr == v for nbr, _ in self.adj[u]):
            self.adj[u].append((v, w))
        if not any(nbr == u for nbr, _ in self.adj[v]):
            self.adj[v].append((u, w))

    def rebuild_graph(self) -> None:
        """Synthesize a connected walkway graph over zones and checkpoints."""
        self.nodes.clear()
        self.adj.clear()
        zone_polys: dict[str, Polygon] = {}

        for zkey, z in self.zones.items():
            zx = float(z.get("center_x_pct") if z.get("center_x_pct") is not None else 50.0)
            zy = float(z.get("center_y_pct") if z.get("center_y_pct") is not None else 50.0)
            zfloor = _infer_zone_floor(zkey, z)
            nid = f"zone:{zkey}"
            self.nodes[nid] = {
                "id": nid,
                "kind": "zone",
                "key": zkey,
                "zone_key": zkey,
                "x": zx,
                "y": zy,
                "floor": zfloor,
            }
            self.adj[nid] = []
            poly = z.get("polygon_points")
            if isinstance(poly, list) and len(poly) >= 3:
                try:
                    shp = Polygon([(float(p[0]), float(p[1])) for p in poly])
                    if shp.is_valid and not shp.is_empty:
                        zone_polys[zkey] = shp
                except Exception:
                    pass

        for ckey, cp in self.checkpoints.items():
            cx = float(cp.get("x_pct") if cp.get("x_pct") is not None else 50.0)
            cy = float(cp.get("y_pct") if cp.get("y_pct") is not None else 50.0)
            zkey = str(cp.get("zone_key") or "")
            cp_floor = int(cp["floor"]) if cp.get("floor") is not None else _infer_zone_floor(zkey, self.zones.get(zkey))
            nid = f"cp:{ckey}"
            self.nodes[nid] = {
                "id": nid,
                "kind": "cp",
                "key": ckey,
                "zone_key": zkey,
                "x": cx,
                "y": cy,
                "floor": cp_floor,
            }
            self.adj[nid] = []

        zone_ids = [nid for nid, info in self.nodes.items() if info["kind"] == "zone"]
        cp_ids = [nid for nid, info in self.nodes.items() if info["kind"] == "cp"]

        # Connect zones by buffered polygon adjacency and k-nearest fallback
        for i, uid in enumerate(zone_ids):
            ukey = self.nodes[uid]["key"]
            up = (self.nodes[uid]["x"], self.nodes[uid]["y"])
            dists: list[tuple[float, str]] = []
            for j, vid in enumerate(zone_ids):
                if i == j:
                    continue
                vkey = self.nodes[vid]["key"]
                vp = (self.nodes[vid]["x"], self.nodes[vid]["y"])
                dists.append((self._dist_m(up, vp), vid))
                if ukey in zone_polys and vkey in zone_polys:
                    try:
                        if zone_polys[ukey].buffer(2.5).intersects(zone_polys[vkey].buffer(2.5)):
                            self._add_edge(uid, vid)
                    except Exception:
                        pass
            dists.sort(key=lambda item: item[0])
            for _, vid in dists[:3]:
                self._add_edge(uid, vid)

        # Connect checkpoints to parent zone (or nearest zone) + k=3 nearest checkpoints
        for cid in cp_ids:
            info = self.nodes[cid]
            cp_xy = (info["x"], info["y"])
            pz = info.get("zone_key")
            if pz and f"zone:{pz}" in self.nodes:
                self._add_edge(cid, f"zone:{pz}")
            elif zone_ids:
                nearest_z = min(
                    zone_ids,
                    key=lambda zid: self._dist_m(cp_xy, (self.nodes[zid]["x"], self.nodes[zid]["y"])),
                )
                self._add_edge(cid, nearest_z)

            other_cps = sorted(
                (
                    (self._dist_m(cp_xy, (self.nodes[oc]["x"], self.nodes[oc]["y"])), oc)
                    for oc in cp_ids
                    if oc != cid
                ),
                key=lambda item: item[0],
            )
            for _, oc in other_cps[:3]:
                self._add_edge(cid, oc)

        # Guarantee global graph connectivity across disconnected components
        all_ids = list(self.nodes.keys())
        if len(all_ids) > 1:
            visited: set[str] = set()
            components: list[list[str]] = []
            for root in all_ids:
                if root in visited:
                    continue
                stack = [root]
                comp: list[str] = []
                visited.add(root)
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    for nbr, _ in self.adj[cur]:
                        if nbr not in visited:
                            visited.add(nbr)
                            stack.append(nbr)
                components.append(comp)
            while len(components) > 1:
                c0 = components[0]
                best_pair: tuple[float, int, str, str] | None = None
                for comp_idx in range(1, len(components)):
                    for u in c0:
                        pu = (self.nodes[u]["x"], self.nodes[u]["y"])
                        for v in components[comp_idx]:
                            pv = (self.nodes[v]["x"], self.nodes[v]["y"])
                            d = self._dist_m(pu, pv)
                            if best_pair is None or d < best_pair[0]:
                                best_pair = (d, comp_idx, u, v)
                if best_pair is None:
                    break
                _, merge_idx, u_best, v_best = best_pair
                self._add_edge(u_best, v_best)
                c0.extend(components.pop(merge_idx))

    def set_blocked_locations(
        self,
        *,
        blocked_zones: set[str] | list[str] | None = None,
        blocked_checkpoints: set[str] | list[str] | None = None,
    ) -> None:
        if blocked_zones is not None:
            self.blocked_zones = {str(z).strip() for z in blocked_zones if str(z).strip()}
        if blocked_checkpoints is not None:
            self.blocked_checkpoints = {str(c).strip().upper() for c in blocked_checkpoints if str(c).strip()}

    def _is_node_blocked(self, nid: str) -> bool:
        info = self.nodes.get(nid)
        if not info:
            return False
        if info["kind"] == "cp" and info["key"] in self.blocked_checkpoints:
            return True
        if info.get("zone_key") in self.blocked_zones:
            return True
        return False

    def _shortest_path_nodes(
        self,
        start_xy: tuple[float, float],
        start_node_hint: str | None,
        target_node: str,
        *,
        allow_blocked_destination: bool = False,
    ) -> list[str] | None:
        if target_node not in self.nodes or (not allow_blocked_destination and self._is_node_blocked(target_node)):
            return None

        pq: list[tuple[float, str]] = []
        dist: dict[str, float] = {}
        parent: dict[str, str | None] = {}

        if start_node_hint and start_node_hint in self.nodes:
            # Allow evacuating OUT of a blocked origin node, unless origin == target
            if start_node_hint == target_node:
                return [target_node]
            dist[start_node_hint] = 0.0
            parent[start_node_hint] = None
            heapq.heappush(pq, (0.0, start_node_hint))
        else:
            candidates = [nid for nid in self.nodes if (nid == target_node or not self._is_node_blocked(nid))]
            candidates.sort(key=lambda nid: self._dist_m(start_xy, (self.nodes[nid]["x"], self.nodes[nid]["y"])))
            for nid in candidates[:4]:
                d0 = self._dist_m(start_xy, (self.nodes[nid]["x"], self.nodes[nid]["y"]))
                dist[nid] = d0
                parent[nid] = None
                heapq.heappush(pq, (d0, nid))

        while pq:
            cur_d, u = heapq.heappop(pq)
            if cur_d > dist.get(u, float("inf")) + 1e-9:
                continue
            if u == target_node:
                rev: list[str] = []
                cur: str | None = u
                while cur is not None:
                    rev.append(cur)
                    cur = parent.get(cur)
                rev.reverse()
                return rev
            for v, w in self.adj.get(u, ()):
                if v != target_node and self._is_node_blocked(v):
                    continue
                nd = cur_d + w
                if nd < dist.get(v, float("inf")):
                    dist[v] = nd
                    parent[v] = u
                    heapq.heappush(pq, (nd, v))
        return None

    def _persona_speed_mps(
        self,
        agent_id: int,
        purpose: str,
        *,
        travel_mode: str = "walk",
        speed_override_mps: float | None = None,
    ) -> float:
        mode = str(travel_mode or "walk").strip().lower()
        if speed_override_mps is not None and float(speed_override_mps) > 0:
            return max(0.35, round(float(speed_override_mps), 3))
        if mode != "walk" and mode in TRAVEL_MODE_SPEED_MPS:
            return max(0.5, round(float(TRAVEL_MODE_SPEED_MPS[mode]), 3))
        meta = self.personas.get(int(agent_id), {})
        age = meta.get("age", meta.get("trait_age"))
        health = float(meta.get("health", 1.0) if meta.get("health") is not None else 1.0)
        fatigue = float(meta.get("fatigue", 0.0) if meta.get("fatigue") is not None else 0.0)
        factor = compute_mobility_factor(age, health=health, fatigue=fatigue)
        base = self.evacuate_walk_mps if str(purpose or "").lower() in ("evacuate", "evacuating") else self.base_walk_mps
        return max(0.35, round(base * factor, 3))

    def start_move(
        self,
        *,
        agent_id: int,
        current_pos: dict[str, Any],
        target_zone: str,
        target_checkpoint_key: str | None = None,
        target_checkpoint_name: str | None = None,
        target_xy: tuple[float, float],
        purpose: str = "moving",
        activity: str = "",
        now: datetime | None = None,
        tick_budget_seconds: int = 300,
        travel_mode: str = "walk",
        speed_override_mps: float | None = None,
        target_floor: int | None = None,
        allow_blocked_destination: bool = False,
    ) -> dict[str, Any]:
        """Compute walkway route + ETA + segment, enforcing self-loop guard & hazard blocking."""
        cur_zone = str(current_pos.get("zone_key") or target_zone)
        cur_cp = current_pos.get("checkpoint_key")
        cur_x = float(current_pos.get("x_pct") if current_pos.get("x_pct") is not None else target_xy[0])
        cur_y = float(current_pos.get("y_pct") if current_pos.get("y_pct") is not None else target_xy[1])
        dist_direct_m = self._dist_m((cur_x, cur_y), target_xy)

        # Zero self-loop guard (ALREADY_HERE)
        if target_checkpoint_key:
            if cur_cp == target_checkpoint_key or dist_direct_m < 1.5:
                return {
                    "ok": True,
                    "already_here": True,
                    "code": "ALREADY_HERE",
                    "zone_key": cur_zone,
                    "checkpoint_key": cur_cp,
                    "x_pct": round(cur_x, 2),
                    "y_pct": round(cur_y, 2),
                }
        else:
            if cur_zone == target_zone and (not cur_cp or dist_direct_m < 1.5):
                return {
                    "ok": True,
                    "already_here": True,
                    "code": "ALREADY_HERE",
                    "zone_key": cur_zone,
                    "checkpoint_key": cur_cp,
                    "x_pct": round(cur_x, 2),
                    "y_pct": round(cur_y, 2),
                }

        start_hint: str | None = None
        if cur_cp and f"cp:{cur_cp}" in self.nodes:
            hc = self.nodes[f"cp:{cur_cp}"]
            if self._dist_m((cur_x, cur_y), (hc["x"], hc["y"])) < 2.5:
                start_hint = f"cp:{cur_cp}"
        elif cur_zone and f"zone:{cur_zone}" in self.nodes:
            hz = self.nodes[f"zone:{cur_zone}"]
            if self._dist_m((cur_x, cur_y), (hz["x"], hz["y"])) < 2.5:
                start_hint = f"zone:{cur_zone}"

        target_node = f"cp:{target_checkpoint_key}" if target_checkpoint_key else f"zone:{target_zone}"
        path_nodes = self._shortest_path_nodes(
            (cur_x, cur_y),
            start_hint,
            target_node,
            allow_blocked_destination=allow_blocked_destination,
        )
        if path_nodes is None:
            return {
                "ok": False,
                "trapped": True,
                "code": "TRAPPED",
                "movement_status": "trapped",
                "error": f"Lối đi tới '{target_checkpoint_key or target_zone}' bị chặn hoặc cô lập.",
                "zone_key": cur_zone,
                "x_pct": round(cur_x, 2),
                "y_pct": round(cur_y, 2),
            }

        polyline: list[list[float]] = [[round(cur_x, 2), round(cur_y, 2)]]
        for nid in path_nodes:
            pt = [round(self.nodes[nid]["x"], 2), round(self.nodes[nid]["y"], 2)]
            if pt != polyline[-1]:
                polyline.append(pt)
        end_pt = [round(float(target_xy[0]), 2), round(float(target_xy[1]), 2)]
        if end_pt != polyline[-1]:
            polyline.append(end_pt)
        if len(polyline) == 1:
            polyline.append(end_pt)

        distance_m = round(
            max(
                1.5,
                _polyline_length_m(
                    polyline,
                    map_width_m=self.map_width_m,
                    map_aspect_ratio=self.map_aspect_ratio,
                ),
            ),
            2,
        )
        eff_mode = str(travel_mode or "walk").strip().lower()
        speed_mps = self._persona_speed_mps(
            agent_id,
            purpose,
            travel_mode=eff_mode,
            speed_override_mps=speed_override_mps,
        )
        # Apply node congestion penalty if any node on path is congested
        congestion_mult = 1.0
        for nid in path_nodes:
            pen = self.congested_nodes.get(nid)
            if pen is not None:
                congestion_mult = min(congestion_mult, max(0.25, min(1.0, float(pen))))
        speed_mps = max(0.35, round(speed_mps * congestion_mult, 3))
        dest_floor = (
            int(target_floor)
            if target_floor is not None
            else int(self.nodes.get(target_node, {}).get("floor", _infer_zone_floor(target_zone, self.zones.get(target_zone))))
        )
        cur_floor = int(current_pos.get("floor", _infer_zone_floor(cur_zone, self.zones.get(cur_zone))))
        eta_seconds = round(max(5.0, distance_m / speed_mps), 2)
        now_dt = now if isinstance(now, datetime) else datetime.now()
        arrive_dt = now_dt + timedelta(seconds=eta_seconds)
        mv_status = map_purpose_to_movement_status(purpose, fallback="moving")

        in_transit = eta_seconds > float(max(1, tick_budget_seconds))
        end_tick_frac = 1.0 if not in_transit else min(0.99, float(tick_budget_seconds) / eta_seconds)
        tick_x, tick_y = interpolate_polyline_pct(
            polyline,
            end_tick_frac,
            map_width_m=self.map_width_m,
            map_aspect_ratio=self.map_aspect_ratio,
        )

        seg = {
            "polyline": polyline,
            "path_nodes": path_nodes,
            "distance_m": distance_m,
            "speed_mps": speed_mps,
            "travel_mode": eff_mode,
            "destination_floor": dest_floor,
            "eta_seconds": eta_seconds,
            "depart_sim": now_dt.isoformat(),
            "arrive_sim": arrive_dt.isoformat(),
            "traveled_m": distance_m if not in_transit else round(speed_mps * tick_budget_seconds, 2),
            "progress": round(end_tick_frac, 4),
            "purpose": str(purpose or "moving").lower(),
            "movement_status": mv_status,
            "activity": activity,
            "origin_zone": cur_zone,
            "destination_zone": target_zone,
            "destination_checkpoint_key": target_checkpoint_key,
            "destination_checkpoint_name": target_checkpoint_name,
            "in_transit": in_transit,
            "trapped": False,
        }
        self.active_segments[int(agent_id)] = seg
        return {
            "ok": True,
            "already_here": False,
            "trapped": False,
            "in_transit": in_transit,
            "movement_status": mv_status,
            "travel_mode": eff_mode,
            "tick_end_x_pct": round(float(target_xy[0]), 2) if not in_transit else tick_x,
            "tick_end_y_pct": round(float(target_xy[1]), 2) if not in_transit else tick_y,
            "tick_end_zone": target_zone if not in_transit else cur_zone,
            "tick_end_floor": dest_floor if not in_transit else cur_floor,
            "tick_end_checkpoint_key": target_checkpoint_key if not in_transit else None,
            "tick_end_checkpoint_name": target_checkpoint_name if not in_transit else None,
            "segment": seg,
        }

    def advance_all(
        self,
        tick_seconds: int,
        sim_dt: datetime,
        agent_positions: dict[int, dict[str, Any]],
        agent_zones: dict[int, str],
    ) -> list[dict[str, Any]]:
        """Advance multi-tick walks, trigger <=1 tick reroute on newly blocked paths, and settle arrived agents."""
        updates: list[dict[str, Any]] = []
        now_iso = sim_dt.isoformat() if isinstance(sim_dt, datetime) else str(sim_dt)
        for aid, seg in list(self.active_segments.items()):
            pos = agent_positions.get(aid)
            if pos is None:
                continue

            # If segment already finished inside the previous tick (depart..arrive <= prev tick)
            # settle movement_status to dwelling/idle cleanly.
            arrive_iso = seg.get("arrive_sim")
            already_elapsed = False
            if isinstance(sim_dt, datetime) and isinstance(arrive_iso, str):
                try:
                    arr_dt = datetime.fromisoformat(arrive_iso)
                    if sim_dt >= arr_dt and not seg.get("in_transit"):
                        already_elapsed = True
                except ValueError:
                    pass

            if already_elapsed:
                if pos.get("movement_status") not in ("idle", "dwelling", "trapped"):
                    pos["movement_status"] = "dwelling" if pos.get("checkpoint_key") else "idle"
                    pos["updated_at"] = now_iso
                continue

            if not seg.get("in_transit"):
                continue

            # Check if remaining path nodes became blocked -> reroute in <= 1 tick
            path_nodes = list(seg.get("path_nodes") or [])
            dest_node = path_nodes[-1] if path_nodes else None
            path_blocked = any(self._is_node_blocked(n) for n in path_nodes)
            if path_blocked:
                cur_xy = (float(pos.get("x_pct") or 50.0), float(pos.get("y_pct") or 50.0))
                new_nodes = self._shortest_path_nodes(cur_xy, None, dest_node) if dest_node else None
                if new_nodes is None:
                    seg["in_transit"] = False
                    seg["trapped"] = True
                    pos["movement_status"] = "trapped"
                    pos["updated_at"] = now_iso
                    updates.append({"agent_id": aid, "event": "trapped", "zone_key": pos.get("zone_key")})
                    continue
                new_poly = [[round(cur_xy[0], 2), round(cur_xy[1], 2)]]
                for nid in new_nodes:
                    pt = [round(self.nodes[nid]["x"], 2), round(self.nodes[nid]["y"], 2)]
                    if pt != new_poly[-1]:
                        new_poly.append(pt)
                new_dist = round(
                    max(
                        1.5,
                        _polyline_length_m(
                            new_poly,
                            map_width_m=self.map_width_m,
                            map_aspect_ratio=self.map_aspect_ratio,
                        ),
                    ),
                    2,
                )
                speed = float(seg.get("speed_mps") or 1.25)
                new_eta = round(max(5.0, new_dist / max(0.3, speed)), 2)
                seg["polyline"] = new_poly
                seg["path_nodes"] = new_nodes
                seg["distance_m"] = new_dist
                seg["traveled_m"] = 0.0
                seg["progress"] = 0.0
                seg["eta_seconds"] = new_eta
                seg["depart_sim"] = now_iso
                seg["arrive_sim"] = (
                    (sim_dt + timedelta(seconds=new_eta)).isoformat()
                    if isinstance(sim_dt, datetime)
                    else now_iso
                )
                updates.append({"agent_id": aid, "event": "rerouted", "polyline": new_poly})

            dist_m = max(1.0, float(seg.get("distance_m") or 1.0))
            speed = max(0.3, float(seg.get("speed_mps") or 1.25))
            traveled = min(dist_m, float(seg.get("traveled_m") or 0.0) + speed * float(max(1, tick_seconds)))
            frac = min(1.0, traveled / dist_m)
            nx, ny = interpolate_polyline_pct(
                seg["polyline"],
                frac,
                map_width_m=self.map_width_m,
                map_aspect_ratio=self.map_aspect_ratio,
            )
            seg["traveled_m"] = round(traveled, 2)
            seg["progress"] = round(frac, 4)

            if frac >= 1.0:
                seg["in_transit"] = False
                dz = str(seg.get("destination_zone") or pos.get("zone_key"))
                dcp = seg.get("destination_checkpoint_key")
                dcp_name = seg.get("destination_checkpoint_name")
                agent_zones[aid] = dz
                pos["x_pct"] = nx
                pos["y_pct"] = ny
                pos["zone_key"] = dz
                pos["floor"] = int(seg.get("destination_floor", _infer_zone_floor(dz, self.zones.get(dz))))
                pos["checkpoint_key"] = dcp
                pos["checkpoint_name"] = dcp_name
                pos["movement_status"] = "dwelling" if dcp else "idle"
                pos["updated_at"] = now_iso
                updates.append({"agent_id": aid, "event": "arrived", "zone_key": dz, "checkpoint_key": dcp})
            else:
                pos["x_pct"] = nx
                pos["y_pct"] = ny
                pos["movement_status"] = str(seg.get("movement_status") or "moving")
                pos["updated_at"] = now_iso
                updates.append({"agent_id": aid, "event": "progress", "progress": seg["progress"]})
        return updates

    def to_dict(self) -> dict[str, Any]:
        return {
            "map_width_m": self.map_width_m,
            "map_aspect_ratio": self.map_aspect_ratio,
            "blocked_zones": sorted(self.blocked_zones),
            "blocked_checkpoints": sorted(self.blocked_checkpoints),
            "active_segments": {str(k): v for k, v in self.active_segments.items()},
        }

    def load_dict(self, data: dict[str, Any] | None) -> None:
        if not isinstance(data, dict):
            return
        if data.get("map_width_m"):
            self.map_width_m = max(20.0, float(data["map_width_m"]))
        if data.get("map_aspect_ratio"):
            self.map_aspect_ratio = max(0.25, float(data["map_aspect_ratio"]))
        self.set_blocked_locations(
            blocked_zones=data.get("blocked_zones") or [],
            blocked_checkpoints=data.get("blocked_checkpoints") or [],
        )
        raw_segs = data.get("active_segments") or {}
        if isinstance(raw_segs, dict):
            self.active_segments = {
                int(k): dict(v) for k, v in raw_segs.items() if isinstance(v, dict)
            }
