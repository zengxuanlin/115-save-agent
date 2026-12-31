from __future__ import annotations

import asyncio
import json
import re
import uuid
from typing import Any

import httpx

from .client_115 import Pan115Client, Pan115Error
from .http_utils import build_async_client, format_httpx_error, httpx_client_kwargs_for_url
from .parser import extract_resources, fetch_webpage
from .tmdb_client import (
    TmdbClient,
    extract_media_query_hint,
    has_tmdbid_tag,
    is_likely_non_media_title,
    sanitize_folder_component,
)
from .schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    CategoryMapping,
    FolderItem,
    OrganizePlanRequest,
    OrganizePlanResponse,
    OrganizeProposal,
    SaveTaskProposal,
    ToolTrace,
)

STAGE1_DEFAULT_REASON = "先统一保存到默认目录，入库后再由 Agent 识别命名并分类移动"


def _match_category(
    title: str,
    user_message: str,
    categories: list[CategoryMapping],
    default_folder: FolderItem,
) -> tuple[str, str, str, str]:
    haystack = f"{title} {user_message}".lower()
    for cat in categories:
        if cat.name and cat.name.lower() in haystack:
            return cat.cid, cat.folder_name, cat.name, f"匹配分类名称「{cat.name}」"
        for kw in cat.keywords:
            kw_clean = kw.strip().lower()
            if kw_clean and kw_clean in haystack:
                return cat.cid, cat.folder_name, cat.name, f"匹配关键词「{kw.strip()}」"
    return default_folder.cid, default_folder.name, "", "使用默认保存目录"


def _merge_resources(base: dict[str, Any], extra: dict[str, Any]) -> None:
    seen_share_codes = {s["share_code"] for s in base["shares"]}
    for s in extra.get("shares", []):
        if s["share_code"] not in seen_share_codes:
            seen_share_codes.add(s["share_code"])
            base["shares"].append(s)

    seen_magnets = {m["url"].lower() for m in base["magnets"]}
    for m in extra.get("magnets", []):
        if m["url"].lower() not in seen_magnets:
            seen_magnets.add(m["url"].lower())
            base["magnets"].append(m)

    seen_ed2ks = {e["url"].lower() for e in base["ed2ks"]}
    for e in extra.get("ed2ks", []):
        if e["url"].lower() not in seen_ed2ks:
            seen_ed2ks.add(e["url"].lower())
            base["ed2ks"].append(e)

    seen_direct = {d["url"] for d in base["direct_files"]}
    for d in extra.get("direct_files", []):
        if d["url"] not in seen_direct:
            seen_direct.add(d["url"])
            base["direct_files"].append(d)


def _build_tasks_from_resources(
    resources: dict[str, Any],
    default_folder: FolderItem,
) -> list[SaveTaskProposal]:
    """Stage 1: all extracted tasks default cleanly to default_folder."""
    tasks: list[SaveTaskProposal] = []

    for s in resources["shares"]:
        tasks.append(
            SaveTaskProposal(
                id=str(uuid.uuid4())[:8],
                type="share",
                title=s["title"],
                url=s["url"],
                share_code=s["share_code"],
                receive_code=s.get("receive_code", ""),
                need_password=False,
                target_cid=default_folder.cid,
                target_folder_name=default_folder.name,
                category="",
                reason=STAGE1_DEFAULT_REASON,
            )
        )

    for m in resources["magnets"]:
        tasks.append(
            SaveTaskProposal(
                id=str(uuid.uuid4())[:8],
                type="offline",
                title=m["title"],
                url=m["url"],
                target_cid=default_folder.cid,
                target_folder_name=default_folder.name,
                category="",
                reason=STAGE1_DEFAULT_REASON,
            )
        )

    for e in resources["ed2ks"]:
        tasks.append(
            SaveTaskProposal(
                id=str(uuid.uuid4())[:8],
                type="offline",
                title=e["title"],
                url=e["url"],
                target_cid=default_folder.cid,
                target_folder_name=default_folder.name,
                category="",
                reason=STAGE1_DEFAULT_REASON,
            )
        )

    for d in resources["direct_files"]:
        tasks.append(
            SaveTaskProposal(
                id=str(uuid.uuid4())[:8],
                type="offline",
                title=d["title"],
                url=d["url"],
                target_cid=default_folder.cid,
                target_folder_name=default_folder.name,
                category="",
                reason=STAGE1_DEFAULT_REASON,
            )
        )

    return tasks


async def _enrich_share_tasks(
    tasks: list[SaveTaskProposal],
    cookie: str | None,
    traces: list[ToolTrace],
    warnings: list[str],
) -> None:
    if not cookie:
        return
    try:
        client = Pan115Client(cookie)
    except Pan115Error:
        return

    for task in tasks:
        if task.type != "share" or not task.share_code:
            continue
        try:
            info = await client.get_share_info(task.share_code, task.receive_code)
            traces.append(
                ToolTrace(
                    tool="preview_115_share",
                    summary=f"预检分享 {task.share_code}" + ("：成功" if info["ok"] else f"：{info['error']}"),
                )
            )
            if info["ok"]:
                if info["share_title"]:
                    task.title = info["share_title"]
                task.file_count = info["file_count"]
                task.need_password = False
            else:
                task.need_password = bool(info["need_password"])
                if task.need_password:
                    warnings.append(f"分享 {task.share_code} 需要正确的提取码/访问码，请在卡片中补充。")
        except Pan115Error as exc:
            warnings.append(f"预检分享 {task.share_code} 失败：{exc.message}")


def _extract_json_object(text: str) -> dict[str, Any] | None:
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        try:
            obj = json.loads(fenced.group(1))
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            if isinstance(obj, dict):
                return obj
        except ValueError:
            pass
    return None


def _build_tools_schema() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "list_115_folders",
                "description": "查看用户 115 网盘某个目录下的子文件夹列表，用于精准匹配保存位置。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cid": {"type": "string", "description": "目录 CID，根目录为 '0'"}
                    },
                    "required": ["cid"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "preview_115_share",
                "description": "预检 115 分享链接的标题、文件数量以及是否需要提取码。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "share_code": {"type": "string"},
                        "receive_code": {"type": "string"},
                    },
                    "required": ["share_code"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "fetch_webpage",
                "description": "抓取公开静态网页以提取其中的磁力/ed2k/115分享/直链资源。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"}
                    },
                    "required": ["url"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_tmdb",
                "description": (
                    "当影视/剧集/动漫资源标题或文件夹未包含 tmdbid 规范标签（如 {tmdbid-xxxx}）时，"
                    "调用 TMDB 搜索获取官方中文片名、上映年份与 tmdbid，用于统一命名文件夹为 片名(年份){tmdbid-xxxx}。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "干净的片名（去掉分辨率/编码/压制组等杂词，中文或英文均可）",
                        },
                        "year": {
                            "type": "integer",
                            "description": "上映/首播年份（如 2002），可选",
                        },
                        "media_type": {
                            "type": "string",
                            "enum": ["multi", "movie", "tv"],
                            "description": "媒体类型，电影用 movie，剧集用 tv，不确定用 multi",
                        },
                    },
                    "required": ["query"],
                },
            },
        },
    ]


