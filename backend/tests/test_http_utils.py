from __future__ import annotations

import asyncio
import socket
import urllib.request

import httpx

from app import http_utils
from app.http_utils import (
    build_async_client,
    format_httpx_error,
    get_system_http_proxy,
    is_fake_ip_host,
    is_loopback_url,
)


def test_is_loopback_url():
    assert is_loopback_url("http://127.0.0.1:11434/v1/chat/completions") is True
    assert is_loopback_url("http://localhost:8000/api/health") is True
    assert is_loopback_url("http://[::1]:11434/v1") is True
    assert is_loopback_url("https://115.com/?ct=offline&ac=space") is False
    assert is_loopback_url(None) is False


def test_get_system_http_proxy_env_and_fallback(monkeypatch):
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setattr(
        urllib.request,
        "getproxies",
        lambda: {"https": "http://127.0.0.1:7897", "http": "http://127.0.0.1:7897"},
    )
    assert get_system_http_proxy() == "http://127.0.0.1:7897"

    # Env var takes precedence over system proxy
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9000")
    assert get_system_http_proxy() == "http://127.0.0.1:9000"

    # Ignores SOCKS-only entries
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"all": "socks5://127.0.0.1:7897"})
    assert get_system_http_proxy() is None


def test_build_async_client_transport_and_loopback(monkeypatch):
    monkeypatch.setattr(http_utils, "get_system_http_proxy", lambda: "http://127.0.0.1:7897")

    # Loopback skips proxy
    kw_local = http_utils.httpx_client_kwargs_for_url("http://127.0.0.1:11434/v1", timeout=10.0)
    assert "proxy" not in kw_local
    assert kw_local["trust_env"] is False

    # External URL picks resolved system proxy
    kw_ext = http_utils.httpx_client_kwargs_for_url("https://115.com/?ct=offline&ac=space", timeout=10.0)
    assert kw_ext["proxy"] == "http://127.0.0.1:7897"
    assert kw_ext["trust_env"] is False

    # Provided transport bypasses proxy setup cleanly
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    async def run_check():
        async with build_async_client(
            "https://115.com/",
            transport=httpx.MockTransport(handler),
        ) as client:
            resp = await client.get("https://115.com/")
            return resp.json()

    assert asyncio.run(run_check()) == {"ok": True}


def test_format_httpx_error_and_fake_ip(monkeypatch):
    # Non-empty message returned directly
    err_with_msg = httpx.ConnectError("Connection refused")
    assert format_httpx_error(err_with_msg) == "Connection refused"

    # Empty message falls back to __cause__
    err_with_cause = httpx.ConnectError("")
    err_with_cause.__cause__ = ConnectionResetError("reset by peer")
    assert "ConnectionResetError" in format_httpx_error(err_with_cause)
    assert "reset by peer" in format_httpx_error(err_with_cause)

    # Empty message with no cause returns readable default
    assert format_httpx_error(httpx.ConnectError("")) == "连接失败或被中断"

    # Fake-IP detection (198.18.0.0/15)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.1.175", 0))],
    )
    assert is_fake_ip_host("https://115.com/") is True

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, type=0: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("47.113.23.100", 0))],
    )
    assert is_fake_ip_host("https://webapi.115.com/files") is False


def test_explicit_proxy_override_and_validation(monkeypatch):
    import pytest

    monkeypatch.setattr(http_utils, "get_system_http_proxy", lambda: "http://127.0.0.1:7897")

    kw = http_utils.httpx_client_kwargs_for_url(
        "https://api.themoviedb.org/3/configuration",
        timeout=15.0,
        explicit_proxy="http://127.0.0.1:7890",
    )
    assert kw["proxy"] == "http://127.0.0.1:7890"
    assert kw["trust_env"] is False

    with pytest.raises(ValueError, match="http://"):
        http_utils.httpx_client_kwargs_for_url(
            "https://api.themoviedb.org/3/configuration",
            timeout=15.0,
            explicit_proxy="socks5://127.0.0.1:1080",
        )
