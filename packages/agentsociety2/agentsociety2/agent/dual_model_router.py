"""Bộ định tuyến Hai Tuyến CPU Công cụ ↔ GPU Hành vi (Gate G4 — ``INV-H06``).

Nguyên lý tách tuyến:
- **Tuyến CPU (``default`` / ``coder``):** Chạy vòng lặp ReAct gọi tool chính xác,
  thao tác màn hình WebApp, API, todo_list, sinh mã. Tuyệt đối KHÔNG chạy qua mô
  hình hành vi để không đánh mất độ chính xác kỹ thuật.
- **Tuyến GPU Hành vi (``behavior``):** Chịu trách nhiệm tổng hợp thế đứng chủ quan
  (``subjective_stance``), đối thoại xã hội, trả lời khảo sát thái độ, phản tư
  bài học, phỏng vấn chỉ đọc (``interview``) và cân nhắc Nói–Làm. Khi chưa cấu hình
  ``AGENTSOCIETY_BEHAVIOR_LLM_*``, hệ thống tự lùi an toàn về ``default`` (Single-Model
  fallback) không gây lỗi.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from agentsociety2.agent.humanity_config import render_behavioral_framing_block
from agentsociety2.config import extract_json
from agentsociety2.config.config import get_behavior_llm_temperature
from agentsociety2.logger import get_logger

logger = get_logger()

LLMRole = Literal["default", "coder", "behavior", "embedding"]
BehavioralLane = Literal["dedicated_gpu", "calibrated_fallback", "disabled"]
EmotionTag = Literal[
    "calm",
    "focused",
    "hesitant",
    "annoyed",
    "overwhelmed",
    "skeptical",
    "empathetic",
]
SubjectiveImpulse = Literal[
    "act_direct",
    "hesitate_and_verify",
    "ask_colleague",
    "ask_support",
    "defer_later",
    "abandon_task",
    "refuse_request",
    "socialize_mundane",
]

_VALID_EMOTION_TAGS: frozenset[str] = frozenset(
    {"calm", "focused", "hesitant", "annoyed", "overwhelmed", "skeptical", "empathetic"}
)
_VALID_ACTIVITY_CATEGORIES: tuple[str, ...] = (
    "software_usage",
    "support_helpdesk",
    "internal_collaboration",
    "field_operations",
    "finance_policy",
    "community_living",
    "general",
)
_VALID_ACTIVITY_SET: frozenset[str] = frozenset(_VALID_ACTIVITY_CATEGORIES)
_VALID_SENTIMENT_VALENCES: frozenset[str] = frozenset({"positive", "neutral", "negative"})
_VALID_IMPULSES: frozenset[str] = frozenset(
    {
        "act_direct",
        "hesitate_and_verify",
        "ask_colleague",
        "ask_support",
        "defer_later",
        "abandon_task",
        "refuse_request",
        "socialize_mundane",
    }
)

CPU_TASK_TYPES: frozenset[str] = frozenset(
    {
        "react_tool_execution",
        "webapp_browser",
        "api_tool_call",
        "todo_management",
    }
)

GPU_BEHAVIOR_TASK_TYPES: frozenset[str] = frozenset(
    {
        "subjective_stance",
        "social_dialogue",
        "questionnaire",
        "reflection",
        "interview",
        "say_do_intent",
    }
)


@dataclass(frozen=True)
class ResolvedLLMTarget:
    """Kết quả chọn tuyến LLM cho một loại tác vụ cụ thể."""

    role: LLMRole
    client: Any
    model_name: str | None
    dual_model_active: bool
    fallback_used: bool
    task_type: str
    recommended_temperature: float | None = None
    behavioral_lane: BehavioralLane = "disabled"


class SubjectiveDecisionFrame(BaseModel):
    """Khung cân nhắc chủ quan có cấu trúc trước khi CPU gọi tool (Wave H1 · INV-H09)."""

    emotion_tag: EmotionTag = "focused"
    patience_remaining: float = Field(default=0.75, ge=0.0, le=1.0)
    chosen_impulse: SubjectiveImpulse = "act_direct"
    contradiction_triggered: str | None = None
    inner_voice: str = ""
    behavioral_lane: BehavioralLane = "disabled"
    temperature_used: float | None = None
    activity_category: str = "general"
    sentiment_valence: Literal["positive", "neutral", "negative"] = "neutral"
    satisfaction_pct: int = Field(default=50, ge=0, le=100)
    frustration_pct: int = Field(default=15, ge=0, le=100)


def _extract_personality_dict(
    profile: dict[str, Any] | None,
    identity_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    prof = profile if isinstance(profile, dict) else {}
    spec = identity_spec if isinstance(identity_spec, dict) else {}
    l0 = spec.get("l0") if isinstance(spec.get("l0"), dict) else {}
    l1 = spec.get("l1") if isinstance(spec.get("l1"), dict) else {}
    psych = prof.get("persona_psych") if isinstance(prof.get("persona_psych"), dict) else {}
    personality = (
        l0.get("big_five_anchor")
        or l1.get("personality")
        or psych.get("big_five")
        or prof.get("personality")
        or prof.get("big_five")
        or {}
    )
    return personality if isinstance(personality, dict) else {}


def _safe_float_01(value: Any, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v:
        return default
    return max(0.0, min(1.0, v))


def compute_persona_behavior_temperature(
    profile: dict[str, Any] | None = None,
    identity_spec: dict[str, Any] | None = None,
    human_state: dict[str, Any] | None = None,
) -> float:
    """Tính nhiệt độ hành vi tất định trong dải [0.65, 0.95] theo Big Five & tâm sinh lý."""
    personality = _extract_personality_dict(profile, identity_spec)
    hs = human_state if isinstance(human_state, dict) else {}
    openness = _safe_float_01(personality.get("openness"), 0.5)
    neuroticism = _safe_float_01(personality.get("neuroticism"), 0.45)
    stress = _safe_float_01(hs.get("stress"), 0.25)
    fatigue = _safe_float_01(hs.get("fatigue"), 0.20)
    raw = 0.68 + 0.12 * openness + 0.08 * neuroticism + 0.05 * stress + 0.02 * fatigue
    return round(max(0.65, min(0.95, raw)), 3)


def _safe_int_pct(value: Any, default: int) -> int:
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(0, min(100, v))


def _infer_default_sentiment_metrics(emotion_tag: str) -> tuple[Literal["positive", "neutral", "negative"], int, int]:
    emo = str(emotion_tag or "focused").strip().lower()
    if emo in {"annoyed", "overwhelmed"}:
        return "negative", 18, 72
    if emo in {"hesitant", "skeptical"}:
        return "negative", 36, 42
    if emo in {"calm", "empathetic"}:
        return "positive", 72, 10
    return "neutral", 55, 18


def parse_subjective_decision_frame(
    raw_text: str,
    *,
    behavioral_lane: BehavioralLane,
    temperature_used: float | None = None,
) -> SubjectiveDecisionFrame:
    """Parse JSON thành SubjectiveDecisionFrame; fallback an toàn nếu LLM trả văn bản thuần."""
    txt = str(raw_text or "").strip()
    extracted = extract_json(txt) if txt else None
    parsed: Any = None
    if isinstance(extracted, str) and extracted.strip():
        try:
            parsed = json.loads(extracted)
        except Exception:
            parsed = None
    elif isinstance(extracted, dict):
        parsed = extracted
    if parsed is None and txt:
        try:
            maybe_dict = json.loads(txt)
            if isinstance(maybe_dict, dict):
                parsed = maybe_dict
        except Exception:
            parsed = None
    if isinstance(parsed, dict):
        raw_emo = str(parsed.get("emotion_tag") or "focused").strip().lower()
        emo: EmotionTag = raw_emo if raw_emo in _VALID_EMOTION_TAGS else "focused"  # type: ignore[assignment]
        raw_imp = str(parsed.get("chosen_impulse") or "act_direct").strip().lower()
        imp: SubjectiveImpulse = (
            raw_imp if raw_imp in _VALID_IMPULSES else "act_direct"  # type: ignore[assignment]
        )
        pat = _safe_float_01(parsed.get("patience_remaining"), 0.75)
        raw_contra = parsed.get("contradiction_triggered")
        contra = str(raw_contra).strip()[:240] if raw_contra not in (None, "", "null") else None
        voice = " ".join(str(parsed.get("inner_voice") or "").strip().split())[:420]
        if not voice and txt and not txt.startswith("{"):
            voice = " ".join(txt.split())[:400]
        raw_cat = str(parsed.get("activity_category") or "general").strip().lower()
        act_cat = raw_cat if raw_cat in _VALID_ACTIVITY_SET else "general"
        def_val, def_sat, def_frust = _infer_default_sentiment_metrics(emo)
        raw_val = str(parsed.get("sentiment_valence") or "").strip().lower()
        sat = _safe_int_pct(parsed.get("satisfaction_pct"), def_sat)
        frust = _safe_int_pct(parsed.get("frustration_pct"), def_frust)
        if raw_val in _VALID_SENTIMENT_VALENCES:
            val: Literal["positive", "neutral", "negative"] = raw_val  # type: ignore[assignment]
        elif frust >= 50 or sat <= 35:
            val = "negative"
        elif sat >= 65 and frust <= 25:
            val = "positive"
        else:
            val = def_val
        return SubjectiveDecisionFrame(
            emotion_tag=emo,
            patience_remaining=round(pat, 3),
            chosen_impulse=imp,
            contradiction_triggered=contra,
            inner_voice=voice,
            behavioral_lane=behavioral_lane,
            temperature_used=temperature_used,
            activity_category=act_cat,
            sentiment_valence=val,
            satisfaction_pct=sat,
            frustration_pct=frust,
        )
    clean_voice = " ".join(txt.split())[:400]
    return SubjectiveDecisionFrame(
        emotion_tag="focused",
        patience_remaining=0.75,
        chosen_impulse="act_direct",
        contradiction_triggered=None,
        inner_voice=clean_voice,
        behavioral_lane=behavioral_lane,
        temperature_used=temperature_used,
        activity_category="general",
        sentiment_valence="neutral",
        satisfaction_pct=55,
        frustration_pct=18,
    )


def render_subjective_impulse_directive(frame: SubjectiveDecisionFrame) -> str:
    """Biên dịch SubjectiveDecisionFrame thành chỉ thị ràng buộc hành động cho CPU (INV-H09)."""
    emo_vi_map = {
        "calm": "Bình tĩnh",
        "focused": "Tập trung",
        "hesitant": "Ngập ngừng / Dè dặt",
        "annoyed": "Sốt ruột / Khó chịu",
        "overwhelmed": "Quá tải / Căng thẳng",
        "skeptical": "Hoài nghi",
        "empathetic": "Đồng cảm",
    }
    emo_label = emo_vi_map.get(frame.emotion_tag, frame.emotion_tag)
    pat_pct = int(round(frame.patience_remaining * 100))
    header = (
        f"[Tâm thế hiện tại: {emo_label} | Kiên nhẫn còn {pat_pct}% | "
        f"Xung lực: {frame.chosen_impulse}]"
    )
    if frame.contradiction_triggered:
        header += f" (Chạm mâu thuẫn nội tại: {frame.contradiction_triggered})"
    voice = frame.inner_voice or "(Giữ phản ứng tự nhiên theo bối cảnh hiện tại.)"

    if frame.chosen_impulse in {"defer_later", "abandon_task"}:
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM (RÀNG BUỘC): Bạn đang chọn tạm hoãn hoặc dừng thao tác đang vấp lỗi "
            "trong lượt này. KHÔNG bấm thử lại liên tiếp màn hình Web đang lỗi; hãy ghi nhận lý do dừng, "
            "chăm sóc trạng thái (`perform_human_activity`) hoặc chuyển sang việc khác nhẹ hơn."
        )
    elif frame.chosen_impulse == "ask_colleague":
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM (RÀNG BUỘC): Bạn ưu tiên hỏi thăm đồng nghiệp/đầu mối đáng tin cậy "
            "(có `trust_score` cao nhất từ `observe_social_feed` qua `message_contact`/`talk_to_nearby`) "
            "hoặc `send_urban_message` trước khi nhắn kênh CSKH bên ngoài."
        )
    elif frame.chosen_impulse == "refuse_request":
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM (RÀNG BUỘC): Bạn chọn từ chối hoặc phản biện rõ ràng yêu cầu bất hợp lý "
            "theo đúng ranh giới nhân vật, không chiều lòng vô điều kiện."
        )
    elif frame.chosen_impulse == "hesitate_and_verify":
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM: Bạn đang thận trọng, muốn kiểm tra lại bài học/ký ức cũ (`recalled_actionable_lessons` "
            "hoặc `notes/`) trước khi thực hiện thao tác kế tiếp."
        )
    elif frame.chosen_impulse == "socialize_mundane":
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM: Bạn đang muốn trò chuyện ngắn đời thường (`socialize_mundane` qua `SocialFabricEnv` "
            "hoặc `observe_social_feed` xem `mundane_social_opportunities`) với đồng nghiệp/hàng xóm cùng khu vực "
            "để làm ấm quan hệ và giải tỏa trước khi xử lý việc kế tiếp."
        )
    elif frame.chosen_impulse == "ask_support":
        binding = (
            "QUYẾT ĐỊNH NỘI TÂM: Bạn thấy nên hỏi rõ kênh hỗ trợ nghiệp vụ thay vì tự đoán mò."
        )
    else:
        binding = "QUYẾT ĐỊNH NỘI TÂM: Bạn sẵn sàng xử lý trực tiếp đầu việc hiện tại với thái độ chân thực."

    return f"{header}\nTự nhủ: \"{voice}\"\n{binding}"


def build_behavioral_realism_system_directive(
    profile: dict[str, Any] | None = None,
    identity_spec: dict[str, Any] | None = None,
    human_state: dict[str, Any] | None = None,
) -> str:
    """Sinh chỉ dẫn chống RLHF quá ngoan ngoãn dựa 100% trên thông số cá thể thật.

    Không hardcode kịch bản hay tên bài test: tham số hóa hoàn toàn theo Big Five /
    phong cách xử lý xung đột / ngưỡng kiên nhẫn / niềm tin nền và mức căng thẳng
    hiện tại của nhân vật.
    """
    prof = profile if isinstance(profile, dict) else {}
    spec = identity_spec if isinstance(identity_spec, dict) else {}
    l1 = spec.get("l1") if isinstance(spec.get("l1"), dict) else {}
    hs = human_state if isinstance(human_state, dict) else {}

    personality = (
        l1.get("personality")
        or prof.get("personality")
        or prof.get("big_five")
        or {}
    )
    if not isinstance(personality, dict):
        personality = {}

    agreeableness = float(personality.get("agreeableness", 0.5) or 0.5)
    neuroticism = float(personality.get("neuroticism", 0.45) or 0.45)
    conscientiousness = float(personality.get("conscientiousness", 0.55) or 0.55)
    conflict_style = str(
        l1.get("conflict_style")
        or prof.get("conflict_style")
        or "balanced"
    ).strip()
    trust_baseline = float(l1.get("trust_baseline", 0.50) or 0.50)

    stress = float(hs.get("stress", 0.25) or 0.25)
    fatigue = float(hs.get("fatigue", 0.20) or 0.20)

    stance_hints: list[str] = []
    if agreeableness < 0.45 or stress >= 0.65:
        stance_hints.append(
            "Không tự động chiều lòng hay xin lỗi vô điều kiện; sẵn sàng phản đối, từ chối yêu cầu vô lý hoặc yêu cầu làm rõ rành mạch."
        )
    elif agreeableness > 0.72:
        stance_hints.append(
            "Lịch sự nhưng vẫn giữ ranh giới thực tế của vai trò và thời gian, không hứa suông khi điều kiện không cho phép."
        )
    else:
        stance_hints.append(
            "Đánh giá có điều kiện theo công bằng và kinh nghiệm riêng, cân nhắc giữa hợp tác và tự bảo vệ quyền lợi."
        )

    if stress >= 0.68 or fatigue >= 0.68 or neuroticism >= 0.65:
        stance_hints.append(
            f"Trạng thái tâm sinh lý hiện tại đang căng/mệt (stress={stress:.2f}, fatigue={fatigue:.2f}); "
            "khi gặp lỗi giao diện hoặc quy trình rườm rà sẽ tỏ rõ sốt ruột, hoài nghi hoặc dừng/chuyển kênh hỗ trợ thay vì thử lại máy móc."
        )

    if trust_baseline < 0.42:
        stance_hints.append(
            "Xu hướng thận trọng và dè chừng với lời hứa chưa kiểm chứng; đòi hỏi bằng chứng hoặc quy đổi rõ ràng."
        )

    if conscientiousness < 0.45:
        stance_hints.append(
            "Có thể cân nhắc bỏ qua bước rườm rà nếu thấy bất tiện hơn giá trị nhận được."
        )

    iss_raw = prof.get("identity_spec") if isinstance(prof.get("identity_spec"), dict) else {}
    l0_raw = iss_raw.get("l0") if isinstance(iss_raw.get("l0"), dict) else {}
    be_traits = l0_raw.get("behavioral_economics") or prof.get("behavioral_economics")
    be_block = render_behavioral_framing_block(be_traits, language="vi")
    joined_hints = " ".join(stance_hints)
    return (
        "<anti_rlhf_behavioral_calibration>\n"
        f"Vai trò thực thể: {prof.get('role_title') or prof.get('occupation') or 'Người tham gia thực tế'} | "
        f"Phong cách xung đột: {conflict_style} | "
        f"Agreeableness={agreeableness:.2f}, Stress={stress:.2f}, Fatigue={fatigue:.2f}, Trust={trust_baseline:.2f}.\n"
        f"{joined_hints}\n"
        + (f"{be_block}\n" if be_block else "")
        + "TUYỆT ĐỐI tránh thái độ trợ lý AI chiều khách vô hạn (Hội chứng Isabella) và tránh tối ưu ích kỷ thuần túy phi nhân tính khi văn cảnh đòi hỏi công bằng/cảm xúc người thật.\n"
        "</anti_rlhf_behavioral_calibration>"
    )


class DualModelRouter:
    """Bộ điều phối hai tuyến CPU (Tool/Code) ↔ GPU (Behavioral Simulation)."""

    def __init__(
        self,
        *,
        default_client: Any,
        behavior_client: Any | None = None,
        coder_client: Any | None = None,
        enable_dual_model_behavior: bool = True,
        allow_calibrated_fallback: bool = False,
        default_model_name: str | None = None,
        behavior_model_name: str | None = None,
        behavior_temperature: float | None = None,
    ) -> None:
        self.default_client = default_client
        self.behavior_client = behavior_client
        self.coder_client = coder_client
        self.enable_dual_model_behavior = bool(enable_dual_model_behavior)
        self.allow_calibrated_fallback = bool(allow_calibrated_fallback)
        self.default_model_name = default_model_name or getattr(
            default_client, "model_name", None
        )
        self.behavior_model_name = behavior_model_name or getattr(
            behavior_client, "model_name", None
        )
        self.behavior_temperature = (
            behavior_temperature
            if behavior_temperature is not None
            else get_behavior_llm_temperature()
        )

    @property
    def is_behavior_active(self) -> bool:
        """True khi Dual-Model được bật VÀ có client GPU behavior riêng."""
        return bool(self.enable_dual_model_behavior and self.behavior_client is not None)

    @property
    def behavioral_lane(self) -> BehavioralLane:
        """Phân loại tuyến hành vi trung thực: dedicated_gpu | calibrated_fallback | disabled."""
        if self.is_behavior_active:
            return "dedicated_gpu"
        if (
            self.enable_dual_model_behavior
            and self.allow_calibrated_fallback
            and self.default_client is not None
        ):
            return "calibrated_fallback"
        return "disabled"

    @property
    def can_synthesize_subjective_stance(self) -> bool:
        """True khi được phép tổng hợp SubjectiveDecisionFrame (GPU riêng hoặc hiệu chuẩn dự phòng)."""
        return self.behavioral_lane != "disabled"

    def resolve(
        self,
        task_type: str = "react_tool_execution",
        explicit_role: LLMRole | None = None,
    ) -> ResolvedLLMTarget:
        """Chọn tuyến LLM chuẩn xác cho ``task_type``."""
        tt = str(task_type or "react_tool_execution").strip().lower()
        lane = self.behavioral_lane

        if explicit_role == "coder" and self.coder_client is not None:
            return ResolvedLLMTarget(
                role="coder",
                client=self.coder_client,
                model_name=getattr(self.coder_client, "model_name", None),
                dual_model_active=self.is_behavior_active,
                fallback_used=False,
                task_type=tt,
                recommended_temperature=None,
                behavioral_lane=lane,
            )

        # CPU tool / code lanes must NEVER use GPU behavior model.
        if tt in CPU_TASK_TYPES or explicit_role == "default":
            return ResolvedLLMTarget(
                role="default",
                client=self.default_client,
                model_name=self.default_model_name,
                dual_model_active=self.is_behavior_active,
                fallback_used=False,
                task_type=tt,
                recommended_temperature=None,
                behavioral_lane=lane,
            )

        if tt in GPU_BEHAVIOR_TASK_TYPES or explicit_role == "behavior":
            if self.is_behavior_active:
                return ResolvedLLMTarget(
                    role="behavior",
                    client=self.behavior_client,
                    model_name=self.behavior_model_name,
                    dual_model_active=True,
                    fallback_used=False,
                    task_type=tt,
                    recommended_temperature=self.behavior_temperature,
                    behavioral_lane="dedicated_gpu",
                )
            return ResolvedLLMTarget(
                role="default",
                client=self.default_client,
                model_name=self.default_model_name,
                dual_model_active=False,
                fallback_used=True,
                task_type=tt,
                recommended_temperature=(
                    self.behavior_temperature if lane == "calibrated_fallback" else None
                ),
                behavioral_lane=lane,
            )

        return ResolvedLLMTarget(
            role="default",
            client=self.default_client,
            model_name=self.default_model_name,
            dual_model_active=self.is_behavior_active,
            fallback_used=False,
            task_type=tt,
            recommended_temperature=None,
            behavioral_lane=lane,
        )

    async def acompletion(
        self,
        task_type: str,
        messages: list[dict[str, Any]],
        *,
        trace_span_fn: Callable[..., Any] | None = None,
        explicit_role: LLMRole | None = None,
        record_usage_fn: Callable[[Any, Any], None] | None = None,
        **kwargs: Any,
    ) -> tuple[Any, ResolvedLLMTarget]:
        """Thực thi LLM completion qua tuyến đã định tuyến và phát trace span ``llm_role``."""
        target = self.resolve(task_type, explicit_role=explicit_role)
        assert target.client is not None, f"LLM client not bound for role={target.role}"

        call_kwargs = dict(kwargs)
        if (
            (target.role == "behavior" or target.behavioral_lane == "calibrated_fallback")
            and target.recommended_temperature is not None
            and "temperature" not in call_kwargs
        ):
            call_kwargs["temperature"] = target.recommended_temperature

        effective_lane = (
            "cpu_tool"
            if (target.role in {"default", "coder"} and target.task_type in CPU_TASK_TYPES)
            else target.behavioral_lane
        )
        attrs = {
            "operation.type": "llm",
            "llm.role": target.role,
            "llm_role": target.role,
            "llm.model": target.model_name or "",
            "llm.task_type": target.task_type,
            "llm.dual_model_active": target.dual_model_active,
            "llm.fallback_used": target.fallback_used,
            "llm.behavioral_lane": effective_lane,
            "input.message_count": len(messages),
        }

        async def _invoke() -> Any:
            return await target.client.call(
                model=target.model_name,
                messages=messages,
                **call_kwargs,
            )

        if trace_span_fn is not None:
            with trace_span_fn("llm.completion", attributes=attrs) as span:
                resp = await _invoke()
                if record_usage_fn is not None:
                    try:
                        record_usage_fn(span, resp)
                    except Exception:
                        pass
                return resp, target

        resp = await _invoke()
        return resp, target


@dataclass(frozen=True)
class FastReactionBudget:
    """Ngân sách phản xạ nhanh tại Showroom (Phase 5, WI-11, AC-10): VFX <= 200ms, phản xạ đầu tiên <= 1.5s."""

    max_latency_ms: int = 1200
    max_tokens: int = 160
    max_cost_usd_per_shock: float = 0.02
    radius_pct: float = 28.0


def build_fast_showroom_reaction(
    *,
    shock_kind: str,
    shock_label: str,
    target_zone: str,
    epicenter_xy: tuple[float, float],
    agents: list[dict[str, Any]],
    budget: FastReactionBudget | None = None,
) -> dict[str, Any]:
    """Tổng hợp phản xạ hành vi tức thì trong bán kính cú sốc (0% thần giao cách cảm ngoài vùng, UNVERIFIED_EXPLORATORY)."""
    cfg = budget or FastReactionBudget()
    ex, ey = float(epicenter_xy[0]), float(epicenter_xy[1])
    sk = str(shock_kind or "hazard_alert").lower()

    reacted: list[dict[str, Any]] = []
    unaffected_ids: list[int] = []

    for ag in agents:
        aid = int(ag.get("agent_id", 0))
        ax = float(ag.get("x_pct", 50.0))
        ay = float(ag.get("y_pct", 50.0))
        zkey = str(ag.get("zone_key") or "")
        dist = ((ax - ex) ** 2 + (ay - ey) ** 2) ** 0.5
        in_radius = (zkey == target_zone) or (dist <= cfg.radius_pct)
        if not in_radius:
            unaffected_ids.append(aid)
            continue

        role_code = str(ag.get("role_code") or "").upper()
        full_name = str(ag.get("full_name") or f"Nhân vật #{aid}")
        is_ops = any(k in role_code for k in ("ENG", "SEC", "MGR", "TECH", "BQL", "OPS", "RECEP"))

        if "flood" in sk:
            impulse = "act_direct" if is_ops else "hesitate_and_verify"
            speech = (
                f"Phát hiện {shock_label} tại {target_zone}! Kích hoạt bơm thoát nước & phân luồng ngay."
                if is_ops
                else f"Nước đang dâng ở khu vực {target_zone}, cần rời khỏi hầm ngay!"
            )
        elif "fire" in sk:
            impulse = "act_direct" if is_ops else "abandon_task"
            speech = (
                f"Báo động {shock_label}! Mang bình chữa cháy tới {target_zone} và hướng dẫn sơ tán."
                if is_ops
                else f"Có khói/lửa tại {target_zone}, di chuyển khẩn ra lối thoát hiểm!"
            )
        elif "broken" in sk or "barrier" in sk:
            impulse = "act_direct" if is_ops else "ask_support"
            speech = (
                f"Barie/thiết bị gặp sự cố ({shock_label})! Ra kiểm tra hiện trường và mở luồng tay."
                if is_ops
                else f"Lối ra bị kẹt do {shock_label}, tôi cần liên hệ bảo vệ hỗ trợ."
            )
        else:
            impulse = "act_direct" if is_ops else "ask_colleague"
            speech = (
                f"Ghi nhận {shock_label} tại {target_zone}, triển khai quy trình ứng phó tại chỗ."
                if is_ops
                else f"Khu vực {target_zone} vừa xảy ra {shock_label}, mọi người cẩn thận!"
            )

        reacted.append(
            {
                "agent_id": aid,
                "full_name": full_name,
                "role_code": role_code or "RESIDENT",
                "zone_key": zkey,
                "distance_pct": round(dist, 1),
                "emotion_tag": "focused" if is_ops else "overwhelmed",
                "chosen_impulse": impulse,
                "speech": speech,
                "lane": "fast_reaction_budget",
            }
        )

    return {
        "calibration_label": "UNVERIFIED_EXPLORATORY",
        "budget": {
            "max_latency_ms": cfg.max_latency_ms,
            "max_tokens": cfg.max_tokens,
            "max_cost_usd_per_shock": cfg.max_cost_usd_per_shock,
            "radius_pct": cfg.radius_pct,
        },
        "reacted_agents": reacted[:12],
        "unaffected_count": len(unaffected_ids),
        "zero_telepathy_enforced": True,
    }