async def _run_tool(
    name: str,
    args: dict[str, Any],
    cookie: str | None,
    tmdb_config: dict[str, str] | None,
    traces: list[ToolTrace],
    discovered_resources: dict[str, Any],
    known_folders: dict[str, str],
) -> str:
    if name == "list_115_folders":
        if not cookie:
            return json.dumps({"error": "用户尚未配置 115 Cookie"}, ensure_ascii=False)
        cid = str(args.get("cid") or "0")
        try:
            data = await Pan115Client(cookie).list_folders(cid)
            parent_label = known_folders.get(cid, "")
            for folder in data.get("folders", []):
                f_cid = str(folder.get("cid") or "")
                f_name = str(folder.get("name") or "")
                if f_cid and f_name:
                    display = f"{parent_label}/{f_name}" if parent_label else f_name
                    known_folders.setdefault(f_cid, display)
            traces.append(
                ToolTrace(tool="list_115_folders", summary=f"查询目录 CID={cid}，共 {len(data['folders'])} 个子目录")
            )
            return json.dumps(data, ensure_ascii=False)
        except Pan115Error as exc:
            return json.dumps({"error": exc.message}, ensure_ascii=False)

    if name == "preview_115_share":
        if not cookie:
            return json.dumps({"error": "用户尚未配置 115 Cookie"}, ensure_ascii=False)
        share_code = str(args.get("share_code") or "")
        receive_code = str(args.get("receive_code") or "")
        try:
            info = await Pan115Client(cookie).get_share_info(share_code, receive_code)
            traces.append(
                ToolTrace(tool="preview_115_share", summary=f"预检分享 {share_code}: {info.get('share_title') or info.get('error')}")
            )
            return json.dumps(info, ensure_ascii=False)
        except Pan115Error as exc:
            return json.dumps({"error": exc.message}, ensure_ascii=False)

    if name == "fetch_webpage":
        url = str(args.get("url") or "")
        page = await fetch_webpage(url)
        traces.append(ToolTrace(tool="fetch_webpage", summary=f"抓取网页 {url[:60]}"))
        if page["ok"]:
            _merge_resources(discovered_resources, page["resources"])
        return json.dumps(
            {
                "ok": page["ok"],
                "title": page["title"],
                "resources": page["resources"],
                "likely_js_or_auth_wall": page["likely_js_or_auth_wall"],
                "error": page["error"],
            },
            ensure_ascii=False,
        )

    if name == "search_tmdb":
        if not (tmdb_config and tmdb_config.get("api_key", "").strip()):
            return json.dumps({"error": "用户尚未配置 TMDB API Key"}, ensure_ascii=False)
        query = str(args.get("query") or "").strip()
        raw_year = args.get("year")
        year = int(raw_year) if isinstance(raw_year, (int, str)) and str(raw_year).isdigit() else None
        media_type = str(args.get("media_type") or "multi")
        if media_type not in ("multi", "movie", "tv"):
            media_type = "multi"
        try:
            client = TmdbClient(
                tmdb_config.get("base_url") or "https://api.themoviedb.org/3",
                tmdb_config["api_key"],
                proxy=tmdb_config.get("proxy"),
            )
            results = await client.search_media(query=query, year=year, media_type=media_type)  # type: ignore[arg-type]
            if results:
                top = results[0]
                traces.append(
                    ToolTrace(
                        tool="search_tmdb",
                        summary=f"搜索「{query}」→ 命中 {top['formatted_folder_name']}",
                    )
                )
            else:
                traces.append(
                    ToolTrace(
                        tool="search_tmdb",
                        summary=f"搜索「{query}」→ 未找到匹配结果",
                    )
                )
            return json.dumps({"results": results}, ensure_ascii=False)
        except Exception as exc:
            traces.append(ToolTrace(tool="search_tmdb", summary=f"搜索「{query}」失败：{exc}"))
            return json.dumps({"error": str(exc)}, ensure_ascii=False)

    return json.dumps({"error": f"未知工具: {name}"}, ensure_ascii=False)


async def _enrich_tmdb_tasks(
    tasks: list[SaveTaskProposal],
    tmdb_config: dict[str, str] | None,
    traces: list[ToolTrace],
    warnings: list[str],
) -> None:
    if not (tmdb_config and tmdb_config.get("api_key", "").strip()):
        return
    base_url = tmdb_config.get("base_url") or "https://api.themoviedb.org/3"
    api_key = tmdb_config["api_key"]
    try:
        client = TmdbClient(base_url, api_key, proxy=tmdb_config.get("proxy"))
    except ValueError:
        return

    for task in tasks:
        # Respect already-compliant TMDB naming tags
        if has_tmdbid_tag(task.title) or has_tmdbid_tag(task.create_subfolder):
            continue
        if task.tmdb_id is not None or task.create_subfolder.strip():
            continue
        if is_likely_non_media_title(task.title):
            continue

        query, year, media_type = extract_media_query_hint(task.title)
        if not query or len(query) < 2:
            continue

        try:
            results = await client.search_media(query=query, year=year, media_type=media_type)
            if results:
                top = results[0]
                task.tmdb_id = top["tmdb_id"]
                task.tmdb_media_type = top["media_type"]
                task.create_subfolder = top["formatted_folder_name"]
                suffix = f"TMDB 匹配：{top['formatted_folder_name']}"
                task.reason = f"{task.reason} · {suffix}" if task.reason else suffix
                traces.append(
                    ToolTrace(
                        tool="search_tmdb",
                        summary=f"匹配「{query}」({year or '年份未知'}) → {top['formatted_folder_name']}",
                    )
                )
            else:
                traces.append(
                    ToolTrace(
                        tool="search_tmdb",
                        summary=f"搜索「{query}」({year or '年份未知'}) → 未找到匹配条目",
                    )
                )
        except Exception as exc:
            warnings.append(f"TMDB 搜索「{query}」失败：{exc}")


def _resolve_chat_completions_url(base_url: str) -> str:
    cleaned = (base_url or "").strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    return f"{cleaned}/chat/completions"


def _parse_tool_arguments(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str):
        text = raw_args.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


