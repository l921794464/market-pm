# market-pm（市场部项目信息管理系统）· 项目经理视角分析

> 分析对象：`market-pm` 仓库（`https://github.com/l921794464/market-pm.git`）
> 分析基线：commit `f79cd3ab`（该仓库仅有 1 个提交），当前分支 `trae/agent-2c9b65af9429a6a8`
> 分析方式：逐目录读取源码、文档、脚本、数据库快照与 Git 元数据；后端在临时虚拟环境中运行一次 pytest
> 结论依据：全部来自仓库内实际文件与实测输出，未引入仓库外信息；文中路径均相对于仓库根目录

---

## 一、结论摘要（先看这 5 条）

1. **这不是"空仓库/未开工"状态，而是一套已在本机与局域网跑起来并产生真实业务数据的单机系统**：后端 48 个接口、前端 9 个页面、2702/766/68 条主数据、4282 条开票回款明细、991 条单元格批注、324 条审计日志、152 条 AI 查询日志。系统成熟度处于"可运行、已小范围使用"，而非"可交付管理、可长期演进"。

2. **需求文档齐全但已经与代码脱节，且没有任何版本记录**：`docs/` 与 `.trae/documents/` 共 3 份、约 2.7 万字文档（含 563 行实施计划、16 条需求验收对照、已知限制清单），但关键设计已被实现推翻（112 列宽表 → 明细表 + JSON 扩展列、4 个 sheet 标签页 → 2 个菜单 + 汇总看板合并历年统计），**仓库无 README、无 CHANGELOG、无 tag、仅 1 个 "first commit"**，无法回答"当前是第几版、改了什么"。

3. **"多子项合同统计表"是半成品功能**：后端（`meta.py`、`records.py`、`excel_import.py`、`excel_export.py`、`stats.py`）都完整支持 68 行数据与增删改查，但前端 `AppLayout.tsx` 只挂了 `projects` 和 `fb` 两个工作簿路由，**该表在 UI 上完全无法进入**，用户只能靠导入导出间接接触。

4. **交付链路存在硬阻塞**：`backend/requirements.txt` 漏了 `requests`（`assistant.py:17`、`yida.py:16` 直接 import）与 `python-docx`（`assistant.py:2667` 延迟导入），而 `main.py:25` 会加载这两个 router，**按 README/部署说明执行 `pip install -r requirements.txt` 后服务启动即 ImportError**；同时 pinned 的 `SQLAlchemy==2.0.54` 在公共索引不可解析（仅随 `_deploy/wheelhouse` 的 cp39 Windows 轮子存在），线上安装与离线安装行为不一致。

5. **仓库卫生与信息安全是当前最大风险，优先级高于功能补齐**：仓库跟踪 22,314 个文件、`.git` 已 396 MB，`node_modules/`、`__pycache__/`、12 个部署 zip（约 800 MB）、`backend/data/app.db` 及 13 份备份、日志、导入导出文件全部入库；`settings` 表中宜搭 `app_secret`/`system_token` 以**明文**存储且随 `app.db` 进入 Git 历史，属于需要立即处置的密钥泄露。

---

## 二、仓库事实基线（实测）

### 2.1 代码规模

| 层 | 文件 | 规模 | 说明 |
|---|---|---|---|
| 后端 | `backend/app/*.py` + `routers/*.py` | 约 7.3k 行 | FastAPI + SQLAlchemy 2 + openpyxl + APScheduler |
| 后端最大文件 | `backend/app/assistant.py` | 2,726 行 | AI 检索（规则 + LLM + 报告生成）单文件承载 |
| 前端 | `frontend/src/**` | 约 4.5k 行 | React 18 + TS + Vite + AntD 5 + ECharts 5 |
| 测试 | `backend/tests/*.py` | 31 个用例 / 5 个文件 | 无前端测试、无 E2E、无 CI |

### 2.2 运行数据（读取 `backend/data/app.db`，只读统计）

| 表 | 行数 | 说明 |
|---|---|---|
| `projects` | 2,702 | 项目统计总表 |
| `fb_services` | 766 | FB-技术服务统计 |
| `multi_contracts` | 68 | 多子项合同统计表 |
| `project_ledger` | 4,282 | 开票 2,163 / 回款 2,119 |
| `cell_comments` | 991 | 与原 Excel 批注数一致 |
| `audit_logs` | 324 | 时间跨度 2026-11-24 ~ 2026-12-16 |
| `ai_query_logs` | 152 | 时间跨度 2026-12-12 ~ 2026-12-14，失败 2 条 |
| `users` | 2 | admin + 1 个普通用户 |

> 数据规模与 `docs/存储方案对比与部署说明.md` 第 1 节的实测口径一致，说明首次导入链路真实跑通过。

### 2.3 Git 与发布物

