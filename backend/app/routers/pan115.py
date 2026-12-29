from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from ..client_115 import Pan115Client, Pan115Error
from ..schemas import (
    CreateFolderRequest,
    ExecuteOrganizeRequest,
    ExecuteOrganizeResponse,
    ExecuteOrganizeResultItem,
    ExecuteRequest,
    ExecuteResponse,
    ExecuteResultItem,
    SharePreviewRequest,
)

router = APIRouter(prefix="/api/115", tags=["115"])


def require_115_cookie(x_115_cookie: str | None = Header(default=None, alias="X-115-Cookie")) -> str:
    if not x_115_cookie or not x_115_cookie.strip():
        raise HTTPException(
            status_code=400,
            detail="缺少 115 Cookie（请求头 X-115-Cookie），请先在设置页填写并保存 Cookie。",
        )
    return x_115_cookie


@router.post("/verify")
async def verify_cookie(cookie: str = Depends(require_115_cookie)) -> dict:
    try:
        return await Pan115Client(cookie).verify_cookie()
    except Pan115Error as exc:
        raise HTTPException(status_code=401, detail=exc.message) from exc


@router.get("/folders")
async def list_folders(
    cid: str = Query(default="0"),
    cookie: str = Depends(require_115_cookie),
) -> dict:
    try:
        return await Pan115Client(cookie).list_folders(cid)
    except Pan115Error as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.post("/folders/create")
async def create_folder(
    body: CreateFolderRequest,
    cookie: str = Depends(require_115_cookie),
) -> dict:
    try:
        return await Pan115Client(cookie).create_folder(body.pid, body.cname)
    except Pan115Error as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.post("/share/preview")
async def preview_share(
    body: SharePreviewRequest,
    cookie: str = Depends(require_115_cookie),
) -> dict:
    try:
        return await Pan115Client(cookie).get_share_info(body.share_code, body.receive_code)
    except Pan115Error as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.get("/offline/tasks")
async def list_offline_tasks(
    page: int = Query(default=1, ge=1),
    cookie: str = Depends(require_115_cookie),
) -> dict:
    try:
        return await Pan115Client(cookie).list_offline_tasks(page=page)
    except Pan115Error as exc:
        raise HTTPException(status_code=400, detail=exc.message) from exc


@router.post("/execute", response_model=ExecuteResponse)
async def execute_tasks(
    body: ExecuteRequest,
    cookie: str = Depends(require_115_cookie),
) -> ExecuteResponse:
    client = Pan115Client(cookie)
    results: list[ExecuteResultItem] = []

    for idx, task in enumerate(body.tasks):
        if idx > 0:
            await asyncio.sleep(0.25)

        resolved_cid = task.target_cid or "0"
        resolved_folder_name = task.target_folder_name or "根目录"

        try:
            subfolder = task.create_subfolder.strip()
            if subfolder:
                created = await client.create_folder(resolved_cid, subfolder)
                if created.get("cid"):
                    resolved_cid = str(created["cid"])
                    resolved_folder_name = f"{resolved_folder_name}/{created['name']}"

            if task.type == "share":
                res = await client.receive_share(task.share_code, task.receive_code, resolved_cid)
            else:
                res = await client.add_offline_task(task.url, resolved_cid)

            results.append(
                ExecuteResultItem(
                    id=task.id,
                    status=res["status"],
                    message=res["message"],
                    resolved_cid=resolved_cid,
                    resolved_folder_name=resolved_folder_name,
                    info_hash=str(res.get("info_hash") or ""),
                )
            )
        except Pan115Error as exc:
            results.append(
                ExecuteResultItem(
                    id=task.id,
                    status="error",
                    message=exc.message,
                    resolved_cid=resolved_cid,
                    resolved_folder_name=resolved_folder_name,
                )
            )
        except Exception as exc:
            detail = str(exc).strip()
            msg = f"执行异常（{type(exc).__name__}）：{detail}" if detail else f"执行异常（{type(exc).__name__}）"
            results.append(
                ExecuteResultItem(
                    id=task.id,
                    status="error",
                    message=msg,
                    resolved_cid=resolved_cid,
                    resolved_folder_name=resolved_folder_name,
                )
            )

    return ExecuteResponse(results=results)