async def test_llm_connection(base_url: str, api_key: str, model: str) -> dict[str, Any]:
    endpoint = _resolve_chat_completions_url(base_url)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key.strip()}",
    }
    payload = {
        "model": model.strip(),
        "messages": [{"role": "user", "content": "回复 ok"}],
        "max_tokens": 128,
    }
    try:
        async with build_async_client(endpoint, timeout=20.0) as client:
            resp = await client.post(endpoint, headers=headers, json=payload)
        if resp.status_code >= 400:
            return {
                "ok": False,
                "model": model,
                "message": f"接口返回 HTTP {resp.status_code}：{resp.text[:240]}",
            }
        data = resp.json()
        choices = data.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "").strip()
            if not content:
                reasoning = str(msg.get("reasoning_content") or "").strip()
                if reasoning:
                    content = reasoning[:60]
        return {
            "ok": True,
            "model": str(data.get("model") or model),
            "message": f"连接成功！模型回复：{content or '(empty)'}",
        }
    except httpx.HTTPError as exc:
        return {"ok": False, "model": model, "message": f"连接失败（{type(exc).__name__}）：{format_httpx_error(exc)}"}
    except Exception as exc:
        return {"ok": False, "model": model, "message": f"连接失败：{exc}"}


MOVIE_FOLDER_ALIASES = ("movie", "movies", "film", "films", "电影")
TV_FOLDER_ALIASES = ("tv", "tvs", "tvshow", "tvshows", "series", "drama", "电视剧", "剧集", "美剧", "日剧", "韩剧", "国剧", "连续剧")
ANIME_FOLDER_ALIASES = ("anime", "animes", "animation", "动漫", "动画", "番剧")
DOC_FOLDER_ALIASES = ("documentary", "documentaries", "doc", "docs", "纪录片")

TV_HINT_RE = re.compile(
    r"(?:\bS\d{1,2}(?:E\d{1,2})?\b|第[一二三四五六七八九十\d]+[季集]|全\d+集|\bSeason\s*\d+\b|剧集|电视剧|美剧|日剧|韩剧|国剧)",
    re.IGNORECASE,
)
ANIME_HINT_RE = re.compile(r"(?:anime|动漫|动画|番剧|新番|ova)", re.IGNORECASE)
DOC_HINT_RE = re.compile(r"(?:documentary|纪录片)", re.IGNORECASE)


async def _prefetch_child_folders(
    cookie: str | None,
    default_folder: FolderItem,
    categories: list[CategoryMapping],
    traces: list[ToolTrace],
    warnings: list[str],
) -> tuple[dict[str, list[dict[str, str]]], dict[str, str], list[dict[str, Any]]]:
    """Read 1-level child folders under default_folder and unique category folders."""
    known_folders: dict[str, str] = {
        str(default_folder.cid or "0"): default_folder.name or "根目录"
    }
    parents: list[tuple[str, str]] = [(str(default_folder.cid or "0"), default_folder.name or "根目录")]
    seen_parent_cids: set[str] = {str(default_folder.cid or "0")}

    for cat in categories:
        c_cid = str(cat.cid or "").strip()
        c_name = cat.folder_name or cat.name or c_cid
        if c_cid:
            known_folders.setdefault(c_cid, c_name)
            if c_cid not in seen_parent_cids and len(parents) < 6:
                seen_parent_cids.add(c_cid)
                parents.append((c_cid, c_name))

    if not cookie or not cookie.strip():
        return {}, known_folders, []

    try:
        client = Pan115Client(cookie)
    except Pan115Error:
        return {}, known_folders, []

    children_by_parent: dict[str, list[dict[str, str]]] = {}
    prompt_groups: list[dict[str, Any]] = []

    for p_cid, p_name in parents:
        try:
            listing = await client.list_folders(p_cid)
        except Pan115Error as exc:
            warnings.append(f"读取「{p_name}」子目录失败：{exc.message}")
            continue

        raw_folders = listing.get("folders") or []
        child_entries: list[dict[str, str]] = []
        for f in raw_folders:
            f_cid = str(f.get("cid") or "").strip()
            f_name = str(f.get("name") or "").strip()
            if not f_cid or not f_name:
                continue
            display_path = f"{p_name}/{f_name}" if p_name and p_name != "根目录" else f_name
            known_folders[f_cid] = display_path
            child_entries.append(
                {
                    "cid": f_cid,
                    "name": f_name,
                    "display_path": display_path,
                }
            )

        children_by_parent[p_cid] = child_entries
        prompt_groups.append(
            {
                "parent_cid": p_cid,
                "parent_name": p_name,
                "children": child_entries,
            }
        )
        preview_names = ", ".join(c["name"] for c in child_entries[:8])
        if len(child_entries) > 8:
            preview_names += f" 等 {len(child_entries)} 个"
        traces.append(
            ToolTrace(
                tool="list_115_folders",
                summary=f"读取「{p_name}」下 {len(child_entries)} 个子目录"
                + (f"：{preview_names}" if preview_names else ""),
            )
        )

    return children_by_parent, known_folders, prompt_groups


def _validate_target_folder(
    target_cid: str,
    target_folder_name: str,
    known_folders: dict[str, str],
    default_folder: FolderItem,
    warnings: list[str],
) -> tuple[str, str]:
    cid = str(target_cid or "").strip()
    if cid and cid in known_folders:
        return cid, known_folders[cid]

    # Try matching by folder display_path or leaf name (case-insensitive)
    for candidate in (target_folder_name.strip().lower(), cid.lower()):
        if not candidate:
            continue
        for k_cid, k_path in known_folders.items():
            k_leaf = k_path.rsplit("/", 1)[-1].strip().lower()
            if candidate == k_path.lower() or candidate == k_leaf:
                return k_cid, k_path

    if cid:
        warnings.append(
            f"LLM 指定的目录 CID={cid}（{target_folder_name or '未知'}）不在已知 115 目录列表中，已回退到默认目录「{default_folder.name}」。"
        )
    return str(default_folder.cid or "0"), default_folder.name or "根目录"


def _match_alias_child(children: list[dict[str, str]], aliases: tuple[str, ...]) -> dict[str, str] | None:
    # Exact match first
    for child in children:
        name_low = child["name"].strip().lower()
        if name_low in aliases:
            return child
    # Substring match fallback
    for child in children:
        name_low = child["name"].strip().lower()
        if any(alias in name_low for alias in aliases):
            return child
    return None


