# 项目索引（第一入口）

最后核对：2026-12-04（双人新分工对齐：A 线监测与洞察 + 权威事实底座，B 线智能优化与创作 + 复盘与管理）。

## 最短阅读路线

1. 先读 [AGENTS.md](../AGENTS.md) 与本索引。
2. 用下表查目标功能 ID，只读 [功能责任矩阵](功能责任矩阵.md) 对应行。
3. 读目标模块代码及直接依赖；跨模块交接查 [模块地图](模块地图.md)，验证命令查 [测试地图](测试地图.md)，长期规则查 [项目记忆](项目记忆.md)。

## 按功能 ID 快速定位

| 任务关键词 | 功能 ID | 归属线 | 最小入口（相对仓库根目录） |
|---|---|---|---|
| 导航壳、方案 B 侧栏、深浅主题、智媒回跳 | `SHELL` | 公共 | `frontend/src/app/AppShell.tsx`、`frontend/src/app/navigation.ts`、`frontend/src/app/theme.css` |
| 配置、PostgreSQL、Alembic 迁移、审计 | `CORE` | 公共 | `backend/app/core/config.py`、`backend/app/core/database.py`、`backend/migrations/` |
| 登录、JWT、集团/院区隔离、成员席位 | `AUTH` | B 线 | `backend/app/modules/auth/router.py`、`frontend/src/features/auth/LoginPage.tsx` |
| 行业规则包（医美意图/红线/模板） | `DOMAIN` | B 线 | `backend/app/domain_packs/medical_aesthetics.yaml`、`backend/app/domain_packs/loader.py` |
| 品牌可见度总览（趋势图/竞品表/总览聚合） | `OVERVIEW` | A 线 | `frontend/src/features/geo/projects/ProjectOverviewPage.tsx`、`BrandVisibilityTrendCard.tsx`、`CompetitionLandscapeCard.tsx` |
| 集团院区项目 CRUD（院区与席位管理） | `PROJECT` | B 线 | `backend/app/modules/geo_projects/router.py`、`frontend/src/features/geo/projects/ProjectsPage.tsx` |
| 医美权威事实库（资质/医生/仪器/广审号） | `KNOWLEDGE` | A 线 | `backend/app/modules/knowledge/router.py`、`frontend/src/features/geo/knowledge/KnowledgePage.tsx` |
| 问题库、双轨监测、探针、回答信源、定时巡检 | `MONITOR` | A 线 | `backend/app/modules/geo_monitor/router.py`、`backend/app/infra/probes/`、`frontend/src/features/geo/monitor/MonitorPage.tsx` |
| 诊断优化、AI 合规创作台、内容审校与发布 | `WORKFLOW` | B 线 | `backend/app/modules/geo_workflow/router.py`、`frontend/src/features/geo/workflow/`、`frontend/src/features/geo/content/` |
| 医美合规护栏、隐私脱敏、模型网关 | `GUARDRAIL` | B 线 | `backend/app/infra/guardrails/`、`backend/app/infra/model_gateway/` |
| 信源地图、效果报告、多院区对比、导出 | `REPORT` | B 线 | `backend/app/modules/geo_reports/router.py`、`frontend/src/features/geo/reports/ReportsPage.tsx` |

## 文档分工（唯一事实来源）

| 问题 | 维护入口 |
|---|---|
| AI 与双人开发规范、防冲突目录边界 | [AGENTS.md](../AGENTS.md) |
| 功能主责、代码入口、数据表、影响范围 | [功能责任矩阵](功能责任矩阵.md) |
| 系统分层、模块依赖方向、交接契约 | [模块地图](模块地图.md) |
| 测试分类与按风险验证命令 | [测试地图](测试地图.md) |
| 长期有效且已确认的产品与工程约定 | [项目记忆](项目记忆.md) |
| 关键技术与架构决策（ADR） | [设计决策索引](decisions/INDEX.md) |