| 项 | 实际值 |
|---|---|
| 当前分支 | `trae/agent-2c9b65af9429a6a8` |
| `main` / `origin/main` / `HEAD` | 三者同为 `f79cd3ab`，ahead/behind = 0/0 |
| 提交数 / tag | 1 / 0 |
| 最近提交 | `f79cd3ab` 2026-12-22 `l921794464` "first commit" |
| `.gitignore` | **不存在** |
| README | **不存在**（仓库根目录无任何 .md/.txt） |
| CI 配置 | **不存在**（无 `.github/`） |
| 最新部署包 | `_deploy/mps-package-20261125_164541.zip`（2026-11-25），**早于当前代码**（AI 助手日志 2026-12-12 起） |

---

## 三、功能范围与模块划分

### 3.1 架构形态

单进程 FastAPI（`backend/app/main.py`）监听 `0.0.0.0:8000`，同源托管前端构建产物（`main.py:95-107`），数据落 SQLite 单文件（WAL），定时备份用进程内 APScheduler。定位是**局域网单机部署 + 仿 Excel 工作簿**，与实施计划第二章技术选型一致。

```
浏览器（React/AntD/ECharts）
   │  /api/*（同源 Cookie 会话 + X-Requested-With 校验，main.py:49-59）
FastAPI（单进程）
   ├─ routers: auth users records stats dashboard excel audit admin yida assistant ledger
   ├─ 业务层: meta / derived / excel_import / excel_export / folder / backups / yida / assistant / rules_engine
   └─ SQLite: projects / fb_services / multi_contracts / project_ledger + 8 张系统表
```

### 3.2 后端模块划分（11 个 router + 12 个服务模块）

| 模块 | 主要文件 | 职责 | 接口数 |
|---|---|---|---|
| 认证会话 | `routers/auth.py`、`security.py` | 登录/登出/改密/`me`，PBKDF2、会话吊销、失败锁定 | 4 |
| 账号管理 | `routers/users.py` | 列表/新建/改角色启停 | 3 |
| 台账数据 | `routers/records.py`、`meta.py`、`derived.py` | 元数据、分页查询、筛选、单条 CRUD、批量删除、重算 | 10 |
| 开票回款明细 | `routers/ledger.py`、`models.py:153` | `project_ledger` 增删与项目汇总回写 | 3 |
| 统计 | `routers/stats.py` | overview/group/distribution/yearly/trend/summary | 6 |
| 看板 | `routers/dashboard.py` | 跨表 summary/filters/ranking | 3 |
| Excel | `routers/excel.py`、`excel_import.py`、`excel_export.py`、`template_builder.py` | 分析/执行导入、错误 CSV、全工作簿导出 | 4 |
| 审计 | `routers/audit.py`、`audit.py`、`models.py:232` | 组合查询、单记录历史、导出；库级触发器禁止改删 | 3 |
| 设置/备份/文件夹 | `routers/admin.py`、`backups.py`、`folder.py` | 设置读写、备份/恢复、路径解析、三通道打开、协议助手 | 10 |
| 宜搭比对 | `routers/yida.py`、`yida.py`、`data/yida_form_schemas.json` | 宜搭只读拉取、字段映射、与本地台账差异比对 | 5 |
| AI 检索 | `routers/assistant.py`、`assistant.py`、`rules_engine.py` | 规则快路径 → LLM 计划 → 校验执行；SSE 对话；docx 报告 | 4 |

合计 48 个接口（不含 `/api/health`）。

### 3.3 前端页面划分（9 个页面）

| 页面 | 文件 | 实际入口 |
|---|---|---|
| 登录 / 强制改密 | `LoginPage.tsx`、`ChangePasswordPage.tsx` | 路由 `/login`、`/change-password` |
| 工作簿（承接项目总表） | `WorkbookPage.tsx(sheetKey=projects)` | 菜单"承接项目总表" |
| 工作簿（FB-技术服务统计） | `WorkbookPage.tsx(sheetKey=fb)` | 菜单"FB-技术服务统计" |
| 汇总看板 | `DashboardPage.tsx` | 菜单"汇总看板"，含历年统计图表与明细 |
| 宜搭数据比对 | `YidaComparePage.tsx` | 菜单"宜搭数据比对" |
| 导入导出 | `ImportExportPage.tsx` | 菜单"导入导出" |
| 操作日志 | `AuditLogsPage.tsx` | 菜单"操作日志" |
| 账号管理 | `UsersPage.tsx` | 管理员菜单 |
| 系统设置（含备份） | `SettingsPage.tsx` | 管理员菜单 |

另有全局挂载的 `AiAssistantWidget.tsx`（右下角 AI 助手）。

### 3.4 范围覆盖矩阵（实施计划 vs 实际）