def _route_tasks_to_child_folders(
    tasks: list[SaveTaskProposal],
    children_by_parent: dict[str, list[dict[str, str]]],
    user_message: str,
) -> None:
    msg_low = (user_message or "").lower()
    single_task = len(tasks) == 1
    for task in tasks:
        children = children_by_parent.get(str(task.target_cid or "0"))
        if not children:
            continue

        chosen: dict[str, str] | None = None
        match_reason = ""

        # 1. Explicit mention of a child folder name in user message (only when single task to avoid cross-task bleed)
        if single_task:
            for child in children:
                c_name = child["name"].strip().lower()
                if len(c_name) >= 2 and c_name in msg_low:
                    chosen = child
                    match_reason = f"用户指令提及子目录「{child['name']}」"
                    break

        task_text = f"{task.title} {task.create_subfolder}"

        # 2. Anime / Documentary check against this task's own title/subfolder
        if not chosen and ANIME_HINT_RE.search(task_text):
            chosen = _match_alias_child(children, ANIME_FOLDER_ALIASES)
            if chosen:
                match_reason = f"识别为动漫，归入子目录「{chosen['name']}」"

        if not chosen and DOC_HINT_RE.search(task_text):
            chosen = _match_alias_child(children, DOC_FOLDER_ALIASES)
            if chosen:
                match_reason = f"识别为纪录片，归入子目录「{chosen['name']}」"

        # 3. Trust authoritative TMDB media_type first
        if not chosen and task.tmdb_media_type == "tv":
            chosen = _match_alias_child(children, TV_FOLDER_ALIASES)
            if chosen:
                match_reason = f"TMDB 类型为剧集，归入子目录「{chosen['name']}」"

        if not chosen and task.tmdb_media_type == "movie":
            chosen = _match_alias_child(children, MOVIE_FOLDER_ALIASES)
            if chosen:
                match_reason = f"TMDB 类型为电影，归入子目录「{chosen['name']}」"

        # 4. Regex TV hint strictly against this task's own title/subfolder
        if not chosen and TV_HINT_RE.search(task_text):
            chosen = _match_alias_child(children, TV_FOLDER_ALIASES)
            if chosen:
                match_reason = f"识别为剧集，归入子目录「{chosen['name']}」"

        if chosen:
            task.target_cid = chosen["cid"]
            task.target_folder_name = chosen["display_path"]
            task.reason = f"{task.reason} · {match_reason}" if task.reason else match_reason


async def analyze_user_request(
    req: AnalyzeRequest,
    cookie: str | None,
    llm_config: dict[str, str] | None,
    tmdb_config: dict[str, str] | None = None,
) -> AnalyzeResponse:
    traces: list[ToolTrace] = []
    warnings: list[str] = []

    # Step A: Deterministic extraction + auto-fetch up to 3 webpages
    resources = extract_resources(req.message)
    page_summaries: list[dict[str, Any]] = []
    for page_url in resources["webpage_urls"][:3]:
        page = await fetch_webpage(page_url)
        traces.append(
            ToolTrace(
                tool="fetch_webpage",
                summary=f"抓取网页 {page_url[:60]}" + ("（成功）" if page["ok"] else f"（失败：{page['error']}）"),
            )
        )
        if not page["ok"]:
            warnings.append(f"未能抓取 {page_url}：{page['error']}")
            continue
        _merge_resources(resources, page["resources"])
        page_summaries.append(
            {
                "url": page_url,
                "title": page["title"],
                "text_snippet": page["text_snippet"][:2000],
            }
        )
        if page["likely_js_or_auth_wall"]:
            warnings.append(
                f"网页「{page['title'] or page_url}」正文较少且未检测到资源链接，可能是 JS 动态渲染或需要登录。建议直接复制网页文本粘贴过来。"
            )

    baseline_tasks = _build_tasks_from_resources(resources, req.default_folder)

    use_llm = bool(
        llm_config
        and llm_config.get("base_url", "").strip()
        and llm_config.get("api_key", "").strip()
        and llm_config.get("model", "").strip()
    )

    if use_llm and llm_config is not None:
        base_url = llm_config["base_url"].strip().rstrip("/")
        api_key = llm_config["api_key"].strip()
        model = llm_config["model"].strip()
        endpoint = _resolve_chat_completions_url(base_url)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }

        pre_extracted_desc = json.dumps(
            [t.model_dump() for t in baseline_tasks], ensure_ascii=False
        )
        known_folders: dict[str, str] = {
            str(req.default_folder.cid or "0"): req.default_folder.name or "根目录"
        }
        for c in req.categories:
            if c.cid:
                known_folders.setdefault(str(c.cid), c.folder_name or c.name)

        system_prompt = (
            "你是 115 网盘智能转存助手（当前为第 1 阶段：快速入库到默认目录）。\n"
            "工作流程约定：\n"
            "1. 提取并整理用户输入与网页中的下载链接/分享链接，不要篡改原始 url / share_code。\n"
            "2. **默认全部先统一保存到用户的默认目录**（`target_cid` 填默认目录 CID，`create_subfolder` 留空），"
            "不要在入库前猜测片名、不要调用 TMDB 重命名或提前拆分子目录；"
            "提醒用户保存完成后可点击「扫描并整理默认目录」，届时再读取真实文件名、调用 TMDB 规范命名并移动到 movie/tv 等分类目录。\n"
            "3. 仅当用户在本次消息中**明确点名**要保存到某个特定已配置目录时，才修改对应 `target_cid`。\n"
            "4. 你只负责生成预览卡片，不要声称已经完成保存。\n"
            f"默认目录：{req.default_folder.name} (cid={req.default_folder.cid})\n"
            f"已正则预提取的资源：{pre_extracted_desc}\n"
            f"已抓取的网页摘要：{json.dumps(page_summaries, ensure_ascii=False)}\n"
            "最终回复必须包含如下 JSON 代码块：\n"
            "```json\n"
            "{\n"
            '  "reply": "简明中文说明（提醒用户确认入库后可扫描整理默认目录）",\n'
            '  "tasks": [\n'
            "    {\n"
            '      "id": "原样保留或短ID",\n'
            '      "type": "offline 或 share",\n'
            '      "title": "易读的资源标题",\n'
            '      "url": "原始链接",\n'
            '      "share_code": "115分享码(如有)",\n'
            '      "receive_code": "提取码(如有)",\n'
            '      "target_cid": "默认目录cid",\n'
            '      "target_folder_name": "默认目录名称",\n'
            '      "create_subfolder": "",\n'
            '      "reason": "先统一保存到默认目录，入库后再由 Agent 识别命名并分类移动"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "```"
        )

        messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
        for turn in req.history[-8:]:
            messages.append({"role": turn.role, "content": turn.content})
        messages.append({"role": "user", "content": req.message})

        # Stage 1 LLM only needs link/share/folder read tools (TMDB runs in Stage 2)
        stage1_tools = [t for t in _build_tools_schema() if t["function"]["name"] != "search_tmdb"]
        tools_enabled = True
        known_urls = {t.url: t for t in baseline_tasks}

        try:
            async with httpx.AsyncClient(**httpx_client_kwargs_for_url(endpoint, timeout=45.0)) as client:
                final_content = ""
                for _ in range(5):
                    body: dict[str, Any] = {
                        "model": model,
                        "messages": messages,
                        "temperature": 0.2,
                    }
                    if tools_enabled:
                        body["tools"] = stage1_tools
                        body["tool_choice"] = "auto"

                    resp = await client.post(endpoint, headers=headers, json=body)
                    if resp.status_code in (400, 422) and tools_enabled:
                        tools_enabled = False
                        continue
                    if resp.status_code >= 400:
                        raise RuntimeError(f"LLM HTTP {resp.status_code}: {resp.text[:200]}")

                    data = resp.json()
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    tool_calls = msg.get("tool_calls") or []
                    if tool_calls and tools_enabled:
                        messages.append(msg)
                        for tc in tool_calls:
                            fn = tc.get("function") or {}
                            fn_name = str(fn.get("name") or "")
                            fn_args = _parse_tool_arguments(fn.get("arguments"))
                            tool_output = await _run_tool(
                                fn_name, fn_args, cookie, tmdb_config, traces, resources, known_folders
                            )
                            messages.append(
                                {
                                    "role": "tool",
                                    "name": fn_name,
                                    "tool_call_id": tc.get("id", ""),
                                    "content": tool_output,
                                }
                            )
                        continue

                    final_content = str(msg.get("content") or "")
                    break

            parsed_json = _extract_json_object(final_content)
            if parsed_json is not None and isinstance(parsed_json.get("tasks"), list):
                llm_tasks: list[SaveTaskProposal] = []
                all_base = _build_tasks_from_resources(resources, req.default_folder)
                for b in all_base:
                    known_urls.setdefault(b.url, b)

                for raw_t in parsed_json["tasks"]:
                    if not isinstance(raw_t, dict):
                        continue
                    url = str(raw_t.get("url") or "").strip()
                    if not url:
                        continue
                    base_match = known_urls.get(url)
                    task_type = str(raw_t.get("type") or (base_match.type if base_match else "offline"))
                    if task_type not in ("offline", "share"):
                        task_type = "offline"

                    valid_cid, valid_folder_name = _validate_target_folder(
                        str(raw_t.get("target_cid") or req.default_folder.cid),
                        str(raw_t.get("target_folder_name") or req.default_folder.name),
                        known_folders,
                        req.default_folder,
                        warnings,
                    )

                    llm_tasks.append(
                        SaveTaskProposal(
                            id=str(raw_t.get("id") or (base_match.id if base_match else str(uuid.uuid4())[:8])),
                            type=task_type,  # type: ignore[arg-type]
                            title=str(raw_t.get("title") or (base_match.title if base_match else url[:48])),
                            url=base_match.url if base_match else url,
                            share_code=str(
                                base_match.share_code if (base_match and base_match.share_code) else raw_t.get("share_code") or ""
                            ),
                            receive_code=str(
                                raw_t.get("receive_code") or (base_match.receive_code if base_match else "")
                            ),
                            target_cid=valid_cid,
                            target_folder_name=valid_folder_name,
                            create_subfolder=str(raw_t.get("create_subfolder") or "").strip(),
                            category="",
                            reason=str(raw_t.get("reason") or STAGE1_DEFAULT_REASON),
                        )
                    )

                await _enrich_share_tasks(llm_tasks, cookie, traces, warnings)
                reply_text = str(
                    parsed_json.get("reply")
                    or f"已识别 {len(llm_tasks)} 个待入库资源，默认统一保存到「{req.default_folder.name}」。保存完成后可点击「扫描并整理默认目录」进行 TMDB 命名与分类移动。"
                ).strip()
                return AnalyzeResponse(
                    reply=reply_text,
                    mode="llm",
                    tasks=llm_tasks,
                    warnings=warnings,
                    tool_traces=traces,
                )

            warnings.append("LLM 返回格式未能解析为结构化任务，已自动回退到正则规则解析。")
        except Exception as exc:
            warnings.append(f"LLM 调用失败（{exc}），已自动回退到正则规则解析。")

    # Step C: Deterministic Stage 1 regex mode — always default to default_folder
    await _enrich_share_tasks(baseline_tasks, cookie, traces, warnings)

    if baseline_tasks:
        share_cnt = sum(1 for t in baseline_tasks if t.type == "share")
        off_cnt = len(baseline_tasks) - share_cnt
        parts = []
        if off_cnt:
            parts.append(f"{off_cnt} 个离线下载")
        if share_cnt:
            parts.append(f"{share_cnt} 个 115 分享转存")
        reply = (
            f"已识别 {'、'.join(parts)}，默认统一先保存到「{req.default_folder.name}」。"
            "入库完成后，可点击「扫描并整理默认目录」，由 Agent 根据真实文件名调用 TMDB 规范命名并移动到对应分类目录。"
        )
    else:
        reply = "未在内容中识别到 magnet、ed2k、直链或 115 分享链接。你可以直接粘贴含链接的文本、输入公开资源页网址，或直接点击「扫描并整理默认目录」。"

    return AnalyzeResponse(
        reply=reply,
        mode="regex",
        tasks=baseline_tasks,
        warnings=warnings,
        tool_traces=traces,
    )


