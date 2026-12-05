# A 线开发交接文档（监测与洞察 + 权威事实底座）

> 更新时间：2026-12-04  
> 适用对象：新开 Antigravity 对话 / A 线开发者  
> 使用方式：新对话只需先读 [AGENTS.md](../AGENTS.md) 和本文档，不要全量扫描仓库。

---

## 一、当前工作区与代码快照（已核实事实）

| 项目 | 当前事实状态 |
|---|---|
| 工作区路径 | `c:\Gemini\智媒GEO`（远端 `https://github.com/heqiucan/zhimei-geo.git`） |
| 当前分支 | `feat/a-monitor-schedule`（从 `main` 最新提交 `959bfff` 切出） |
| 分支归属 | **A 线**：侧边栏第 1 组「监测与洞察」+ 第 2 组「权威事实底座」（共 5 个页面）；B 线由同事负责第 3、4 组 |
| 数据库与迁移基线 | 本机 PostgreSQL 库 `zhimei_geo`；当前 Alembic 迁移链：`20261201_0001` → `20261204_0002`（新增 `geo_monitor_schedules` 与 `geo_monitor_batches` 增量字段） |
| 本地工具链（已验证） | Python 3.12.5（`.venv`）、Node v24.14.1 / npm 11.11.0、Git 2.56.1 |
| 本地演示账号 | `admin@demo-clinic.local` / `123456`（仅早期初始化未重置的老库为 `Demo@2026`） |
| 上次完整验收基线 | 后端 `pytest backend/tests` **15/15 通过**；本机 PostgreSQL 已升级至 `20261204_0002`；前端 `npm run build` 0 报错通过；真实浏览器已验证定时巡检新建/刷新持久化/立即异步执行 24 条入库/历史批次抽屉（控制台 0 报错） |
| 环境边界提醒 | ① 当前未挂载外部 MCP（`~/.gemini/config/mcp_config.json` 为空）；② Windows 沙盒下 `pytest`、连接 PostgreSQL、`git add/commit/push`、外网及供浏览器访问的本地服务需按单命令申请沙盒外放行 |

---

## 二、新对话最小阅读路线

1. 先读 [AGENTS.md](../AGENTS.md)（协作总规与 A/B 线目录边界）和本文档。
2. 需要查表结构或接口时，只读 [INDEX.md](INDEX.md) 与 [功能责任矩阵.md](功能责任矩阵.md) 中的 `OVERVIEW`、`MONITOR`、`KNOWLEDGE` 行。
3. 涉及跨模块交接或验证命令时，按需查 [模块地图.md](模块地图.md) 与 [测试地图.md](测试地图.md)。
4. 改动代码前先执行 `git status` 检查工作区未提交修改；长测试日志写入 `tmp/`，对话只报结论。

---

## 三、A 线 5 页面当前真实状态

