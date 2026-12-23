# market-pm 测试视角分析（QA）

- 分析对象：`market-pm`（市场部项目信息管理系统）
- 仓库路径：`/workspace/market-pm-minvmw6a`
- 当前分支：`trae/agent-2ac6bd06b42946f9`
- 最近提交：`f79cd3ab`（2026-12-22 14:09:05 +0800，作者 `l921794464`，提交信息 `first commit`）
- 分支状态：工作区干净；`main` 与 `origin/main` 存在，当前分支仅有上述 1 个提交
- 分析方式：只读取仓库可见内容，并做了一次可复现性验证性测试运行；未计算覆盖率，仓库中也没有覆盖率配置或报告
- 分析日期：2026-12-23

> 说明：本文所有“测试通过/失败”均来自本次实际执行，不引用仓库中未提供的测试结果，也不推算覆盖率数字。执行环境与原定依赖存在差异，详见第 4 节。

---

## 1. 测试文件与用例组织

### 1.1 目录与规模

后端测试集中在 `backend/tests`，为扁平结构，共 5 个测试文件、1 个 `conftest.py`，实际收集到 **31 个测试函数**：

| 文件 | 测试函数数 | 实际覆盖对象 |
| --- | ---: | --- |
| `backend/tests/test_assistant.py` | 14 | AI 助手的查询计划校验、实体识别、追问补丁、规则解析、`_execute` 查询 |
| `backend/tests/test_audit.py` | 3 | 审计表可追加、UPDATE/DELETE 被触发器拒绝 |
| `backend/tests/test_derived.py` | 6 | 派生字段/公式计算、项目/FB/多子项三类业务表、资料目录路径 |
| `backend/tests/test_export.py` | 5 | `build_formula` 公式拼装、资料路径 |
| `backend/tests/test_security.py` | 3 | 密码哈希、加盐、异常哈希容错 |
| **合计** | **31** | — |

测试组织方式：

- `conftest.py` 只提供一个 `temp_db` fixture：在临时 SQLite 上 `create_schema()`，然后临时替换 `app.db.engine` / `SessionLocal`，结束后恢复（`backend/tests/conftest.py:16-36`）。
- 没有 `pytest.ini`、`pyproject.toml`、`tox.ini`、`setup.cfg`，没有 marker、超时、并行、覆盖率或随机顺序配置。
- 没有 `requirements-dev.txt`；`backend/requirements.txt` 只有 7 个运行依赖，不含 `pytest`、`httpx`。
- 没有 FastAPI `TestClient` 用例（全仓库未搜索到 `TestClient` / `httpx` 使用），也没有 monkeypatch/mock 用例。
- 没有前端测试：`frontend/package.json` 只有 `dev`、`build`、`preview` 三个脚本，没有 `test`；仓库中没有 vitest/jest/playwright/cypress 配置。

### 1.2 命名与用例质量

- `test_export.py` 名为“导出测试”，实际只测了 `build_formula()` 与 `folder_path_value()`，没有测试 `export_workbook()` 生成的工作簿、工作表名、表头、公式、批注、下载响应。
- `backend/data/_test_dash.py`、`backend/data/_diag.py` 是临时的诊断脚本，放在运行数据目录而不是测试目录，不属于 pytest 用例；其中 `_test_dash.py` 还直接连接真实 `backend/data/app.db`。
- 断言以业务结果为主，质量尚可；但用例数据是手工 insert，缺少统一工厂/fixture，且多处硬编码 2026 年，存在时间依赖。
- 现有测试是“纯函数 + 直连 Session”风格，绕过了路由层、依赖注入、Cookie 会话、中间件与 HTTP 状态码。

### 1.3 与文档/计划的偏差

`.trae/documents/市场部项目信息管理系统实施计划.md:121-122` 规划的测试文件包括：

- `test_derived.py`、`test_import_export.py`
- `test_auth_audit.py`、`test_backup.py`、`test_api_perf.py`

