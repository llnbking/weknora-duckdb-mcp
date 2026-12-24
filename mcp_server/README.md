# DuckDB MCP 服务（WeKnora 可用）

把任意本地 DuckDB 数据库通过 MCP（Streamable HTTP，`/mcp`）暴露给 WeKnora 或其他 MCP 客户端。
WeKnora 的 MCP 客户端只支持 HTTP（不支持 stdio），所以本机起 Streamable HTTP 服务 + 公网隧道。

结构：**通用内核**（`server.py`，6 个工具）+ **业务插件**（`business\*.py`，默认 `machine_ledger` 示例注册 4 个机具台账工具）。

## 文件

| 文件 | 说明 |
|---|---|
| `server.py` | 通用内核：只读 DuckDB、Bearer/X-API-Key 校验、6 个通用工具、插件加载 |
| `business\machine_ledger.py` | 业务示例插件（big 表）：summary / lookup_vcode / find_duplicates / group_stats；库里无 big 表自动跳过 |
| `requirements.txt` | Python 依赖（mcp==2.4.0 / duckdb==2.0.1 / uvicorn==0.58.0） |
| `setup_env.bat` | 双击：建 `.venv` 并安装依赖（新机器只需跑一次） |
| `start_all.ps1` / `start_all.bat` | 一键启动：拉起 server + 建隧道（ngrok 固定域名优先 → pinggy → cloudflared）+ 打印配置 |
| `start_bg.vbs` | 隐藏启动器（登录自启：启动文件夹快捷方式或计划任务指向它） |
| `ngrok_domain.txt` | ngrok 静态域名（一行，如 `xxxx.ngrok-free.dev`），有它才走 ngrok 隧道；**不入库** |
| `token.txt` | 认证 token（首次启动自动生成，改它即换 token）；**不入库** |
| `bin\ngrok.exe` / `bin\cloudflared.exe` | 隧道客户端（**不入库**，按根目录 README Step 5 下载） |
| `output\` | 文件工具导出的 xlsx |
| `inbox\` | 待核对文件放这里（可放多个；也允许读项目根目录） |
| `server.log` / `tunnel.log` | 运行日志 |

## 使用

1. 双击 `start_all.bat`，窗口打印 MCP 地址 + Token。
2. WeKnora：工具箱 → MCP 服务 → 新建
   - 传输：**Streamable HTTP**；URL：打印的地址 + `/mcp`
   - 认证：**API Key / Token**，请求头名称 `X-API-Key`，**密钥值填 Token**
   - 超时：**120 秒**（`match_file` 大文件可能跑几十秒）
   - 保存后拉取工具：纯通用 6 个；含 `big` 表的示例库 10 个；`run_sql` / `export_sql` 建议开审批
3. 智能体勾选该 MCP 服务；只走 MCP 时知识库范围设「不使用知识库」。

## 工具

### 通用内核（6 个，任何库都有）

| 工具 | 作用 |
|---|---|
| `db_schema` | 列出所有表：列名/类型/行数/来源文件；插件的字段说明附在对应表后 |
| `preview_table(table, limit)` | 预览任意表：列名类型 + 前 N 行样例（最大 50） |
| `run_sql(sql, limit)` | 只读 SELECT/WITH（单条），默认 200 行（最大 500），20 秒超时 |
| `export_sql(sql, out_name, limit)` | 任意 SELECT 导出 xlsx 到 `output\`（默认≤20 万行，最大 50 万），只回路径+预览 |
| `list_files()` | 列出允许目录里的 .xlsx / .csv |
| `match_file(filename, table, key_column, table_key_column, out_name, sample)` | 批量核对本机文件：多文件/`*`/inbox 全部；按指定表与键列 LEFT JOIN；只回统计；完整结果导出 `output\` |

### 示例插件 machine_ledger（4 个，库里存在 big 表时注册）

| 工具 | 作用 |
|---|---|
| `summary` | 平台行数、唯一序列号、重复数、状态分布、型号/拓展方数 |
| `lookup_vcode(vcodes)` | 按序列号精确查，最多 200 个 |
| `find_duplicates(limit, source)` | 重复序列号分析 |
| `group_stats(dimension, source, top_n)` | 按维度分组计数 |

### 为什么 run_sql 有 500 行上限

结果整段进模型上下文，行数越多 token 越贵。要明细用 `export_sql` 或 `match_file`，文件落本机 `output\`，不走对话。

### 批量核对文件（match_file）

- 文件放 `inbox\` 或项目根目录；调用示例：
  `match_file(filename='xxx.xlsx', table='big', key_column='序列号', table_key_column='VCODE')`
- 两侧键 `trim` 后精确匹配；一对多全部保留；未命中保留；
- 导出：输入整行 + 表整行 + 命中标记（表有 `source` 列则沿用、未命中写「未命中」；否则追加 `匹配状态`）；
- 输出 `mcp_server\output\match_<文件名>_<时间>.xlsx`；`filename` 支持逗号分隔多个、`*`/`all`/`inbox`。

### 业务表（tables 目录）

列结构不同的 xlsx/csv（xlsx 读第一个 sheet，csv 需 UTF-8 表头）放项目根 `tables\`，双击 `import_tables.bat`：每个文件 → 数据库一张独立表（表名=文件名），MCP 不用重启，`db_schema` 自动列出。

### 示例数据源（data 目录）

`data\dongwang.csv`、`qianhe.csv` 等 → 双击 `rebuild_big.bat` 重建 `big` 表（约 1~2 分钟，MCP 不用重启）。新 CSV 列顺序需一致、UTF-8；`source` 自动取文件名。

### 写自己的业务插件

在 `business\` 新建 `my_tool.py`，提供 `register(mcp, api)`；`api` 有 `run_query / to_md / cached / QueryError / MAX_ROWS`。
启动设 `MCP_BUSINESS=my_tool`（多个逗号分隔；`off` 只留通用 6 工具）。返回 `None` 表示当前库不适用、跳过。参考 `machine_ledger.py`。

## 注意

- 电脑必须开着、联网、未休眠；关掉 python 或隧道进程服务就断。
- 隧道优先级：ngrok 固定域名 → pinggy（60 分钟过期）→ cloudflared（随机域名）。断了重跑 `start_all.bat`；用 ngrok 地址不变。
- 地址公网，必须保留 token；泄露改 `token.txt` 重启。
- 写入程序（`run.bat` / `rebuild_big.bat` / `import_tables.bat`）写库时，MCP 查询可能报「打开数据库失败」，稍后重试。
- 路径限制：文件工具只读项目根目录与 `inbox\`，导出只写 `output\`。

## 环境变量（可选）

| 变量 | 默认 | 说明 |
|---|---|---|
| `MCP_DB` | `../match.duckdb` | 数据库路径 |
| `MCP_BUSINESS` | `machine_ledger` | 业务插件名（逗号分隔）；`off`/`none` 关闭 |
| `MCP_HOST` | `127.0.0.1` | 监听地址 |
| `MCP_PORT` | `8765` | 端口 |
| `MCP_TOKEN` | 读 token.txt | 认证 token |
| `MCP_QUERY_TIMEOUT` | `20` | 单次查询超时秒数 |
