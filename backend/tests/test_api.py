from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.routers import agent as agent_router
from app.routers import pan115 as pan115_router
from app import llm_agent


client = TestClient(app)


def test_health():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_verify_requires_cookie_header():
    resp = client.post("/api/115/verify")
    assert resp.status_code == 400
    assert "X-115-Cookie" in resp.json()["detail"]


def test_analyze_stage1_defaults_to_default_folder():
    resp = client.post(
        "/api/agent/analyze",
        json={
            "message": "帮我存这个电影 magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Inception.2010.4K.BluRay.mkv",
            "default_folder": {"cid": "100", "name": "待整理"},
            "categories": [
                {"name": "电影", "cid": "900", "folder_name": "影视/电影", "keywords": ["4k", "bluray"]}
            ],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "regex"
    assert len(data["tasks"]) == 1
    assert data["tasks"][0]["type"] == "offline"
    assert data["tasks"][0]["target_cid"] == "100"
    assert data["tasks"][0]["target_folder_name"] == "待整理"
    assert data["tasks"][0]["create_subfolder"] == ""


def test_execute_tasks_with_mocked_client(monkeypatch):
    class FakeClient:
        def __init__(self, cookie: str) -> None:
            self.cookie = cookie

        async def create_folder(self, pid: str, cname: str):
            return {"cid": "777", "name": cname, "already_existed": False}

        async def add_offline_task(self, url: str, wp_path_id: str):
            assert wp_path_id == "777"
            return {"status": "success", "message": "已提交离线下载任务"}

        async def receive_share(self, share_code: str, receive_code: str, target_cid: str):
            assert share_code == "sw3abc"
            assert receive_code == "1234"
            return {"status": "success", "message": "转存成功"}

    monkeypatch.setattr(pan115_router, "Pan115Client", FakeClient)

    resp = client.post(
        "/api/115/execute",
        headers={"X-115-Cookie": "UID=1_A1_2; CID=x; SEID=y"},
        json={
            "tasks": [
                {
                    "id": "t1",
                    "type": "offline",
                    "url": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                    "target_cid": "100",
                    "target_folder_name": "下载",
                    "create_subfolder": "新合集",
                },
                {
                    "id": "t2",
                    "type": "share",
                    "url": "https://115.com/s/sw3abc",
                    "share_code": "sw3abc",
                    "receive_code": "1234",
                    "target_cid": "200",
                    "target_folder_name": "分享",
                    "create_subfolder": "",
                },
            ]
        },
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) == 2
    assert results[0]["status"] == "success"
    assert results[0]["resolved_cid"] == "777"
    assert results[0]["resolved_folder_name"] == "下载/新合集"
    assert results[1]["status"] == "success"


def test_tmdb_test_and_search_endpoints(monkeypatch):
    missing = client.post("/api/agent/test-tmdb")
    assert missing.status_code == 400

    seen_proxies: list[str | None] = []

    class FakeTmdbClient:
        def __init__(self, base_url: str, api_key: str, proxy: str | None = None) -> None:
            self.base_url = base_url
            self.api_key = api_key
            self.proxy = proxy
            seen_proxies.append(proxy)

        async def test_connection(self):
            return {"ok": True, "message": "TMDB 连接成功"}

        async def search_media(self, query: str, year=None, media_type="multi", language="zh-CN"):
            return [
                {
                    "tmdb_id": 557,
                    "media_type": "movie",
                    "title": "蜘蛛侠",
                    "original_title": "Spider-Man",
                    "year": "2002",
                    "overview": "",
                    "formatted_folder_name": "蜘蛛侠(2002){tmdbid-557}",
                }
            ]

    monkeypatch.setattr(agent_router, "TmdbClient", FakeTmdbClient)
    monkeypatch.setattr(llm_agent, "TmdbClient", FakeTmdbClient)

    headers = {
        "X-TMDB-Base-Url": "https://api.themoviedb.org/3",
        "X-TMDB-Api-Key": "fake_key",
        "X-TMDB-Proxy": "http://127.0.0.1:7890",
    }
    test_resp = client.post("/api/agent/test-tmdb", headers=headers)
    assert test_resp.status_code == 200
    assert test_resp.json()["ok"] is True

    search_resp = client.post(
        "/api/agent/tmdb/search",
        headers=headers,
        json={"query": "蜘蛛侠", "year": 2002, "media_type": "movie"},
    )
    assert search_resp.status_code == 200
    assert search_resp.json()["results"][0]["formatted_folder_name"] == "蜘蛛侠(2002){tmdbid-557}"
    assert seen_proxies == ["http://127.0.0.1:7890", "http://127.0.0.1:7890"]

    # Stage 1 no longer triggers premature TMDB naming before real files land in default_folder
    analyze_untagged = client.post(
        "/api/agent/analyze",
        headers=headers,
        json={
            "message": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Spider.Man.2002.1080p.BluRay.mkv",
            "default_folder": {"cid": "100", "name": "待整理"},
        },
    )
    assert analyze_untagged.status_code == 200
    data1 = analyze_untagged.json()
    assert data1["tasks"][0]["target_cid"] == "100"
    assert data1["tasks"][0]["create_subfolder"] == ""
    assert not any(tr["tool"] == "search_tmdb" for tr in data1["tool_traces"])


def test_offline_tasks_endpoint(monkeypatch):
    missing = client.get("/api/115/offline/tasks")
    assert missing.status_code == 400

    class FakeOfflineClient:
        def __init__(self, cookie: str) -> None:
            self.cookie = cookie

        async def list_offline_tasks(self, page: int = 1):
            return {
                "page": page,
                "page_count": 1,
                "count": 1,
                "tasks": [
                    {
                        "info_hash": "7fb9d4fa",
                        "name": "Spider.Man.2002.mkv",
                        "size": 1024,
                        "size_text": "1.00 KB",
                        "percent": 100.0,
                        "raw_status": 2,
                        "status": "completed",
                        "status_text": "已完成",
                        "file_id": "123",
                        "wp_path_id": "100",
                        "add_time": 1700000000,
                        "url": "magnet:?xt=urn:btih:7fb9d4fa",
                    }
                ],
            }

    monkeypatch.setattr(pan115_router, "Pan115Client", FakeOfflineClient)

    resp = client.get(
        "/api/115/offline/tasks?page=1",
        headers={"X-115-Cookie": "UID=1_A1_2; CID=x; SEID=y"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["tasks"][0]["status"] == "completed"