| 计划范围 | 实际实现 | 判定 |
|---|---|---|
| 3 张可编辑工作表 + 历年只读 | 3 张后端可编辑；前端仅 2 张可进入 | **部分交付** |
| 仿 Excel 工作簿：sheet 标签页在底部 | 改为左侧菜单 + 路由，`WorkbookTabs.tsx` 已写好但**未被任何页面引用** | **偏离且残留死代码** |
| 公式栏、状态栏、冻结列、列宽拖拽、就地编辑 | `WorkbookGrid.tsx:215` 双击就地编辑；`FormulaBar/SheetStatusBar/ColumnSettings` 均已接入 | 已交付 |
| 开票回款 11 笔明细动态扩展 | 从宽表拆为 `project_ledger` + `ledger_extra` JSON，笔数不再受列限制 | **架构升级，优于计划** |
| 各类汇总均配图表并与筛选联动 | `stats` + `charts/*` + `DashboardPage`，`SheetSummaryPanel.tsx` 写好但**未接入** | 部分交付 |
| Excel 一键导入导出保真 | 导入含校验/冲突/批注；导出含公式重建、批注回填、自检（`excel_export.py`） | 已交付 |
| 三通道打开项目文件夹 | `folder.py` + `FolderOpenButton.tsx`，审计记录 OPEN_FOLDER 21 次 | 已交付 |
| 定时备份 + 过期清理 | `backups.py`，实测备份 13 份、自动备份至 2026-12-16 | 已交付 |
| 两级权限 + 强制改密 + 限流 | `config.py:47-56` 权限字典、`security.py`、登录失败 26 次审计 | 已交付 |
| 全量操作日志 + 多维筛选 + 导出 | `audit_logs` 16 类动作、追加-only 触发器 | 已交付 |
| 宜搭比对、AI 检索、docx 报告 | **计划外新增**，投入产出最大的增量模块 | 超范围交付 |

**范围判断**：核心"台账 + 明细 + 导入导出 + 备份 + 审计"闭环已交付；"多子项表入口""工作簿标签页""工作表内嵌汇总面板"三处计划项未闭环。同时新增了计划外的大体量模块（AI 2,726 行 + 规则引擎 485 行 + 宜搭 593 行），这在项目管理上意味着**范围扩张未经过计划评审，也没有对应的需求文档与验收标准**。

---

## 四、核心业务流程

### 4.1 首次部署与初始化
`setup_offline.bat` → 离线 wheelhouse 装依赖 → `python -m app.cli bootstrap [--import-source]` → `models.create_schema()`（建动态宽表、索引、审计触发器）→ 导入源 Excel（2702/766/68 + 991 批注）→ `seed_admin` 建默认管理员（强制改密）→ `template_builder.ensure_export_template()` 生成轻量导出模板 → `start.bat` 起 Uvicorn。
证据：`setup_offline.bat`、`backend/app/cli.py`、`main.py:62-79`、`_deploy/mps-package/部署说明.txt`。

### 4.2 登录与权限
`POST /api/auth/login`（`auth.py:26`）→ 失败计数/锁定 → 下发 HttpOnly 会话 Cookie → `GET /api/auth/me` 返回角色与 `must_change_password` → 前端 `Protected`（`App.tsx:14-22`）拦截未改密用户 → 管理员菜单在 `AppLayout.tsx:44-49` 与 `AdminOnly` 双重控制，后端再以 `require_admin` 兜底。

### 4.3 台账浏览、筛选与就地编辑
`GET /api/meta` 取列元数据/默认可见列/图表配置 → `POST /api/sheets/{sheet}/query`（分页、排序、`filters` 协议、聚合）→ `WorkbookGrid` 渲染（`projects` 一次性拉 5000 条、`fb` 保留分页，见 `WorkbookPage.tsx:98-101`）→ 双击进入编辑 → `PATCH /api/sheets/{sheet}/{id}` 带 `version` 乐观锁 → 冲突返回 409 → 派生列由 `derived.compute_row` 重算 → 同事务写审计。

### 4.4 开票/回款明细维护
打开记录抽屉 → `GET/POST /api/sheets/...` 与 `routers/ledger.py` 操作 `project_ledger`（type=invoice/payment）→ `_recalc_project_totals`（`ledger.py:34`）回写项目级总开票/总回款 → 明细超出模板列数时进 `ledger_extra` JSON（`models.py:30`）。

### 4.5 Excel 导入（含冲突与回滚）
上传 → `POST /api/excel/import/analyze`：三表解析、表头映射、行级校验、库内冲突、批注提取，返回 job_id + 预览统计 + 错误明细 CSV → `POST /api/excel/import/execute`：执行前自动备份 → 单事务写入（`merge` 主键 upsert / `replace` 整表替换，`multi` 强制整表替换，`excel_import.py:317`）→ 审计。
实测：`import_jobs` 5 条、`IMPORT` 12 次、备份中 7 份 `pre_import` 快照，说明该链路被反复使用。

