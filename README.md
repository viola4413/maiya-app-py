# Maiya Python + FastAPI 底座（含三级权限与 8 项连通性检测）

这是按照精简架构重构并验证通过的 **Python + FastAPI 单容器 BFF 底座**，内置了**零外部依赖的本地模拟模式**（无需配置 Google Cloud 或飞书账号，下载后 3 分钟即可在自己电脑上跑通体验）。

详细架构说明与改造规范请先阅读：[ARCHITECTURE.md](./ARCHITECTURE.md)。

---

## 目录一览（每个文件是干什么的）

| 文件 / 目录 | 作用说明 |
| --- | --- |
| `app/main.py` | FastAPI 主程序：包含登录、三级权限管理（`/people`、`/teams`）、8 项体检（`/checks`）与健康检查（`/healthz`） |
| `app/rbac.py` | 三级角色权限模块（`admin` / `editor_leader` / `editor`），内置可复用的项目级防越权函数 `can_access_project()` |
| `app/google_cloud.py` | 云端连接器：Firestore 读写、支持按组隔离目录的 Shared Drive 客户端、Google OAuth 2.0 登录 |
| `app/feishu.py` | 飞书开放平台直连客户端（读取 `docx`/`wiki`、每批 100 段幂等写回、权限检查，不需要飞书 MCP） |
| `app/agent.py` | Gemini Enterprise `:streamAssist` 客户端（透传用户 Token、清洗前导空白、校验无状态 `session`） |
| `app/checks.py` | 8 项底座连通性检测 + 120 秒后台 CPU 保活心跳测试 |
| `app/local_fakes.py` | 本地模拟替身（内存数据库、本地模拟目录、模拟飞书文档与模拟 Agent，供本地免配置体验） |
| `app/pages.py` | 服务端 HTML 页面模板（复用原版纸张风格） |
| `tests/test_plumbing_rbac.py` | 8 项自动化单元测试（验证权限隔离、加密、8 项体检与云端客户端契约） |
| `Dockerfile` | Cloud Run 容器打包文件 |
| `ARCHITECTURE.md` | 完整架构图、平台限制与对接红线说明 |

---

## 第一步：在你的本地电脑上跑起来（零配置体验）

> **前置条件**：电脑已安装 **Git** 和 **Python 3.11 及以上版本**（终端输入 `python3 --version` 可查看）。

### 1.1 下载代码到本地
```bash
git clone https://github.com/viola4413/maiya-app-py.git
cd maiya-app-py
```
* **这一步在干什么**：把 GitHub 上的项目代码下载到你的电脑，并进入项目文件夹。

### 1.2 创建并激活独立的 Python 虚拟环境
```bash
python3 -m venv .venv
```
* **这一步在干什么**：在项目里新建一个独立的 Python 沙盒环境（`.venv` 文件夹），避免安装的依赖包和你电脑里其他 Python 项目打架。

接下来激活这个虚拟环境（**根据你的电脑系统二选一**）：
* **macOS / Linux 执行**：
  ```bash
  source .venv/bin/activate
  ```
* **Windows（PowerShell）执行**：
  ```powershell
  .venv\Scripts\Activate.ps1
  ```
* **这一步在干什么**：把当前终端切换到刚建好的独立环境里（成功后，命令行最前面通常会出现 `(.venv)` 字样）。

### 1.3 安装项目依赖包
```bash
pip install -r requirements.txt
```
* **这一步在干什么**：自动下载并安装运行这个项目所需的 6 个核心库（FastAPI 网页框架、Uvicorn 服务器、HTTPX 网络客户端、加密库与测试框架），大约需要 10~30 秒。

### 1.4 运行自动化测试（验证环境与代码完全正常）
* **macOS / Linux 执行**：
  ```bash
  PYTHONPATH=. pytest -v
  ```
* **Windows（PowerShell）执行**：
  ```powershell
  $env:PYTHONPATH="."; pytest -v
  ```
* **这一步在干什么**：自动跑一遍内置的 8 个单元测试（检验加解密、三级权限越权拦截、8 项体检、模拟飞书与 GE 客户端）。看到 **`8 passed`** 说明你本地环境 100% 正常！

### 1.5 启动本地模拟服务
* **macOS / Linux 执行**：
  ```bash
  MAIYA_MODE=local BASE_URL=http://localhost:8080 uvicorn app.main:create_default_app --factory --host 127.0.0.1 --port 8080
  ```
* **Windows（PowerShell）执行**：
  ```powershell
  $env:MAIYA_MODE="local"; $env:BASE_URL="http://localhost:8080"; uvicorn app.main:create_default_app --factory --host 127.0.0.1 --port 8080
  ```
* **这一步在干什么**：
  * `MAIYA_MODE=local`：开启“本地模拟模式”，用内置的模拟数据替代真实 Google Cloud 和飞书，免去复杂的账号配置。
  * `uvicorn ... --port 8080`：在本机 `8080` 端口把 Web 服务跑起来。看到 `Uvicorn running on http://127.0.0.1:8080` 即启动成功（按 `Ctrl + C` 可随时停止）。

### 1.6 打开浏览器体验效果
在浏览器中访问：**http://localhost:8080**

