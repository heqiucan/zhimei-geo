# 智媒 GEO · 医美企业版工作台

面向国内大型医美集团/连锁机构的 **AI 搜索可见性监测与事实驱动合规内容优化平台**（智媒总平台独立可插拔 GEO 模块）。

## 开发阅读入口

开始任何开发任务前，请严格按顺序阅读：
1. [AGENTS.md](AGENTS.md)（开发红线与 A/B 双人防冲突目录边界）
2. [docs/INDEX.md](docs/INDEX.md)（按功能 ID 快速定位入口）
3. [docs/功能责任矩阵.md](docs/功能责任矩阵.md)（只读目标功能行）

## 当前阶段状态（模块 1~6 主干打通 · PostgreSQL 全实库闭环）

- **已真实落地（后端 PostgreSQL + 前端全实库联调）**：
  - **基础底座与治理**：企业级 A/B 防冲突目录骨架、文档治理体系、PostgreSQL + SQLAlchemy 2.0 + Alembic 16 张核心表、`Dockerfile` & `docker-compose.yml`；
  - **模块 1（租户与权限）**：JWT 登录、集团→院区租户硬隔离、成员席位/离职停用、月度额度计数、`sys_audit_logs` 审计日志；
  - **模块 2（集团院区与项目总览）**：项目 CRUD、实库核心指标与工作流进度总览、热插拔国内医美 YAML 规则包；
  - **模块 3（医美权威事实库）**：CRUD、不可变 `kb_source_versions` 版本链、手机号/身份证 422 隐私硬拦截、审核分权与有效期门禁、JSON-LD / `/llms.txt` 机器可读导出；
  - **模块 4（问题库与双轨监测）**：问题库去重与 Intent 扇出扩题、官方联网 API 探针适配器（DeepSeek / 智谱 / 豆包 / Kimi）与失败单条追加重跑、C 端 App 真实回答手工导入、零成本确定性品牌/医生/竞品/信源/P0 误述解析与证据高亮抽屉；
  - **模块 5（效果报告与 AI 信源地图）**：全实库聚合平台可见率、AI 引用信源域名地图、竞品 SOV、批次趋势、Markdown 导出与白底打印（严格执行「失败样本不计分母，空样本显示 `—`」）；
  - **模块 6（分级模型网关与合规审校台）**：`fast` / `strong` 分级路由降级、`sys_model_calls` Token 记账与月额度熔断、缺事实 `blocked_missing_facts` 门禁、五步优化事件时间线、双栏医美合规审校台（不可变 `geo_draft_revisions` + 冻结引用快照 + 签发红线 422 拦截）及外部发布回链登记。
- **后续可按分支迭代扩展**：批量异步调度队列（定时巡检）、微信/企业微信预警推送、智媒总平台 SSO 对接、PDF 服务端导出与更细粒度的集团多院区横向对比看板。

## 本机开发环境启动（Windows + PostgreSQL + VS Code）

### 1. 准备环境变量（切勿把 `.env` 提交到 Git）
复制 `.env.example` 为 `.env`，修改 `DATABASE_URL` 为你本机 PostgreSQL 的账号、密码和库名（建议在 DBeaver 中新建空库 `zhimei_geo`）：

```powershell
Copy-Item .env.example .env
```

### 2. 初始化 Python 环境与数据库迁移
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
.\.venv\Scripts\python.exe scripts/init_db.py --seed-demo
```
执行完成后，打开 **DBeaver** 连接 `zhimei_geo` 即可查看全部核心表和 ER 图。

### 3. 启动后端与前端
- **后端 API**（也可直接在 VS Code 按 `F5` 选择“启动后端 FastAPI”）：
  ```powershell
  .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8020 --reload
  ```
- **前端开发服务器**：
  ```powershell
  Set-Location frontend
  npm.cmd install
  npm.cmd run dev
  ```
- 浏览器访问 `http://127.0.0.1:5173`（开发热更新，自动代理 `/api` 到 `8020`），或构建后由后端同源托管 `http://127.0.0.1:8020`。

### 4. 运行自动化测试（隔离测试库，不碰你的业务库）
```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
```
