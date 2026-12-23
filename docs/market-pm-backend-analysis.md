# market-pm 后端代码分析（后端开发视角）

> 分析对象：仓库 `market-pm`（本地检出目录 `/workspace/market-pm-v18t3trh`）
> 当前分支：`trae/agent-e2a173e769e9b30e`
> 最近提交：`dee07443be7b7879deedf8aecc2f1589c722e16f` — "feat: update workspace"，作者 `traeagent`，2026-12-22 15:34:05 +0800。该提交是**无父提交的工作区快照提交**（仓库原有历史被环境重写保留为本地分支 `main`）。
> 原始提交（`main`，与 `origin/main` 同步）：`f79cd3abb1d77c2129642a972bfe31049c6449ea` — "first commit"，作者 `l921794464 <921794464@qq.com>`，2026-12-22 14:09:05 +0800
> `git diff main HEAD` 结果：**代码零差异**，仅 `backend/data/app.db` 二进制内容不同（WAL checkpoint）并删除了 `app.db-shm`/`app.db-wal`。因此下文所有代码结论对两个提交同时成立。
> 工作区状态：`git status` 干净
>
> **验证方式说明**：本机 Python 环境未安装 fastapi/sqlalchemy（`ModuleNotFoundError: No module named 'fastapi'`），仓库自带的 `_deploy/wheelhouse` 是 `cp39-win_amd64` 轮子，无法在 Linux 侧安装，因此**本次分析全部基于静态阅读，未启动服务、未跑 pytest**。文中标明"需验证"的条目录自代码推理，未做运行时确认。

---

## 0. 仓库实况概览

| 项 | 实际情况 |
| --- | --- |
| 后端语言/框架 | Python + FastAPI 0.128.8，SQLAlchemy 2.0.54（**Core `Table` 风格，无 ORM 模型类**） |
| 后端代码量 | `backend/` 下 Python 约 9,135 行（含测试约 380 行） |
| 单体规模 | `app/assistant.py` **2,726 行**，占了近 1/3 |
| 服务形态 | 单进程 uvicorn（`backend/run.py:33`，`workers=1`），进程内 APScheduler 定时备份 |
| 前端 | `frontend/`（Vite + React/TS），构建产物 `frontend/dist` 由后端挂载为 SPA |
| 数据库 | 单文件 SQLite `backend/data/app.db`（WAL 模式） |
| 仓库污染 | 已跟踪 **22,314** 个文件，其中 `frontend/node_modules/` **21,997** 个；`backend/data/` 下 46 个（含数据库与备份）；`.git` 目录 **396MB**；`_deploy/` **999MB**（含 13 个 69–71MB 的 zip 包与一份 `backend/` 完整副本）|
| 版本控制卫生 | **没有 `.gitignore`** |

`_deploy/mps-package/backend/` 是 `backend/` 的整份拷贝（可直接对比出过期分叉），`backend/marketplace.db` 在代码中**无任何引用**（`grep marketplace.db` 无命中），属于遗留文件。

---

## 1. 技术栈与框架

`backend/requirements.txt` 全部精确锁版本：

```
fastapi==0.128.8      uvicorn==0.39.0     SQLAlchemy==2.0.54
openpyxl==3.1.5       APScheduler==3.11.3 pydantic==2.13.5
python-multipart==0.0.20
```

隐性依赖（`requirements.txt` 未声明但从代码 import 得到，靠 wheelhouse 凑齐）：

- `requests`（`app/assistant.py:160`、`app/yida.py:58`，调用本地 Ollama 与钉钉开放平台）
- `pytest`（`backend/tests/`，但没进 requirements，也没有 dev-requirements）

框架用法要点：

- **无 ORM 实体**：全部用 `sqlalchemy.Table` + `metadata` + `select()/insert()` 表达式（`app/models.py:42-165`），业务表甚至是**运行时按 Excel 表头动态生成**（`app/models.py:20-39`、`app/meta.py:213-349`）。
- **同步路由为主**：几乎全部 `def`（非 `async def`），由 Starlette 线程池执行；唯一 `async` 的是 `excel.py:24` 的文件上传。
- **无中间件栈以外的横切能力**：只有 `GZipMiddleware`（`main.py:31`）和一个手写 CSRF 校验中间件（`main.py:49-59`），没有 CORS（同源部署）、没有限流、没有统一异常处理、没有请求 ID。
- 生命周期用**已废弃**的 `@app.on_event("startup"/"shutdown")`（`main.py:62-84`），未迁移到 `lifespan`。
- 部署是 Windows 本机脚本（`start.bat`、`setup.bat`、`install_autostart.bat`、`build_package.ps1`），不是容器化；`app/folder.py:139-142` 用 `os.startfile()`，`folder.py:166-326` 内嵌 VBScript，**强绑定 Windows**。

**评价**：技术选型（FastAPI + SQLite + 单进程）对一个内网、十人级、读多写少的部门台账系统是合理的，几乎没有运维负担。代价是"用 Excel 表头当 schema"这一层元数据驱动的设计，把数据库结构、校验规则、导入导出、统计口径全部耦合进 `meta.py`，成为后续维护成本的主要来源。

---

## 2. 分层与模块结构

### 2.1 实际分层

