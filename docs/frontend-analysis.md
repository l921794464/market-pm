# market-pm 前端代码分析报告

> 分析对象：仓库 `market-pm`（市场部项目信息管理系统）中的 `frontend/` 目录
> 分析方式：逐文件阅读 + 本地类型检查验证，所有结论均以仓库实际代码为依据
> 分析时间：2026-12-23（基于 `f79cd3ab` 提交复核）

---

## 0. 仓库与验证概况

| 项目 | 实际情况 |
| --- | --- |
| 当前分支 | `trae/agent-5701d67c73cec360` |
| 最近提交 | `f79cd3ab` — `first commit`（l921794464，2026-12-22 14:09:05 +0800），仓库仅有这一条提交 |
| 工作区状态 | `git status` 干净，无未提交改动 |
| 前端文件数 | `frontend/` 下 39 个源文件（不含 `node_modules`、`dist`） |
| 前端代码量 | 约 4.8k 行（最大单文件 763 行） |
| 类型检查 | `node node_modules/typescript/bin/tsc --noEmit` 退出码 0（strict 模式下可通过） |
| 构建产物 | `frontend/dist/assets/index-DhPp9vCg.js` 2,578,639 字节，gzip 后约 830 KB，**全部代码打成单 chunk** |
| 版本管理问题 | 仓库**没有 `.gitignore`**，`frontend/node_modules`（287 MB）与 `frontend/dist` 均被提交，`git ls-files` 共 22,314 个文件 |

> 说明：`node_modules/.bin/tsc` 在本次检出中无执行权限（Windows 上提交、Linux 上检出导致），需用 `node node_modules/typescript/bin/tsc` 调用。这本身也是"把 node_modules 纳入版本库"的副作用证据。

---

## 1. 技术栈与依赖版本

`frontend/package.json` 声明 9 个运行时依赖、6 个开发依赖，实际安装版本（读取 `node_modules/*/package.json`）如下：

| 依赖 | 声明范围 | 实际安装 | 评价 |
| --- | --- | --- | --- |
| react / react-dom | `^18.3.1` | 18.3.1 | 稳定，未使用 React 19 |
| antd | `^5.29.1` | 5.29.3 | 版本较新，但代码里仍在用若干已废弃 API（见 5.3） |
| @ant-design/icons | `^5.6.1` | 5.6.1 | 正常 |
| react-router-dom | `^6.30.1` | 6.30.6 | v6，未用 data router |
| echarts | `^5.6.0` | 5.6.0 | **全量引入**，是包体主要来源（见 6.1） |
| axios | `^1.7.9` | 1.21.1 | 正常 |
| dayjs | `^1.11.13` | 1.11.23 | 正常（antd 内置依赖，一致） |
| react-resizable | `^3.0.5` | 3.2.0 | 仅用于表头拖拽列宽 |
| vite | `^6.0.11` | 6.4.6 | 正常 |
| typescript | `^5.7.3` | 5.9.3 | 正常 |
| @vitejs/plugin-react | `^4.3.4` | 4.7.0 | 正常 |

观察：

1. **依赖面很克制**，没有 lodash / moment / redux 等重型库，选择合理。
2. 但**缺少工程化依赖**：没有 ESLint、Prettier、测试框架（vitest/jest）、`@vitejs/plugin-legacy`，也没有 `engines` 字段和 `.nvmrc` 固定 Node 版本。
3. `package-lock.json` 为 lockfileVersion 3，存在锁文件是好事；但 `node_modules` 同时入库，锁文件的意义被削弱，且存在"锁文件与打包进库的依赖不一致"的隐患。

`frontend/tsconfig.json` 的配置取舍：

