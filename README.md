# weknora-duckdb-mcp

把本地 DuckDB 数据库通过 **MCP（Streamable HTTP）** 暴露给 WeKnora（或任何 MCP 客户端），让智能体在对话里直接查表、统计、批量核对 xlsx/csv 文件、导出结果。

> **定位**：通用「MCP ⇄ 本地 SQL」数据服务内核 + 一个机具台账业务示例。
> 内核只依赖 DuckDB 数据库，表结构不限；示例演示如何加自己的业务工具（默认启用，`MCP_BUSINESS=off` 可关）。

```
WeKnora 服务器
   │  Streamable HTTP + X-API-Key
   ▼
ngrok 固定域名隧道  https://<xxx>.ngrok-free.dev/mcp
   │
   ▼
本机 Windows：mcp_server\server.py（只读 DuckDB）──► match.duckdb（任意表）
        │                                          ├─► inbox\ 待核对文件 ─► output\ 导出 xlsx
        └─ business\machine_ledger.py（业务示例插件：big 表 机具台账）
```

---

## 1. 目录与文件清单

```
weknora-duckdb-mcp\
├─ README.md               本文件
├─ .gitignore / .gitattributes   数据、密钥、大文件不入库；禁止改行尾（GBK bat 不能被转码）
├─ data\                   大表 CSV 放这里（示例：dongwang.csv、qianhe.csv）
├─ tables\                 任意结构的业务表放这里（xlsx / csv，每个文件 → 数据库一张独立表）
├─ match.duckdb            数据库（示例：big 表 1432 万行，约 1.7 GB；**不入库**，用 rebuild_big.bat 重建）
├─ import_big.sql / rebuild_big.bat   按 data\*.csv 重建 big 表（示例脚本）
├─ import_tables.ps1 / import_tables.bat   导入 tables\ 下所有 xlsx/csv（每文件一张表）
├─ match.sql / run.bat     示例：本地批处理匹配 search.xlsx → 结果.xlsx
├─ search.xlsx / 结果.xlsx  示例输入 / 输出（不入库）
└─ mcp_server\
   ├─ server.py            通用内核（MCP 服务本体，mcp 2.x，只读 DuckDB，6 个通用工具 + 插件加载）
   ├─ business\
   │   └─ machine_ledger.py  业务示例插件（检测到 big 表时注册 4 个机具台账工具）
   ├─ requirements.txt     Python 依赖（mcp==2.4.0 / duckdb==2.0.1 / uvicorn==0.58.0）
   ├─ setup_env.bat        双击：建 .venv 并安装依赖（新机器只需跑一次）
   ├─ start_all.ps1 / start_all.bat   一键启动：起 server + 建隧道（ngrok 优先 → pinggy → cloudflared）+ 打印配置
   ├─ start_bg.vbs         无窗口启动（登录自启 / 计划任务调用）
   ├─ ngrok_domain.txt     ngrok 静态域名（一行，**不入库**）
   ├─ token.txt            MCP 认证 token（首次启动自动生成，**不入库**）
   ├─ bin\                 ngrok.exe、cloudflared.exe（**不入库**，按 Step 5 下载）
   ├─ inbox\               待核对文件放这里（可放多个；不入库）
   ├─ output\              导出结果（match_*.xlsx、export_sql 导出；不入库）
   ├─ server.log / tunnel.log
   └─ README.md            侧重 MCP 服务本身的说明
```

---

## 2. 环境要求

| 项 | 要求 | 用途 |
|---|---|---|
| 系统 | Windows 10 / 11 | 脚本为 bat + PowerShell |
| DuckDB CLI | 已安装且在 PATH（`duckdb --version` 有输出） | run.bat / rebuild_big.bat / import_tables |
| Python | 3.10+ | mcp_server |
| ngrok 账号 | 注册，领取免费静态域名 | 固定公网地址（推荐） |
| WeKnora | 空间 **Admin** 权限（能进「工具箱 → MCP 服务」） | 添加 MCP 服务 |
| 网络 | 可访问 pypi、ngrok、WeKnora | — |
| 可选 | Git for Windows | 仅备用 pinggy 隧道需要 |

---

## 3. 配置步骤（新电脑照做）

### Step 0 从 git 克隆后的初始化

仓库只存代码、脚本和文档；数据与大文件被 `.gitignore` 排除，克隆后需自备：

