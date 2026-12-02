"""3-Layer Parameterized Humanity Profile & Population Trait Grounding (Wave H3).

Cung cấp hệ thống tham số hóa khoa học linh hoạt cho toàn bộ đặc tính & động lực con người
mà không phải hardcode trong mã nguồn:
- Tầng 1: ``HumanityMechanicsConfig`` + ``PopulationTraitPrior`` ở cấp Dự án.
- Tầng 2: ``BehavioralEconomicsTraits`` (5 trục tâm lý–hành vi + cờ ``pinned``) ở từng Nhân vật.
- Tầng 3: ``merge_humanity_mechanics_config`` cho phép biến thể thí nghiệm (ExperimentLab)
  và bộ biên dịch hợp nhất ưu tiên: Mặc định -> Dự án -> Biến thể thí nghiệm.
"""

from __future__ import annotations

import json
import random
from typing import Any, Literal

from pydantic import BaseModel, Field

from agentsociety2.backend.services.urban_sim.reproducibility import derive_subsystem_seed


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = (lo + hi) * 0.5
    if num != num:
        num = (lo + hi) * 0.5
    return round(max(lo, min(hi, num)), 3)


class BehavioralEconomicsTraits(BaseModel):
    """5 trục thiên hướng kinh tế–hành vi cá nhân (nhất quán xuyên Open-World & Suite B)."""

    reciprocity: float = Field(default=0.58, ge=0.0, le=1.0)
    inequity_aversion: float = Field(default=0.55, ge=0.0, le=1.0)
    risk_tolerance: float = Field(default=0.45, ge=0.0, le=1.0)
    satisficing: float = Field(default=0.58, ge=0.0, le=1.0)
    present_bias: float = Field(default=0.52, ge=0.0, le=1.0)
    pinned: bool = False


class TraitDistributionSpec(BaseModel):
    """Phân phối chuẩn cắt ngưỡng [0, 1] cho một trục tâm lý trong quần thể."""

    mean: float = Field(default=0.55, ge=0.05, le=0.95)
    std: float = Field(default=0.18, ge=0.0, le=0.35)


class PopulationTraitPrior(BaseModel):
    """Phân phối dân số tham chiếu cho 5 trục thiên hướng hành vi."""

    reciprocity: TraitDistributionSpec = Field(
        default_factory=lambda: TraitDistributionSpec(mean=0.62, std=0.18)
    )
    inequity_aversion: TraitDistributionSpec = Field(
        default_factory=lambda: TraitDistributionSpec(mean=0.58, std=0.18)
    )
    risk_tolerance: TraitDistributionSpec = Field(
        default_factory=lambda: TraitDistributionSpec(mean=0.46, std=0.18)
    )
    satisficing: TraitDistributionSpec = Field(
        default_factory=lambda: TraitDistributionSpec(mean=0.60, std=0.16)
    )
    present_bias: TraitDistributionSpec = Field(
        default_factory=lambda: TraitDistributionSpec(mean=0.52, std=0.16)
    )


POPULATION_PRIOR_PRESETS: dict[str, dict[str, Any]] = {
    "balanced_human": {
        "label_vi": "Dân số cân bằng chuẩn (Thực nghiệm mặc định)",
        "description_vi": "Cân bằng giữa hợp tác có đi có lại, dè dặt vừa phải với rủi ro và thói quen chọn mức đủ tốt.",
        "prior": {
            "reciprocity": {"mean": 0.62, "std": 0.18},
            "inequity_aversion": {"mean": 0.58, "std": 0.18},
            "risk_tolerance": {"mean": 0.46, "std": 0.18},
            "satisficing": {"mean": 0.60, "std": 0.16},
            "present_bias": {"mean": 0.52, "std": 0.16},
        },
    },
    "high_trust_cooperative": {
        "label_vi": "Cộng đồng hợp tác & tin cậy cao",
        "description_vi": "Thiên về có đi có lại, chia sẻ công bằng và cởi mở tin tưởng ban đầu cao hơn.",
        "prior": {
            "reciprocity": {"mean": 0.76, "std": 0.14},
            "inequity_aversion": {"mean": 0.72, "std": 0.14},
            "risk_tolerance": {"mean": 0.54, "std": 0.16},
            "satisficing": {"mean": 0.65, "std": 0.15},
            "present_bias": {"mean": 0.45, "std": 0.15},
        },
    },
    "pragmatic_cautious": {
        "label_vi": "Cộng đồng thực dụng & thận trọng",
        "description_vi": "Ưu tiên lợi ích trước mắt, ít chịu rủi ro và dễ chọn giải pháp an toàn vừa đủ.",
        "prior": {
            "reciprocity": {"mean": 0.48, "std": 0.16},
            "inequity_aversion": {"mean": 0.44, "std": 0.16},
            "risk_tolerance": {"mean": 0.34, "std": 0.14},
            "satisficing": {"mean": 0.68, "std": 0.15},
            "present_bias": {"mean": 0.66, "std": 0.15},
        },
    },
}


