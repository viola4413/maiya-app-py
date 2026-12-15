# Maiya 精简架构说明与改造规范（Python + FastAPI 单容器 BFF）

本文档说明 `maiya-app-py` 底座的核心架构设计、Google Cloud / Gemini Enterprise / 飞书 / Shared Drive 的平台约束，以及后续接入前端业务页面时必须遵守的工程红线。

---

## 一、 总体架构（单容器 BFF + 三层解耦）

系统采用 **Python + FastAPI 单容器 BFF（Backend-for-Frontend）架构**：前端页面与中间编排后端打包部署在同一个 Google Cloud Run 服务中。
* **Cloud Run 代码（手和脚）**：负责页面交互、Google 登录、三级 RBAC 权限拦截、飞书文档读写、Firestore 状态存取、Shared Drive 归档与 8 步流程调度。
* **Gemini Enterprise 里的 3 个 Agent（大脑）**：托管 `Reader`、`Localizer`、`Editor` 的翻译规范文件与知识库。**业务方在 GE 控制台原地修改翻译规则后，无需改代码、无需重新部署 Cloud Run 即可生效。**

```mermaid
flowchart TB
    subgraph Users["企业用户 (Google Workspace + GE License)"]
        Admin["Admin (最高权限: 管人/分组/全量剧本)"]
        Leader["Editor Leader (查看与管理本组剧本)"]
        Editor["Editor (仅查看与操作自己的剧本)"]
    end

    subgraph CloudRun["Google Cloud Run 单容器服务 (Python + FastAPI)"]
        FE["前端页面 (托管静态资源 / 客户前端构建产物)"]
        RBAC["认证与三级 RBAC 中间件 (Google OAuth + Firestore 权限守卫)"]
        Orch["业务编排层 (飞书直连读写 / 幂等校验 / GE Session 管理)"]
        FE <--> RBAC
        RBAC --> Orch
    end

    subgraph GE["Gemini Enterprise (Discovery Engine streamAssist)"]
        Reader["Reader Agent (全剧拆解与分批)"]
        Localizer["Localizer Agent (分批初翻与术语补全)"]
        EditorAgent["Editor Agent (审校台多轮对话，复用 GE Session)"]
    end

    subgraph Feishu["飞书云文档 (企业自建应用 API 直连)"]
        FeishuAPI["飞书开放平台 API (docx 读写 / wiki 读取)"]
        FeishuDir["飞书项目共享文件夹 / Wiki 知识库"]
        FeishuAPI --> FeishuDir
    end

    subgraph Storage["双层持久化与密钥层 (无容器本地文件状态)"]
        FS["Firestore Native (teams / people / projects / records / alerts / events)"]
        Drive["Google Shared Drive (Maiya Records: 按组与剧本分层归档)"]
        SM["Secret Manager (3 个密钥托管)"]
    end

    Admin --> FE
    Leader --> FE
    Editor --> FE

    Orch -->|"携带当前登录用户 OAuth Token"| Reader
    Orch -->|"携带当前登录用户 OAuth Token"| Localizer
    Orch -->|"携带当前登录用户 OAuth Token + Session"| EditorAgent
    Orch <-->|"BFF 权限校验通过后，应用级 tenant_access_token 读写"| FeishuAPI
    Orch <-->|"服务账号 maiya-app"| FS
    Orch <-->|"服务账号 maiya-app (唯一写入者)"| Drive
    SM -.->|"启动挂载"| CloudRun
```

---

## 二、 核心设计决策与平台约束

### 1. 为什么用 Python + FastAPI 单容器托管客户前端？
* 浏览器运行的是纯 HTML / CSS / JS，线上不需要同时维护 Node.js 和 Python 两套后端。
* 若前端为 React / Vue / Vite 工程：仅在 Docker 多阶段构建时用 Node 编译出静态文件（`dist/`），最终 Cloud Run 容器里只运行 **1 个 Python + FastAPI 进程**。
* 若前端为纯 HTML / CSS / JS：直接放进 `static/` 目录由 FastAPI 托管，所有数据通过 FastAPI JSON / SSE 接口交互。

### 2. 为什么飞书读写由 BFF 直连飞书开放平台 API（不走 GE 飞书 MCP）？
* **GE 平台限制**：外部应用通过 `streamAssist` API 调用 GE Agent 时，若 Agent 调用写入类 MCP 工具（`readonly: false`），GE 会强制触发人工确认门禁（`human confirmation is required`）且无公开远程确认 API，导致独立前端卡死。
* **直连优势**：由 `app/feishu.py` 直接调用飞书开放平台 `docx` / `wiki` 接口，彻底绕开写入门禁，支持原文防冲突检测、每批 100 段幂等 `client_token` 写回与回读校验，且 100% 符合 GE 规则。
* **防越权双防线**：
  1. 已有项目（`/board/:jobId`）：先由 `app/rbac.py` 校验三级权限，无权直接返回 403，不触发飞书 API。
  2. 新建项目：按 `feishu_doc_id` 在 Firestore 查重，禁止他人借用应用权限重复立项偷看已归属文档；同时建议将待翻译剧本统一放进飞书项目共享文件夹或 Wiki 知识库，批量给 `Maiya` 应用授可编辑权限。

### 3. 三级角色权限管理（RBAC）与存储分工
* **GE 权限**：仅复用于 AI 准入层（Google Workspace 登录 + GE License + Agent 共享）。
* **Firestore（结构化权限与状态中枢）**：
  * `teams`：小组定义（`id`、`name`）。
  * `people`：人员表（`email`、`role`: `admin` / `editor_leader` / `editor`、`team_id`、`active`、AES-256-GCM 加密的 `refresh` Token）。
  * `projects`：剧本项目主表（`team_id`、`owner_email`、`assigned_editors`、`feishu_doc_id`、`editor_session_id`）。
  * `records` / `alerts` / `events` / `checks`：批次统计、漏译告警、步骤日志与诊断记录。
* **Google Shared Drive（大文件归档仓库）**：
  * 根共享云端硬盘 `Maiya Records` **只放服务账号 `maiya-app`（Content manager）和 `Admin`**，切勿把普通编辑加入根目录（Shared Drive 权限向下继承不可排除）。
  * 按组和剧本建子目录：`Maiya Records/Group_<team_id>/<剧名 · jobId>/`，人类最多只给只读（Viewer），仅服务账号写入。

### 4. 防止修改 GE 规则导致解析报错
* 在 GE 控制台更新规则时**原地编辑保存**，不要删除重建 Agent（保持 `agentId` 不变）。
* 在 `Reader` 与 `Localizer` 的指令中把 **【系统固定输出格式区】** 与 **【业务翻译规则区】** 分开，业务迭代只改规则区。
* 彻底移除容器本地 `DATA_DIR`，所有多轮审校对话的 GE `session` ID 均存 Firestore。