系统已预置 **4 个模拟角色账号**，你可以点击切换体验：
1. **体验组长权限隔离**：点击 `leader-a@example.com`（**Editor Leader · 北美一组**）登录 → 点击 **My Team Members**，你会看到组长**只能只读查看“北美一组”的 2 名成员**，看不到“欧美二组”，且无法访问管理操作或系统体检页。
2. **体验普通编辑隔离**：点右上角 **Sign out**，改用 `editor-a@example.com`（**Editor**）登录 → 会看到权限边界提示，直接访问 `/people` 或 `/checks` 会被拦截返回 `403`。
3. **体验管理员管人、建组与 8 项绿灯检查**：点 **Sign out**，改用 `admin@example.com`（**Admin**）登录：
   * 点击 **People & Teams**：可新建小组（自动对应 Shared Drive 的 `Group_<team_id>/` 目录）、新增成员、调整三级角色与所属组。
   * 点击 **Plumbing checks**：在飞书测试文档输入框粘贴 **`https://local.feishu.cn/docx/testdoc`**，点击 **Run checks**，即可看到全部 **8 项绿灯（`All 8 checks passed.`）**，下方还可点击 **Start the background test** 体验后台任务保活测试。

---

## 第二步：结合你现有的前端页面进行改造（AI 编程工具对接指南）

当你本地跑通并确认底座效果后，可以把**你现有写好的前端页面代码**合并进来，只需打开你的 AI 编程工具（Cursor / Antigravity / Claude Code 等），把下面这段提示词直接发给它即可：

```markdown
你现在需要把我现有的前端界面整合进已验证通过的 Python + FastAPI 底座 `maiya-app-py/` 中。
请先完整阅读 `ARCHITECTURE.md`、`README.md` 以及 `app/` 目录下的代码，再提出改造计划。

### 必须严格遵守的架构约束（不可破坏）
1. **单容器 Python + FastAPI 架构**：
   - 线上只运行 1 个 Python + FastAPI 进程（Cloud Run），不要拆成 Node.js + Python 两个线上服务。
   - 如果我的前端是 React / Vue / Vite 工程：仅在 Dockerfile 多阶段构建阶段用 Node 编译出静态产物（`dist/`），最终由 FastAPI 托管静态资源。
   - 如果我的前端是纯 HTML / CSS / JS：直接放进 `static/` 目录由 FastAPI 托管，数据交互通过 FastAPI JSON / SSE 接口完成。
2. **强制接入三级 RBAC 权限守卫（`app/rbac.py`）**：
   - 角色固定为 `admin`（全部权限）、`editor_leader`（仅本组 `team_id`）、`editor`（仅 `owner_email` 或 `assigned_editors` 包含自己）。
   - 所有新增的剧本、审校、发布、导出接口，必须校验 `viewer_of(req)` 并调用 `can_access_project(viewer, project)`，无权一律返回 403。
   - 新建项目粘贴飞书链接时，必须按 `feishu_doc_id` 在 Firestore 查重，防止越权重复立项。
3. **飞书直连读写 & 零容器本地状态**：
   - 飞书读取与写回统一复用 `app/feishu.py`（飞书自建应用 API），不要引入飞书 MCP 写入（会被 GE 人工确认门禁阻断）。
   - 调用 3 个 Gemini Enterprise Agent 统一复用 `app/agent.py`（透传当前登录用户的 Google OAuth Token），多轮审校对话的 `session` 必须存入 Firestore，禁止写容器本地目录 `DATA_DIR`。
   - 归档文件统一通过 `app/google_cloud.py` 的 `DriveFiles` 写入按组隔离目录（`Group_<team_id>/`）。
4. **保留原有底座能力与测试**：
   - 保留 `/auth/*`、`/people`、`/teams`、`/checks`、`/healthz` 及 `MAIYA_MODE=local` 本地模拟模式。

### 执行步骤
1. 先分析我现有的前端代码目录结构，列出需要新增的 FastAPI 接口清单和对接方案，等我确认后再改代码。
2. 改造完成后，补充对应的 `pytest` 测试（重点验证跨组/跨人 403 越权拦截），确保 `PYTHONPATH=. pytest -v` 全部通过，并能在本地 `MAIYA_MODE=local` 下直接用浏览器完整体验。
```

---

## 第三步：部署到 Google Cloud Run（接入真实服务时参考）

对接完前端并准备上线到 GCP Cloud Run 时，去掉 `MAIYA_MODE=local`，通过环境变量与 Secret Manager 注入真实的云端配置即可部署（参数名与原版 `SETUP.md` 100% 兼容）：

```bash
gcloud run deploy maiya --source . --region asia-east1 \
  --service-account maiya-app@<你的GCP项目ID>.iam.gserviceaccount.com \
  --allow-unauthenticated --no-cpu-throttling --min-instances 1 --max-instances 1 --timeout 3600 \
  --set-env-vars BASE_URL=https://<CloudRun地址>,ADMIN_EMAIL=<管理员邮箱>,GE_PROJECT=<GCP项目ID>,GE_LOCATION=global,GE_APP=<GE应用ID>,GE_READER_AGENT=<ReaderID>,GE_LOCALIZER_AGENT=<LocalizerID>,GE_EDITING_AGENT=<EditorID>,DRIVE_FOLDER_ID=<共享云盘文件夹ID>,FEISHU_APP_ID=<飞书AppID>,GOOGLE_CLIENT_ID=<OAuthClientID> \
  --set-secrets SESSION_SECRET=maiya-session-secret:latest,GOOGLE_CLIENT_SECRET=maiya-google-client-secret:latest,FEISHU_APP_SECRET=maiya-feishu-app-secret:latest
```
* **关键参数含义**：
  * `--no-cpu-throttling --min-instances 1 --max-instances 1`：保持单个常驻实例且 CPU 始终分配，确保后台长达数分钟的剧本阅读/分批任务不会在网页关闭后被冻结。
  * `--timeout 3600`：将最长超时设为 1 小时，适应长剧本推理。
  * `--set-secrets`：3 个敏感密钥统一从 GCP Secret Manager 安全注入，不写死在代码或明文环境变量中。