| 侧栏页面 | 当前实现状态 | 最小代码入口 | 核心缺口 |
|---|---|---|---|
| **1. 品牌可见度总览** | 已真实落地（PostgreSQL 实库聚合 + 趋势图 + 竞品表） | `frontend/src/features/geo/projects/ProjectOverviewPage.tsx`<br>`BrandVisibilityTrendCard.tsx`<br>`CompetitionLandscapeCard.tsx`<br>`backend/app/modules/geo_projects/router.py`（仅总览聚合） | 竞品表「首推占比 / 前 3 占比」因未解析推荐位次暂显示 `—`；缺按业务线/意图筛选 |
| **2. 问题库与得分** | 已真实落地（CRUD + CSV/XLSX/粘贴智能导入去重分类 + DeepSeek/智谱在线探针 + C 端人工导入） | `frontend/src/features/geo/monitor/MonitorPage.tsx`<br>`QuestionImportModal.tsx`<br>`backend/app/modules/geo_monitor/{router.py,service.py,schemas.py,importer.py}` | 豆包/Kimi 未配联网搜索且未真 Key 联调；大批量问题同步探针易超时；缺问题批量编辑/停用与单题趋势 |
| **3. 回答与信源记录** | 已真实落地（回答原文、引用域名归类、P0 基础词检测、单条失败重试） | `backend/app/infra/probes/{providers.py,parser.py,base.py}`<br>`frontend/src/features/geo/monitor/MonitorPage.tsx` | `parser.py` 第 101 行 `approved_fact_texts` 尚未接入真误述比对；缺推荐位次解析、多维筛选与一键重试全部失败样本 |
| **4. 定时巡检计划** | **已真实落地（PostgreSQL + 60s 轻量轮询 + 并发限速异步批量探测 + P0 Webhook 告警）**；`post_publish` 已预留字段待与 B 线联调 | `frontend/src/features/geo/monitor/SchedulePanel.tsx`<br>`backend/app/modules/geo_monitor/{scheduler.py,alerts.py,router.py,service.py,schemas.py}` | 后续与 B 线发布流联调 `post_publish` T+7/T+14 自动复测 |
| **5. 权威事实库** | 已真实落地（不可变版本链 + 隐私硬拦截 + 审校分权 + Schema/llms.txt 导出） | `backend/app/modules/knowledge/{router.py,service.py,schemas.py}`<br>`frontend/src/features/geo/knowledge/KnowledgePage.tsx` | 仅支持逐条手填（缺文档批量导入）；缺资质/广审号到期 30 天预警与过期拦截；缺与误述回答的反向关联 |

---

## 四、后续 4 阶段开发路线（按优先级）

### 阶段 1（本分支 `feat/a-monitor-schedule` 首要任务）：定时巡检计划真后端 + 异步批量探测

- **开工前置检查**：本阶段需修改公共文件 `backend/app/core/models.py`、`backend/migrations/versions/`、`backend/app/main.py`、`frontend/src/api/{client.ts,types.ts}`。**生成 Alembic 迁移前先确认同事（B 线）没有同时新增迁移**，避免产生双 head 分叉。
- **后端实施要点**：
  1. 在 `backend/app/core/models.py` 新增表 `geo_monitor_schedules`（按现有 `SchedulePanel.tsx` 字段对齐：`org_id`, `project_id`, `name`, `frequency_type` / `cron_or_days`, `run_time`, `platforms`, `question_scope` / `service_lines` / `intents`, `p0_alert_webhook`, `reprobe_after_publish`, `is_enabled`, `next_run_at`, `last_run_at`, `last_batch_id`, `last_status`, `created_by`, `created_at`, `updated_at`），并新增关联 Alembic 迁移（`down_revision` 指向 `20261201_0001`）。
  2. 在 `backend/app/modules/geo_monitor/` 新增计划 CRUD、启停切换、「立即执行一次」、查看计划关联批次接口（全部注入 `get_current_user` 且严格按 `org_id` + 项目权限隔离，写 `sys_audit_logs`）。
  3. 在后端实现**轻量后台调度与异步批量执行**（复用 `asyncio` / 标准后台任务或轻量定时轮询，**不引入 Celery / LangGraph 等重型框架**），解决一次性探测 50～200 条问题时的同步请求超时问题；命中 P0 误述时按配置调用 `alert_webhook_url`（未配置则记录事件不报错）。
  4. 严格维持口径：**失败样本绝不计入可见度/引用率分母**，且扣除企业月额度只按真实执行计账。
- **前端实施要点**：
  1. 将 `frontend/src/features/geo/monitor/SchedulePanel.tsx` 从假数据切换为真实 API，移除 `PrototypeBadge`，支持新建/编辑/启停/删除/立即执行/查看最近批次状态与进度。
- **验收标准**：
  - 新增 `pytest` 用例覆盖：跨租户隔离、计划 CRUD、启停状态持久化、手动触发写入真实 `geo_monitor_batches` 与审计日志；
  - `npm run build` 0 报错；
  - 真实浏览器验收：创建计划 → 刷新页面数据仍在 → 点「立即执行」看到批次状态与结果，控制台 0 报错。

### 阶段 2：探针与回答解析引擎升级

