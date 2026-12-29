from __future__ import annotations

import base64
import ctypes
import json
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime
from typing import Any


# --- secret storage (Windows DPAPI) and log redaction ------------------------

_DPAPI_PREFIX = "dpapi:"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.c_void_p)]


def _windows_dpapi(data: bytes, protect: bool) -> bytes | None:
    if os.name != "nt":
        return None
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buffer = ctypes.create_string_buffer(data, len(data))
    blob_in = _DataBlob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    blob_out = _DataBlob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DataBlob),
    ]
    fn.restype = ctypes.c_int
    ok = fn(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out))
    if not ok:
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.c_void_p(blob_out.pbData))


def secret_protect(value: str) -> str:
    if not value:
        return value
    encrypted = _windows_dpapi(value.encode("utf-8"), protect=True)
    if encrypted is None:
        return value
    return _DPAPI_PREFIX + base64.b64encode(encrypted).decode("ascii")


def secret_unprotect(value: str) -> str:
    if not value:
        return value
    if not value.startswith(_DPAPI_PREFIX):
        return value
    try:
        raw = base64.b64decode(value[len(_DPAPI_PREFIX):])
    except (ValueError, TypeError):
        return ""
    decrypted = _windows_dpapi(raw, protect=False)
    return decrypted.decode("utf-8", errors="replace") if decrypted is not None else ""


def mask_url(url: str) -> str:
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
    except ValueError:
        return "…"
    if not parts.scheme or not host:
        return "…"
    try:
        port = parts.port
    except ValueError:
        port = None
    if port:
        host = f"{host}:{port}"
    hidden = bool(parts.path.strip("/") or parts.query or parts.fragment)
    return f"{parts.scheme}://{host}/…" if hidden else f"{parts.scheme}://{host}"


_URL_RE = re.compile(r"https?://[^\s\"'<>)]+", re.IGNORECASE)


def redact_urls(text: str) -> str:
    return _URL_RE.sub(lambda match: mask_url(match.group(0)), text or "")


# --- subscription traffic/expiry header --------------------------------------

def parse_userinfo_header(value: str | None) -> dict[str, int]:
    info: dict[str, int] = {}
    for part in (value or "").split(";"):
        if "=" not in part:
            continue
        key, raw_value = part.split("=", 1)
        key = key.strip().lower()
        if key not in ("upload", "download", "total", "expire"):
            continue
        try:
            info[key] = max(0, int(float(raw_value.strip())))
        except ValueError:
            continue
    return info


def format_bytes(value: int) -> str:
    size = float(max(0, value))
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if size < 1024 or unit == "ТБ":
            return f"{size:.0f} {unit}" if unit == "Б" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} ТБ"


def _format_date(epoch: int) -> str:
    try:
        return datetime.fromtimestamp(epoch).strftime("%d.%m.%Y")
    except (OverflowError, OSError, ValueError):
        return "—"


def _format_updated(value: str) -> str:
    if not value:
        return "—"
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone().strftime("%d.%m %H:%M")
    except ValueError:
        return value[:16]


def subscription_state(sub: dict[str, Any], now: float | None = None) -> dict[str, str]:
    """Return short badge, detailed status line and level: ok | warning | danger."""
    now = time.time() if now is None else now
    info = sub.get("userinfo") if isinstance(sub.get("userinfo"), dict) else {}
    expire = int(info.get("expire") or 0)
    total = int(info.get("total") or 0)
    used = int(info.get("upload") or 0) + int(info.get("download") or 0)
    updated = _format_updated(str(sub.get("updated_at") or ""))

    if expire and expire <= now:
        return {
            "short": "срок истёк",
            "full": f"Срок действия подписки истёк {_format_date(expire)}",
            "level": "danger",
        }
    if total and used >= total:
        return {
            "short": "трафик исчерпан",
            "full": f"Трафик {format_bytes(used)} / {format_bytes(total)} — лимит исчерпан",
            "level": "danger",
        }
    last_error = str(sub.get("last_error") or "").strip()
    if last_error:
        return {
            "short": "ошибка",
            "full": f"Последняя попытка: {updated} · ошибка: {redact_urls(last_error)}",
            "level": "danger",
        }
    if not sub.get("config_ids"):
        return {
            "short": "не загружена",
            "full": "Подписка ещё не загружена — нажмите «Обновить подписку»",
            "level": "warning",
        }

    if info:
        if total:
            traffic = f"трафик {format_bytes(used)} / {format_bytes(total)}"
        else:
            traffic = f"трафик {format_bytes(used)} (без лимита)"
    else:
        traffic = "трафик и срок не указаны провайдером"
    expiry = f"до {_format_date(expire)}" if expire else ""
    full = " · ".join(part for part in (f"Обновлена: {updated}", traffic, expiry) if part)
    if expire and expire - now <= 3 * 86400:
        return {"short": "истекает скоро", "full": full, "level": "warning"}
    return {"short": "работает", "full": full, "level": "ok"}