实际仓库只有 `test_derived.py`（以及另外 4 个计划外文件），计划中的 `test_import_export.py`、`test_auth_audit.py`、`test_backup.py`、`test_api_perf.py` **均不存在**；计划 15.2 的浏览器 E2E 也没有任何可执行产物。

`docs/存储方案对比与部署说明.md:95` 写“运行后端单元测试（16 项）”，实际为 **31 项**，文档已过期。文档第 102 行的权限矩阵写“普通用户可删除”，但 `backend/app/routers/records.py:310-311` 的删除接口要求 `require_admin`，文档与代码不一致，会让测试预期失真。

---

## 2. 覆盖的功能范围

### 2.1 已覆盖（有直接测试）

| 功能点 | 覆盖情况 | 说明 |
| --- | --- | --- |
| 派生字段与金额公式 | 较好 | 项目表开票/回款/尾款/欠款/产值、FB 表单、多子项表单的主路径 |
| 数值/日期解析 | 较好 | `to_number`、`to_date_iso`、`year_of` 及常见边界（`—`、百分比、Excel 日期） |
| 资料目录路径拼接 | 部分 | 只覆盖 `folder_path_value` 与“人工路径优先”，未覆盖 UNC 修正与允许目录校验 |
| 密码哈希 | 较好 | PBKDF2 格式、加盐、错误哈希容错 |
| 审计不可篡改 | 较好 | 数据库触发器层 UPDATE/DELETE 拒绝 |
| AI 助手查询计划 | 部分 | 计划校验、实体解析、追问继承、规则快速通道、`_execute` 的 sum/avg/count 部分路径 |
| 导出公式拼装 | 部分 | 只覆盖 `build_formula` 的少量分支 |

### 2.2 未覆盖或几乎未覆盖（按模块）

| 模块/能力 | 代码规模（行） | 现状 |
| --- | ---: | --- |
| `backend/app/assistant.py` | 2726 | 仅 14 个围绕内部函数的用例；LLM 调用、SQL 生成、报告生成、流式对话、降级链路均未测 |
| `backend/app/rules_engine.py` | 485 | 没有直接测试，只通过 assistant 的少量规则用例间接触达 |
| `backend/app/meta.py` | 426 | 工作表元数据解析、缓存、模板列映射未测 |
| `backend/app/excel_import.py` | 407 | `parse_file` / `analyze` / `execute` 全部未测（导入是高风险写操作） |
| `backend/app/excel_export.py` | 321 | 仅 `build_formula`，`export_workbook` 未测 |
| `backend/app/folder.py` | 358 | `fix_unc_root`、`is_allowed`、`resolve_folder`、助手 zip 未测 |
| `backend/app/routers/records.py` | 360 | 查询、筛选、分页、CRUD、乐观锁、批量删除、重算均未测 |
| `backend/app/routers/dashboard.py` | 277 | 看板口径（合同额/产值/开票/回款/欠款）零测试 |
| `backend/app/routers/stats.py` | 303 | 分组、分布、历年统计、趋势零测试 |
| `backend/app/routers/ledger.py` | 107 | 开票回款明细增删与主表重算零测试，且接口无鉴权（见 5.1） |
| `backend/app/backups.py` | 165 | 备份、清理、恢复、调度零测试 |
| `backend/app/routers/auth.py` + `security.py` 会话部分 | 91 + 121 | 只测密码哈希；登录失败锁定、停用账号、会话过期、Cookie 未测 |
| `backend/app/routers/admin.py` / `users.py` | 186 / 80 | 设置、备份管理、用户管理、权限边界零测试 |
| `backend/app/routers/yida.py` + `yida.py` | 121 + 593 | 配置脱敏、连接测试、交叉比对、网络异常零测试 |
| `backend/app/routers/audit.py` | 132 | 查询/导出/记录日志未测（只测了表触发器） |
| `backend/app/routers/excel.py` | 86 | 上传类型/大小限制、导入错误 CSV、导出下载未测 |
| `frontend/src`（34 个文件，约 4.4k 行） | — | 零测试 |

