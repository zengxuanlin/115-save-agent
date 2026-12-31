from __future__ import annotations

import asyncio
import json as pyjson

import httpx

from app import llm_agent
from app.llm_agent import (
    _parse_tool_arguments,
    _resolve_chat_completions_url,
    plan_organize_default_folder,
)
from app.schemas import FolderItem, OrganizePlanRequest


def test_resolve_chat_completions_url():
    assert (
        _resolve_chat_completions_url("https://open.bigmodel.cn/api/paas/v4")
        == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    )
    assert (
        _resolve_chat_completions_url("https://open.bigmodel.cn/api/paas/v4/")
        == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    )
    assert (
        _resolve_chat_completions_url("https://open.bigmodel.cn/api/paas/v4/chat/completions")
        == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
    )


def test_parse_tool_arguments_dict_and_string():
    assert _parse_tool_arguments({"query": "蜘蛛侠", "year": 2002}) == {"query": "蜘蛛侠", "year": 2002}
    assert _parse_tool_arguments('{"query": "蜘蛛侠"}') == {"query": "蜘蛛侠"}
    assert _parse_tool_arguments("") == {}
    assert _parse_tool_arguments("{invalid") == {}
    assert _parse_tool_arguments(None) == {}


def test_zhipu_test_connection_content_and_reasoning(monkeypatch):
    scenario = {"mode": "content"}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, url, headers=None, json=None):
            assert url == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
            assert json["max_tokens"] == 128
            if scenario["mode"] == "content":
                return httpx.Response(
                    200,
                    json={
                        "model": "glm-4-flash",
                        "choices": [{"message": {"content": "ok"}}],
                    },
                )
            return httpx.Response(
                200,
                json={
                    "model": "glm-4.5-flash",
                    "choices": [{"message": {"content": "", "reasoning_content": "用户让我回复 ok"}}],
                },
            )

    monkeypatch.setattr(llm_agent, "build_async_client", lambda *a, **kw: FakeClient())

    r1 = asyncio.run(llm_agent.test_llm_connection("https://open.bigmodel.cn/api/paas/v4", "zhipu_key", "glm-4-flash"))
    assert r1["ok"] is True
    assert r1["model"] == "glm-4-flash"
    assert "ok" in r1["message"]

    scenario["mode"] = "reasoning"
    r2 = asyncio.run(llm_agent.test_llm_connection("https://open.bigmodel.cn/api/paas/v4", "zhipu_key", "glm-4.5-flash"))
    assert r2["ok"] is True
    assert "用户让我回复 ok" in r2["message"]


def test_zhipu_tool_calling_dict_args_and_tool_name(monkeypatch):
    class FakePan:
        def __init__(self, cookie: str) -> None:
            self.cookie = cookie

        async def list_items(self, cid: str = "0"):
            return {
                "cid": cid,
                "breadcrumbs": [{"cid": "100", "name": "媒体库"}],
                "folders": [
                    {"cid": "101", "id": "101", "name": "movie", "is_dir": True},
                    {"cid": "201", "id": "201", "name": "Spider.Man.2002.1080p", "is_dir": True},
                ],
                "files": [],
            }

        async def list_folders(self, cid: str = "0"):
            return {"cid": cid, "breadcrumbs": [], "folders": []}

    class FakeTmdb:
        def __init__(self, base_url: str, api_key: str, proxy: str | None = None) -> None:
            pass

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

    recorded_bodies: list[dict] = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def post(self, url, headers=None, json=None):
            assert url == "https://open.bigmodel.cn/api/paas/v4/chat/completions"
            recorded_bodies.append(pyjson.loads(pyjson.dumps(json)))
            if len(recorded_bodies) == 1:
                assert json["tool_choice"] == "auto"
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": None,
                                    "tool_calls": [
                                        {
                                            "id": "call_zhipu_1",
                                            "type": "function",
                                            "function": {
                                                "name": "search_tmdb",
                                                "arguments": {"query": "Spider-Man", "year": 2002, "media_type": "movie"},
                                            },
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                )
            # Second turn must carry tool message with matching "name"
            tool_msgs = [m for m in json["messages"] if m.get("role") == "tool"]
            assert len(tool_msgs) == 1
            assert tool_msgs[0]["name"] == "search_tmdb"
            assert tool_msgs[0]["tool_call_id"] == "call_zhipu_1"

            final_payload = {
                "reply": "已匹配蜘蛛侠并建议移动到 movie。",
                "items": [
                    {
                        "file_id": "201",
                        "action": "rename_and_move",
                        "new_folder_name": "蜘蛛侠(2002){tmdbid-557}",
                        "target_cid": "101",
                        "target_folder_name": "媒体库/movie",
                        "tmdb_id": 557,
                        "tmdb_media_type": "movie",
                        "reason": "TMDB 匹配为电影",
                    }
                ],
            }
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "```json\n" + pyjson.dumps(final_payload, ensure_ascii=False) + "\n```",
                            }
                        }
                    ]
                },
            )

    monkeypatch.setattr(llm_agent, "Pan115Client", FakePan)
    monkeypatch.setattr(llm_agent, "TmdbClient", FakeTmdb)
    monkeypatch.setattr(llm_agent.httpx, "AsyncClient", FakeAsyncClient)

    res = asyncio.run(
        plan_organize_default_folder(
            OrganizePlanRequest(default_folder=FolderItem(cid="100", name="媒体库")),
            cookie="UID=1_A1_2; CID=x; SEID=y",
            llm_config={
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "api_key": "fake_zhipu_key",
                "model": "glm-4-flash",
            },
            tmdb_config={
                "base_url": "https://api.themoviedb.org/3",
                "api_key": "fake_tmdb_key",
            },
        )
    )
    assert res.mode == "llm"
    assert len(res.items) == 1
    assert res.items[0].new_folder_name == "蜘蛛侠(2002){tmdbid-557}"
    assert res.items[0].target_cid == "101"
    assert any(tr.tool == "search_tmdb" for tr in res.tool_traces)
