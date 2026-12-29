from __future__ import annotations

import re
from typing import Any, Literal

import httpx

from .http_utils import build_async_client, format_httpx_error, get_system_http_proxy


TMDB_TAG_RE = re.compile(r"[\{\[]\s*tmdb(?:id)?\s*[-=:]\s*(\d+)\s*[\}\]]", re.IGNORECASE)

ILLEGAL_PATH_CHARS_RE = re.compile(r'[\\/:*?"<>|]+')

MEDIA_EXT_RE = re.compile(
    r"\.(?:mkv|mp4|avi|mov|wmv|flv|ts|m2ts|iso|rmvb|webm|srt|ass|ssa|sub|sup|torrent|zip|rar|7z)$",
    re.IGNORECASE,
)

BRACKET_TAG_RE = re.compile(r"\[[^\]]*\]|【[^】]*】")

TV_INDICATOR_RE = re.compile(
    r"(?:\bS\d{1,2}(?:E\d{1,2}(?:-E?\d{1,2})?)?\b|\bEP?\d{1,3}\b|第[一二三四五六七八九十\d]+[季集]|全\d+集|\bSeason\s*\d+\b)",
    re.IGNORECASE,
)

YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")

RELEASE_NOISE_RE = re.compile(
    r"\b(?:"
    r"2160p|1080p|1080i|720p|480p|4k|8k|uhd|"
    r"bluray|blu-ray|bdrip|bdremux|remux|brrip|"
    r"web-dl|webdl|webrip|web|hdtv|dvdrip|dvd|hdcam|cam|tc|"
    r"hdr10\+?|hdr|dv|dovi|sdr|hlg|10bit|8bit|"
    r"x264|x265|h\.?264|h\.?265|hevc|avc|av1|vp9|mpeg|"
    r"aac|ac3|eac3|ddp\d(?:\.\d)?|dd\d(?:\.\d)?|dts(?:-hd)?|ma|truehd|atmos|flac|mp3|pcm|"
    r"proper|repack|internal|extended|unrated|directors?\.?cut|imax|nf|amzn|dsnp|atvp|hmax|"
    r"chs|cht|eng|jpn|kor|chi|sub|subs|dub|dual|multi|complete|"
    r"s\d{1,2}(?:e\d{1,2}(?:-e?\d{1,2})?)?|ep?\d{1,3}|season\s*\d+"
    r")\b",
    re.IGNORECASE,
)

NON_MEDIA_EXT_RE = re.compile(
    r"\.(?:pdf|epub|mobi|azw3|doc|docx|xls|xlsx|ppt|pptx|dmg|exe|msi|apk|deb|rpm|appimage)$",
    re.IGNORECASE,
)

OS_ISO_RE = re.compile(
    r"\b(?:ubuntu|debian|centos|fedora|archlinux|windows\s*\d+|win10|win11|macos|kali)\b",
    re.IGNORECASE,
)


def has_tmdbid_tag(text: str) -> bool:
    return bool(TMDB_TAG_RE.search(text or ""))