### 4.6 Excel 导出
`GET /api/excel/export` → 以 `backend/templates/export_template.xlsx` 为基底（`excel_export.py`）→ 逐行写入值并按 `derived` 生成带行号的公式 → 重建条件格式/数据验证/自动筛选 → 回填 991 条批注 → `fullCalcOnLoad` → 自检后返回文件（`数据/exports/` 下已有 6 份导出）。

### 4.7 统计与看板
`/api/stats/*`（overview/group/distribution/yearly/trend/summary）与 `/api/dashboard/*`（summary/filters/ranking）共用同一 `apply_filters`（`records.py:68`）口径 → ECharts 渲染趋势/占比/排名/构成 → 看板合并展示历年统计（`DashboardPage.tsx:370-395`），因此计划中的"历年统计工作表"实际以看板明细表形式落地。

### 4.8 打开项目资料（三通道）
`folder.py` 解析 UNC 路径（H 列规则或手填）→ 白名单前缀校验 → ① 服务器 `os.startfile` ② 下载 `.url` 快捷方式 ③ `projectfolder://` 协议助手（HKCU 注册，VBS 校验根目录）→ 每次操作写审计（实测 21 次）。

### 4.9 备份与恢复
APScheduler 每日 02:30（`backups.py`）→ `wal_checkpoint` + `sqlite3.backup` 原子落盘 → 写 `backups` 表 + 审计 → 按保留天数/份数清理 → 恢复需管理员 + 密码二次确认 + 恢复前自动备份。实测 13 份备份 + 1 次 `BACKUP_CLEANUP`。

### 4.10 AI 自然语言检索
问题进入 → `rules_engine` 规则快路径（0 次模型调用，命中 `rule_fast` 等 8 类规则）→ 未命中则交本地 Ollama 出**结构化查询计划 JSON** → `_validate_plan`（`assistant.py:471`）白名单/字段/值校验 → 复用 `apply_filters` 执行 → 程序生成数字与结论 → 写 `ai_query_logs`。152 条日志中 71 条走规则快路径、15 条走 LLM，失败 2 条。

### 4.11 宜搭数据比对（计划外）
配置 `app_key/secret/token` → `GET /api/yida/overview` → `POST /api/yida/compare`（`yida.COMPARE_SETS` 定义 3 组映射：承接项目登记↔项目总表、开票登记↔总开票、回款登记↔总回款）→ 按字段逐项 diff，最多返回 500 行差异。

---

## 五、需求与文档完整度

### 5.1 现有文档盘点

| 文档 | 位置 | 体量 | 内容评价 |
|---|---|---|---|
| 市场部项目信息管理系统实施计划 | `.trae/documents/…实施计划.md` | 563 行 / 44 KB | **质量最高的一份**：现状实测、6 方案选型、库表设计、接口清单、派生公式口径、实施步骤、测试与验收对照表、假设边界。可当 PRD + 技术方案使用 |
| 存储方案对比与部署说明 | `docs/存储方案对比与部署说明.md` | 11 KB | 面向交付：6 方案对比、部署/账号/权限/日志/导入导出/备份/文件夹/已知限制。**已知限制**一节很有价值 |
| 智能数据检索升级可行性方案 | `docs/智能数据检索升级可行性方案.md` | 26 KB | 方案稿（v1.0，2026-12-12）：6 个硬缺陷定位到行号、DSL v2、语义层、金标集 60 题、分阶段人日 |
| 部署说明（离线包） | `_deploy/mps-package/部署说明.txt` | — | 最终用户安装手册，含默认账号与防火墙命令 |
| 源数据使用说明 | `源数据/说明.txt` | — | 运维说明，写清"只导第一个 xlsx""已有数据不覆盖" |

**文档总量不低**，且都基于实测（行数、批注数、公式差异 0 行等），这在中小项目里属于上游水平。

### 5.2 缺失文档（按项目经理交付物清单）

| 应有文档 | 现状 | 影响 |
|---|---|---|
| README（项目定位/架构/启动/目录） | **无** | 新人接手需先读 563 行计划才能跑起来 |
| 需求文档（带需求编号的 PRD） | 无编号；仅有计划中的叙述与验收对照表 | 无法做需求-任务-测试的双向追溯 |
| 版本记录 / CHANGELOG / 发布说明 | **无**；仅 1 个 "first commit"，0 个 tag | 无法判断"线上是哪一版""改了什么" |
| 原型/界面说明 | 无独立原型；实现即原型 | 需求评审无对照物，UI 变更无留痕 |
| 接口文档 | 依赖 FastAPI 自动 `/docs`，未导出、未入库 | 前后端联调靠读代码 |
| 数据字典（字段中文名/口径/来源） | 隐含在 `meta.py` + 计划第六章 | 业务方无法独立核对口径 |
| 测试报告 / 验收记录 | 无（`docs` 仅"测试方案"，无执行结果） | 交付时无法证明"验证过" |
| 变更记录 / 决策记录（ADR） | 无 | 架构已两次大改（宽表→明细表、加 AI/宜搭），无决策留痕 |
| 用户操作手册 | 仅部署说明，无"怎么用" | 培训依赖口口相传 |