| 缺失项 | 处理 |
|---|---|
| `match.duckdb`（要暴露的数据库） | 示例库：把 `data\dongwang.csv`、`data\qianhe.csv` 放进去，双击 `rebuild_big.bat`；自己的库：任意 `.duckdb` 文件，用环境变量 `MCP_DB=<路径>` 指定 |
| `tables\*.xlsx` | 业务表放进去，双击 `import_tables.bat` |
| `search.xlsx` / `结果.xlsx` | 示例批处理用；`run.bat` 需要 `search.xlsx`（表头有「序列号」列） |
| `mcp_server\bin\ngrok.exe` | 按 Step 5 下载 |
| `mcp_server\.venv` | 双击 `mcp_server\setup_env.bat` 重建 |
| `mcp_server\token.txt` | 首次启动自动生成；或用环境变量 `MCP_TOKEN` |
| `mcp_server\ngrok_domain.txt` | 按 Step 5 写入自己的 ngrok 静态域名 |

> **不提交**：`match.duckdb`、`data\`/`tables\` 里的数据文件、`*.xlsx`、`.venv`、`bin\*.exe`、`inbox\`、`output\`、`*.log`、`token.txt`、`ngrok_domain.txt`、`.workbuddy\`。`token.txt` 是认证密钥，绝不能提交。

### Step 1 目录位置

克隆或复制本目录到目标机器（建议路径**不含中文和空格**，中文路径也已验证可用）。

### Step 2 装 DuckDB CLI

从 https://duckdb.org/docs/installation/ 下载 `duckdb_cli-windows-amd64.zip`，解压 `duckdb.exe` 到 `C:\duckdb\` 并加入 PATH。新开 cmd 验证 `duckdb --version`。

### Step 3 装 Python 依赖

安装 Python 3.10+（勾 Add python.exe to PATH）→ 双击 `mcp_server\setup_env.bat` → 验证：

```
mcp_server\.venv\Scripts\python.exe -c "import mcp, duckdb, uvicorn; print('ok')"
```

### Step 4 准备数据库

- 用示例机具台账：`match.duckdb` 已有则跳过；没有就确保 `data\dongwang.csv`、`data\qianhe.csv` 存在，双击 `rebuild_big.bat`（约 1~2 分钟）。验证：
  ```
  duckdb -readonly match.duckdb -c "SELECT source, count(*) FROM big GROUP BY 1 ORDER BY 2 DESC;"
  ```
  应输出 dongwang 12,750,899 / qianhe 1,569,898（合计 14,320,797）。
- 用自己的数据库：任意 `.duckdb` 文件即可，启动前设环境变量 `MCP_DB=<完整路径>`；不设则用 `项目根\match.duckdb`。

### Step 5 配 ngrok 固定域名

1. 复制 authtoken：https://dashboard.ngrok.com/get-started/your-authtoken ，执行：
   ```
   mcp_server\bin\ngrok.exe config add-authtoken <TOKEN>
   ```
   （生成 `%LOCALAPPDATA%\ngrok\ngrok.yml`）
2. 领免费静态域名：https://dashboard.ngrok.com/domains → Create / Claim one free static domain，形如 `abc123.ngrok-free.app`（或 `.ngrok-free.dev`）。
3. 把**纯域名**（不带 `https://`、不带路径）写进 `mcp_server\ngrok_domain.txt` 一行。
4. 若 `mcp_server\bin\ngrok.exe` 不存在：下载 https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip 解压到 `mcp_server\bin\`。
5. 验证：`mcp_server\bin\ngrok.exe config check`。

### Step 6 启动服务

双击 `mcp_server\start_all.bat`，窗口打印：

```
[1/2] 启动 DuckDB MCP 服务 ...
[2/2] 建立公网隧道（ngrok 固定域名 abc123.ngrok-free.dev）...
================ WeKnora MCP 服务配置 ================
MCP 地址 : https://abc123.ngrok-free.dev/mcp
传输方式 : Streamable HTTP
认证方式 : API Key / Token，请求头名称 X-API-Key，密钥值填下面 Token
Token    : <token.txt 里的字符串>
超时     : 建议 120 秒
```

验证（任选）：

```bash
# 无 token → 401
curl -s -o /dev/null -w "%{http_code}\n" -X POST https://abc123.ngrok-free.dev/mcp \
  -H "Content-Type: application/json" -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

# 带 token → 200 + 工具列表（默认 10 个：6 通用 + 4 业务示例）
curl -s -X POST https://abc123.ngrok-free.dev/mcp \
  -H "X-API-Key: <TOKEN>" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'
