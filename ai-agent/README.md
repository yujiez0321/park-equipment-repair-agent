# 园区设备报修 AI Agent (`ai-agent/`)

面向《园区设备报修与维修工单管理系统 v2.0》新增的轻量级 AI Agent 服务（Python + FastAPI + 可交互 Web 对话页），直接对接 Java 21 / Spring Boot 8080 真实业务接口。

## 核心工程亮点

1. **双模式运行（Zero-Key Demo + OpenAI 兼容）**
   - 默认 `LLM_MODE=mock`：内置规则引擎 + 状态机 + 真实 8080 工具链，无需任何 API Key 即可完整演示全部能力。
   - 标准 `LLM_MODE=openai`：支持任意 OpenAI 兼容接口（OpenAI / DeepSeek / 通义千问等），通过 `.env` 配置 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL` 即可无缝切换大模型多轮 Function Calling。

2. **RAG 园区设备故障知识库检索（先自助排查，后决定建单）**
   - 内置 [`park_fault_kb.md`](app/knowledge/park_fault_kb.md) 知识库，[`rag.py`](app/rag.py) 采用中英混合分词（中文单字/二元词组 + 设备编号精确加权）与 BM25 打分检索。
   - 用户首次描述故障时优先返回分步自助排查建议与安全规范，仅在确认排查无效或紧急故障时才进入工单草稿生成流程，避免无效工单涌入维修队列。

3. **Function Calling 封装真实 8080 接口（RBAC 权限适配 + 3 个核心工具）**
   - 依据 `server/src` 源码中的真实 RBAC 边界（`Directory.java` 仅 `SUPERVISOR` 可见停用设备、`Materials.java` 仅 `SUPERVISOR`/`TECH` 可查物料、`Orders.java` 仅 `REPORTER` 可建单），[`backend_client.py`](app/backend_client.py) 维护多角色 Bearer 会话池：
     - `query_equipment_status`：调用 `GET /api/equipment` 核验台账，若 `enabled=false`（如 `EQ-003 旧会议室空调`）立即触发自动拦截，防止无效建单；
     - `query_material_inventory`：调用 `GET /api/materials` 返回实时余量、单位、存放位置与低库存预警（`quantity <= minimumQuantity`）；
     - `create_repair_order_draft`：生成结构化工单草稿并关联排查建议与参考备件。

4. **Human-in-the-Loop 人工确认写库 + 透传幂等请求号防重**
   - 对话阶段只生成状态为 `PENDING_CONFIRMATION` 的工单草稿并预分配 UUID `requestId`，绝不擅自写库。
   - 只有用户点击 Web 确认卡片（调用 `POST /api/agent/drafts/{draft_id}/confirm`）后，才以 `REPORTER` 身份透传该 `requestId` 调用 8080 `POST /api/orders`。
   - 重复确认或网络重试时，Agent 层与 8080 端 `order_request` 幂等表双重防重，始终返回同一张工单 `orderNo`（如 `WO-...`）。

## 架构概览

```text
Web 对话页 (static/index.html)
        │  POST /api/agent/chat
        ▼
FastAPI Agent (app/main.py)
  ├── RAG 检索引擎 (app/rag.py -> park_fault_kb.md)
  ├── 双模式编排器 (app/agent.py: mock / openai)
  ├── Function Calling 工具箱 (app/tools.py)
  │     ├── query_equipment_status    ──▶ GET  /api/equipment (8080)
  │     ├── query_material_inventory  ──▶ GET  /api/materials (8080)
  │     └── create_repair_order_draft ──▶ DraftStore (HITL 待确认)
  └── POST /api/agent/drafts/{id}/confirm
        └── 透传 UUID requestId ──────▶ POST /api/orders (8080)
```

## 快速启动

### 1. 环境准备

- Python 3.10+（推荐 3.12）
- Java 21+（用于运行上层目录的 `release/repair-server.jar`）

```powershell
cd ai-agent
pip install -r requirements.txt
copy .env.example .env   # 可选：默认即可使用 mock 模式
```

### 2. 一键启动（自动拉起 8080 后端 + 8090 AI Agent）

```powershell
.\ai-agent\start-agent.ps1
```

如果 8080 Java 服务已经在运行，可跳过自动启动：

```powershell
.\ai-agent\start-agent.ps1 -SkipBackend
```

启动后访问（三端主页均内置 AI 助手与跨端互跳入口，免微信开发者工具即可完整演示）：
- AI Agent 对话页：<http://127.0.0.1:8090/>
- 网页版用户/维修端 H5（替代小程序端）：<http://127.0.0.1:8090/mobile>
- 园区报修主管后台：<http://127.0.0.1:8080/admin/>

## 自动化测试与联调验证

```powershell
# 离线单元测试与回归评测（无需启动 8080，内置高保真 8080 MockTransport 与 OpenAI Stub）
python -m pytest ai-agent/tests/test_agent.py -v

# 启动 8080 Java 后端后运行全套评测（含真实 8080 端到端联调）
python -m pytest ai-agent/tests -v
```

## 目录说明

- `app/config.py`：Pydantic Settings 环境变量配置
- `app/rag.py` & `app/knowledge/park_fault_kb.md`：轻量 RAG 检索与园区故障知识库
- `app/backend_client.py`：对接 8080 真实 Java API 的多角色 Bearer 客户端
- `app/tools.py`：3 个 Function Calling 工具封装与停用拦截/低库存预警逻辑
- `app/draft_store.py`：Human-in-the-Loop 草稿状态与幂等重放存储
- `app/agent.py`：Mock 规则引擎与 OpenAI 兼容 Function Calling 编排
- `app/main.py` & `static/index.html`：FastAPI 接口与粉蓝渐变可交互 Web 界面
- `tests/`：离线评测回归用例与真实 8080 端到端集成测试