### 5.3 文档与代码漂移清单（逐条可核）

| # | 文档表述 | 代码实际 | 证据 |
|---|---|---|---|
| D1 | 主表 112 列逐列镜像，11 组开票/回款明细列 | 明细迁到 `project_ledger`（4,282 行），宽明细列 AD–BU 与派生列 CM–DH 被 `skip_letters` 跳过，主表实际保留约 50 列 | `meta.py:22-33`、`models.py:153` |
| D2 | 工作簿底部 4 个 sheet 标签页 | 左侧菜单 2 个工作簿 + 看板；`WorkbookTabs.tsx` 未被引用 | `AppLayout.tsx:37-50` |
| D3 | 后端单测 16 项 | 实际 31 个用例 / 5 文件 | `backend/tests/*` |
| D4 | 目录规划含 `routers/settings.py`、`backups.py`、`folder.py` | 合并为单个 `routers/admin.py` | `admin.py` |
| D5 | 可行性方案称 B1–B6 六个硬缺陷"当前存在" | B1（宜搭校验前置）、B3（表名白名单）、B4（`PRAGMA query_only` 污染）在代码中已修复/不存在 | `assistant.py:471-482`、`assistant.py:1958`、全文无 `query_only` |
| D6 | 配置模型为 `deepseek-r1:14b` | 代码默认 `deepseek-r1:8b`，库内设置为 `qwen3.5:9b`，可行性方案写实际跑 `qwen2.5-coder:7b` | `config.py:44`、`assistant.py:44`、DB `settings` |
| D7 | 部署说明称"离线包已含前端构建产物" | 最新 zip 为 2026-11-25，而 12 月新增的 AI/宜搭功能不在包内 | `_deploy/*.zip` 时间戳 vs `ai_query_logs` 起始 2026-12-12 |

> D6 尤其值得注意：**同一个"模型"配置在 3 处有 3 个不同取值**，说明配置项没有单一事实来源，也没有启动校验（可行性方案第 11 节恰好建议过"启动时校验并回写"）。

---

## 六、需求可追溯性

**能追溯的部分（做得不错）：**

- **Excel 行级追溯**：业务表保留 `source_row`（`models.py:32`），可回溯到原表行号；批注按"表 + 主键 + 列字母"落库，主键变更时迁移。
- **运行时操作追溯**：`audit_logs` 记录 user/action/resource/result/detail(JSON)/IP/UA，且库级触发器禁止 UPDATE/DELETE（`models.py:232-241`），实测 16 类动作、324 条记录，"成功的写操作必有日志"这条设计可信。
- **派生口径追溯**：所有派生列集中 `derived.py` 一处定义，写入/导入/导出/重算共用，理论上不会出现"图上是 A、表上是 B"。
- **AI 决策追溯**：`ai_query_logs` 存问题、计划 JSON、来源（rule/llm）、耗时、行数，可复盘"系统怎么理解的"。

**不能追溯的部分（交付短板）：**

- **需求 → 代码**：无需求编号，`docs` 中的验收对照表按"能力"描述，无法反查到具体接口或用例。
- **需求 → 测试**：31 个用例覆盖 `derived`/`export`/`audit`/`security`/`assistant`，但 **`excel_import`、`backups`、`stats`、`dashboard`、`yida`、`folder`、`records` CRUD 均无测试**，而"导入前校验与冲突提示""定时备份与过期清理""多维统计"恰恰是计划里明确要验收的项。
- **变更 → 提交**：只有 1 个提交，任何一行代码都无法回答"何时、因何需求、谁改的"。这是**最严重的一条可追溯性缺口**——它使前面所有追溯能力都停在"当前状态"，而非"演化过程"。
- **缺陷 → 修复**：可行性方案里 B1–B6 有编号，但仓库无 issue/无修复记录，无法确认哪些已修、哪些待修（实测 B1/B3/B4 已修，B2/B5/B6 无法从仓库判定）。

---

## 七、交付成熟度

### 7.1 构建与部署：能跑，但"从源码重装"会失败