def sanitize_folder_component(name: str) -> str:
    cleaned = ILLEGAL_PATH_CHARS_RE.sub(" ", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned


def format_media_folder_name(title: str, year: str | int | None, tmdb_id: int | str) -> str:
    clean_title = sanitize_folder_component(str(title))
    tid = str(tmdb_id).strip()
    year_str = str(year).strip() if year is not None else ""
    if re.fullmatch(r"\d{4}", year_str):
        return f"{clean_title}({year_str}){{tmdbid-{tid}}}"
    return f"{clean_title}{{tmdbid-{tid}}}"


def is_likely_non_media_title(raw_title: str) -> bool:
    text = (raw_title or "").strip()
    if not text:
        return True
    if NON_MEDIA_EXT_RE.search(text):
        return True
    if text.lower().endswith(".iso") and OS_ISO_RE.search(text):
        return True
    if text.startswith("磁力资源 (") or text in ("磁力下载任务", "eD2k 下载任务"):
        return True
    if text.startswith("115 分享 ("):
        return True
    return False


def extract_media_query_hint(raw_title: str) -> tuple[str, int | None, Literal["multi", "movie", "tv"]]:
    text = (raw_title or "").strip()
    # Strip trailing file extension first
    text = MEDIA_EXT_RE.sub("", text)
    # Strip bracketed release group tags
    text = BRACKET_TAG_RE.sub(" ", text)

    media_type: Literal["multi", "movie", "tv"] = "tv" if TV_INDICATOR_RE.search(text) else "multi"

    # Extract Chinese season markers before cleaning
    text = re.sub(r"第[一二三四五六七八九十\d]+[季集]|全\d+集", " ", text)

    # Replace separators with spaces
    text = re.sub(r"[._]+", " ", text)

    year: int | None = None
    # Prefer a year token that is not the very first word if there is another word before it
    year_matches = list(YEAR_RE.finditer(text))
    if year_matches:
        chosen = year_matches[0]
        if chosen.start() == 0 and len(year_matches) > 1:
            chosen = year_matches[1]
        if chosen.start() > 0 or len(text.strip()) > 4:
            year = int(chosen.group(1))
            # If the year clearly precedes release noise, keep the part before year as the title hint
            prefix = text[: chosen.start()].strip(" -()[]")
            if prefix:
                text = prefix
            else:
                text = text[: chosen.start()] + " " + text[chosen.end() :]

    # Remove noise tokens
    noise_match = RELEASE_NOISE_RE.search(text)
    if noise_match and noise_match.start() > 1:
        text = text[: noise_match.start()]
    text = RELEASE_NOISE_RE.sub(" ", text)

    # Drop trailing release group like "-CHD" / "-FGT"
    text = re.sub(r"\s*-\s*[A-Za-z0-9]{2,12}$", "", text.strip())
    text = re.sub(r"[()（）]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -.")

    return text, year, media_type


class TmdbClient:
    """Stateless async TMDB API client.

    Supports both TMDB v3 API Key (query param) and v4 Read Access Token (Bearer header).
    API keys are never persisted or logged.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
        proxy: str | None = None,
    ) -> None:
        cleaned_base = (base_url or "https://api.themoviedb.org/3").strip().rstrip("/")
        if not cleaned_base:
            cleaned_base = "https://api.themoviedb.org/3"
        cleaned_key = (api_key or "").strip()
        if not cleaned_key:
            raise ValueError("未提供 TMDB API Key")
        cleaned_proxy = (proxy or "").strip() or None
        if cleaned_proxy and not cleaned_proxy.startswith(("http://", "https://")):
            raise ValueError("代理地址仅支持 http:// 或 https:// 协议（如 http://127.0.0.1:7897）")
        self._base_url = cleaned_base
        self._api_key = cleaned_key
        self._use_bearer = cleaned_key.startswith("eyJ") or len(cleaned_key) > 64
        self._transport = transport
        self._timeout = timeout
        self._proxy = cleaned_proxy

    def _auth_params_and_headers(self, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
        merged_params = dict(params or {})
        headers = {"Accept": "application/json"}
        if self._use_bearer:
            headers["Authorization"] = f"Bearer {self._api_key}"
        else:
            merged_params["api_key"] = self._api_key
        return merged_params, headers

    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        req_params, headers = self._auth_params_and_headers(params)
        url = f"{self._base_url}/{path.lstrip('/')}"
        try:
            async with build_async_client(
                url,
                timeout=self._timeout,
                transport=self._transport,
                follow_redirects=True,
                explicit_proxy=self._proxy,
            ) as client:
                resp = await client.get(url, params=req_params, headers=headers)
        except httpx.TimeoutException as exc:
            detail = format_httpx_error(exc)
            raise RuntimeError(f"请求 TMDB 超时（{type(exc).__name__}: {detail} @ {url}）") from exc
        except httpx.HTTPError as exc:
            detail = format_httpx_error(exc)
            raise RuntimeError(f"请求 TMDB 网络异常（{type(exc).__name__}: {detail} @ {url}）") from exc
        if resp.status_code >= 400:
            raise RuntimeError(f"TMDB HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
        if not isinstance(data, dict):
            raise RuntimeError("TMDB 返回格式异常")
        return data

    async def test_connection(self) -> dict[str, Any]:
        try:
            data = await self._get_json("/configuration")
            images = data.get("images") or {}
            secure_base = images.get("secure_base_url") or ""
            mode = "v4 Bearer Token" if self._use_bearer else "v3 API Key"
            if self._proxy:
                net_mode = "指定代理"
            elif get_system_http_proxy():
                net_mode = "系统代理"
            else:
                net_mode = "直连"
            return {
                "ok": True,
                "message": f"TMDB 连接成功（鉴权方式：{mode}，网络：{net_mode}{'，图片节点正常' if secure_base else ''}）",
            }
        except Exception as exc:
            return {"ok": False, "message": f"TMDB 连接失败：{exc}"}

    async def search_media(
        self,
        query: str,
        year: int | None = None,
        media_type: Literal["multi", "movie", "tv"] = "multi",
        language: str = "zh-CN",
    ) -> list[dict[str, Any]]:
        clean_query = (query or "").strip()
        if not clean_query:
            return []

        mt: Literal["multi", "movie", "tv"] = media_type if media_type in ("multi", "movie", "tv") else "multi"
        params: dict[str, Any] = {
            "query": clean_query,
            "language": language,
            "include_adult": "false",
        }
        if mt == "movie":
            path = "/search/movie"
            if year:
                params["year"] = str(year)
        elif mt == "tv":
            path = "/search/tv"
            if year:
                params["first_air_date_year"] = str(year)
        else:
            path = "/search/multi"

        data = await self._get_json(path, params=params)
        raw_results = data.get("results") or []
        if not isinstance(raw_results, list):
            return []

        candidates: list[tuple[int, int, dict[str, Any]]] = []
        for idx, item in enumerate(raw_results):
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("media_type") or (mt if mt != "multi" else ""))
            if item_type == "person":
                continue
            tmdb_id = item.get("id")
            if tmdb_id is None:
                continue

            if item_type == "tv":
                title = str(item.get("name") or item.get("original_name") or "").strip()
                original_title = str(item.get("original_name") or "").strip()
                date_str = str(item.get("first_air_date") or "")
            else:
                item_type = item_type or "movie"
                title = str(item.get("title") or item.get("name") or item.get("original_title") or "").strip()
                original_title = str(item.get("original_title") or item.get("original_name") or "").strip()
                date_str = str(item.get("release_date") or item.get("first_air_date") or "")

            item_year = date_str[:4] if len(date_str) >= 4 and date_str[:4].isdigit() else ""
            formatted = format_media_folder_name(title, item_year, tmdb_id)

            year_priority = 0 if (year and item_year == str(year)) else 1
            candidates.append(
                (
                    year_priority,
                    idx,
                    {
                        "tmdb_id": int(tmdb_id),
                        "media_type": item_type,
                        "title": title,
                        "original_title": original_title,
                        "year": item_year,
                        "overview": str(item.get("overview") or "")[:160],
                        "formatted_folder_name": formatted,
                    },
                )
            )

        candidates.sort(key=lambda pair: (pair[0], pair[1]))
        return [c[2] for c in candidates[:5]]
