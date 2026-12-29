from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.client_115 import Pan115Client, Pan115Error, extract_uid_from_cookie, normalize_cookie


FAKE_COOKIE = "UID=123456_A1_999; CID=abcdef; SEID=xyz123"


def test_cookie_helpers():
    assert normalize_cookie("Cookie: UID=1;  CID=2\n") == "UID=1; CID=2"
    assert extract_uid_from_cookie(FAKE_COOKIE) == "123456"


def test_verify_cookie_success():
    def handler(request: httpx.Request) -> httpx.Response:
        if "my.115.com" in str(request.url):
            assert request.headers.get("Cookie") == FAKE_COOKIE
            return httpx.Response(
                200,
                json={"state": True, "data": {"user_id": 123456, "user_name": "测试用户", "vip": 1, "face": ""}},
            )
        if "index_info" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "state": True,
                    "data": {
                        "space_info": {
                            "all_total": {"size_format": "115 TB"},
                            "all_use": {"size_format": "10 TB"},
                            "all_remain": {"size_format": "105 TB"},
                        }
                    },
                },
            )
        return httpx.Response(404)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    res = asyncio.run(client.verify_cookie())
    assert res["ok"] is True
    assert res["user_name"] == "测试用户"
    assert res["space_info"]["remain_text"] == "105 TB"


def test_list_folders_order_retry_quirk():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        order = request.url.params.get("o", "")
        calls.append(order)
        if order == "user_ptime":
            return httpx.Response(200, json={"state": False, "errno": 20130827, "order": "file_name"})
        return httpx.Response(
            200,
            json={
                "state": True,
                "path": [{"cid": 0, "name": "根目录"}, {"cid": 111, "name": "影视"}],
                "data": [
                    {"cid": "222", "n": "电影"},  # folder (no fid)
                    {"cid": "111", "fid": "999", "n": "movie.mkv"},  # file (has fid) -> must filter out
                ],
            },
        )

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    res = asyncio.run(client.list_folders("111"))
    assert calls == ["user_ptime", "file_name"]
    assert res["folders"] == [{"cid": "222", "name": "电影"}]
    assert res["breadcrumbs"][-1] == {"cid": "111", "name": "影视"}


def test_create_folder_already_exists_fallback():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and "/files/add" in str(request.url):
            return httpx.Response(200, json={"state": False, "errno": 20004, "error": "文件夹已存在"})
        if request.method == "GET" and "/files" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "state": True,
                    "path": [{"cid": 0, "name": "根目录"}],
                    "data": [{"cid": "555", "n": "已有目录"}],
                },
            )
        return httpx.Response(404)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    res = asyncio.run(client.create_folder("0", "已有目录"))
    assert res == {"cid": "555", "name": "已有目录", "already_existed": True}


def test_share_info_and_receive():
    def handler(request: httpx.Request) -> httpx.Response:
        if "/share/snap" in str(request.url):
            if request.url.params.get("receive_code") != "abcd":
                return httpx.Response(200, json={"state": False, "errno": 4100008, "error": "请输入访问码"})
            return httpx.Response(
                200,
                json={
                    "state": True,
                    "data": {
                        "count": 2,
                        "shareinfo": {"share_title": "精选资料"},
                        "userinfo": {"user_id": "888"},
                        "list": [
                            {"cid": "10", "n": "目录A"},
                            {"fid": "20", "n": "说明.txt"},
                        ],
                    },
                },
            )
        if "/share/receive" in str(request.url):
            return httpx.Response(200, json={"state": True})
        return httpx.Response(404)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    missing = asyncio.run(client.get_share_info("sw3test", ""))
    assert missing["ok"] is False
    assert missing["need_password"] is True

    ok = asyncio.run(client.receive_share("sw3test", "abcd", "111"))
    assert ok["status"] == "success"