# --- Clash YAML / Xray JSON subscription conversion --------------------------

def _b64decode(value: str) -> str | None:
    compact = re.sub(r"\s+", "", value or "")
    if not compact:
        return None
    padded = compact + "=" * (-len(compact) % 4)
    try:
        return base64.b64decode(padded.replace("-", "+").replace("_", "/")).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return None


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in ("1", "true", "yes", "on", "tls", "reality")


def _endpoint(host: str, port: int) -> str:
    host = str(host).strip()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


def _encode_uri(protocol: str, auth: str, host: str, port: int, params: dict[str, str], remark: str) -> str:
    query = urllib.parse.urlencode([(key, value) for key, value in params.items() if value != ""])
    uri = f"{protocol}://{urllib.parse.quote(auth, safe='')}@{_endpoint(host, port)}"
    if query:
        uri += "?" + query
    if remark:
        uri += "#" + urllib.parse.quote(remark, safe="")
    return uri


def _wrapper_bytes(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value or "")


def _stream_fields(stream: dict[str, Any]) -> dict[str, Any]:
    tls = stream.get("tlsSettings") if isinstance(stream.get("tlsSettings"), dict) else {}
    reality = stream.get("realitySettings") if isinstance(stream.get("realitySettings"), dict) else {}
    ws = stream.get("wsSettings") if isinstance(stream.get("wsSettings"), dict) else {}
    grpc = stream.get("grpcSettings") if isinstance(stream.get("grpcSettings"), dict) else {}
    headers = ws.get("headers") if isinstance(ws.get("headers"), dict) else {}
    network = str(stream.get("network") or "tcp")
    security = str(stream.get("security") or "none")
    return {
        "network": network,
        "security": security,
        "sni": str(tls.get("serverName") or reality.get("serverName") or ""),
        "pbk": str(reality.get("publicKey") or ""),
        "sid": str(reality.get("shortId") or ""),
        "fp": str(tls.get("fingerprint") or reality.get("fingerprint") or "chrome"),
        "ws_path": str(ws.get("path") or ""),
        "ws_host": str(headers.get("Host") or headers.get("host") or ""),
        "service_name": str(grpc.get("serviceName") or ""),
    }