结论：现有测试主要保护“计算函数”和“数据库约束”，**没有保护 HTTP 接口契约、权限、导入导出、备份恢复和前端交互**。由于没有覆盖率工具与报告，无法给出覆盖率百分比；以上仅为文件/功能层面的可见覆盖情况。

---

## 3. 可自动化程度

### 3.1 易于自动化（高）

- 纯函数：`derived.py`、`security.hash_password/verify_password`、`meta` 的列映射、`folder.fix_unc_root`。
- 数据库查询：项目/FB/多子项的业务查询可以用临时 SQLite + `create_schema()` 复现，现有 `temp_db` 已证明可行。
- FastAPI 路由：绝大多数接口是同步函数，适合用 `TestClient` 做黑盒 API 测试；`session` 依赖可以被 override。
- 前端页面与组件：React + Vite，适合 Playwright/Cypress 做登录、网格编辑、导入向导、图表渲染的 E2E；构建只需 `npm run build`。

### 3.2 中等难度（需要改造或较强 mock）

- 依赖全局 `engine/SessionLocal` 的模块：必须在每个测试中 patch `app.db`，否则会写真实库；并发/连接池行为难以覆盖。
- Excel 导入导出：依赖真实 `.xlsx` 模板与 openpyxl 行为，fixture 体积大、断言多，但完全可以自动化；目前只是没做。
- AI 助手：规则链路可离线测；LLM/Ollama 链路需要 fake HTTP 服务或依赖注入，当前 `ollama_status()`、`_ask_model()` 直接读全局设置并发网络请求。
- 宜搭对比：需要 mock `requests` 或录制响应，当前网络调用直接写在模块里。

### 3.3 难以直接自动化（低，需重构）

- 备份/恢复：`create_backup`、`restore` 直接使用全局 `DB_PATH`，恢复还会 `shutil.copy2` 覆盖真实数据库并重建 engine（`backend/app/backups.py:26-54`、`134-164`）。在测试中不安全，当前也无法指向临时库。
- 原始 SQL 查询：`_execute_raw_sql` 直接以 `DB_PATH` 新建只读 engine（`backend/app/assistant.py:2000-2034`），绕过测试库，测试无法隔离。
- Windows 专属能力：`os.startfile`、UNC 路径、开始菜单/注册表、VBS 打开助手（`backend/app/folder.py:139-143`、`329-358`）无法在 Linux CI 直接验证，只能做纯函数测试或 mock。
- 定时任务：APScheduler 在应用启动时 `reschedule()`，测试中会起后台线程，需要开关或注入 scheduler。
- 前端视觉/交互：可做 E2E，但当前没有测试基础设施，需要先补 Playwright 与稳定的登录/测试数据。

### 3.4 影响自动化的结构性问题

1. **导入即产生副作用**：`config.py` 在 import 时创建 `data/templates/backups/imports/logs` 目录（`backend/app/config.py:15-16`）；`db.py` 在 import 时创建 RotatingFileHandler 写 `data/logs/app.log`（`backend/app/db.py:9-14`）；`excel_export.py` 在 import 时创建 `data/exports`（`backend/app/excel_export.py:24-25`）。测试无法通过环境变量把数据目录指向临时目录。
2. **路径与数据库不可配置**：`DB_PATH` 是模块常量，只有 `MPS_HOST`/`MPS_PORT` 可配；测试只能 monkeypatch 全局变量。
3. **缺少应用工厂**：`app` 在 `backend/app/main.py:30` 模块级创建，startup 事件里建表、种子管理员、清理备份、启动调度器；没有 `create_app(settings)` 供测试使用。
4. **测试数据与运行数据混放**：测试导入 `app` 时会读写仓库内的 `backend/data`，本次运行就改动了已被 Git 跟踪的 `backend/data/meta_cache.json` 与 `__pycache__`（已恢复），说明测试隔离不足。
5. **测试用例存在时间依赖**：多个用例硬编码 2026 年并调用依赖 `date.today()` 的规则解析，跨年后可能自然失效。