def test_add_offline_task_statuses():
    scenario = {"mode": "success"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "offline" in str(request.url):
            return httpx.Response(200, json={"sign": "sig", "time": 1700000000, "uid": "123456"})
        if request.method == "POST" and "lixian" in str(request.url):
            if scenario["mode"] == "success":
                return httpx.Response(200, json={"state": True})
            if scenario["mode"] == "exists":
                return httpx.Response(200, json={"state": False, "errcode": 10008, "error_msg": "任务已存在"})
            return httpx.Response(200, json={"state": False, "errcode": 911, "error_msg": "需要验证"})
        return httpx.Response(404, text=json.dumps({"url": str(request.url)}))

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    assert asyncio.run(client.add_offline_task("magnet:?xt=urn:btih:abc", "0"))["status"] == "success"

    scenario["mode"] = "exists"
    assert asyncio.run(client.add_offline_task("magnet:?xt=urn:btih:abc", "0"))["status"] == "warning"

    scenario["mode"] = "risk"
    r = asyncio.run(client.add_offline_task("magnet:?xt=urn:btih:abc", "0"))
    assert r["status"] == "error"
    assert "911" in r["message"]


def test_list_items_rename_and_move():
    seen_forms: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "/files" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "state": True,
                    "path": [{"cid": 0, "name": "根目录"}, {"cid": 100, "name": "默认目录"}],
                    "data": [
                        {"cid": "101", "n": "movie"},
                        {"cid": "100", "fid": "501", "n": "Spider.Man.2002.mkv", "s": 1024, "ico": "mkv"},
                    ],
                },
            )
        if request.method == "POST" and "/files/batch_rename" in str(request.url):
            body = request.content.decode("utf-8")
            seen_forms.append(("rename", body))
            if "risk" in body:
                return httpx.Response(200, json={"state": False, "errno": 911, "error": "需要验证"})
            return httpx.Response(200, json={"state": True})
        if request.method == "POST" and "/files/move" in str(request.url):
            seen_forms.append(("move", request.content.decode("utf-8")))
            return httpx.Response(200, json={"state": True})
        return httpx.Response(404)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))

    items = asyncio.run(client.list_items("100"))
    assert len(items["folders"]) == 1
    assert items["folders"][0]["cid"] == "101"
    assert len(items["files"]) == 1
    assert items["files"][0]["fid"] == "501"

    assert asyncio.run(client.rename_item("501", "蜘蛛侠(2002){tmdbid-557}"))["status"] == "success"
    assert asyncio.run(client.rename_item("501", "risk"))["status"] == "error"

    assert asyncio.run(client.move_items(["501"], "101"))["status"] == "success"
    # Self-move guard
    assert asyncio.run(client.move_items(["101"], "101"))["status"] == "error"
    assert any(kind == "rename" for kind, _ in seen_forms)
    assert any(kind == "move" and "pid=101" in body for kind, body in seen_forms)


def test_request_timeout_reports_exception_type_and_url():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("", request=request)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    with pytest.raises(Pan115Error) as exc_info:
        asyncio.run(client.add_offline_task("magnet:?xt=urn:btih:abc", "0"))
    assert "ReadTimeout" in exc_info.value.message
    assert "https://115.com/" in exc_info.value.message


def test_connect_error_surfaces_cause_and_retries(monkeypatch):
    from app import client_115

    # Case 1: cause surfaced on MockTransport ConnectError
    def fail_with_cause(request: httpx.Request) -> httpx.Response:
        err = httpx.ConnectError("", request=request)
        err.__cause__ = ConnectionResetError("boom reset")
        raise err

    c_fail = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(fail_with_cause))
    with pytest.raises(Pan115Error) as exc_info:
        asyncio.run(c_fail.list_items("0"))
    assert "ConnectionResetError" in exc_info.value.message
    assert "boom reset" in exc_info.value.message

    # Case 2: real-path retry recovers from transient ConnectError
    attempts = {"count": 0}

    class FlakyClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def request(self, method, url, params=None, data=None, headers=None):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise httpx.ConnectError("")
            return httpx.Response(200, json={"state": True, "data": [], "path": []})

    monkeypatch.setattr(Pan115Client, "_client", lambda self, timeout=None, target_url=None: FlakyClient())
    monkeypatch.setattr(client_115, "get_system_http_proxy", lambda: "http://127.0.0.1:7897")

    c_retry = Pan115Client(FAKE_COOKIE)
    res = asyncio.run(c_retry.list_items("0"))
    assert res["cid"] == "0"
    assert attempts["count"] == 2