# ---------------------------------------------------------------------------
# Stage 2: Scan default_folder -> identify real media -> TMDB rename & move
# ---------------------------------------------------------------------------

VIDEO_EXTS = (".mkv", ".mp4", ".avi", ".mov", ".wmv", ".flv", ".ts", ".m2ts", ".rmvb", ".webm", ".iso")
RESERVED_MEDIA_ALIASES = set(
    MOVIE_FOLDER_ALIASES + TV_FOLDER_ALIASES + ANIME_FOLDER_ALIASES + DOC_FOLDER_ALIASES
)
GENERIC_FOLDER_RE = re.compile(
    r"^(?:新建文件夹.*|合集|资源|下载|未命名.*|download|downloads|temp|tmp|files?|video|videos|\d+)$",
    re.IGNORECASE,
)


def _is_reserved_category_folder(folder_name: str, folder_cid: str, category_cids: set[str]) -> bool:
    if folder_cid in category_cids:
        return True
    low = (folder_name or "").strip().lower()
    return low in RESERVED_MEDIA_ALIASES


def _looks_ambiguous_folder(name: str) -> bool:
    cleaned = (name or "").strip()
    if has_tmdbid_tag(cleaned):
        return False
    if len(cleaned) < 3 or GENERIC_FOLDER_RE.match(cleaned):
        return True
    if not re.search(r"(?:19|20)\d{2}", cleaned):
        return True
    return False


