from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class FolderItem(BaseModel):
    cid: str = "0"
    name: str = "根目录"


class BreadcrumbItem(BaseModel):
    cid: str
    name: str


class CategoryMapping(BaseModel):
    name: str
    cid: str
    folder_name: str
    keywords: list[str] = Field(default_factory=list)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AnalyzeRequest(BaseModel):
    message: str
    history: list[ChatTurn] = Field(default_factory=list)
    default_folder: FolderItem = Field(default_factory=lambda: FolderItem(cid="0", name="根目录"))
    categories: list[CategoryMapping] = Field(default_factory=list)


class SaveTaskProposal(BaseModel):
    id: str
    type: Literal["offline", "share"]
    title: str
    url: str
    share_code: str = ""
    receive_code: str = ""
    need_password: bool = False
    file_count: int | None = None
    target_cid: str = "0"
    target_folder_name: str = "根目录"
    create_subfolder: str = ""
    category: str = ""
    reason: str = ""
    tmdb_id: int | None = None
    tmdb_media_type: str = ""


class ToolTrace(BaseModel):
    tool: str
    summary: str


class AnalyzeResponse(BaseModel):
    reply: str
    mode: Literal["llm", "regex"]
    tasks: list[SaveTaskProposal]
    warnings: list[str] = Field(default_factory=list)
    tool_traces: list[ToolTrace] = Field(default_factory=list)


class ExecuteTaskItem(BaseModel):
    id: str
    type: Literal["offline", "share"]
    url: str
    share_code: str = ""
    receive_code: str = ""
    target_cid: str = "0"
    target_folder_name: str = "根目录"
    create_subfolder: str = ""


class ExecuteRequest(BaseModel):
    tasks: list[ExecuteTaskItem]


class ExecuteResultItem(BaseModel):
    id: str
    status: Literal["success", "warning", "error"]
    message: str
    resolved_cid: str = ""
    resolved_folder_name: str = ""
    info_hash: str = ""


class ExecuteResponse(BaseModel):
    results: list[ExecuteResultItem]


class CreateFolderRequest(BaseModel):
    pid: str = "0"
    cname: str


class SharePreviewRequest(BaseModel):
    share_code: str
    receive_code: str = ""


class TmdbSearchRequest(BaseModel):
    query: str
    year: int | None = None
    media_type: Literal["multi", "movie", "tv"] = "multi"


OrganizeAction = Literal["rename_and_move", "wrap_and_move", "move_only", "skip"]


class OrganizePlanRequest(BaseModel):
    default_folder: FolderItem = Field(default_factory=lambda: FolderItem(cid="0", name="根目录"))
    categories: list[CategoryMapping] = Field(default_factory=list)
    instruction: str = ""


class OrganizeProposal(BaseModel):
    id: str
    file_id: str
    is_dir: bool
    original_name: str
    source_parent_cid: str
    sample_files: list[str] = Field(default_factory=list)
    action: OrganizeAction = "move_only"
    new_folder_name: str = ""
    target_cid: str = "0"
    target_folder_name: str = "根目录"
    tmdb_id: int | None = None
    tmdb_media_type: str = ""
    reason: str = ""


class OrganizePlanResponse(BaseModel):
    reply: str
    mode: Literal["llm", "regex"]
    items: list[OrganizeProposal]
    warnings: list[str] = Field(default_factory=list)
    tool_traces: list[ToolTrace] = Field(default_factory=list)


class ExecuteOrganizeItem(BaseModel):
    id: str
    file_id: str
    is_dir: bool
    original_name: str
    source_parent_cid: str
    action: OrganizeAction
    new_folder_name: str = ""
    target_cid: str = "0"
    target_folder_name: str = "根目录"


class ExecuteOrganizeRequest(BaseModel):
    items: list[ExecuteOrganizeItem]


class ExecuteOrganizeResultItem(BaseModel):
    id: str
    status: Literal["success", "warning", "error"]
    message: str
    final_path: str = ""


class ExecuteOrganizeResponse(BaseModel):
    results: list[ExecuteOrganizeResultItem]
