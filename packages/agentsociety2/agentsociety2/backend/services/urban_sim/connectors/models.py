"""Pydantic models, preset catalog, and access-selector helpers for UrbanSim external connectors."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

ConnectorType = Literal["REST", "MCP", "FEED", "ATLAS_PRESET"]
AuthType = Literal["NONE", "API_KEY_HEADER", "BEARER", "BASIC"]
TrustLevel = Literal["TRUSTED_GUIDANCE", "UNTRUSTED"]
CacheMode = Literal["live", "record", "replay", "frozen"]
OperationMode = Literal["READ", "WRITE"]
TranslatorMode = Literal["NONE", "TEMPLATE", "LLM"]
FeedMode = Literal["snapshot", "historical_series", "live"]

_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{1,47}$")


def normalize_connector_key(raw: str) -> str:
    """Chuẩn hóa và kiểm tra định dạng ``connector_key`` (``a-z0-9_-``, bắt đầu bằng chữ cái)."""
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", str(raw or "").strip().lower()).strip("_-")
    if not cleaned or not _KEY_RE.match(cleaned):
        raise ValueError(
            "connector_key không hợp lệ: phải dài 2-48 ký tự, bắt đầu bằng chữ cái thường [a-z] và chỉ gồm [a-z0-9_-]."
        )
    return cleaned


class ConnectorOperationSpec(BaseModel):
    """Đặc tả một thao tác (operation) trên Connector bên ngoài."""

    op_name: str = Field(..., min_length=1, max_length=64)
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"] = "POST"
    path_template: str = ""
    mode: OperationMode = "READ"
    description: str = ""
    headers_template: dict[str, str] = Field(default_factory=dict)
    query_template: dict[str, str] = Field(default_factory=dict)
    body_template: str | dict[str, Any] | None = None
    response_mapping: dict[str, str] = Field(default_factory=dict)
    required_fields: list[str] = Field(default_factory=list)
    translator_mode: TranslatorMode = "TEMPLATE"
    translator_template: str = ""
    async_dispatch_after_sec: float = 0.0
    attach_screenshot_support: bool = False
    session_key_field: str | None = None
    session_id_jmespath: str | None = None
    wallet_amount_field: str | None = None
    allow_any_authorized_caller: bool = False


class ConnectorAccessSelector(BaseModel):
    """Quy tắc chọn lọc Persona được phép nhìn thấy và gọi Connector."""

    group_types: list[str] = Field(default_factory=list)
    role_codes: list[str] = Field(default_factory=list)
    software_access_only: bool = False
    agent_ids: list[int] = Field(default_factory=list)
    write_allowlist_agent_ids: list[int] = Field(default_factory=list)
    write_max_per_sim_hour: int = Field(default=4, ge=1, le=60)


class ConnectorFeedConfig(BaseModel):
    """Cấu hình nguồn dữ liệu FEED (snapshot đầu Run / chuỗi lịch sử theo sim-time / live)."""

    mode: FeedMode = "snapshot"
    snapshot_data: dict[str, Any] | list[Any] | None = None
    historical_series: list[dict[str, Any]] = Field(default_factory=list)
    poll_interval_sim_minutes: int = Field(default=30, ge=1, le=1440)
    info_channels: list[str] = Field(default_factory=list)
    source_label: str = ""


class ConnectorRuntimeSpec(BaseModel):
    """Cấu hình runtime an toàn của 1 Connector đưa vào ``init_config.json`` (KHÔNG chứa secret)."""

    connector_key: str
    name: str
    description: str = ""
    connector_type: ConnectorType = "REST"
    preset_id: str | None = None
    base_url: str
    allowed_hosts: list[str] = Field(default_factory=list)
    auth_type: AuthType = "NONE"
    auth_header_name: str = "X-API-KEY"
    trust_level: TrustLevel = "UNTRUSTED"
    cache_mode: CacheMode = "live"
    operations: list[ConnectorOperationSpec] = Field(default_factory=list)
    access_selector: ConnectorAccessSelector = Field(default_factory=ConnectorAccessSelector)
    mcp_manifest_hash: str | None = None
    feed_config: ConnectorFeedConfig | None = None
    timeout_seconds: float = 30.0
    max_concurrency: int = 3
    quota_per_min: int = 25
    max_calls_per_sim_hour: int = 12
    max_response_bytes: int = 2_097_152
    qa_protocol_mode: Literal["auto", "sync", "async_sse"] = "auto"
    bypass_cache: bool = False
    enabled: bool = True
    actor_persona: str = "END_USER"
    source_mode: str = "FEDERATED_AUTO"
    attach_screenshot_on_ask: bool = False


def persona_matches_access_selector(
    persona: dict[str, Any],
    selector: dict[str, Any] | ConnectorAccessSelector | None,
) -> bool:
    """Kiểm tra một Persona có khớp bộ lọc ``access_selector`` của Connector hay không."""
    if selector is None:
        return True
    sel = (
        selector.model_dump()
        if isinstance(selector, ConnectorAccessSelector)
        else (selector if isinstance(selector, dict) else {})
    )
    if sel.get("software_access_only") and not bool(persona.get("software_access_enabled")):
        return False

    raw_agent_ids = sel.get("agent_ids") or []
    if raw_agent_ids:
        aid = persona.get("agent_id", persona.get("id"))
        if aid is None or int(aid) not in {int(x) for x in raw_agent_ids}:
            return False

    raw_groups = [str(g).strip().upper() for g in (sel.get("group_types") or []) if str(g).strip()]
    if raw_groups:
        pg = str(persona.get("group_type") or "").strip().upper()
        if pg not in raw_groups:
            return False

    raw_roles = [str(r).strip().upper() for r in (sel.get("role_codes") or []) if str(r).strip()]
    if raw_roles:
        pr = str(persona.get("role_code") or "").strip().upper()
        if pr not in raw_roles:
            return False

    return True


def parse_json_list(raw: str | list[Any] | None) -> list[Any]:
    if isinstance(raw, list):
        return list(raw)
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def parse_json_dict(raw: str | dict[str, Any] | None) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


CONNECTOR_PRESETS: dict[str, dict[str, Any]] = {
    "evidence_atlas": {
        "preset_id": "evidence_atlas",
        "connector_key": "evidence_atlas",
        "name": "CSKH EvidenceAtlas (Trusted Preset)",
        "description": "Cổng hỏi đáp quy trình & hỗ trợ CSKH nội bộ (chế độ preset v3 trên ExternalChannelGatewayEnv).",
        "connector_type": "ATLAS_PRESET",
        "base_url": "https://atlas.demego.vn",
        "allowed_hosts": [],
        "auth_type": "API_KEY_HEADER",
        "auth_header_name": "X-API-KEY",
        "trust_level": "TRUSTED_GUIDANCE",
        "cache_mode": "live",
        "timeout_seconds": 150.0,
        "max_concurrency": 3,
        "quota_per_min": 25,
        "max_calls_per_sim_hour": 10,
        "max_response_bytes": 2_097_152,
        "qa_protocol_mode": "auto",
        "bypass_cache": False,
        "access_selector": {
            "group_types": [],
            "role_codes": [],
            "software_access_only": True,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 10,
        },
        "operations": [
            {
                "op_name": "ask_support",
                "method": "POST",
                "path_template": "/api/v1/project/qa-bot/ask",
                "mode": "READ",
                "description": "Nhắn hỏi Đội ngũ hỗ trợ / CSKH Thần Nông về cách thao tác hoặc quy trình nghiệp vụ.",
                "headers_template": {"Content-Type": "application/json"},
                "query_template": {},
                "body_template": {
                    "question": "{{ args.question }}",
                    "actor_persona": "END_USER",
                    "source_mode": "FEDERATED_AUTO",
                },
                "response_mapping": {
                    "answer": "assistant_message.question_or_answer_markdown || assistant_message.content || answer",
                    "bot_session_id": "bot_session_id",
                    "assistant_message_id": "assistant_message_id",
                },
                "required_fields": ["answer"],
                "translator_mode": "NONE",
                "translator_template": "",
                "async_dispatch_after_sec": 6.0,
                "attach_screenshot_support": True,
                "session_key_field": "bot_session_id",
                "session_id_jmespath": "bot_session_id",
            },
            {
                "op_name": "rate_answer",
                "method": "POST",
                "path_template": "/api/v1/project/agent-messages/feedback",
                "mode": "WRITE",
                "description": "Gửi đánh giá LIKE/DISLIKE câu trả lời CSKH về EvidenceAtlas.",
                "headers_template": {"Content-Type": "application/json"},
                "query_template": {},
                "body_template": {
                    "message_id": "{{ args.message_id }}",
                    "session_id": "{{ args.session_id or session.bot_session_id or '' }}",
                    "vote": "{{ args.vote or 'LIKE' }}",
                    "reason": "{{ args.reason or '' }}",
                    "category": "{{ args.category or 'OTHER' }}",
                    "source_kind": "QA_BOT",
                },
                "response_mapping": {"status": "status"},
                "required_fields": [],
                "translator_mode": "NONE",
                "allow_any_authorized_caller": True,
            },
        ],
    },
    "ragflow_qa": {
        "preset_id": "ragflow_qa",
        "connector_key": "ragflow_qa",
        "name": "RagFlow / Kho Tri thức Ngoài (REST)",
        "description": "Tra cứu hỏi đáp từ dịch vụ RagFlow hoặc API tài liệu ngoài (mặc định UNTRUSTED + Taint Tracking).",
        "connector_type": "REST",
        "base_url": "https://ragflow.example.com",
        "allowed_hosts": [],
        "auth_type": "BEARER",
        "auth_header_name": "Authorization",
        "trust_level": "UNTRUSTED",
        "cache_mode": "live",
        "timeout_seconds": 30.0,
        "max_concurrency": 3,
        "quota_per_min": 20,
        "max_calls_per_sim_hour": 12,
        "max_response_bytes": 2_097_152,
        "access_selector": {
            "group_types": [],
            "role_codes": [],
            "software_access_only": False,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 2,
        },
        "operations": [
            {
                "op_name": "search_kb",
                "method": "POST",
                "path_template": "/api/v1/retrieval/ask",
                "mode": "READ",
                "description": "Tra cứu thông tin/quy định từ kho tri thức bên ngoài.",
                "headers_template": {"Content-Type": "application/json"},
                "query_template": {},
                "body_template": {
                    "question": "{{ args.question }}",
                    "top_k": "{{ args.top_k or 5 }}",
                },
                "response_mapping": {
                    "answer": "data.answer || answer",
                    "citations": "data.citations || citations",
                },
                "required_fields": ["answer"],
                "translator_mode": "TEMPLATE",
                "translator_template": "Kết quả tra cứu từ tài liệu ngoài: {{ mapped.answer }}",
            }
        ],
    },
    "generic_rest": {
        "preset_id": "generic_rest",
        "connector_key": "custom_rest_api",
        "name": "REST API Tùy biến",
        "description": "Kết nối tới bất kỳ dịch vụ REST API nào bằng Jinja2 sandbox request + JMESPath response mapping.",
        "connector_type": "REST",
        "base_url": "https://api.example.com",
        "allowed_hosts": [],
        "auth_type": "NONE",
        "auth_header_name": "X-API-KEY",
        "trust_level": "UNTRUSTED",
        "cache_mode": "live",
        "timeout_seconds": 25.0,
        "max_concurrency": 3,
        "quota_per_min": 20,
        "max_calls_per_sim_hour": 12,
        "max_response_bytes": 2_097_152,
        "access_selector": {
            "group_types": [],
            "role_codes": [],
            "software_access_only": False,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 4,
        },
        "operations": [
            {
                "op_name": "query",
                "method": "GET",
                "path_template": "/v1/items",
                "mode": "READ",
                "description": "Truy vấn dữ liệu từ endpoint REST.",
                "headers_template": {},
                "query_template": {"q": "{{ args.q or '' }}"},
                "body_template": None,
                "response_mapping": {
                    "summary": "summary || message",
                    "price_vnd": "price_vnd",
                },
                "required_fields": ["summary"],
                "translator_mode": "TEMPLATE",
                "translator_template": "{{ mapped.summary }}{% if mapped.price_vnd is not none %} (Giá: {{ mapped.price_vnd }}){% endif %}",
            }
        ],
    },
    "mcp_tool": {
        "preset_id": "mcp_tool",
        "connector_key": "external_mcp",
        "name": "MCP Server Tool (JSON-RPC + Manifest Pinning)",
        "description": "Gọi công cụ MCP bên ngoài qua JSON-RPC HTTP kèm kiểm tra SHA-256 manifest chống tool poisoning.",
        "connector_type": "MCP",
        "base_url": "https://mcp.example.com/rpc",
        "allowed_hosts": [],
        "auth_type": "BEARER",
        "auth_header_name": "Authorization",
        "trust_level": "UNTRUSTED",
        "cache_mode": "live",
        "timeout_seconds": 30.0,
        "max_concurrency": 2,
        "quota_per_min": 15,
        "max_calls_per_sim_hour": 10,
        "max_response_bytes": 2_097_152,
        "access_selector": {
            "group_types": [],
            "role_codes": [],
            "software_access_only": False,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 2,
        },
        "operations": [
            {
                "op_name": "invoke",
                "method": "POST",
                "path_template": "",
                "mode": "READ",
                "description": "Gọi MCP tool đã khai báo trong manifest.",
                "headers_template": {"Content-Type": "application/json"},
                "query_template": {},
                "body_template": None,
                "response_mapping": {"result": "result.content[0].text || result.text || result"},
                "required_fields": ["result"],
                "translator_mode": "TEMPLATE",
                "translator_template": "Phản hồi MCP: {{ mapped.result }}",
            }
        ],
    },
    "market_feed_gold": {
        "preset_id": "market_feed_gold",
        "connector_key": "gold_price_feed",
        "name": "Nguồn cấp Dữ liệu Thị trường (Giá vàng / Tỷ giá)",
        "description": "Feed dữ liệu đời thực theo chế độ snapshot hoặc chuỗi lịch sử sim-time kèm nhãn độ tươi as_of.",
        "connector_type": "FEED",
        "base_url": "https://feeds.example.com/gold",
        "allowed_hosts": [],
        "auth_type": "NONE",
        "auth_header_name": "X-API-KEY",
        "trust_level": "UNTRUSTED",
        "cache_mode": "frozen",
        "timeout_seconds": 15.0,
        "max_concurrency": 2,
        "quota_per_min": 30,
        "max_calls_per_sim_hour": 12,
        "max_response_bytes": 1_048_576,
        "access_selector": {
            "group_types": [],
            "role_codes": [],
            "software_access_only": False,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 1,
        },
        "feed_config": {
            "mode": "snapshot",
            "snapshot_data": {
                "gold_sjc_sell_vnd": 84500000,
                "gold_sjc_buy_vnd": 82500000,
                "world_gold_usd_oz": 2645.5,
                "unit": "đồng/lượng SJC",
                "as_of": "2026-06-15T08:00:00+07:00",
            },
            "historical_series": [],
            "poll_interval_sim_minutes": 60,
            "info_channels": ["ban_tin_tai_chinh", "gia_vang"],
            "source_label": "Bảng giá Vàng SJC & Thế giới",
        },
        "operations": [
            {
                "op_name": "read_feed",
                "method": "GET",
                "path_template": "/latest",
                "mode": "READ",
                "description": "Đọc bản tin giá vàng mới nhất theo mốc thời gian mô phỏng.",
                "headers_template": {},
                "query_template": {},
                "body_template": None,
                "response_mapping": {
                    "gold_sjc_sell_vnd": "gold_sjc_sell_vnd",
                    "gold_sjc_buy_vnd": "gold_sjc_buy_vnd",
                    "world_gold_usd_oz": "world_gold_usd_oz",
                    "as_of": "as_of",
                },
                "required_fields": ["gold_sjc_sell_vnd", "as_of"],
                "translator_mode": "TEMPLATE",
                "translator_template": (
                    "Giá vàng SJC (cập nhật {{ mapped.as_of }}): bán {{ mapped.gold_sjc_sell_vnd }}đ/lượng, "
                    "mua {{ mapped.gold_sjc_buy_vnd }}đ/lượng; giá thế giới {{ mapped.world_gold_usd_oz }} USD/oz."
                ),
            }
        ],
    },
    "online_shop": {
        "preset_id": "online_shop",
        "connector_key": "online_shopping",
        "name": "Dịch vụ Mua sắm Trực tuyến (E-Commerce + Ví Hộ)",
        "description": "Cho phép cư dân xem sản phẩm và đặt mua trừ trực tiếp vào Ví Hộ gia đình (WRITE có allowlist).",
        "connector_type": "REST",
        "base_url": "https://shop.example.com",
        "allowed_hosts": [],
        "auth_type": "API_KEY_HEADER",
        "auth_header_name": "X-API-KEY",
        "trust_level": "UNTRUSTED",
        "cache_mode": "live",
        "timeout_seconds": 25.0,
        "max_concurrency": 3,
        "quota_per_min": 20,
        "max_calls_per_sim_hour": 8,
        "max_response_bytes": 2_097_152,
        "access_selector": {
            "group_types": ["RESIDENT"],
            "role_codes": [],
            "software_access_only": False,
            "agent_ids": [],
            "write_allowlist_agent_ids": [],
            "write_max_per_sim_hour": 3,
        },
        "operations": [
            {
                "op_name": "browse_items",
                "method": "GET",
                "path_template": "/api/catalog",
                "mode": "READ",
                "description": "Xem danh sách mặt hàng, giá bán và khuyến mãi.",
                "headers_template": {},
                "query_template": {"q": "{{ args.q or '' }}"},
                "body_template": None,
                "response_mapping": {
                    "items": "items",
                    "top_item_name": "items[0].name",
                    "top_item_price_vnd": "items[0].price_vnd",
                },
                "required_fields": ["top_item_name", "top_item_price_vnd"],
                "translator_mode": "TEMPLATE",
                "translator_template": "Mặt hàng nổi bật: {{ mapped.top_item_name }} giá {{ mapped.top_item_price_vnd }}đ.",
            },
            {
                "op_name": "purchase_item",
                "method": "POST",
                "path_template": "/api/orders",
                "mode": "WRITE",
                "description": "Đặt mua hàng và trừ tiền trong Ví Hộ gia đình.",
                "headers_template": {"Content-Type": "application/json"},
                "query_template": {},
                "body_template": {
                    "sku": "{{ args.sku }}",
                    "quantity": "{{ args.quantity or 1 }}",
                    "buyer_name": "{{ persona.full_name or '' }}",
                },
                "response_mapping": {
                    "order_id": "order_id",
                    "item_name": "item_name",
                    "total_vnd": "total_vnd",
                },
                "required_fields": ["order_id", "total_vnd"],
                "translator_mode": "TEMPLATE",
                "translator_template": "Đặt đơn #{{ mapped.order_id }} ({{ mapped.item_name }}) tổng {{ mapped.total_vnd }}đ thành công.",
                "wallet_amount_field": "total_vnd",
            },
        ],
    },
}


def list_connector_presets() -> list[dict[str, Any]]:
    return [json.loads(json.dumps(v, ensure_ascii=False)) for v in CONNECTOR_PRESETS.values()]


def get_connector_preset(preset_id: str) -> dict[str, Any] | None:
    item = CONNECTOR_PRESETS.get(str(preset_id or "").strip())
    return json.loads(json.dumps(item, ensure_ascii=False)) if item else None


def build_atlas_connector_dict_from_legacy(atlas_cfg: Any) -> dict[str, Any]:
    """Tạo dictionary cấu hình Connector preset ``evidence_atlas`` từ ``UrbanSimAtlasConfig`` cũ."""
    base = get_connector_preset("evidence_atlas")
    assert base is not None
    base["base_url"] = str(getattr(atlas_cfg, "atlas_api_url", None) or "https://atlas.demego.vn").strip().rstrip("/")
    base["enabled"] = bool(getattr(atlas_cfg, "enabled", True))
    base["quota_per_min"] = int(getattr(atlas_cfg, "quota_per_min", 25) or 25)
    base["max_calls_per_sim_hour"] = max(2, int(getattr(atlas_cfg, "max_asks_per_tick", 2) or 2) * 4)
    base["max_concurrency"] = max(1, min(16, int(getattr(atlas_cfg, "max_concurrency", 3) or 3)))
    base["timeout_seconds"] = max(10.0, min(240.0, float(getattr(atlas_cfg, "timeout_seconds", 150.0) or 150.0)))
    raw_mode = str(getattr(atlas_cfg, "qa_protocol_mode", None) or "auto").strip().lower()
    base["qa_protocol_mode"] = raw_mode if raw_mode in {"auto", "sync", "async_sse"} else "auto"
    base["bypass_cache"] = bool(getattr(atlas_cfg, "bypass_cache", False))
    actor_persona = str(getattr(atlas_cfg, "actor_persona", None) or "END_USER").upper()
    source_mode = str(getattr(atlas_cfg, "source_mode", None) or "FEDERATED_AUTO").upper()
    attach_default = bool(getattr(atlas_cfg, "attach_screenshot_on_ask", False))
    base["actor_persona"] = actor_persona
    base["source_mode"] = source_mode
    base["attach_screenshot_on_ask"] = attach_default
    for op in base["operations"]:
        if op["op_name"] == "ask_support":
            op["body_template"]["actor_persona"] = actor_persona
            op["body_template"]["source_mode"] = source_mode
    return base
