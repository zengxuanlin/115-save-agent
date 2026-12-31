# 115 Save Agent

一个基于 **FastAPI (Python)** + **Vue 3 + Vite + TypeScript** 的 115 网盘智能转存、离线下载与媒体整理助手。

## 核心特性

- **多类型资源支持**：
  - 115 离线下载：`magnet:` 磁力链接、`ed2k://` 电驴链接、直链文件 / `.torrent` 链接
  - 115 分享转存：`115.com/s/...`、`115cdn.com/s/...`、`anxia.com/s/...`（自动识别 URL `?password=` 或周边文本中的提取码）
  - 杂乱文本与公开网页提取：粘贴聊天记录或公开 URL，后端轻量抓取 HTML 并提取下载链接
- **两阶段入库与智能整理**：
  - **阶段 1（入库默认目录）**：所有离线下载 / 115 分享链接先统一保存到「默认目录」，避免链接信息不全时误判分类或乱建目录
  - **阶段 2（扫描并整理默认目录）**：入库后点击「扫描并整理默认目录」（或直接输入「整理默认目录」），Agent 会扫描真实文件/文件夹（模糊目录自动向内探测样本视频名），调用 TMDB 将未规范命名的影视统一格式化为 `片名(年份){tmdbid-xxxx}`（如：`蜘蛛侠(2002){tmdbid-557}`），再结合 LLM 语义与 TMDB `media_type` 归入 `movie` / `tv` 等分类目录
  - 预览卡片与整理卡片均支持「搜 TMDB」手动切换匹配条目与人工微调，确认后才执行重命名与移动
- **离线下载实时进度**：
  - 离线任务提交后在预览卡片内自动轮询进度条、解析出的真实文件名与状态（`已完成` / `下载中` / `解析资源中` / `等待中` / `下载失败`）
  - 全部完成后高亮「已完成，扫描整理默认目录」快捷按钮；也可随时点击「离线进度」弹窗查看近期离线任务
- **LLM 智能分析 + 规则回退**：
  - 在设置页配置任意 OpenAI 兼容接口（内置 **智谱 AI (GLM)**、DeepSeek、OpenAI、Ollama 一键预设；智谱默认 `https://open.bigmodel.cn/api/paas/v4` 并提供常用模型快捷切换）后启用 Agent 模式
  - 未配置或调用失败时，自动无缝回退到内置正则规则解析
- **网络策略与独立代理**：
  - **115 接口默认直连**（仅在 DNS 解析为 Clash Fake-IP 网段 `198.18.0.0/15` 时自动通过本机系统代理转发，防止建连超时）
  - **TMDB 支持独立代理配置**：在设置页可填写专属 `http://` / `https://` 代理地址（留空则自动跟随系统代理或直连）
- **零本地凭证残留**：
  - 115 Cookie、LLM API Key、TMDB API Key / 代理地址、默认目录与分类映射**仅保存在浏览器 `localStorage`** 中，不写入代码或后端磁盘
  - 每次请求通过 HTTP 请求头（`X-115-Cookie`、`X-LLM-*`、`X-TMDB-*`）临时透传给 FastAPI 转发

## 目录结构

```text
115-save-agent/
├── deploy.sh                  # Docker 一键部署脚本
├── docker-compose.yml         # 前后端容器编排（含 Nginx 反代）
├── backend/
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── app/
│   │   ├── main.py            # FastAPI 入口与 CORS 配置
│   │   ├── schemas.py         # Pydantic 数据模型
│   │   ├── http_utils.py      # 代理探测、Fake-IP 检测与异常格式化
│   │   ├── client_115.py      # 115 Web API 封装（默认直连）
│   │   ├── parser.py          # 链接正则提取与轻量网页抓取
│   │   ├── tmdb_client.py     # TMDB 查询与规范文件夹命名
│   │   ├── llm_agent.py       # 两阶段 Agent 与规则回退
│   │   └── routers/
│   │       ├── pan115.py      # /api/115/* 路由
│   │       └── agent.py       # /api/agent/* 路由
│   ├── tests/                 # pytest 单元测试
│   └── requirements.txt
└── frontend/
    ├── Dockerfile
    ├── .dockerignore
    ├── nginx.conf             # 静态资源托管与 /api/ 反向代理
    ├── public/favicon.svg     # Z 定制网站图标
    ├── src/
    │   ├── components/
    │   │   ├── AgentWorkspace.vue
    │   │   ├── PreviewCard.vue
    │   │   ├── OrganizeCard.vue
    │   │   ├── OfflineTasksModal.vue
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

## Docker 一键部署（推荐）

确保已安装并启动 Docker（支持 `docker compose` v2 或 `docker-compose` v1）：

```bash
# 一键构建并启动前后端（默认端口 8888）
./deploy.sh

# 自定义端口（方式一 / 方式二）
./deploy.sh up --port 9090
APP_PORT=9090 ./deploy.sh
```

启动完成后打开浏览器访问 `http://localhost:8888`（Nginx 自动托管前端静态页面，并将 `/api/` 反向代理到后端容器）。

常用管理命令：

```bash
./deploy.sh status           # 查看容器状态
./deploy.sh logs             # 实时查看全部日志
./deploy.sh logs backend     # 仅查看后端日志
./deploy.sh restart          # 重启前后端容器
./deploy.sh down             # 停止并移除容器
```

也可以直接使用 Compose：

```bash
docker compose up -d --build
```

> **容器内访问宿主机代理 / 本地 Ollama 提示**：  
> `docker-compose.yml` 已配置 `host.docker.internal:host-gateway`。如果你在 Docker 部署下需要填写 **TMDB 代理地址** 或连接宿主机 **Ollama**，请把地址中的 `127.0.0.1` 改为 `host.docker.internal`，例如：
> - TMDB 代理：`http://host.docker.internal:7897`
> - Ollama Base URL：`http://host.docker.internal:11434/v1`

## 本地开发启动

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
cd backend && .venv/bin/python -m pytest -v tests

# 前端类型检查与生产构建
cd frontend && pnpm build
```
