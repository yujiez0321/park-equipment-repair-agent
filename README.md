# 园区设备报修与维修工单管理系统（含 AI Agent）

全栈园区设备报修与维修工单管理系统（v2.0），包含 **Java 21 + Spring Boot 后端**、**Vue 3 主管后台**、**原生微信小程序** 以及 **Python + FastAPI 智能报修 AI Agent（`ai-agent/`）**。

## 核心特性与 AI Agent 亮点

- **智能报修 AI Agent（[`ai-agent/`](ai-agent/README.md)）**：
  - **RAG 故障自助排查**：内置园区设备故障知识库，采用中英混合分词 + BM25 检索，优先给出分步排查与安全建议，避免无效建单。
  - **Function Calling 对接真实业务 API**：遵循后端 RBAC 权限边界，实时校验设备启用状态（停用设备自动拦截）、查询备件库余量与低库存预警。
  - **Human-in-the-Loop 人工确认 + 幂等防重**：对话阶段仅生成待确认工单草稿，用户点击确认卡片后透传 UUID `requestId` 写入后端，重复确认/网络重试不产生重复工单。
  - **双模式运行**：支持零 API Key 的 `mock` 演示模式与标准 OpenAI 兼容大模型接入（OpenAI / DeepSeek / 通义千问等）。
- **完整工单与物料闭环**：报修人带图提交 → 主管派单/改派 → 维修员接单反馈与备件查询 → 报修人验收结单或退回返工，全程状态时间线可追溯。

## 界面预览

| 主管后台 · 工单管理 | 主管后台 · 派单详情 |
| :---: | :---: |
| ![主管工单管理](验收截图/主管网页-工单管理.png) | ![主管派单](验收截图/主管网页-派单.png) |

| 小程序 · 带图报修表单 | 小程序 · 结单时间线 |
| :---: | :---: |
| ![带图报修表单](验收截图/小程序-带图报修表单.png) | ![结单时间线](验收截图/小程序-结单时间线.png) |

## 本次更新说明（v2.0）

- **微信小程序页面重构**：重做角色登录、报修首页/维修员任务首页、新建报修表单（步骤引导 + 吸底提交栏）、工单详情与维修反馈（4 步进度条 + 卡片式时间线 + 吸底主操作栏）以及物料库存查询页（余量与低库存预警指标卡）。
- **主管网页统一视觉规范**：工作台、工单管理与右侧详情抽屉、物料库存与出入库流水抽屉同步升级为粉蓝渐变主题，新增 KPI 概览条与状态筛选胶囊。
- **本地联调友好配置**：`miniprogram/project.config.json` 默认关闭域名校验（`urlCheck: false`），解压导入微信开发者工具后即可直接联调本机 `http://127.0.0.1:8080`。

## 在 Windows 上演示

1. 解压项目，确保有 Java 21。在 PowerShell 进入项目根目录，运行 `.\start-local.ps1`。如果系统默认 Java 不是 21，可用参数 `-Java "C:\实际位置\jdk-21\bin\java.exe"` 指定。也可以在项目根目录直接运行 `java -Xmx256m -jar release/repair-server.jar --spring.profiles.active=demo --spring.web.resources.static-locations=file:./release/web/`。
2. 浏览器打开 <http://127.0.0.1:8080/admin/>。该进程使用独立 H2 演示数据库，数据库及图片保存在项目的 `data/` 目录，重启后保留。
3. 在微信开发者工具导入 `miniprogram/`，本地模拟器选择测试号；如果开发工具询问校验，使用“本地设置 → 不校验合法域名、web-view（业务域名）、TLS 版本以及 HTTPS 证书”进行本机联调。开发工具和 Java 必须在同一台电脑上。体验版使用实际 AppID 和已备案 HTTPS 服务器域名，并启用正常校验。
4. 依次用报修人登录并提交报修，在后台派单，换维修员账号接单并提交反馈，再换回报修人验收。双手机体验版需备案与 AppID，模拟器可通过切换账号演示角色。

本地演示可在两个入口输入账号 `1`、密码 `1`。网页进入主管后台，小程序默认进入维修员甲，也可在登录页选择报修人甲。原演示账号仍可用于切换人员，公网配置不接受这一快捷登录。

