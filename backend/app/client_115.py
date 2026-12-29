from __future__ import annotations

import asyncio
import re
import time
from typing import Any

import httpx

from .http_utils import (
    build_async_client,
    format_httpx_error,
    get_system_http_proxy,
    is_fake_ip_host,
    is_loopback_url,
)


DEFAULT_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


class Pan115Error(Exception):
    def __init__(self, message: str, errno: int | str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.errno = errno


def normalize_cookie(raw: str) -> str:
    cleaned = raw.strip().replace("\r", " ").replace("\n", " ")
    if cleaned.lower().startswith("cookie:"):
        cleaned = cleaned[7:].strip()
    # Collapse duplicate whitespace around semicolons without altering cookie values
    cleaned = re.sub(r"\s*;\s*", "; ", cleaned).strip(" ;")
    return cleaned


def extract_uid_from_cookie(cookie: str) -> str:
    match = re.search(r"(?:^|;\s*)UID=([^;]+)", cookie)
    if not match:
        return ""
    raw_uid = match.group(1).strip()
    return raw_uid.split("_", 1)[0]


def _format_bytes(num: Any) -> str:
    try:
        val = float(num)
    except (TypeError, ValueError):
        return ""
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    idx = 0
    while val >= 1024 and idx < len(units) - 1:
        val /= 1024
        idx += 1
    return f"{val:.2f} {units[idx]}"


class Pan115Client:
    """Stateless async client for 115 Web API using per-request cookie forwarding.

    Cookies are kept strictly in memory for the lifetime of the request and never logged.
    """

    def __init__(
        self,
        cookie: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 20.0,
    ) -> None:
        normalized = normalize_cookie(cookie)
        if not normalized:
            raise Pan115Error("未提供 115 Cookie，请先在设置页填写 Cookie。")
        self._cookie = normalized
        self._transport = transport
        self._timeout = timeout

    def _headers(self, referer: str = "https://115.com/") -> dict[str, str]:
        return {
            "User-Agent": DEFAULT_UA,
            "Referer": referer,
            "Origin": "https://115.com",
            "Accept": "application/json, text/plain, */*",
            "Cookie": self._cookie,
        }

    def _client(self, timeout: float | None = None, target_url: str | None = None) -> httpx.AsyncClient:
        return build_async_client(
            target_url,
            timeout=timeout if timeout is not None else self._timeout,
            transport=self._transport,
            follow_redirects=True,
        )

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        referer: str = "https://115.com/",
        timeout: float | None = None,
    ) -> dict[str, Any]:
        req_timeout = timeout if timeout is not None else self._timeout
        headers = self._headers(referer=referer)

        # Keep MockTransport unit tests single-shot and deterministic
        if self._transport is not None:
            try:
                async with self._client(timeout=req_timeout, target_url=url) as client:
                    resp = await client.request(method, url, params=params, data=data, headers=headers)
            except httpx.TimeoutException as exc:
                detail = format_httpx_error(exc)
                suffix = f": {detail}" if detail and detail != "连接失败或被中断" else ""
                raise Pan115Error(f"请求 115 接口超时（{type(exc).__name__}{suffix} @ {url}）") from exc
            except httpx.HTTPError as exc:
                detail = format_httpx_error(exc)
                raise Pan115Error(f"请求 115 接口网络异常（{type(exc).__name__}: {detail} @ {url}）") from exc
        else:
            using_proxy = (not is_loopback_url(url)) and bool(get_system_http_proxy())
            transient_errors = (
                httpx.ConnectError,
                httpx.RemoteProtocolError,
                httpx.ProxyError,
                httpx.ReadError,
            )
            fallback_errors = (
                httpx.ConnectError,
                httpx.ProxyError,
                httpx.ConnectTimeout,
            )
            last_exc: httpx.HTTPError | None = None
            resp = None

            # Attempt 1 & 2: primary mode (with one short retry on transient drop)
            for attempt in range(2):
                try:
                    async with self._client(timeout=req_timeout, target_url=url) as client:
                        resp = await client.request(method, url, params=params, data=data, headers=headers)
                    last_exc = None
                    break
                except transient_errors as exc:
                    last_exc = exc
                    if attempt == 0:
                        await asyncio.sleep(0.4)
                        continue
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    break
                except httpx.HTTPError as exc:
                    last_exc = exc
                    break

            # Attempt 3: if proxy failed and host is NOT Fake-IP, try direct connection once
            if (
                resp is None
                and using_proxy
                and isinstance(last_exc, fallback_errors)
                and not is_fake_ip_host(url)
            ):
                try:
                    async with httpx.AsyncClient(
                        timeout=req_timeout,
                        follow_redirects=True,
                        trust_env=False,
                    ) as direct_client:
                        resp = await direct_client.request(method, url, params=params, data=data, headers=headers)
                    last_exc = None
                except httpx.HTTPError as exc:
                    last_exc = exc

            if resp is None and last_exc is not None:
                detail = format_httpx_error(last_exc)
                if isinstance(last_exc, httpx.TimeoutException):
                    suffix = f": {detail}" if detail and detail != "连接失败或被中断" else ""
                    raise Pan115Error(f"请求 115 接口超时（{type(last_exc).__name__}{suffix} @ {url}）") from last_exc
                raise Pan115Error(f"请求 115 接口网络异常（{type(last_exc).__name__}: {detail} @ {url}）") from last_exc

        if resp.status_code >= 400:
            raise Pan115Error(f"115 接口请求失败（HTTP {resp.status_code} @ {url}）", errno=resp.status_code)
        try:
            payload = resp.json()
        except ValueError as exc:
            snippet = re.sub(r"\s+", " ", resp.text or "").strip()[:100]
            hint = f"：{snippet}" if snippet else ""
            raise Pan115Error(
                f"115 接口返回了非 JSON 内容（HTTP {resp.status_code} @ {url}）{hint}"
            ) from exc
        if not isinstance(payload, dict):
            raise Pan115Error("115 接口响应格式异常。")
        return payload

    async def verify_cookie(self) -> dict[str, Any]:
        nav = await self._request_json(
            "GET",
            "https://my.115.com/",
            params={"ct": "ajax", "ac": "nav"},
            referer="https://115.com/",
        )
        if not nav.get("state"):
            msg = str(nav.get("error") or nav.get("message") or "Cookie 无效或已过期，请重新复制。")
            raise Pan115Error(msg, errno=nav.get("errno"))

        data = nav.get("data") or {}
        if not isinstance(data, dict) or not data.get("user_id"):
            raise Pan115Error("未获取到 115 用户信息，Cookie 可能已失效。")

        result: dict[str, Any] = {
            "ok": True,
            "user_id": str(data.get("user_id")),
            "user_name": str(data.get("user_name") or ""),
            "vip": data.get("vip"),
            "face": str(data.get("face") or ""),
            "space_info": None,
        }

        # Best-effort fetch of storage info
        try:
            info = await self._request_json(
                "GET",
                "https://webapi.115.com/files/index_info",
                referer="https://115.com/",
            )
            if info.get("state"):
                space = (info.get("data") or {}).get("space_info") or {}
                if isinstance(space, dict):
                    all_total = space.get("all_total") or {}
                    all_use = space.get("all_use") or {}
                    all_remain = space.get("all_remain") or {}
                    total_text = str(all_total.get("size_format") or _format_bytes(all_total.get("size")) or "")
                    used_text = str(all_use.get("size_format") or _format_bytes(all_use.get("size")) or "")
                    remain_text = str(all_remain.get("size_format") or _format_bytes(all_remain.get("size")) or "")
                    result["space_info"] = {
                        "total_text": total_text,
                        "used_text": used_text,
                        "remain_text": remain_text,
                    }
        except Pan115Error:
            pass

        return result

    async def list_items(self, cid: str = "0") -> dict[str, Any]:
        order = "user_ptime"
        data = await self._request_json(
            "GET",
            "https://webapi.115.com/files",
            params={
                "aid": "1",
                "cid": str(cid or "0"),
                "o": order,
                "asc": "0",
                "offset": "0",
                "show_dir": "1",
                "limit": "200",
                "natsort": "1",
                "format": "json",
            },
            referer="https://115.com/?cid=0&offset=0&mode=wangpan",
        )

        # 115 quirk: error 20130827 returns the preferred sort order in data["order"]
        if not data.get("state") and data.get("order"):
            order = str(data["order"])
            data = await self._request_json(
                "GET",
                "https://webapi.115.com/files",
                params={
                    "aid": "1",
                    "cid": str(cid or "0"),
                    "o": order,
                    "asc": "0",
                    "offset": "0",
                    "show_dir": "1",
                    "limit": "200",
                    "natsort": "1",
                    "format": "json",
                },
                referer="https://115.com/?cid=0&offset=0&mode=wangpan",
            )

        if not data.get("state"):
            msg = str(data.get("error") or data.get("error_msg") or "获取目录列表失败。")
            raise Pan115Error(msg, errno=data.get("errno"))

        raw_items = data.get("data") or []
        folders: list[dict[str, Any]] = []
        files: list[dict[str, Any]] = []
        if isinstance(raw_items, list):
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                item_name = str(item.get("n") or "").strip()
                if not item_name:
                    continue
                if item.get("fid"):
                    fid = str(item.get("fid"))
                    files.append(
                        {
                            "fid": fid,
                            "id": fid,
                            "name": item_name,
                            "is_dir": False,
                            "size": item.get("s"),
                            "ico": str(item.get("ico") or ""),
                        }
                    )
                else:
                    item_cid = str(item.get("cid") or "")
                    if item_cid:
                        folders.append(
                            {
                                "cid": item_cid,
                                "id": item_cid,
                                "name": item_name,
                                "is_dir": True,
                            }
                        )

        breadcrumbs: list[dict[str, str]] = []
        raw_path = data.get("path") or []
        if isinstance(raw_path, list):
            for p in raw_path:
                if not isinstance(p, dict):
                    continue
                p_cid = str(p.get("cid") if p.get("cid") is not None else "0")
                p_name = str(p.get("name") or ("根目录" if p_cid == "0" else p_cid))
                breadcrumbs.append({"cid": p_cid, "name": p_name})

        if not breadcrumbs:
            breadcrumbs = [{"cid": "0", "name": "根目录"}]

        return {
            "cid": str(cid or "0"),
            "folders": folders,
            "files": files,
            "breadcrumbs": breadcrumbs,
        }

    async def list_folders(self, cid: str = "0") -> dict[str, Any]:
        listing = await self.list_items(cid)
        return {
            "cid": listing["cid"],
            "folders": [{"cid": f["cid"], "name": f["name"]} for f in listing["folders"]],
            "breadcrumbs": listing["breadcrumbs"],
        }

    async def rename_item(self, file_id: str, new_name: str) -> dict[str, Any]:
        fid = str(file_id or "").strip()
        cname = str(new_name or "").strip()
        if not fid:
            return {"status": "error", "message": "缺少待重命名的文件/目录 ID。"}
        if not cname:
            return {"status": "error", "message": "新名称不能为空。"}

        data = await self._request_json(
            "POST",
            "https://webapi.115.com/files/batch_rename",
            data={f"files_new_name[{fid}]": cname},
            referer="https://115.com/",
        )
        if data.get("state"):
            return {"status": "success", "message": f"已重命名为「{cname}」"}

        errno = data.get("errno")
        err_msg = str(data.get("error") or data.get("error_msg") or "重命名失败")
        if str(errno) == "911":
            return {"status": "error", "message": "触发 115 风控验证（错误码 911），请先在网页端完成验证后重试。"}
        if str(errno) == "20004" or "已存在" in err_msg:
            return {"status": "warning", "message": f"目标名称已存在：{err_msg}"}
        return {"status": "error", "message": err_msg}

    async def move_items(self, file_ids: list[str], target_cid: str) -> dict[str, Any]:
        clean_ids = [str(fid).strip() for fid in file_ids if str(fid).strip()]
        pid = str(target_cid or "0").strip()
        if not clean_ids:
            return {"status": "error", "message": "没有需要移动的项目。"}
        if pid in clean_ids:
            return {"status": "error", "message": "不能将文件夹移动到其自身内部。"}

        form: dict[str, str] = {"pid": pid}
        for idx, fid in enumerate(clean_ids):
            form[f"fid[{idx}]"] = fid

        data = await self._request_json(
            "POST",
            "https://webapi.115.com/files/move",
            data=form,
            referer="https://115.com/",
        )
        if data.get("state"):
            return {"status": "success", "message": "已移动到目标目录"}

        errno = data.get("errno")
        err_msg = str(data.get("error") or data.get("error_msg") or "移动失败")
        if str(errno) == "911":
            return {"status": "error", "message": "触发 115 风控验证（错误码 911），请先在网页端完成验证后重试。"}
        return {"status": "error", "message": err_msg}

    async def create_folder(self, pid: str, cname: str) -> dict[str, Any]:
        folder_name = cname.strip()
        if not folder_name:
            raise Pan115Error("文件夹名称不能为空。")
        target_pid = str(pid or "0")

        data = await self._request_json(
            "POST",
            "https://webapi.115.com/files/add",
            data={"pid": target_pid, "cname": folder_name},
            referer="https://115.com/",
        )
        if data.get("state"):
            return {
                "cid": str(data.get("cid") or data.get("file_id") or ""),
                "name": str(data.get("cname") or folder_name),
                "already_existed": False,
            }

        errno = data.get("errno")
        err_msg = str(data.get("error") or data.get("error_msg") or "")
        if str(errno) == "20004" or "已存在" in err_msg:
            listing = await self.list_folders(target_pid)
            for item in listing["folders"]:
                if item["name"] == folder_name:
                    return {
                        "cid": item["cid"],
                        "name": item["name"],
                        "already_existed": True,
                    }
            raise Pan115Error(f"文件夹「{folder_name}」已存在，但未能匹配到其 CID。", errno=errno)

        raise Pan115Error(err_msg or "创建文件夹失败。", errno=errno)

    async def get_share_info(self, share_code: str, receive_code: str = "") -> dict[str, Any]:
        code = share_code.strip()
        if not code:
            return {
                "ok": False,
                "need_password": False,
                "share_title": "",
                "user_id": "",
                "file_count": None,
                "root_ids": [],
                "items": [],
                "error": "分享码为空",
            }

        data = await self._request_json(
            "GET",
            "https://webapi.115.com/share/snap",
            params={
                "share_code": code,
                "receive_code": receive_code.strip(),
                "offset": "0",
                "limit": "50",
                "cid": "",
            },
            referer=f"https://115cdn.com/s/{code}",
        )

        if not data.get("state"):
            errno = data.get("errno")
            err_msg = str(data.get("error") or data.get("error_msg") or "读取分享信息失败")
            need_pwd = str(errno) in ("4100008", "4100010") or any(
                kw in err_msg for kw in ("访问码", "提取码", "密码", "password")
            )
            return {
                "ok": False,
                "need_password": need_pwd,
                "share_title": "",
                "user_id": "",
                "file_count": None,
                "root_ids": [],
                "items": [],
                "error": err_msg,
            }

        payload = data.get("data") or {}
        shareinfo = payload.get("shareinfo") or {}
        userinfo = payload.get("userinfo") or {}
        raw_list = payload.get("list") or []

        root_ids: list[str] = []
        items: list[dict[str, Any]] = []
        if isinstance(raw_list, list):
            for entry in raw_list:
                if not isinstance(entry, dict):
                    continue
                is_dir = not entry.get("fid")
                entry_id = str(entry.get("cid") if is_dir else entry.get("fid") or "")
                entry_name = str(entry.get("n") or "")
                if entry_id:
                    root_ids.append(entry_id)
                items.append(
                    {
                        "id": entry_id,
                        "name": entry_name,
                        "is_dir": is_dir,
                        "size": entry.get("s"),
                    }
                )

        raw_count = payload.get("count")
        try:
            file_count: int | None = int(raw_count) if raw_count is not None else len(items)
        except (TypeError, ValueError):
            file_count = len(items)

        share_title = str(shareinfo.get("share_title") or (items[0]["name"] if items else code))
        user_id = str(userinfo.get("user_id") or "")

        return {
            "ok": True,
            "need_password": False,
            "share_title": share_title,
            "user_id": user_id,
            "file_count": file_count,
            "root_ids": root_ids,
            "items": items,
            "error": "",
        }

    async def receive_share(self, share_code: str, receive_code: str, target_cid: str) -> dict[str, Any]:
        info = await self.get_share_info(share_code, receive_code)
        if not info["ok"]:
            if info["need_password"]:
                return {
                    "status": "error",
                    "message": info["error"] or "该分享需要正确的提取码 / 访问码。",
                }
            return {"status": "error", "message": info["error"] or "无法读取分享内容。"}

        root_ids = info["root_ids"]
        if not root_ids:
            return {"status": "error", "message": "分享内未找到可转存的文件或目录。"}

        data = await self._request_json(
            "POST",
            "https://webapi.115.com/share/receive",
            data={
                "share_code": share_code.strip(),
                "receive_code": receive_code.strip(),
                "file_id": ",".join(root_ids),
                "cid": str(target_cid or "0"),
                "user_id": info["user_id"],
            },
            referer=f"https://115cdn.com/s/{share_code.strip()}",
        )

        if data.get("state"):
            return {"status": "success", "message": "转存成功"}

        err_msg = str(data.get("error") or data.get("error_msg") or "转存失败")
        errno = data.get("errno")
        if "已存在" in err_msg or "已接收" in err_msg:
            return {"status": "warning", "message": err_msg}
        if str(errno) == "911":
            return {"status": "error", "message": "触发 115 安全风控（错误码 911），请先在网页端完成验证后重试。"}
        return {"status": "error", "message": err_msg}

    async def add_offline_task(self, url: str, wp_path_id: str) -> dict[str, Any]:
        space = await self._request_json(
            "GET",
            "https://115.com/",
            params={
                "ct": "offline",
                "ac": "space",
                "_": str(int(time.time() * 1000)),
            },
            referer="https://115.com/",
            timeout=45.0,
        )
        sign = str(space.get("sign") or "")
        time_val = str(space.get("time") or "")
        uid = str(space.get("uid") or extract_uid_from_cookie(self._cookie))

        if not sign or not time_val:
            err = str(space.get("error") or space.get("error_msg") or "无法获取离线下载签名，请检查 Cookie 是否有效。")
            return {"status": "error", "message": err}

        resp = await self._request_json(
            "POST",
            "https://115.com/web/lixian/",
            params={"ct": "lixian", "ac": "add_task_url"},
            data={
                "url": url.strip(),
                "wp_path_id": str(wp_path_id or "0"),
                "uid": uid,
                "sign": sign,
                "time": time_val,
            },
            referer="https://115.com/",
            timeout=45.0,
        )

        if resp.get("state"):
            return {
                "status": "success",
                "message": "已提交离线下载任务",
                "info_hash": str(resp.get("info_hash") or "").lower(),
            }

        errcode = resp.get("errcode")
        err_msg = str(resp.get("error_msg") or resp.get("error") or "添加离线任务失败")
        if str(errcode) == "10008" or "已存在" in err_msg:
            return {
                "status": "warning",
                "message": f"离线任务已存在（{err_msg}）",
                "info_hash": str(resp.get("info_hash") or "").lower(),
            }
        if str(errcode) == "911":
            return {
                "status": "error",
                "message": "触发 115 风控验证（errcode 911），请登录 115.com 网页端完成安全验证后再试。",
            }
        return {"status": "error", "message": err_msg}

    async def list_offline_tasks(self, page: int = 1) -> dict[str, Any]:
        safe_page = max(1, int(page or 1))
        space = await self._request_json(
            "GET",
            "https://115.com/",
            params={
                "ct": "offline",
                "ac": "space",
                "_": str(int(time.time() * 1000)),
            },
            referer="https://115.com/",
            timeout=30.0,
        )
        sign = str(space.get("sign") or "")
        time_val = str(space.get("time") or "")
        uid = str(space.get("uid") or extract_uid_from_cookie(self._cookie))

        if not sign or not time_val:
            err = str(space.get("error") or space.get("error_msg") or "无法获取离线下载签名，请检查 Cookie 是否有效。")
            raise Pan115Error(err)

        data = await self._request_json(
            "POST",
            "https://115.com/web/lixian/",
            params={"ct": "lixian", "ac": "task_lists"},
            data={
                "page": str(safe_page),
                "uid": uid,
                "sign": sign,
                "time": time_val,
            },
            referer="https://115.com/",
            timeout=30.0,
        )

        if data.get("state") is False:
            errcode = data.get("errcode") or data.get("errno")
            err_msg = str(data.get("error_msg") or data.get("error") or "获取离线任务列表失败")
            if str(errcode) == "911":
                raise Pan115Error("触发 115 风控验证（911），请先在网页端完成验证后重试。", errno=911)
            raise Pan115Error(err_msg, errno=errcode)

        raw_tasks = data.get("tasks") or []
        tasks: list[dict[str, Any]] = []
        if isinstance(raw_tasks, list):
            for t in raw_tasks:
                if not isinstance(t, dict):
                    continue
                try:
                    size = int(t.get("size") or 0)
                except (TypeError, ValueError):
                    size = 0
                try:
                    percent = float(t.get("percentDone") or 0.0)
                except (TypeError, ValueError):
                    percent = 0.0
                percent = max(0.0, min(100.0, percent))

                raw_status = t.get("status")
                try:
                    status_int = int(raw_status) if raw_status is not None else None
                except (TypeError, ValueError):
                    status_int = None

                if status_int == 2 or (percent >= 100.0 and status_int != -1):
                    norm_status, status_text = "completed", "已完成"
                    percent = 100.0
                elif status_int == 1:
                    norm_status, status_text = "downloading", "下载中"
                elif status_int == 4:
                    norm_status, status_text = "searching", "解析资源中"
                elif status_int == 0:
                    norm_status, status_text = "queued", "等待中"
                elif status_int == -1:
                    norm_status, status_text = "failed", "下载失败"
                else:
                    norm_status, status_text = "unknown", f"状态 {raw_status}"

                try:
                    add_time = int(t.get("add_time") or 0)
                except (TypeError, ValueError):
                    add_time = 0

                tasks.append(
                    {
                        "info_hash": str(t.get("info_hash") or "").lower(),
                        "name": str(t.get("name") or "").strip(),
                        "size": size,
                        "size_text": _format_bytes(size) if size > 0 else "",
                        "percent": round(percent, 1),
                        "raw_status": raw_status,
                        "status": norm_status,
                        "status_text": status_text,
                        "file_id": str(t.get("file_id") or ""),
                        "wp_path_id": str(t.get("wp_path_id") or ""),
                        "add_time": add_time,
                        "url": str(t.get("url") or ""),
                    }
                )

        try:
            page_out = int(data.get("page") or safe_page)
        except (TypeError, ValueError):
            page_out = safe_page
        try:
            page_count = int(data.get("page_count") or 1)
        except (TypeError, ValueError):
            page_count = 1
        try:
            count = int(data.get("count") or len(tasks))
        except (TypeError, ValueError):
            count = len(tasks)

        return {
            "page": page_out,
            "page_count": page_count,
            "count": count,
            "tasks": tasks,
        }
