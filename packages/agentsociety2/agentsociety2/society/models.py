"""Pydantic models for AgentSociety2 experiment configuration validation"""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

__all__ = [
    "AgentConfig",
    "AskStep",
    "CodeGenRouterConfig",
    "EnvModuleConfig",
    "InitConfig",
    "InterveneStep",
    "QuestionItem",
    "QuestionnaireStep",
    "RunStep",
    "StepUnion",
    "StepsConfig",
]


class EnvModuleConfig(BaseModel):
    """环境模块配置模型"""

    module_type: str = Field(..., description="环境模块类型")
    kwargs: dict[str, Any] = Field(
        default_factory=dict, description="环境模块初始化参数"
    )


class AgentConfig(BaseModel):
    """Agent配置模型，匹配``init_config.json``中的格式"""

    agent_id: int = Field(..., description="Agent的唯一ID")
    agent_type: str = Field(..., description="Agent类型")
    kwargs: dict[str, Any] = Field(
        ..., description="Agent初始化参数，包含id、profile等所有参数"
    )

    @field_validator("kwargs")
    @classmethod
    def validate_kwargs(cls, v: dict[str, Any]) -> dict[str, Any]:
        """验证kwargs中必须包含id字段"""
        if "id" not in v:
            raise ValueError("kwargs must contain 'id' field")
        return v


class CodeGenRouterConfig(BaseModel):
    """CodeGenRouter 配置模型"""

    final_summary_enabled: bool = Field(
        False,
        description=(
            "是否启用 ask 最终 summary。默认关闭:启用时每次 env ask 都会"
            "额外产生一次 LLM summary 调用(实测占调用总数 ~40%),"
            "关闭后由确定性拼装生成最终应答。"
        ),
    )


class InitConfig(BaseModel):
    """初始化配置文件模型"""

    env_modules: list[EnvModuleConfig] = Field(
        ..., min_length=1, description="环境模块列表"
    )
    agents: list[AgentConfig] = Field(..., min_length=1, description="Agent列表")
    codegen_router: CodeGenRouterConfig = Field(
        default_factory=CodeGenRouterConfig,
        description="CodeGenRouter 配置",
    )
    router_type: Literal["codegen", "react"] = Field(
        "codegen",
        description="环境路由器实现：codegen（默认）或 react（适合 Web UI 交互）",
    )
    max_cost_usd: float | None = Field(
        None,
        gt=0,
        description="可选单次运行预算上限（USD），超出后在 tick 边界自动 Pause",
    )
    agent_failure_policy: Literal["fail_fast", "degrade"] = Field(
        "fail_fast",
        description="单步 agent 异常策略：fail_fast（默认，立即抛错中断）或 degrade（记录 step_failed 并按阈值 auto-Pause）",
    )
    max_tick_failure_ratio: float = Field(
        0.20,
        gt=0.0,
        le=1.0,
        description="degrade 模式下单 tick 错误率超过此阈值时 auto-Pause",
    )
    consecutive_failure_ratio: float = Field(
        0.10,
        gt=0.0,
        le=1.0,
        description="degrade 模式下连续错误 tick 判定比例",
    )
    max_consecutive_degraded_ticks: int = Field(
        3,
        ge=1,
        description="连续超过 consecutive_failure_ratio 的 tick 数达到此上限时 auto-Pause",
    )


class RunStep(BaseModel):
    """运行指定步数或截止时间的步骤"""

    type: Literal["run"] = Field("run", description="步骤类型")
    num_steps: int | None = Field(None, gt=0, description="运行的步数上限")
    tick: int = Field(1, gt=0, description="每步的时间间隔（秒）")
    adaptive_tick: bool = Field(
        False, description="是否启用自适应步长（白天/夜间睡眠/活跃事件）"
    )
    fractal_clock: bool = Field(
        False,
        description="Bật điều tốc Thời gian Fractal theo sự kiện nóng/tĩnh/hạ cánh (Wave H2)",
    )
    max_drainage_steps: int = Field(
        0,
        ge=0,
        le=10,
        description="Số bước hạ cánh tối đa cuối Run để giải quyết phiếu/lời hứa treo (Drainage Window)",
    )
    day_tick_seconds: int = Field(300, gt=0, description="白天常规步长（秒）")
    night_tick_seconds: int = Field(1800, gt=0, description="夜间睡眠步长（秒）")
    event_tick_seconds: int = Field(120, gt=0, description="事件/灾害活跃步长（秒）")
    fractal_hot_stress_threshold: float = Field(
        0.72,
        ge=0.4,
        le=0.95,
        description="Ngưỡng stress kích hoạt chế độ fractal_hot (tùy chỉnh qua HumanityMechanicsConfig)",
    )
    night_start_hour: int = Field(22, ge=0, le=23)
    night_end_hour: int = Field(6, ge=0, le=23)
    end_sim_time: datetime | None = Field(
        None, description="可选结束仿真时间（用于自适应步长与 sim-time resume）"
    )
    max_steps: int | None = Field(
        None, gt=0, description="自适应模式下最多步数保护上限"
    )

    @model_validator(mode="after")
    def _validate_horizon(self) -> "RunStep":
        if self.num_steps is None and self.end_sim_time is None:
            raise ValueError("RunStep requires num_steps or end_sim_time")
        return self