---

## 4. CI 中是否执行测试

### 4.1 结论：没有 CI，也没有任何自动化测试流水线

仓库中不存在：

- `.github/workflows/*`
- `.gitlab-ci.yml`
- `.circleci/`
- `Jenkinsfile`
- `azure-pipelines.yml`

唯一与“执行测试”相关的文字是 `docs/存储方案对比与部署说明.md:95` 的手工命令：

```powershell
python -m pytest tests -q     # 运行后端单元测试（16 项）
```

以及实施计划中的“加入 requirements-dev”描述，但 `requirements-dev` 实际不存在。`build_package.ps1`、`start.bat`、`setup*.bat` 等部署脚本只做打包/启动，不执行测试。

因此：**当前提交不会在任何 CI 中自动执行测试，测试是否运行完全取决于开发者本地手工执行。**

### 4.2 依赖可复现性问题（已实际验证）

按 `backend/requirements.txt` 安装依赖时发现：

1. 当前软件源中找不到 `SQLAlchemy==2.0.54`，无法按 requirements 精确复现环境。
2. `backend/requirements.txt` **缺少 `requests`**，但 `backend/app/yida.py:16` 和 `backend/app/assistant.py:17` 都在模块顶层 `import requests`。这意味着：
   - 按 requirements 安装后，`app.main` 导入 `routers.yida` 会失败，应用无法启动；
   - 运行 pytest 收集 `test_assistant.py` 时直接报 `ModuleNotFoundError: No module named 'requests'`。
3. `requirements.txt` **缺少 `python-docx`**，而 `backend/app/assistant.py:2667` 的报告导出在运行时才 `from docx import Document`，`/api/assistant/report` 会在运行时 500。
4. 缺少 `pytest`（测试依赖）与 `httpx`（若要做 `TestClient` API 测试）。

本次为了继续验证，在临时虚拟环境中额外安装了 `requests`，并用当前可获得的兼容版本运行（Python 3.13.5、FastAPI 0.141.1、SQLAlchemy 2.0.51、openpyxl 3.1.5、pytest 9.1.1）。**这不是对项目要求版本的复现，也不代表 CI 结果**，仅用于确认测试本身是否可通过。

### 4.3 实际执行结果（仅本次环境）

补装 `requests` 后执行：

```text
cd backend
python -m pytest tests -q
```

结果：

```text
4 failed, 27 passed in 4.82s
```

失败用例：

1. `test_execute_avg_counts_all_rows`
   - 期望 `count == 2`，实际 `0.0`。
   - 代码侧原因线索：`_time_filters` 对合同额按签订日期 `c_g` 做整年 `between` 筛选（`backend/app/assistant.py:883-887`），而用例只写入了承接年份 `c_l=2026`，没有 `c_g`，因此筛选后 0 行。
2. `test_execute_entity_filter_narrows_result`
   - 期望 `count == 1`，实际 `2.0`；同年份过滤同样未命中。
3. `test_rule_fast_plan_handles_entity_count`
   - 期望 `count == 1`，实际 `2.0`。
4. `test_rule_fast_plan_handles_average`
   - 期望计划里存在 `c_l == "2026"` 的过滤条件，实际不存在；规则改为使用 `c_g` 日期范围。

从代码与用例的对应关系看，这更像是**业务口径调整后测试未同步**（或规则实现回归），而不是环境噪声；但无论如何，仓库当前的主测试集在本环境下是红色状态。由于没有 CI 与固定依赖，无法确认项目作者机器上是否同样失败。

### 4.4 覆盖率

仓库没有 `pytest-cov`、`.coveragerc`、`coverage.xml`、HTML 覆盖率报告或 CI 产物。因此本文**不提供任何覆盖率百分比**，也不对“覆盖率高低”做数值判断。

