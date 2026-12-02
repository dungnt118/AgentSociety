"""Secret encryption (Fernet) and SSRF URL validation for Urban Simulation."""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

_KEY_LOCK = threading.Lock()
_DEFAULT_ALLOWED_SCHEMES = {"http", "https"}
_LOCAL_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "backend",
    "gateway",
    "mobility-dashboard",
    "sim-runner",
    "0.0.0.0",
}


def _resolve_workspace_root(workspace_root: Path | None = None) -> Path:
    if workspace_root is not None:
        return Path(workspace_root).resolve()
    raw = os.getenv("WORKSPACE_PATH", "").strip() or "/workspace"
    return Path(raw).expanduser().resolve()


def _fernet_key_file(workspace_root: Path | None = None) -> Path:
    root = _resolve_workspace_root(workspace_root)
    return root / ".agentsociety" / ".fernet.key"


def get_or_create_fernet_key(workspace_root: Path | None = None) -> bytes:
    """Return persistent Fernet master key from env or `<workspace>/.agentsociety/.fernet.key`."""
    env_key = os.getenv("URBAN_SIM_FERNET_KEY", "").strip()
    if env_key:
        key_bytes = env_key.encode("utf-8")
        # Validate format early so misconfigured env fails loudly
        Fernet(key_bytes)
        return key_bytes

    key_path = _fernet_key_file(workspace_root)
    with _KEY_LOCK:
        if key_path.is_file():
            data = key_path.read_bytes().strip()
            Fernet(data)
            return data
        key_path.parent.mkdir(parents=True, exist_ok=True)
        generated = Fernet.generate_key()
        try:
            with open(key_path, "xb") as fh:
                fh.write(generated)
            try:
                os.chmod(key_path, 0o600)
            except OSError:
                pass
            return generated
        except FileExistsError:
            data = key_path.read_bytes().strip()
            Fernet(data)
            return data


def get_fernet(workspace_root: Path | None = None) -> Fernet:
    return Fernet(get_or_create_fernet_key(workspace_root))


def encrypt_secret(plain: str | None, workspace_root: Path | None = None) -> str:
    value = (plain or "").strip()
    if not value:
        return ""
    return get_fernet(workspace_root).encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str | None, workspace_root: Path | None = None) -> str:
    value = (token or "").strip()
    if not value:
        return ""
    try:
        return get_fernet(workspace_root).decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Cannot decrypt stored credential (Fernet key mismatch)") from exc


def mask_secret(token: str | None) -> str:
    return "••••••" if (token and str(token).strip()) else ""


def mask_password_tail(plain: str | None) -> str:
    """Mask password while keeping 3-4 trailing characters for admin identification."""
    value = (plain or "").strip()
    if not value:
        return ""
    length = len(value)
    if length <= 3:
        return "••••"
    if length <= 5:
        return f"••••{value[-2:]}"
    if length == 6:
        return f"••••{value[-3:]}"
    return f"••••{value[-4:]}"


def mask_encrypted_password(
    token: str | None,
    workspace_root: Path | None = None,
) -> str:
    """Decrypt stored Fernet password token and return tail-visible masked string."""
    raw = (token or "").strip()
    if not raw:
        return ""
    try:
        plain = decrypt_secret(raw, workspace_root)
    except ValueError:
        return "••••••"
    return mask_password_tail(plain)


def encrypt_vault_blob(payload: dict[str, Any], workspace_root: Path | None = None) -> str:
    serialized = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return get_fernet(workspace_root).encrypt(serialized).decode("ascii")


def decrypt_vault_blob(token: str, workspace_root: Path | None = None) -> dict[str, Any]:
    raw = get_fernet(workspace_root).decrypt(token.encode("ascii")).decode("utf-8")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Vault payload must be a JSON object")
    return parsed