class AskStep(BaseModel):
    """提问步骤"""

    type: Literal["ask"] = Field("ask", description="步骤类型")
    question: str = Field(..., min_length=1, description="要提问的问题")


class InterveneStep(BaseModel):
    """干预步骤"""

    type: Literal["intervene"] = Field("intervene", description="步骤类型")
    instruction: str = Field(..., min_length=1, description="干预指令")


class QuestionItem(BaseModel):
    """单道问卷题目配置。"""

    id: str = Field(..., min_length=1, description="题目唯一标识")
    prompt: str = Field(..., min_length=1, description="题目提示文本")
    response_type: Literal["text", "integer", "float", "choice", "json"] = Field(
        "text",
        description="回答类型",
    )
    choices: list[str] = Field(default_factory=list, validate_default=True, description="choice 题型可选项")

    @field_validator("choices")
    @classmethod
    def validate_choices(cls, value: list[str]) -> list[str]:
        cleaned = [str(item).strip() for item in value if str(item).strip()]
        return cleaned

    @field_validator("choices")
    @classmethod
    def validate_choice_question(cls, value: list[str], info) -> list[str]:
        if info.data.get("response_type") == "choice" and not value:
            raise ValueError("choices are required when response_type='choice'")
        return value


class QuestionnaireStep(BaseModel):
    """问卷步骤。"""

    type: Literal["questionnaire"] = Field("questionnaire", description="步骤类型")
    questionnaire_id: str = Field(..., min_length=1, description="问卷唯一标识")
    title: str | None = Field(None, description="问卷标题")
    description: str | None = Field(None, description="问卷说明")
    target_agent_ids: list[int] | None = Field(
        None,
        description="目标 Agent ID 列表；为空时发给全部 Agent",
    )
    allow_env_tools: bool = Field(
        True,
        description="是否允许答卷过程中调用环境交互工具（ask_env / env:*）。",
    )
    retry_on_parse_error: bool = Field(
        False,
        description="JSON/choice 解析失败时是否自动重试一次纠错。",
    )
    questions: list[QuestionItem] = Field(..., min_length=1, description="题目列表")


class WhisperStep(BaseModel):
    """Can thiệp thì thầm nội tâm phản thực tế (Gate G4 — INV-H07)."""

    type: Literal["whisper"] = Field("whisper", description="步骤类型")
    target_agent_ids: list[int] | None = Field(
        None, description="Danh sách agent_id nhận thì thầm; None = toàn bộ agent"
    )
    thought: str = Field(..., min_length=1, description="Nội dung suy nghĩ nội tâm")
    poignancy: float = Field(0.85, ge=0.0, le=1.0, description="Độ nổi bật ký ức")
    branch_label: str | None = Field(None, description="Nhãn nhánh phản thực tế")


StepUnion = RunStep | AskStep | InterveneStep | QuestionnaireStep | WhisperStep


class StepsConfig(BaseModel):
    """Steps.yaml配置文件模型"""

    start_t: str = Field(..., description="仿真开始时间（ISO格式）")
    steps: list[StepUnion] = Field(..., min_length=1, description="步骤列表")

    @field_validator("start_t", mode="before")
    @classmethod
    def validate_start_t(cls, v: Any) -> str:
        """验证开始时间格式"""
        if isinstance(v, datetime):
            return v.isoformat()
        if not isinstance(v, str):
            raise ValueError("start_t must be an ISO timestamp")
        try:
            datetime.fromisoformat(v)
        except ValueError:
            raise ValueError(f"Invalid ISO datetime format: {v}") from None
        return v
