from __future__ import annotations

import json as pyjson

import httpx
from fastapi.testclient import TestClient

from app import llm_agent
from app.main import app
from app.routers import pan115 as pan115_router


client = TestClient(app)


class FakePan115ForOrganize:
    def __init__(self, cookie: str) -> None:
        self.cookie = cookie

    async def list_items(self, cid: str = "0"):
        if cid == "100":
            return {
                "cid": "100",
                "breadcrumbs": [{"cid": "100", "name": "媒体库"}],
                "folders": [
                    {"cid": "101", "id": "101", "name": "movie", "is_dir": True},
                    {"cid": "102", "id": "102", "name": "tv", "is_dir": True},
                    {"cid": "201", "id": "201", "name": "新建文件夹1", "is_dir": True},
                    {"cid": "202", "id": "202", "name": "盗梦空间(2010){tmdbid-27205}", "is_dir": True},
                ],
                "files": [
                    {"fid": "301", "id": "301", "name": "Breaking.Bad.S01E01.1080p.mkv", "is_dir": False, "size": 1000, "ico": "mkv"},
                ],
            }
        if cid == "201":
            return {
                "cid": "201",
                "breadcrumbs": [],
                "folders": [],
                "files": [
                    {"fid": "401", "id": "401", "name": "Spider.Man.2002.1080p.BluRay.mkv", "is_dir": False, "size": 2000, "ico": "mkv"},
                ],
            }
        return {"cid": cid, "breadcrumbs": [], "folders": [], "files": []}

    async def list_folders(self, cid: str = "0"):
        res = await self.list_items(cid)
        return {
            "cid": res["cid"],
            "folders": [{"cid": f["cid"], "name": f["name"]} for f in res["folders"]],
            "breadcrumbs": res["breadcrumbs"],
        }


class FakeTmdbClient:
    def __init__(self, base_url: str, api_key: str, proxy: str | None = None) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.proxy = proxy

    async def search_media(self, query: str, year=None, media_type="multi", language="zh-CN"):
        q = query.lower()
        if "spider" in q or "蜘蛛" in q:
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
        if "breaking" in q or "绝命" in q:
            return [
                {
                    "tmdb_id": 1396,
                    "media_type": "tv",
                    "title": "绝命毒师",
                    "original_title": "Breaking Bad",
                    "year": "2008",
                    "overview": "",
                    "formatted_folder_name": "绝命毒师(2008){tmdbid-1396}",
                }
            ]
        return []


def test_organize_plan_requires_cookie():
    resp = client.post(
        "/api/agent/organize/plan",
        json={"default_folder": {"cid": "100", "name": "媒体库"}},
    )
    assert resp.status_code == 400
    assert "X-115-Cookie" in resp.json()["detail"]


