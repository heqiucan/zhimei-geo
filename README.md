# 智媒 GEO · 医美企业版工作台

面向国内大型医美集团/连锁机构的 **AI 搜索可见性监测与事实驱动合规内容优化平台**（智媒总平台独立可插拔 GEO 模块）。

## 开发阅读入口

开始任何开发任务前，请严格按顺序阅读：
1. [AGENTS.md](AGENTS.md)（开发红线与 A/B 双人防冲突目录边界）
2. [docs/INDEX.md](docs/INDEX.md)（按功能 ID 快速定位入口）
3. [docs/功能责任矩阵.md](docs/功能责任矩阵.md)（只读目标功能行）

## 当前阶段状态（Sprint 0 · 公共地基）

- **已实现**：
  - 企业级目录骨架、文档治理体系、`.vscode/` 调试配置、`Dockerfile` & `docker-compose.yml` 留位；
  - PostgreSQL + SQLAlchemy 2.0 + Alembic 12 张核心数据表与迁移基线；
  - 可插拔 JWT 登录鉴权、集团→院区租户硬隔离、成员席位与离职一键禁用、审计日志；
  - 热插拔国内医美行业规则包（`backend/app/domain_packs/medical_aesthetics.yaml`）；
  - 医美院区/项目基础 CRUD；
  - 6 Tab 黑紫/浅色双主题前端工作台壳子与登录页。
- **地基已建、待 Sprint 1/2 实现业务**：医美事实库导入审核、双轨监测探测（DeepSeek/豆包/Kimi 联网 API + C 端人工导入）、意图扇出扩题、五步优化状态机、双栏医美合规审校台、AI 引用信源地图与体检报告导出。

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