def _clash_to_links(raw: str) -> list[str]:
    try:
        import yaml  # type: ignore
    except ImportError:
        return []
    try:
        data = yaml.safe_load(raw)
    except Exception:
        return []
    if isinstance(data, dict) and "proxies" in data:
        proxies = data.get("proxies")
    elif isinstance(data, list):
        proxies = data
    else:
        return []
    if not isinstance(proxies, list):
        return []
    links: list[str] = []
    for proxy in proxies:
        if not isinstance(proxy, dict):
            continue
        kind = str(proxy.get("type") or "").lower()
        name = str(proxy.get("name") or "")
        server = str(proxy.get("server") or "")
        try:
            port = int(proxy.get("port") or 0)
        except (TypeError, ValueError):
            continue
        if not server or not (0 < port < 65536):
            continue
        ws_opts = proxy.get("ws-opts") if isinstance(proxy.get("ws-opts"), dict) else {}
        ws_headers = ws_opts.get("headers") if isinstance(ws_opts.get("headers"), dict) else {}
        ws_path = str(ws_opts.get("path") or "")
        ws_host = str(ws_headers.get("Host") or ws_headers.get("host") or "")
        network = str(proxy.get("network") or "tcp")
        reality = proxy.get("reality-opts") if isinstance(proxy.get("reality-opts"), dict) else {}
        pbk = str(reality.get("public-key") or "")
        sid = str(reality.get("short-id") or "")
        tls_on = _truthy(proxy.get("tls")) or bool(pbk)
        sni = str(proxy.get("servername") or proxy.get("sni") or ws_host or server)
        fp = str(proxy.get("client-fingerprint") or "chrome")

        if kind == "vless":
            uuid = str(proxy.get("uuid") or "")
            if not uuid or not (tls_on or pbk):
                continue
            params = {
                "encryption": "none",
                "security": "reality" if pbk else "tls",
                "type": network,
                "sni": sni, "host": ws_host, "path": ws_path,
                "serviceName": str(proxy.get("grpc-opts", {}).get("grpc-service-name") or ""),
                "flow": str(proxy.get("flow") or ""),
                "pbk": pbk, "sid": sid, "fp": fp,
                "allowInsecure": "1" if _truthy(proxy.get("skip-cert-verify")) else "",
            }
            links.append(_encode_uri("vless", uuid, server, port, params, name))
        elif kind == "vmess":
            uuid = str(proxy.get("uuid") or "")
            if not uuid:
                continue
            payload = {
                "v": "2", "ps": name, "add": server, "port": str(port), "id": uuid,
                "aid": str(proxy.get("alterId") or proxy.get("alterid") or 0),
                "scy": str(proxy.get("cipher") or "auto"), "net": network, "type": "none",
                "host": ws_host, "path": ws_path,
                "tls": "tls" if tls_on else "",
                "sni": sni,
            }
            encoded = base64.b64encode(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).decode("ascii")
            links.append("vmess://" + encoded)
        elif kind == "trojan":
            password = str(proxy.get("password") or "")
            if not password:
                continue
            params = {
                "security": "tls", "type": network, "sni": sni, "host": ws_host, "path": ws_path,
                "serviceName": str(proxy.get("grpc-opts", {}).get("grpc-service-name") or ""),
                "allowInsecure": "1" if _truthy(proxy.get("skip-cert-verify")) else "",
            }
            links.append(_encode_uri("trojan", password, server, port, params, name))
        elif kind == "ss":
            method = str(proxy.get("cipher") or "")
            password = str(proxy.get("password") or "")
            if not method or not password:
                continue
            userinfo = base64.b64encode(f"{method}:{password}".encode("utf-8")).decode("ascii")
            remark = "#" + urllib.parse.quote(name, safe="") if name else ""
            links.append(f"ss://{userinfo}@{_endpoint(server, port)}{remark}")
    return links