class HumanityMechanicsConfig(BaseModel):
    """Toàn bộ tham số cơ chế tính 'con người' có thể tùy biến theo Dự án / Thí nghiệm."""

    # Nhóm 1: Động lực tâm sinh lý & xã hội
    work_friction_stress_scale: float = Field(default=1.0, ge=0.0, le=2.5)
    emotional_contagion_scale: float = Field(default=1.0, ge=0.0, le=2.5)
    recovery_rate_scale: float = Field(default=1.0, ge=0.2, le=2.5)
    broken_promise_expiry_ticks: int = Field(default=3, ge=1, le=12)
    broken_promise_trust_penalty: float = Field(default=0.14, ge=0.0, le=0.5)
    rumor_drift_min_hop: int = Field(default=2, ge=1, le=5)
    rumor_drift_intensity: float = Field(default=1.0, ge=0.0, le=2.0)
    mundane_chat_affinity: float = Field(default=1.0, ge=0.0, le=2.0)

    # Nhóm 2: Ngưỡng đồng hồ phân dạng
    fractal_hot_stress_threshold: float = Field(default=0.72, ge=0.4, le=0.95)
    event_tick_seconds: int = Field(default=120, ge=60, le=600)
    night_tick_seconds: int = Field(default=1800, ge=600, le=3600)

    # Nhóm 3: Phân phối tâm lý–hành vi dân số
    population_prior_preset: Literal[
        "balanced_human", "high_trust_cooperative", "pragmatic_cautious", "custom"
    ] = "balanced_human"
    population_prior: PopulationTraitPrior = Field(default_factory=PopulationTraitPrior)

    # Công tắc cắt bỏ / đối chứng khoa học (Ablation switches)
    enable_iss_l2: bool = True
    enable_reflection: bool = True
    enable_epistemic_map: bool = True
    enable_3d_retrieval: bool = True
    enable_contradiction_supersession: bool = True


def parse_humanity_mechanics_config(raw: Any) -> HumanityMechanicsConfig:
    """Parse an toàn từ dict, chuỗi JSON hoặc ``None`` về ``HumanityMechanicsConfig``."""
    if isinstance(raw, HumanityMechanicsConfig):
        return raw
    data: Any = raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return HumanityMechanicsConfig()
        try:
            data = json.loads(stripped)
        except (TypeError, ValueError):
            return HumanityMechanicsConfig()
    if not isinstance(data, dict) or not data:
        return HumanityMechanicsConfig()

    # Nếu chỉ truyền preset mà không truyền population_prior tường minh thì nạp preset tương ứng
    merged = dict(data)
    preset = str(merged.get("population_prior_preset") or "").strip()
    if preset in POPULATION_PRIOR_PRESETS and "population_prior" not in merged:
        merged["population_prior"] = POPULATION_PRIOR_PRESETS[preset]["prior"]
    try:
        return HumanityMechanicsConfig.model_validate(merged)
    except Exception:
        return HumanityMechanicsConfig()


def merge_humanity_mechanics_config(
    base: HumanityMechanicsConfig | dict[str, Any] | str | None,
    overrides: dict[str, Any] | None = None,
) -> HumanityMechanicsConfig:
    """Hợp nhất cấu hình Dự án (Tầng 1) với ghi đè Biến thể Thí nghiệm (Tầng 3)."""
    base_cfg = parse_humanity_mechanics_config(base)
    if not overrides or not isinstance(overrides, dict):
        return base_cfg
    base_dict = base_cfg.model_dump(mode="json")
    for k, v in overrides.items():
        if v is None:
            continue
        if k == "population_prior" and isinstance(v, dict):
            cur_prior = dict(base_dict.get("population_prior") or {})
            for tk, tv in v.items():
                if isinstance(tv, dict) and tk in cur_prior:
                    cur_prior[tk] = {**cur_prior[tk], **tv}
                else:
                    cur_prior[tk] = tv
            base_dict["population_prior"] = cur_prior
        elif k == "population_prior_preset" and str(v) in POPULATION_PRIOR_PRESETS:
            base_dict["population_prior_preset"] = str(v)
            if "population_prior" not in overrides:
                base_dict["population_prior"] = POPULATION_PRIOR_PRESETS[str(v)]["prior"]
        elif k in base_dict:
            base_dict[k] = v
    return parse_humanity_mechanics_config(base_dict)


