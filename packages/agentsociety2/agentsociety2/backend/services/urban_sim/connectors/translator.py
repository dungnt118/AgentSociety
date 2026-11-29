"""Persona-Voice Translator with 100% Vietnamese numeric/unit preservation check and cache."""

from __future__ import annotations

import hashlib
import inspect
import json
import math
import re
from typing import Any, Callable

from agentsociety2.backend.services.urban_sim.connectors.mapping import render_sandboxed_template

# Bỏ qua các trường định danh / timestamp kỹ thuật không cần giữ số nguyên văn trong lời thoại tự nhiên
_NON_CONTENT_NUMERIC_KEYS = {
    "ok",
    "status_code",
    "seq",
    "id",
    "ticket_id",
    "bot_session_id",
    "assistant_message_id",
    "timestamp",
    "as_of",
    "created_at",
    "updated_at",
    "raw_size_bytes",
}

_NUMBER_WITH_VN_MULTIPLIER_RE = re.compile(
    r"(?<![A-Za-zÀ-ỹ0-9_])"
    r"(-?\d{1,3}(?:\.\d{3})+(?:,\d+)?|-?\d+,\d+|-?\d+\.\d+|-?\d+)"
    r"(?:\s*(tỷ|tỉ|triệu|trđ|nghìn|ngàn|tr|k)(?![A-Za-zÀ-ỹ]))?",
    re.IGNORECASE,
)


def _multiplier_for_unit(unit: str | None) -> float:
    u = str(unit or "").strip().lower()
    if u in {"tỷ", "tỉ"}:
        return 1_000_000_000.0
    if u in {"triệu", "trđ", "tr"}:
        return 1_000_000.0
    if u in {"nghìn", "ngàn", "k"}:
        return 1_000.0
    return 1.0


def _parse_single_vn_number(raw_num: str, unit: str | None = None) -> float | None:
    token = str(raw_num or "").strip()
    if not token:
        return None
    if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):
        # Định dạng ngăn cách hàng nghìn kiểu Việt Nam: "1.234.000" hoặc "1.234.000,5"
        cleaned = token.replace(".", "").replace(",", ".")
    elif "," in token and "." not in token:
        # Thập phân dấu phẩy kiểu Việt Nam: "1,2" / "4,5"
        cleaned = token.replace(",", ".")
    else:
        cleaned = token
    try:
        val = float(cleaned) * _multiplier_for_unit(unit)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return val


def extract_canonical_numbers(text: str) -> list[float]:
    """Trích xuất toàn bộ giá trị số đã chuẩn hóa (hỗ trợ số VN: ``1.234.000đ``, ``1,2 triệu``, ``12 chỉ``, ``4,5%``)."""
    raw = str(text or "")
    if not raw:
        return []
    out: list[float] = []
    for match in _NUMBER_WITH_VN_MULTIPLIER_RE.finditer(raw):
        val = _parse_single_vn_number(match.group(1), match.group(2))
        if val is not None:
            out.append(val)
    return out


def _extract_numbers_from_mapped(mapped_fields: dict[str, Any]) -> list[float]:
    nums: list[float] = []

    def _walk(node: Any, key_hint: str = "") -> None:
        kh = key_hint.strip().lower()
        if kh in _NON_CONTENT_NUMERIC_KEYS:
            return
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            fval = float(node)
            if math.isfinite(fval):
                nums.append(fval)
            return
        if isinstance(node, str):
            nums.extend(extract_canonical_numbers(node))
            return
        if isinstance(node, dict):
            for k, v in node.items():
                _walk(v, str(k))
            return
        if isinstance(node, list):
            for item in node:
                _walk(item, key_hint)

    _walk(mapped_fields)
    return nums


def _strip_ignored_metadata_tokens(mapped_fields: dict[str, Any], text: str) -> str:
    """Loại bỏ các chuỗi metadata được phép chép nguyên (vd ``as_of``, ``ticket_id``) trước khi đếm số lạ."""
    cleaned = str(text or "")
    for key in _NON_CONTENT_NUMERIC_KEYS:
        val = mapped_fields.get(key)
        if isinstance(val, str) and val.strip():
            cleaned = cleaned.replace(val.strip(), " ")
    return cleaned


def _numbers_close(a: float, b: float) -> bool:
    return math.isclose(a, b, rel_tol=1e-5, abs_tol=1e-6)