---

## 5. 高风险且明显缺少覆盖的模块

### 5.1 P0：开票/回款明细接口完全没有鉴权（同时零测试）

`backend/app/routers/ledger.py:13` 定义了 `/api/projects` 路由，但三个接口都没有 `Depends(require_user)` 或 `require_admin`：

- `GET /api/projects/{project_id}/ledger`
- `POST /api/projects/{project_id}/ledger`
- `DELETE /api/projects/ledger/{ledger_id}`

`backend/app/main.py:49-59` 的安全中间件只校验 `X-Requested-With` 与同源 Origin，不做身份认证；`main.py:92` 直接挂载 ledger 路由。因此未登录请求也可以新增/删除开票回款明细，并触发 `_recalc_project_totals` 改写项目主表金额。该模块还没有写入审计日志（对比 `records.py` 的 CRUD 都有 `record()`），也没有任何测试。

这是本次分析中风险最高、证据最明确的问题：**越权写 + 金额重算 + 无审计 + 无测试**。

### 5.2 P0：认证、会话与权限模型覆盖不足

- `test_security.py` 只测密码哈希，不测登录、锁定、停用、会话过期、Cookie 属性、退出。
- `ROLE_PERMISSIONS` 与 `has_perm()` 在 `backend/app/config.py:47-60` 定义，但全仓库没有任何调用点；实际权限只靠路由上零散的 `require_user` / `require_admin`，权限矩阵是“死配置”。
- 文档写普通用户可删除，代码要求管理员（`records.py:310-311`），预期不一致。
- 没有“普通用户访问管理员接口返回 403”的自动化用例，也没有“未登录访问所有 `/api/*` 返回 401”的遍历式测试；5.1 的问题正说明缺少这类测试。

### 5.3 P0：Excel 导入/导出（数据完整性与破坏性操作）

- `excel_import.execute()` 在 `mode=replace` 时会清空整表（`backend/app/excel_import.py:317-322`），并在导入前创建备份（`:257-259`）。
- 导入涉及主键/名称校验、文件内重复、数字/日期解析错误、merge 的 overwrite/skip、批注迁移、项目明细重建与主表缓存重算。
- 现有测试对导入 **0 覆盖**；导出仅测公式字符串。
- 没有测试上传非 `.xlsx`、超过 50MB、损坏文件、空表、缺少主键列、重复主键、replace 中途失败回滚等异常路径。

### 5.4 P0：备份与恢复（破坏性、直接操作真实库）

`backups.restore()` 会先做 pre-restore 备份，然后 `engine.dispose()`、`shutil.copy2` 覆盖 `DB_PATH`、删除 WAL/SHM、重建 engine（`backend/app/backups.py:134-164`）。这条链路没有测试，也没有安全沙箱；一旦恢复逻辑出错，影响的是生产数据库。调度器 `reschedule()` 在应用启动时启动后台线程，同样没有测试。

### 5.5 P0：AI 助手与“模型生成 SQL”链路

- `backend/app/assistant.py` 共 2726 行，仅 14 个内部函数用例，且当前有 4 个失败。
- `_validate_raw_sql()`（`:1968-1997`）用关键字黑名单 + `from/join` 正则白名单做 SQL 安全校验，属于典型的易绕过/易误伤方案：
  - 字符串字面量中出现 `update`、`delete` 等词会被误判；
  - 子查询、`UNION`、CTE、注释、别名等语法没有系统性覆盖；
  - 仅校验 `from/join` 后的第一个标识符。
- `_execute_raw_sql()` 直接打开 `DB_PATH`（`:2009-2017`），不受测试库与连接池控制。
- `backend/app/routers/assistant.py:1-3` 的模块注释写“模型只做意图解析，不接触 SQL、不产出数字”，但实际存在 `_generate_complex_sql()` 与复杂查询分支（`backend/app/assistant.py:2073`、`:2285-2288`），文档与实现矛盾。
- 没有任何针对 SQL 校验、行数上限、只读模式、LLM 超时/降级、报告生成的测试。