| 入口 | 账号 | 演示口令 |
| --- | --- | --- |
| 网页后台 | supervisor | Demo2026! |
| 微信小程序 | reporter1 / reporter2 | Demo2026! |
| 微信小程序 | tech1 / tech2 | Demo2026! |

示例设备 EQ-001 和 EQ-002 已启用，EQ-003 已停用。账号如果仍关联未关闭工单，系统会提示主管先处理工单再停用，防止验收或维修中断。

## 演示物料库存

主管在网页打开「物料库存」，新增物料并填写编号、名称、计量单位、存放位置和预警库存。新物料库存从零开始，通过入库和出库登记变动。库存低于或等于预警库存时显示低库存。主管可查看流水中的操作人、时间、数量、结余和备注。维修员在小程序「我的任务」打开「物料库存」，按编号、名称或位置查询。

## 从源码构建

- 后端进入 `server/` 执行 `mvn clean package`。JAR 输出在 `server/target/`。
- 后台进入 `admin/` 执行 `npm ci` 和 `npm run build`。静态文件输出在 `admin/dist/`，部署路径为 `/admin/`。开发时可运行 `npm run dev`，Vite 会把 `/api` 请求代理到本机 8080。
- 小程序是原生工程，`project.config.json` 用于微信开发者工具导入，`config.js` 指定 API 域名。
- 演示验收脚本从项目根目录执行 `node tests/smoke.mjs`。首次通过后重启 Java，再运行 `node tests/smoke.mjs --after-restart`。脚本会创建测试工单和图片，请使用独立演示数据库。执行 `node tests/mini-retry.cjs` 可模拟服务端已提交、客户端未收到响应的情况。

## 阿里云 Ubuntu 24.04 部署

部署目标为 Ubuntu-nnoe。正式服务使用 MySQL，和本地 H2 演示库独立。

1. 通过授权的服务器连接检查磁盘、内存、现有服务和端口。准备 Java 21、MySQL 和 Nginx，创建名为 `park-repair` 的系统服务用户，创建 `park_repair` 数据库，采用 utf8mb4。创建仅能连接本机、仅对该数据库授权的账号。Flyway 首次启动自动建表，使用的数据库账号需能在该库建立表、索引和外键。
2. 将 `release/repair-server.jar` 放到 `/opt/park-repair/repair-server.jar`。按 `deploy/repair.env.example` 写入权限为 0600 的 `/etc/park-repair/repair.env`，使用单独的数据库口令和主管初始口令。将服务单元放入 `/etc/systemd/system/repair.service`，执行 `systemctl daemon-reload` 和 `systemctl enable --now repair`。通过 `journalctl -u repair` 检查迁移是否成功。用主管账号完成首次登录后，移除初始化环境变量。生产环境请在后台创建各角色的独立账号。
3. 将 `release/web/admin/` 部署至 `/var/www/park-repair/admin/`。域名完成备案并指向该实例后，配置公信证书并将 `deploy/nginx.conf.example` 中的域名和证书路径替换为实际值。测试 `nginx -t` 通过后再重载。对外使用 HTTPS，MySQL 和 Java 服务监听本机。图片目录和 MySQL 数据单独备份。
4. 在微信开发者工具填入实际 AppID，在 `miniprogram/config.js` 写入同一 HTTPS 域名。在微信公众平台配置 request、uploadFile、downloadFile 合法域名。上传体验版并添加测试微信账号，生成体验二维码。
5. 用两部手机关闭调试模式，并至少用一部手机走移动网络，与电脑后台演示一张工单。核对工单号、状态、图片与时间线。分别用独立工单验收改派和返工，记录实测日期、版本、手机环境和截图。

`demo/seed.sql` 只用于独立的 MySQL 测试库。导入前运行 Flyway，保留原有账号首次创建的密码。公网测试请使用独立口令。

## 项目目录

- `ai-agent/`：园区设备报修 AI Agent（FastAPI + RAG + Function Calling + HITL + 自动化测试，详见 [`ai-agent/README.md`](ai-agent/README.md)）。
- `server/`：Java 21 + Spring Boot 源码与 Flyway 数据库迁移。
- `admin/`：主管后台 Vue 3 源码。
- `miniprogram/`：原生微信小程序源码。
- `demo/`、`deploy/`、`tests/`：演示 SQL、部署配置模板和验收脚本。
- `项目文档/`、`验收截图/`：详细需求规格说明书、Java 实现方案与全流程验收截图。