```

> 启动后 python 与 ngrok 在后台运行，**关掉窗口不影响服务**；电脑休眠/关机/断网则服务断。
> 隧道优先级：`ngrok`（配了 `ngrok_domain.txt`）→ `pinggy`（60 分钟过期）→ `cloudflared`（随机域名），后两个只是兜底。

### Step 7 WeKnora 配置 MCP 服务

工具箱 → MCP 服务 → 新建：

| 字段 | 填写 |
|---|---|
| 名称 | 自定，如 `本地SQL数据服务` |
| 传输类型 | **Streamable HTTP** |
| URL | `https://<你的域名>/mcp` |
| 认证方式 | **API Key / Token** |
| 请求头名称 | `X-API-Key` |
| 密钥值 | `token.txt` 里的 Token（**不要**加 `Bearer ` 前缀） |
| 超时 | **120 秒**（默认 30 秒不够 `match_file` 跑大文件） |

保存 → 点「刷新 / 拉取工具」：

- 纯通用模式（`MCP_BUSINESS=off` 或库里没有 `big` 表）：**6 个** 通用工具；
- 加载了 `machine_ledger` 插件（库里存在 `big` 表）：**10 个**（多 `summary`、`lookup_vcode`、`find_duplicates`、`group_stats`）。

全部启用；建议 `run_sql`、`export_sql` 设为「调用需审批」。

> 401 / `Failed to refresh MCP tools`：看 `mcp_server\server.log` 的 `[auth] 401 auth='...' x-api-key='...'` 行；最常见是把 Token 填到「请求头名称」里而「密钥值」空着。

### Step 8 配置智能体

1. 模式选 **智能推理（smart-reasoning）**（MCP 只在智能推理模式下运行）。
2. **MCP 服务** 勾选 Step 7 建的服务。
3. **知识库范围** 选「不使用知识库」（数据走 MCP；要放字段说明文档也行）。
4. 多人用就把智能体**共享**给同事（见 4.6）。

### Step 9 开机自启（可选）

ngrok 静态域名下 URL 永久不变，配好自启后开机零操作。

**方式 A：启动文件夹（不需要管理员，最简单）**

`Win+R` → `shell:startup` 回车 → 把 `mcp_server\start_bg.vbs` 的**快捷方式**拖进去（vbs 本体留在 mcp_server 目录）。

**方式 B：任务计划程序（管理员 PowerShell）**

```powershell
$vbs = "<ROOT>\mcp_server\start_bg.vbs"
$act = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""
$trg = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "WeKnora-DuckDB-MCP" -Action $act -Trigger $trg -Force
```

> 不要用 `schtasks /Create /TR "... & ..."`：cmd 风格解析会把 `&` 当独立参数报「无效参数」。

### Step 10 端到端验证

对绑定了 MCP 的智能体说：

```
有哪些表？ / 总结一下台账情况
```

→ 应调 `db_schema` / `summary` 返回表结构与数据概况。示例台账应返回总行数 14,320,797、重复序列号 70,142。

```
核对 inbox 里的 xxx.xlsx
```

