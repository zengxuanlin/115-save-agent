from __future__ import annotations

import asyncio
import httpx

from app.parser import extract_resources, fetch_webpage, is_safe_public_url


def test_extract_magnet_ed2k_direct_and_shares():
    sample = """
    这里有几个资源：
    磁力1：magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&amp;dn=Ubuntu%2024.04.iso
    磁力重复：magnet:?xt=urn:btih:0123456789ABCDEF0123456789ABCDEF01234567&dn=Dup
    电驴：ed2k://|file|My.Movie.1080p.mkv|123456789|0123456789ABCDEF0123456789ABCDEF|/
    直链：https://cdn.example.com/files/archive.torrent
    分享1：https://115.com/s/sw3abc123?password=wxyz
    分享2：https://115cdn.com/s/sw3def456 提取码：12ab
    分享3：https://anxia.com/s/sw3ghi789，访问码: q9z8
    普通网页：https://forum.example.com/topic/42
    """
    res = extract_resources(sample)

    assert len(res["magnets"]) == 1
    assert res["magnets"][0]["title"] == "Ubuntu 24.04.iso"

    assert len(res["ed2ks"]) == 1
    assert res["ed2ks"][0]["title"] == "My.Movie.1080p.mkv"

    assert len(res["direct_files"]) == 1
    assert res["direct_files"][0]["title"] == "archive.torrent"

    assert len(res["shares"]) == 3
    by_code = {s["share_code"]: s["receive_code"] for s in res["shares"]}
    assert by_code["sw3abc123"] == "wxyz"
    assert by_code["sw3def456"] == "12ab"
    assert by_code["sw3ghi789"] == "q9z8"

    assert res["webpage_urls"] == ["https://forum.example.com/topic/42"]


def test_single_share_code_before_url():
    text = "提取码: k7m9 链接在这 https://115.com/s/sw3onlyone"
    res = extract_resources(text)
    assert len(res["shares"]) == 1
    assert res["shares"][0]["receive_code"] == "k7m9"


def test_ssrf_url_safety_check():
    assert is_safe_public_url("https://example.com/post") is True
    assert is_safe_public_url("http://127.0.0.1:8000/api") is False
    assert is_safe_public_url("http://localhost/admin") is False
    assert is_safe_public_url("http://192.168.1.10/status") is False
    assert is_safe_public_url("http://10.0.0.1/internal") is False
    assert is_safe_public_url("http://169.254.169.254/latest/meta-data") is False
    assert is_safe_public_url("file:///etc/passwd") is False


def test_fetch_webpage_extracts_links_from_html():
    html_body = """
    <html>
      <head><title>测试资源贴</title></head>
      <body>
        <h1>资源列表</h1>
        <a href="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa&amp;dn=DemoFile">磁力</a>
        <p>还有分享 https://115.com/s/sw3html99 提取码：abcd</p>
      </body>
    </html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html_body, headers={"content-type": "text/html; charset=utf-8"})

    page = asyncio.run(fetch_webpage("https://example.com/post", transport=httpx.MockTransport(handler)))
    assert page["ok"] is True
    assert page["title"] == "测试资源贴"
    assert len(page["resources"]["magnets"]) == 1
    assert page["resources"]["magnets"][0]["title"] == "DemoFile"
    assert len(page["resources"]["shares"]) == 1
    assert page["resources"]["shares"][0]["receive_code"] == "abcd"
    assert page["likely_js_or_auth_wall"] is False