- 升级 `backend/app/infra/probes/parser.py`：
  1. 提取品牌与竞品在回答中的**推荐位次**（第 1 名 / 前 3 名 / 提及），把 `CompetitionLandscapeCard.tsx` 里目前为 `—` 的「首推占比 / 前 3 占比」做实；
  2. 落实 `parser.py` 第 101 行预留参数 `approved_fact_texts`，基于已审核有效事实做真实误述比对；
  3. 明确区分「机构官网引用（`is_official`）」与「第三方外部信源引用」。
- 升级 `backend/app/infra/probes/providers.py` 与 `MonitorPage.tsx`：
  1. 豆包支持 `.env` 配置接入点/模型 ID，Kimi 补齐联网搜索参数，具备真实 Key 时完成实测（未配 Key 时仍诚实返回 `KEY_NOT_CONFIGURED`，不编造回答）；
  2. 回答记录页增加按「平台 / 风险等级 / 是否提及 / 失败样本」多维筛选与「一键重试全部失败样本」。

### 阶段 3：问题库精细管理 + 总览钻取

- 问题库支持单条编辑、批量停用/删除、批量调整业务线/意图/优先级，以及单题历史得分变化。
- `ProjectOverviewPage.tsx` 增加按业务线 / 意图筛选，支持点击竞品或高风险误述直达对应回答证据（修改 `backend/app/modules/geo_projects/router.py` 总览聚合前须先与 B 线同步）。

### 阶段 4：权威事实库可用性升级

- 资质/广审号距离到期 30 天内标黄预警，过期自动标红并阻断下游引用。
- 支持上传 Excel / CSV / Word / PDF 批量解析机构资料为事实草稿，入库前自动执行隐私脱敏预览。
- 事实详情页反向关联近期被 AI 误述的回答证据，支持一键跳转核查。

---

## 五、必须遵守的协作边界与用户已确认偏好

1. **A/B 线目录红线**：严格只改 A 线目录（`infra/probes/`、`modules/geo_monitor/`、`modules/knowledge/`、`features/geo/monitor/`、`features/geo/knowledge/` 及总览 3 个前端文件）；严禁修改 B 线独占目录（`workflow`、`content`、`reports`、`auth`、`guardrails`、`model_gateway`、`domain_packs`、`ProjectsPage.tsx`）。
2. **跨组表契约只增不改名**：不得删除或重命名 `geo_monitor_batches`、`geo_observations`、`kb_sources`、`kb_source_versions` 已有字段。
3. **保护历史数据与不可变快照**：绝不用空白库或假数据覆盖真实业务库；测试默认使用独立测试库；不得改写已审核事实版本、原始观测记录与审计日志。
4. **用户已确认 UI 偏好**：品牌可见度总览**无数据时必须保留完整的 `0%–100%` 趋势图坐标网格**（不把空图表区折叠掉），同时保持零虚假曲线、零样本风险显示 `—` 而非绿色 `0 条`。
5. **沟通与执行习惯**：使用中文、先给结论再展开、区分「已实现 / 已验证 / 原型 / 未接入」、用户说「先分析、别改」时严禁改任何文件、确认方案后完整执行并做针对性验证。

---

## 六、上轮环境检查遗留的 2 项可选小事项（非阻塞）

- [测试地图.md](测试地图.md#L16) 仍有一处旧文案「6 Tab 切换」，后续可顺手更新为「方案 B 4 分组 10 项侧栏」。
- 若希望跨项目统一中文协作习惯，可在 `C:\Users\16620\.gemini\config\GEMINI.md` 新增一份 ≤15 行全局规则（不复制项目细节）；`Motion Site Builder` 在当前沙盒可访问目录未发现，如后续确有落地页需求再由用户提供本机路径接入。

---

## 七、新对话开场提示词（可直接复制使用）

```text
请按 AGENTS.md 的协作规则工作，先阅读 AGENTS.md 和 docs/A线开发交接文档.md（不要扫描全仓）。
当前在 feat/a-monitor-schedule 分支，我们要启动「阶段 1：定时巡检计划真后端 + 异步批量探测」。
请先分析并给出表结构（geo_monitor_schedules）、API 接口清单、轻量后台调度方案和前后端改动文件列表，先别改代码，等我确认后再动手。
```