→ 应调 `match_file` 返回输入/命中/未命中统计，并在 `mcp_server\output\` 生成 `match_xxx_<时间>.xlsx`。

---

## 4. 核心机制

### 4.1 URL 与开机自启

| 问题 | 说明 |
|---|---|
| URL 会变吗 | 用 **ngrok 固定域名**时永远不变；回退到 pinggy / cloudflared 时重启会变，需改 WeKnora 的 URL（Token 不变） |
| 要手动启动吗 | 没配自启就双击 `mcp_server\start_all.bat`；配了 Step 9 则登录后自动启动 |
| 电脑要求 | 开机、联网、未休眠 |
| 端口 | 仅监听 `127.0.0.1:8765`（`MCP_HOST`/`MCP_PORT` 可改），外网只经隧道进来 |

### 4.2 示例数据源：`data\` + `big`

- 大表 CSV 放 `data\`：`dongwang.csv`、`qianhe.csv`，同类表同规则；双击 `rebuild_big.bat` 全量重建 `big` 表。
- 要求：列顺序一致 `CODE,NAME,VCODE,CODE,NAME,CODE,NAME,VDEF1,VDEF19`（表头重复没关系），UTF-8 编码（GBK 需改 `import_big.sql` 的 `encoding`）。
- `source` 自动取文件名小写（`xxx.csv` → `xxx`）；`vcode_key = trim(VCODE)` 建索引；事务内执行，失败回滚；MCP 不用重启。

### 4.3 任意结构业务表：`tables\`

列结构和台账不同的表（订单、对账、库存、报表……）放 `tables\`：

- 支持 **.xlsx**（第一个 sheet）和 **.csv**（首行表头 UTF-8）；列数列名随意；
- 双击 `import_tables.bat` → 每个文件导入为数据库一张独立表，表名 = 文件名（转小写、空格符号换 `_`，中文保留：`订单明细.xlsx` → 表 `订单明细`）；映射记在 `table_meta`；
- 类型自动识别（数字/日期/文本；长编号、前导 0 编号自动当文本或 HUGEINT，不会科学计数法）；
- 源文件删除/改名后再跑一次，旧表自动移除；导入后 MCP 不用重启，`db_schema` 自动列出；
- 多 sheet 只导第一个 sheet；同名不同扩展名会成 `name` / `name_2`。

### 4.4 `inbox\` 与 `match_file`

`mcp_server\inbox\` 可放多个 `.xlsx` / `.csv`（项目根目录也允许读）。通用工具 `match_file` 需要指明 **文件键列** 与 **数据库表键列**：

```
match_file(filename='xxx.xlsx', table='big', key_column='序列号', table_key_column='VCODE')
```

- `filename`：单个文件名、逗号分隔多个、`*` / `all` / `inbox` = inbox 全部；
- `table` 不填：库里只有一张表时自动用；`key_column` 不填用文件第一列；`table_key_column` 不填尝试同名列或 `vcode_key`；
- 两侧键都 `trim` 后精确等值 LEFT JOIN；一对多全部保留；未命中保留；
- 返回：输入行数 / 命中行数 / 未命中行数 / 唯一键数 / 未命中键数 + 前 N 个未命中示例；
- 完整结果导出 `mcp_server\output\match_<文件名>_<时间>.xlsx`：输入整行 + 表整行；表里有 `source` 列时未命中标 `未命中`，否则追加一列 `匹配状态`（命中/未命中）；
- 为什么不在对话传文件：WeKnora 给模型的附件**最多前 500 行且 ≤32 KiB**，大表只能走 inbox + match_file。

对话模板（示例台账）：

| 想干什么 | 对话里说 |
|---|---|
| 核对一个 | `核对 inbox 里的 xxx.xlsx` |
| 核对多个 | `核对 inbox 里的 a.xlsx 和 b.xlsx` |
| 核对 inbox 全部 | `核对 inbox 里所有文件` |
| 只要未命中清单 | `核对 xxx.xlsx，把未命中的导出来` |
| 列名不是「序列号」 | `核对 xxx.csv，按 VCODE 列匹配` |

### 4.5 业务插件（如何加自己的业务工具）

内核 `server.py` 不含任何机具/序列号逻辑；业务能力放在 `mcp_server\business\<name>.py`：

- 模块提供 `register(mcp, api)`，返回 `{"name","instructions","table_docs","warmup"}` 或 `None`（不适用时跳过）；
- `api` 提供 `run_query / to_md / cached / QueryError / MAX_ROWS`；
- 环境变量 `MCP_BUSINESS`：默认 `machine_ledger`；`off` / `none` = 纯通用 6 工具；多个用逗号分隔，如 `my_plugin,another`；
- 示例 `machine_ledger.py`：检测到 `big` 表才注册 4 个工具，否则自动跳过（换别的库不会报错）；
- 其他可选环境变量：`MCP_DB`（数据库路径）、`MCP_HOST` / `MCP_PORT`、`MCP_TOKEN`、`MCP_QUERY_TIMEOUT`（单次查询超时秒数，默认 20）。

### 4.6 给别人用（多人）

| 场景 | 做法 |
|---|---|
| 同 WeKnora 空间同事 | 共享智能体，共用同一 MCP 地址；能问的人能查整库；导出文件只落在你电脑 `output\` |
| 文件怎么到 inbox | 局域网共享 / 网盘同步到 `mcp_server\inbox`；或发给你放；或自建桥接工具用 WeKnora API 拉对话附件 |
| 7×24 稳定 | 换常开机器部署同一套，或把 `match.duckdb` + `server.py` 放服务器（需管理员配合） |
| 并发 | 短连接只读，多人小查询没问题；别同时跑几十万行 `match_file`；默认导出名带时间戳不覆盖 |

---

## 5. 日常使用

### 5.1 示例本地批处理（run.bat）

1. 待查序列号放进 `search.xlsx`（表头「序列号」，可多列）；
2. 保存关闭 Excel；双击 `run.bat` → 约 20~60 秒 → `结果.xlsx`。

### 5.2 MCP 工具

**通用内核（6 个，任何库都有）**

| 工具 | 作用 |
|---|---|
| `db_schema()` | 所有表：列名/类型/行数/来源文件；插件提供的字段说明会附在表后 |
| `preview_table(table, limit)` | 预览任意表：列名类型 + 前 N 行样例（最大 50） |
| `run_sql(sql, limit)` | 只读 SELECT/WITH，单条语句，默认 200 行（最大 500），20 秒超时 |
| `export_sql(sql, out_name, limit)` | 任意 SELECT 结果导出 xlsx（默认≤20 万行，最大 50 万），只回路径 + 5 行预览 |
| `list_files()` | 列出可读目录（项目根、`inbox\`）的 .xlsx/.csv |
| `match_file(filename, table, key_column, table_key_column, out_name, sample)` | 批量核对文件（支持多文件/`*`），只回统计，完整结果导出 `output\` |

**业务示例插件 machine_ledger（4 个，库里存在 big 表时注册）**

| 工具 | 作用 |
|---|---|
| `summary()` | 各平台行数、唯一序列号、重复数、状态分布、型号/拓展方数 |
| `lookup_vcode(vcodes, limit)` | 按序列号精确查（最多 200 个，逗号/空格/换行分隔） |
| `find_duplicates(limit, source)` | 重复序列号分析（条数/型号/拓展方/平台/状态） |
| `group_stats(dimension, source, top_n)` | 按 平台/渠道/型号/厂商代码/拓展方/状态 分组计数 |

### 5.3 示例表 big 字段含义

| 列 | 含义 |
|---|---|
| `CODE` / `NAME` | 渠道代码 / 渠道名称 |
| `VCODE` | 序列号（`vcode_key` = 去前后空格，建了索引） |
| `CODE2` / `NAME2` | 厂商代码 / **型号** |
| `CODE3` / `NAME3` | 代理商代码 / **拓展方名称** |
| `VDEF1` | 机具状态（新机不可用 / 已出机 / 已回旧机） |
| `VDEF19` | 备用字段 |
| `source` | 来源平台：`dongwang`（东望）/ `qianhe`（钱盒） |

示例台账规模：14,320,797 行；唯一序列号 14,250,655；重复序列号 70,142 个（每个恰好 2 条，两型号）；跨表重复 0。

---

## 6. 排错

| 现象 | 原因 | 处理 |
|---|---|---|
| `Failed to refresh MCP tools` / 401 | Token 填错位置或头不对 | 看 `server.log` 的 `[auth] 401 ...`；请求头名称 `X-API-Key`，密钥值填 Token |
| `server returned 4xx` / 502 / 超时 | 隧道或 python 没跑 | 重新双击 `start_all.bat`；确认 `python` 和 `ngrok.exe` 进程在 |
| `ngrok` 起不来 | 没配 authtoken / 域名错 / 代理 | `config add-authtoken`；域名只写主机名；`ERR_NGROK_9009` 是系统有 `HTTP_PROXY`，脚本已自动清除；看 `tunnel.log` |
| 库里表看不到 | 没导入 / 导入没跑完 | `tables\` 问过就说 `有哪些表`；重跑 `import_tables.bat` |
| `match_file` 参数报错 | 键列没对上 | 传 `table` / `key_column` / `table_key_column`；看报错里列出的实际列名 |
| 导入报 unicode 错 | CSV 不是 UTF-8 | 另存 UTF-8，或改 `import_big.sql` 的 `encoding='gbk'` |
| 输出了旧数据 | 源文件改了没重导 | 改 `data\` 后跑 `rebuild_big.bat`；改 `tables\` 后跑 `import_tables.bat` |
| 对话只看到前 500 行 | 聊天附件截断 | 文件放 `inbox\`，用 `match_file` |

修改注意：`run.bat` / `rebuild_big.bat` / `setup_env.bat` / `import_tables.bat` 为 **GBK + CRLF**；`start_all.ps1` / `import_tables.ps1` 为 **UTF-8 带 BOM**；`server.py` / 插件为 UTF-8。

---

## 7. 安全

- 公网暴露，**必须保留 Token**；`token.txt` 泄露就改内容并重启服务。
- DuckDB 只读打开；`run_sql` / `export_sql` 仅单条 `SELECT`/`WITH`，拦截 `ATTACH/COPY/INSTALL/CREATE/DROP/PRAGMA` 等。
- 文件工具只能读项目根目录与 `mcp_server\inbox`，只能写 `mcp_server\output`。
- ngrok 免费版有带宽限制；仅内部使用。

---

## 8. 给 AI 的完整配置指令（可直接复制）

> 把下面整段连同本目录一起交给另一个 AI，它就能照做配好。

```
你在一台 Windows 10/11 上配置「weknora-duckdb-mcp」（WeKnora × 本地 DuckDB MCP 数据服务），项目根目录记为 <ROOT>（本文件所在目录）。
数据与大文件不入库，按步骤补齐。每步做完用命令验证，失败先看报错/日志再重试：

