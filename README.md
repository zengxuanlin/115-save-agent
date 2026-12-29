# 115 Save Agent

一个基于 **FastAPI (Python)** + **Vue 3 + Vite + TypeScript** 的 115 网盘智能转存 / 离线下载助手。

## 核心特性

- **多类型资源支持**：
  - 115 离线下载：`magnet:` 磁力链接、`ed2k://` 电驴链接、直链文件 / `.torrent` 链接
  - 115 分享转存：`115.com/s/...`、`115cdn.com/s/...`、`anxia.com/s/...`（自动识别 URL `?password=` 或周边文本中的提取码）
  - 杂乱文本与公开网页提取：粘贴聊天记录或公开 URL，后端轻量抓取 HTML 并提取下载链接
- **LLM 智能分析 + 规则回退**：
  - 在设置页配置任意 OpenAI 兼容接口（DeepSeek、OpenAI、Ollama 等）后启用 Agent 模式
  - 未配置或调用失败时，自动无缝回退到内置正则规则解析
- **默认先预览再确认**：
  - Agent 输出交互式确认卡片，支持勾选项目、修改提取码、切换目标目录（含浏览 115 目录与新建文件夹）、可选指定新建子目录，点击「确认保存到 115」后再真正调用接口
- **两阶段入库与智能整理（推荐流程）**：
  - **阶段 1（入库默认目录）**：所有离线下载 / 115 分享链接先统一保存到「默认目录」，避免链接标题信息不全时误判分类或乱建目录
  - **阶段 2（扫描并整理默认目录）**：入库后点击「扫描并整理默认目录」（或直接输入“整理默认目录”），Agent 会扫描真实文件/文件夹（模糊目录自动向内探测样本视频名），调用 TMDB 将未规范命名的影视统一格式化为 `片名(年份){tmdbid-xxxx}`（如：`蜘蛛侠(2002){tmdbid-557}`），再结合 LLM 语义与 TMDB `media_type` 归入 `movie` / `tv` 等分类目录
  - 预览卡片与整理卡片均支持「搜 TMDB」手动切换匹配条目与人工微调，确认后才执行重命名与移动
- **零本地凭证残留**：
  - 115 Cookie、LLM API Key、TMDB API Key、默认目录与分类映射**仅保存在浏览器 `localStorage`** 中，不写入代码或后端磁盘
  - 每次请求通过 HTTP 请求头（`X-115-Cookie`、`X-LLM-*`、`X-TMDB-*`）临时透传给 FastAPI 转发

## 目录结构

```text
115-save-agent/
├── backend/
│   ├── app/
│   │   ├── main.py            # FastAPI 入口与 CORS 配置
│   │   ├── schemas.py         # Pydantic 数据模型
│   │   ├── client_115.py      # 115 Web API 无状态 httpx 封装
│   │   ├── parser.py          # 链接正则提取与轻量网页抓取
│   │   ├── tmdb_client.py     # TMDB 查询与规范文件夹命名
│   │   ├── llm_agent.py       # OpenAI 兼容 Agent 与规则回退
│   │   └── routers/
│   │       ├── pan115.py      # /api/115/* 路由
│   │       └── agent.py       # /api/agent/* 路由
│   ├── tests/                 # pytest 单元测试
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── components/
    │   │   ├── AgentWorkspace.vue
    │   │   ├── PreviewCard.vue
    │   │   ├── FolderPickerModal.vue
    │   │   └── SettingsView.vue
    │   ├── composables/useSettings.ts
    │   ├── services/api.ts
    │   ├── types/index.ts
    │   ├── App.vue
    │   └── style.css
    ├── package.json
    └── vite.config.ts
```

## 快速启动

### 1. 启动后端（FastAPI）

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. 启动前端（Vue 3 + Vite）

新开一个终端窗口：

```bash
cd frontend
pnpm install
pnpm dev
```

打开浏览器访问 `http://localhost:5173`。

## 如何获取 115 Cookie

1. 在浏览器登录 `https://115.com`。
2. 按 `F12` 打开开发者工具，切换到 **Network（网络）**。
3. 刷新页面，点击任意一条 `115.com` 或 `webapi.115.com` 请求。
4. 复制 Request Headers 中的完整 `Cookie` 值（包含 `UID`、`CID`、`SEID` 等字段），粘贴到前端 **设置 → 115 网盘 Cookie** 并点击「验证登录状态」。

## 运行测试与构建

```bash
# 后端单元测试
backend/.venv/bin/pytest -v

# 前端类型检查与生产构建
cd frontend && pnpm build
```
