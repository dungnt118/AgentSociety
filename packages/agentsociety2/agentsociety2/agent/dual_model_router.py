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

from dataclasses import dataclass
from typing import Any, Callable, Literal

from agentsociety2.config.config import get_behavior_llm_temperature
from agentsociety2.logger import get_logger

logger = get_logger()

LLMRole = Literal["default", "coder", "behavior", "embedding"]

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

    joined_hints = " ".join(stance_hints)
    return (
        "<anti_rlhf_behavioral_calibration>\n"
        f"Vai trò thực thể: {prof.get('role_title') or prof.get('occupation') or 'Người tham gia thực tế'} | "
        f"Phong cách xung đột: {conflict_style} | "
        f"Agreeableness={agreeableness:.2f}, Stress={stress:.2f}, Fatigue={fatigue:.2f}, Trust={trust_baseline:.2f}.\n"
        f"{joined_hints}\n"
        "TUYỆT ĐỐI tránh thái độ trợ lý AI chiều khách vô hạn (Hội chứng Isabella) và tránh tối ưu ích kỷ thuần túy phi nhân tính khi văn cảnh đòi hỏi công bằng/cảm xúc người thật.\n"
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
        default_model_name: str | None = None,
        behavior_model_name: str | None = None,
        behavior_temperature: float | None = None,
    ) -> None:
        self.default_client = default_client
        self.behavior_client = behavior_client
        self.coder_client = coder_client
        self.enable_dual_model_behavior = bool(enable_dual_model_behavior)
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

    def resolve(
        self,
        task_type: str = "react_tool_execution",
        explicit_role: LLMRole | None = None,
    ) -> ResolvedLLMTarget:
        """Chọn tuyến LLM chuẩn xác cho ``task_type``."""
        tt = str(task_type or "react_tool_execution").strip().lower()

        if explicit_role == "coder" and self.coder_client is not None:
            return ResolvedLLMTarget(
                role="coder",
                client=self.coder_client,
                model_name=getattr(self.coder_client, "model_name", None),
                dual_model_active=self.is_behavior_active,
                fallback_used=False,
                task_type=tt,
                recommended_temperature=None,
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
                )
            return ResolvedLLMTarget(
                role="default",
                client=self.default_client,
                model_name=self.default_model_name,
                dual_model_active=False,
                fallback_used=True,
                task_type=tt,
                recommended_temperature=None,
            )

        return ResolvedLLMTarget(
            role="default",
            client=self.default_client,
            model_name=self.default_model_name,
            dual_model_active=self.is_behavior_active,
            fallback_used=False,
            task_type=tt,
            recommended_temperature=None,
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
            target.role == "behavior"
            and target.recommended_temperature is not None
            and "temperature" not in call_kwargs
        ):
            call_kwargs["temperature"] = target.recommended_temperature

        attrs = {
            "operation.type": "llm",
            "llm.role": target.role,
            "llm_role": target.role,
            "llm.model": target.model_name or "",
            "llm.task_type": target.task_type,
            "llm.dual_model_active": target.dual_model_active,
            "llm.fallback_used": target.fallback_used,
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