### 5.6 P1：看板与统计口径（业务数字正确性）

`dashboard.py`、`stats.py` 承载合同额、产值、开票、回款、分包欠款、历年统计等核心口径，但零测试。可见的风险点包括：

- 合同额按 `strftime("%Y", c_g)` 过滤（`backend/app/routers/dashboard.py:57`），日期为空/文本格式异常时的行为未验证；
- 月份上限直接拼 `f"{month}-31"`（`:93-100`、`:117-124`），2 月等不存在 31 日的场景依赖字符串比较，边界未测；
- 空数据、全空金额、除零、跨年、闰年、时区（`Asia/Shanghai`）均无用例。

### 5.7 P1：规则引擎与前端

- `rules_engine.py` 485 行，没有独立测试文件；规则优先级、否定词、动态字段解析、冲突回退都只能靠人工验证。
- 前端 34 个文件、约 4.4k 行，零测试；`WorkbookGrid`、`RecordDrawer`、导入向导、图表、权限菜单、强制改密流程都没有 E2E。`npm run build` 只做 `tsc --noEmit`，不是测试。

### 5.8 P1：发布包与仓库卫生

- `_deploy/mps-package/backend/app` 是旧快照，缺少当前源码中的 `assistant.py`、`dashboard.py`、`ledger.py`、`yida.py`、`rules_engine.py` 及对应路由；如果直接发布该包，功能与安全修复都会缺失。仓库中有多个 `.zip` 发布包，但没有“从当前 HEAD 构建并验证”的流水线。
- 没有 `.gitignore`；`git ls-files` 共 22,314 个文件，其中 `frontend/node_modules` 21,997 个、`backend/data` 46 个、`_deploy` 103 个。
- `backend/data/app.db`、`app.db-wal`、`app.db-shm`、多份备份、导入/导出文件被提交进仓库，既带来业务数据泄露风险，也让测试很难获得干净环境。
- `pycache`、`meta_cache.json` 等生成物也被跟踪，测试运行会产生 Git 变更（本次已恢复），进一步说明环境隔离不足。

---

## 6. 可测性问题清单

| 问题 | 影响 | 证据 |
| --- | --- | --- |
| 全局 `engine/SessionLocal`，无应用工厂 | 测试只能 patch 全局变量，路由级测试难写 | `backend/app/db.py:17-54`、`conftest.py:24-36` |
| 数据目录/数据库路径为常量 | 测试会写仓库 `backend/data`，无法并行/隔离 | `backend/app/config.py:4-16` |
| import 时创建目录、日志 handler、导出目录 | 收集测试即产生副作用 | `config.py:15-16`、`db.py:9-14`、`excel_export.py:24-25` |
| 原始 SQL 绕过 Session/测试库 | 无法用临时库测试，可能读到真实库 | `assistant.py:2009-2017` |
| 备份/恢复直接操作 `DB_PATH` | 无法安全自动化，易破坏环境 | `backups.py:34`、`:148-158` |
| Windows 专属 API / UNC / VBS | Linux CI 无法执行，只能 mock | `folder.py:139-143`、`:329-358` |
| 网络依赖写死在模块内 | LLM/宜搭测试不稳定、慢 | `assistant.py:173-180`、`yida.py:52-73` |
| 调度器随应用启动 | 测试进程可能残留后台线程 | `main.py:62-79`、`backups.py:107-124` |
| 测试依赖真实 Excel 模板 | 模板一改测试即碎，fixture 不独立 | `backend/templates/*.xlsx`、`meta.py` |
| 缺少接口级测试与依赖覆盖 | 鉴权、状态码、Cookie、CSRF 中间件没人保护 | 全仓库无 `TestClient` |
| 测试数据手工构造、年份硬编码 | 跨年后用例失效，维护成本高 | `test_assistant.py:131-205` |
| 运行依赖缺失/版本不可得 | 新环境无法启动/收集测试 | `requirements.txt` 缺 `requests`、`python-docx`、`pytest` |

