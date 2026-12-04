# 智媒 GEO · 项目开发约定（AI 与双人协作总规）

> 适用对象：本仓库所有开发者（A 线 / B 线）及所有 AI 编程助手（Antigravity、Codex 等）。
> 核心原则：**结构清楚、分类明确、按索引定位、规则长期保留，不每次全量读代码，不把功能堆进一个大文件。**

---

## 一、任务开始前的阅读顺序（必须遵守）

1. 先读根目录 `AGENTS.md`（本文件）。
2. 读 `docs/INDEX.md`，定位目标功能 ID 与最小入口。
3. **只读** `docs/功能责任矩阵.md` 中目标功能的行，确认前后端入口、数据表、直接影响范围。
4. 只读目标模块的入口文件、直接依赖、接口 Schema、数据保存逻辑和对应测试。
5. 仅在涉及跨模块交接、长期规则或验收时，按需阅读 `docs/模块地图.md`、`docs/项目记忆.md` 或 `docs/测试地图.md` 的对应段落；**禁止每轮任务全量重读所有文档或扫全目录**。

---

## 二、执行边界与红线

- **指令范围严格收敛**：拉代码就拉代码、提交就提交、问方案就只回答。用户说“先回答 / 先确认 / 别改”时，**严禁修改任何文件**。
- **改动范围小而明确**：只改当前任务直接相关的代码，不顺手重构无关模块，不覆盖用户或其他分支/任务的未提交修改。
- **不要为了拆分而拆分**：优先复用已有组件和工具，不引入不必要的重型框架（例如不引入 LangGraph、LiteLLM、Qdrant）。
- **保留真实资料与历史快照**：不得用空白库或自制样例覆盖用户已有数据；不得改写已审核事实版本（`kb_source_versions`）、原始监测证据（`geo_observations`）、内容引用快照（`geo_draft_revisions`）和审计日志（`sys_audit_logs`）。
- **实现状态说实话**：明确区分「已实现 / 模拟 / 占位 / 待审核 / 未接入」。有页面按钮不代表后端功能已落地；模型连通测试成功不代表完整业务验收通过。
- **独立判断**：发现前提错误、设计缺口或合规风险直接指出，不迎合，不把推测写成用户的已确认决定。
- **省 Token 与日志规范**：按需定向读取；长测试日志写入 `tmp/`（已 gitignore），对话只汇报通过数、失败原因、已验证/未验证边界。

---

## 三、双人（A / B 线）与多 AI 防冲突目录边界

为确保两位开发者（及 Antigravity / Codex 并行工作）零文件冲突，除公共区外，严禁越界修改对方独占目录：

| 归属 | 负责侧边栏大组 | 独占后端目录 | 独占前端目录 / 文件 | 核心职责 |
|---|---|---|---|---|
| **A 线**<br>监测与洞察 + 权威事实底座 | **1. 监测与洞察**<br>（品牌可见度总览、问题库与得分、回答与信源记录、定时巡检计划）<br>**2. 权威事实底座**<br>（权威事实库） | `backend/app/infra/probes/`<br>`backend/app/modules/geo_monitor/`<br>`backend/app/modules/knowledge/`<br>（`geo_projects/` 中仅总览聚合逻辑，改前须与 B 线同步） | `frontend/src/features/geo/monitor/`<br>`frontend/src/features/geo/knowledge/`<br>`frontend/src/features/geo/projects/ProjectOverviewPage.tsx`<br>`frontend/src/features/geo/projects/BrandVisibilityTrendCard.tsx`<br>`frontend/src/features/geo/projects/CompetitionLandscapeCard.tsx` | 品牌可见度总览、问题库与 CSV/XLSX 导入、多平台双轨探针、推荐位次与误述解析、定时巡检计划、医美权威事实库与版本/到期治理 |
| **B 线**<br>智能优化与创作 + 复盘与管理 | **3. 智能优化与创作**<br>（诊断与优化、AI 合规创作台、内容审校与发布）<br>**4. 复盘与管理**<br>（效果报告与对比、院区与席位管理） | `backend/app/domain_packs/`<br>`backend/app/infra/model_gateway/`<br>`backend/app/infra/guardrails/`<br>`backend/app/modules/auth/`<br>`backend/app/modules/geo_workflow/`<br>`backend/app/modules/geo_reports/`<br>`backend/app/modules/geo_projects/`（项目 CRUD；总览聚合与 A 线同步） | `frontend/src/features/auth/`<br>`frontend/src/features/geo/workflow/`<br>`frontend/src/features/geo/content/`<br>`frontend/src/features/geo/reports/`<br>`frontend/src/features/geo/projects/ProjectsPage.tsx` | 诊断优化五步流程、模型网关与合规护栏、AI 合规创作台、内容审校与发布排期、效果报告与多院区对比、院区项目与企业账号席位管理 |
| **公共区**<br>修改前须先同步 | 外壳、路由、库表底座 | `backend/app/main.py`<br>`backend/app/core/`<br>`backend/migrations/` | `frontend/src/App.tsx`<br>`frontend/src/app/`<br>`frontend/src/api/`<br>`frontend/src/shared/` | 应用装配、数据库基类与 Alembic 迁移、主题与方案 B 侧栏外壳、统一 API 客户端 |

> **协作规则**：
> 1. 每人从 `main` 切功能分支（如 `feat/a-monitor-schedule`、`feat/b-publish-report`），每 1～2 天小步合并，合并前先 `git pull --rebase origin main`。
> 2. **跨组表契约只增不改名**：A 线不得删除/重命名 `geo_monitor_batches`、`geo_observations`、`kb_sources`、`kb_source_versions` 已有字段；B 线不得破坏 `infra/guardrails/`、`domain_packs/` 与 `auth` 对 A 线的接口约定。
> 3. **禁止同时产生 Alembic 迁移分叉**：新增数据库表前先在群里同步，谁先合进 `main` 后，另一方拉取最新代码再生成迁移脚本。
> 4. 严禁将 `.env`、本地数据库文件、`.zip` 压缩包或大日志文件提交进 Git。

---

## 四、改后验证与文档同步

- **按风险验证**：
  - 业务规则、租户隔离、统计口径、状态机、医美护栏：必须运行对应 `pytest` 单元/集成测试；
  - 页面布局、导航切换、深浅主题、表单交互：必须做前端构建（`npm run build`）及真实浏览器验收；
  - 纯文档改动：核对路径、链接与事实一致性，不盲目触发全量测试。
- **代码和文档同步**：功能入口、路由、表结构、归属或测试命令变更时，在同一次任务中同步更新 `docs/功能责任矩阵.md`、`docs/模块地图.md` 或 `docs/测试地图.md` 的对应行。
- **规则只维护一处**：长期约定只写 `docs/项目记忆.md`，重大取舍只写 `docs/decisions/INDEX.md`，其余文件用链接引用。

---

## 五、核心文档入口

- 第一索引：`docs/INDEX.md`
- 功能归属与入口：`docs/功能责任矩阵.md`
- 依赖方向与交接：`docs/模块地图.md`
- 验证入口：`docs/测试地图.md`
- 长期约定：`docs/项目记忆.md`
- 架构决策：`docs/decisions/INDEX.md`
