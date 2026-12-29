from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException

from ..llm_agent import analyze_user_request, plan_organize_default_folder, test_llm_connection
from ..schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    OrganizePlanRequest,
    OrganizePlanResponse,
    TmdbSearchRequest,
)
from ..tmdb_client import TmdbClient

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze(
    body: AnalyzeRequest,
    x_115_cookie: str | None = Header(default=None, alias="X-115-Cookie"),
    x_llm_base_url: str | None = Header(default=None, alias="X-LLM-Base-Url"),
    x_llm_api_key: str | None = Header(default=None, alias="X-LLM-Api-Key"),
    x_llm_model: str | None = Header(default=None, alias="X-LLM-Model"),
    x_tmdb_base_url: str | None = Header(default=None, alias="X-TMDB-Base-Url"),
    x_tmdb_api_key: str | None = Header(default=None, alias="X-TMDB-Api-Key"),
    x_tmdb_proxy: str | None = Header(default=None, alias="X-TMDB-Proxy"),
) -> AnalyzeResponse:
    llm_config = None
    if x_llm_base_url and x_llm_api_key and x_llm_model:
        llm_config = {
            "base_url": x_llm_base_url,
            "api_key": x_llm_api_key,
            "model": x_llm_model,
        }
    tmdb_config = None
    if x_tmdb_api_key and x_tmdb_api_key.strip():
        tmdb_config = {
            "base_url": (x_tmdb_base_url or "https://api.themoviedb.org/3").strip(),
            "api_key": x_tmdb_api_key.strip(),
            "proxy": (x_tmdb_proxy or "").strip(),
        }
    return await analyze_user_request(
        body,
        cookie=x_115_cookie if (x_115_cookie and x_115_cookie.strip()) else None,
        llm_config=llm_config,
        tmdb_config=tmdb_config,
    )


@router.post("/test-llm")
async def test_llm(
    x_llm_base_url: str | None = Header(default=None, alias="X-LLM-Base-Url"),
    x_llm_api_key: str | None = Header(default=None, alias="X-LLM-Api-Key"),
    x_llm_model: str | None = Header(default=None, alias="X-LLM-Model"),
) -> dict:
    if not (x_llm_base_url and x_llm_api_key and x_llm_model):
        raise HTTPException(status_code=400, detail="请完整填写 Base URL、API Key 和 Model。")
    return await test_llm_connection(x_llm_base_url, x_llm_api_key, x_llm_model)


@router.post("/test-tmdb")
async def test_tmdb(
    x_tmdb_base_url: str | None = Header(default=None, alias="X-TMDB-Base-Url"),
    x_tmdb_api_key: str | None = Header(default=None, alias="X-TMDB-Api-Key"),
    x_tmdb_proxy: str | None = Header(default=None, alias="X-TMDB-Proxy"),
) -> dict:
    if not (x_tmdb_api_key and x_tmdb_api_key.strip()):
        raise HTTPException(status_code=400, detail="请先填写 TMDB 接口地址与 API Key。")
    base_url = (x_tmdb_base_url or "https://api.themoviedb.org/3").strip()
    try:
        client = TmdbClient(base_url, x_tmdb_api_key.strip(), proxy=x_tmdb_proxy)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await client.test_connection()


@router.post("/tmdb/search")
async def search_tmdb(
    body: TmdbSearchRequest,
    x_tmdb_base_url: str | None = Header(default=None, alias="X-TMDB-Base-Url"),
    x_tmdb_api_key: str | None = Header(default=None, alias="X-TMDB-Api-Key"),
    x_tmdb_proxy: str | None = Header(default=None, alias="X-TMDB-Proxy"),
) -> dict:
    if not (x_tmdb_api_key and x_tmdb_api_key.strip()):
        raise HTTPException(status_code=400, detail="请先在设置页填写 TMDB API Key。")
    base_url = (x_tmdb_base_url or "https://api.themoviedb.org/3").strip()
    try:
        results = await TmdbClient(base_url, x_tmdb_api_key.strip(), proxy=x_tmdb_proxy).search_media(
            query=body.query,
            year=body.year,
            media_type=body.media_type,
        )
        return {"results": results}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"TMDB 搜索失败：{exc}") from exc


@router.post("/organize/plan", response_model=OrganizePlanResponse)
async def organize_plan(
    body: OrganizePlanRequest,
    x_115_cookie: str | None = Header(default=None, alias="X-115-Cookie"),
    x_llm_base_url: str | None = Header(default=None, alias="X-LLM-Base-Url"),
    x_llm_api_key: str | None = Header(default=None, alias="X-LLM-Api-Key"),
    x_llm_model: str | None = Header(default=None, alias="X-LLM-Model"),
    x_tmdb_base_url: str | None = Header(default=None, alias="X-TMDB-Base-Url"),
    x_tmdb_api_key: str | None = Header(default=None, alias="X-TMDB-Api-Key"),
    x_tmdb_proxy: str | None = Header(default=None, alias="X-TMDB-Proxy"),
) -> OrganizePlanResponse:
    if not x_115_cookie or not x_115_cookie.strip():
        raise HTTPException(
            status_code=400,
            detail="缺少 115 Cookie（请求头 X-115-Cookie），请先在设置页填写并保存 Cookie。",
        )
    llm_config = None
    if x_llm_base_url and x_llm_api_key and x_llm_model:
        llm_config = {
            "base_url": x_llm_base_url,
            "api_key": x_llm_api_key,
            "model": x_llm_model,
        }
    tmdb_config = None
    if x_tmdb_api_key and x_tmdb_api_key.strip():
        tmdb_config = {
            "base_url": (x_tmdb_base_url or "https://api.themoviedb.org/3").strip(),
            "api_key": x_tmdb_api_key.strip(),
            "proxy": (x_tmdb_proxy or "").strip(),
        }
    try:
        return await plan_organize_default_folder(
            body,
            cookie=x_115_cookie,
            llm_config=llm_config,
            tmdb_config=tmdb_config,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"扫描整理默认目录失败：{exc}") from exc