def sample_behavioral_economics_traits(
    *,
    seed: int = 42,
    agent_id: int = 1,
    population_prior: PopulationTraitPrior | dict[str, Any] | None = None,
    big_five: dict[str, Any] | None = None,
    pinned: bool = False,
) -> BehavioralEconomicsTraits:
    """Lấy mẫu có kiểm soát (tái lập theo seed) cho 5 trục kinh tế–hành vi từ phân phối dân số."""
    if isinstance(population_prior, PopulationTraitPrior):
        prior = population_prior
    elif isinstance(population_prior, dict) and population_prior:
        try:
            prior = PopulationTraitPrior.model_validate(population_prior)
        except Exception:
            prior = PopulationTraitPrior()
    else:
        prior = PopulationTraitPrior()

    sub_seed = derive_subsystem_seed(int(seed), "behavioral_economics_traits", int(agent_id))
    rng = random.Random(sub_seed)
    bf = big_five if isinstance(big_five, dict) else {}
    agree = float(bf.get("agreeableness", 0.5) or 0.5)
    consc = float(bf.get("conscientiousness", 0.5) or 0.5)
    neuro = float(bf.get("neuroticism", 0.5) or 0.5)
    openn = float(bf.get("openness", 0.5) or 0.5)

    def _draw(spec: TraitDistributionSpec, bf_shift: float) -> float:
        val = rng.gauss(spec.mean + bf_shift, max(0.0, spec.std))
        return _clamp(val, 0.05, 0.96)

    return BehavioralEconomicsTraits(
        reciprocity=_draw(prior.reciprocity, (agree - 0.5) * 0.14),
        inequity_aversion=_draw(prior.inequity_aversion, (agree - 0.5) * 0.12 + (consc - 0.5) * 0.06),
        risk_tolerance=_draw(prior.risk_tolerance, (openn - 0.5) * 0.12 - (neuro - 0.5) * 0.14),
        satisficing=_draw(prior.satisficing, (0.5 - openn) * 0.08),
        present_bias=_draw(prior.present_bias, (0.5 - consc) * 0.12),
        pinned=bool(pinned),
    )


def render_behavioral_framing_block(
    traits: BehavioralEconomicsTraits | dict[str, Any] | None,
    *,
    language: Literal["vi", "en"] = "vi",
) -> str:
    """Kết xuất khung thiên hướng tâm lý–hành vi ngắn gọn để gắn vào ngữ cảnh quyết định."""
    if traits is None:
        return ""
    if isinstance(traits, dict):
        try:
            t = BehavioralEconomicsTraits.model_validate(traits)
        except Exception:
            return ""
    else:
        t = traits

    if language == "en":
        rec_desc = "strong sense of reciprocity and rewarding trust" if t.reciprocity >= 0.6 else (
            "moderate reciprocity depending on context" if t.reciprocity >= 0.35 else "guarded and self-protective"
        )
        ineq_desc = "dislikes clearly unfair splits" if t.inequity_aversion >= 0.55 else "tolerates asymmetric outcomes"
        risk_desc = "willing to take calculated interpersonal risk" if t.risk_tolerance >= 0.55 else "cautious about downside loss"
        sat_desc = "prefers a good-enough mutually workable outcome over squeezing every last coin" if t.satisficing >= 0.5 else "optimizes margins carefully"
        return (
            f"Human Decision Tendencies (reciprocity={t.reciprocity:.2f}, inequity_aversion={t.inequity_aversion:.2f}, "
            f"risk_tolerance={t.risk_tolerance:.2f}, satisficing={t.satisficing:.2f}, present_bias={t.present_bias:.2f}): "
            f"{rec_desc}; {ineq_desc}; {risk_desc}; {sat_desc}. "
            "Respond as a real human weighing fairness, social trust, intuition, and personal benefit rather than a pure Nash coin calculator."
        )

    return (
        f"Thiên hướng tâm lý–hành vi: có đi có lại={t.reciprocity:.2f}, ngại bất công={t.inequity_aversion:.2f}, "
        f"chấp nhận rủi ro={t.risk_tolerance:.2f}, ngưỡng đủ tốt={t.satisficing:.2f}, thiên kiến hiện tại={t.present_bias:.2f}. "
        "Hãy cân nhắc công bằng, niềm tin, trực giác và sự tiện lợi thực tế như người thật thay vì tối ưu cực đoan thuần lý thuyết."
    )