- `strict: true` 开启（好），但 `noUnusedLocals` / `noUnusedParameters` 被显式关闭，导致大量未使用变量/导入长期存活（如 [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 61、82 行的 `navigate`）。
- `include: ["src"]` → **`vite.config.ts` 不在类型检查范围内**，构建配置写错不会被 `tsc --noEmit` 发现。
- `target: "ES2020"`，没有 `noUncheckedIndexedAccess`、没有 `exactOptionalPropertyTypes`，`any` 在业务代码中大量使用（`types.ts` 第 101 行 `export type RecordRow = Record<string, any>`、`client.ts` 第 33 行 `payload: any`）。

---

## 2. 目录与模块结构

```
frontend/
├── index.html                 # 单入口，挂载 #root，lang=zh-CN
├── src/
│   ├── main.tsx               # ConfigProvider(zhCN + 主题 token) > AntApp > BrowserRouter > AuthProvider > App
│   ├── App.tsx                # 顶层路由 + Protected + (未被使用的) AdminOnly
│   ├── api/
│   │   ├── client.ts          # axios 实例 + 全部 30+ 个接口方法（含 SSE 手写解析）
│   │   └── types.ts           # ColumnMeta/SheetMeta/MetaResponse/Filter/QueryResult 等元数据模型
│   ├── auth/AuthContext.tsx   # 唯一的全局状态：当前用户 + 登录/登出/刷新
│   ├── layout/AppLayout.tsx   # Sider + Header + 内嵌 Routes + AI 悬浮球
│   ├── pages/                 # 8 个页面：Workbook/Dashboard/ImportExport/YidaCompare/AuditLogs/Users/Settings/Login/ChangePassword
│   ├── components/            # 12 个在用组件 + 4 个未使用的遗留组件
│   │   └── charts/            # EChart 封装 + 主题 + 4 种图表
│   ├── utils/format.ts        # 金额/百分比/整数格式化
│   └── styles.css             # 128 行全局样式（含对 antd 内部类名的覆盖）
```

结构判断：

- 分层（api / auth / layout / pages / components / utils）清晰，符合中小型 React 后台项目常规组织方式。
- `api/client.ts` 把全部接口集中在一个对象里，**接口定义集中可查**是优点；但也意味着单文件承载 30+ 接口、共 169 行，随业务增长会失控。
- **存在 4 个"零引用"死文件**，共 203 行，已在代码里无法被触达：
  - [ColumnSettings.tsx](frontend/src/components/ColumnSettings.tsx)（69 行，列显隐/排序抽屉）
  - [FormulaBar.tsx](frontend/src/components/FormulaBar.tsx)（32 行，仿 Excel 编辑栏）
  - [WorkbookTabs.tsx](frontend/src/components/WorkbookTabs.tsx)（23 行，底部工作表标签）
  - [SheetSummaryPanel.tsx](frontend/src/components/SheetSummaryPanel.tsx)（79 行，汇总图表抽屉）

  它们的 CSS（`.sheet-tabs`、`.formula-bar`、`.grid-derived` 等，见 [styles.css](frontend/src/styles.css) 第 76-91 行）也一并成为死样式，说明"仿 Excel 工作簿"这一交互方案被中途放弃，但没有清理。

---

## 3. 路由与状态管理

### 3.1 路由：两级嵌套 Routes，能用但不规范

- [App.tsx](frontend/src/App.tsx) 第 26-37 行只声明三个顶层路由：`/login`、`/change-password`、`/*`（`AppLayout`）。
- 真正的业务路由写在 [AppLayout.tsx](frontend/src/layout/AppLayout.tsx) 第 92-102 行的**嵌套 `<Routes>`** 里，且子路由使用**绝对路径**（`/workbook/projects` 等）。在 React Router 6 中，父路由 `path="/*"` 的 `pathnameBase` 为 `/`，绝对子路径恰好能匹配上，因此功能可用；但这种"外层 splat + 内层绝对路径"的写法非常依赖框架实现细节，后续升级 v7 或改用 `createBrowserRouter` 时行为可能变化。惯例做法是把子路由提升到顶层并用 `<Outlet />` 组合。
- 鉴权组件 **`AdminOnly` 定义了两次**：[App.tsx](frontend/src/App.tsx) 第 41-45 行（`export` 但全仓库无引用，是死代码），[AppLayout.tsx](frontend/src/layout/AppLayout.tsx) 第 21-25 行才是真正生效的那份。
- [App.tsx](frontend/src/App.tsx) 第 18 行的跳转判断使用的是**全局 `location.pathname`** 而不是 `useLocation()`，不参与 React 渲染订阅；当前场景（渲染期读取）勉强正确，但属于反模式，一旦需要"当前路径变化即重算"就会失效。
- 兜底路由是 `path="*" → /workbook/projects`（[AppLayout.tsx](frontend/src/layout/AppLayout.tsx) 第 101 行），**没有 404 页面**，非法地址会静默跳到首页，用户无法感知链接错误。
- 生产环境的路由回退由后端保证：[backend/app/main.py](backend/app/main.py) 第 95-107 行挂载 `/assets` 并对其他路径回退 `index.html`，因此 `BrowserRouter` 的深链接刷新不会 404（这一处设计是对的）。

### 3.2 状态管理：没有状态库，全部 useState 堆在页面里

- 全局状态只有 [AuthContext.tsx](frontend/src/auth/AuthContext.tsx)（54 行，`user/loading/login/logout/refresh`），实现干净。但第 13 行 `createContext<AuthState>(null as any)` 用 `null as any` 绕过类型约束，`useAuth()` 在 Provider 外调用会直接运行时报错而非编译期报错。
- 页面状态全部本地化，最典型的是 [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 的 `DataSheet`：**22 个 `useState` / `useMemo`**（第 93-118 行起）管理分页、排序、关键词、累加搜索、快捷筛选、金额筛选、签订月份区间、高级筛选、选中行、选中单元格、抽屉状态等。这类"状态机塞进组件"的写法导致：
  - 任一筛选变化都会触发第 222 行 `useEffect(() => { load() }, [...])` 的整表重查；
  - 第 136-138 行的 `setPage(1)` 与第 222 行的 `load` 是两个独立 effect，切筛选时容易先**用旧 page 发一次请求、再补一次 page=1 的请求**（重复请求）；
  - `load()` 没有 `AbortController`/请求序号保护，快速切换筛选时**后到的旧响应可能覆盖新结果**（经典竞态）。
- **筛选条件不落地 URL**：所有筛选都在组件 state，刷新即丢失，也无法把"筛选后的视图"发给同事。对一个以"查台账、对数据"为核心的系统，`useSearchParams` 承载筛选是收益很高的改造。
- 模块级缓存 [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 17 行 `let metaCache: MetaResponse | null = null`：跨页面复用元数据省了一次请求，但**永不失效**。`/api/meta` 会返回 `role`（后端 [records.py](backend/app/routers/records.py) 第 128 行），用户登出后换另一个账号登录，仍会读到上一位用户的 meta 快照。`,`
- 列显隐只对 `fb` 表持久化（第 85-92 行读 `localStorage`、第 224-227 行写），`projects` 表强制使用常量 `PROJECTS_DEFAULT_COLUMNS`（第 20-31 行）且显式 `return` 跳过持久化，`storageKey` 在该分支是无效变量。

---

## 4. 组件复用与代码质量

### 4.1 组件拆分

- 可复用组件抽象得较克制：`ChartCard`（16 行）、`SheetStatusBar`（26 行）、`WorkbookTabs`、`EChart` 封装（26 行）、`charts/chartTheme.ts` 集中色板与轴样式——图表主题集中管理这点值得肯定。
- 但"巨型组件"问题明显：

| 文件 | 行数 | 问题 |
| --- | --- | --- |
| [RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) | 763 | 一个组件同时承担：新增/编辑/详情三种形态、字段分组渲染、开票回款**两套**明细 UI、批注列表、变更记录、内联校验 |
| [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) | 406 | 页面壳 + 22 个状态 + 筛选 DSL 拼装 + 6 种筛选控件渲染 |
| [DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) | 405 | 11 个 KPI + 8 个图表 + 2 张明细表 + 两代统计接口混用，全部平铺 |
| [AiAssistantWidget.tsx](frontend/src/components/AiAssistantWidget.tsx) | 368 | 会话状态、SSE 消费、消息渲染、图表构建（`buildOption`）都在一个文件 |
| [AuditLogsPage.tsx](frontend/src/pages/AuditLogsPage.tsx) | 359 | 字典 + 4 个渲染子组件 + 页面，尚可接受（子组件已拆） |

### 4.2 明确的冗余与死代码

- `RecordDrawer` 里**同一业务有两套明细 UI**：第 441-502 行基于新接口 `project_ledger` 的只读表格 + 新增行；第 523-597 行基于旧 `pairs` 固定列的可编辑网格。两套并存且共用同一份合计口径，用户很难理解"该在哪一栏录开票"。这是功能迁移未收尾的典型痕迹（`client.ts` 第 154 行注释也写着"替代原宽列"）。
- [DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) 同时保留了旧统计链路（`api.summary` 第 99 行、`api.group` 第 104 行、`api.yearly` 第 58 行）与新看板链路（`dashboardSummary`/`dashboardRanking`/`dashboardFilters` 第 59、81、94 行）。其中：
  - 第 17、99 行 `summary` 写入后**从未被渲染**——每次进看板都白打一次 `/stats/summary`；
  - 第 20-21 行 `quick`/`options`：`setQuick` 全仓库无调用、`options[...]` 无读取，属于死状态 + 每次挂载仍会发 5 个 `distinct` 请求（第 62-67 行）；
  - 第 137-141 行 `recentSlice` 的实现是用 `allYears` 下标做 `filter`，只因"数组与年份严格对齐"才等同于 `slice(-5)`，可读性和健壮性都差。
- [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 76 行 `onChanged={() => {}}` 传入空函数，`DataSheet` 内部第 234、248、264 行调用它毫无作用——一个失效的回调贯穿了三处。
- [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 395 行 `<SheetStatusBar ... filtered={total} />`：状态栏"筛选后 N 条"与"共 N 条"**永远相同**，这个指标实际失效（后端 `QueryResult.total` 已是筛选后总数，缺少"库内总数"字段）。
- [AiAssistantWidget.tsx](frontend/src/components/AiAssistantWidget.tsx) 第 13-21 行 `Msg` 预留了 `table`/`chart`/`hint`/`plan` 字段，但流式回调（第 106-119 行）只写 `text/thinking/meta/dataRows`；因此第 247-288 行的图表渲染、"生成 Word 报告"按钮**永远不会出现**（按钮条件是 `m.table || m.chart`）。`client.ts` 第 101 行的 `assistantAsk` 也无任何调用方。
- 未使用的 API 方法：`assistantAsk`、`auditRecord`（`client.ts` 第 69、101 行）全仓库零引用。

### 4.3 类型与约定

- `any` 渗透面较大：`rows: any[]`、`columns: any[]`（[WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 48、116 行）、`payload: any`、`data: any`。strict 只是把 `any` 用得更"合法"，并没有换来真实的字段约束。
- **业务字典用中文表头做 key**：[RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) 第 14-26 行 `SELECT_OPTIONS['合同状态']`、`SEARCHABLE_HEADERS.has('发包单位')`。后端只要改一个表头文案，前端下拉框/搜索联想就会静默失效；应改为基于 `field` 或后端返回的枚举。
- **物理列号硬编码进前端**：[WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 20-31、43-49 行硬编码 `c_a/c_k/c_n/c_o/c_p/c_r/c_l/c_g/c_bx`；[RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) 第 198 行硬编码隐藏 `c_l`，第 318 行硬编码 `c_field === 'c_a'` 才做唯一性校验。而 `SheetMeta` 已经提供了 `key_field`、`default_visible`、`columns[].group` 等元数据，前端却绕开元数据自建了一套列语义——这是**最容易在后续需求变更中出问题的地方**。
- **antd 静态方法大量使用**：全仓库 58 处 `message.xxx` / `Modal.confirm`（如 [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 241 行、[ImportExportPage.tsx](frontend/src/pages/ImportExportPage.tsx) 第 85 行），且 `main.tsx` 已经包了 `<AntApp>`，却没有使用 `App.useApp()`。后果是消息/确认框**不消费 ConfigProvider 的主题与国际化上下文**，antd 5 会在控制台给出静态方法告警。
- **使用了已废弃的 antd API**（已确认当前安装的 5.29.3 内部标记为 deprecated）：
  - `Drawer destroyOnClose`：[RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) 第 747 行、[FilterBuilder.tsx](frontend/src/components/FilterBuilder.tsx) 第 92 行、[ColumnSettings.tsx](frontend/src/components/ColumnSettings.tsx) 第 36 行、[SheetSummaryPanel.tsx](frontend/src/components/SheetSummaryPanel.tsx) 第 34 行、[AuditLogsPage.tsx](frontend/src/pages/AuditLogsPage.tsx) 第 173 行 → 应改 `destroyOnHidden`。
  - `Card bordered`：[LoginPage.tsx](frontend/src/pages/LoginPage.tsx) 第 27 行、[ChangePasswordPage.tsx](frontend/src/pages/ChangePasswordPage.tsx) 第 23 行 → 应改 `variant="borderless"`。
- **无 lint / 无格式化 / 无测试**：仓库里没有任何 ESLint、Prettier 配置，也没有一个测试文件。因此 [WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 238 行的 `useMemo` 依赖数组漏掉 `onView/onEdit/onDelete/onInlineSave/onSelectCell`（真实存在的过期闭包风险）不会被任何工具提示。

### 4.4 交互细节中的真实缺陷

- [WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 87-107 行用 `ResizeObserver` 读取**表头/分页条的真实 DOM 高度**来反算 `scroll.y`，而容器高度本身又由表格撑开（`flex:1`），这是一个隐藏的"测量—渲染"回环；`39`、`6` 为魔法数字，antd 升版后表头高度变化会导致行高计算偏差。更稳妥的是用容器高度减去已知的固定偏移，或直接用 `flex` 布局让表格自然占满。
- [WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 213 行每次点击单元格都执行 `rows.findIndex(...)`，5000 行数据下是 O(n) 的同步计算；行号本可由 `render` 的第三个参数 `index` 直接得到。
- [WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 271 行 `onChange={() => {}}` 把 antd 的排序能力架空，改在表头 `title` 里自绘三态排序图标，导致表格失去 `aria-sort` 语义、也失去了 antd 的分页/筛选联动能力。
- [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 229-238 行单元格保存成功后调用 `load()` 全量重查；配合 `projects` 表 `pageSize = 5000`（第 99 行），一次单元格编辑等于重新拉取并渲染 5000 行。当前 `projects` 表 `disableInlineEdit`（第 384 行）规避了这个问题，但机制本身仍是"改一格刷全表"。
- [RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) 第 219 行 `Form.useWatch([], form)` 监听整个表单：每次键入都会让抽屉整体（含明细网格）重算 `allLedgerRows`（第 251-284 行，含两次 `useMemo` 依赖 `currentValues`）。表格行数多时输入可感知卡顿。
- 错误处理不完整：[AuditLogsPage.tsx](frontend/src/pages/AuditLogsPage.tsx) 第 234 行、[UsersPage.tsx](frontend/src/pages/UsersPage.tsx) 第 24、33 行的 `await` 都没有 `try/catch`，接口报错只会在控制台留下未捕获的 Promise rejection，用户得不到任何提示。

---

## 5. 构建配置

`frontend/vite.config.ts` 只有 16 行：

```ts
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
  build: { outDir: 'dist', chunkSizeWarningLimit: 2000 },
})
```

问题与改进点：

1. **没有代码分割**：没有 `rollupOptions.output.manualChunks`，也没有路由级 `React.lazy`。结果是 antd + echarts + 业务代码全部进一个 `index-*.js`，产物 2,578,639 字节（gzip ≈ 830 KB）。首屏必须等这一个包下载解析完才能渲染。
2. **`chunkSizeWarningLimit: 2000` 是"关掉告警"而不是"解决问题"**：当前产物 2.58 MB 已经超过该阈值，构建时仍会告警，说明这个阈值设置既没起到作用，也掩盖了分包缺失的事实。
3. **没有 `build.sourcemap`**：线上出问题时无法定位到源码行。
4. **没有 `base` 配置**：目前与后端同源部署（`/assets`）没问题，但一旦要放到子路径（如 `http://host/mps/`）就需改动。
5. **`server` 未配置 `host`**，局域网内其他机器无法直接访问 dev server（虽然生产由 FastAPI 提供静态文件，影响有限）。
6. **`vite.config.ts` 不在 `tsconfig.json` 的 `include` 里**，配置文件的类型错误不会被 `npm run build`（`tsc --noEmit && vite build`）拦住。
7. **构建产物入库**：`frontend/dist` 被提交，且 [build_package.ps1](build_package.ps1) 第 62-66 行是**直接拷贝已存在的 dist**、并在其不存在时抛错"请先在开发机运行 npm run build"。也就是说打包流程**不会自动构建前端**，源码改动后若忘记 `npm run build`，发布出去的仍是旧包，且 git 里看不出差异来源。同理 `node_modules` 入库（22,314 个跟踪文件）让仓库体积、检出权限（`.bin/tsc` 无执行位）、跨平台一致性都变差。
8. 做对的部分：后端 [main.py](backend/app/main.py) 第 31 行启用 `GZipMiddleware(minimum_size=1024)`，第 14-17 行强制修正 `.js/.mjs/.css/.svg` 的 MIME（针对 Windows 注册表把 `.js` 关联成 `text/plain` 导致白屏的真实问题），第 100-107 行做 SPA 回退并对 `index.html` 加 `no-cache`。这些是踩过坑后补的正确工程化措施。

---

## 6. 性能与兼容性隐患

### 6.1 性能

| 隐患 | 位置 | 影响 |
| --- | --- | --- |
| echarts **全量引入** `import * as echarts from 'echarts'` | [EChart.tsx](frontend/src/components/charts/EChart.tsx) 第 2 行 | echarts 是产物里最大的依赖（压缩后数百 KB）；实际只用到 bar/line/pie，应改用 `echarts/core` + 按需 `use([...])` |
| 每次渲染都 `setOption(option, true)`（notMerge） | [EChart.tsx](frontend/src/components/charts/EChart.tsx) 第 21-23 行；`option` 在父组件内每次渲染都是新对象（[TrendChart.tsx](frontend/src/components/charts/TrendChart.tsx) 等） | 父组件任何 state 变化（如切换下拉框）都会让**所有图表整体重绘并重播动画** |
| 看板首屏并发请求过多且含重复语义 | [DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) 第 56-130 行 | `meta`、`yearly`、`dashboardFilters`、`dashboardSummary`、`ranking`、`summary`、`group`、`group(c_f)`，外加 5 个 `distinct` ≈ 12+ 请求；其中 `/stats/summary` 的结果根本没被使用 |
| `projects` 表一次性拉 5000 行 | [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 99 行 `pageSize = 5000` | 单次响应体大、前端渲染压力大；虽有 antd `virtual`（[WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 253 行）缓解，但首包 + 首屏数据叠加后，弱网/低配机器体验差 |
| 每个维度都单独请求 `distinct` | [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 180-184 行；[DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) 第 62-67 行 | N 个维度 = N 个请求，无批量接口、无缓存 |
| 无请求取消 / 无竞态保护 | [WorkbookPage.tsx](frontend/src/pages/WorkbookPage.tsx) 第 211-222 行；[AuditLogsPage.tsx](frontend/src/pages/AuditLogsPage.tsx) 第 256-264 行 | 快速切筛选时旧响应覆盖新结果 |
| React 18 StrictMode 下 effect 双执行 | [main.tsx](frontend/src/main.tsx) 第 15 行 | 开发环境每个挂载请求翻倍（仅开发期，但会干扰排查） |
| 超长超时 | [client.ts](frontend/src/api/client.ts) 第 8 行 120s、第 103 行 1800s、第 96-98 行 60s/300s | 网络异常时用户可能"转圈半小时"，缺少可取消的进度提示 |

### 6.2 兼容性

- **浏览器基线偏高**：`target: "ES2020"`，未引入 `@vitejs/plugin-legacy`；antd 5 官方也不支持 IE。若单位内仍有 Windows 7 + 旧版 Chrome/国产双核浏览器（IE 内核），系统会直接白屏。代码还依赖 `ResizeObserver`（[EChart.tsx](frontend/src/components/charts/EChart.tsx) 第 12 行、[WorkbookGrid.tsx](frontend/src/components/WorkbookGrid.tsx) 第 104 行）与 `TextDecoder` 流式解码（[client.ts](frontend/src/api/client.ts) 第 121 行），这些都需要较新的内核。
- **无响应式适配**：全站按桌面端固定尺寸设计——`Layout height: 100vh` + `overflow: hidden`（[styles.css](frontend/src/styles.css) 第 9 行）、侧栏固定 `width={200}`（[AppLayout.tsx](frontend/src/layout/AppLayout.tsx) 第 58 行）、抽屉固定 `width={980}`（[RecordDrawer.tsx](frontend/src/components/RecordDrawer.tsx) 第 747 行）、看板 `Col span={12}` 无 `xs/md` 断点（[DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) 第 264 行起）。在 1366×768 笔记本上，工作簿筛选栏（关键词 + 模式勾选 + 年份 + 2 个下拉 + 5 个金额输入 + 月份区间 + 高级筛选 + chips）会折成多行，挤压表格可视高度；在 <980px 的窗口上抽屉会溢出。若未来要手机/平板查看，需要整体重做布局策略。
- **强依赖 Windows 桌面能力**：[FolderOpenButton.tsx](frontend/src/components/FolderOpenButton.tsx) 第 53 行 `window.location.href = info.protocol_url` 依赖本机安装的 `projectfolder://` 协议助手（VBS），非 Windows 客户端无法使用"打开资料"；后端第 14-17 行修 MIME 的补丁也印证了部署环境是 Windows。跨平台（macOS/Linux 办公机）会缺失该核心能力。
- 字体栈以 `"Microsoft YaHei"` 首选（[styles.css](frontend/src/styles.css) 第 4 行），非 Windows 端回落到 PingFang/系统字体，字重与行高观感会变。

### 6.3 安全相关

- [LoginPage.tsx](frontend/src/pages/LoginPage.tsx) 第 47 行在登录页**明文展示初始管理员账号密码**（`admin / Admin@123456`）。内网系统也建议去掉，或仅在"首次初始化"场景提示。
- 会话使用 Cookie（[client.ts](frontend/src/api/client.ts) 第 6 行 `withCredentials`），CSRF 依赖 `X-Requested-With` 头 + 后端 Origin 校验（[main.py](backend/app/main.py) 第 49-59 行），机制成立；但第 16-18 行的 401 处理用 `location.href` 整页跳转，会丢失当前 SPA 状态（应改为路由跳转 + Context 清空）。
- 权限控制前后端一致（值得肯定）：前端 `AdminOnly` 只做 UI 收敛，后端删除/重算接口确实要求管理员（[records.py](backend/app/routers/records.py) 第 311、327、348 行 `Depends(require_admin)`），不存在"只靠前端隐藏按钮"的问题。

---

## 7. 可维护性

1. **单 commit 仓库**：全部代码一次性提交（`first commit`），没有可追溯的演进历史，问题定位只能靠读代码。
2. **两代实现并存**：统计有 `/stats/*` 与 `/dashboard/*` 两套；开票回款有 `pairs` 固定列与 `project_ledger` 明细两套；工作簿有已下线的"标签页/编辑栏/列设置"代码残留。缺少"删除旧路径"的收尾动作，新人阅读成本高。
3. **业务规则散落在 UI**：列号、年份字段、金额高亮字段、唯一性校验字段、下拉枚举，都以常量或 `if` 分支写死在页面/组件中（`HIGHLIGHT_FIELDS`、`PROJECTS_NUMBER_FILTERS`、`SELECT_OPTIONS`、`hiddenFields`）。理想状态是这些都由 `SheetMeta` 驱动（后端 meta 已经具备 `charts`、`metrics`、`dimensions`、`default_visible` 等丰富字段，前端利用率不到一半）。
4. **样式与框架内部实现耦合**：[styles.css](frontend/src/styles.css) 第 103-128 行直接覆盖 `.ant-table-thead > tr > th`、`.ant-table-tbody > tr:hover > td` 并大量 `!important`。这类全局覆盖会污染全站所有表格（包括看板、日志、备份列表），也是 antd 升版最容易崩的地方。建议收敛为局部类名 + `ConfigProvider` 的 `components.Table` token（项目其实已经在 `main.tsx` 第 24-26 行用了 token，两条路径重复）。
5. **缺少工程护栏**：无 ESLint/Prettier/CI/测试/`noUnusedLocals`，导致死代码、漏依赖数组、未捕获异常能长期存在。
6. **无可观测性**：没有 ErrorBoundary，没有前端错误上报；任一页面渲染异常会整页白屏。也没有统一的 loading/empty/error 三态组件，各页面各自实现（`Promise.catch(() => null)` 静默失败多处出现，如 [DashboardPage.tsx](frontend/src/pages/DashboardPage.tsx) 第 58-59、94、99 行）。

---

## 8. 改进建议（按优先级）

### P0 — 低风险、收益直接

1. **补 `.gitignore` 并从版本库移除 `frontend/node_modules`、`frontend/dist`**（约 22k 文件、290 MB）；打包脚本改为"先 `npm ci && npm run build`，再拷 dist"，避免源码与产物漂移。
2. **拆分 bundle**：路由级 `React.lazy` + `rollupOptions.output.manualChunks`（`react`、`antd`、`echarts` 各成一组），并把 `chunkSizeWarningLimit` 调回默认，让告警真正生效。
3. **echarts 按需引入**：`echarts/core` + `BarChart/LineChart/PieChart` + 必要组件，预期可显著减小首包。
4. **清理死代码**：删除 `ColumnSettings`、`FormulaBar`、`WorkbookTabs`、`SheetSummaryPanel` 及其 CSS；删除 `App.tsx` 中重复的 `AdminOnly`；删除 `assistantAsk`、`auditRecord` 与 `DashboardPage` 中未被渲染的 `summary`/`quick`/`options` 请求。
5. **修 `SheetStatusBar` 的 `filtered={total}`**，让"筛选后"指标真实有效（需后端在 `QueryResult` 中补 `unfiltered_total`）。
6. **替换废弃 API**：`destroyOnClose → destroyOnHidden`、`Card bordered → variant`，消除控制台告警。

### P1 — 结构性问题，建议排期

7. **拆分 `RecordDrawer`（763 行）**：表单区 / 明细区 / 批注与变更记录区三块独立组件，并按 `mode` 拆成 3 个容器；同时**下线 `pairs` 固定列那套旧明细编辑 UI**，只保留 `project_ledger` 一种心智模型。
8. **消灭硬编码列号**：把 `PROJECTS_DEFAULT_COLUMNS`、`HIGHLIGHT_FIELDS`、`PROJECTS_NUMBER_FILTERS`、`hiddenFields`、`c_a` 唯一校验等改由 `SheetMeta` 扩展字段驱动（后端 meta 增加 `highlight_fields`、`unique_fields`、`quick_filters`），前端只做渲染。
9. **统一请求层**：为列表/统计请求加 `AbortController` 或序号判断；把 `message`/`Modal` 换成 `App.useApp()`；抽出 `useRequest` 风格的轻量 hook 统一 loading/error/重试三态，替换散落的 `catch(() => null)`。
10. **筛选状态进 URL**：`WorkbookPage`/`DashboardPage` 用 `useSearchParams` 承载筛选，刷新与分享都不丢上下文。
11. **引入 ESLint（`react-hooks/exhaustive-deps` 必开）+ Prettier + 最小测试集**（先覆盖 `utils/format`、`toFormValues/toPayload` 这类纯函数与 `FilterBuilder` 的条件拼装）。
12. **修正 `WorkbookGrid` 的列宽/高度测量**：去掉对 antd 内部 DOM 的测量式反算，改用 flex 布局 + 固定偏移；单元格行号改用 `render` 的 `index` 参数。

### P2 — 体验与长期演进

13. **看板收敛为单一数据链路**：只保留 `/dashboard/*`，下线 `api.summary`/`api.group` 的看板用法（`SheetSummaryPanel` 删除后 `summary` 接口可只服务于导出）。
14. **`metaCache` 加失效策略**：登出时清空（`AuthContext.logout` 中清理），或改为 `AuthProvider` 内按 `user.id` 缓存。
15. **响应式最小适配**：`RecordDrawer` 改 `width="min(980px, 96vw)"`；看板 `Col` 增加 `xs={24} md={12}`；侧栏在小屏下默认折叠。同时明确"最低支持浏览器 + 最低分辨率"的书面基线。
16. **加 `ErrorBoundary` 与 404 页面**，避免异常整页白屏、非法路由静默重定向。
17. **去掉登录页的默认口令提示**，改由部署文档说明首启流程。

---

## 9. 结论摘要

1. 前端是 **React 18 + TypeScript + Vite 6 + antd 5** 的单页应用，分层清晰、依赖克制、`strict` 类型检查可通过，元数据驱动表格的设计方向正确。
2. **最主要的工程短板在构建与版本管理**：无 `.gitignore`（`node_modules`/`dist` 入库）、单 chunk 2.58 MB（gzip ≈ 830 KB）、echarts 全量引入、无路由分包，直接拖累首屏。
3. **最主要的质量短板在巨型组件与迁移未收尾**：`RecordDrawer` 763 行且并存两套明细 UI；统计、明细各有新旧两套链路；4 个组件 + 多处状态/接口已成死代码。
4. **最主要的维护风险在"业务语义硬编码在前端"**：列号（`c_a/c_k/c_l`）、中文表头字典、唯一校验字段都写死在页面里，而后端 `SheetMeta` 已有能力承载这些语义，一旦台账结构变化，前端需要多点同步修改。
5. **性能与兼容的主要风险点集中**：`projects` 一次拉 5000 行、看板首屏 12+ 并发请求、图表每次渲染重设 option、以及"仅面向 Windows 桌面 + 高版本内核"的无响应式设计。