```
main.py            应用装配：中间件、startup（建表 + seed + 清理）、路由注册、SPA 静态兜底
  └── routers/     11 个 APIRouter，共 55 个端点 —— 业务逻辑主要写在这一层
        auth / users / records / stats / dashboard / excel / audit / admin / yida / assistant / ledger
  └── 领域/工具模块（被 routers 直接 import，无 service 层）
        meta.py          Excel 模板 → 字段元数据（字段名/表头/类型/分组/指标/维度/图表），带 JSON 磁盘缓存
        derived.py       派生列计算（开票/回款合计、尾款、开票未回款、产值分摊、资料路径）
        rules_engine.py  自然语言 → 查询计划的确定性规则引擎（485 行）
        assistant.py     自然语言检索主体：规则 + LLM 计划 + SQL 直生成 + 报告生成（2,726 行）
        yida.py          钉钉宜搭只读拉取与交叉比对（593 行）
        excel_import.py  导入解析/校验/落库（407 行）  excel_export.py  导出与公式重建（321 行）
        folder.py        UNC 路径解析、允许目录校验、打开助手安装包（358 行）
        backups.py       备份/清理/恢复 + APScheduler 定时任务
        security.py      PBKDF2 口令、会话 Cookie、require_user/require_admin
        bootstrap.py     首次启动 seed 管理员
        audit.py         审计写入与字段 diff
        cli.py           bootstrap / verify / backup 三个离线子命令
```

### 2.2 结构性问题

1. **没有 service/repository 层**：路由函数里直接写 SQL 表达式、算派生列、写审计、提交事务。例如 `records.py:268-307` 的 `update_record` 承担了：乐观锁校验、字段白名单、类型转换、明细规范化、派生列重算、主键变更时的关联数据迁移、审计 diff、提交。
2. **业务规则三处重复**：
   - `derived.compute_projects`（`derived.py:155-217`）
   - `ledger._recalc_project_totals`（`ledger.py:34-58`，只重算 c_n/c_o/c_p/c_q/c_r）
   - `excel_import._recalc_project`（`excel_import.py:295-315`，与上者几乎逐行相同）
   三份实现口径一旦漂移，主表缓存列与明细就会不一致。
3. **`assistant.py` 是事实上的巨石**：路由 → 意图判定（关键词闸门、闲聊、追问、报告、复杂查询 5 个分支）→ 计划校验 → 执行 → 结论撰写 → 报告 docx 生成 → SQL 生成与执行，全部在一个文件里。它已经不能被"读懂一遍"改对。
4. **`main.py` 的 SPA 兜底路由与 API 混在同一命名空间**：`@app.get("/{full_path:path}")`（`main.py:100-107`），既要把 `/assets/*` 交给静态目录，又要保证 `/api/*` 返回 404 JSON，还要服务任意静态文件。
5. **同一份代码在仓库里有两份**：`backend/` 与 `_deploy/mps-package/backend/`，没有任何同步机制。

---

## 3. 接口清单与契约

### 3.1 通用约定（从代码归纳，非文档）

- **前缀**：全部 `/api/*`，无版本号（无 `/v1`）。
- **鉴权**：HttpOnly Cookie `mps_session`（`security.py:15,72-76`），会话 12 小时（`config.py:20`）。
- **写请求强制头**：`POST/PUT/PATCH/DELETE` 且路径以 `/api/` 开头时必须带 `X-Requested-With: XMLHttpRequest`，否则 400「非法请求来源」；带 `Origin` 时要求同源，否则 403（`main.py:49-59`）。
- **错误格式**：FastAPI 默认 `{"detail": "中文提示"}`；参数校验错误是 422 + pydantic 结构。**没有统一错误码**（业务错误码缺失，只有 HTTP 状态码：400/401/403/404/409/423/500）。
- **分页**：`{page, page_size}` → `{items, total, page, page_size}`（`records.py:131-179`、`audit.py:58-70`），`page_size` 在代码里各自截断（records 上限 5000、audit 上限 200）。
- **并发控制**：仅 `PATCH /api/sheets/{sheet}/{id}` 用请求体 `version` 做乐观锁（409），见 3.4 的问题说明。
- **幂等**：无。导入、备份、恢复、批量删除都没有幂等键。
- **OpenAPI**：未关闭（`main.py:30` 只设 title/version），`/docs`、`/redoc`、`/openapi.json` 对内网默认开放。

### 3.2 端点总表（55 个）

鉴权列：`公开` / `登录`（`require_user`）/ `管理员`（`require_admin`）/ **`无`**（无任何依赖）