def test_organize_plan_regex_and_tmdb_inspects_inner_files(monkeypatch):
    monkeypatch.setattr(llm_agent, "Pan115Client", FakePan115ForOrganize)
    monkeypatch.setattr(llm_agent, "TmdbClient", FakeTmdbClient)

    resp = client.post(
        "/api/agent/organize/plan",
        headers={
            "X-115-Cookie": "UID=1_A1_2; CID=x; SEID=y",
            "X-TMDB-Base-Url": "https://api.themoviedb.org/3",
            "X-TMDB-Api-Key": "fake_key",
        },
        json={
            "default_folder": {"cid": "100", "name": "媒体库"},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "regex"

    by_id = {item["file_id"]: item for item in data["items"]}
    # Reserved movie/tv category folders must NOT appear as pending items
    assert "101" not in by_id
    assert "102" not in by_id

    # Ambiguous folder inspected -> Spider.Man.2002 -> rename_and_move to movie
    amb = by_id["201"]
    assert amb["sample_files"] == ["Spider.Man.2002.1080p.BluRay.mkv"]
    assert amb["action"] == "rename_and_move"
    assert amb["new_folder_name"] == "蜘蛛侠(2002){tmdbid-557}"
    assert amb["target_cid"] == "101"
    assert amb["target_folder_name"] == "媒体库/movie"
    assert amb["tmdb_id"] == 557

    # Already-compliant folder with tmdbid tag -> must NOT re-query TMDB or rename
    tagged = by_id["202"]
    assert tagged["new_folder_name"] == ""
    assert tagged["tmdb_id"] is None

    # Loose single file -> wrap_and_move into tv/绝命毒师(2008){tmdbid-1396}
    loose = by_id["301"]
    assert loose["action"] == "wrap_and_move"
    assert loose["new_folder_name"] == "绝命毒师(2008){tmdbid-1396}"
    assert loose["target_cid"] == "102"
    assert loose["target_folder_name"] == "媒体库/tv"
    assert loose["tmdb_id"] == 1396


def test_organize_plan_llm_validates_cids(monkeypatch):
    monkeypatch.setattr(llm_agent, "Pan115Client", FakePan115ForOrganize)
    seen_prompts: list[str] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, url: str, headers=None, json=None):
            seen_prompts.append(json["messages"][0]["content"])
            payload = {
                "reply": "已生成整理方案。",
                "items": [
                    {
                        "file_id": "201",
                        "action": "rename_and_move",
                        "new_folder_name": "蜘蛛侠(2002){tmdbid-557}",
                        "target_cid": "101",
                        "target_folder_name": "movie",
                        "tmdb_id": 557,
                        "tmdb_media_type": "movie",
                        "reason": "内部文件为蜘蛛侠 2002",
                    },
                    {
                        "file_id": "301",
                        "action": "wrap_and_move",
                        "new_folder_name": "绝命毒师(2008){tmdbid-1396}",
                        "target_cid": "999999",
                        "target_folder_name": "不存在",
                        "reason": "测试幻觉 CID 校验",
                    },
                ],
            }
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "```json\n" + pyjson.dumps(payload, ensure_ascii=False) + "\n```",
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr(llm_agent.httpx, "AsyncClient", FakeAsyncClient)

    resp = client.post(
        "/api/agent/organize/plan",
        headers={
            "X-115-Cookie": "UID=1_A1_2; CID=x; SEID=y",
            "X-LLM-Base-Url": "https://fake-llm.example.com/v1",
            "X-LLM-Api-Key": "fake_key",
            "X-LLM-Model": "fake-model",
        },
        json={"default_folder": {"cid": "100", "name": "媒体库"}},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "llm"
    assert "Spider.Man.2002.1080p.BluRay.mkv" in seen_prompts[0]
    assert "媒体库/movie" in seen_prompts[0]

    by_id = {item["file_id"]: item for item in data["items"]}
    assert by_id["201"]["target_cid"] == "101"
    assert by_id["201"]["target_folder_name"] == "媒体库/movie"
    assert by_id["301"]["target_cid"] == "100"  # hallucinated 999999 fell back safely
    assert any("999999" in w for w in data["warnings"])


def test_execute_organize_calls_rename_create_and_move(monkeypatch):
    calls: list[tuple] = []

    class FakeExecClient:
        def __init__(self, cookie: str) -> None:
            self.cookie = cookie

        async def rename_item(self, file_id: str, new_name: str):
            calls.append(("rename", file_id, new_name))
            return {"status": "success", "message": "ok"}

        async def create_folder(self, pid: str, cname: str):
            calls.append(("create", pid, cname))
            return {"cid": "777", "name": cname, "already_existed": False}

        async def move_items(self, file_ids: list[str], target_cid: str):
            calls.append(("move", list(file_ids), target_cid))
            return {"status": "success", "message": "ok"}

    monkeypatch.setattr(pan115_router, "Pan115Client", FakeExecClient)

    resp = client.post(
        "/api/115/organize/execute",
        headers={"X-115-Cookie": "UID=1_A1_2; CID=x; SEID=y"},
        json={
            "items": [
                {
                    "id": "i1",
                    "file_id": "201",
                    "is_dir": True,
                    "original_name": "新建文件夹1",
                    "source_parent_cid": "100",
                    "action": "rename_and_move",
                    "new_folder_name": "蜘蛛侠(2002){tmdbid-557}",
                    "target_cid": "101",
                    "target_folder_name": "媒体库/movie",
                },
                {
                    "id": "i2",
                    "file_id": "301",
                    "is_dir": False,
                    "original_name": "Breaking.Bad.S01E01.mkv",
                    "source_parent_cid": "100",
                    "action": "wrap_and_move",
                    "new_folder_name": "绝命毒师(2008){tmdbid-1396}",
                    "target_cid": "102",
                    "target_folder_name": "媒体库/tv",
                },
                {
                    "id": "i3",
                    "file_id": "202",
                    "is_dir": True,
                    "original_name": "盗梦空间(2010){tmdbid-27205}",
                    "source_parent_cid": "100",
                    "action": "move_only",
                    "new_folder_name": "",
                    "target_cid": "101",
                    "target_folder_name": "媒体库/movie",
                },
            ]
        },
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert all(r["status"] == "success" for r in results)
    assert results[0]["final_path"] == "媒体库/movie/蜘蛛侠(2002){tmdbid-557}"
    assert results[1]["final_path"] == "媒体库/tv/绝命毒师(2008){tmdbid-1396}/Breaking.Bad.S01E01.mkv"
    assert results[2]["final_path"] == "媒体库/movie/盗梦空间(2010){tmdbid-27205}"

    assert ("rename", "201", "蜘蛛侠(2002){tmdbid-557}") in calls
    assert ("move", ["201"], "101") in calls
    assert ("create", "102", "绝命毒师(2008){tmdbid-1396}") in calls
    assert ("move", ["301"], "777") in calls
    assert ("move", ["202"], "101") in calls
