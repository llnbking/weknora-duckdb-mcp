# DuckDB MCP 服务（给 WeKnora 用）

把本机 `match.duckdb` 的 `big` 表（东望 + 钱盒，1432 万行）通过 MCP 暴露给远程 WeKnora。
WeKnora 的 MCP 客户端只支持 HTTP（不支持 stdio），所以本机起一个 Streamable HTTP 服务 + 公网隧道。

## 文件

| 文件 | 说明 |
|---|---|
| `server.py` | MCP 服务本体（mcp 2.x，只读 DuckDB，Bearer/X-API-Key 校验，10 个工具） |
| `requirements.txt` | Python 依赖（mcp==2.4.0 / duckdb==2.0.1 / uvicorn==0.58.0） |
| `setup_env.bat` | 双击：建 `.venv` 并安装依赖（新机器只需跑一次） |
| `start_all.ps1` | 一键启动：拉起 server + 建隧道（ngrok 固定域名优先 → pinggy → cloudflared）+ 打印配置 |
| `start_all.bat` | 双击入口（调 start_all.ps1） |
| `start_bg.vbs` | 隐藏启动器（开机自启用：计划任务或启动文件夹快捷方式指向它） |
| `ngrok_domain.txt` | ngrok 静态域名（一行，如 `xxxx.ngrok-free.app`），有它才走 ngrok 隧道 |
| `token.txt` | 认证 token（首次启动自动生成，改它即换 token） |
| `bin/ngrok.exe` | ngrok 客户端（固定域名隧道，需先 `ngrok config add-authtoken`） |
| `bin/cloudflared.exe` | Cloudflare 隧道客户端（备用隧道） |
| `output/` | 文件工具导出的 xlsx 放这里（微信/WeKnora 里拿不到文件，直接在本机打开） |
| `inbox/` | **待核对文件放这里**（可放多个；也允许读项目根目录） |
| `server.log` / `tunnel.log` | 运行日志 |

## 使用

1. 双击 `start_all.bat`，窗口打印 MCP 地址 + Token。
2. WeKnora：侧边栏「工具箱 → MCP 服务 → 新建」
   - 传输：**Streamable HTTP**；URL：打印的地址 + `/mcp`
   - 认证：选 **API Key / Token**，请求头名称填 `X-API-Key`，**密钥值填 Token**
   - 超时：**120 秒**（match_file 处理 50 万行约 60 秒，默认 30 秒会超时）
   - 保存后「拉取工具」，10 个工具全启用；`run_sql` / `export_sql` 建议开审批
3. 智能体勾选这个 MCP 服务；只走 MCP 时知识库范围设「不使用知识库」。

## 工具（10 个）

| 工具 | 作用 |
|---|---|
| `db_schema` | 表结构 + 字段中文含义 + 总行数；同时列出 `tables\` 导入的业务表 |
| `preview_table(table, limit)` | 预览任意表（big 或业务表）：列名类型 + 前 N 行样例 |
| `summary` | 总览：平台行数、唯一序列号、重复数、状态分布 |
| `lookup_vcode(vcodes)` | 按序列号精确查，多个用逗号/空格/换行分隔，最多 200 个 |
| `find_duplicates(limit, source)` | 重复序列号分析（条数/型号/拓展方/平台/状态） |
| `group_stats(dimension, source, top_n)` | 按 平台/渠道/型号/厂商代码/拓展方/状态 分组计数 |
| `run_sql(sql, limit)` | 自定义只读 SELECT，强制 LIMIT（默认 200，最大 500），结果回对话 |
| `list_files()` | 列出允许目录里的 .xlsx / .csv |
| `match_file(filename, key_column, out_name, sample)` | **批量核对文件**：读本机文件（支持多个 / `*` 全部），与 big 批量 JOIN，返回统计（输入/命中/未命中/未命中示例），完整结果导出到 `output/` |
| `export_sql(sql, out_name, limit)` | 把自定义 SELECT 结果直接导出 xlsx 到 `output/`（默认最多 20 万行，最大 50 万），只返回路径+预览 |

### 为什么 run_sql 有 500 行上限

对话里的结果会整段塞进模型上下文，行数越多 token 越贵、越容易超上下文。要明细用 `export_sql` 或 `match_file`，文件落在本机 `output/`，不走对话。

### 批量核对文件（match_file）

文件必须在本机允许目录（`mcp_server\inbox` 或项目根目录），默认按列名「序列号」匹配；
结果写到 `mcp_server\output\match_<文件名>_<时间>.xlsx`。

`inbox\` 可以放多个文件，对话里可以这样说：

- 核对单个：`帮我核对 inbox 里的 xxx.xlsx` / `核对 search.xlsx`
- 核对多个：`核对 inbox 里的 a.xlsx 和 b.xlsx` / `核对 a.xlsx, b.xlsx`
- 核对全部：`核对 inbox 里所有文件` / `核对 inbox 全部`（工具参数 `*` 或 `all`）
- 只要未命中：`核对 xxx.xlsx，把未命中的导出来`（完整结果本身就在导出的 xlsx 里，含未命中行）
- 列名不是「序列号」时：`核对 xxx.csv，按 VCODE 列匹配`

### 业务表（tables 目录）

列结构和机具台账不同的 xlsx/csv 放项目根目录 `tables\`，双击 `import_tables.bat`：每个文件导入为 match.duckdb 里的一张独立表（表名=文件名），MCP 不用重启，`db_schema` 自动列出；用 `preview_table` / `run_sql` / `export_sql` 查询。

### 数据源（data 目录）

大表 CSV 放在项目根目录的 `data\`（`dongwang.csv`、`qianhe.csv` 等），
新增或更换后双击项目根目录的 `rebuild_big.bat` 重建 `big` 表（约 1~2 分钟，MCP 不用重启）。
新 CSV 需与 dongwang/qianhe 列顺序一致、UTF-8 编码；`source` 自动取文件名。

## 注意

- 电脑必须开着、联网，服务才可用；关掉 python 或隧道进程服务就断。
- 隧道优先级：ngrok 固定域名（配了 `ngrok_domain.txt`）→ pinggy（60 分钟过期）→ cloudflared（随机域名，可能 429 限流）。断了重新双击 `start_all.bat`；用 ngrok 时地址不变，不用改 WeKnora。
- 地址在公网，必须保留 token；泄露就改 `token.txt` 重启服务。
- 本机 `run.bat` 正在写 `match.duckdb` 时 MCP 查询可能报「打开数据库失败」，稍后重试即可。
- 路径限制：文件工具只读项目根目录和 `mcp_server\inbox`，导出只写 `mcp_server\output`。

## 环境变量（可选）

| 变量 | 默认 | 说明 |
|---|---|---|
| `MCP_DB` | `../match.duckdb` | 数据库路径 |
| `MCP_HOST` | `127.0.0.1` | 监听地址 |
| `MCP_PORT` | `8765` | 端口 |
| `MCP_TOKEN` | 读 token.txt | 认证 token |
| `MCP_QUERY_TIMEOUT` | `20` | 单次查询超时秒数 |
