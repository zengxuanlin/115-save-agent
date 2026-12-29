from __future__ import annotations

import html
import ipaddress
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from .http_utils import build_async_client


DEFAULT_FETCH_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

SHARE_URL_RE = re.compile(
    r"https?://(?:www\.|v\.)?(?:115\.com|115cdn\.com|anxia\.com)/s/([A-Za-z0-9]+)(?:\?[^\s<>\"'）)】\]]*)?",
    re.IGNORECASE,
)

MAGNET_RE = re.compile(
    r"magnet:\?xt=urn:btih:[A-Za-z0-9]{16,64}(?:&amp;[A-Za-z0-9_.~%+\-=:/]*|&[A-Za-z0-9_.~%+\-=:/]*)*",
    re.IGNORECASE,
)

ED2K_RE = re.compile(
    r"ed2k://\|file\|[^\s<>\"'）)】\]]+\|/",
    re.IGNORECASE,
)

HTTP_URL_RE = re.compile(
    r"https?://[^\s<>\"'）)】\]]+",
    re.IGNORECASE,
)

PASSWORD_NEAR_RE = re.compile(
    r"(?:提取码|访问码|密码|口令|码)\s*[:：=\s]\s*([A-Za-z0-9]{4})\b",
    re.IGNORECASE,
)

DIRECT_FILE_EXTS = (
    ".torrent",
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".wmv",
    ".zip",
    ".rar",
    ".7z",
    ".iso",
    ".pdf",
    ".epub",
    ".flac",
    ".mp3",
)

SHARE_DOMAINS = ("115.com", "115cdn.com", "anxia.com")
MAX_FETCH_BYTES = 2 * 1024 * 1024


def _trim_url_tail(url: str) -> str:
    return url.rstrip(".,;!?，。；！？、")


def _extract_magnet_title(url: str) -> str:
    try:
        parsed = urlparse(url)
        qs = parse_qs(parsed.query)
        dn = qs.get("dn", [])
        if dn and dn[0].strip():
            return unquote(dn[0].strip())
    except Exception:
        pass
    btih = re.search(r"urn:btih:([A-Za-z0-9]+)", url, re.IGNORECASE)
    return f"磁力资源 ({btih.group(1)[:8]}...)" if btih else "磁力下载任务"


def _extract_ed2k_title(url: str) -> str:
    parts = url.split("|")
    if len(parts) >= 3 and parts[2].strip():
        return unquote(parts[2].strip())
    return "eD2k 下载任务"


def _extract_http_filename(url: str) -> str:
    parsed = urlparse(url)
    name = unquote(parsed.path.rsplit("/", 1)[-1]).strip()
    return name or url[:60]


def _is_115_share_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
        path = urlparse(url).path
    except Exception:
        return False
    return any(host == d or host.endswith("." + d) for d in SHARE_DOMAINS) and path.startswith("/s/")


def _is_direct_file_url(url: str) -> bool:
    try:
        path = urlparse(url).path.lower()
    except Exception:
        return False
    return any(path.endswith(ext) for ext in DIRECT_FILE_EXTS)