def _pick_destination_for_entry(
    title_hint: str,
    media_type: str,
    destination_folders: list[dict[str, str]],
    categories: list[CategoryMapping],
) -> tuple[dict[str, str] | None, str]:
    if not destination_folders:
        return None, ""

    hint_low = (title_hint or "").lower()

    # 1. Explicit category keyword match
    for cat in categories:
        cat_match = False
        if cat.name and cat.name.lower() in hint_low:
            cat_match = True
        else:
            for kw in cat.keywords:
                k = kw.strip().lower()
                if k and k in hint_low:
                    cat_match = True
                    break
        if cat_match:
            for dest in destination_folders:
                if dest["cid"] == str(cat.cid):
                    return dest, f"匹配分类「{cat.name}」"

    # 2. Anime / Documentary
    if ANIME_HINT_RE.search(title_hint):
        chosen = _match_alias_child(destination_folders, ANIME_FOLDER_ALIASES)
        if chosen:
            return chosen, f"识别为动漫，归入「{chosen['display_path']}」"

    if DOC_HINT_RE.search(title_hint):
        chosen = _match_alias_child(destination_folders, DOC_FOLDER_ALIASES)
        if chosen:
            return chosen, f"识别为纪录片，归入「{chosen['display_path']}」"

    # 3. TMDB media_type
    if media_type == "tv":
        chosen = _match_alias_child(destination_folders, TV_FOLDER_ALIASES)
        if chosen:
            return chosen, f"TMDB 类型为剧集，归入「{chosen['display_path']}」"

    if media_type == "movie":
        chosen = _match_alias_child(destination_folders, MOVIE_FOLDER_ALIASES)
        if chosen:
            return chosen, f"TMDB 类型为电影，归入「{chosen['display_path']}」"

    # 4. Regex TV hint
    if TV_HINT_RE.search(title_hint):
        chosen = _match_alias_child(destination_folders, TV_FOLDER_ALIASES)
        if chosen:
            return chosen, f"识别为剧集，归入「{chosen['display_path']}」"

    # 5. Default to movie folder if only clearly video and no other match? Keep conservative.
    return None, ""


def _build_organize_tools_schema() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "list_115_items",
                "description": "查看 115 网盘某个文件夹内的子文件夹与文件列表，用于确认模糊目录里的真实片名。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cid": {"type": "string", "description": "文件夹 CID"}
                    },
                    "required": ["cid"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_tmdb",
                "description": (
                    "当影视/剧集/动漫名称尚未包含 {tmdbid-xxxx} 标签时，调用 TMDB 搜索官方中文片名、年份与 tmdbid，"
                    "用于格式化文件夹名为 片名(年份){tmdbid-xxxx}。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "干净的中文或英文片名"},
                        "year": {"type": "integer", "description": "上映/首播年份（可选）"},
                        "media_type": {
                            "type": "string",
                            "enum": ["multi", "movie", "tv"],
                        },
                    },
                    "required": ["query"],
                },
            },
        },
    ]


async def _enrich_organize_items_tmdb(
    items: list[OrganizeProposal],
    tmdb_config: dict[str, str] | None,
    destination_folders: list[dict[str, str]],
    categories: list[CategoryMapping],
    source_parent_cid: str,
    traces: list[ToolTrace],
    warnings: list[str],
) -> None:
    if not (tmdb_config and tmdb_config.get("api_key", "").strip()):
        return
    base_url = tmdb_config.get("base_url") or "https://api.themoviedb.org/3"
    api_key = tmdb_config["api_key"]
    try:
        tmdb_client = TmdbClient(base_url, api_key, proxy=tmdb_config.get("proxy"))
    except ValueError:
        return

    for item in items:
        if has_tmdbid_tag(item.original_name) or has_tmdbid_tag(item.new_folder_name):
            continue
        if item.tmdb_id is not None:
            continue
        if is_likely_non_media_title(item.original_name) and not item.sample_files:
            continue

        # Pick best name hint (use inner sample file if folder name is generic)
        hint_source = item.original_name
        if item.is_dir and item.sample_files and _looks_ambiguous_folder(item.original_name):
            hint_source = item.sample_files[0]

        query, year, media_type = extract_media_query_hint(hint_source)
        if (not query or len(query) < 2) and item.sample_files and hint_source != item.sample_files[0]:
            query, year, media_type = extract_media_query_hint(item.sample_files[0])
        if not query or len(query) < 2:
            continue

        try:
            results = await tmdb_client.search_media(query=query, year=year, media_type=media_type)
            if not results:
                traces.append(
                    ToolTrace(
                        tool="search_tmdb",
                        summary=f"搜索「{query}」({year or '年份未知'}) → 未找到匹配条目",
                    )
                )
                continue

            top = results[0]
            item.tmdb_id = top["tmdb_id"]
            item.tmdb_media_type = top["media_type"]
            item.new_folder_name = top["formatted_folder_name"]
            traces.append(
                ToolTrace(
                    tool="search_tmdb",
                    summary=f"匹配「{query}」→ {top['formatted_folder_name']} ({top['media_type']})",
                )
            )

            # Route if currently still pointing at source_parent_cid
            if item.target_cid == source_parent_cid:
                dest, reason = _pick_destination_for_entry(
                    f"{item.original_name} {' '.join(item.sample_files)} {item.new_folder_name}",
                    item.tmdb_media_type,
                    destination_folders,
                    categories,
                )
                if dest:
                    item.target_cid = dest["cid"]
                    item.target_folder_name = dest["display_path"]
                    item.reason = f"{item.reason} · {reason}" if item.reason else reason

            if item.is_dir:
                item.action = "rename_and_move" if item.new_folder_name != item.original_name else "move_only"
            else:
                item.action = "wrap_and_move"
            item.reason = (
                f"{item.reason} · TMDB 命名：{top['formatted_folder_name']}"
                if item.reason
                else f"TMDB 命名：{top['formatted_folder_name']}"
            )
        except Exception as exc:
            warnings.append(f"TMDB 搜索「{query}」失败：{exc}")