def verify_numeric_preservation(
    mapped_fields: dict[str, Any],
    translated_text: str,
) -> tuple[bool, list[str]]:
    """Kiểm tra văn bản dịch giọng persona có bảo toàn 100% số liệu tất định hay không."""
    expected = _extract_numbers_from_mapped(mapped_fields)
    scrubbed_text = _strip_ignored_metadata_tokens(mapped_fields, translated_text)
    actual = extract_canonical_numbers(scrubbed_text)

    if not expected:
        if actual:
            return False, [f"Phát hiện số liệu lạ chưa từng có trong dữ liệu gốc: {actual!r}"]
        return True, []

    mismatches: list[str] = []
    for exp in expected:
        if not any(_numbers_close(exp, act) for act in actual):
            mismatches.append(f"Thiếu hoặc sai lệch số liệu gốc: {exp:g}")
    for act in actual:
        if not any(_numbers_close(exp, act) for exp in expected):
            mismatches.append(f"Số liệu lạ bịa thêm trong câu dịch: {act:g}")

    return len(mismatches) == 0, mismatches


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


def compute_persona_profile_hash(persona_profile: dict[str, Any] | None) -> str:
    prof = persona_profile if isinstance(persona_profile, dict) else {}
    relevant = {
        "role_code": prof.get("role_code", ""),
        "role_title": prof.get("role_title", prof.get("role", "")),
        "communication_style": prof.get("communication_style", ""),
        "age": prof.get("age", ""),
        "personality_tags": prof.get("personality_tags", []),
    }
    return hashlib.sha256(_canonical_json(relevant).encode("utf-8")).hexdigest()[:16]


def compute_translation_cache_key(
    mapped_fields: dict[str, Any],
    persona_profile: dict[str, Any] | None,
    mode: str,
    template_str: str = "",
) -> str:
    payload = {
        "mapped": mapped_fields,
        "persona_hash": compute_persona_profile_hash(persona_profile),
        "mode": mode,
        "template": template_str,
    }
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


class TranslatorCache:
    """Bộ nhớ đệm kết quả dịch theo khóa ``(request_hash, persona_profile_hash)``."""

    def __init__(self, max_entries: int = 512) -> None:
        self._store: dict[str, dict[str, Any]] = {}
        self._max_entries = max(16, int(max_entries))

    def get(self, key: str) -> dict[str, Any] | None:
        item = self._store.get(key)
        return dict(item) if item is not None else None

    def put(self, key: str, value: dict[str, Any]) -> None:
        if len(self._store) >= self._max_entries:
            oldest = next(iter(self._store))
            self._store.pop(oldest, None)
        self._store[key] = dict(value)


def _default_deterministic_template_text(mapped_fields: dict[str, Any]) -> str:
    parts: list[str] = []
    for k, v in mapped_fields.items():
        if v is None or v == "":
            continue
        parts.append(f"{k}: {v}")
    return " | ".join(parts) if parts else "(Không có dữ liệu phản hồi)"


def _render_template_fallback(
    mapped_fields: dict[str, Any],
    persona_profile: dict[str, Any] | None,
    template_str: str,
) -> str:
    raw_tpl = str(template_str or "").strip()
    if not raw_tpl:
        return _default_deterministic_template_text(mapped_fields)
    rendered = render_sandboxed_template(
        raw_tpl,
        {
            "mapped": mapped_fields,
            "args": mapped_fields,
            "persona": persona_profile or {},
        },
    ).strip()
    return rendered or _default_deterministic_template_text(mapped_fields)