def _xray_outbound_links(obj: Any) -> list[str]:
    links: list[str] = []
    outbounds = obj.get("outbounds") if isinstance(obj, dict) else None
    if isinstance(outbounds, list):
        items = outbounds
    elif isinstance(obj, dict) and "protocol" in obj:
        items = [obj]
    elif isinstance(obj, list):
        items = obj
    else:
        items = []
    for outbound in items:
        if not isinstance(outbound, dict):
            continue
        protocol = str(outbound.get("protocol") or "").lower()
        if protocol not in ("vless", "vmess", "trojan", "shadowsocks", "ss"):
            continue
        stream = outbound.get("streamSettings") if isinstance(outbound.get("streamSettings"), dict) else {}
        fields = _stream_fields(stream)
        tag = str(outbound.get("tag") or "")
        settings = outbound.get("settings") if isinstance(outbound.get("settings"), dict) else {}
        network = fields["network"]
        security = fields["security"]
        if protocol == "vless":
            vnext = settings.get("vnext") if isinstance(settings.get("vnext"), list) else []
            if not vnext or not isinstance(vnext[0], dict):
                continue
            server_obj = vnext[0]
            users = server_obj.get("users") if isinstance(server_obj.get("users"), list) else []
            if not users or not isinstance(users[0], dict):
                continue
            user = users[0]
            server = str(server_obj.get("address") or "")
            try:
                port = int(server_obj.get("port") or 0)
            except (TypeError, ValueError):
                continue
            uuid = str(user.get("id") or "")
            if not server or not uuid or security not in ("tls", "reality"):
                continue
            params = {
                "encryption": str(user.get("encryption") or "none"), "security": security,
                "type": network, "sni": fields["sni"] or fields["ws_host"] or server,
                "host": fields["ws_host"], "path": fields["ws_path"],
                "serviceName": fields["service_name"], "flow": str(user.get("flow") or ""),
                "pbk": fields["pbk"], "sid": fields["sid"], "fp": fields["fp"],
                "allowInsecure": "1" if _truthy((stream.get("tlsSettings") or {}).get("allowInsecure")) else "",
            }
            links.append(_encode_uri("vless", uuid, server, port, params, tag or server))
        elif protocol == "vmess":
            vnext = settings.get("vnext") if isinstance(settings.get("vnext"), list) else []
            if not vnext or not isinstance(vnext[0], dict):
                continue
            server_obj = vnext[0]
            users = server_obj.get("users") if isinstance(server_obj.get("users"), list) else []
            if not users or not isinstance(users[0], dict):
                continue
            user = users[0]
            server = str(server_obj.get("address") or "")
            try:
                port = int(server_obj.get("port") or 0)
            except (TypeError, ValueError):
                continue
            uuid = str(user.get("id") or "")
            if not server or not uuid:
                continue
            payload = {
                "v": "2", "ps": tag or server, "add": server, "port": str(port), "id": uuid,
                "aid": str(user.get("alterId") or 0), "scy": str(user.get("security") or "auto"),
                "net": network, "type": "none", "host": fields["ws_host"], "path": fields["ws_path"],
                "tls": "tls" if security == "tls" else "", "sni": fields["sni"],
            }
            encoded = base64.b64encode(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            ).decode("ascii")
            links.append("vmess://" + encoded)
        elif protocol == "trojan":
            servers = settings.get("servers") if isinstance(settings.get("servers"), list) else []
            if not servers or not isinstance(servers[0], dict):
                continue
            server_obj = servers[0]
            server = str(server_obj.get("address") or "")
            try:
                port = int(server_obj.get("port") or 0)
            except (TypeError, ValueError):
                continue
            password = str(server_obj.get("password") or "")
            if not server or not password:
                continue
            params = {
                "security": "tls", "type": network, "sni": fields["sni"] or server,
                "host": fields["ws_host"], "path": fields["ws_path"],
                "serviceName": fields["service_name"],
                "allowInsecure": "1" if _truthy((stream.get("tlsSettings") or {}).get("allowInsecure")) else "",
            }
            links.append(_encode_uri("trojan", password, server, port, params, tag or server))
        elif protocol in ("shadowsocks", "ss"):
            servers = settings.get("servers") if isinstance(settings.get("servers"), list) else []
            if not servers or not isinstance(servers[0], dict):
                continue
            server_obj = servers[0]
            server = str(server_obj.get("address") or "")
            try:
                port = int(server_obj.get("port") or 0)
            except (TypeError, ValueError):
                continue
            method = str(server_obj.get("method") or "")
            password = str(server_obj.get("password") or "")
            if not server or not method or not password:
                continue
            userinfo = base64.b64encode(f"{method}:{password}".encode("utf-8")).decode("ascii")
            remark = "#" + urllib.parse.quote(tag, safe="") if tag else ""
            links.append(f"ss://{userinfo}@{_endpoint(server, port)}{remark}")
    return links


def parse_structured_links(raw: str) -> list[str]:
    """Convert Clash YAML, Xray/v2ray JSON or common URI-list base64 into URI links."""
    text = (raw or "").lstrip("\ufeff").strip()
    if not text:
        return []
    # Base64 subscription that decodes to URIs, Clash YAML or JSON.
    candidates = [text]
    if "://" not in text and text[:1] not in ("{", "[") and "proxies:" not in text:
        decoded = _b64decode(text)
        if decoded:
            candidates.insert(0, decoded)
    for content in candidates:
        stripped = content.lstrip("\ufeff").strip()
        if "://" in stripped and not stripped.startswith(("{", "[")):
            links = [line.strip() for line in stripped.splitlines() if line.strip().startswith(("vless://", "vmess://", "trojan://", "ss://"))]
            if links:
                return links
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                obj = json.loads(stripped)
            except ValueError:
                obj = None
            if obj is not None:
                links = _xray_outbound_links(obj)
                if links:
                    return links
        if "proxies:" in stripped:
            links = _clash_to_links(stripped)
            if links:
                return links
    return []