| 模块 | 方法 & 路径 | 鉴权 | 说明 |
| --- | --- | --- | --- |
| auth | POST `/api/auth/login` | 公开 | 用户名口令登录，5 次失败锁 15 分钟 |
| auth | POST `/api/auth/logout` | 登录 | 删会话 + 清 Cookie |
| auth | GET `/api/auth/me` | 登录 | 当前用户公开字段 |
| auth | POST `/api/auth/change-password` | 登录 | 旧密码校验 + 强度校验（≥8 位且含字母数字） |
| users | GET `/api/users` | 管理员 | 用户列表（不含口令散列） |
| users | POST `/api/users` | 管理员 | 新建，强制 `must_change_password=True` |
| users | PATCH `/api/users/{uid}` | 管理员 | 改角色/停用/重置口令，保护"最后一个管理员" |
| records | GET `/api/meta` | 登录 | 返回全部表的字段元数据 + 当前角色 |
| records | POST `/api/sheets/{sheet_key}/query` | 登录 | 分页查询 + 服务端聚合（`aggregates`） |
| records | GET `/api/sheets/{sheet_key}/distinct?column=` | 登录 | 去重值（上限 500） |
| records | GET `/api/sheets/{sheet_key}/exists?field=&value=` | 登录 | 唯一性预检 |
| records | GET `/api/sheets/{sheet_key}/{rid}` | 登录 | 单条 + 批注 + 最近 20 条审计 |
| records | POST `/api/sheets/{sheet_key}` | 登录 | 新建（校验编号/名称非空、编号唯一） |
| records | PATCH `/api/sheets/{sheet_key}/{rid}` | 登录 | 更新（`version` 乐观锁、重算派生列、迁移批注） |
| records | DELETE `/api/sheets/{sheet_key}/{rid}` | 管理员 | 删除单条 + 删批注（**不删明细**，见 4.3） |
| records | POST `/api/sheets/{sheet_key}/bulk-delete` | 管理员 | 循环调同逻辑，返回删除数 |
| records | POST `/api/sheets/{sheet_key}/recalculate` | 管理员 | 全表重算派生列（逐行 UPDATE） |
| stats | GET `/api/stats/overview` | 登录 | 单表指标合计 |
| stats | POST `/api/stats/group` | 登录 | 最多 2 维分组 + 指标（内存排序取 top_n） |
| stats | POST `/api/stats/distribution` | 登录 | 维度分布 + "其他"归并 |
| stats | GET `/api/stats/yearly` | 登录 | 历年汇总（**全量入内存计算**） |
| stats | GET `/api/stats/trend` | 登录 | 按年趋势 |
| stats | POST `/api/stats/summary` | 登录 | KPI + 图表配置一次返回 |
| dashboard | GET `/api/dashboard/summary` | 登录 | 11 个 KPI + 按月开票/回款 |
| dashboard | GET `/api/dashboard/filters` | 登录 | 甲方/部门/年份候选值 |
| dashboard | GET `/api/dashboard/ranking` | 登录 | 按甲方维度排名（contract/market/invoice/payment） |
| excel | POST `/api/excel/import/analyze` | 登录 | 上传 xlsx（≤50MB）→ 解析 + 差异统计，落 `import_jobs` |
| excel | POST `/api/excel/import/execute` | 登录 | 按 `job_id` 执行导入（merge/replace × overwrite/skip），先整库备份 |
| excel | GET `/api/excel/import/{job_id}/errors` | 登录 | 错误明细 CSV |
| excel | GET `/api/excel/export` | 登录 | 全量导出 xlsx（生成落盘后 FileResponse） |
| audit | POST `/api/audit/query` | 登录 | 审计分页查询（**所有登录用户可查全量**） |
| audit | GET `/api/audit/record/{sheet_key}/{rid}` | 登录 | 单条记录的操作历史（上限 50） |
| audit | GET `/api/audit/export` | 登录 | 审计导出 xlsx（上限 5 万行，全内存） |
| admin | GET `/api/settings` | 管理员 | **明文返回全部设置（含宜搭 secret/token）** |
| admin | PATCH `/api/settings` | 管理员 | 改设置；`unc_root` 变更时批量同步所有 `c_i` |
| admin | GET `/api/backups` | 管理员 | 备份列表 |
| admin | POST `/api/backups/run` | 管理员 | 立即备份（在线 backup API） |
| admin | DELETE `/api/backups/{bid}` | 管理员 | 删备份（文件 + 记录） |
| admin | POST `/api/backups/{bid}/restore` | 管理员 | 恢复（需再次输入口令，先自动备份 pre_restore） |
| admin | GET `/api/folder/path/{sheet_key}/{rid}` | 登录 | 返回资料路径、是否存在、是否在允许根内 |
| admin | POST `/api/folder/open/{sheet_key}/{rid}` | 登录 | **服务器端** `os.startfile` 打开资源管理器 |
| admin | GET `/api/folder/shortcut/{sheet_key}/{rid}` | 登录 | 下载 `.url` 快捷方式 |
| admin | GET `/api/folder/assistant` | 登录 | 下载"打开助手"安装包（生成 zip 含 bat/vbs） |
| yida | GET `/api/yida/overview` | 登录 | 配置状态 + 本地计数（不返回密钥） |
| yida | GET `/api/yida/config` | 管理员 | 配置回显（secret/token 掩码） |
| yida | PUT `/api/yida/config` | 管理员 | 保存配置（掩码值不回写） |
| yida | POST `/api/yida/test` | **登录** | 用服务端保存的凭据测试连接 |
| yida | POST `/api/yida/compare` | **登录** | 拉取宜搭并做单元格级比对 |
| assistant | GET `/api/assistant/status` | 登录 | Ollama 在线状态/模型 |
| assistant | POST `/api/assistant/ask` | 登录 | 自然语言查询（≤300 字），返回表格 + 结论文本 |
| assistant | POST `/api/assistant/chat-stream` | 登录 | SSE 流式对话（先查库再让模型总结） |
| assistant | POST `/api/assistant/report` | 登录 | 生成 docx 报告（**当前必然 500，见 3.4**） |
| ledger | GET `/api/projects/{project_id}/ledger` | **无** | 开票/回款明细列表 |
| ledger | POST `/api/projects/{project_id}/ledger` | **无** | 新增明细并重算主表 |
| ledger | DELETE `/api/projects/ledger/{ledger_id}` | **无** | 删除明细并重算主表 |

### 3.3 关键契约（摘自代码）

`POST /api/sheets/{sheet_key}/query`

```jsonc
// 请求
{ "page": 1, "page_size": 5000, "fields": ["c_a","c_d"],
  "sort": "c_a", "order": "desc",
  "filters": [{"key":"c_l","op":"eq","value":2026},
              {"key":"c_e","op":"contains","value":"水利"}],
  "keyword": "水利 设计" }
// 响应
{ "items": [{"c_a":"...","c_d":"...","id":1,"version":3}],
  "total": 2702, "page": 1, "page_size": 5000,
  "aggregates": {"c_k": 12345.0} }
```

- `op` 支持：`eq/ne/contains/in/gte/lte/between/empty/not_empty`（`records.py:68-98`）；**未知字段被静默忽略**，未知 `op` 也只被忽略，不报错（契约对调用方过宽）。
- `fields` 白名单过滤（`records.py:48-50`），永远追加 `id` 与 `version`。
- 不传 `sort` 时强制按主键列**降序**（`records.py:150-158`）。

`PATCH /api/sheets/{sheet_key}/{rid}`

```jsonc
// 请求体即"字段→值"扁平对象 + 可选 version
{ "c_d": "新名称", "c_k": 120000, "ledger_extra": [{"invoice_amount": 1000}], "version": 3 }
// 响应
{ "id": 12, "version": 4 }
```

