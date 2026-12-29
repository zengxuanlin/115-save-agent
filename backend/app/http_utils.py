from __future__ import annotations

import ipaddress
import os
import socket
import urllib.request
from typing import Any
from urllib.parse import urlparse

import httpx


FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def is_fake_ip_host(url: str | None) -> bool:
    """Return True if the URL's hostname resolves into Clash/Mihomo Fake-IP space (198.18.0.0/15)."""
    if not url:
        return False
    try:
        host = (urlparse(url).hostname or "").strip()
        if not host:
            return False
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except Exception:
        return False
    for info in infos:
        addr = info[4][0] if info and len(info) > 4 else ""
        try:
            ip = ipaddress.ip_address(addr)
            if ip.version == 4 and ip in FAKE_IP_NET:
                return True
        except ValueError:
            continue
    return False


def format_httpx_error(exc: httpx.HTTPError) -> str:
    msg = str(exc).strip()
    if msg:
        return msg
    cause = exc.__cause__
    if cause is not None:
        cause_msg = str(cause).strip()
        return f"{type(cause).__name__}: {cause_msg}" if cause_msg else type(cause).__name__
    return "连接失败或被中断"


def is_loopback_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in ("localhost", "127.0.0.1", "::1")


def get_system_http_proxy() -> str | None:
    """Resolve an HTTP(S) proxy URL from environment variables or OS system proxy settings.

    Reads env vars first, then falls back to `urllib.request.getproxies()` (which covers
    macOS System Proxy / `scutil --proxy` and Windows Internet Settings). Ignores SOCKS-only
    entries to avoid failing when `socksio` is not installed.
    """
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        val = (os.environ.get(key) or "").strip()
        if val.startswith(("http://", "https://")):
            return val

    try:
        sys_proxies = urllib.request.getproxies()
    except Exception:
        return None

    for key in ("https", "http"):
        val = str(sys_proxies.get(key) or "").strip()
        if val.startswith(("http://", "https://")):
            return val

    return None


def httpx_client_kwargs_for_url(
    target_url: str | None,
    *,
    timeout: float,
    follow_redirects: bool = True,
    explicit_proxy: str | None = None,
) -> dict[str, Any]:
    cleaned_proxy = (explicit_proxy or "").strip()
    if cleaned_proxy:
        if not cleaned_proxy.startswith(("http://", "https://")):
            raise ValueError("代理地址仅支持 http:// 或 https:// 协议（如 http://127.0.0.1:7897）")
        return {
            "proxy": cleaned_proxy,
            "timeout": timeout,
            "follow_redirects": follow_redirects,
            "trust_env": False,
        }
    if is_loopback_url(target_url):
        return {
            "timeout": timeout,
            "follow_redirects": follow_redirects,
            "trust_env": False,
        }
    proxy = get_system_http_proxy()
    if proxy:
        return {
            "proxy": proxy,
            "timeout": timeout,
            "follow_redirects": follow_redirects,
            "trust_env": False,
        }
    return {
        "timeout": timeout,
        "follow_redirects": follow_redirects,
        "trust_env": True,
    }


def build_async_client(
    target_url: str | None = None,
    *,
    timeout: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
    follow_redirects: bool = True,
    explicit_proxy: str | None = None,
) -> httpx.AsyncClient:
    if transport is not None:
        return httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )
    kwargs = httpx_client_kwargs_for_url(
        target_url,
        timeout=timeout,
        follow_redirects=follow_redirects,
        explicit_proxy=explicit_proxy,
    )
    return httpx.AsyncClient(**kwargs)