---

## 7. 建议的测试补齐顺序（按风险）

### 第一优先（阻断发布）

1. 给 `ledger.py` 三个接口补 `require_user`，并增加未登录 401、普通用户可写、管理员可删、跨项目 ID 校验的 API 测试。
2. 建立最小 CI（如 GitHub Actions）：安装依赖 → `pytest` → 前端 `npm ci && npm run build`；没有 CI 时至少提供 `Makefile`/脚本并固定依赖。
3. 补齐 `requirements`：`requests`、`python-docx`，新增 `requirements-dev`（`pytest`、`httpx`、`pytest-cov`），并修正无法获取的版本号。
4. 修复或更新当前 4 个失败用例，让主测试集恢复绿色，再谈扩展。
5. 增加“未登录访问所有 `/api/*` 应 401”的参数化测试，防止再次出现整组路由漏鉴权。

### 第二优先（数据安全）

6. 为 `excel_import.analyze/execute` 建立 fixture：正常导入、缺主键、重复主键、数字/日期解析错误、merge overwrite/skip、replace 回滚、50MB/类型限制。
7. 为 `records` CRUD、乐观锁 409、批量删除、重算、分页/筛选/关键词建立 API 测试。
8. 为 `backups` 抽出可注入的 db_path/backup_dir 后，测试备份创建、清理保留策略、恢复前后数据一致、pre-restore 备份。
9. 为 `dashboard`/`stats` 建立“固定小数据集 + 期望值”的口径测试，覆盖空数据、跨年、月份边界、金额为空。

### 第三优先（质量与体验）

10. 为 `assistant._validate_raw_sql` 建立安全用例集（多语句、注释、UNION、子查询、字符串字面量、非白名单表、行数上限），并将 LLM/HTTP 调用 mock 掉。
11. 为 `folder.fix_unc_root`、`is_allowed`、`project_folder` 增加路径穿越/前缀绕过/空格差异用例。
12. 引入 Playwright 冒烟 E2E：登录与强制改密、工作簿加载、编辑保存、导入向导、图表渲染、普通用户菜单与越权提示。
13. 清理仓库：增加 `.gitignore`，移除 `node_modules`、`data/app.db*`、备份、发布 zip、`__pycache__`；测试数据改用临时目录。

---

## 8. 结论摘要

1. **测试存在但只覆盖“计算函数 + 数据库触发器”**：5 个文件、31 个测试函数，主要保护派生公式、密码哈希、审计不可篡改和少量助手规则；没有 API 级测试、没有导入导出、备份恢复、看板统计和前端测试。
2. **没有 CI，测试不会自动执行**：仓库无任何 CI 配置，只有文档中的手工 `pytest` 命令；`requirements` 还缺少 `requests`/`python-docx`/`pytest`，按文档安装无法启动应用或收集测试。
3. **当前测试集在本环境为红色**：补装缺失依赖后实际执行得到 27 passed / 4 failed；失败集中在助手的时间口径（代码按 `c_g` 过滤，用例只写 `c_l`），说明业务规则与测试已经脱节。
4. **存在明确的高风险缺口**：`/api/projects/*/ledger` 三个接口无任何鉴权且无审计、无测试，可直接改写项目金额缓存；这是发布前必须阻断的问题。
5. **可测性受架构限制**：全局 engine、固定 `DB_PATH`、import 副作用、直接操作真实库的备份/恢复、Windows 专属路径与网络依赖，使 API、备份、助手和跨平台自动化成本偏高；建议先做应用工厂/配置注入与 CI，再扩展测试。
6. **仓库卫生影响测试可信度**：22,314 个跟踪文件中 21,997 个是 `node_modules`，并提交了数据库、备份和旧发布包；测试读写仓库内数据，难以保证可重复与数据安全。