- 冲突：`version` 不匹配 → 409「数据已被其他用户修改，请刷新后重试」。
- 编号（`c_a`）变更时把 `cell_comments.record_key` 一起迁移（`records.py:288-298`）。

`POST /api/auth/login` 响应：`{id, username, display_name, role, must_change_password}` + Set-Cookie。

### 3.4 契约层问题（含 2 个确定性 Bug）

1. **`POST /api/assistant/report` 必定 500（NameError）**：`routers/assistant.py:202` 用了 `Response(...)`，但该文件只 import 了 `StreamingResponse`（`routers/assistant.py:6`），`Response` 从未导入。请求进入后必然抛 `NameError: name 'Response' is not defined`。（静态确认，未运行）
2. **`POST /api/sheets/...` 的 409 与 500 边界不稳**：唯一索引 `ux_projects_code` / `ux_fb_code`（`models.py:221-222`）在 DB 层兜底，但并发下应用层预检（`records.py:251-253`）通过后 insert 会抛 `IntegrityError`，而路由内没有捕获 → 返回 500 而不是 409。
3. **`multi` 表没有唯一索引**（`models.py:221-228` 只为 projects/fb 建了 `ux_*`），`_existing_keys` 对 multi 直接返回空集（`excel_import.py:189-194`），导入统计恒为"全部新增"。
4. **`version` 乐观锁存在 TOCTOU**：读取校验与 UPDATE 分离，UPDATE 的 WHERE 只带 `id`（`records.py:300`），两个并发请求都能通过 version 检查后互相覆盖。建议 `UPDATE ... WHERE id=:id AND version=:old` 并检查 `rowcount`。
5. **`/api/audit/query` 的 `date_to` 少算一整天（确定性 Bug）**：`audit.py:47` 用 `created_at <= date_to + " 23:59:59"`，但 `created_at` 实际写成 `YYYY-MM-DDTHH:MM:SS`（`audit.py:33`，带 `T`）。字符串比较中 `'T'(0x54) > ' '(0x20)`，导致 `date_to` 当天的记录**全部被排除**（不只是末日）。应统一日期格式（或改为 `< next_day 00:00:00`）。
6. **无 API 版本、无错误码体系**：前端只能靠中文 `detail` 文案判断语义，文案一改就断。
7. **`/api/yida/test`、`/api/yida/compare` 只要"登录"即可**调用服务端保存的第三方凭据（`routers/yida.py:101-121`），与"配置管理属管理员"的边界不一致。
8. **命名不一致**：明细接口挂在 `/api/projects/...`（`ledger.py:13`），而其余全部走 `/api/sheets/...`；删除路径是 `/api/projects/ledger/{id}`（不嵌 `project_id`），与同文件另两个端点的层级不一致。

---

## 4. 数据模型与数据库设计

### 4.1 表结构（`app/models.py`）

| 表 | 作用 | 主键 | 关键点 |
| --- | --- | --- | --- |
| `projects` | 项目统计总表 | `id` 自增 | **动态列** `c_a`…`c_dh`，含部分跳过的空列 |
| `fb_services` | FB-技术服务统计 | `id` | 动态列 + `ledger_extra`(JSON 文本) |
| `multi_contracts` | 多子项合同统计 | `id` | 动态列 + `ledger_extra` |
| `project_ledger` | 开票/回款明细 | `id` | `project_id`、`type`(invoice/payment)、`amount`、`occurred_at`、`year` |
| `users` | 账号 | `id` | `password_hash`(PBKDF2)、`role`、`failed_attempts`、`locked_until` |
| `sessions` | 会话 | `token_hash` | 只存 SHA-256(token)，12h 过期，含 ip/ua |
| `audit_logs` | 审计 | `id` | **append-only 触发器**，4 个索引 |
| `ai_query_logs` | 问数日志 | `id` | 记录 plan_json / 是否降级 / 耗时 / 模型 |
| `cell_comments` | 单元格批注 | `id` | 三列联合唯一 |
| `settings` | KV 配置 | `key` | **明文存第三方 secret/token** |
| `backups` | 备份元数据 | `id` | 文件路径、大小、kind |
| `import_jobs` | 导入任务 | `id`(uuid hex) | `stored_path` 指向 `data/imports/*.xlsx` |

### 4.2 动态列设计的代价

字段名是 `c_{列字母小写}`（`meta.py:225`），语义只存在于 `meta_cache.json` 与 Excel 表头里。由此带来：

- **可读性**：SQL/日志/审计里看到的都是 `c_bz`、`c_q`，排障必须同时打开 meta。`dashboard.py:1-12` 不得不用一整段注释解释每个字段的业务含义，`stats.py:229` 用硬编码 `KEEP_FIELDS = ["c_a","c_b",...]` 剪裁列。
- **类型靠猜**：`_detect_type` 用表头关键字与数字格式判断 `number/year/date/text`（`meta.py:201-210`），判断错就整列类型错（`date` 实际存 `String(24)`）。
- **结构漂移只能靠启动时 ALTER**：`_migrate_business_columns` 用 `PRAGMA table_info` 探测后 `ALTER TABLE ... ADD/DROP COLUMN`（`models.py:185-203`），异常被 `except: pass` 吞掉（`models.py:199-203`）。**没有 Alembic，没有版本表，不可回滚**。
- **所有时间都是字符串**：`created_at/updated_at/expires_at/occurred_at` 全是 `String(30)` ISO 文本，比较靠字典序 —— 这正是 3.4(5) 审计日期 Bug 的根因；也无法用 SQLite 的 `datetime()` 做索引友好计算。

### 4.3 一致性与完整性

