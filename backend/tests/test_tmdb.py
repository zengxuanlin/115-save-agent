from __future__ import annotations

import asyncio

import httpx

from app.tmdb_client import (
    TmdbClient,
    extract_media_query_hint,
    format_media_folder_name,
    has_tmdbid_tag,
    is_likely_non_media_title,
)


def test_has_tmdbid_tag():
    assert has_tmdbid_tag("蜘蛛侠(2002){tmdbid-557}") is True
    assert has_tmdbid_tag("Spider-Man [tmdbid=557].mkv") is True
    assert has_tmdbid_tag("Movie {tmdb-12345}") is True
    assert has_tmdbid_tag("Spider.Man.2002.1080p.BluRay.mkv") is False
    assert has_tmdbid_tag("盗梦空间 (2010)") is False


def test_format_media_folder_name():
    assert format_media_folder_name("蜘蛛侠", 2002, 557) == "蜘蛛侠(2002){tmdbid-557}"
    assert format_media_folder_name("蜘蛛侠: 英雄归来", "2017", 315635) == "蜘蛛侠 英雄归来(2017){tmdbid-315635}"
    assert format_media_folder_name("无年份片名", "", 999) == "无年份片名{tmdbid-999}"


def test_extract_media_query_hint():
    q, y, mt = extract_media_query_hint("Spider.Man.2002.1080p.BluRay.x265.DTS-CHD.mkv")
    assert q == "Spider Man"
    assert y == 2002
    assert mt == "multi"

    q2, y2, mt2 = extract_media_query_hint("[字幕组] 进击的巨人 第四季 S04E01 2160p WEB-DL.mp4")
    assert "进击的巨人" in q2
    assert mt2 == "tv"

    assert is_likely_non_media_title("Ubuntu-24.04-Desktop-amd64.iso") is True
    assert is_likely_non_media_title("report.pdf") is True
    assert is_likely_non_media_title("Spider.Man.2002.1080p.BluRay.mkv") is False


def test_tmdb_client_v3_and_v4_auth_and_ranking():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/configuration"):
            return httpx.Response(200, json={"images": {"secure_base_url": "https://image.tmdb.org/t/p/"}})
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 999999,
                        "media_type": "person",
                        "name": "Tobey Maguire",
                    },
                    {
                        "id": 1930,
                        "media_type": "movie",
                        "title": "超凡蜘蛛侠",
                        "original_title": "The Amazing Spider-Man",
                        "release_date": "2012-06-23",
                        "overview": "...",
                    },
                    {
                        "id": 557,
                        "media_type": "movie",
                        "title": "蜘蛛侠",
                        "original_title": "Spider-Man",
                        "release_date": "2002-05-01",
                        "overview": "彼得·帕克",
                    },
                ]
            },
        )

    v3_client = TmdbClient("https://api.themoviedb.org/3", "v3_short_key", transport=httpx.MockTransport(handler))
    results = asyncio.run(v3_client.search_media("Spider-Man", year=2002, media_type="multi"))
    assert seen[0].url.params.get("api_key") == "v3_short_key"
    assert len(results) == 2  # person filtered out
    assert results[0]["tmdb_id"] == 557  # 2002 exact match ranked first
    assert results[0]["formatted_folder_name"] == "蜘蛛侠(2002){tmdbid-557}"

    v4_token = "eyJhbGciOiJIUzI1NiJ9." + "a" * 60
    v4_client = TmdbClient("https://api.themoviedb.org/3", v4_token, transport=httpx.MockTransport(handler))
    conn = asyncio.run(v4_client.test_connection())
    assert conn["ok"] is True
    assert "v4 Bearer Token" in conn["message"]
    assert seen[-1].headers.get("Authorization") == f"Bearer {v4_token}"