1) 前置检查：`duckdb --version`、`python --version`（>=3.10）。缺 DuckDB CLI：下载 duckdb_cli-windows-amd64.zip，解压 duckdb.exe 到 C:\duckdb 并加 PATH；缺 Python：装 3.10+ 勾 Add to PATH。
2) 装依赖：运行 `<ROOT>\mcp_server\setup_env.bat`（建 .venv + pip install -r requirements.txt：mcp==2.4.0 duckdb==2.0.1 uvicorn==0.58.0）。
   验证：`<ROOT>\mcp_server\.venv\Scripts\python.exe -c "import mcp, duckdb, uvicorn; print('ok')"`
3) 数据库：
   - 示例台账：若 `<ROOT>\match.duckdb` 不存在，确保 `<ROOT>\data\dongwang.csv`、`qianhe.csv` 在，双击 `<ROOT>\rebuild_big.bat`（约 1~2 分钟）。验证 `duckdb -readonly <ROOT>\match.duckdb -c "SELECT count(*) FROM big;"` 应为 14320797。
   - 别的数据库：把 .duckdb 放任意位置，启动前设 `MCP_DB=<完整路径>`（不设则用 `<ROOT>\match.duckdb`）。
4) ngrok 固定域名（用户需提供 authtoken 与已领取的静态域名）：
   `<ROOT>\mcp_server\bin\ngrok.exe config add-authtoken <TOKEN>`（bin\ngrok.exe 不在就下载 https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip 解压到 bin\）
   把纯域名（形如 xxx.ngrok-free.app 或 xxx.ngrok-free.dev）写入 `<ROOT>\mcp_server\ngrok_domain.txt` 一行。