# --- system tray icon (pystray) ----------------------------------------------

class TrayIcon:
    def __init__(
        self,
        on_open,
        on_rotate,
        on_disconnect,
        on_exit,
    ) -> None:
        self._on_open = on_open
        self._on_rotate = on_rotate
        self._on_disconnect = on_disconnect
        self._on_exit = on_exit
        self._icon = None
        self._thread: threading.Thread | None = None
        self._available = False

    def _run_callback(self, callback) -> None:
        try:
            callback()
        except Exception:
            pass

    def start(self) -> bool:
        if self._icon is not None:
            return self._available
        try:
            import pystray
            from PIL import Image, ImageDraw

            image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            draw.rounded_rectangle((2, 2, 62, 62), radius=16, fill=(91, 140, 255, 255))
            try:
                from PIL import ImageFont
                font = ImageFont.truetype("segoeuib.ttf", 26)
            except Exception:
                font = None
            if font is not None:
                draw.text((32, 32), "OC", fill=(255, 255, 255, 255), font=font, anchor="mm")
            else:
                draw.text((18, 20), "OC", fill=(255, 255, 255, 255))

            menu = pystray.Menu(
                pystray.MenuItem("Открыть", lambda _icon, _item: self._run_callback(self._on_open), default=True),
                pystray.MenuItem("Сменить IP", lambda _icon, _item: self._run_callback(self._on_rotate)),
                pystray.MenuItem("Отключить VPN", lambda _icon, _item: self._run_callback(self._on_disconnect)),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Выход", lambda _icon, _item: self._run_callback(self._on_exit)),
            )
            icon = pystray.Icon("OpenCodeVPN", image, "OpenCode VPN", menu)
            self._icon = icon
            self._thread = threading.Thread(target=icon.run, daemon=True, name="tray-icon")
            self._thread.start()
            self._available = True
            return True
        except Exception:
            self._icon = None
            self._available = False
            return False

    @property
    def available(self) -> bool:
        return self._available

    def notify(self, title: str, message: str) -> None:
        if self._icon is None:
            return
        try:
            self._icon.notify(message, title)
        except Exception:
            pass

    def stop(self) -> None:
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass
        self._icon = None
        self._available = False


def self_test() -> None:
    assert mask_url("https://sub.example.com/secret-token?x=1") == "https://sub.example.com/…"
    assert "secret-token" not in redact_urls("error https://sub.example.com/secret-token?x=1 failed")
    if os.name == "nt":
        protected = secret_protect("https://sub.example.com/token")
        assert protected.startswith(_DPAPI_PREFIX)
        assert secret_unprotect(protected) == "https://sub.example.com/token"
    info = parse_userinfo_header("upload=10; download=20; total=100; expire=1801307528")
    assert info == {"upload": 10, "download": 20, "total": 100, "expire": 1801307528}
    assert format_bytes(1024 ** 3) == "1.0 ГБ"
    sample_vless = "vless://11111111-2222-3333-4444-555555555555@example.com:443?security=tls&type=ws&path=%2Fws#Germany"
    clash = "proxies:\n  - name: Germany\n    type: vless\n    server: example.com\n    port: 443\n    uuid: 11111111-2222-3333-4444-555555555555\n    tls: true\n    network: ws\n    ws-opts:\n      path: /ws\n"
    assert parse_structured_links(clash)[0].startswith("vless://")
    xray = json.dumps({"outbounds": [{"protocol": "vless", "tag": "DE", "settings": {"vnext": [{"address": "example.com", "port": 443, "users": [{"id": "11111111-2222-3333-4444-555555555555"}]}]}, "streamSettings": {"network": "tcp", "security": "tls", "tlsSettings": {"serverName": "example.com"}}}]})
    assert parse_structured_links(xray)[0].startswith("vless://")
    assert parse_structured_links(base64.b64encode(sample_vless.encode()).decode())[0] == sample_vless