- `setup_offline.bat` 依赖 `wheelhouse` 离线装依赖 → 实测 `wheelhouse/` 只有 23 个轮子，**不含 `requests`、`python-docx`**；`requirements.txt` 也没有。
- `main.py:25` 在导入期就加载 `assistant`、`yida`，两者首行 `import requests` → **依赖装完、服务起不来**（本次分析即复现：`ModuleNotFoundError: No module named 'requests'`）。
- `SQLAlchemy==2.0.54` 在公共索引不可解析（索引最高 2.0.51），只有随包的 cp39 Windows 轮子。即"在线安装必失败、离线安装限定 Python 3.9 + Windows"。
- 结论：**当前只支持"用现成 zip 包 + Python 3.9 + Windows"这一条部署路径，且该 zip 包已落后于代码**（D7）。这是交付成熟度里最实际的风险。

### 7.2 测试：红灯

在临时虚拟环境（Python 3.13 + 可解析版本依赖）执行 `pytest tests -q`：

```
4 failed, 27 passed in 5.30s
FAILED tests/test_assistant.py::test_execute_avg_counts_all_rows
FAILED tests/test_assistant.py::test_execute_entity_filter_narrows_result
FAILED tests/test_assistant.py::test_rule_fast_plan_handles_entity_count
FAILED tests/test_assistant.py::test_rule_fast_plan_handles_average
```

失败集中在 `rules_engine` 的年份口径与实体过滤（`今年平均合同额` 未注入 2026 年份筛选、实体筛选未收窄），与 `docs/智能数据检索升级可行性方案.md` 第 2.2 节"时间口径有错""规则路径不稳"的判断一致——**说明该文档记录的问题已部分修复，但回归没跑通**。
（说明：因 `requirements.txt` 不可解析，本次用兼容版本代替，结论对"逻辑是否自洽"有效，对"生产环境版本"仅供参考。）

### 7.3 发布与版本管理：几乎为零

无 tag、无 CHANGELOG、无发布说明；版本号硬编码 `1.0.0`（`main.py:30`、`frontend/package.json:4`）且自首次提交后未变；打包脚本 `build_package.ps1` 只用时间戳命名 zip，无版本号、无变更摘要。**当前无法用版本号回答"生产环境跑的是哪一版"**。

### 7.4 运维：设计到位，证据充分

备份 13 份（自动 / 手动 / 导入前 / 迁移前四类）、`migration_log.txt`、`data/logs/app.log`、`server.log` 说明运维面有意识；`start_hidden.vbs` + `install_autostart.bat` 支持后台常驻与开机自启；`stop.bat`、`uninstall_autostart.bat` 配套完整。这一块是交付成熟度的加分项。

### 7.5 安全：审计与权限扎实，密钥管理不过关

| 项 | 现状 |
|---|---|
| 口令与会话 | PBKDF2-HMAC-SHA256 26 万次 + 随机盐；会话仅存 SHA-256 哈希；改密吊销；失败锁定（`security.py`） |
| 审计不可篡改 | 库级触发器（实测 UPDATE/DELETE 均被 ABORT，`tests/test_audit.py` 3 用例通过） |
| CSRF | 写操作强制 `X-Requested-With` + Origin/Host 同源（`main.py:49-59`） |
| 路径安全 | 打开文件夹前做允许根前缀校验，防目录穿越（`folder.py`） |
| **密钥管理** | **宜搭 `app_secret`、`system_token` 明文存于 `settings` 表，且 `app.db` 已入库** → 随 Git 历史分发 |
| **默认口令** | `admin / Admin@123456` 写在 3 份文档与 `bootstrap.py` 种子逻辑中（首次登录强制改密，风险可接受，但需在交付说明中标注必须改） |
| 个人/商业数据 | 2702 条项目（含发包单位、合同额）与 991 条批注已随库入库 |

### 7.6 仓库卫生：不达标

| 指标 | 实测 | 判定 |
|---|---|---|
| 跟踪文件数 | 22,314 | 极高（正常应 < 300） |
| `.git` 体积 | 396 MB（单包 392 MiB） | 克隆/推送成本高 |
| 入库的构建产物 | `frontend/node_modules/**`（2 万+ 文件）、`__pycache__/**`（含 3.9 与 3.13 双份 pyc） | 应忽略 |
| 入库的发布物 | `_deploy/*.zip` 12 个（约 800 MB）、`_deploy/env/*.msi/.exe`（61 MB） | 应走制品库/网盘 |
| 入库的运行数据 | `backend/data/app.db` + `-wal`/`-shm` + 13 份备份 + imports/exports/logs + `marketplace.db` + 诊断脚本 `_diag.py`/`_test_dash.py`/`o.log`/`e.log` | 应忽略 |
| 锁文件 | `~$①项目统计总表 的副本.xlsx`（Excel 临时锁文件） | 应忽略 |

---

## 八、缺口与风险清单

### P0（阻断交付 / 需立即处置）