5) 启动：运行 `<ROOT>\mcp_server\start_all.bat`，记下打印的 MCP 地址 `https://<域名>/mcp` 和 token（也在 `<ROOT>\mcp_server\token.txt`）。
   验证：带 `-H "X-API-Key: <TOKEN>"` 调 tools/list 返回 200 并列出工具（纯通用 6 个；含 big 表的示例库 10 个：db_schema, preview_table, run_sql, export_sql, list_files, match_file, summary, lookup_vcode, find_duplicates, group_stats）；无 token 应 401。
6) 开机自启（可选）：把 `<ROOT>\mcp_server\start_bg.vbs` 的快捷方式放进 shell:startup（无需管理员）；或管理员 PowerShell 注册 ONLOGON 计划任务调用 `wscript.exe "<ROOT>\mcp_server\start_bg.vbs"`（别用 schtasks /TR "... & ..."）。
7) WeKnora（空间 Admin）：工具箱 → MCP 服务 → 新建：传输 Streamable HTTP；URL `https://<域名>/mcp`；认证 API Key/Token；请求头名称 `X-API-Key`；密钥值 `<TOKEN>`；超时 120 秒。保存后刷新工具，全部启用，run_sql/export_sql 设为需审批。
   业务表：把 xlsx/csv 放进 `<ROOT>\tables\`，双击 `<ROOT>\import_tables.bat`（MCP 不用重启，db_schema 自动列出）。
8) 智能体：模式选「智能推理」，勾选该 MCP 服务，知识库范围「不使用知识库」，共享给使用者。
9) 验证：对话说「有哪些表」应列出全部表；示例库说「总结一下台账情况」应返回 14,320,797 行；把文件放 `<ROOT>\mcp_server\inbox\` 后说「核对 inbox 里的 <文件名>」应返回统计并在 `<ROOT>\mcp_server\output\` 生成 match_*.xlsx。

注意：run.bat/rebuild_big.bat/setup_env.bat/import_tables.bat 是 GBK+CRLF；start_all.ps1/import_tables.ps1 是 UTF-8 带 BOM；别在对话里上传大表（附件最多 500 行/32KiB），文件一律放 inbox 走 match_file；token.txt、ngrok_domain.txt、match.duckdb、data/、tables/ 数据不进 git。
```