@router.post("/organize/execute", response_model=ExecuteOrganizeResponse)
async def execute_organize(
    body: ExecuteOrganizeRequest,
    cookie: str = Depends(require_115_cookie),
) -> ExecuteOrganizeResponse:
    client = Pan115Client(cookie)
    results: list[ExecuteOrganizeResultItem] = []

    for idx, item in enumerate(body.items):
        if idx > 0:
            await asyncio.sleep(0.25)

        if item.action == "skip":
            results.append(
                ExecuteOrganizeResultItem(id=item.id, status="warning", message="已跳过")
            )
            continue

        try:
            target_cid = str(item.target_cid or "0")
            source_cid = str(item.source_parent_cid or "0")
            target_label = item.target_folder_name or "根目录"
            new_name = item.new_folder_name.strip()

            if item.action == "rename_and_move":
                effective_name = item.original_name
                if new_name and new_name != item.original_name:
                    ren = await client.rename_item(item.file_id, new_name)
                    if ren["status"] == "error":
                        results.append(
                            ExecuteOrganizeResultItem(
                                id=item.id, status="error", message=ren["message"]
                            )
                        )
                        continue
                    if ren["status"] == "success":
                        effective_name = new_name

                if target_cid != source_cid:
                    mv = await client.move_items([item.file_id], target_cid)
                    if mv["status"] == "error":
                        results.append(
                            ExecuteOrganizeResultItem(
                                id=item.id, status="error", message=mv["message"]
                            )
                        )
                        continue

                results.append(
                    ExecuteOrganizeResultItem(
                        id=item.id,
                        status="success",
                        message="已重命名并移动" if effective_name != item.original_name else "已移动到目标目录",
                        final_path=f"{target_label}/{effective_name}",
                    )
                )

            elif item.action == "move_only":
                if target_cid != source_cid:
                    mv = await client.move_items([item.file_id], target_cid)
                    if mv["status"] == "error":
                        results.append(
                            ExecuteOrganizeResultItem(
                                id=item.id, status="error", message=mv["message"]
                            )
                        )
                        continue
                results.append(
                    ExecuteOrganizeResultItem(
                        id=item.id,
                        status="success",
                        message="已移动到目标目录",
                        final_path=f"{target_label}/{item.original_name}",
                    )
                )

            elif item.action == "wrap_and_move":
                folder_name = new_name or Path(item.original_name).stem.strip() or item.original_name
                created = await client.create_folder(target_cid, folder_name)
                dest_cid = str(created.get("cid") or "")
                if not dest_cid:
                    results.append(
                        ExecuteOrganizeResultItem(
                            id=item.id, status="error", message="未能获取新建目录 CID"
                        )
                    )
                    continue
                mv = await client.move_items([item.file_id], dest_cid)
                if mv["status"] == "error":
                    results.append(
                        ExecuteOrganizeResultItem(
                            id=item.id, status="error", message=mv["message"]
                        )
                    )
                    continue
                results.append(
                    ExecuteOrganizeResultItem(
                        id=item.id,
                        status="success",
                        message="已建目录并移入",
                        final_path=f"{target_label}/{created['name']}/{item.original_name}",
                    )
                )
        except Pan115Error as exc:
            results.append(
                ExecuteOrganizeResultItem(id=item.id, status="error", message=exc.message)
            )
        except Exception as exc:
            detail = str(exc).strip()
            msg = f"整理异常（{type(exc).__name__}）：{detail}" if detail else f"整理异常（{type(exc).__name__}）"
            results.append(
                ExecuteOrganizeResultItem(id=item.id, status="error", message=msg)
            )

    return ExecuteOrganizeResponse(results=results)