async def plan_organize_default_folder(
    req: OrganizePlanRequest,
    cookie: str,
    llm_config: dict[str, str] | None,
    tmdb_config: dict[str, str] | None,
) -> OrganizePlanResponse:
    traces: list[ToolTrace] = []
    warnings: list[str] = []

    parent_cid = str(req.default_folder.cid or "0")
    parent_name = req.default_folder.name or "根目录"
    pan = Pan115Client(cookie)

    listing = await pan.list_items(parent_cid)
    all_folders = listing.get("folders") or []
    all_files = listing.get("files") or []
    traces.append(
        ToolTrace(
            tool="list_115_items",
            summary=f"扫描「{parent_name}」：{len(all_folders)} 个文件夹、{len(all_files)} 个文件",
        )
    )

    category_cids = {str(c.cid) for c in req.categories if c.cid}
    destination_folders: list[dict[str, str]] = []
    seen_dest_cids: set[str] = set()
    known_dest_map: dict[str, str] = {parent_cid: parent_name}

    def add_dest(cid: str, name: str, display_path: str) -> None:
        if cid and cid not in seen_dest_cids:
            seen_dest_cids.add(cid)
            destination_folders.append({"cid": cid, "name": name, "display_path": display_path})
            known_dest_map[cid] = display_path

    # 1. Reserved category folders living inside default_folder (Layout B)
    pending_folders: list[dict[str, Any]] = []
    for f in all_folders:
        f_cid = str(f["cid"])
        f_name = str(f["name"])
        if _is_reserved_category_folder(f_name, f_cid, category_cids):
            disp = f"{parent_name}/{f_name}" if parent_name != "根目录" else f_name
            add_dest(f_cid, f_name, disp)
        else:
            pending_folders.append(f)

    # 2. Configured external category folders + their 1-level children (Layout A)
    inspected_cats = 0
    for cat in req.categories:
        c_cid = str(cat.cid or "").strip()
        c_name = cat.folder_name or cat.name or c_cid
        if not c_cid or c_cid == parent_cid:
            continue
        add_dest(c_cid, cat.name or c_name, c_name)
        if inspected_cats < 6:
            inspected_cats += 1
            await asyncio.sleep(0.15)
            try:
                sub = await pan.list_folders(c_cid)
                for sf in sub.get("folders", []):
                    sf_cid = str(sf["cid"])
                    sf_name = str(sf["name"])
                    add_dest(sf_cid, sf_name, f"{c_name}/{sf_name}")
            except Pan115Error as exc:
                warnings.append(f"读取分类目录「{c_name}」子目录失败：{exc.message}")

    raw_pending: list[dict[str, Any]] = []
    for f in pending_folders:
        raw_pending.append({"file_id": str(f["cid"]), "is_dir": True, "original_name": str(f["name"])})
    for fl in all_files:
        raw_pending.append({"file_id": str(fl["fid"]), "is_dir": False, "original_name": str(fl["name"])})

    if not raw_pending:
        return OrganizePlanResponse(
            reply=f"「{parent_name}」内暂时没有待整理的媒体文件或文件夹（已自动忽略 movie/tv 等分类目录）。",
            mode="regex",
            items=[],
            warnings=warnings,
            tool_traces=traces,
        )

    if len(raw_pending) > 30:
        warnings.append(f"「{parent_name}」内待整理项目共 {len(raw_pending)} 项，本次先处理前 30 项。")
        raw_pending = raw_pending[:30]

    # 3. Inspect ambiguous pending folders (up to 10) to grab inner sample filenames
    inspected_count = 0
    for entry in raw_pending:
        entry["sample_files"] = []
        if entry["is_dir"] and inspected_count < 10 and _looks_ambiguous_folder(entry["original_name"]):
            inspected_count += 1
            await asyncio.sleep(0.15)
            try:
                inner = await pan.list_items(entry["file_id"])
                media_names = [
                    str(x["name"])
                    for x in inner.get("files", [])
                    if str(x["name"]).lower().endswith(VIDEO_EXTS)
                ]
                if not media_names:
                    media_names = [str(x["name"]) for x in inner.get("files", [])]
                if not media_names:
                    media_names = [str(x["name"]) for x in inner.get("folders", [])]
                entry["sample_files"] = media_names[:5]
                if entry["sample_files"]:
                    traces.append(
                        ToolTrace(
                            tool="list_115_items",
                            summary=f"探测「{entry['original_name']}」内部：{', '.join(entry['sample_files'][:3])}",
                        )
                    )
            except Pan115Error:
                pass

    # Build deterministic baseline proposals first (used in regex mode & as fallback)
    def build_baseline_proposals() -> list[OrganizeProposal]:
        props: list[OrganizeProposal] = []
        for entry in raw_pending:
            orig = entry["original_name"]
            is_dir = bool(entry["is_dir"])
            samples = list(entry.get("sample_files") or [])
            non_media = is_likely_non_media_title(orig) and not samples
            already_tagged = has_tmdbid_tag(orig)

            hint_text = f"{orig} {' '.join(samples)}"
            dest, reason = _pick_destination_for_entry(hint_text, "", destination_folders, req.categories)

            target_cid = dest["cid"] if dest else parent_cid
            target_name = dest["display_path"] if dest else parent_name

            if non_media:
                action = "skip"
                reason = "疑似非影视文件，建议跳过"
            elif dest is not None and dest["cid"] != parent_cid:
                action = "move_only" if is_dir else "wrap_and_move"
            else:
                action = "skip"
                reason = "暂未匹配到目标分类目录" if not already_tagged else "已含 tmdbid 标签，但未匹配到其他分类目录"

            new_name = ""
            if not is_dir and action == "wrap_and_move":
                stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", orig).strip()
                new_name = sanitize_folder_component(stem)

            props.append(
                OrganizeProposal(
                    id=str(uuid.uuid4())[:8],
                    file_id=entry["file_id"],
                    is_dir=is_dir,
                    original_name=orig,
                    source_parent_cid=parent_cid,
                    sample_files=samples,
                    action=action,  # type: ignore[arg-type]
                    new_folder_name=new_name,
                    target_cid=target_cid,
                    target_folder_name=target_name,
                    reason=reason or ("已包含 tmdbid 规范标签" if already_tagged else ""),
                )
            )
        return props

    # Try LLM mode if configured
    use_llm = bool(
        llm_config
        and llm_config.get("base_url", "").strip()
        and llm_config.get("api_key", "").strip()
        and llm_config.get("model", "").strip()
    )
    if use_llm and llm_config is not None:
        base_url = llm_config["base_url"].strip().rstrip("/")
        api_key = llm_config["api_key"].strip()
        model = llm_config["model"].strip()
        endpoint = _resolve_chat_completions_url(base_url)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        tmdb_enabled = bool(tmdb_config and tmdb_config.get("api_key", "").strip())
        system_prompt = (
            "你是 115 网盘媒体库整理助手（第 2 阶段：扫描默认目录 → 识别真实片名/类型 → TMDB 规范命名 → 移动到分类目录）。\n"
            f"默认目录：{parent_name} (cid={parent_cid})\n"
            f"可用的目标分类目录（`target_cid` 必须严格从这里选择，严禁编造 CID）：\n"
            f"{json.dumps(destination_folders, ensure_ascii=False)}\n"
            f"待整理项目（含模糊文件夹内探测到的 `sample_files`）：\n"
            f"{json.dumps(raw_pending, ensure_ascii=False)}\n"
            + (
                "TMDB 已配置：对每一个尚不含 `{tmdbid-xxxx}` / `[tmdbid=xxxx]` 标签的影视项目，"
                "请结合 `original_name` 和 `sample_files` 推断真实片名，调用 `search_tmdb` 获取官方中文名、年份与 tmdbid，"
                "并将 `new_folder_name` 设置为 `片名(年份){tmdbid-xxxx}`（如 `蜘蛛侠(2002){tmdbid-557}`），同时填写 `tmdb_id` 和 `tmdb_media_type`。\n"
                if tmdb_enabled
                else "TMDB 尚未配置：无需调用 `search_tmdb`，仅做类型识别与目录移动建议。\n"
            )
            + "动作 `action` 规范：\n"
            "- 文件夹且需要重命名并移动：`rename_and_move`\n"
            "- 文件夹且已含 tmdbid 标签只需移动：`move_only`（`new_folder_name` 留空）\n"
            "- 单个散落视频文件：`wrap_and_move`（在目标目录下创建 `new_folder_name` 并移入）\n"
            "- 非影视文件或无法识别/无需变动：`skip`\n"
            "注意：如果目标文件夹信息仍不清楚，可调用 `list_115_items` 继续查看。不要声称已经执行移动或重命名。\n"
            "最终回复必须包含如下 JSON 代码块：\n"
            "```json\n"
            "{\n"
            '  "reply": "简明中文总结",\n'
            '  "items": [\n'
            "    {\n"
            '      "file_id": "原样保留",\n'
            '      "action": "rename_and_move | wrap_and_move | move_only | skip",\n'
            '      "new_folder_name": "蜘蛛侠(2002){tmdbid-557}",\n'
            '      "target_cid": "真实目标目录CID",\n'
            '      "target_folder_name": "目标目录display_path",\n'
            '      "tmdb_id": 557,\n'
            '      "tmdb_media_type": "movie 或 tv",\n'
            '      "reason": "判断依据"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "```"
        )
        user_prompt = req.instruction.strip() or f"请整理「{parent_name}」里的媒体文件。"
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        org_tools = _build_organize_tools_schema()
        tools_enabled = True
        entry_by_id = {e["file_id"]: e for e in raw_pending}

        try:
            async with httpx.AsyncClient(**httpx_client_kwargs_for_url(endpoint, timeout=60.0)) as client:
                final_content = ""
                for _ in range(8):
                    body: dict[str, Any] = {
                        "model": model,
                        "messages": messages,
                        "temperature": 0.1,
                    }
                    if tools_enabled:
                        body["tools"] = org_tools
                        body["tool_choice"] = "auto"
                    resp = await client.post(endpoint, headers=headers, json=body)
                    if resp.status_code in (400, 422) and tools_enabled:
                        tools_enabled = False
                        continue
                    if resp.status_code >= 400:
                        raise RuntimeError(f"LLM HTTP {resp.status_code}: {resp.text[:200]}")

                    data = resp.json()
                    msg = (data.get("choices") or [{}])[0].get("message") or {}
                    tool_calls = msg.get("tool_calls") or []
                    if tool_calls and tools_enabled:
                        messages.append(msg)
                        for tc in tool_calls:
                            fn = tc.get("function") or {}
                            fn_name = str(fn.get("name") or "")
                            fn_args = _parse_tool_arguments(fn.get("arguments"))
                            if fn_name == "list_115_items":
                                cid = str(fn_args.get("cid") or parent_cid)
                                try:
                                    sub = await pan.list_items(cid)
                                    traces.append(
                                        ToolTrace(
                                            tool="list_115_items",
                                            summary=f"探测 CID={cid}：{len(sub['folders'])} 目录 / {len(sub['files'])} 文件",
                                        )
                                    )
                                    tool_out = json.dumps(sub, ensure_ascii=False)
                                except Pan115Error as exc:
                                    tool_out = json.dumps({"error": exc.message}, ensure_ascii=False)
                            elif fn_name == "search_tmdb":
                                tool_out = await _run_tool(
                                    "search_tmdb", fn_args, cookie, tmdb_config, traces, {"shares": [], "magnets": [], "ed2ks": [], "direct_files": []}, known_dest_map
                                )
                            else:
                                tool_out = json.dumps({"error": f"未知工具: {fn_name}"}, ensure_ascii=False)
                            messages.append(
                                {
                                    "role": "tool",
                                    "name": fn_name,
                                    "tool_call_id": tc.get("id", ""),
                                    "content": tool_out,
                                }
                            )
                        continue

                    final_content = str(msg.get("content") or "")
                    break

            parsed = _extract_json_object(final_content)
            if parsed is not None and isinstance(parsed.get("items"), list):
                llm_items: list[OrganizeProposal] = []
                for raw_i in parsed["items"]:
                    if not isinstance(raw_i, dict):
                        continue
                    fid = str(raw_i.get("file_id") or "").strip()
                    src = entry_by_id.get(fid)
                    if not src:
                        continue
                    action = str(raw_i.get("action") or "skip")
                    if action not in ("rename_and_move", "wrap_and_move", "move_only", "skip"):
                        action = "skip"
                    valid_cid, valid_name = _validate_target_folder(
                        str(raw_i.get("target_cid") or parent_cid),
                        str(raw_i.get("target_folder_name") or parent_name),
                        known_dest_map,
                        req.default_folder,
                        warnings,
                    )
                    raw_tid = raw_i.get("tmdb_id")
                    tid: int | None = None
                    if isinstance(raw_tid, int):
                        tid = raw_tid
                    elif isinstance(raw_tid, str) and raw_tid.strip().isdigit():
                        tid = int(raw_tid.strip())
                    new_fname = sanitize_folder_component(str(raw_i.get("new_folder_name") or ""))
                    llm_items.append(
                        OrganizeProposal(
                            id=str(uuid.uuid4())[:8],
                            file_id=fid,
                            is_dir=bool(src["is_dir"]),
                            original_name=src["original_name"],
                            source_parent_cid=parent_cid,
                            sample_files=list(src.get("sample_files") or []),
                            action=action,  # type: ignore[arg-type]
                            new_folder_name=new_fname,
                            target_cid=valid_cid,
                            target_folder_name=valid_name,
                            tmdb_id=tid,
                            tmdb_media_type=str(raw_i.get("tmdb_media_type") or ""),
                            reason=str(raw_i.get("reason") or "LLM 整理建议"),
                        )
                    )

                if llm_items:
                    await _enrich_organize_items_tmdb(
                        llm_items, tmdb_config, destination_folders, req.categories, parent_cid, traces, warnings
                    )
                    reply_text = str(
                        parsed.get("reply")
                        or f"已扫描「{parent_name}」，生成 {len(llm_items)} 条整理建议，请确认后执行重命名与移动。"
                    ).strip()
                    return OrganizePlanResponse(
                        reply=reply_text,
                        mode="llm",
                        items=llm_items,
                        warnings=warnings,
                        tool_traces=traces,
                    )

            warnings.append("LLM 整理结果未能解析，已自动回退到规则 + TMDB 整理。")
        except Exception as exc:
            warnings.append(f"LLM 整理调用失败（{exc}），已自动回退到规则 + TMDB 整理。")

    # Regex + TMDB fallback mode
    proposals = build_baseline_proposals()
    await _enrich_organize_items_tmdb(
        proposals, tmdb_config, destination_folders, req.categories, parent_cid, traces, warnings
    )
    active_cnt = sum(1 for p in proposals if p.action != "skip")
    reply = (
        f"已扫描「{parent_name}」，共发现 {len(proposals)} 项待整理资源（建议处理 {active_cnt} 项）。"
        "请核对规范名称与目标分类目录后点击「确认执行整理」。"
    )
    return OrganizePlanResponse(
        reply=reply,
        mode="regex",
        items=proposals,
        warnings=warnings,
        tool_traces=traces,
    )