def test_pan115_uses_direct_by_default_and_proxy_only_for_fake_ip(monkeypatch):
    from app import client_115

    recorded_kwargs: list[dict] = []

    def fake_async_client(**kwargs):
        recorded_kwargs.append(kwargs)
        return object()

    monkeypatch.setattr(client_115.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(client_115, "get_system_http_proxy", lambda: "http://127.0.0.1:7897")

    c = Pan115Client(FAKE_COOKIE)

    # Normal host (non-Fake-IP) -> direct connection, no proxy
    monkeypatch.setattr(client_115, "is_fake_ip_host", lambda url: False)
    c._client(target_url="https://webapi.115.com/files")
    assert recorded_kwargs[-1]["trust_env"] is False
    assert "proxy" not in recorded_kwargs[-1]

    # Clash Fake-IP host -> uses system proxy so TCP handshake doesn't hang
    monkeypatch.setattr(client_115, "is_fake_ip_host", lambda url: True)
    c._client(target_url="https://115.com/")
    assert recorded_kwargs[-1]["proxy"] == "http://127.0.0.1:7897"
    assert recorded_kwargs[-1]["trust_env"] is False


def test_list_offline_tasks_and_add_returns_info_hash():
    def handler(request: httpx.Request) -> httpx.Response:
        if "ac=space" in str(request.url):
            return httpx.Response(200, json={"sign": "sig", "time": 1700000000, "uid": "123456"})
        if "ac=add_task_url" in str(request.url):
            return httpx.Response(200, json={"state": True, "info_hash": "7FB9D4FAA2A1"})
        if "ac=task_lists" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "state": True,
                    "page": 1,
                    "page_count": 1,
                    "count": 5,
                    "tasks": [
                        {"info_hash": "HASH2", "name": "Done.mkv", "size": 1073741824, "percentDone": 100, "status": 2, "add_time": 1700000001},
                        {"info_hash": "HASH1", "name": "Active.mkv", "size": 52428800, "percentDone": 42.5, "status": 1, "add_time": 1700000002},
                        {"info_hash": "HASH4", "name": "Searching.mkv", "size": 0, "percentDone": 0, "status": 4},
                        {"info_hash": "HASH0", "name": "Queued.mkv", "size": 0, "percentDone": 0, "status": 0},
                        {"info_hash": "HASHF", "name": "Failed.mkv", "size": 100, "percentDone": 12, "status": -1},
                    ],
                },
            )
        return httpx.Response(404)

    client = Pan115Client(FAKE_COOKIE, transport=httpx.MockTransport(handler))
    added = asyncio.run(client.add_offline_task("magnet:?xt=urn:btih:7FB9D4FAA2A1", "0"))
    assert added["status"] == "success"
    assert added["info_hash"] == "7fb9d4faa2a1"

    listing = asyncio.run(client.list_offline_tasks(page=1))
    assert listing["count"] == 5
    by_hash = {t["info_hash"]: t for t in listing["tasks"]}
    assert by_hash["hash2"]["status"] == "completed"
    assert by_hash["hash2"]["size_text"] == "1.00 GB"
    assert by_hash["hash1"]["status"] == "downloading"
    assert by_hash["hash1"]["percent"] == 42.5
    assert by_hash["hash4"]["status"] == "searching"
    assert by_hash["hash0"]["status"] == "queued"
    assert by_hash["hashf"]["status"] == "failed"