def translate_mapped_response(
    mapped_fields: dict[str, Any],
    persona_profile: dict[str, Any] | None = None,
    *,
    mode: str = "TEMPLATE",
    template_str: str = "",
    llm_callable: Callable[[dict[str, Any], dict[str, Any]], str] | None = None,
    cache: TranslatorCache | None = None,
    request_hash: str | None = None,
) -> dict[str, Any]:
    """Dịch dữ liệu đã map sang lời thoại Persona (đồng bộ), kiểm soát chặt bảo toàn số liệu."""
    norm_mode = str(mode or "TEMPLATE").strip().upper()
    if norm_mode not in {"NONE", "TEMPLATE", "LLM"}:
        norm_mode = "TEMPLATE"

    persona_hash = compute_persona_profile_hash(persona_profile)
    req_digest = request_hash or hashlib.sha256(_canonical_json(mapped_fields).encode("utf-8")).hexdigest()[:16]
    cache_key = f"{req_digest}:{persona_hash}:{norm_mode}"

    if norm_mode == "NONE":
        return {
            "text": "",
            "mode_used": "NONE",
            "numeric_preserved": True,
            "fallback_used": False,
            "fallback_reason": None,
            "mismatches": [],
            "cache_hit": False,
            "cache_key": cache_key,
        }

    if cache is not None:
        cached = cache.get(cache_key)
        if cached is not None:
            return {**cached, "cache_hit": True, "cache_key": cache_key}

    if norm_mode == "LLM" and llm_callable is not None:
        try:
            candidate = str(llm_callable(mapped_fields, persona_profile or {}) or "").strip()
        except Exception as exc:
            candidate = ""
            fallback_reason = f"LLM_ERROR: {exc}"
        else:
            fallback_reason = "NUMERIC_MISMATCH"

        if candidate:
            ok, mismatches = verify_numeric_preservation(mapped_fields, candidate)
            if ok:
                out = {
                    "text": candidate,
                    "mode_used": "LLM",
                    "numeric_preserved": True,
                    "fallback_used": False,
                    "fallback_reason": None,
                    "mismatches": [],
                    "cache_hit": False,
                    "cache_key": cache_key,
                }
                if cache is not None:
                    cache.put(cache_key, out)
                return out
        else:
            mismatches = [fallback_reason]

        fb_text = _render_template_fallback(mapped_fields, persona_profile, template_str)
        fb_ok, fb_mismatches = verify_numeric_preservation(mapped_fields, fb_text)
        if not fb_ok:
            fb_text = _default_deterministic_template_text(mapped_fields)
            fb_ok, fb_mismatches = verify_numeric_preservation(mapped_fields, fb_text)
        out = {
            "text": fb_text,
            "mode_used": "TEMPLATE",
            "numeric_preserved": fb_ok,
            "fallback_used": True,
            "fallback_reason": fallback_reason if candidate else "LLM_EMPTY_OR_ERROR",
            "mismatches": mismatches,
            "cache_hit": False,
            "cache_key": cache_key,
        }
        if cache is not None:
            cache.put(cache_key, out)
        return out

    tpl_text = _render_template_fallback(mapped_fields, persona_profile, template_str)
    ok, mismatches = verify_numeric_preservation(mapped_fields, tpl_text)
    if not ok and template_str.strip():
        # Nếu template người dùng viết tự ý bỏ sót số liệu, bổ sung dòng chi tiết gốc
        tpl_text = _default_deterministic_template_text(mapped_fields)
        ok, mismatches = verify_numeric_preservation(mapped_fields, tpl_text)
    out = {
        "text": tpl_text,
        "mode_used": "TEMPLATE",
        "numeric_preserved": ok,
        "fallback_used": False,
        "fallback_reason": None,
        "mismatches": mismatches,
        "cache_hit": False,
        "cache_key": cache_key,
    }
    if cache is not None:
        cache.put(cache_key, out)
    return out


async def async_translate_mapped_response(
    mapped_fields: dict[str, Any],
    persona_profile: dict[str, Any] | None = None,
    *,
    mode: str = "TEMPLATE",
    template_str: str = "",
    llm_callable: Callable[[dict[str, Any], dict[str, Any]], Any] | None = None,
    cache: TranslatorCache | None = None,
    request_hash: str | None = None,
) -> dict[str, Any]:
    """Biến thể async của ``translate_mapped_response`` hỗ trợ cả async LLM translator."""
    norm_mode = str(mode or "TEMPLATE").strip().upper()
    if norm_mode == "LLM" and llm_callable is not None:
        persona_hash = compute_persona_profile_hash(persona_profile)
        req_digest = request_hash or hashlib.sha256(_canonical_json(mapped_fields).encode("utf-8")).hexdigest()[:16]
        cache_key = f"{req_digest}:{persona_hash}:LLM"
        if cache is not None:
            cached = cache.get(cache_key)
            if cached is not None:
                return {**cached, "cache_hit": True, "cache_key": cache_key}

        try:
            raw_res = llm_callable(mapped_fields, persona_profile or {})
            if inspect.isawaitable(raw_res):
                raw_res = await raw_res
            candidate = str(raw_res or "").strip()
        except Exception as exc:
            return translate_mapped_response(
                mapped_fields,
                persona_profile,
                mode="LLM",
                template_str=template_str,
                llm_callable=lambda _m, _p: (_ for _ in ()).throw(exc),
                cache=cache,
                request_hash=request_hash,
            )

        return translate_mapped_response(
            mapped_fields,
            persona_profile,
            mode="LLM",
            template_str=template_str,
            llm_callable=lambda _m, _p: candidate,
            cache=cache,
            request_hash=request_hash,
        )

    return translate_mapped_response(
        mapped_fields,
        persona_profile,
        mode=mode,
        template_str=template_str,
        llm_callable=None,
        cache=cache,
        request_hash=request_hash,
    )