1. **没有外键**：`project_ledger.project_id` 无 FK 约束（`models.py:153-165`），而连接又打开了 `PRAGMA foreign_keys=ON`（`db.py:28`，形同虚设）。
2. **删除项目不删明细 → 孤儿数据**：`records.py:310-323` 的 `delete_record` 只删主表行与批注，`bulk_delete`（`records.py:326-344`）同样不删 `project_ledger`。2702 个项目 / 4282 条明细的库一旦批量删项目，明细与统计口径都会残留。
3. **主表缓存列 × 明细表双写**：`projects.c_n/c_o/c_p` 是 `project_ledger` 的汇总缓存，靠三条代码路径维护（`derived.py:155-217`、`ledger.py:34-58`、`excel_import.py:295-315`）。同时 `/api/dashboard/*` 直接用明细表算（`dashboard.py:104-137`），`/api/sheets/.../query` 的 `aggregates` 用缓存列算（`records.py:165-178`）——**同一指标两条口径**，重算失败或漏算就会让看板和列表对不上。
4. **批注与编号强耦合**：`cell_comments` 用 `record_key`（项目编号）而非 `project_id` 关联，编号可改（`records.py:288-298` 手工迁移），也可被导入覆盖（`excel_import.py:372-376` 先删后插）。改编号/导入即可能丢批注。
5. **审计表用触发器保护、但备份恢复能整库覆盖**：`models.py:232-241` 的 `audit_no_update/audit_no_delete` 是好实践；然而 `backups.restore` 是直接 `shutil.copy2` 覆盖 `app.db`（`backups.py:150`），等于给"删审计"留了后门（有 `RESTORE` 审计记录，但被恢复的那份库里可能没有）。

### 4.4 索引情况

- 有的：`audit_logs` 4 个、`ai_query_logs` 3 个、`project_ledger` 的 `project_id/sheet_key/type/year`、`projects` 的 `c_a`(唯一,部分索引)、`c_l/c_f/c_bz/c_bw/c_bx/c_by/c_k/c_n/c_o/c_p/c_r`、`fb` 的 4 个、`multi` 的 2 个。
- 缺的（结合实际查询）：`projects(c_g)`（看板 `strftime("%Y", c_g)` 与排名都按签订日期过滤，`dashboard.py:57,238`）、`projects(c_e)`（`dashboard.filters` 与排名按甲方分组，`dashboard.py:188-191,270-276`）、`project_ledger(occurred_at)`（看板月度聚合 `dashboard.py:95-100` 区间扫描）、`import_jobs(status/expires_at)`。

---

## 5. 鉴权与权限

### 5.1 实现方式

- 口令：PBKDF2-HMAC-SHA256，260,000 轮，16 字节随机盐，`hmac.compare_digest` 比对（`security.py:19-39`）——正确做法。
- 会话：随机 `token_urlsafe(32)`，库里只存 `sha256(token)`（`security.py:46-59`），HttpOnly + SameSite=Lax（`security.py:72-76`）。
- 认证依赖：`current_user` → `require_user` → `require_admin`（`security.py:83-113`）。角色只有 `admin` / `user` 两个。
- 登录防护：连续 5 次失败锁 15 分钟（`auth.py:41-50`）。

### 5.2 问题

1. **`/api/projects/**` 三个端点完全没有鉴权（P0）**：`ledger.py:61-107` 的三个端点函数签名里没有任何 `Depends(require_user)`，也就是说**未登录即可读、写、删开票回款明细**，并且写入会触发主表 c_n/c_o/c_p 重算。虽然 `main.py:49-59` 的中间件仍要求写请求带 `X-Requested-With: XMLHttpRequest`，但该头任何脚本都能伪造。这三个端点同时**没有审计记录**（对比 `records.py:261-264` 的每次写操作都 `record(...)`）。
2. **权限矩阵是死代码**：`config.py:47-60` 定义了 `ROLE_PERMISSIONS` 与 `has_perm()`，但**全仓库无任何调用**（`grep has_perm` 只命中定义处与 `_deploy` 副本、两份文档）。实际权限是硬编码的"admin 或 not"，且与矩阵自相矛盾：
   - 矩阵里 `user` 有 `delete`，代码里删除/批量删除/重算都是 `require_admin`（`records.py:311,327,348`）；
   - 矩阵里 `user` 有 `view_audit`，实际"查看审计"是所有登录用户可查全量（`audit.py:59`）、还可导出 5 万行（`audit.py:92-132`）。
3. **默认口令不强制轮换**：`bootstrap.seed_admin` 建 `admin / Admin@123456`（`bootstrap.py:13`）并置 `must_change_password=True`，但**后端没有任何地方拦截** `must_change_password` 用户访问业务接口；`run.py:31`、`cli.py:55` 还会把默认口令打印到控制台。字段仅回传前端，靠前端自觉。
4. **`GET /api/settings` 明文吐密钥**：`admin.py:27-29` 直接 `return get_settings(db)`，其中含 `yida_app_secret`、`yida_system_token`（`config.py:36-41`）。而 `/api/yida/config` 是做了掩码的（`routers/yida.py:66-77`）—— 同一份机密两个端点两种处理。
5. **Cookie 无 `Secure`**：`security.py:72-76` 只有 `httponly=True, samesite="lax"`，而服务默认监听 `0.0.0.0:8000` 走内网 HTTP（`config.py:18-19`），口令与会话在局域网内明文传输。
6. **账号锁定可被用来打 DoS**：锁定维度是"账号"而非"IP+账号"（`auth.py:42-46`），知道用户名即可反复输错把管理员锁死；且锁定期间 `failed_attempts` 被清零（`auth.py:44-46`），无指数退避。
7. **会话不清理**：`sessions` 只在"该 token 再次被使用时"才判过期删除（`security.py:91-94`），无定时清理任务；提交进仓库的库里已积 63 条。`last_seen_at` 每次请求都 UPDATE + COMMIT（`security.py:98-100`），把每个 GET 变成一次写事务。
8. **`/api/folder/open` 在服务器端执行 `os.startfile`**（`admin.py:151-164` → `folder.py:139-142`）：任意登录用户可让服务器进程打开共享盘路径。有 `is_allowed` 白名单校验（`folder.py:117-123`），风险可控，但这是"用服务端 GUI 会话给浏览器代劳"的设计，在服务以服务账号运行时行为不可预期。
9. **用户创建的口令强度弱于修改**：`users.py:32` 只校验长度 ≥8，`change-password` 却要求字母+数字（`auth.py:85`）。