def _normalize_ip_literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """Parse IPv4/IPv6 including IPv4-mapped IPv6 ([::ffff:127.0.0.1]), decimal integer, hex, and octal forms."""
    raw = (host or "").strip().strip("[]").split("%", 1)[0]
    if not raw:
        return None
    try:
        ip = ipaddress.ip_address(raw)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            return ip.ipv4_mapped
        return ip
    except ValueError:
        pass
    # Decimal integer IP (e.g. 2130706433 -> 127.0.0.1) or hex (0x7f000001)
    try:
        if raw.isdigit() or raw.lower().startswith("0x"):
            val = int(raw, 0)
            if 0 <= val <= 0xFFFFFFFF:
                return ipaddress.IPv4Address(val)
    except ValueError:
        pass
    # Shorthand/octal IPv4 (e.g. 0177.0.0.1, 127.1) via inet_aton
    if all(ch in "0123456789abcdefABCDEFxX." for ch in raw):
        try:
            packed = socket.inet_aton(raw)
            return ipaddress.IPv4Address(packed)
        except OSError:
            pass
    return None


def _is_disallowed_ip(ip_str: str) -> bool:
    ip = _normalize_ip_literal(ip_str)
    if ip is None:
        return False
    return bool(
        ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_private
        or ip.is_reserved
        or ip.is_multicast
        or bool(getattr(ip, "is_site_local", False))
    )