| # | 缺口/风险 | 证据 | 影响 |
|---|---|---|---|
| P0-1 | **宜搭密钥明文入库并进入 Git** | `settings` 表含 `yida_app_secret`/`yida_system_token`；`backend/data/app.db` 被跟踪 | 任何拿到仓库/历史的人可用该凭证读取企业宜搭数据；**需立即轮换密钥** |
| P0-2 | **依赖清单不完整导致新装即失败** | `requirements.txt` 缺 `requests`、`python-docx`；`wheelhouse` 同样缺失；`assistant.py:17`、`yida.py:16`、`assistant.py:2667` | 换机器/灾备重建时服务无法启动，只能复制旧环境 |
| P0-3 | **业务数据与凭据随代码库分发** | `backend/data/**` 22k 文件中含 db/备份/导入导出/日志 | 数据泄露面扩大；仓库无法对外共享或开源 |
| P0-4 | **无版本记录 + 部署包落后于代码** | 1 个提交、0 tag、最新 zip 2026-11-25 vs 代码含 12-12 上线的 AI 功能 | 线上故障无法回滚到"已知好版本"，变更不可审计 |

### P1（影响可用性/可维护性）

| # | 缺口/风险 | 证据 | 影响 |
|---|---|---|---|
| P1-1 | 多子项合同表无前端入口 | `AppLayout.tsx:37-50` 仅 2 个工作簿；`meta.py:47-58` 已定义该表 | 68 行数据只能靠导入导出维护，功能"做了但用不上" |
| P1-2 | 测试红灯 + 覆盖缺口 | 4 failed；`excel_import`/`backups`/`stats`/`yida`/`folder`/CRUD 无测试 | 改动风险高，回归无护栏 |
| P1-3 | 文档与实现脱节（D1–D7） | 见 5.3 | 新人按文档理解会得出错误结论（如"112 列"） |
| P1-4 | 死代码残留 | `WorkbookTabs.tsx`、`SheetSummaryPanel.tsx` 未被引用；`docs` 目录规划中的 `settings.py/backups.py/folder.py` 已合并 | 维护者误判架构 |
| P1-5 | 配置项无单一事实来源 | 模型名 3 处不一致（`config.py:44`、`assistant.py:44`、DB） | AI 行为不可预期，排障困难 |
| P1-6 | 仓库体积/克隆成本 | 396 MB、22k 文件 | CI/协作/备份成本高 |
| P1-7 | 前端无任何测试与 lint 配置 | `frontend/` 无 eslint、`package.json` 无 test 脚本 | UI 回归靠人工，改动易引入回归 |

### P2（体验与规范）

| # | 缺口/风险 | 证据 |
|---|---|---|
| P2-1 | 审计页工作表中文名写错 | `AuditLogsPage.tsx:38`：`fb: '发布管理表'`、`multi: '多项目表'`，与系统内"FB-技术服务统计/多子项合同统计表"不一致 |
| P2-2 | `projects` 前端一次拉 5000 条 | `WorkbookPage.tsx:98-101`，与计划"服务端分页 + 虚拟滚动"的性能承诺有偏离，数据增长后有卡顿风险 |
| P2-3 | `assistant.py` 2,726 行单文件 | 规则/校验/执行/叙述/报告混在一处，改动耦合度高 |
| P2-4 | 无 README / 无目录说明 | 根目录无任何说明文件 |
| P2-5 | 计划外模块无需求文档 | AI 检索、宜搭比对均无 PRD，仅有一份"可行性方案"（且已部分过期） |

---

## 九、改进建议（按优先级，可直接排期）

### 第一阶段：止血（建议 1–2 天内完成，先做 P0）

1. **轮换宜搭凭证**：在宜搭后台重置 `app_secret` 与 `system_token`，同时清理 `settings` 表中的旧值；此后密钥只允许存环境变量或独立配置文件。
2. **补齐依赖**：`requirements.txt` 增加 `requests`、`python-docx`（并核对 `_deploy/wheelhouse` 补两个轮子），把 `SQLAlchemy` 改为可解析的版本（如 `2.0.51`）或明确"仅随 wheelhouse 离线安装"。
3. **加 `.gitignore` 并剥离产物**：至少忽略 `frontend/node_modules/`、`**/__pycache__/`、`backend/data/`（db/backups/imports/exports/logs）、`_deploy/*.zip`、`_deploy/env/`、`~$*`；随后用 `git rm -r --cached` 清理索引，并**重建历史或换新仓库**（已泄露的密钥必须视为永久泄露）。
4. **建立版本基线**：补 `CHANGELOG.md` 与 tag（如 `v1.0.0-20261216`），在 `main.py`/`package.json` 统一版本号；重跑 `build_package.ps1` 产出与当前代码一致的部署包，并在包内写"源码 commit + 构建时间"。

### 第二阶段：补齐闭环（1 周内）