def extract_resources(text: str) -> dict[str, Any]:
    raw = html.unescape(text or "")

    shares: list[dict[str, Any]] = []
    seen_share_codes: set[str] = set()
    share_spans: list[tuple[int, int, dict[str, Any]]] = []

    for m in SHARE_URL_RE.finditer(raw):
        full_url = _trim_url_tail(m.group(0))
        share_code = m.group(1)
        if share_code in seen_share_codes:
            continue
        seen_share_codes.add(share_code)

        receive_code = ""
        try:
            qs = parse_qs(urlparse(full_url).query)
            for key in ("password", "pwd", "receive_code"):
                if qs.get(key) and qs[key][0].strip():
                    receive_code = qs[key][0].strip()
                    break
        except Exception:
            pass

        entry: dict[str, Any] = {
            "url": full_url,
            "share_code": share_code,
            "receive_code": receive_code,
            "title": f"115 分享 ({share_code})",
        }
        shares.append(entry)
        share_spans.append((m.start(), m.end(), entry))

    # Pair nearby "提取码/访问码/密码" tokens with shares that don't have one yet
    for _, end_pos, entry in share_spans:
        if entry["receive_code"]:
            continue
        window = raw[end_pos : end_pos + 64]
        pw_match = PASSWORD_NEAR_RE.search(window)
        if pw_match:
            entry["receive_code"] = pw_match.group(1)

    # Also handle case where only one share exists and code appears earlier in the message
    if len(shares) == 1 and not shares[0]["receive_code"]:
        pw_match = PASSWORD_NEAR_RE.search(raw)
        if pw_match:
            shares[0]["receive_code"] = pw_match.group(1)

    magnets: list[dict[str, str]] = []
    seen_magnets: set[str] = set()
    for m in MAGNET_RE.finditer(raw):
        url = _trim_url_tail(html.unescape(m.group(0)))
        btih_match = re.search(r"urn:btih:([A-Za-z0-9]+)", url, re.IGNORECASE)
        dedup_key = btih_match.group(1).lower() if btih_match else url.lower()
        if dedup_key in seen_magnets:
            continue
        seen_magnets.add(dedup_key)
        magnets.append({"url": url, "title": _extract_magnet_title(url)})

    ed2ks: list[dict[str, str]] = []
    seen_ed2ks: set[str] = set()
    for m in ED2K_RE.finditer(raw):
        url = m.group(0)
        key = url.lower()
        if key in seen_ed2ks:
            continue
        seen_ed2ks.add(key)
        ed2ks.append({"url": url, "title": _extract_ed2k_title(url)})

    direct_files: list[dict[str, str]] = []
    seen_direct: set[str] = set()
    webpage_urls: list[str] = []
    seen_pages: set[str] = set()

    for m in HTTP_URL_RE.finditer(raw):
        url = _trim_url_tail(m.group(0))
        if _is_115_share_url(url):
            continue
        if _is_direct_file_url(url):
            if url not in seen_direct:
                seen_direct.add(url)
                direct_files.append({"url": url, "title": _extract_http_filename(url)})
        else:
            if url not in seen_pages:
                seen_pages.add(url)
                webpage_urls.append(url)

    return {
        "shares": shares,
        "magnets": magnets,
        "ed2ks": ed2ks,
        "direct_files": direct_files,
        "webpage_urls": webpage_urls,
    }


def is_safe_public_url(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower().strip()
    if not host:
        return False
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            return False
    except ValueError:
        # Hostname (not raw IP)
        pass
    return True


async def fetch_webpage(
    url: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    if not is_safe_public_url(url):
        return {
            "ok": False,
            "url": url,
            "title": "",
            "text_snippet": "",
            "resources": extract_resources(""),
            "likely_js_or_auth_wall": False,
            "error": "不支持抓取内网或非 HTTP(S) 地址。",
        }

    try:
        async with build_async_client(
            url,
            timeout=15.0,
            transport=transport,
            follow_redirects=True,
        ) as client:
            async with client.stream(
                "GET",
                url,
                headers={"User-Agent": DEFAULT_FETCH_UA, "Accept": "text/html,application/xhtml+xml,*/*"},
            ) as resp:
                if resp.status_code >= 400:
                    return {
                        "ok": False,
                        "url": url,
                        "title": "",
                        "text_snippet": "",
                        "resources": extract_resources(""),
                        "likely_js_or_auth_wall": resp.status_code in (401, 403),
                        "error": f"网页返回 HTTP {resp.status_code}，可能需要登录或拦截了抓取请求。",
                    }
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    chunks.append(chunk)
                    total += len(chunk)
                    if total >= MAX_FETCH_BYTES:
                        break
                raw_bytes = b"".join(chunks)
                encoding = resp.encoding or "utf-8"
                body_text = raw_bytes.decode(encoding, errors="replace")
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "title": "",
            "text_snippet": "",
            "resources": extract_resources(""),
            "likely_js_or_auth_wall": False,
            "error": f"抓取网页失败：{exc}",
        }

    soup = BeautifulSoup(body_text, "html.parser")
    page_title = soup.title.get_text(" ", strip=True) if soup.title else ""

    hrefs: list[str] = []
    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if href:
            hrefs.append(href)

    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    visible_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    snippet = visible_text[:6000]

    combined = "\n".join(hrefs) + "\n" + visible_text
    resources = extract_resources(combined)
    found_count = (
        len(resources["shares"])
        + len(resources["magnets"])
        + len(resources["ed2ks"])
        + len(resources["direct_files"])
    )
    likely_js = found_count == 0 and len(visible_text) < 200

    return {
        "ok": True,
        "url": url,
        "title": page_title,
        "text_snippet": snippet,
        "resources": resources,
        "likely_js_or_auth_wall": likely_js,
        "error": "",
    }