---

## 6. 事务与错误处理

### 6.1 事务

- `get_session` 只负责 `close()`，**不 commit / 不 rollback**（`db.py:47-54`）；每个路由在末尾手动 `db.commit()`。这是"显式事务"的可用做法，但一旦漏写 `commit` 或中途抛异常，错误处理完全依赖 `Session.close()` 的隐式回滚。
- **只有导入执行做了显式回滚**（`excel.py:50-58`）。其余写路由（`records.py` 全部、`users.py`、`ledger.py`、`admin.py`）都没有 `try/except + rollback`，出现 `IntegrityError` 时直接冒泡成 500。
- **长事务**：`excel_import.execute` 一个事务里做"整库备份（含 `wal_checkpoint(TRUNCATE)`）→ 清表 → 逐行 insert/update → 逐项目重算 → 写批注 → 写审计"，最坏情况数千次往返（`excel_import.py:245-397`）。SQLite 单写者模型下这会长时间持写锁（`busy_timeout=5000`），并发写请求直接 5s 超时失败。
- **跨事务不变式**：`ledger.add_ledger` 先 `commit()` 插入，再 `_recalc_project_totals` 内再 `commit()`（`ledger.py:88-90`、`ledger.py:58`）——两次提交，中间失败会留下"明细已加、缓存未更新"的中间态。
- **备份/恢复期间无互斥**：`restore` 覆盖 `app.db` 时依赖 `engine.dispose()`（`backups.py:148-158`），同进程内其他请求可能正持有旧连接；调度器 `_scheduler` 也未停。

### 6.2 错误处理

- **异常被大面积吞掉**：
  - `main.py:74-75`：startup 里 `except Exception: db.rollback()`，seed 失败会静默继续启动。
  - `models.py:199-203`：`DROP COLUMN` 失败静默。
  - `backups.py:69-74`、`admin.py:98-103`：删文件失败静默。
  - `assistant.py:71-72`（router）：`ai_query_logs` 写入失败 `rollback`，不影响主流程 —— 这条是合理的。
  - `routers/assistant.py:37-46`：捕获所有异常后把 `str(exc)` **原样回给用户**（`系统内部错误：{exc}`），既是信息泄露，也让真实故障难以定位。
- **`print` 当日志**：`assistant.py` 里数十处 `print(f"[Gate] ...")`、`[ReAct]`、`[SQL-Gen]`、`[RulesEngine]`（例如 `assistant.py:2273-2335`），而服务用 `start_hidden.vbs` 隐藏窗口启动，这些输出只能落进 `backend/data/server.log`、`e.log`、`o.log` 这类重定向文件（已被提交进仓库）。
- **没有统一异常处理与错误响应结构**：业务错误、校验错误（422）、未捕获异常（500 纯文本）三种格式并存，前端要分支处理。

---

## 7. 日志

| 关注点 | 现状 | 问题 |
| --- | --- | --- |
| 应用日志 | `db.py:9-14` 给 logger `mps` 挂 `RotatingFileHandler`（5MB × 5 → `data/logs/app.log`） | **几乎没有调用点**，全靠 `print`；无 JSON 结构、无 request-id、无用户标识 |
| 访问日志 | uvicorn 默认 stdout | 被重定向到 `data/*.log`，无轮转，无脱敏 |
| 审计日志 | `audit_logs` 表 + append-only 触发器 + `diff_values` 字段级对比（`audit.py:16-48`） | 设计良好；但 ledger 三端点未写审计、`yida_config_update` 用小写动作名（`routers/yida.py:96`）导致 `audit.ACTION_LABELS`（`audit.py:23-31`，全大写）映射不到，前端显示原始英文 |
| 问数日志 | `ai_query_logs`（plan/来源/耗时/模型/是否降级） | 好实践；但 `assistant.ask` 内部异常时 `plan` 可能为空，且 `error` 字段直接存了含 `str(exc)` 的回答 |
| 敏感信息 | 无脱敏 | 登录失败审计把用户名写入 `resource_key`（`auth.py:29-49`）；`OPEN_FOLDER` 审计写入完整 UNC 路径（`admin.py:162`）；`ask` 审计写入完整问题原文（`routers/assistant.py:47-51`） |

---

## 8. 安全风险（按优先级）

### P0 —— 建议立即处理

1. **开票/回款明细接口零鉴权**：`backend/app/routers/ledger.py:61-107`。未登录可读、写、删财务明细，且写入触发主表重算，无审计。修复：三个端点补 `Depends(require_user)`（删除用 `require_admin`），并补 `record(...)` 审计。
2. **第三方密钥与真实业务数据已提交进 Git**：`backend/data/app.db` 被跟踪，其中 `settings` 表明文存有 `yida_app_secret`、`yida_system_token`、`yida_app_key`；`users` 表存有 2 个账号的口令散列；`projects` 2702 行、`project_ledger` 4282 行、`audit_logs` 324 行、`sessions` 63 行。同时仓库**没有 `.gitignore`**，`data/backups/*.db`、`data/exports/*.xlsx`、`data/logs/app.log`、`imports/*.xlsx` 共 46 个文件全部入库。修复：`.gitignore` 排除 `backend/data/`、`_deploy/`、`frontend/node_modules/`、`frontend/dist/`；**立即在钉钉后台轮换 `app_secret` 与 `system_token`**；历史清理需 `git filter-repo` 或重建仓库（已推送的密钥视同泄露）。
3. **SPA 兜底路由疑似路径穿越**：`main.py:100-107` 直接 `target = DIST / full_path` 后 `if target.is_file(): return FileResponse(target)`，未做 `..` 归一化与前缀校验。用 `curl --path-as-is` 构造 `/../../backend/data/app.db` 这类请求，理论上可读到数据库文件（**需运行验证**，浏览器会自动归一化所以前端无感）。修复：`resolved = (DIST / full_path).resolve()`，校验 `resolved.is_relative_to(DIST.resolve())` 之后才返回。
4. **默认管理员口令未强制修改**：`bootstrap.py:8-17` + `security.py` 无拦截；`run.py:31`、`cli.py:55` 打印明文默认口令。修复：`require_user` 中对 `must_change_password` 用户只放行 `change-password`/`me`/`logout`；首次启动用随机口令写日志文件或引导 CLI 设置。