5. **打通多子项表入口**：`AppLayout.tsx` 增 `多子项合同统计表` 菜单 + `WorkbookPage sheetKey="multi"` 路由（后端已就绪，工作量极小）。
6. **修绿测试并补关键覆盖**：先修 4 个失败用例（年份注入、实体过滤收窄）；再补 `excel_import`（校验/冲突/replace）、`backups`（生成/清理/恢复）、`stats`（分组/年度口径）、`records` CRUD 的用例；把 `pytest` 写入 `setup.bat` 之后的固定步骤，作为发布门禁。
7. **补最小文档集**：README（定位/架构图/目录/启动/默认账号/测试命令）、数据字典（由 `meta.py` 导出为 md 更省成本）、接口清单（FastAPI 导出 OpenAPI 存 `docs/openapi.json`）。
8. **清理死代码与错文案**：删除 `WorkbookTabs.tsx`、`SheetSummaryPanel.tsx` 或将其接入；修正 `AuditLogsPage.tsx:38` 的中文名。

### 第三阶段：可管理（2–4 周）

9. **文档对齐代码**：在实施计划与部署说明中标注"已过时章节"，把 D1–D7 逐条更正；为 AI 检索、宜搭比对各补一页需求说明（目标/边界/验收标准），使计划外模块纳入范围管理。
10. **需求编号化**：给 `docs` 验收对照表的每条能力编号（如 `REQ-LEDGER-01`），在接口注释与测试用例名中引用，形成"需求→接口→用例"三向追溯。
11. **配置单一化**：模型名/UNC 根/备份策略统一由 `settings` 表驱动，代码只留默认值常量，并在 `/api/assistant/status` 返回"实际生效模型"。
12. **拆分 `assistant.py`**：按 `plan/validate/execute/narrate/report` 拆模块，为后续替换模型或测试留出接缝。

### 建议的验收口径（供下一版使用）

- 全新 Windows + Python 3.9 机器，仅用仓库内文件执行 `setup_offline.bat` → `start.bat`，能登录并看到 2702/766/68 条数据；
- `pytest tests -q` 全绿，且新增导入/备份/统计用例；
- 仓库克隆体积 < 20 MB，跟踪文件 < 500；
- `GET /api/health` 返回版本号与构建 commit；
- 3 张可编辑表在前端全部可进入、可编辑、可导出。

---

## 十、附录：本次分析的关键观测

### 10.1 目录结构（去除依赖与产物后的实际源码）

```
backend/app/                 # 22 个模块 + 11 个 router
  assistant.py 2726 / yida.py 593 / rules_engine.py 485 / meta.py 426
  excel_import.py 407 / excel_export.py 321 / derived.py 278 / folder.py 358
  models.py 262 / backups.py 165 / security.py 121 / cli.py 113 / main.py 111
backend/tests/               # 5 个文件 / 31 个用例
frontend/src/                # 9 页面 + 20 组件
  pages/WorkbookPage 406 / DashboardPage 405 / YidaComparePage 376
  components/RecordDrawer 763 / WorkbookGrid 277 / AiAssistantWidget 368
docs/                        # 2 份（存储方案+部署说明、AI 检索可行性）
.trae/documents/             # 1 份（563 行实施计划）
_deploy/                     # 离线包 + wheelhouse + 12 个历史 zip + 安装器
```

### 10.2 实测命令与结果

| 验证项 | 命令 | 结果 |
|---|---|---|
| 分支/提交 | `git rev-parse --abbrev-ref HEAD` / `git log --oneline` | `trae/agent-2c9b65af9429a6a8`；`f79cd3ab first commit` |
| 提交数/tag | `git rev-list --count HEAD` / `git tag` | 1 / 0 |
| 仓库体积 | `du -sh .git`、`git count-objects -vH` | 396 MB，pack 392.05 MiB |
| 跟踪文件 | `git ls-files \| wc -l` | 22,314 |
| 数据量 | 只读查询 `app.db` | 2702 / 766 / 68 / 4282 / 991 / 324 / 152 |
| 依赖完整性 | `pip install -r backend/requirements.txt` | `SQLAlchemy==2.0.54` 无匹配版本（索引最高 2.0.51） |
| 测试 | `pytest tests -q` | 4 failed, 27 passed |
| 前端构建 | `package.json` scripts | 仅 `dev/build/preview`，无 test/lint |

### 10.3 说明与局限

- 后端依赖无法按 `requirements.txt` 解析，本次使用兼容版本（FastAPI 0.141.1 / SQLAlchemy 2.0.51）运行测试，因此测试结论反映"代码逻辑自洽性"，不代表生产环境（Python 3.9 + 指定版本）的真实结果。
- 数据库仅做只读统计；运行测试后已将工作区还原，`git status` 干净，未修改仓库任何被跟踪文件。
- 未启动服务做浏览器端验证，前端结论来自源码与路由配置；系统在 2026-11 至 12 月有真实审计记录，可作为"已实际使用"的旁证。