def validate_external_url(
    url: str,
    *,
    allow_local: bool | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    fail_closed_dns: bool = False,
) -> str:
    """Validate target URL against hardened SSRF rules (per-connector host allowlist, IPv6-mapped/decimal IP blocking, optional fail-closed DNS)."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("URL không được để trống")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in _DEFAULT_ALLOWED_SCHEMES:
        raise ValueError("URL phải bắt đầu bằng http:// hoặc https://")
    if "\r" in cleaned or "\n" in cleaned:
        raise ValueError("URL chứa ký tự xuống dòng không hợp lệ")
    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise ValueError("URL thiếu hostname hợp lệ")

    normalized_allowlist = (
        {str(h).strip().lower() for h in allowed_hosts if str(h).strip()}
        if allowed_hosts
        else None
    )
    if normalized_allowlist is not None and hostname not in normalized_allowlist:
        raise ValueError(
            f"Hostname '{hostname}' không nằm trong allowlist cho phép: {sorted(normalized_allowlist)}"
        )

    local_allowed = (
        allow_local
        if allow_local is not None
        else (os.getenv("URBAN_SIM_ALLOW_LOCAL_URLS", "").strip() == "1")
    )
    if local_allowed:
        return cleaned

    if hostname in _LOCAL_HOSTNAMES or hostname.endswith(".localhost") or hostname.endswith(".local"):
        raise ValueError(f"Từ chối URL nội bộ/loopback vì lý do bảo mật SSRF: {hostname}")
    if _is_disallowed_ip(hostname):
        raise ValueError(f"Từ chối IP nội bộ/private vì lý do bảo mật SSRF: {hostname}")

    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        if not infos and fail_closed_dns:
            raise ValueError(f"Hostname '{hostname}' không trả về địa chỉ IP (chặn SSRF fail-closed)")
        for info in infos:
            addr = info[4][0]
            if _is_disallowed_ip(addr):
                raise ValueError(
                    f"Hostname '{hostname}' phân giải ra IP nội bộ '{addr}' (chặn SSRF)"
                )
    except OSError as exc:
        if fail_closed_dns:
            raise ValueError(
                f"Không phân giải được DNS cho '{hostname}' (chặn SSRF fail-closed): {exc}"
            ) from exc

    return cleaned


def _resolve_and_pin_sync(
    url: str,
    *,
    allow_local: bool | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
) -> tuple[str, str, str]:
    """Synchronously validate SSRF (fail-closed DNS) and return ``(cleaned_url, pinned_ip, hostname)``."""
    cleaned = validate_external_url(
        url,
        allow_local=allow_local,
        allowed_hosts=allowed_hosts,
        fail_closed_dns=True,
    )
    parsed = urlparse(cleaned)
    hostname = (parsed.hostname or "").strip().lower()
    lit_ip = _normalize_ip_literal(hostname)
    if lit_ip is not None:
        return cleaned, str(lit_ip), hostname

    local_allowed = (
        allow_local
        if allow_local is not None
        else (os.getenv("URBAN_SIM_ALLOW_LOCAL_URLS", "").strip() == "1")
    )
    try:
        infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme.lower() == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Không phân giải được DNS cho '{hostname}' (chặn SSRF fail-closed): {exc}") from exc
    if not infos:
        raise ValueError(f"Không có bản ghi DNS cho '{hostname}' (chặn SSRF fail-closed)")

    chosen_ip: str | None = None
    for info in infos:
        addr = info[4][0]
        if not local_allowed and _is_disallowed_ip(addr):
            raise ValueError(f"Hostname '{hostname}' phân giải ra IP nội bộ '{addr}' (chặn SSRF)")
        if chosen_ip is None:
            chosen_ip = addr
    assert chosen_ip is not None
    return cleaned, chosen_ip, hostname


async def resolve_and_pin_url(
    url: str,
    *,
    allow_local: bool | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
) -> tuple[str, str, str]:
    """Non-blocking SSRF validation (fail-closed DNS) + DNS IP pinning in a worker thread."""
    import asyncio

    return await asyncio.to_thread(
        _resolve_and_pin_sync,
        url,
        allow_local=allow_local,
        allowed_hosts=allowed_hosts,
    )


async def ssrf_safe_http_request(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, Any] | None = None,
    json_body: Any = None,
    data: Any = None,
    timeout: float = 30.0,
    max_redirects: int = 3,
    max_response_bytes: int = 2_097_152,
    allow_local: bool | None = None,
    allowed_hosts: list[str] | set[str] | None = None,
    client_factory: Any = None,
):
    """Execute HTTP request with DNS-pinned IP, strict hop-by-hop redirect SSRF validation, CRLF header rejection, and size cap."""
    import httpx

    clean_headers: dict[str, str] = {}
    for hk, hv in (headers or {}).items():
        ks, vs = str(hk), str(hv)
        if "\r" in ks or "\n" in ks or "\r" in vs or "\n" in vs:
            raise ValueError(f"HTTP header '{ks}' chứa CRLF không hợp lệ")
        if ks.lower() == "host":
            continue
        clean_headers[ks] = vs

    cur_url = url
    for _hop in range(max(0, int(max_redirects)) + 1):
        validated_url, pinned_ip, orig_host = await resolve_and_pin_url(
            cur_url, allow_local=allow_local, allowed_hosts=allowed_hosts
        )
        parsed = urlparse(validated_url)
        # Pin TCP connection directly to resolved IP to eliminate DNS-rebinding TOCTOU
        ip_host = f"[{pinned_ip}]" if ":" in pinned_ip and not pinned_ip.startswith("[") else pinned_ip
        netloc = f"{ip_host}:{parsed.port}" if parsed.port else ip_host
        pinned_url = parsed._replace(netloc=netloc).geturl()
        hop_headers = dict(clean_headers)
        hop_headers["Host"] = parsed.netloc
        extensions = {"sni_hostname": orig_host} if parsed.scheme.lower() == "https" else {}

        factory = client_factory or (lambda **kw: httpx.AsyncClient(**kw))
        async with factory(timeout=timeout, follow_redirects=False) as client:
            resp = await client.request(
                method.upper(),
                pinned_url,
                headers=hop_headers,
                params=(params if _hop == 0 else None),
                json=json_body,
                data=data,
                extensions=extensions,
            )
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("location") or resp.headers.get("Location")
            if not loc:
                return resp
            from urllib.parse import urljoin

            cur_url = urljoin(validated_url, loc)
            if _hop >= int(max_redirects):
                raise ValueError("Vượt quá số lần redirect tối đa khi gọi URL ngoài")
            # Re-check on next hop using allowlist policy
            continue

        if max_response_bytes > 0 and len(resp.content) > max_response_bytes:
            raise ValueError(
                f"Phản hồi từ dịch vụ ngoài vượt giới hạn kích thước ({len(resp.content)} > {max_response_bytes} bytes)"
            )
        return resp
    raise ValueError("Vượt quá số lần redirect tối đa")