### P1 —— 应在下个迭代修

5. **LLM 生成的 SQL 黑名单可绕过**：`assistant.py:1968-1997`。
   - 表白名单用正则 `(?:from|join)\s+([a-zA-Z_]\w*)` 提取，`FROM/**/sqlite_master` 或 `FROM (SELECT ...)` 这类写法提取不到表名，从而绕过白名单（`SELECT * FROM/**/users` 可读到口令散列与宜搭密钥）。
   - 缓解：连接用了 `mode=ro`（`assistant.py:2013-2017`），写操作被 SQLite 拒绝；但这只挡写，不挡读。
   - 建议：改为**白名单视图/列白名单**（只暴露业务列，不暴露 `users/settings/sessions`），或用 `sqlglot` 解析 AST 后校验；再加 `PRAGMA query_only`、`authorizer`。
   - 同时该链路是"用户自然语言 → 模型 → SQL"，存在**提示注入**面（`assistant.py:2285-2288` 用关键词判定是否走 SQL 分支）。
6. **`/api/settings` 明文返回第三方密钥**：`admin.py:27-29`，与 `/api/yida/config` 的掩码策略不一致（`routers/yida.py:66-77`）。建议统一为掩码 + 单独"轮换"接口。
7. **Cookie 缺 `Secure`、全程 HTTP**：`security.py:72-76`、`config.py:18`。内网也应至少 `secure=True` + 反代 TLS，或明确接受风险并在文档标注。
8. **用户输入无长度上限（LLM 相关端点）**：`/ask` 限制 300 字（`routers/assistant.py:32-33`），但 `/chat-stream`、`/report` 只判空（`routers/assistant.py:88-90, 191-193`），且 `history` 列表无条数/长度上限。可被用来灌入超长 prompt，消耗本地模型算力（同步阻塞，见 9）。
9. **批量删除无条数上限**：`records.py:326-344` 接受任意长度 `ids` 数组并逐条 `record(...)` 写审计（每条一次 insert），既慢又能撑爆审计表。
10. **审计与权限的表述不符**：全部登录用户可查、可导出全量审计（`audit.py:58-132`），与 `ROLE_PERMISSIONS` 中"view_audit 是普通用户权限"之外的管理预期不符——至少应明确这是有意为之。

---

## 9. 性能隐患

| # | 位置 | 问题 | 影响 |
| --- | --- | --- | --- |
| 1 | `security.py:98-100` | 每个已登录请求都 `UPDATE sessions SET last_seen_at` + `COMMIT` | SQLite 单写者：所有读请求排队等写锁，并发上来直接 `busy_timeout` 5000ms 超时 |
| 2 | `records.py:141-178` | 每次列表查询执行 3 条 SQL：`count(*)` 全表 + 每指标一次 `SUM(CAST(...))` + 主查询，`page_size` 上限 5000 | 2702 行时无感；`page_size=5000` 每次返回全表，前端"取消分页"的注释（`records.py:160`）说明这是刻意为之 |
| 3 | `records.py:347-359` | `recalculate` 逐行 `UPDATE`（2702 行 = 2702 次往返） | 管理员点一次"重算"即长时间持写锁 |
| 4 | `admin.py:32-54` | 改 `unc_root` 时遍历全表逐行 `UPDATE c_i` | 同上，且与设置更新在同一事务/commit 中 |
| 5 | `excel_import.py:245-397` | 导入一个事务内：整库备份 + 清表 + 逐行写 + 逐项目重算 + 批注 + 审计 | 导入期间写锁长持，其他人无法保存 |
| 6 | `excel_import.py:258` → `backups.py:26-54` | **每次导入执行都整库备份一份**（`wal_checkpoint(TRUNCATE)` + `sqlite3.backup`） | 磁盘与 IO 双放大；`backups` 目录已积 14 份 |
| 7 | `excel.py:27-29` | `await file.read()` 把 ≤50MB 文件**整读进内存**；`parse_file` 又 `load_workbook` 两次（`excel_import.py:102-103`，formula + data_only） | 峰值内存约为文件体积的 3–5 倍 |
| 8 | `excel_export.py:246-321` | 每次导出现场用 openpyxl 重建全部工作表与公式，落盘后再 `load_workbook` 二次校验 | 单次导出耗时可观；`data/exports/` 只增不删（已积 6 个） |
| 9 | `excel_import.py:230-239` | `import_jobs` 写了 `expires_at`，但**没有任何清理任务**读取它；`data/imports/` 只增不删（已积 6 个） | 磁盘无界增长 |
| 10 | `stats.py:118-233` | `_yearly` 把 `projects` 与 `fb` **全表 `SELECT *` 进 Python** 再聚合；`/api/stats/summary` 也会调它（`stats.py:286`） | 数据量线性放大后成为最慢接口 |
| 11 | `assistant.py:299, 1392, 1422, 1801` | 同步 `requests.post` 超时 **1800 秒**（30 分钟）；`chat-stream` 用同步生成器 | 同步路由跑在线程池（默认 40），几个"报告类"问题就能占满；并发数 = 线程数即全站阻塞 |
| 12 | `main.py:31` + `routers/assistant.py:181-185` | 全局 `GZipMiddleware(minimum_size=1024)` 覆盖 SSE 响应 | 压缩会缓冲分块，`event-stream` 增量可能被攒批下发（**需验证**）；建议对 `text/event-stream` 跳过 gzip |
| 13 | `audit.py:92-132` | 审计导出最多 5 万行，openpyxl 全内存构建 | 大数据量下内存尖峰 |
| 14 | `main.py:62-79` | 启动时 `create_schema()` 每次跑 `create_all` + `PRAGMA table_info` 全表探测 + `CREATE INDEX IF NOT EXISTS` + `CREATE TRIGGER IF NOT EXISTS` | 启动变慢，且 schema 变更没有版本记录 |
| 15 | `run.py:33` | `workers=1` | SQLite 下的合理选择，但意味着 CPU 密集的 Excel/LLM 任务与请求处理抢同一进程 |
| 16 | `meta.get_meta` | 进程内全局缓存（`meta.py:407-414`），文件变化不会热更新 | 正确性没问题，但改模板后必须重启 |

---

## 10. 改进建议（按优先级，可直接排期）

**第一批（安全止血，1–2 天）**

1. `routers/ledger.py` 三个端点补 `require_user` / `require_admin` + 审计（对应 P0-1）。
2. 加 `.gitignore`（`backend/data/`、`_deploy/`、`frontend/node_modules/`、`frontend/dist/`、`*.log`），把 `backend/data/` 从索引移除；**轮换宜搭 `app_secret` / `system_token`**（对应 P0-2）。
3. `main.py` SPA 兜底加 `resolve()` + `is_relative_to(DIST)` 校验（对应 P0-3）。
4. `require_user` 增加 `must_change_password` 拦截，删除 `run.py` / `cli.py` 的明文默认口令打印（对应 P0-4）。
5. 修 `routers/assistant.py` 缺失的 `Response` 导入；修 `audit.py:47` 的 `date_to` 日期格式（对应 3.4 的两个确定性 Bug）。

**第二批（正确性，约 1 周）**

6. `delete_record` / `bulk_delete` 同步删 `project_ledger`（或加 `ON DELETE CASCADE` + 外键）。
7. `update_record` 改成 `UPDATE ... WHERE id=:id AND version=:ver` 并检查 `rowcount`，消除 TOCTOU；`IntegrityError` 映射为 409。
8. 把 `ROLE_PERMISSIONS` 真正接进依赖（`require_perm("delete")`），删掉与之矛盾的硬编码判断；明确"审计仅管理员可查"。
9. 统一时间存储：新增列或统一格式化函数，避免"`T` vs 空格"这类字符串比较陷阱。
10. 收敛三份"重算项目缓存列"的实现为一个函数（`derived.recalc_project(db, project_id)`）。
11. `GET /api/settings` 对 secret 掩码；`/api/yida/test|compare` 提为管理员。

**第三批（可维护性 / 性能，约 2 周）**

12. 拆分 `assistant.py`：`intent.py`（判定）、`planner.py`（计划校验）、`executor.py`（执行）、`narrator.py`（结论文本）、`sql_guard.py`（SQL 校验）。SQL 校验改为 AST 白名单（`sqlglot`）+ 只读视图，别再用正则黑名单。
13. 去掉"每请求写 `last_seen_at`"（改为 5 分钟节流，或用内存最后活跃时间批量落库）。
14. 批量化写入：`recalculate`、`_sync_folder_paths`、导入用 `executemany`/`INSERT ... VALUES (...),(...)`。
15. 加后台清理任务（与现有 APScheduler 复用）：过期 `sessions`、`import_jobs` 与 `data/imports/*`、`data/exports/*`。
16. `stats._yearly` 改为 SQL `GROUP BY` 聚合，不要全表进内存。
17. 补索引：`projects(c_g)`、`projects(c_e)`、`project_ledger(occurred_at)`。
18. `GZipMiddleware` 对 `text/event-stream` 跳过；为 LLM 端点加并发闸门（信号量）与超时（现在 1800s）。
19. 引入 Alembic（或至少 `schema_version` 表 + 顺序迁移脚本），替换启动时 `PRAGMA` 探测式 ALTER。
20. 测试补强：现在 5 个测试文件覆盖口令散列、审计 diff、派生列、导出校验、计划校验；**没有任何接口级测试**，也没有 RBAC 与 `ledger` 鉴权的测试。建议用 `TestClient` 覆盖：未登录访问各端点 → 401、普通用户删除 → 403、`must_change_password` 拦截、审计 `date_to` 边界。

---

## 11. 需要如实说明的边界

- **未运行验证**：本机无 fastapi/sqlalchemy（wheelhouse 为 `cp39-win_amd64`），未启动服务、未执行 `pytest`。全部结论来自静态阅读；标"需验证"的两条（SPA 路径穿越、GZip 影响 SSE）建议实际起服务复现后再定级。
- **前端未深入**：`frontend/` 只用于确认接口调用形态，未做前端分析（不在本次范围）。
- **`_deploy/mps-package/backend/`** 是 `backend/` 的副本，本次分析一律以 `backend/` 为准；副本中 `config.py` 行号与主目录存在偏移（例如 `has_perm` 在副本是 49-50、主目录是 59-60），引用时请注意。
- **业务口径未评价**：`dashboard.py:1-12` 记录的口径（合同额按签订年份、产值按承接年份、开票回款按发生日期）属业务约定，本报告只检查"实现是否自洽"，不判断口径本身是否正确。已知一处不自洽：`dashboard.py:150-155` 的分包欠款/劳务欠款只按年份过滤，**未随 `client` / `dept` 过滤**，与同函数其他指标不一致。
